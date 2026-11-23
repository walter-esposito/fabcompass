"""Stencil (2026-11-23, services/fdm/stencil.py): motivi di Natale, fiori,
Pasqua e Halloween per FDM e laser. Il foglio deve restare un pezzo unico:
le parti interne si tengono con i ponticelli."""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy import ndimage

from app.main import app
from app.services.fdm import signs3d as S
from app.services.fdm import stencil as ST


def params(**kw):
    base = {"width": 100, "height": 100, "margin": 10}
    base.update(kw)
    return S.parse_fields(S.KINDS["stencil"]["fields"], base)


def pieces(mask):
    return ndimage.label(mask)[1]


@pytest.mark.parametrize("theme,mid", [(t, m) for t, (_n, items) in ST.THEMES.items()
                                       for m, _l, _f in items])
def test_ogni_motivo_da_un_foglio_in_un_pezzo(theme, mid):
    _cv, material, holes, _notes = ST.layout(params(theme=theme, **{"motif_" + theme: mid}), 0.3)
    assert holes.any(), "il motivo deve fare dei buchi"
    assert pieces(material) == 1, "nessuna parte di foglio deve cadere"
    assert not (material & holes).any()


def test_ponticelli_tengono_le_isole():
    cv = S.Canvas(60, 60, 0.2, margin=2)
    sheet = cv.rect(-30, -30, 30, 30)
    ring = cv.ellipse(0, 0, 20) & ~cv.ellipse(0, 0, 10)      # il buco e' un anello
    material = sheet & ~ring
    assert pieces(material) == 2                              # il disco centrale cadrebbe
    out, n = ST.bridge(material, ring, 2.0, 0.2)
    assert pieces(out) == 1 and n >= 1
    # i ponticelli stanno solo dentro il buco
    assert not (out & ~sheet).any()


def test_scritta_e_motivi_ripetuti():
    _cv, material, holes, notes = ST.layout(params(theme="natale", layout="misti", size=20,
                                                  text="Buon Natale", width=150, height=150), 0.3)
    assert pieces(material) == 1
    # piu' motivi separati: tanti buchi
    assert pieces(holes) > 12
    assert any("ponticell" in n for n in notes)


def test_foglio_troppo_piccolo():
    with pytest.raises(ValueError, match="troppo piccolo"):
        ST.layout(params(width=50, height=50, margin=20), 0.3)


def test_api_fdm_e_laser():
    c = TestClient(app)
    kinds = {k["id"]: k for k in c.get("/api/fdm/retro/kinds").json()["kinds"]}
    assert "stencil" in kinds and kinds["stencil"]["group"] == "Stencil e decorazioni"
    r = c.post("/api/fdm/retro/preview", json={"kind": "stencil", "params": {
        "theme": "halloween", "motif_halloween": "zucca", "width": 80, "height": 80}})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["height_mm"] == pytest.approx(1.2, abs=0.05)
    assert 78 < j["width_mm"] < 82
    lk = {k["id"]: k for k in c.get("/api/laser/ideas/kinds").json()["kinds"]}
    assert lk["stencil"]["material"] == "cartoncino"   # proposto quando si sceglie l'idea
    r = c.post("/api/laser/ideas/preview", json={"kind": "stencil", "material": "cartoncino",
                                                  "params": {"theme": "fiori", "motif_fiori": "margherita",
                                                             "width": 100, "height": 100}})
    assert r.status_code == 200, r.text
    assert any("cartoncino" in n for n in r.json()["notes"])


def _png_b64(img) -> str:
    import base64
    import io
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def test_la_tua_immagine():
    from PIL import Image, ImageDraw
    im = Image.new("L", (400, 300), 245)
    d = ImageDraw.Draw(im)
    d.ellipse((40, 40, 260, 260), fill=20)          # disco scuro con un buco chiaro dentro
    d.ellipse((120, 120, 180, 180), fill=245)
    d.rectangle((290, 60, 370, 240), fill=20)
    img = _png_b64(im)
    for lay in ("singolo", "ripetuto"):
        _cv, material, holes, notes = ST.layout(params(theme="immagine", image=img, layout=lay,
                                                      size=30, width=120, height=120), 0.3)
        assert pieces(material) == 1        # il buco chiaro dentro il disco resta attaccato
        assert pieces(holes) >= 2
    with pytest.raises(ValueError, match="immagine"):
        ST.layout(params(theme="immagine"), 0.3)


def test_altezza_delle_lettere():
    def text_rows(size, w=150):
        cv, _m, holes, notes = ST.layout(params(theme="fiori", text="CIAO", text_size=size,
                                                width=w, height=150), 0.3)
        # ultima fascia di righe con buchi, dal basso: sono le lettere
        r = np.flatnonzero(holes.any(axis=1))
        top = len(r) - 1
        while top > 0 and r[top - 1] == r[top] - 1:
            top -= 1
        return (r[-1] - r[top] + 1) * 0.3, notes
    small, _ = text_rows(10)
    big, notes = text_rows(30)
    assert big > 2 * small
    assert not any("non ci sta" in n for n in notes)
    _h, notes = text_rows(60, w=80)
    assert any("non ci sta" in n for n in notes)
