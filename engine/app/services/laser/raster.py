"""Motore laser per incisione a righe (foto, riempimenti) e percorsi (2026-11-21).

Codice originale di FabCompass. Un lavoro e' un `Program`: operazioni in
ordine (prima le incisioni, poi i tagli dei fori, poi i contorni esterni,
cosi' i pezzi non si muovono prima di essere incisi):
- RasterOp: righe di segmenti (x0, y0, x1, y1, potenza %, velocita') come
  fanno LightBurn/xTool per foto e scritte piene: la testa scorre lungo la
  riga e il laser si accende solo sui segmenti; avanti e indietro, con un
  piccolo "sforamento" (overscan) per non bruciare di piu' alle estremita'.
- VectorOp: percorsi (incisione di linee o taglio, con passate).

Da qui: G-code Grbl (laser mode, M4 = potenza dinamica che segue la
velocita', S = % * s_max / 100 con s_max = $30 del firmware, di solito 1000)
o Makera (M321..M322, G0 = raggio spento, G1 = acceso, S = % 0-100: solo
incisione a punti, niente sfumature), anteprima per il visualizzatore,
immagine dall'alto, prova del riquadro, copie e incastro sul foglio.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageOps

Seg = Tuple[float, float, float, float, float, float]      # x0 y0 x1 y1 potenza% feed
Path = List[Tuple[float, float]]


@dataclass
class RasterOp:
    rows: List[List[Seg]]
    label: str = "incisione"
    overscan: float = 2.0
    kind: str = "raster"


@dataclass
class VectorOp:
    paths: List[Path]
    power: float
    feed: float
    passes: int = 1
    label: str = "taglio"
    kind: str = "cut"            # "cut" | "line" (incisione di linee)


@dataclass
class Program:
    ops: List[object] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def bounds(self) -> Tuple[float, float, float, float]:
        xs: List[float] = []
        ys: List[float] = []
        for op in self.ops:
            if isinstance(op, RasterOp):
                for row in op.rows:
                    for s in row:
                        xs += [s[0], s[2]]
                        ys += [s[1], s[3]]
            else:
                for p in op.paths:
                    xs += [q[0] for q in p]
                    ys += [q[1] for q in p]
        if not xs:
            return (0.0, 0.0, 0.0, 0.0)
        return (min(xs), min(ys), max(xs), max(ys))

    def transformed(self, rot: int = 0, dx: float = 0.0, dy: float = 0.0) -> "Program":
        """Copia ruotata di rot*90 gradi attorno all'origine e spostata."""
        c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][rot % 4]

        def tp(x, y):
            return (c * x - s * y + dx, s * x + c * y + dy)
        ops: List[object] = []
        for op in self.ops:
            if isinstance(op, RasterOp):
                rows = []
                for row in op.rows:
                    r = []
                    for x0, y0, x1, y1, p, f in row:
                        a, b = tp(x0, y0), tp(x1, y1)
                        r.append((a[0], a[1], b[0], b[1], p, f))
                    rows.append(r)
                ops.append(RasterOp(rows, op.label, op.overscan))
            else:
                ops.append(VectorOp([[tp(x, y) for x, y in pth] for pth in op.paths],
                                    op.power, op.feed, op.passes, op.label, op.kind))
        return Program(ops, list(self.notes))

    def moved_to_origin(self, margin: float = 0.0) -> "Program":
        x0, y0, _x1, _y1 = self.bounds()
        return self.transformed(0, margin - x0, margin - y0)


# ============================================================= immagini

DITHERS = ("puntini", "retino", "soglia", "sfumature")


def prepare_gray(img: Image.Image, w_px: int, h_px: int, brightness: float = 0.0,
                 contrast: float = 0.0, invert: bool = False,
                 mask: Optional[np.ndarray] = None) -> np.ndarray:
    """Quanto bruciare per pixel (0 = niente, 1 = pieno), gia' alla
    risoluzione delle righe. brightness/contrast in -50..+50."""
    g = ImageOps.exif_transpose(img).convert("L")
    g = ImageOps.autocontrast(g, cutoff=1)
    if brightness:
        g = ImageEnhance.Brightness(g).enhance(1 + brightness / 100)
    if contrast:
        g = ImageEnhance.Contrast(g).enhance(1 + contrast / 50)
    g = g.resize((max(1, w_px), max(1, h_px)), Image.LANCZOS)
    a = np.asarray(g, np.float32) / 255.0
    burn = a if invert else 1.0 - a
    if mask is not None:
        m = Image.fromarray(mask.astype(np.uint8) * 255).resize((w_px, h_px), Image.BILINEAR)
        burn = burn * (np.asarray(m, np.float32) / 255.0 > 0.5)
    return burn


_BAYER = np.array([[0, 32, 8, 40, 2, 34, 10, 42], [48, 16, 56, 24, 50, 18, 58, 26],
                   [12, 44, 4, 36, 14, 46, 6, 38], [60, 28, 52, 20, 62, 30, 54, 22],
                   [3, 35, 11, 43, 1, 33, 9, 41], [51, 19, 59, 27, 49, 17, 57, 25],
                   [15, 47, 7, 39, 13, 45, 5, 37], [63, 31, 55, 23, 61, 29, 53, 21]]) / 64.0


def dither(burn: np.ndarray, mode: str) -> np.ndarray:
    """Da 0..1 a acceso/spento (o livelli per "sfumature")."""
    if mode == "sfumature":
        return np.round(burn * 16) / 16          # 16 livelli di potenza
    if mode == "soglia":
        return (burn > 0.5).astype(np.float32)
    if mode == "retino":
        h, w = burn.shape
        t = np.tile(_BAYER, (h // 8 + 1, w // 8 + 1))[:h, :w]
        return (burn > t + 1 / 128).astype(np.float32)
    # Floyd-Steinberg (C, dentro Pillow): l'immagine "1" e' acceso dove scuro
    im = Image.fromarray(((1.0 - burn) * 255).astype(np.uint8), "L")
    one = im.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    return (np.asarray(one) == 0).astype(np.float32)


# ============================================================ righe

def levels_to_rows(levels: np.ndarray, cell: float, x_left: float, y_top: float,
                   pmin: float, pmax: float, feed: float) -> List[List[Seg]]:
    """Righe di segmenti da una griglia di livelli (righe dall'alto; 0 =
    spento). Livello 1 = pmax, livelli intermedi fra pmin e pmax."""
    rows: List[List[Seg]] = []
    for r in range(levels.shape[0]):
        row = levels[r]
        if not row.any():
            continue
        y = y_top - (r + 0.5) * cell
        q = np.round(row * 16).astype(np.int16)
        d = np.flatnonzero(np.diff(np.concatenate([[0], q, [0]])))
        segs: List[Seg] = []
        for a, b in zip(d[:-1], d[1:]):
            lv = q[a]
            if lv <= 0:
                continue
            p = pmax if lv >= 16 else pmin + (pmax - pmin) * lv / 16
            segs.append((x_left + a * cell, y, x_left + b * cell, y, round(p, 1), feed))
        if segs:
            rows.append(segs)
    return rows


def mask_to_rows(mask: np.ndarray, cell: float, x_left: float, y_top: float,
                 power: float, feed: float, angle: float = 0.0) -> List[List[Seg]]:
    """Riempimento di una maschera a righe; angle in gradi (0 = orizzontale)."""
    if not angle:
        return levels_to_rows(mask.astype(np.float32), cell, x_left, y_top, power, power, feed)
    h, w = mask.shape
    im = Image.fromarray(mask.astype(np.uint8) * 255).rotate(angle, expand=True,
                                                           resample=Image.NEAREST)
    rm = np.asarray(im) > 127
    H, W = rm.shape
    rows = levels_to_rows(rm.astype(np.float32), cell, -W * cell / 2, H * cell / 2,
                          power, power, feed)
    # dal piano ruotato a quello del pezzo: rotazione inversa attorno al centro
    cx, cy = x_left + w * cell / 2, y_top - h * cell / 2
    # Pillow ha girato la maschera di +angle (antiorario): si torna con -angle
    # (con +angle il pezzo usciva girato di 2*angle: a 45 gradi di traverso)
    t = math.radians(-angle)
    c, s = math.cos(t), math.sin(t)
    out = []
    for row in rows:
        r2 = []
        for x0, y0, x1, y1, p, f in row:
            a = (c * x0 - s * y0 + cx, s * x0 + c * y0 + cy)
            b = (c * x1 - s * y1 + cx, s * x1 + c * y1 + cy)
            r2.append((a[0], a[1], b[0], b[1], p, f))
        out.append(r2)
    return out


# ========================================================== contorni

def _no_diag(m: np.ndarray) -> np.ndarray:
    from ..fdm.signs3d import no_diagonals
    return no_diagonals(m)


def _rdp(pts: np.ndarray, tol: float) -> np.ndarray:
    keep = np.zeros(len(pts), bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        p, q = pts[a], pts[b]
        seg = q - p
        L = math.hypot(*seg)
        rel = pts[a + 1:b] - p
        if L < 1e-12:
            d = np.hypot(rel[:, 0], rel[:, 1])
        else:
            d = np.abs(rel[:, 0] * seg[1] - rel[:, 1] * seg[0]) / L
        i = int(np.argmax(d))
        if d[i] > tol:
            k = a + 1 + i
            keep[k] = True
            stack += [(a, k), (k, b)]
    return pts[keep]


def mask_contours(mask: np.ndarray, cell: float, x_left: float, y_top: float,
                  tol: float = 0.04) -> List[Path]:
    """Contorni chiusi (mm) di una maschera: esterni in senso antiorario,
    fori in senso orario. Passano per i punti medi dei lati dei pixel (le
    scalette in diagonale diventano rette) e vengono semplificati."""
    m = _no_diag(np.pad(mask, 1))
    up = np.zeros_like(m)
    up[1:] = m[:-1]
    dn = np.zeros_like(m)
    dn[:-1] = m[1:]
    lf = np.zeros_like(m)
    lf[:, 1:] = m[:, :-1]
    rt = np.zeros_like(m)
    rt[:, :-1] = m[:, 1:]
    nxt: Dict[Tuple[int, int], Tuple[int, int]] = {}
    R, C = np.nonzero(m & ~up)                     # lato in alto: sinistra -> destra
    for r, c in zip(R.tolist(), C.tolist()):
        nxt[(c, r)] = (c + 1, r)
    R, C = np.nonzero(m & ~rt)                     # destra: alto -> basso
    for r, c in zip(R.tolist(), C.tolist()):
        nxt[(c + 1, r)] = (c + 1, r + 1)
    R, C = np.nonzero(m & ~dn)                     # basso: destra -> sinistra
    for r, c in zip(R.tolist(), C.tolist()):
        nxt[(c + 1, r + 1)] = (c, r + 1)
    R, C = np.nonzero(m & ~lf)                     # sinistra: basso -> alto
    for r, c in zip(R.tolist(), C.tolist()):
        nxt[(c, r + 1)] = (c, r)
    loops: List[Path] = []
    seen = set()
    for start in list(nxt):
        if start in seen:
            continue
        loop = []
        v = start
        while v not in seen:
            seen.add(v)
            loop.append(v)
            v = nxt[v]
        if len(loop) < 4:
            continue
        a = np.array(loop, np.float64)
        mid = (a + np.roll(a, -1, axis=0)) / 2       # punti medi dei lati
        # pixel -> mm (padding di 1), y verso l'alto
        mm = np.empty_like(mid)
        mm[:, 0] = x_left + (mid[:, 0] - 1) * cell
        mm[:, 1] = y_top - (mid[:, 1] - 1) * cell
        # i lati sono presi in senso orario sullo schermo (y in giu'): con
        # la y in su diventa orario anche nel pezzo -> si gira, cosi' gli
        # esterni sono antiorari (area > 0) e i fori orari (area < 0)
        mm = mm[::-1]
        closed = np.vstack([mm, mm[:1]])
        simp = _rdp(closed, tol)
        if len(simp) >= 4:
            loops.append([(float(x), float(y)) for x, y in simp])
    return loops


def signed_area(p: Path) -> float:
    a = 0.0
    for (x0, y0), (x1, y1) in zip(p, p[1:]):
        a += x0 * y1 - x1 * y0
    return a / 2


def order_cuts(loops: List[Path]) -> List[Path]:
    """Prima i fori (orari), poi gli esterni; ognuno vicino al precedente."""
    holes = [p for p in loops if signed_area(p) < 0]
    outer = [p for p in loops if signed_area(p) >= 0]
    out: List[Path] = []
    pos = (0.0, 0.0)
    for group in (holes, outer):
        rest = list(group)
        while rest:
            i = min(range(len(rest)), key=lambda k: (rest[k][0][0] - pos[0]) ** 2 + (rest[k][0][1] - pos[1]) ** 2)
            p = rest.pop(i)
            out.append(p)
            pos = p[-1]
    return out


# ============================================================ G-code

def _fmt(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def program_gcode(prog: Program, machine: dict) -> Tuple[str, float]:
    """(G-code, minuti stimati)."""
    laser = machine.get("laser") or {}
    makera = "makera_laser" in str(machine.get("postprocessor") or machine.get("gcode_dialect") or "").lower()
    s_max = 100.0 if makera else float(laser.get("s_max", 1000))
    L: List[str] = ["G21", "G90", "G17"]
    t_min = 0.0
    pos = (0.0, 0.0)

    def S(p: float) -> str:
        return _fmt(round(max(0.0, min(100.0, p)) * s_max / 100.0, 1))

    def dist(a, b):
        return math.hypot(b[0] - a[0], b[1] - a[1])

    rapid = float((machine.get("limits") or {}).get("max_rapid") or 3000) or 3000
    if makera:
        L += ["; FabCompass - Makera laser: G0 raggio spento, G1 acceso, S = % 0-100", "M321"]
    else:
        L += [f"; FabCompass - Grbl laser (laser mode $32=1): S = % x {int(s_max)}/100 ($30={int(s_max)})",
              "M4 S0"]
    for op in prog.ops:
        L.append(f"; {op.label}")
        if isinstance(op, RasterOp):
            # Makera: la potenza cambia solo con M3 fra un segmento e l'altro;
            # pochi valori (griglia di prova) vanno, le sfumature (16 livelli
            # lungo ogni riga) non sono verificate sul firmware
            if makera and len({s[4] for row in op.rows for s in row}) > 12:
                raise ValueError("Le sfumature (potenza che cambia) funzionano solo con i laser "
                                 "Grbl: sulla Makera scegli «puntini».")
            fwd = True
            cur_power = None
            for row in op.rows:
                segs = row if fwd else [(s[2], s[3], s[0], s[1], s[4], s[5]) for s in reversed(row)]
                x0, y0, x1, y1 = segs[0][:4]
                L_ = math.hypot(x1 - x0, y1 - y0) or 1.0
                ux, uy = (x1 - x0) / L_, (y1 - y0) / L_
                ov = op.overscan
                start = (x0 - ux * ov, y0 - uy * ov)
                L.append(f"G0 X{_fmt(start[0])} Y{_fmt(start[1])}" + ("" if makera else " S0"))
                t_min += dist(pos, start) / rapid
                pos = start
                for (a0, b0, a1, b1, p, f) in segs:
                    if makera:
                        if cur_power != p:
                            L.append(f"M3 S{_fmt(p)}")
                            cur_power = p
                        if dist(pos, (a0, b0)) > 1e-6:
                            L.append(f"G0 X{_fmt(a0)} Y{_fmt(b0)}")
                        L.append(f"G1 X{_fmt(a1)} Y{_fmt(b1)} F{_fmt(f)}")
                    else:
                        if dist(pos, (a0, b0)) > 1e-6:
                            L.append(f"G1 X{_fmt(a0)} Y{_fmt(b0)} S0 F{_fmt(f)}")
                        L.append(f"G1 X{_fmt(a1)} Y{_fmt(b1)} S{S(p)} F{_fmt(f)}")
                    t_min += (dist(pos, (a0, b0)) + dist((a0, b0), (a1, b1))) / f
                    pos = (a1, b1)
                lx, ly = segs[-1][2], segs[-1][3]
                end = (lx + ux * ov, ly + uy * ov)
                L.append(f"G1 X{_fmt(end[0])} Y{_fmt(end[1])} S0" if not makera
                         else f"G0 X{_fmt(end[0])} Y{_fmt(end[1])}")
                t_min += ov * 2 / segs[0][5]
                pos = end
                fwd = not fwd
        else:
            for pth in op.paths:
                for _k in range(max(1, op.passes)):
                    L.append(f"G0 X{_fmt(pth[0][0])} Y{_fmt(pth[0][1])}" + ("" if makera else " S0"))
                    t_min += dist(pos, pth[0]) / rapid
                    pos = pth[0]
                    if makera:
                        L.append(f"M3 S{_fmt(op.power)}")
                    first = True
                    for x, y in pth[1:]:
                        if makera:
                            L.append(f"G1 X{_fmt(x)} Y{_fmt(y)}" + (f" F{_fmt(op.feed)}" if first else ""))
                        else:
                            L.append(f"G1 X{_fmt(x)} Y{_fmt(y)} S{S(op.power)}"
                                     + (f" F{_fmt(op.feed)}" if first else ""))
                        first = False
                        t_min += dist(pos, (x, y)) / op.feed
                        pos = (x, y)
                    if makera:
                        L.append("M5")
    L.append("M5")
    if makera:
        L += ["M322", "M30"]
    else:
        L += ["G0 X0 Y0", "M2"]
    return "\n".join(L) + "\n", t_min


def program_preview(prog: Program, machine_id: str, max_segs: int = 40000) -> dict:
    """Anteprima per il visualizzatore (righe diradate se sono troppe)."""
    paths = []
    rapid = []
    nseg = sum(len(r) for op in prog.ops if isinstance(op, RasterOp) for r in op.rows)
    step = max(1, int(math.ceil(nseg / max_segs)))
    for op in prog.ops:
        if isinstance(op, RasterOp):
            for i, row in enumerate(op.rows):
                if i % step:
                    continue
                for s in row:
                    paths.append({"type": "engrave_fill", "tool": "laser", "laser_on": True,
                                  "points": [[s[0], s[1], 0.0], [s[2], s[3], 0.0]]})
        else:
            for p in op.paths:
                paths.append({"type": "profile" if op.kind == "cut" else "engrave_2d",
                              "tool": "laser", "laser_on": True,
                              "points": [[x, y, 0.0] for x, y in p]})
    x0, y0, x1, y1 = prog.bounds()
    return {"unit": "mm", "machine_id": machine_id, "paths": paths + rapid,
            "bounds": {"min_x": round(x0, 3), "min_y": round(y0, 3), "max_x": round(x1, 3),
                       "max_y": round(y1, 3), "width": round(x1 - x0, 3), "height": round(y1 - y0, 3)},
            "warnings": list(prog.notes),
            "simplified": step > 1}


def _row_pitch(t: np.ndarray) -> float:
    """Distanza fra le righe: la differenza piu' frequente fra le quote
    (con le copie le righe di pezzi diversi non stanno sulla stessa griglia)."""
    u = np.unique(np.round(t, 4))
    if len(u) < 2:
        return 0.1
    dd = np.round(np.diff(u), 4)
    dd = dd[dd > 1e-4]
    if not len(dd):
        return 0.1
    vals, cnt = np.unique(dd, return_counts=True)
    return float(min(1.0, vals[int(np.argmax(cnt))]))


def _strips(A: np.ndarray, segs: np.ndarray, s_left: float, t_top: float, k: float, h: float) -> None:
    """Disegna in A (potenza max per pixel) ogni segmento come la striscia
    che brucia davvero: alta h attorno alla sua riga. Un pixel appartiene a
    una striscia se il suo CENTRO ci cade dentro (intervalli semiaperti),
    cosi' strisce vicine non lasciano buchi ne' si sovrappongono (prima le
    righe larghe 1 pixel davano righine chiare a intervalli regolari).
    segs: colonne s0 s1 t potenza, in un riferimento dove le righe sono
    orizzontali (s verso destra, t verso l'alto)."""
    Hn, Wn = A.shape
    eps = 1e-6
    r_lo = np.ceil(np.round((t_top - segs[:, 2] - h / 2) * k - 0.5, 6) - eps).astype(int)
    r_hi = np.ceil(np.round((t_top - segs[:, 2] + h / 2) * k - 0.5, 6) - eps).astype(int)
    c_lo = np.ceil(np.round((segs[:, 0] - s_left) * k - 0.5, 6) - eps).astype(int)
    c_hi = np.ceil(np.round((segs[:, 1] - s_left) * k - 0.5, 6) - eps).astype(int)
    r_lo, r_hi = np.clip(r_lo, 0, Hn), np.clip(r_hi, 0, Hn)
    c_lo, c_hi = np.clip(c_lo, 0, Wn), np.clip(c_hi, 0, Wn)
    ok = (r_hi > r_lo) & (c_hi > c_lo)
    segs, r_lo, r_hi, c_lo, c_hi = segs[ok], r_lo[ok], r_hi[ok], c_lo[ok], c_hi[ok]
    # stesse righe di pixel -> un profilo per gruppo (somme a differenze)
    key = r_lo * (Hn + 1) + r_hi
    order = np.argsort(key, kind="stable")
    key = key[order]
    starts = np.flatnonzero(np.concatenate([[True], key[1:] != key[:-1]]))
    ends = np.concatenate([starts[1:], [len(key)]])
    for a, b in zip(starts, ends):
        idx = order[a:b]
        diff = np.zeros(Wn + 1, np.float32)
        p = segs[idx, 3].astype(np.float32)
        np.add.at(diff, c_lo[idx], p)
        np.add.at(diff, c_hi[idx], -p)
        prof = np.cumsum(diff)[:Wn]
        ra, rb = r_lo[idx[0]], r_hi[idx[0]]
        np.maximum(A[ra:rb], prof[None, :], out=A[ra:rb])


def _raster_power(prog: Program, x0: float, y1: float, Wn: int, Hn: int, k: float) -> np.ndarray:
    """Potenza (0..100) per pixel della vista dall'alto, centri dei pixel a
    x0 + (c+0,5)/k, y1 - (r+0,5)/k."""
    A = np.zeros((Hn, Wn), np.float32)
    for op in prog.ops:
        if not isinstance(op, RasterOp):
            continue
        segs = np.array([s for row in op.rows for s in row], np.float64).reshape(-1, 6)
        if not len(segs):
            continue
        L = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
        segs, L = segs[L > 1e-9], L[L > 1e-9]
        if not len(segs):
            continue
        # pezzi girati in versi diversi (foglio con piu' oggetti, copie di
        # traverso): ogni verso delle righe si disegna per conto suo
        d = (segs[:, 2:4] - segs[:, 0:2]) / L[:, None]
        flip = (d[:, 0] < -1e-9) | ((np.abs(d[:, 0]) <= 1e-9) & (d[:, 1] < 0))
        d[flip] *= -1
        keys = np.round(d, 3)
        for key in np.unique(keys, axis=0):
            sel = np.all(keys == key, axis=1)
            _raster_dir(A, segs[sel], L[sel], x0, y1, Wn, Hn, k)
    return A


def _raster_dir(A: np.ndarray, segs: np.ndarray, L: np.ndarray, x0: float, y1: float,
                Wn: int, Hn: int, k: float) -> None:
    """Righe tutte nello stesso verso, disegnate in A."""
    i = int(np.argmax(L))
    dx, dy = (segs[i, 2] - segs[i, 0]) / L[i], (segs[i, 3] - segs[i, 1]) / L[i]
    if dx < -1e-9 or (abs(dx) <= 1e-9 and dy < 0):
        dx, dy = -dx, -dy
    nx, ny = -dy, dx
    sa = segs[:, 0] * dx + segs[:, 1] * dy
    sb = segs[:, 2] * dx + segs[:, 3] * dy
    t = segs[:, 0] * nx + segs[:, 1] * ny
    st = np.stack([np.minimum(sa, sb), np.maximum(sa, sb), t, segs[:, 4]], 1)
    h = _row_pitch(t)
    if abs(dy) < 1e-9:                       # righe orizzontali: direttamente
        _strips(A, st, x0, y1, k, h)
        return
    # righe inclinate: disegno nel riferimento delle righe e riporto
    smin, smax = st[:, 0].min() - h, st[:, 1].max() + h
    tmin, tmax = t.min() - h, t.max() + h
    Tw, Th = int((smax - smin) * k) + 2, int((tmax - tmin) * k) + 2
    Tm = np.zeros((Th, Tw), np.float32)
    _strips(Tm, st, smin, tmax, k, h)
    bx0, by0, bx1, by1 = (min(segs[:, 0].min(), segs[:, 2].min()) - h, min(segs[:, 1].min(), segs[:, 3].min()) - h,
                          max(segs[:, 0].max(), segs[:, 2].max()) + h, max(segs[:, 1].max(), segs[:, 3].max()) + h)
    c0 = max(0, int((bx0 - x0) * k)); c1 = min(Wn, int((bx1 - x0) * k) + 2)
    r0 = max(0, int((y1 - by1) * k)); r1 = min(Hn, int((y1 - by0) * k) + 2)
    if c1 <= c0 or r1 <= r0:
        return
    X = (x0 + (np.arange(c0, c1, dtype=np.float32) + 0.5) / k)[None, :]
    Y = (y1 - (np.arange(r0, r1, dtype=np.float32) + 0.5) / k)[:, None]
    S, T = X * dx + Y * dy, X * nx + Y * ny
    ci = np.floor((S - smin) * k).astype(int)
    ri = np.floor((tmax - T) * k).astype(int)
    inside = (ci >= 0) & (ci < Tw) & (ri >= 0) & (ri < Th)
    v = np.zeros(inside.shape, np.float32)
    v[inside] = Tm[ri[inside], ci[inside]]
    np.maximum(A[r0:r1, c0:c1], v, out=A[r0:r1, c0:c1])


def program_png(prog: Program, sheet: Optional[Tuple[float, float]] = None, max_px: int = 900) -> bytes:
    """Vista dall'alto: incisioni color legno bruciato (disegnate fini e poi
    ridotte, cosi' puntini e righe diventano toni come sul pezzo), linee
    incise blu, tagli rossi; il foglio con il bordo grigio."""
    x0, y0, x1, y1 = prog.bounds()
    if sheet:
        x0, y0, x1, y1 = min(x0, 0), min(y0, 0), max(x1, sheet[0]), max(y1, sheet[1])
    W, H = max(1e-3, x1 - x0), max(1e-3, y1 - y0)
    k_out = max_px / max(W, H)
    k = min(12.0, max(k_out, 3000 / max(W, H)))   # fine: ~0,1 mm per pixel o meglio
    Wn, Hn = max(1, int(round(W * k))), max(1, int(round(H * k)))
    A = _raster_power(prog, x0, y1, Wn, Hn, k)
    burn = np.clip(A / 100.0, 0, 1)
    on = (A > 0).astype(np.float32)
    g = 200 - 170 * burn
    bg = np.array([245, 238, 225], np.float32)
    rgb = np.empty((Hn, Wn, 3), np.float32)
    for ch, f in enumerate((0.75, 0.55, 0.35)):
        rgb[..., ch] = on * g * f + (1 - on) * bg[ch]
    big = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    # puntini e retino da 0,1 mm sono grandi quasi come un pixel della vista:
    # senza sfocare un po' (come il punto del laser sul legno) danno il moire'
    sigma = float(max(0.06 * k, 0.6 * k / k_out))
    if sigma >= 0.5 and on.any():
        from PIL import ImageFilter
        big = big.filter(ImageFilter.GaussianBlur(sigma))
    small = big.resize((max(1, int(W * k_out)), max(1, int(H * k_out))), Image.BOX)
    img = Image.new("RGB", (small.width + 4, small.height + 4), (245, 238, 225))
    img.paste(small, (2, 2))

    def P(x, y, kk=k_out):
        return (2 + (x - x0) * kk, 2 + (y1 - y) * kk)
    d = ImageDraw.Draw(img)
    if sheet:
        d.rectangle([2, 2, img.width - 3, img.height - 3], outline=(180, 170, 150))
    for op in prog.ops:
        if isinstance(op, VectorOp):
            col = (220, 40, 40) if op.kind == "cut" else (40, 80, 220)
            for p in op.paths:
                d.line([P(x, y, k_out) for x, y in p], fill=col, width=1)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ============================================ SVG per Bambu Suite / MakerWorld

# Colori come quelli che Bambu Suite usa per le lavorazioni nei suoi .lac
# (lac2svg / OpenPrintHQ: taglio "244 67 54", linea "33 150 243", pieno
# "33 33 33"): importato l'SVG, i colori dicono cosa fare con ogni parte.
SVG_CUT = "#F44336"
SVG_LINE = "#2196F3"
SVG_FILL = "#212121"
SVG_PX_MM = 10.0          # incisioni a toni: 0,1 mm per pixel
SVG_MAX_PX = 6000


def _svg_d(paths: Sequence[Path], X0: float, Y1: float, close: bool) -> str:
    out = []
    for p in paths:
        if len(p) < 2:
            continue
        pts = " L ".join(f"{x - X0:.3f} {Y1 - y:.3f}" for x, y in p)
        out.append("M " + pts + (" Z" if close else ""))
    return " ".join(out)


def program_svg(prog: Program, title: str = "FabCompass") -> str:
    """Il lavoro come SVG in millimetri, da aprire in Bambu Suite (e da lì
    salvare il .lac per MakerWorld) o in LightBurn/xTool Creative Space:
    - incisioni piene (una sola potenza: scritte, disegni) -> forme nere;
    - incisioni a toni (foto a puntini, sfumature) -> immagine in grigi
      (più scuro = più bruciato), già retinata come la incide FabCompass;
    - incisioni di linee -> tratti blu; tagli -> tratti rossi.
    Potenze e velocità non passano: ogni programma usa le sue per il
    materiale scelto."""
    import base64
    from xml.sax.saxutils import escape
    x0, y0, x1, y1 = prog.bounds()
    W, H = max(0.1, x1 - x0), max(0.1, y1 - y0)
    body: List[str] = []
    for i, op in enumerate(prog.ops):
        if isinstance(op, RasterOp):
            segs = [s for row in op.rows for s in row]
            if not segs:
                continue
            sx0 = min(min(s[0], s[2]) for s in segs) - 0.2
            sx1 = max(max(s[0], s[2]) for s in segs) + 0.2
            sy0 = min(min(s[1], s[3]) for s in segs) - 0.2
            sy1 = max(max(s[1], s[3]) for s in segs) + 0.2
            k = min(SVG_PX_MM, SVG_MAX_PX / max(sx1 - sx0, sy1 - sy0))
            Wn, Hn = max(1, int(math.ceil((sx1 - sx0) * k))), max(1, int(math.ceil((sy1 - sy0) * k)))
            A = _raster_power(Program([op]), sx0, sy1, Wn, Hn, k)
            powers = np.array([s[4] for s in segs])
            if float(powers.max() - powers.min()) < 0.5:
                loops = mask_contours(A > 0, 1.0 / k, sx0, sy1)
                # una foto retinata a puntini ha una sola potenza ma migliaia
                # di forme minuscole: quella resta un'immagine
                areas = np.abs([signed_area(p) for p in loops]) if loops else np.zeros(0)
                if loops and len(loops) <= 3000 and float(np.median(areas)) >= 0.3:
                    body.append(f'  <path id="incisione-{i + 1}" fill="{SVG_FILL}" fill-rule="evenodd" '
                                f'stroke="none" d="{_svg_d(loops, x0, y1, True)}"/>')
                    continue
                if not loops:
                    continue
            # toni, non la potenza del nostro laser: il punto più bruciato è nero
            tone = np.clip(A / max(1e-6, float(powers.max())), 0, 1)
            if float(powers.max() - powers.min()) < 0.5:
                # foto già retinata (puntini a potenza unica): sfocata appena
                # torna a toni di grigio, che Bambu Suite & co. retinano a modo
                # loro (i puntini da 0,1 mm del nostro laser non sono i loro)
                from scipy.ndimage import gaussian_filter
                tone = np.clip(gaussian_filter(tone, 0.25 * k) * 1.0, 0, 1)
            gray = (255 - tone * 255).astype(np.uint8)
            buf = io.BytesIO()
            Image.fromarray(gray, "L").save(buf, "PNG", optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            body.append(f'  <image id="incisione-{i + 1}" x="{sx0 - x0:.3f}" y="{y1 - sy1:.3f}" '
                        f'width="{Wn / k:.3f}" height="{Hn / k:.3f}" preserveAspectRatio="none" '
                        f'xlink:href="data:image/png;base64,{b64}"/>')
        elif isinstance(op, VectorOp):
            col = SVG_CUT if op.kind == "cut" else SVG_LINE
            name = "taglio" if op.kind == "cut" else "linee"
            closed = [p for p in op.paths if len(p) > 2 and p[0] == p[-1]]
            opened = [p for p in op.paths if not (len(p) > 2 and p[0] == p[-1])]
            d = " ".join(x for x in (_svg_d([p[:-1] for p in closed], x0, y1, True),
                                     _svg_d(opened, x0, y1, False)) if x)
            if d:
                body.append(f'  <path id="{name}-{i + 1}" fill="none" stroke="{col}" '
                            f'stroke-width="0.1" d="{d}"/>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{W:.3f}mm" height="{H:.3f}mm" viewBox="0 0 {W:.3f} {H:.3f}">\n'
            f'  <title>{escape(title)}</title>\n'
            '  <desc>FabCompass: nero = incisione piena, immagine = incisione a toni, '
            'blu = incisione di linee, rosso = taglio.</desc>\n'
            + "\n".join(body) + "\n</svg>\n")


# ======================================================= prova del riquadro

def frame_gcode(bounds: Tuple[float, float, float, float], machine: dict, mode: str = "spento",
                feed: float = 3000.0) -> str:
    """La testa percorre il rettangolo che contiene il lavoro: "spento" (solo
    movimento) o "luce" (raggio all'1%, si vede il puntino senza bruciare)."""
    x0, y0, x1, y1 = bounds
    laser = machine.get("laser") or {}
    makera = "makera_laser" in str(machine.get("postprocessor") or machine.get("gcode_dialect") or "").lower()
    s_max = float(laser.get("s_max", 1000))
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    L = ["G21", "G90", f"; FabCompass - prova del riquadro ({'raggio all 1%' if mode == 'luce' else 'laser spento'})"]
    if makera:
        L.append("M321")
        L.append(f"G0 X{_fmt(x0)} Y{_fmt(y0)}")
        if mode == "luce":
            L.append("M323")                       # modo test: potenza minima di messa a fuoco
            L += [f"G1 X{_fmt(x)} Y{_fmt(y)} F{_fmt(feed)}" for x, y in pts[1:]]
            L.append("M324")
        else:
            L += [f"G0 X{_fmt(x)} Y{_fmt(y)}" for x, y in pts[1:]]
        L += ["M5", "M322", "M30"]
    else:
        L.append(f"G0 X{_fmt(x0)} Y{_fmt(y0)}")
        if mode == "luce":
            L.append(f"M3 S{_fmt(max(1.0, s_max * 0.01))}")
            L += [f"G1 X{_fmt(x)} Y{_fmt(y)} F{_fmt(feed)}" for x, y in pts[1:]]
            L.append("M5")
        else:
            L.append("M5")
            L += [f"G1 X{_fmt(x)} Y{_fmt(y)} S0 F{_fmt(feed)}" for x, y in pts[1:]]
        L += ["G0 X0 Y0", "M2"]
    return "\n".join(L) + "\n"


# ===================================================== copie e incastro

@dataclass
class Item:
    program: Program
    footprint: np.ndarray       # bool, righe dall'alto, a NEST_CELL mm, programma all'origine
    w: float
    h: float


NEST_CELL = 1.0


def footprint_of(prog: Program, fill: Optional[np.ndarray] = None) -> np.ndarray:
    """Impronta del pezzo (programma gia' all'origine): area dei tagli
    chiusi + righe incise, a NEST_CELL mm."""
    x0, y0, x1, y1 = prog.bounds()
    w = max(1, int(math.ceil((x1 - x0) / NEST_CELL)) + 1)
    h = max(1, int(math.ceil((y1 - y0) / NEST_CELL)) + 1)
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)

    def P(x, y):
        return ((x - x0) / NEST_CELL, (y1 - y) / NEST_CELL)
    if not any(isinstance(op, VectorOp) and op.kind == "cut" for op in prog.ops):
        # niente da ritagliare (es. solo scritta): ogni copia occupa il suo
        # rettangolo, altrimenti le lettere di copie diverse si mescolano
        return np.ones((h, w), bool)
    for op in prog.ops:
        if isinstance(op, RasterOp):
            for row in op.rows:
                for s in row:
                    d.line([P(s[0], s[1]), P(s[2], s[3])], fill=255, width=2)
        else:
            for p in op.paths:
                if op.kind == "cut" and signed_area(p) > 0:
                    d.polygon([P(x, y) for x, y in p], fill=255)
                d.line([P(x, y) for x, y in p], fill=255, width=2)
    return np.asarray(img) > 0


def merge_rows(rows: List[List[Seg]]) -> List[List[Seg]]:
    """Righe alla stessa quota (copie affiancate) unite in una sola passata."""
    groups: Dict[Tuple[str, float], List[Seg]] = {}
    for row in rows:
        for s in row:
            if abs(s[1] - s[3]) < 1e-6:            # orizzontale
                a, b = sorted([(s[0], s[1]), (s[2], s[3])])
                groups.setdefault(("h", round(s[1], 3)), []).append((a[0], a[1], b[0], b[1], s[4], s[5]))
            elif abs(s[0] - s[2]) < 1e-6:          # verticale (copia ruotata)
                a, b = sorted([(s[1], s[0]), (s[3], s[2])])
                groups.setdefault(("v", round(s[0], 3)), []).append((s[0], a[0], s[2], b[0], s[4], s[5]))
            else:
                groups.setdefault(("d", id(row)), []).append(s)
    out: List[List[Seg]] = []
    for (kind, q), segs in sorted(groups.items(), key=lambda kv: (kv[0][0], -kv[0][1] if kv[0][0] != "d" else 0)):
        if kind == "h":
            segs.sort(key=lambda s: s[0])
        elif kind == "v":
            segs.sort(key=lambda s: s[1])
        out.append(segs)
    return out


def _rot_fp(fp: np.ndarray, rot: int) -> np.ndarray:
    return np.rot90(fp, rot)


def nest(item_prog: Program, copies: int, sheet_w: float, sheet_h: float, spacing: float = 3.0,
         margin: float = 2.0, smart: bool = True, rotate90: bool = False) -> Tuple[Program, int, List[str]]:
    """Mette `copies` copie del pezzo sul foglio. smart = prova anche
    l'incastro delle forme (impronta reale, pezzi anche capovolti) e tiene
    la disposizione con piu' pezzi; altrimenti griglia ordinata.
    (programma, copie messe, note)."""
    if smart and copies > 1:
        a = _nest(item_prog, copies, sheet_w, sheet_h, spacing, margin, False, rotate90)
        b = _nest(item_prog, copies, sheet_w, sheet_h, spacing, margin, True, rotate90)
        return b if b[1] > a[1] else a
    return _nest(item_prog, copies, sheet_w, sheet_h, spacing, margin, False, rotate90)


def _nest(item_prog: Program, copies: int, sheet_w: float, sheet_h: float, spacing: float,
          margin: float, smart: bool, rotate90: bool) -> Tuple[Program, int, List[str]]:
    base = item_prog.moved_to_origin()
    notes: List[str] = []
    fp0 = footprint_of(base)
    from scipy.ndimage import binary_dilation
    gap = max(1, int(round(spacing / NEST_CELL)))
    SW = int(sheet_w / NEST_CELL)
    SH = int(sheet_h / NEST_CELL)
    mg = int(math.ceil(margin / NEST_CELL))
    out = Program([], list(base.notes))
    placed = 0
    x0, y0, x1, y1 = base.bounds()
    iw, ih = x1 - x0, y1 - y0
    if not smart or copies == 1:
        # griglia: si sceglie il verso con piu' posti
        best = None
        for rot in ((0, 1) if rotate90 else (0,)):
            w, h = (iw, ih) if rot == 0 else (ih, iw)
            nx = int((sheet_w - 2 * margin + spacing) // (w + spacing))
            ny = int((sheet_h - 2 * margin + spacing) // (h + spacing))
            if best is None or nx * ny > best[0] or (nx * ny >= copies and best[0] < copies):
                best = (nx * ny, rot, nx, ny, w, h)
            if nx * ny >= copies:
                best = (nx * ny, rot, nx, ny, w, h)
                break
        cap, rot, nx, ny, w, h = best
        n = min(copies, cap)
        for i in range(n):
            cx, cy = i % max(1, nx), i // max(1, nx)
            p = base.transformed(rot)
            bx0, by0, _bx1, _by1 = p.bounds()
            p = p.transformed(0, margin + cx * (w + spacing) - bx0, margin + cy * (h + spacing) - by0)
            out.ops += p.ops
        placed = n
    else:
        occ = np.zeros((SH, SW), bool)
        border = np.ones((SH, SW), bool)
        if mg:
            border[mg:SH - mg, mg:SW - mg] = False
        else:
            border[:] = False
        fps = {rot: _rot_fp(fp0, rot) for rot in ((0, 1, 2, 3) if rotate90 else (0, 2))}
        for _n in range(copies):
            best = None
            grown = binary_dilation(occ, iterations=gap) | border if occ.any() else border.copy()
            G = None
            for rot, fp in fps.items():
                fh, fw = fp.shape
                if fh > SH or fw > SW:
                    continue
                s = (SH + fh, SW + fw)
                F = np.fft.rfft2(grown.astype(np.float32), s) * np.fft.rfft2(fp[::-1, ::-1].astype(np.float32), s)
                hit = np.fft.irfft2(F, s)[fh - 1:SH, fw - 1:SW] > 0.5   # angolo in alto a sinistra
                free = np.argwhere(~hit)
                if not len(free):
                    continue
                # gravita' in basso a sinistra: bordo basso piu' giu', poi piu' a sinistra
                bottom = free[:, 0] + fh
                k = np.lexsort((free[:, 1], -bottom))[0]
                r, c = int(free[k, 0]), int(free[k, 1])
                score = (-(r + fh), c, fh)
                if best is None or score < best[0]:
                    best = (score, rot, r, c)
            if best is None:
                break
            _s, rot, r, c = best
            fp = fps[rot]
            fh, fw = fp.shape
            occ[r:r + fh, c:c + fw] |= fp
            p = base.transformed(rot)
            bx0, _by0, _bx1, by1 = p.bounds()
            # (r, c) = angolo in alto a sinistra in celle, y del foglio verso l'alto
            p = p.transformed(0, c * NEST_CELL - bx0, (SH - r) * NEST_CELL - by1)
            out.ops += p.ops
            placed += 1
    if placed < copies:
        notes.append(f"Sul foglio ne stanno {placed} su {copies}: le altre falle in un secondo foglio.")
    out.ops = finish_ops(out.ops)
    return out, placed, notes


def finish_ops(ops: List[object]) -> List[object]:
    """Ordine sul foglio: tutte le incisioni prima, poi le linee, poi i
    tagli (prima i fori): i pezzi non si muovono mentre si incide."""
    rasters = [op for op in ops if isinstance(op, RasterOp)]
    lines = [op for op in ops if isinstance(op, VectorOp) and op.kind != "cut"]
    cuts = [op for op in ops if isinstance(op, VectorOp) and op.kind == "cut"]
    merged: List[object] = []
    if rasters:
        merged.append(RasterOp(merge_rows([r for op in rasters for r in op.rows]),
                               rasters[0].label, rasters[0].overscan))
    merged += lines
    if cuts:
        by_param: Dict[Tuple[float, float, int], List[Path]] = {}
        for op in cuts:
            by_param.setdefault((op.power, op.feed, op.passes), []).extend(op.paths)
        for (pw, fd, ps), paths in by_param.items():
            merged.append(VectorOp(order_cuts(paths), pw, fd, ps, "taglio", "cut"))
    return merged


# ======================================== foglio con oggetti diversi (2026-12-07)

def _place(occ: np.ndarray, border: np.ndarray, gap: int, fps: Dict[int, np.ndarray]):
    """Posto libero piu' in basso a sinistra per una delle impronte:
    (rot, riga, colonna) dell'angolo in alto a sinistra, o None."""
    from scipy.ndimage import binary_dilation
    SH, SW = occ.shape
    grown = binary_dilation(occ, iterations=gap) | border if occ.any() else border.copy()
    best = None
    for rot, fp in fps.items():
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
        score = (-(r + fh), c, fh)
        if best is None or score < best[0]:
            best = (score, rot, r, c)
    return None if best is None else best[1:]


def nest_many(items: Sequence[Tuple[Program, int]], sheet_w: float, sheet_h: float,
              spacing: float = 3.0, margin: float = 2.0, rotate90: bool = False,
              max_sheets: int = 20) -> Tuple[List[Tuple[Program, List[int]]], List[int]]:
    """Pezzi diversi (programma, copie) sullo stesso foglio, con l'incastro
    delle forme; quello che non ci sta va su un altro foglio.
    -> ([(programma del foglio, copie messe per pezzo)], pezzi troppo grandi)."""
    SW = int(sheet_w / NEST_CELL)
    SH = int(sheet_h / NEST_CELL)
    mg = int(math.ceil(margin / NEST_CELL))
    gap = max(1, int(round(spacing / NEST_CELL)))
    border = np.ones((SH, SW), bool)
    if mg and SH > 2 * mg and SW > 2 * mg:
        border[mg:SH - mg, mg:SW - mg] = False
    elif not mg:
        border[:] = False
    bases, fps_all, too_big = [], [], []
    for i, (prog, _n) in enumerate(items):
        base = prog.moved_to_origin()
        fp0 = footprint_of(base)
        fps = {rot: _rot_fp(fp0, rot) for rot in ((0, 1, 2, 3) if rotate90 else (0, 2))}
        if not any(f.shape[0] <= SH - 2 * mg and f.shape[1] <= SW - 2 * mg for f in fps.values()):
            too_big.append(i)
        bases.append(base)
        fps_all.append(fps)
    # prima i pezzi piu' grandi, poi i piccoli negli spazi rimasti
    order = sorted((i for i in range(len(items)) if i not in too_big),
                   key=lambda i: -int(fps_all[i][0].sum()))
    sheets: List[dict] = []
    for i in order:
        full: set = set()          # fogli dove questo pezzo non entra piu'
        for _c in range(items[i][1]):
            spot = None
            for k, sh in enumerate(sheets):
                if k in full:
                    continue
                spot = _place(sh["occ"], border, gap, fps_all[i])
                if spot:
                    break
                full.add(k)
            if spot is None:
                if len(sheets) >= max_sheets:
                    break
                sheets.append({"occ": np.zeros((SH, SW), bool), "ops": [], "counts": [0] * len(items)})
                k = len(sheets) - 1
                spot = _place(sheets[k]["occ"], border, gap, fps_all[i])
                if spot is None:
                    break
            rot, r, c = spot
            sh = sheets[k]
            fp = fps_all[i][rot]
            fh, fw = fp.shape
            sh["occ"][r:r + fh, c:c + fw] |= fp
            p = bases[i].transformed(rot)
            bx0, _by0, _bx1, by1 = p.bounds()
            p = p.transformed(0, c * NEST_CELL - bx0, (SH - r) * NEST_CELL - by1)
            sh["ops"] += p.ops
            sh["counts"][i] += 1
    out = [(Program(finish_ops(sh["ops"]), []), sh["counts"]) for sh in sheets]
    return out, too_big
