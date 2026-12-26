"""Rilievo 3D con la CNC (2026-11-21): bassorilievi da foto (o mappe di
altezza) in legno, come le litofanie ma fresate.

La superficie da ottenere e' una mappa di profondita' (mm sotto lo zero).
Per una fresa piatta di raggio r la punta, sopra il punto (x, y), non puo'
scendere sotto il punto piu' alto della superficie nel cerchio di raggio
r: quota = dilatazione in scala di grigi della superficie con un disco
(scipy). Cosi' la fresa non intacca mai il rilievo.

1. sgrossatura: livelli ogni `stepdown`, righe a zig-zag distanti 40% del
   diametro, lasciando 0,3 mm di sovrametallo;
2. finitura: righe fitte (passo dal dettaglio scelto) che seguono la quota.

Codice originale (idea: "drop cutter" di OpenCAMLib, LGPL-2.1: solo idea).
"""

from __future__ import annotations

import math
from typing import List, Tuple

import numpy as np
from PIL import Image
from scipy.ndimage import grey_dilation, maximum_filter

from .postprocessor import Move

ALLOW = 0.3          # sovrametallo della sgrossatura (mm)
AIR = 0.5            # in rapido si scende fin qui sopra il legno che resta (mm)


def tool_heights(depth: np.ndarray, cell: float, tool_d: float, grid: float) -> Tuple[np.ndarray, float]:
    """Quota della punta (<= 0) su una griglia di passo ~grid mm."""
    k = max(1, int(round(grid / cell)))
    if k > 1:
        h, w = depth.shape
        img = Image.fromarray(depth.astype(np.float32), mode="F")
        depth = np.asarray(img.resize((max(1, w // k), max(1, h // k)), Image.BILINEAR), dtype=np.float32)
    g = cell * k
    surface = -depth
    rp = max(1, int(math.ceil((tool_d / 2) / g)))
    yy, xx = np.mgrid[-rp:rp + 1, -rp:rp + 1]
    disc = (np.hypot(xx, yy) * g) <= tool_d / 2 + 1e-9
    tip = grey_dilation(surface, footprint=disc, mode="constant", cval=0.0)
    return np.minimum(tip, 0.0).astype(np.float32), g


def _runs(mask_row: np.ndarray) -> List[Tuple[int, int]]:
    """Tratti consecutivi True: [(inizio, fine incluso)]."""
    out = []
    idx = np.flatnonzero(mask_row)
    if not len(idx):
        return out
    start = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i != prev + 1:
            out.append((start, prev))
            start = i
        prev = i
    out.append((start, prev))
    return out


def _simplify(pts: List[Tuple[float, float, float]], tol: float = 0.01) -> List[Tuple[float, float, float]]:
    """Toglie i punti allineati (stessa pendenza) lungo una riga."""
    if len(pts) <= 2:
        return pts
    out = [pts[0]]
    for a, b in zip(pts[1:], pts[2:]):
        p = out[-1]
        # b allineato con p-a? (in x, z: le righe sono orizzontali)
        dx1, dz1 = a[0] - p[0], a[2] - p[2]
        dx2, dz2 = b[0] - p[0], b[2] - p[2]
        if abs(dx1 * dz2 - dz1 * dx2) > tol * max(1e-6, abs(dx2)):
            out.append(a)
    out.append(pts[-1])
    return out


def relief_moves(depth: np.ndarray, cell: float, x_left: float, y_top: float, tool_d: float,
                 feed: float, plunge: float, stepdown: float, finish_step: float,
                 clear_z: float = 5.0, rough: bool = True) -> Tuple[List[Move], dict]:
    """Movimenti di sgrossatura e finitura. depth: mm (>=0) per pixel,
    riga 0 in alto; (x_left, y_top) = mm dell'angolo in alto a sinistra."""
    grid = max(0.15, min(finish_step / 2, 0.5))
    tip, g = tool_heights(depth, cell, tool_d, grid)
    H, W = tip.shape
    xs = x_left + (np.arange(W) + 0.5) * g
    ys = y_top - (np.arange(H) + 0.5) * g
    mv: List[Move] = [Move(comment="rilievo 3D"), Move(g="G0", z=clear_z)]
    zmin = float(tip.min())
    info = {"deepest": round(-zmin, 2), "levels": 0, "rows": 0}
    # materiale che resta dopo la sgrossatura, sotto tutta la fresa: in finitura
    # si scende in rapido fin quasi lì, non piano da sopra il pezzo
    left = np.zeros_like(tip)

    # ---- sgrossatura
    if rough and zmin < -ALLOW - 0.05:
        rstep = max(1, int(round(tool_d * 0.4 / g)))
        levels = []
        z = 0.0
        while z > zmin + ALLOW + 1e-6:
            z = max(z - stepdown, zmin + ALLOW)
            levels.append(z)
        info["levels"] = len(levels)
        prev = 0.0
        for L in levels:
            need = (tip + ALLOW) < prev - 1e-4       # c'e' ancora materiale sopra
            zz = np.maximum(L, tip + ALLOW)
            flip = False
            for r in range(0, H, rstep):
                for a, b in _runs(need[r]):
                    seq = range(a, b + 1) if not flip else range(b, a - 1, -1)
                    pts = [(float(xs[c]), float(ys[r]), float(zz[r, c])) for c in seq]
                    pts = _simplify(pts)
                    # qui il livello prima ha già tolto tutto fino a `prev`
                    mv += [Move(g="G0", z=1.0), Move(g="G0", x=round(pts[0][0], 3), y=round(pts[0][1], 3)),
                           Move(g="G0", z=round(prev + AIR, 3)), Move(g="G1", z=round(pts[0][2], 3), f=plunge)]
                    first = True
                    for x, y, zv in pts[1:]:
                        mv.append(Move(g="G1", x=round(x, 3), y=round(y, 3), z=round(zv, 3), f=feed if first else None))
                        first = False
                flip = not flip
            prev = L
            mv.append(Move(g="G0", z=clear_z))
        reach = int(math.ceil((tool_d / 2) / g)) + rstep + 1
        left = maximum_filter(np.where(tip + ALLOW < 0, tip + ALLOW, 0.0), size=2 * reach + 1,
                              mode="constant", cval=0.0)
    # ---- finitura
    fstep = max(1, int(round(finish_step / g)))
    flip = False
    rows = 0
    for r in range(0, H, fstep):
        cutting = tip[r] < -0.005
        for a, b in _runs(cutting):
            a, b = max(0, a - 1), min(W - 1, b + 1)
            seq = range(a, b + 1) if not flip else range(b, a - 1, -1)
            pts = _simplify([(float(xs[c]), float(ys[r]), float(tip[r, c])) for c in seq])
            mv += [Move(g="G0", z=1.0), Move(g="G0", x=round(pts[0][0], 3), y=round(pts[0][1], 3)),
                   Move(g="G0", z=round(float(left[r, seq[0]]) + AIR, 3)),
                   Move(g="G1", z=round(pts[0][2], 3), f=plunge)]
            first = True
            for x, y, zv in pts[1:]:
                mv.append(Move(g="G1", x=round(x, 3), y=round(y, 3), z=round(zv, 3), f=feed if first else None))
                first = False
            rows += 1
        flip = not flip
    mv.append(Move(g="G0", z=clear_z))
    info["rows"] = rows
    return mv, info


def depth_from_image(img: Image.Image, width_px: int, height_px: int, max_depth: float,
                     light_high: bool = True, smooth: float = 1.0) -> np.ndarray:
    """Foto -> profondita' (mm): chiaro = in alto (rilievo), scuro = in basso."""
    from PIL import ImageFilter, ImageOps
    g = ImageOps.autocontrast(img.convert("L"), cutoff=1)
    g = g.resize((width_px, height_px), Image.LANCZOS)
    if smooth > 0:
        g = g.filter(ImageFilter.GaussianBlur(smooth))
    a = np.asarray(g, dtype=np.float32) / 255.0
    if not light_high:
        a = 1.0 - a
    return ((1.0 - a) * max_depth).astype(np.float32)
