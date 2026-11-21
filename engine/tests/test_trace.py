"""Da foto o disegno a linee (services/trace.py)."""

import base64
import io
import re

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import main
from app.services import trace as T


def _drawing(noise: bool = True) -> str:
    img = Image.new("L", (800, 400), 235)
    d = ImageDraw.Draw(img)
    d.ellipse((60, 60, 300, 300), outline=30, width=9)
    d.line([(400, 300), (400, 150), (500, 70), (600, 150), (600, 300), (400, 300)], fill=20, width=8, joint="curve")
    d.line([(650, 100), (760, 330)], fill=40, width=7)
    if noise:
        a = np.asarray(img, float) + np.linspace(-30, 10, 800)[None, :] \
            + np.random.default_rng(1).normal(0, 6, (400, 800))
        img = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return base64.b64encode(buf.getvalue()).decode()


def test_centerline_gives_one_line_per_stroke():
    r = T.trace(_drawing(), "centro", 120)
    # cerchio, casetta, linea: 3 fili (luce non uniforme e rumore compresi)
    assert r["paths"] == 3
    assert r["width_mm"] == 120
    assert 40 < r["height_mm"] < 50
    assert "<path" in r["svg"] and 'width="120.000mm"' in r["svg"]


def test_outline_gives_inner_and_outer_contours():
    r = T.trace(_drawing(), "contorno", 120)
    # cerchio (fuori+dentro), casetta (fuori+dentro), linea (1)
    assert r["paths"] == 5
    assert r["svg"].count(" Z") == 5


def test_svg_is_in_mm_and_inside_viewbox():
    r = T.trace(_drawing(False), "centro", 50)
    nums = [float(v) for v in re.findall(r"[-\d.]+", " ".join(re.findall(r'd="([^"]+)"', r["svg"])))]
    xs, ys = nums[0::2], nums[1::2]
    assert min(xs) >= -0.5 and max(xs) <= 50.5
    assert min(ys) >= -0.5 and max(ys) <= r["height_mm"] + 0.5


def test_thin_makes_one_pixel_lines():
    m = np.zeros((30, 60), bool)
    m[10:18, 5:55] = True
    sk = T.thin(m)
    assert sk.sum() < 60 and sk[:, 20].sum() == 1


def test_errors():
    blank = Image.new("L", (100, 100), 250)
    buf = io.BytesIO()
    blank.save(buf, "PNG")
    with pytest.raises(T.TraceError):
        T.trace(base64.b64encode(buf.getvalue()).decode(), "centro", 50)
    with pytest.raises(T.TraceError):
        T.trace("non-e-un-immagine", "centro", 50)
    with pytest.raises(T.TraceError):
        T.trace(_drawing(), "boh", 50)


def test_api():
    with TestClient(main.app) as c:
        r = c.post("/api/trace", json={"image_b64": _drawing(), "mode": "centro", "width_mm": 80})
        assert r.status_code == 200 and r.json()["paths"] == 3
        assert c.post("/api/trace", json={"image_b64": "x", "mode": "centro"}).status_code == 422


def test_traced_svg_goes_through_laser_pipeline(tmp_path):
    """L'SVG prodotto e' un disegno valido per il flusso laser/CNC."""
    from app.services.cnc.pipeline import load_shapes
    p = tmp_path / "d.svg"
    p.write_text(T.trace(_drawing(), "contorno", 100)["svg"], encoding="utf-8")
    shapes = load_shapes(p)
    assert len(shapes) == 5
    xs = [x for pts, _c in shapes for x, _y in pts]
    assert 95 < max(xs) - min(xs) < 101
