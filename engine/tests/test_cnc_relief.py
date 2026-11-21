"""Rilievo 3D CNC (services/cnc/relief.py + idea 'rilievo')."""

import base64
import io

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import main
from app.services.cnc import relief as R


def test_tool_never_gouges_the_surface():
    rng = np.random.default_rng(3)
    depth = np.clip(rng.normal(1.5, 0.8, (120, 160)), 0, 3).astype(np.float32)
    tip, g = R.tool_heights(depth, 0.1, 3.175, 0.1)
    surface = -depth
    r = int(np.ceil(3.175 / 2 / g))
    # la punta piatta non scende sotto nessun punto della superficie sotto il disco
    for (i, j) in [(30, 40), (60, 80), (90, 120)]:
        win = surface[i - r:i + r + 1, j - r:j + r + 1]
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
        inside = np.hypot(xx, yy) * g <= 3.175 / 2
        assert tip[i, j] >= win[inside].max() - 1e-5


def test_relief_moves_cover_depth():
    depth = np.zeros((100, 100), np.float32)
    depth[30:70, 30:70] = 2.0
    mv, info = R.relief_moves(depth, 0.2, 0.0, 20.0, 3.175, 800, 200, 1.0, 0.5)
    zs = [m.z for m in mv if m.g == "G1" and m.z is not None]
    assert min(zs) < -1.9 and info["levels"] >= 2 and info["rows"] > 10


def _photo() -> str:
    img = Image.new("L", (200, 150), 40)
    ImageDraw.Draw(img).ellipse((50, 15, 150, 135), fill=220)
    b = io.BytesIO()
    img.convert("RGB").save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


def test_relief_idea_job():
    with TestClient(main.app) as c:
        r = c.post("/api/cnc/ideas/job", json={"kind": "rilievo", "params": {"image": _photo(), "width": 60,
                                                                               "depth": 2, "border": "rettangolo"},
                                               "machine_id": "genmitsu_3018_rex"})
        assert r.status_code == 201
        what = r.json()["steps"][0]["what"]
        assert any("rilievo 3D" in w for w in what) and any("ritaglio" in w for w in what)
        bad = c.post("/api/cnc/ideas/job", json={"kind": "rilievo", "params": {"image": _photo(), "depth": 20,
                                                                                 "thickness": 10},
                                                 "machine_id": "genmitsu_3018_rex"})
        assert bad.status_code == 422
