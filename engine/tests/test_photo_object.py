"""Oggetto 3D da foto, sperimentale e facoltativo (2026-11-23,
fdm/photo_object.py + services/optional_models.py). Il modello vero
(434 MB) non si usa mai nei test: encoder e decoder finti (una sfera)."""

import base64
import hashlib
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.main import app
from app.services import optional_models as OM
from app.services.fdm import cutout
from app.services.fdm import photo_object as P
from app.services.fdm import signs3d as S
from app.services.fdm.photo3d import signed_volume


@pytest.fixture(autouse=True)
def _cartella_modelli(tmp_path, monkeypatch):
    monkeypatch.setattr(cutout, "MODELS_DIR", tmp_path / "models")
    P._TRI.clear()
    P._GRID.clear()
    yield
    P._TRI.clear()
    P._GRID.clear()


class _In:
    def __init__(self, name):
        self.name = name


class FakeEnc:
    calls = 0

    def get_inputs(self):
        return [_In("image")]

    def run(self, _o, feed):
        FakeEnc.calls += 1
        assert feed["image"].shape == (1, 3, 512, 512)
        return [np.zeros((1, 3, 40, 64, 64), np.float32)]


class FakeDec:
    def get_inputs(self):
        return [_In("triplane"), _In("points")]

    def run(self, _o, feed):
        p = feed["points"]
        r = np.linalg.norm(p - [0, 0, 0.1], axis=1)
        # sfera: metà sopra rossa, metà sotto bianca
        col = np.where(p[:, 2:3] > 0.1, [0.8, 0.1, 0.1], [0.95, 0.95, 0.95]).astype(np.float32)
        return [np.where(r < 0.4, 1000.0, 1e-3).astype(np.float32), col]


@pytest.fixture
def finto(monkeypatch):
    FakeEnc.calls = 0
    monkeypatch.setattr(OM, "ready", lambda m: True)
    monkeypatch.setattr(P, "_sess", lambda part: FakeEnc() if part == "enc" else FakeDec())
    monkeypatch.setattr(cutout, "_u2net", lambda rgb, name: _disk_mask(rgb))


def _disk_mask(rgb):
    a = np.zeros((rgb.height, rgb.width), np.float32)
    yy, xx = np.mgrid[0:rgb.height, 0:rgb.width]
    a[np.hypot(xx - 150, yy - 100) < 60] = 1
    return a


def _foto() -> str:
    im = Image.new("RGB", (300, 200), (230, 230, 230))
    ImageDraw.Draw(im).ellipse((90, 40, 210, 160), fill=(200, 40, 40))
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    return base64.b64encode(buf.getvalue()).decode()


def test_preparazione_come_triposr(finto):
    x, shown, how = P.prepare(base64.b64decode(_foto()))
    assert x.shape == (1, 3, 512, 512) and 0 <= x.min() and x.max() <= 1
    # angolo = grigio 0,5 (sfondo), centro = il soggetto rosso
    assert abs(float(x[0, 0, 5, 5]) - 0.5) < 0.02
    assert x[0, 0, 256, 256] > 0.7 and x[0, 1, 256, 256] < 0.3
    assert how == "modello"


def test_oggetto_chiuso_alto_giusto_e_cache(finto):
    img = _foto()
    for base in ("piatto", "basetta"):
        m = S.build("oggetto3d", {"image": img, "height": 50, "base": base}, preview=True)
        for pt in m.parts:
            assert signed_volume(pt.mesh) > 0
        assert min(pt.mesh[0][:, 2].min() for pt in m.parts) == pytest.approx(0, abs=1e-6)
        expect = 50 if base == "piatto" else 50 + 1.7
        assert m.height == pytest.approx(expect, abs=0.3)
        assert m.process_set.get("enable_support") == "1"
        assert any("SPERIMENTALE" in n for n in m.notes)
    assert FakeEnc.calls == 1          # la parte lenta una volta sola per foto


def test_senza_modello_spiega_cosa_fare():
    with pytest.raises(ValueError, match="facoltativa"):
        S.build("oggetto3d", {"image": _foto()}, preview=True)
    r = TestClient(app).post("/api/fdm/retro/preview", json={"kind": "oggetto3d", "params": {"image": _foto()}})
    assert r.status_code == 422 and "facoltativa" in r.json()["detail"]


def test_api_stato_e_rimozione():
    c = TestClient(app)
    k = {k["id"]: k for k in c.get("/api/fdm/retro/kinds").json()["kinds"]}
    assert k["oggetto3d"]["model"] == "triposr" and "model" not in k["rilievo"]
    st = c.get("/api/models/triposr").json()
    assert st["ready"] is False and st["license"] == "MIT" and 400 < st["mb"] < 500
    assert c.get("/api/models/nessuno").status_code == 404
    # file finti presenti con la misura giusta = pronto; poi si tolgono
    cutout.MODELS_DIR.mkdir(parents=True)
    for name, _u, _s, size in OM.files("triposr"):
        with open(OM.path("triposr", name), "wb") as fh:
            fh.truncate(size)
    assert c.get("/api/models/triposr").json()["ready"] is True
    assert c.delete("/api/models/triposr").json()["ready"] is False
    assert not any(cutout.MODELS_DIR.iterdir())


def test_download_rifiuta_file_alterati(monkeypatch):
    import httpx

    body = b"non e' il modello"

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_bytes(self, _n):
            yield body

    monkeypatch.setattr(httpx, "stream", lambda *a, **k: Resp())
    monkeypatch.setitem(OM.MODELS, "prova", {"label": "prova", "license": "MIT", "files": [
        ("prova.onnx", "https://example.invalid/prova.onnx", "0" * 64, len(body))]})
    OM.download("prova")
    st = OM.state("prova")
    assert not st["ready"] and "SHA-256" in st["error"]
    assert not (cutout.MODELS_DIR / "prova.onnx").exists()
    # con lo SHA giusto il file resta
    monkeypatch.setitem(OM.MODELS, "prova", {"label": "prova", "license": "MIT", "files": [
        ("prova.onnx", "https://example.invalid/prova.onnx", hashlib.sha256(body).hexdigest(), len(body))]})
    OM.download("prova")
    assert OM.state("prova")["ready"]


def _closed(mesh) -> bool:
    f = np.asarray(mesh[1])
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _u, c = np.unique(e, axis=0, return_counts=True)
    return bool((c == 2).all())


def test_colori_dalla_foto_pezzi_chiusi_che_combaciano(finto):
    img = _foto()
    one = S.build("oggetto3d", {"image": img, "height": 50}, multicolor=False, preview=True)
    two = S.build("oggetto3d", {"image": img, "height": 50, "ncolors": "2"}, preview=True)
    assert len(one.parts) == 1 and not one.auto_colors
    assert sorted(pt.color for pt in two.parts) == [0, 1]
    for pt in two.parts:
        assert _closed(pt.mesh)
    # i due pezzi insieme fanno l'oggetto intero (niente buchi né doppioni)
    vol1 = signed_volume(one.parts[0].mesh)
    assert sum(signed_volume(pt.mesh) for pt in two.parts) == pytest.approx(vol1, rel=0.01)
    # il rosso sta sopra, il bianco sotto; colori mostrati presi dalla foto
    assert two.auto_colors
    z = {two.colors[pt.color]: pt.mesh[0][:, 2].mean() for pt in two.parts}
    red = max(z, key=lambda h: int(h[1:3], 16) - int(h[3:5], 16))
    assert z[red] == max(z.values())
    assert any("colori" in n.lower() for n in two.notes)


def test_colori_scelti_da_me_e_basetta(finto):
    cols = ["#ffffff", "#ff0000", "#00ff00", "#0000ff"]
    m = S.build("oggetto3d", {"image": _foto(), "height": 40, "palette": "miei", "base": "basetta"},
                colors=cols, preview=True)
    assert m.colors == cols and not m.auto_colors
    names = [pt.name for pt in m.parts]
    assert "Basetta" in names and len(m.parts) == 3
    for pt in m.parts:
        assert _closed(pt.mesh)


def test_kinds_dice_quanti_colori_mostrare():
    k = {k["id"]: k for k in TestClient(app).get("/api/fdm/retro/kinds").json()["kinds"]}
    assert k["oggetto3d"]["colors_field"] == "ncolors" and len(k["oggetto3d"]["colors"]) == 4
    assert "colors_field" not in k["sagoma"]


class CenteredDec(FakeDec):
    """Sfera centrata (TripoSR mette il soggetto al centro)."""

    def run(self, _o, feed):
        p = feed["points"]
        r = np.linalg.norm(p, axis=1)
        col = np.where(p[:, 2:3] > 0, [0.8, 0.1, 0.1], [0.95, 0.95, 0.95]).astype(np.float32)
        return [np.where(r < 0.4, 1000.0, 1e-3).astype(np.float32), col * 0 + 0.9]


def test_camera_allineata_alla_sagoma_della_foto(finto, monkeypatch):
    monkeypatch.setattr(P, "_sess", lambda part: FakeEnc() if part == "enc" else CenteredDec())
    data = base64.b64decode(_foto())
    tri, _png, _how = P.triplane(data)
    photo, mask = P.photo_of(data)
    assert photo.shape[:2] == mask.shape and mask.any()
    g, col = P.fields_grid(tri, 64)
    lg = P.log_field(g)
    d, du, dv, s = P.fit_camera(lg, mask)
    assert s > 0.85 and 1.2 <= d <= 2.45
    # colori divisi sulla foto: disco rosso = etichetta 1, fuori = -1
    pal = np.array([[240, 240, 240], [200, 40, 40]], np.float32)
    plab = P.photo_labels(photo, mask, pal)
    assert set(np.unique(plab)) <= {-1, 0, 1} and (plab == 1).sum() > 0.8 * (plab >= 0).sum()
    # sul davanti la superficie prende l'etichetta della foto; dietro -1 (decide il modello)
    lab = P.labels_on_front(lg, (d, du, dv, s), plab)
    band = np.abs(lg) < 1.5
    x = np.argwhere(band)[:, 0]
    assert (lab[x > 64 * 0.7] == 1).mean() > 0.8
    assert (lab[x < 64 * 0.3] == -1).all()


def test_rosso_in_ombra_resta_rosso_e_righe_nere_fuori_dal_retro():
    """2026-11-24 (costume rosso e blu con ragnatela nera, foto dell'utente):
    il rosso in ombra finiva nel nero, il nero si mangiava il blu e restavano
    due rossi (uno agganciato all'arancione); sul retro la ragnatela diventava
    una macchia nera."""
    rng = np.random.default_rng(0)
    img = np.zeros((200, 200, 3), np.float32)
    img[:] = (240, 20, 20)                                   # rosso in luce
    img[:, 100:] = (110, 10, 12)                             # rosso in ombra
    img[140:] = (10, 50, 140)                                # gambe blu
    img[20:60, 40:70] = (235, 235, 238)                      # occhio bianco (3 x 4 mm)
    for x in range(10, 200, 25):
        img[:140, x:x + 2] = (20, 8, 10)                      # ragnatela nera sottile
    img += rng.normal(0, 3, img.shape)
    px = np.clip(img, 0, 255).reshape(-1, 3)
    pal = P.distinct_palette(px, 4)
    lab = P._lab(pal)
    hexes = cutout.hex_colors(P.snap_filaments(P.shown_colors(img, P.assign(px, pal).reshape(200, 200), pal)))
    assert sorted(hexes) == sorted(["#ffffff", "#c12e1f", "#0a2989", "#000000"]), hexes
    red = int(np.argmax(lab[:, 1]))
    assert P.assign(np.array([[110, 10, 12]], np.float32), pal)[0] == red
    labels = P.assign(px, pal).reshape(200, 200)
    black = hexes.index("#000000")
    assert P.line_colors(labels, mm_px=0.1, line_mm=1.4) == (black,)
