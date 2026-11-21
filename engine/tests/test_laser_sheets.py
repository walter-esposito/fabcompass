"""Cassa laser sul piano della macchina (piu' fogli) + anteprima incisioni
senza righine chiare + riempimento inclinato al verso giusto."""

import io
import re

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.services.laser import boxgen as B
from app.services.laser import raster as R

client = TestClient(app)

BIG = dict(width=120, depth=90, height=50, thickness=3, kerf=0.1, lid=True,
           dividers=2, dividers_horiz=2)


def _polys(svg):
    out = []
    for d in re.findall(r' d="([^"]+)"', svg):
        n = [float(v) for v in d.replace("M", " ").replace("L", " ").replace("Z", " ").split()]
        out.append(np.array(list(zip(n[0::2], n[1::2]))))
    return out


def _area(p):
    x, y = p[:, 0], p[:, 1]
    return abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2


@pytest.mark.parametrize("bed", [(200, 200), (600, 600), (300, 180)])
def test_fogli_dentro_il_piano_senza_sovrapposizioni(bed):
    p = B.BoxParams(**BIG)
    sheets = B.layout_sheets(p, *bed)
    names = [n for sh in sheets for n in sh["panels"]]
    ref = [n for n, *_ in B._panels(p)]
    assert sorted(names) == sorted(ref)                  # ogni pannello una volta
    for sh in sheets:
        assert sh["width_mm"] <= bed[0] + 1e-6 and sh["height_mm"] <= bed[1] + 1e-6
        polys = _polys(sh["svg"])
        boxes = [(q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max()) for q in polys]
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def test_piano_grande_un_foglio_piano_piccolo_piu_fogli():
    p = B.BoxParams(**BIG)
    assert len(B.layout_sheets(p, 600, 600)) == 1
    assert len(B.layout_sheets(p, 200, 200)) >= 2


def test_pannelli_girati_non_cambiano_forma():
    p = B.BoxParams(**BIG)
    ref = {}
    for n, x, y, pw, ph in B._panels(p):
        ref[n] = _area(np.array(B._panel_points(B._path_d(n, x, y, pw, ph, p))))
    for sh in B.layout_sheets(p, 200, 200):
        for n, poly in zip(sh["panels"], _polys(sh["svg"])):
            assert _area(poly) == pytest.approx(ref[n], rel=1e-4)


def test_pezzo_troppo_grande_422_chiaro():
    r = client.post("/api/laser/box", json=dict(width=260, depth=90, height=50, thickness=3,
                                                 machine_id="makera_z1pro_laser"))
    assert r.status_code == 422
    assert "non sta sul piano" in r.json()["detail"]


def test_api_anteprima_e_lavori_per_foglio():
    body = dict(BIG, machine_id="makera_z1pro_laser")
    r = client.post("/api/laser/box", json=body)
    assert r.status_code == 200
    sheets = r.json()["sheets"]
    assert len(sheets) >= 2 and all(s["labels"] for s in sheets)
    r = client.post("/api/laser/box/job", json=body)
    assert r.status_code == 201
    ids = r.json()["job_ids"]
    assert len(ids) == len(sheets) and r.json()["job_id"] == ids[0]
    for jid in ids:
        b = client.get(f"/api/laser/jobs/{jid}").json()["preview"]["bounds"]
        assert b["max_x"] <= 200 + 1e-6 and b["max_y"] <= 200 + 1e-6
        assert b["min_x"] >= -1e-6 and b["min_y"] >= -1e-6
    # senza macchina: piattina di sempre
    r = client.post("/api/laser/box", json=BIG)
    assert r.status_code == 200 and "sheets" not in r.json()


@pytest.mark.parametrize("angle", [0, 45, 90])
def test_anteprima_riempimento_pieno_uniforme(angle):
    m = np.ones((400, 700), bool)
    rows = R.mask_to_rows(m, 0.1, 0, 40, 60, 3000, angle)
    a = np.asarray(Image.open(io.BytesIO(R.program_png(R.Program([R.RasterOp(rows)])))).convert("L"), float)
    h, w = a.shape
    c = a[h // 2 - 80:h // 2 + 80, w // 2 - 150:w // 2 + 150]
    assert c.std() < 1.0          # prima: righine chiare a intervalli regolari


@pytest.mark.parametrize("angle", [30, 45, 90])
def test_riempimento_inclinato_copre_la_forma(angle):
    L = np.zeros((300, 500), bool)
    L[:, :100] = True
    L[200:, :] = True
    rows = R.mask_to_rows(L, 0.1, 0, 30, 60, 3000, angle)
    x0, y0, x1, y1 = R.Program([R.RasterOp(rows)]).bounds()
    assert (x1 - x0) == pytest.approx(50, abs=0.3) and (y1 - y0) == pytest.approx(30, abs=0.3)
    A = R._raster_power(R.Program([R.RasterOp(rows)]), 0, 30, 500, 300, 10.0) > 0
    assert (A == L).mean() > 0.99
