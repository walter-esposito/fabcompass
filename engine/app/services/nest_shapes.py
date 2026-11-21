"""Incastro dei pezzi di un disegno sul foglio (2026-11-21), laser e CNC.

Un disegno (SVG/DXF) con piu' pezzi viene ridisposto per usare meno
materiale: ogni contorno esterno, con i fori e le incisioni che stanno
dentro, e' un pezzo; i pezzi (dal piu' grande) vanno nel primo posto
libero in basso a sinistra, provando le 4 rotazioni, secondo la loro
forma reale (impronta a 0,5 mm allargata della distanza fra i pezzi).
Il risultato e' un SVG in mm con i colori del ruolo (rosso = taglio,
blu = incisione) conservati.

Stesso metodo dell'incastro delle copie (laser.raster.nest: correlazione
con FFT); codice originale (idea: SVGnest/Deepnest e "True Nest" di
LightBurn, solo come riferimento).
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import binary_dilation

CELL = 0.5
ROLE_COLOR = {"cut": "#ff0000", "engrave": "#0000ff", None: "#000000"}


class NestError(ValueError):
    pass


def _area(pts) -> float:
    a = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        a += x0 * y1 - x1 * y0
    return a / 2


def _inside(p, poly) -> bool:
    x, y = p
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0 + 1e-12) + x0:
            inside = not inside
    return inside


def load(data: bytes, filename: str):
    from .cnc.pipeline import load_shapes
    ext = Path(filename).suffix.lower()
    if ext not in (".svg", ".dxf"):
        raise NestError("Per incastrare i pezzi serve un disegno SVG o DXF.")
    with tempfile.TemporaryDirectory() as d:
        fp = Path(d) / f"disegno{ext}"
        fp.write_bytes(data)
        try:
            return load_shapes(fp)
        except Exception as exc:
            raise NestError("Disegno non leggibile.") from exc


def groups(shapes) -> List[dict]:
    """Pezzi: contorno esterno + tutto quello che c'e' dentro."""
    from .cnc.pipeline import role_of
    closed = [(i, list(pts)) for i, (pts, c) in enumerate(shapes) if c and len(pts) >= 3]
    # dal piu' grande: un contorno dentro un altro non e' un pezzo a se'
    closed.sort(key=lambda t: -abs(_area(t[1])))
    outers: List[Tuple[int, list]] = []
    owner: Dict[int, int] = {}
    for i, pts in closed:
        host = next((oi for oi, opts in outers if _inside(pts[0], opts)), None)
        if host is None:
            outers.append((i, pts))
            owner[i] = i
        else:
            owner[i] = host
    for i, (pts, c) in enumerate(shapes):
        if i in owner or not pts:
            continue
        host = next((oi for oi, opts in outers if _inside(pts[0], opts)), None)
        owner[i] = host if host is not None else i
    out: Dict[int, dict] = {}
    for i, (pts, c) in enumerate(shapes):
        if not pts:
            continue
        g = out.setdefault(owner[i], {"shapes": [], "outline": None})
        g["shapes"].append((list(pts), bool(c), role_of(shapes[i])))
        if owner[i] == i:
            g["outline"] = list(pts) if c else None
    return list(out.values())


def _bounds(shapes) -> Tuple[float, float, float, float]:
    xs = [x for pts, _c, _r in shapes for x, _y in pts]
    ys = [y for pts, _c, _r in shapes for _x, y in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _rotate(shapes, rot: int):
    """Rotazione di rot*90 gradi, poi angolo in basso a sinistra in (0,0)."""
    out = []
    for pts, c, r in shapes:
        q = []
        for x, y in pts:
            for _ in range(rot):
                x, y = -y, x
            q.append((x, y))
        out.append((q, c, r))
    x0, y0, _x1, _y1 = _bounds(out)
    return [([(x - x0, y - y0) for x, y in pts], c, r) for pts, c, r in out]


def _footprint(shapes, outline_closed: bool) -> np.ndarray:
    _x0, _y0, x1, y1 = _bounds(shapes)
    W, H = int(math.ceil(x1 / CELL)) + 1, int(math.ceil(y1 / CELL)) + 1
    img = Image.new("1", (W, H), 0)
    d = ImageDraw.Draw(img)
    for pts, c, _r in shapes:
        xy = [(x / CELL, (y1 - y) / CELL) for x, y in pts]
        if c and len(xy) >= 3 and outline_closed:
            d.polygon(xy, fill=1, outline=1)
        elif len(xy) >= 2:
            d.line(xy + ([xy[0]] if c else []), fill=1, width=2)
    return np.array(img, dtype=bool)


def nest(shapes, sheet_w: float, sheet_h: float, spacing: float = 3.0, margin: float = 2.0,
         rotate: bool = True) -> Dict[str, object]:
    gs = groups(shapes)
    if len(gs) < 2:
        raise NestError("Nel disegno c'è un solo pezzo: non c'è niente da incastrare.")
    if len(gs) > 400:
        raise NestError("Troppi pezzi separati (oltre 400): semplifica il disegno.")
    SW, SH = int(sheet_w / CELL), int(sheet_h / CELL)
    gap = max(1, int(round(spacing / CELL)))
    mg = int(math.ceil(margin / CELL))
    occ = np.zeros((SH, SW), bool)
    border = np.ones((SH, SW), bool)
    border[mg:SH - mg, mg:SW - mg] = False
    items = []
    for g in gs:
        x0, y0, x1, y1 = _bounds(g["shapes"])
        items.append(((x1 - x0) * (y1 - y0), g))
    items.sort(key=lambda t: -t[0])
    placed: List[list] = []
    left = 0
    for _a, g in items:
        best = None
        grown = binary_dilation(occ, iterations=gap) | border if occ.any() else border
        for rot in ((0, 1, 2, 3) if rotate else (0,)):
            sh = _rotate(g["shapes"], rot)
            fp = _footprint(sh, g["outline"] is not None)
            fh, fw = fp.shape
            if fh > SH or fw > SW:
                continue
            s = (SH + fh, SW + fw)
            F = np.fft.rfft2(grown.astype(np.float32), s) * np.fft.rfft2(fp[::-1, ::-1].astype(np.float32), s)
            hit = np.fft.irfft2(F, s)[fh - 1:SH, fw - 1:SW] > 0.5
            free = np.argwhere(~hit)
            if not len(free):
                continue
            bottom = free[:, 0] + fh
            k = np.lexsort((free[:, 1], -bottom))[0]
            r, c = int(free[k, 0]), int(free[k, 1])
            score = (-(r + fh), c)
            if best is None or score < best[0]:
                best = (score, r, c, sh, fp)
        if best is None:
            left += 1
            continue
        _s, r, c, sh, fp = best
        fh, fw = fp.shape
        occ[r:r + fh, c:c + fw] |= fp
        _x0, _y0, _x1, y1 = _bounds(sh)
        dx = c * CELL
        dy = (SH - r) * CELL - y1
        placed.append([([(x + dx, y + dy) for x, y in pts], cc, rr) for pts, cc, rr in sh])
    if not placed:
        raise NestError("Nessun pezzo entra nel foglio: controlla le misure del foglio.")
    used = [p for g in placed for p in g]
    x0, y0, x1, y1 = _bounds(used)
    before = _bounds([(list(pts), c, None) for pts, c in shapes if pts])
    return {"svg": _svg(used, sheet_w, sheet_h), "pieces": len(gs), "placed": len(placed), "left": left,
            "used_w": round(x1, 1), "used_h": round(y1, 1),
            "before_w": round(before[2] - before[0], 1), "before_h": round(before[3] - before[1], 1)}


def _svg(shapes, w: float, h: float) -> str:
    out = []
    for pts, c, r in shapes:
        if len(pts) < 2:
            continue
        d = "M" + " L".join(f"{x:.3f},{h - y:.3f}" for x, y in pts) + (" Z" if c else "")
        out.append(f'<path d="{d}" stroke="{ROLE_COLOR.get(r, "#000000")}"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" '
            f'viewBox="0 0 {w:.3f} {h:.3f}"><g fill="none" stroke-width="0.2">' + "".join(out) + "</g></svg>")
