"""Miniature nel G-code (schermo della stampante, es. Snapmaker U1):
OrcaSlicer da riga di comando non le disegna (2026-11-15)."""
import base64
import io
import os
import re

import numpy as np
import pytest
from PIL import Image

from app import main as main_mod
from app.services.fdm import pipeline, thumbnails as th

_BLOCK = re.compile(r"; thumbnail begin (\d+)x(\d+) (\d+)\n((?:; .*\n)+?); thumbnail end")


def _gcode(tmp_path, header=True, spec="48x48/PNG, 300x300/PNG"):
    """Piastra 40x20 grigia (T0) con un quadrato rosso sopra (T1)."""
    out = []
    if header:
        out += ["; HEADER_BLOCK_START", "; total layer number: 3", "; HEADER_BLOCK_END", ""]
    out += ["G90", "M83", ";TYPE:Skirt", "G1 X0 Y0 Z0.2 F3000", "G1 X200 Y0 E5",
            ";TYPE:Outer wall", "T0"]
    for z in (0.2, 0.4, 0.6):
        out.append(f"G1 X0 Y0 Z{z}")
        for y in np.arange(0, 20.01, 0.4):
            out += [f"G1 X0 Y{y:.2f}", f"G1 X40 Y{y:.2f} E0.5"]
    out += ["T1", "G1 X15 Y5 Z0.8"]
    for y in np.arange(5, 15.01, 0.4):
        out += [f"G1 X15 Y{y:.2f}", f"G1 X25 Y{y:.2f} E0.2"]
    out += ["; CONFIG_BLOCK_START", "; filament_colour = #C0C0C0;#FF0000",
            f"; thumbnails = {spec}", "; CONFIG_BLOCK_END"]
    p = tmp_path / "plate_1.gcode"
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    return p


def _thumbs(text):
    res = {}
    for m in _BLOCK.finditer(text):
        b64 = "".join(l[2:] for l in m.group(4).splitlines())
        assert len(b64) == int(m.group(3))
        res[(int(m.group(1)), int(m.group(2)))] = Image.open(io.BytesIO(base64.b64decode(b64)))
    return res


def test_misure_dal_profilo():
    assert th.requested_sizes("48x48/PNG, 300x300/PNG") == [(48, 48, "PNG"), (300, 300, "PNG")]
    assert th.requested_sizes("230x110/PNG") == [(230, 110, "PNG")]
    assert th.requested_sizes("96x96/QOI, 200x200/JPG") == [(200, 200, "JPG")]


def test_miniature_inserite_dopo_intestazione(tmp_path):
    p = _gcode(tmp_path)
    before = p.read_text()
    assert th.add_thumbnails(p) == [(48, 48), (300, 300)]
    text = p.read_text()
    assert text.index("; HEADER_BLOCK_END") < text.index("; THUMBNAIL_BLOCK_START") \
        < text.index("G90")
    # il resto del file e' identico
    assert text[text.index("G90"):] == before[before.index("G90"):]
    assert text.startswith(before[:before.index("; HEADER_BLOCK_END")])
    ims = _thumbs(text)
    assert set(ims) == {(48, 48), (300, 300)}
    big = np.array(ims[(300, 300)].convert("RGBA"))
    a = big[..., 3] > 0
    # disegnato il pezzo, non la skirt lunga 200 mm: occupa buona parte
    assert 0.15 < a.mean() < 0.9
    # entrambi i colori dei filamenti presenti
    rgb = big[a][:, :3].astype(int)
    red = (rgb[:, 0] > 150) & (rgb[:, 1] < 80)
    grey = (abs(rgb[:, 0] - rgb[:, 1]) < 12) & (rgb[:, 0] > 90)
    assert red.sum() > 200 and grey.sum() > 2000
    # seconda volta: niente doppioni
    assert th.add_thumbnails(p) is None
    assert p.read_text().count("thumbnail begin") == 2


def test_formato_non_quadrato_e_senza_intestazione(tmp_path):
    p = _gcode(tmp_path, header=False, spec="230x110/PNG")
    assert th.add_thumbnails(p) == [(230, 110)]
    text = p.read_text()
    assert text.startswith("; THUMBNAIL_BLOCK_START")
    assert _thumbs(text)[(230, 110)].size == (230, 110)


def test_mai_bloccante(tmp_path):
    p = tmp_path / "vuoto.gcode"
    p.write_text("; HEADER_BLOCK_END\nG28\nG1 X10 Y10\n", encoding="utf-8")
    before = p.read_bytes()
    assert th.safe_add_thumbnails(p) is None          # niente estrusioni
    assert p.read_bytes() == before
    assert th.safe_add_thumbnails(tmp_path / "manca.gcode") is None


ORCA = os.environ.get("ORCASLICER_PATH", "")


@pytest.mark.skipif(not (ORCA and os.path.exists(ORCA)),
                    reason="OrcaSlicer assente (impostare ORCASLICER_PATH)")
def test_e2e_u1_portachiavi_con_miniatura(tmp_path):
    body = main_mod.CoasterPreviewParamsIn(
        text="CIAO", diameter=60, thickness=3, emboss=1, hole=0,
        color=True, mode="rilievo", base_color="#e0e0e0", feature_color="#cc0000")
    data = base64.b64decode(main_mod.fdm_coaster_preview(body)["color_3mf_b64"])
    f = tmp_path / "coaster.3mf"
    f.write_bytes(data)
    res = pipeline.generate(f, main_mod.MACHINES["snapmaker_u1"])
    text = open(res["gcode_path"], encoding="utf-8", errors="replace").read()
    ims = _thumbs(text)
    assert set(ims) == {(48, 48), (300, 300)}
    big = np.array(ims[(300, 300)].convert("RGBA"))
    rgb = big[big[..., 3] > 0][:, :3].astype(int)
    assert ((rgb[:, 0] > 130) & (rgb[:, 1] < 60)).sum() > 300   # scritta rossa
    # la preview (strati, ingombro) non cambia
    assert res["preview"]["bounds"]["width"] < 64


# --- portachiavi: riempimento, disco dritto (2026-11-15) -------------------

def test_disco_con_lati_sugli_assi():
    """OrcaSlicer gira il pezzo verso il rettangolo d'ingombro minimo: col
    vertice sull'asse X il tondo usciva ruotato di 42,5 gradi."""
    from app.services.fdm import coaster3d
    L = coaster3d._layout(coaster3d.CoasterParams(text="AB", diameter=60, hole=0))
    xs = sorted(x for x, _ in L.outer)
    assert xs[-1] == pytest.approx(30.0, abs=1e-6)
    assert xs[-2] == pytest.approx(30.0, abs=1e-6)     # un lato, non un vertice
    assert xs[0] == pytest.approx(-30.0, abs=1e-6)


def _post(body):
    from fastapi.testclient import TestClient
    return TestClient(main_mod.app).post("/api/fdm/coaster/preview", json=body)


def test_riempi_portachiavi_ingrandisce():
    r = _post({"text": "LUCA", "diameter": 50, "hole": 6, "hole_auto": True, "fill": True})
    assert r.status_code == 200, r.text
    s = r.json()["sizes"]
    assert s["font"] > 8 and "small_details" not in s
    # senza riempimento: misure di partenza, niente avvisi inventati
    r = _post({"text": "LUCA", "diameter": 50, "hole": 6, "hole_auto": True, "fill": False})
    assert r.json()["sizes"] == {"font": 5.0}
    assert "sizes" not in _post({"text": "LUCA", "diameter": 50}).json()


def test_riempi_qr_e_avviso_ugello():
    url = "https://www.youtube.com/@waltermakerlab"
    r = _post({"text": "SCAN ME!", "qr": url, "diameter": 80, "hole": 6,
               "hole_auto": True, "text_pos": "sotto", "fill": True})
    assert r.status_code == 200, r.text
    s = r.json()["sizes"]
    assert s["qr_cell"] >= 1.3 and "0,4 mm" in s["small_details"]
    # pezzo grande: quadratini abbastanza grossi per lo 0,4
    r = _post({"text": "SCAN ME!", "qr": url, "diameter": 120, "hole": 6,
               "hole_auto": True, "text_pos": "sotto", "fill": True})
    s = r.json()["sizes"]
    assert s["qr_cell"] >= 1.9 and "small_details" not in s
    # troppo grande per il pezzo cosi' com'e': il riempimento rimpicciolisce
    r = _post({"qr": url, "qr_cell": 3, "diameter": 50, "hole": 0, "fill": True})
    assert r.status_code == 200 and r.json()["sizes"]["qr_cell"] < 1.4


def test_riempi_solo_logo():
    im = Image.new("RGB", (100, 100), "white")
    im.paste((0, 0, 0), (20, 20, 80, 80))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    r = _post({"text": "", "logo_b64": b64, "diameter": 80, "hole": 6,
               "hole_auto": True, "fill": True})
    assert r.status_code == 200, r.text
    assert r.json()["sizes"]["logo_size"] > 40
