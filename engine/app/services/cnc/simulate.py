"""Simulazione del pezzo finito CNC (2026-11-21).

Il grezzo e' una mappa di altezze (superficie a Z=0, spessore verso il
basso). La fresa segue i movimenti di taglio del G-code e "scava": a ogni
punto del percorso la superficie scende alla quota della fresa, con il
profilo dell'utensile (piatta = cilindro, a V = cono). Il risultato e'
un'immagine in rilievo del pezzo finito con luce radente, per vedere
l'errore PRIMA di rovinare il legno: fori dove non dovevano esserci, pezzi
che si staccano, scritte troppo profonde.

Codice originale (idea: CAMotics, GPL-2.0+, solo come riferimento).
"""

from __future__ import annotations

import base64
import io
import math
import re
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")
MAX_CELLS = 1_400_000


class SimError(ValueError):
    pass


def cut_segments(gcode: str) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Tratti (p0, p1) dei movimenti sotto Z=0 (G1/G2/G3; archi spezzati)."""
    from .autolevel import _arc_points

    segs: List[Tuple[np.ndarray, np.ndarray]] = []
    x = y = z = 0.0
    absolute = True
    motion = "G0"
    for raw in gcode.splitlines():
        code = raw.split(";")[0].split("(")[0].strip().upper()
        if not code:
            continue
        words = _WORD.findall(code)
        for k, v in words:
            if k == "G":
                g = float(v)
                if g in (0, 1, 2, 3):
                    motion = f"G{int(g)}"
                elif g == 90:
                    absolute = True
                elif g == 91:
                    absolute = False
        w = {k: float(v) for k, v in words if k in "XYZIJ"}
        if not any(k in w for k in "XYZ"):
            continue
        if absolute:
            nx, ny, nz = w.get("X", x), w.get("Y", y), w.get("Z", z)
        else:
            nx, ny, nz = x + w.get("X", 0.0), y + w.get("Y", 0.0), z + w.get("Z", 0.0)
        if motion in ("G2", "G3") and ("I" in w or "J" in w):
            pts = [(x, y)] + _arc_points(x, y, nx, ny, w.get("I", 0.0), w.get("J", 0.0), motion == "G2")
            zs = np.linspace(z, nz, len(pts))
            for (ax, ay), (bx, by), za, zb in zip(pts, pts[1:], zs, zs[1:]):
                if min(za, zb) < 0:
                    segs.append((np.array([ax, ay, za]), np.array([bx, by, zb])))
        elif motion != "G0" and min(z, nz) < 0:
            segs.append((np.array([x, y, z]), np.array([nx, ny, nz])))
        x, y, z = nx, ny, nz
    return segs


def _tool_profile(tool_d: float, angle: Optional[float], cell: float):
    r = tool_d / 2.0
    rp = int(math.ceil(r / cell))
    dy, dx = np.mgrid[-rp:rp + 1, -rp:rp + 1]
    dist = np.hypot(dx, dy) * cell
    if angle and 0 < angle < 180:
        prof = (dist / math.tan(math.radians(angle) / 2)).astype(np.float32)
    else:
        prof = np.zeros_like(dist, dtype=np.float32)
    prof[dist > r + 1e-9] = np.inf
    return rp, prof


def simulate(gcode: str, tool_d: float = 3.175, angle: Optional[float] = None,
             thickness: Optional[float] = None, margin: float = 3.0) -> Dict[str, object]:
    return simulate_steps([(gcode, tool_d, angle)], thickness, margin)


def simulate_steps(steps: List[Tuple[str, float, Optional[float]]], thickness: Optional[float] = None,
                   margin: float = 3.0) -> Dict[str, object]:
    """Piu' file (uno per fresa) sullo stesso grezzo, nell'ordine dato."""
    parsed = [(cut_segments(g), float(d), a) for g, d, a in steps]
    if not any(segs for segs, _d, _a in parsed):
        raise SimError("Nel lavoro non ci sono tagli sotto lo zero: niente da simulare.")
    pts = np.array([p for segs, _d, _a in parsed for s in segs for p in s])
    rmax = max(d for _s, d, _a in parsed) / 2.0
    x0, y0 = pts[:, 0].min() - rmax - margin, pts[:, 1].min() - rmax - margin
    x1, y1 = pts[:, 0].max() + rmax + margin, pts[:, 1].max() + rmax + margin
    deepest = float(-pts[:, 2].min())
    thick = float(thickness) if thickness and thickness > 0 else deepest
    cell = max(0.06, math.sqrt((x1 - x0) * (y1 - y0) / MAX_CELLS))
    W, H = int((x1 - x0) / cell) + 1, int((y1 - y0) / cell) + 1
    top = np.zeros((H, W), np.float32)
    step = cell * 0.7
    for segs, tool_d, angle in parsed:
        rp, prof = _tool_profile(tool_d, angle, cell)
        for a, b in segs:
            L = float(np.hypot(*(b[:2] - a[:2])))
            n = max(1, int(L / step))
            for t in np.linspace(0.0, 1.0, n + 1):
                p = a + (b - a) * t
                if p[2] >= 0:
                    continue
                ci = int(round((p[0] - x0) / cell))
                cj = int(round((y1 - p[1]) / cell))        # riga 0 = in alto (y grande)
                i0, i1 = max(0, ci - rp), min(W, ci + rp + 1)
                j0, j1 = max(0, cj - rp), min(H, cj + rp + 1)
                if i0 >= i1 or j0 >= j1:
                    continue
                sub = prof[j0 - (cj - rp):j1 - (cj - rp), i0 - (ci - rp):i1 - (ci - rp)]
                np.minimum(top[j0:j1, i0:i1], p[2] + sub, out=top[j0:j1, i0:i1])
    top = np.maximum(top, -thick)
    through = top <= -thick + 1e-3
    return {"png": _render(top, through, cell, thick), "cell": round(cell, 3),
            "width_mm": round(float(x1 - x0), 1), "height_mm": round(float(y1 - y0), 1),
            "deepest_mm": round(deepest, 2), "thickness_mm": round(thick, 2),
            "through_pct": round(100.0 * float(through.mean()), 1),
            "pieces": _pieces(through)}


def _pieces(through: np.ndarray) -> int:
    """Quanti pezzi si staccano del tutto dal grezzo (circondati da tagli
    passanti): contano le zone non tagliate che non toccano il bordo."""
    from scipy import ndimage
    lab, n = ndimage.label(~through)
    if n == 0:
        return 0
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    sizes = ndimage.sum(np.ones_like(lab), lab, range(1, n + 1))
    return int(sum(1 for k in range(1, n + 1) if k not in border and sizes[k - 1] > 20))


def _render(top: np.ndarray, through: np.ndarray, cell: float, thick: float) -> str:
    """Legno con luce radente da in alto a sinistra; passante = scuro."""
    gy, gx = np.gradient(top.astype(np.float64), cell)
    nz = 1.0 / np.sqrt(gx ** 2 + gy ** 2 + 1.0)
    light = np.array([-0.5, 0.5, 0.7])
    light /= np.linalg.norm(light)
    shade = np.clip((-gx * light[0] + gy * light[1] + light[2]) * nz, 0, 1)
    depth = np.clip(-top / max(thick, 1e-6), 0, 1)
    wood = np.array([222, 184, 135], float)
    deep = np.array([150, 105, 60], float)
    rgb = (wood[None, None] * (1 - depth[..., None]) + deep[None, None] * depth[..., None])
    rgb = rgb * (0.45 + 0.65 * shade[..., None])
    rgb[through] = [38, 42, 50]
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    k = min(1.0, 900 / max(img.size))
    if k < 1:
        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()
