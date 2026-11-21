"""Simulazione del pezzo finito CNC (services/cnc/simulate.py)."""

import base64
import io

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.services.cnc import simulate as S

SQUARE = """G90
G0 Z5
G0 X0 Y0
G1 Z-3 F100
G1 X40 Y0 F500
G1 X40 Y40
G1 X0 Y40
G1 X0 Y0
G0 Z5
"""


def test_segments_only_below_zero():
    segs = S.cut_segments("G90\nG0 X0 Y0 Z5\nG1 X10 Y0 Z5\nG1 Z-1\nG1 X20\n")
    # il G1 sopra lo zero non conta; la discesa e il tratto sotto si'
    assert len(segs) == 2
    assert all(min(a[2], b[2]) < 0 for a, b in segs)


def test_square_cut_through_frees_one_piece():
    res = S.simulate(SQUARE, tool_d=3.0, thickness=3.0)
    assert res["deepest_mm"] == 3.0
    assert res["pieces"] == 1             # il quadrato dentro si stacca
    assert res["through_pct"] > 0
    img = Image.open(io.BytesIO(base64.b64decode(res["png"])))
    assert img.width > 100


def test_not_through_keeps_piece_attached():
    res = S.simulate(SQUARE, tool_d=3.0, thickness=6.0)
    assert res["pieces"] == 0 and res["through_pct"] == 0


def test_vbit_groove_is_v_shaped():
    g = "G90\nG0 X0 Y10 Z1\nG1 Z-1 F100\nG1 X40 F300\n"
    res = S.simulate_steps([(g, 6.0, 90.0)], thickness=5)
    assert res["deepest_mm"] == 1.0
    assert res["pieces"] == 0


def test_arcs_are_followed():
    g = "G90\nG0 X10 Y0 Z1\nG1 Z-2 F100\nG2 X10 Y0 I-10 J0 F300\n"
    res = S.simulate(g, tool_d=2, thickness=2)
    assert res["pieces"] == 1             # cerchio passante: il disco si stacca


def test_api_uses_job_tool():
    with TestClient(main.app) as c:
        job = c.post("/api/cnc/pcb/job", json={"machine_id": "genmitsu_3018_rex", "width": 60,
                                                "height": 40}).json()
        r = c.post("/api/cnc/simulate", json={"steps": [{"job_id": job["job_id"]}]})
        assert r.status_code == 200
        assert r.json()["png_b64"]
        assert c.post("/api/cnc/simulate", json={"steps": [{"job_id": "nope"}]}).status_code == 404
