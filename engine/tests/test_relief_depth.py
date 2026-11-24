"""Rilievo con la profondità stimata (2026-11-23, services/depth.py):
FDM "rilievo" e CNC "rilievo". Il modello vero non gira nei test
(conftest: cupola finta al centro)."""

import base64
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.main import app
from app.services import depth
from app.services.fdm import cutout
from app.services.fdm import signs3d as S
from app.services.fdm.photo3d import signed_volume


def _photo(dark_subject=True) -> Image.Image:
    """Soggetto scuro su fondo chiaro: con la luminosità diventerebbe una fossa."""
    im = Image.new("RGB", (300, 200), (225, 230, 235))
    ImageDraw.Draw(im).ellipse((90, 40, 210, 160), fill=(20, 40, 160) if dark_subject else (250, 250, 250))
    return im


def _b64(im: Image.Image) -> str:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def test_modello_fissato_e_leggero():
    url = cutout.MODEL_URLS[depth.MODEL]
    assert "depth-anything-v2-small" in url and "model_int8.onnx" in url
    assert "/resolve/main/" not in url          # revisione fissata
    assert cutout.MODEL_MB[depth.MODEL] < 40


def test_profondita_contro_luminosita():
    im = _photo()
    h, how, _n = depth.heights(im, 150, 100, source="profondita", detail=0)
    assert how == "profondita"
    assert h[50, 75] > 0.8 and h[5, 5] < 0.2         # il soggetto (vicino) sta in alto
    lum, how, _n = depth.heights(im, 150, 100, source="luce")
    assert how == "luce"
    assert lum[50, 75] < lum[5, 5]                   # con la luce il soggetto scuro va giù


def test_senza_modello_si_usa_la_luce(monkeypatch):
    monkeypatch.setattr(depth, "estimate", lambda img: (_ for _ in ()).throw(OSError("offline")))
    h, how, notes = depth.heights(_photo(), 150, 100)
    assert how == "luce"
    assert any("27 MB" in n for n in notes)


def test_solo_il_soggetto(monkeypatch):
    def fake_u2net(rgb, name):
        a = np.zeros((rgb.height, rgb.width), np.float32)
        a[40:160, 90:210] = 1
        return a
    monkeypatch.setattr(cutout, "_u2net", fake_u2net)
    h, _how, _n = depth.heights(_photo(), 150, 100, subject=True, smooth=0)
    assert h[:10].max() < 0.05 and h[:, :20].max() < 0.05     # sfondo piatto
    assert h[50, 75] > 0.8


def test_fdm_rilievo_chiuso_e_misure():
    for frame in ("no", "si"):
        m = S.build("rilievo", {"image": _b64(_photo()), "width": 90, "relief": 5, "base": 2,
                                "frame": frame}, preview=True)
        verts, faces = m.parts[0].mesh
        assert signed_volume((verts, faces)) > 0
        assert m.width == pytest.approx(90, abs=1)
        assert m.depth == pytest.approx(60, abs=1)
        assert m.height == pytest.approx(7, abs=0.05)
        assert m.image_png.startswith(b"\x89PNG")
        assert any("Profondità stimata" in n for n in m.notes)


def test_fdm_rilievo_a_colori(monkeypatch):
    """2026-11-24: i colori della foto diventano pezzi del rilievo (colonne dal
    fondo alla cima), chiusi, che non si sovrappongono e rifanno il volume."""
    monkeypatch.setattr(depth, "estimate", lambda img: (_ for _ in ()).throw(OSError("offline")))
    common = {"image": _b64(_photo()), "width": 90, "relief": 5, "base": 2}
    one = S.build("rilievo", common, preview=True)
    assert len(one.parts) == 1
    m = S.build("rilievo", {**common, "ncolors": "2"}, preview=True)
    assert len(m.parts) == 2 and {p.color for p in m.parts} == {0, 1}
    vols = [signed_volume(p.mesh) for p in m.parts]
    assert all(v > 0 for v in vols)
    assert sum(vols) == pytest.approx(signed_volume(one.parts[0].mesh), rel=0.01)
    # il colore principale (il fondo, il più esteso) è il chiaro; l'ovale è blu scuro
    main = m.parts[int(np.argmax(vols))]
    assert m.colors[main.color] in ("#ffffff", "#d1d3d5", "#a6a9aa")
    other = m.parts[int(np.argmin(vols))]
    v = np.asarray(other.mesh[0])
    # l'ovale sta al centro (90 x 60 mm, ellisse 30-70% x 20-80%)
    assert 25 < v[:, 0].mean() < 65 and 15 < v[:, 1].mean() < 45
    # parte poco sotto la superficie del fondo (2 mm) e arriva in cima
    assert v[:, 2].min() == pytest.approx(2 - 0.6, abs=0.05)
    assert m.auto_colors


def test_fdm_rilievo_api_e_foto_mancante():
    c = TestClient(app)
    kinds = {k["id"]: k for k in c.get("/api/fdm/retro/kinds").json()["kinds"]}
    assert kinds["rilievo"]["group"] == "Dalle foto"
    r = c.post("/api/fdm/retro/preview", json={"kind": "rilievo", "params": {"image": _b64(_photo())}})
    assert r.status_code == 200, r.text
    r = c.post("/api/fdm/retro/preview", json={"kind": "rilievo", "params": {}})
    assert r.status_code == 400 or r.status_code == 422


def test_cnc_rilievo_segue_la_profondita():
    c = TestClient(app)
    fields = {f["key"]: f for k in c.get("/api/cnc/ideas/kinds").json()["kinds"] if k["id"] == "rilievo"
              for f in k["fields"]}
    assert fields["source"]["default"] == "profondita"
    assert fields["light"]["show_if"] == {"source": ["luce"]}
    for src in ("profondita", "luce"):
        r = c.post("/api/cnc/ideas/job", json={"kind": "rilievo", "params": {
            "image": _b64(_photo()), "width": 60, "depth": 2, "source": src},
            "machine_id": "genmitsu_3018_rex"})
        assert r.status_code == 201, r.text
