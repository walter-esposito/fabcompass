"""PCB da file Gerber ed Excellon (2026-11-21): EasyEDA, Eagle, KiCad,
Altium... qualsiasi programma, non solo KiCad.

- Gerber RS-274X (rame): unita' (MO), formato (FS), aperture C/R/O/P,
  D01 tratti, D02 spostamenti, D03 flash, archi G02/G03 (G75), regioni
  G36/G37, polarita' LPD/LPC. Il rame viene disegnato su una griglia fine.
- Isolamento: il bordo del rame allargato del raggio dell'incisore e'
  il percorso della fresa (gira ATTORNO alle piste senza toccarle).
- Contorno (Edge.Cuts / .gm1 / .gko): rettangolo d'ingombro; senza, il
  rame piu' 3 mm.
- Excellon (.drl / .xln): fori; quelli da almeno 1,5 mm vengono fresati
  (un diametro, il piu' frequente), i piu' piccoli vengono segnati con un
  puntino da forare a mano.

Il risultato sono i parametri PcbParams della scheda PCB (come l'import
KiCad): stessa anteprima e stesso lavoro. Codice originale (formato
pubblico Ucamco; idea: pcb2gcode/FlatCAM).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from ..laser import raster as R
from . import pcbgen

CELL = 0.025          # mm per pixel del rame
Point = Tuple[float, float]


class GerberError(ValueError):
    pass


# ---------------------------------------------------------------- Gerber

class _Ap:
    def __init__(self, kind: str, params: List[float]):
        self.kind, self.p = kind, params


def _num(v: str, fmt: Tuple[int, int], scale: float) -> float:
    if "." in v:
        return float(v) * scale
    neg = v.startswith("-")
    digits = v.lstrip("+-")
    n = int(digits) / (10 ** fmt[1])
    return (-n if neg else n) * scale


def parse_gerber(text: str) -> Dict[str, object]:
    """Primitive del rame in mm: [('flash', ap, x, y), ('line', ap, pts),
    ('region', pts), con polarita']."""
    scale = 1.0
    fmt = (3, 6)
    aps: Dict[str, _Ap] = {}
    cur: Optional[_Ap] = None
    x = y = 0.0
    mode = "G01"
    region: Optional[List[Point]] = None
    regions_out = []
    dark = True
    prims: List[tuple] = []
    for raw in re.split(r"[\r\n]+", text):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("%"):
            body = line.strip("%").rstrip("*")
            if body.startswith("MOIN"):
                scale = 25.4
            elif body.startswith("MOMM"):
                scale = 1.0
            elif body.startswith("FS"):
                m = re.search(r"X(\d)(\d)Y(\d)(\d)", body)
                if m:
                    fmt = (int(m.group(1)), int(m.group(2)))
            elif body.startswith("AD"):
                m = re.match(r"ADD(\d+)([A-Za-z_]+),?([^*]*)", body)
                if m:
                    params = [float(v) for v in m.group(3).split("X") if v]
                    aps["D" + m.group(1)] = _Ap(m.group(2), [v * scale for v in params])
            elif body.startswith("LP"):
                dark = body.startswith("LPD")
            continue
        for stmt in line.split("*"):
            st = stmt.strip()
            if not st or st.startswith("G04") or st.startswith("M02"):
                continue
            g = re.match(r"G0?([1-3])(?!\d)", st)
            if g:
                mode = f"G0{g.group(1)}"
            if st.startswith("G36"):
                region = []
                continue
            if st.startswith("G37"):
                if region and len(region) >= 3:
                    prims.append(("region", region, dark))
                region = None
                continue
            m = re.fullmatch(r"(?:G\d+)?(D\d+)", st)
            if m and int(m.group(1)[1:]) >= 10:
                cur = aps.get(m.group(1))
                continue
            cm = re.match(r"(?:G0?[1-3])?(?:X([-+]?\d*\.?\d+))?(?:Y([-+]?\d*\.?\d+))?"
                          r"(?:I([-+]?\d*\.?\d+))?(?:J([-+]?\d*\.?\d+))?(D0?[123])?$", st)
            if not cm or not any(cm.groups()):
                continue
            nx = _num(cm.group(1), fmt, scale) if cm.group(1) else x
            ny = _num(cm.group(2), fmt, scale) if cm.group(2) else y
            i = _num(cm.group(3), fmt, scale) if cm.group(3) else 0.0
            j = _num(cm.group(4), fmt, scale) if cm.group(4) else 0.0
            d = (cm.group(5) or "D01").replace("D0", "D")
            if d == "D1":
                pts = _seg(x, y, nx, ny, i, j, mode)
                if region is not None:
                    if not region:
                        region.append((x, y))
                    region.extend(pts)
                elif cur is not None:
                    prims.append(("line", cur, [(x, y)] + pts, dark))
            elif d == "D2":
                if region is not None and region:
                    if len(region) >= 3:
                        prims.append(("region", region, dark))
                    region = []
            elif d == "D3" and cur is not None:
                prims.append(("flash", cur, nx, ny, dark))
            x, y = nx, ny
    return {"prims": prims}


def _seg(x0, y0, x1, y1, i, j, mode) -> List[Point]:
    if mode == "G01":
        return [(x1, y1)]
    cx, cy = x0 + i, y0 + j
    r = math.hypot(x0 - cx, y0 - cy)
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    if mode == "G02":
        if a1 >= a0 - 1e-9:
            a1 -= 2 * math.pi
    else:
        if a1 <= a0 + 1e-9:
            a1 += 2 * math.pi
    n = max(2, int(abs(a1 - a0) * max(r, 0.1) / 0.1))
    return [(cx + r * math.cos(a0 + (a1 - a0) * k / n), cy + r * math.sin(a0 + (a1 - a0) * k / n))
            for k in range(1, n + 1)]


def bounds(prims, centerline: bool = False) -> Tuple[float, float, float, float]:
    """Ingombro; centerline=True (contorno della basetta): linee al centro."""
    xs, ys = [], []
    for p in prims:
        if p[0] == "flash":
            ap = p[1]
            rr = max(ap.p) / 2 if ap.p else 0
            xs += [p[2] - rr, p[2] + rr]
            ys += [p[3] - rr, p[3] + rr]
        else:
            pts = p[2] if p[0] == "line" else p[1]
            w = (p[1].p[0] / 2 if p[0] == "line" and p[1].p and not centerline else 0)
            xs += [q[0] - w for q in pts] + [q[0] + w for q in pts]
            ys += [q[1] - w for q in pts] + [q[1] + w for q in pts]
    if not xs:
        raise GerberError("Nel file Gerber non c'è rame.")
    return min(xs), min(ys), max(xs), max(ys)


def copper_mask(prims, x0: float, y1: float, W: int, H: int) -> np.ndarray:
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)

    def px(p):
        return ((p[0] - x0) / CELL, (y1 - p[1]) / CELL)

    for p in prims:
        fill = 255 if p[-1] else 0
        if p[0] == "region":
            d.polygon([px(q) for q in p[1]], fill=fill)
        elif p[0] == "flash":
            ap, cx, cy = p[1], p[2], p[3]
            _flash(d, ap, px((cx, cy)), fill)
        else:
            ap, pts = p[1], p[2]
            w = (ap.p[0] if ap.p else 0.1) / CELL
            q = [px(t) for t in pts]
            if len(q) >= 2:
                d.line(q, fill=fill, width=max(1, int(round(w))))
            for c in (q[0], q[-1]) if q else ():
                r = w / 2
                d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=fill)
            for c in q[1:-1]:
                r = w / 2
                d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=fill)
    return np.asarray(img) > 127


def _flash(d: ImageDraw.ImageDraw, ap: _Ap, c, fill) -> None:
    k = ap.kind.upper()
    if k == "C" and ap.p:
        r = ap.p[0] / 2 / CELL
        d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=fill)
    elif k in ("R", "O") and len(ap.p) >= 2:
        w, h = ap.p[0] / 2 / CELL, ap.p[1] / 2 / CELL
        box = [c[0] - w, c[1] - h, c[0] + w, c[1] + h]
        if k == "O":
            d.rounded_rectangle(box, radius=min(w, h), fill=fill)
        else:
            d.rectangle(box, fill=fill)
    elif k == "P" and len(ap.p) >= 2:
        r = ap.p[0] / 2 / CELL
        n = max(3, int(ap.p[1] / (1 if ap.p[1] < 25 else 25.4)))
        rot = math.radians(ap.p[2]) if len(ap.p) > 2 else 0
        d.polygon([(c[0] + r * math.cos(rot + 2 * math.pi * i / n), c[1] - r * math.sin(rot + 2 * math.pi * i / n))
                   for i in range(n)], fill=fill)
    else:
        # macro o apertura sconosciuta: cerchio della misura piu' grande
        r = (max(ap.p) if ap.p else 0.5) / 2 / CELL
        d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=fill)


# ---------------------------------------------------------------- Excellon

def parse_excellon(text: str) -> List[Tuple[float, float, float]]:
    """Fori (x, y, diametro) in mm."""
    scale = 1.0
    tools: Dict[str, float] = {}
    cur = None
    zeros = "LZ"
    intd = 3
    holes = []
    for raw in re.split(r"[\r\n]+", text):
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        up = line.upper()
        if up.startswith("INCH"):
            scale, intd = 25.4, 2
            zeros = "TZ" if "TZ" in up else "LZ"
        elif up.startswith("METRIC"):
            scale, intd = 1.0, 3
            zeros = "TZ" if "TZ" in up else "LZ"
        m = re.match(r"T(\d+).*?C([\d.]+)", up)
        if m:
            tools["T" + str(int(m.group(1)))] = float(m.group(2)) * scale
            continue
        m = re.fullmatch(r"T(\d+)", up)
        if m:
            cur = "T" + str(int(m.group(1)))
            continue
        m = re.match(r"X([-+]?[\d.]+)Y([-+]?[\d.]+)", up)
        if m and cur in tools:
            def conv(v: str) -> float:
                if "." in v:
                    return float(v) * scale
                neg = v.startswith("-")
                s = v.lstrip("+-")
                dec = 3 if scale == 1.0 else 4
                if zeros == "TZ":
                    val = int(s) / 10 ** dec
                else:
                    s = s.ljust(intd + dec, "0")
                    val = int(s) / 10 ** dec
                return (-val if neg else val) * scale
            holes.append((conv(m.group(1)), conv(m.group(2)), tools[cur]))
    return holes


# ---------------------------------------------------------------- PCB

def import_gerber(copper: str, outline: Optional[str] = None, drill: Optional[str] = None,
                  tool_d: float = 0.2, mirror: bool = False) -> Tuple[pcbgen.PcbParams, List[str]]:
    warnings: List[str] = []
    prims = parse_gerber(copper)["prims"]
    if not prims:
        raise GerberError("Nel file del rame non trovo piste né piazzole: è il file giusto (.gtl / .gbl)?")
    cx0, cy0, cx1, cy1 = bounds(prims)
    if outline:
        try:
            ox0, oy0, ox1, oy1 = bounds(parse_gerber(outline)["prims"], centerline=True)
        except GerberError:
            ox0, oy0, ox1, oy1 = cx0 - 3, cy0 - 3, cx1 + 3, cy1 + 3
            warnings.append("Contorno non letto: uso il rame più 3 mm di bordo.")
    else:
        ox0, oy0, ox1, oy1 = cx0 - 3, cy0 - 3, cx1 + 3, cy1 + 3
        warnings.append("Nessun file del contorno: basetta = rame più 3 mm di bordo.")
    width, height = round(ox1 - ox0, 3), round(oy1 - oy0, 3)
    if not (20 <= width <= 300 and 20 <= height <= 300):
        raise GerberError(f"Basetta di {width:.0f} × {height:.0f} mm: la scheda PCB va da 20 a 300 mm per lato.")
    W, H = int(math.ceil(width / CELL)) + 1, int(math.ceil(height / CELL)) + 1
    mask = copper_mask(prims, ox0, oy1, W, H)
    if mirror:                       # lato rame sotto: si lavora specchiato
        mask = mask[:, ::-1]
    # isolamento: bordo del rame allargato del raggio dell'incisore
    from scipy.ndimage import binary_dilation
    rr = max(1, int(round((tool_d / 2 + 0.02) / CELL)))
    yy, xx = np.mgrid[-rr:rr + 1, -rr:rr + 1]
    grown = binary_dilation(mask, structure=(xx * xx + yy * yy) <= rr * rr)
    loops = R.mask_contours(grown, CELL, 0.0, height, tol=0.01)
    holes_all = parse_excellon(drill) if drill else []
    holes: List[Point] = []
    small: List[Tuple[float, float, float]] = []
    big = [h for h in holes_all if h[2] >= 1.5]
    hole_d = 3.0
    if big:
        hole_d = Counter(round(h[2], 2) for h in big).most_common(1)[0][0]
        hole_d = min(8.0, max(1.5, hole_d))
        other = [h for h in big if abs(h[2] - hole_d) > 0.05]
        if other:
            warnings.append(f"{len(other)} fori grandi di misura diversa da {hole_d:g} mm: fatti con la stessa fresa.")
    for hx, hy, hd in holes_all:
        x, y = hx - ox0, hy - oy0
        if mirror:
            x = width - x
        if hd >= 1.5:
            holes.append((round(x, 3), round(y, 3)))
        else:
            small.append((x, y, hd))
    elems = []
    for lp in loops:
        if len(lp) < 3:
            continue
        d = "M " + " L ".join(f"{px:.3f} {height - py:.3f}" for px, py in lp) + " Z"
        elems.append(f'<path d="{d}" stroke="#0000ff" fill="none"/>')
    for x, y, _d in small:
        r = 0.25
        elems.append(f'<circle cx="{x:.3f}" cy="{height - y:.3f}" r="{r}" stroke="#0000ff" fill="none"/>')
    if small:
        sizes = sorted({round(s[2], 2) for s in small})
        warnings.append(f"{len(small)} fori piccoli ({', '.join(f'{v:g}' for v in sizes)} mm): "
                        "segnati con un puntino, forali a mano con la punta giusta.")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}mm" height="{height:g}mm" '
           f'viewBox="0 0 {width:g} {height:g}">' + "".join(elems) + "</svg>")
    params = pcbgen.PcbParams(width_mm=width, height_mm=height, corner_radius_mm=0.0,
                              holes=tuple(holes), hole_diameter_mm=hole_d, trace_svg=svg,
                              test_pattern=False)
    warnings.append(f"Isolamento calcolato per un incisore da {tool_d:g} mm: le linee blu girano "
                    "attorno al rame.")
    return params, warnings
