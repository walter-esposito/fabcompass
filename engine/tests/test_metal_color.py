"""Colori sul metallo con il laser MOPA (laser/metal_color.py, 2026-12-11)."""

import base64
import io
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.services.laser import metal_color as MC


def _img() -> str:
    im = Image.new("RGBA", (300, 200), (255, 255, 255, 255))
    d = ImageDraw.Draw(im)
    d.ellipse((10, 10, 150, 150), fill=(230, 180, 30, 255))
    d.rectangle((160, 40, 290, 190), fill=(40, 60, 200, 255))
    d.rectangle((0, 170, 40, 199), fill=(0, 0, 0, 0))          # trasparente: metallo
    b = io.BytesIO()
    im.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


COLS = [{"name": "oro", "color": "#D4A017", "power": 40, "speed": 500, "freq": 200, "pulse": 200, "interval": 0.01},
        {"name": "blu", "color": "#2840B0", "power": 40, "speed": 150, "freq": 100, "pulse": 200, "interval": 0.01}]


def test_griglia():
    g = MC.check_grid({})
    cells = MC.grid_cells(g)
    assert len(cells) == 25 and cells[0]["id"] == "A1" and cells[-1]["id"] == "E5"
    assert cells[6]["speed"] == 300 and cells[6]["freq"] == 100        # B2
    g2 = MC.check_grid({"rows": "pulse", "row_values": [50, 200], "col_values": [40, 400], "speed": 800})
    assert [c["pulse"] for c in MC.grid_cells(g2)] == [50, 50, 200, 200]
    with pytest.raises(ValueError):
        MC.check_grid({"row_values": list(range(100, 900, 100)), "col_values": list(range(10, 90, 10))})
    with pytest.raises(ValueError, match="impulso"):
        MC.check_grid({"rows": "pulse", "row_values": [1, 600]})
    cv, layers = MC.grid_layers(g)
    assert len(layers) == 26 and layers[0][0] == "scritte"
    assert all(m.any() for _n, _c, _p, m in layers)


def test_immagine_a_livelli():
    data = base64.b64decode(_img())
    cv, layers, prev = MC.image_layers(data, 30.0, COLS)
    names = [n for n, *_ in layers]
    assert names == ["oro", "blu"]
    m_oro, m_blu = layers[0][3], layers[1][3]
    assert not (m_oro & m_blu).any()
    # bianco e trasparente restano metallo
    assert (m_oro | m_blu).mean() < 0.8
    assert prev.shape[:2] == m_oro.shape
    z = zipfile.ZipFile(io.BytesIO(MC.build_zip(cv, layers, prev)))
    assert {"disegno.svg", "parametri.csv", "LEGGIMI.txt", "anteprima.png"} <= set(z.namelist())
    assert z.read("disegno.svg").decode().count("<g id=") == 2
    csv = z.read("parametri.csv").decode("utf-8-sig")
    assert "00 oro;#D4A017" in csv and "01 blu;#2840B0" in csv


def test_api_solo_mopa_e_tavolozza(tmp_path, monkeypatch):
    from app import config, main
    monkeypatch.setattr(config, "LASER_COLORS_PATH", tmp_path / "laser_colors.json")
    c = TestClient(main.app)
    assert c.get("/api/laser/metalcolor/palette", params={"machine_id": "mecpow_x5pro"}).status_code == 422
    r = c.put("/api/laser/metalcolor/palette", json={"machine_id": "commarker_b4_mopa", "colors": COLS})
    assert r.status_code == 200 and [x["name"] for x in r.json()["colors"]] == ["oro", "blu"]
    assert c.get("/api/laser/metalcolor/palette", params={"machine_id": "commarker_b4_mopa"}).json()["colors"][1]["freq"] == 100
    r = c.post("/api/laser/metalcolor/preview", json={"machine_id": "commarker_b4_mopa", "image_b64": _img(),
                                                       "width": 30, "colors": COLS})
    assert r.status_code == 200 and len(r.json()["layers"]) == 2
    r = c.post("/api/laser/metalcolor/grid.zip", json={"machine_id": "commarker_b4_mopa", "grid": {}})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    bad = {**COLS[0], "pulse": 900}
    assert c.put("/api/laser/metalcolor/palette", json={"machine_id": "commarker_b4_mopa", "colors": [bad]}).status_code == 422
