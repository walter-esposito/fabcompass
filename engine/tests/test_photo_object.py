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
        return [np.where(r < 0.4, 1000.0, 1e-3).astype(np.float32), np.zeros((len(p), 3), np.float32)]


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
        v, f = m.parts[0].mesh
        assert signed_volume((v, f)) > 0
        assert v[:, 2].min() == pytest.approx(0, abs=1e-6)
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
