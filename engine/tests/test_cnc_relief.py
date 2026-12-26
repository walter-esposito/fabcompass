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


def test_le_discese_in_rapido_non_toccano_mai_il_legno():
    """Si rifà il pezzo mossa per mossa: ogni G0 deve restare sopra il
    materiale che c'è ancora sotto tutta la fresa."""
    yy, xx = np.mgrid[0:160, 0:200] * 0.2
    depth = np.clip(9 - 0.07 * ((xx - 20) ** 2 + (yy - 16) ** 2), 0, 9).astype(np.float32)
    depth[60:75, 90:120] = 2.0                                     # un dosso dai fianchi ripidi
    depth[:, 150:] = 12.0
    d, cell = 3.0, 0.2
    mv, _ = R.relief_moves(depth, cell, 0.0, 32.0, d, 800, 200, 1.2, 0.5)
    top = np.zeros((190, 230))                                     # 3 mm di margine
    n = int(np.ceil(d / 2 / cell))
    b, a = np.mgrid[-n:n + 1, -n:n + 1]
    disc = np.hypot(a, b) * cell <= d / 2 - 0.15                   # meno l'arrotondamento alla griglia
    x = y = 0.0
    z = 5.0
    fast = 0
    for m in mv:
        if m.g is None:
            continue
        nx, ny = x if m.x is None else m.x, y if m.y is None else m.y
        nz = z if m.z is None else m.z
        k = max(1, int(np.hypot(nx - x, ny - y) / 0.15))
        for t in (np.linspace(0, 1, k + 1) if m.g == "G1" else (1.0,)):   # risalire è sempre libero
            j, i = int(round((x + (nx - x) * t) / cell)) + 15, int(round((y + (ny - y) * t) / cell)) + 15
            if not (n <= i < 190 - n and n <= j < 230 - n):
                continue
            sub = top[i - n:i + n + 1, j - n:j + n + 1]
            h = z + (nz - z) * t
            if m.g == "G1":
                sub[disc] = np.minimum(sub[disc], h)
            else:
                assert h > sub[disc].max() + 0.1, (m, sub[disc].max())
                fast += h < 0
        x, y, z = nx, ny, nz
    assert fast > 50                                               # si scende davvero in rapido
