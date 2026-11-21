"""Incastro dei pezzi di un disegno (services/nest_shapes.py)."""

import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import nest_shapes as N


def _circle(cx, cy, r, n=48):
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def _svg() -> str:
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="400mm" height="300mm" viewBox="0 0 400 300">']

    def path(pts, color, close=True):
        out.append('<path fill="none" stroke="%s" d="M%s%s"/>' % (
            color, " L".join(f"{x},{300 - y}" for x, y in pts), " Z" if close else ""))
    for cx, cy in [(50, 50), (200, 60), (330, 240)]:
        path(_circle(cx, cy, 30), "#ff0000")
        path(_circle(cx, cy, 5), "#ff0000")
    for x, y in [(120, 180), (250, 150)]:
        path([(x, y), (x + 80, y), (x + 80, y + 20), (x + 20, y + 20), (x + 20, y + 60), (x, y + 60)], "#ff0000")
    path([(20, 200), (90, 200), (90, 260), (20, 260)], "#ff0000")
    path([(30, 220), (80, 240)], "#0000ff", False)
    out.append("</svg>")
    return "\n".join(out)


def test_groups_keep_holes_and_engravings_with_their_piece():
    shapes = N.load(_svg().encode(), "d.svg")
    gs = N.groups(shapes)
    assert len(gs) == 6
    sizes = sorted(len(g["shapes"]) for g in gs)
    assert sizes == [1, 1, 2, 2, 2, 2]     # 3 cerchi con foro, rettangolo con incisione


def test_nest_packs_tighter_and_keeps_roles(tmp_path):
    shapes = N.load(_svg().encode(), "d.svg")
    r = N.nest(shapes, 300, 200, 3)
    assert r["placed"] == 6 and r["left"] == 0
    assert r["used_w"] * r["used_h"] < r["before_w"] * r["before_h"] * 0.6
    again = N.load(r["svg"].encode(), "n.svg")
    roles = [N.groups(again) and s.role for s in again]
    assert roles.count("cut") == 9 and roles.count("engrave") == 1
    # niente pezzi sovrapposti: ogni cella del foglio e' di un solo pezzo
    from PIL import Image, ImageDraw
    k = 2.0  # celle da 0,5 mm
    count = np.zeros((int(200 * k), int(300 * k)), np.int32)
    for g in N.groups(again):
        img = Image.new("1", (count.shape[1], count.shape[0]), 0)
        outline = g["outline"] or g["shapes"][0][0]
        ImageDraw.Draw(img).polygon([(x * k, (200 - y) * k) for x, y in outline], fill=1)
        count += np.array(img, dtype=np.int32)
    assert count.max() == 1


def test_sheet_too_small_leaves_pieces():
    shapes = N.load(_svg().encode(), "d.svg")
    r = N.nest(shapes, 120, 90, 3)
    assert r["left"] > 0


def test_errors():
    with pytest.raises(N.NestError):
        N.load(b"x", "d.png")
    one = '<svg xmlns="http://www.w3.org/2000/svg" width="50mm" height="50mm" viewBox="0 0 50 50"><path d="M1,1 L20,1 L20,20 Z"/></svg>'
    with pytest.raises(N.NestError):
        N.nest(N.load(one.encode(), "d.svg"), 100, 100)


def test_api():
    with TestClient(main.app) as c:
        r = c.post("/api/nest", files={"file": ("d.svg", _svg().encode())},
                   data={"sheet_w": "300", "sheet_h": "200", "spacing": "3"})
        assert r.status_code == 200
        assert r.json()["filename"] == "d_incastrato.svg"
        assert c.post("/api/nest", files={"file": ("d.svg", _svg().encode())},
                      data={"sheet_w": "5", "sheet_h": "200"}).status_code == 422
