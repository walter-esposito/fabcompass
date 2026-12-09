"""CAM 2.5D per la CNC (2026-11-21), codice originale FabCompass.

Le forme sono maschere su una tela fine (fdm/signs3d.Canvas, tipicamente
0,05 mm per pixel) e le distanze si calcolano con la trasformata di
distanza di scipy. Cosi' i percorsi non si incrociano mai (con lo
spostamento dei vertici le curve strette delle lettere facevano anelli e
la fresa scavava nel pezzo) e isole, fori e angoli si gestiscono da soli.

- profilo: centro fresa = bordo della forma allargata del raggio; fori
  prima, poi l'esterno; ponticelli (tabs) sui contorni esterni; angoli
  interni a "osso di cane" (dogbone) per gli incastri;
- tasca: anelli concentrici dall'interno verso la parete, discesa a rampa
  lungo l'anello, collegamenti sul fondo quando sono corti e sicuri;
- fresa a V: anelli a distanza d dal bordo alla profondita' d / tan(a/2),
  tenendo solo i tratti vicini alla linea mediana (gli altri li copre il
  cono di quelli piu' interni); dove si arriva alla profondita' massima si
  tengono tutti gli anelli (fondo piatto a passate fitte);
- smusso: punta a V sul bordo del pezzo.

Convenzioni: Z0 = superficie del materiale, Z negativa nel materiale;
mm; Move del post-processor.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy import ndimage as ndi

from ..fdm.signs3d import Canvas
from ..laser.raster import mask_contours, signed_area
from .postprocessor import Move

Point = Tuple[float, float]
Loop = List[Point]

RAMP_DEG = 4.0          # pendenza della discesa a rampa nelle tasche


# ================================================================ distanze

def _box(mask: np.ndarray, pad: int) -> Optional[Tuple[slice, slice]]:
    rows = np.flatnonzero(mask.any(1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(mask.any(0))
    return (slice(max(0, rows[0] - pad), min(mask.shape[0], rows[-1] + 1 + pad)),
            slice(max(0, cols[0] - pad), min(mask.shape[1], cols[-1] + 1 + pad)))


def inside_dist(mask: np.ndarray, cell: float) -> np.ndarray:
    """Distanza (mm) di ogni pixel dentro la maschera dal bordo (0 fuori).
    Dal centro del pixel al lato: -0,5 pixel rispetto alla EDT grezza.
    Calcolata solo attorno alla forma (la tela e' molto piu' grande)."""
    out = np.zeros(mask.shape, np.float32)
    box = _box(mask, 1)
    if box is None:
        return out
    sub = np.pad(mask[box], 1)                  # fuori dalla tela = fuori dalla forma
    d = ndi.distance_transform_edt(sub).astype(np.float32)[1:-1, 1:-1] * cell
    out[box] = np.where(mask[box], np.maximum(d - 0.5 * cell, 0.0), 0.0)
    return out


def grow(mask: np.ndarray, r: float, cell: float) -> np.ndarray:
    """Maschera allargata di r mm (esatto, anche r grandi)."""
    if r <= 0:
        return mask.copy()
    pad = int(math.ceil(r / cell)) + 2
    box = _box(mask, pad)
    out = mask.copy()
    if box is None:
        return out
    sub = mask[box]
    d = ndi.distance_transform_edt(~sub).astype(np.float32) * cell
    out[box] = sub | (d - 0.5 * cell < r)
    return out


def shrink(mask: np.ndarray, r: float, cell: float) -> np.ndarray:
    if r <= 0:
        return mask.copy()
    return inside_dist(mask, cell) >= r


def loops(mask: np.ndarray, cv: Canvas, tol: Optional[float] = None) -> List[Loop]:
    """Contorni chiusi in mm (esterni antiorari, fori orari), chiusi con
    il primo punto ripetuto in fondo."""
    if not mask.any():
        return []
    return mask_contours(mask, cv.cell, -cv.w / 2, cv.h / 2, tol if tol is not None else 0.6 * cv.cell)


def area_mm2(mask: np.ndarray, cell: float) -> float:
    return float(mask.sum()) * cell * cell


def _px(cv: Canvas, x: float, y: float) -> Tuple[int, int]:
    c, r = cv.px(x, y)
    return int(r), int(c)


def _inside(mask: np.ndarray, cv: Canvas, a: Point, b: Point) -> bool:
    """Il segmento a-b sta tutto dentro la maschera?"""
    n = max(2, int(math.dist(a, b) / cv.cell) + 1)
    for t in np.linspace(0, 1, n):
        r, c = _px(cv, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        if not (0 <= r < mask.shape[0] and 0 <= c < mask.shape[1]) or not mask[r, c]:
            return False
    return True


# ============================================================ forme utili

def dogbone_notches(part: np.ndarray, cv: Canvas, r: float, min_turn_deg: float = 50.0) -> np.ndarray:
    """Tacche "a osso di cane" negli angoli interni (lato fresa sotto i
    180 gradi): un cerchio di raggio r col centro a r dall'angolo sulla
    bisettrice, cosi' la fresa tonda arriva fino allo spigolo e il pezzo
    che si incastra entra fino in fondo."""
    notch = np.zeros_like(part)
    circles = []
    for lp in loops(part, cv, tol=max(0.08, 1.5 * cv.cell)):
        pts = lp[:-1]
        n = len(pts)
        if n < 3:
            continue
        for i in range(n):
            p0, v, p1 = pts[i - 1], pts[i], pts[(i + 1) % n]
            a = np.subtract(v, p0)
            b = np.subtract(p1, v)
            la, lb = np.hypot(*a), np.hypot(*b)
            if la < 1e-6 or lb < 1e-6:
                continue
            a, b = a / la, b / lb
            cross = a[0] * b[1] - a[1] * b[0]
            turn = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(a, b))))))
            # interno a sinistra: girare a destra = angolo del pezzo > 180
            # = angolo interno visto dalla fresa
            if cross < 0 and turn >= min_turn_deg and min(la, lb) > 0.6 * r:
                u = b - a
                u = u / (np.hypot(*u) or 1.0)
                circles.append((v[0] + u[0] * r, v[1] + u[1] * r, r * 1.04))
    if circles:
        notch = cv.circles(circles)
    return notch


# =============================================================== profilo

@dataclass
class Tabs:
    count: int = 0            # 0 = automatico secondo il perimetro
    width: float = 4.0        # larghezza del ponticello che resta (mm)
    height: float = 1.0       # altezza del ponticello dal fondo (mm)


def profile_loops(part: np.ndarray, cv: Canvas, r: float, dogbone: bool = False,
                  notes: Optional[List[str]] = None) -> List[Loop]:
    """Percorsi del centro fresa per ritagliare `part` (fori compresi):
    prima i fori (orari->percorsi in senso antiorario = fresa concorde),
    poi gli esterni in senso orario (fresa concorde, finitura migliore)."""
    p = part & ~dogbone_notches(part, cv, r) if dogbone else part
    grown = grow(p, r, cv.cell)
    lps = loops(grown, cv)
    holes_part = int(ndi.label(ndi.binary_fill_holes(p) & ~p)[1])
    holes_path = sum(1 for lp in lps if signed_area(lp) < 0)
    if notes is not None and holes_part > holes_path:
        notes.append(f"{holes_part - holes_path} foro/i più piccoli della fresa ({2 * r:g} mm) non "
                     "vengono ritagliati: usa una fresa più piccola.")
    holes = [lp[::-1] for lp in lps if signed_area(lp) < 0]        # -> antiorario
    outer = [lp[::-1] for lp in lps if signed_area(lp) >= 0]       # -> orario
    return _nearest_order(holes) + _nearest_order(outer)


def _nearest_order(lps: List[Loop], start: Point = (0.0, 0.0)) -> List[Loop]:
    out, pos, rest = [], start, list(lps)
    while rest:
        best = None
        for k, lp in enumerate(rest):
            arr = np.asarray(lp)
            i = int(np.argmin(((arr - pos) ** 2).sum(1)))
            d = float(((arr[i] - pos) ** 2).sum())
            if best is None or d < best[0]:
                best = (d, k, i)
        _d, k, i = best
        lp = rest.pop(k)
        lp = _rotate_closed(lp, i)
        out.append(lp)
        pos = lp[-1]
    return out


def _rotate_closed(lp: Loop, i: int) -> Loop:
    """Lo stesso anello chiuso che parte dal vertice i."""
    body = lp[:-1] if lp and lp[0] == lp[-1] else list(lp)
    if not body:
        return lp
    i %= len(body)
    body = body[i:] + body[:i]
    return body + [body[0]]


def _perimeter(lp: Loop) -> float:
    return sum(math.dist(a, b) for a, b in zip(lp, lp[1:]))


def _split_at(lp: Loop, cuts: Sequence[float]) -> List[Tuple[Point, float]]:
    """Punti dell'anello con l'ascissa curvilinea, con in piu' i punti
    alle ascisse `cuts` (per i bordi dei ponticelli)."""
    out: List[Tuple[Point, float]] = [(lp[0], 0.0)]
    s = 0.0
    cuts = sorted(c for c in cuts if c > 0)
    ci = 0
    for a, b in zip(lp, lp[1:]):
        L = math.dist(a, b)
        while ci < len(cuts) and cuts[ci] < s + L - 1e-9:
            t = (cuts[ci] - s) / L if L > 0 else 0
            out.append(((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), cuts[ci]))
            ci += 1
        s += L
        out.append((b, s))
    return out


def tab_intervals(lp: Loop, tabs: Tabs, tool_d: float) -> List[Tuple[float, float]]:
    P = _perimeter(lp)
    n = tabs.count or max(2, min(6, int(P // 100) + 2))
    span = tabs.width + tool_d          # sul percorso del centro fresa
    if P < n * span * 2.5:
        n = max(1, int(P // (span * 2.5)))
    if n < 1 or P < span * 2:
        return []
    return [(P * (k + 0.5) / n - span / 2, P * (k + 0.5) / n + span / 2) for k in range(n)]


def depth_levels(depth: float, stepdown: float) -> List[float]:
    depth = abs(depth)
    if stepdown <= 0 or stepdown >= depth:
        return [round(depth, 4)]
    n = math.ceil(depth / stepdown - 1e-9)
    return [round(depth * k / n, 4) for k in range(1, n + 1)]


@dataclass
class Cut:
    """Parametri di taglio di un passo (una fresa)."""
    feed: float
    plunge: float
    rpm: int
    stepdown: float
    clear_z: float = 5.0


def profile_moves(lps: List[Loop], depth: float, cut: Cut, tabs: Optional[Tabs], tool_d: float,
                  label: str = "ritaglio") -> List[Move]:
    """Ritaglio a passate; sui contorni esterni (percorso orario) i
    ponticelli: nelle passate piu' basse di depth - tabs.height la fresa
    passa sopra i tratti dei ponticelli."""
    mv: List[Move] = [Move(comment=label)]
    levels = depth_levels(depth, cut.stepdown)
    for lp in lps:
        if len(lp) < 3:
            continue
        outer = signed_area(lp) < 0                 # esterni girati in senso orario
        iv = tab_intervals(lp, tabs, tool_d) if (outer and tabs is not None) else []
        z_tab = -(depth - tabs.height) if iv else None
        pts = _split_at(lp, [e for ab in iv for e in ab]) if iv else [(p, 0.0) for p in lp]
        mv.append(Move(g="G0", z=cut.clear_z))
        mv.append(Move(g="G0", x=lp[0][0], y=lp[0][1]))
        mv.append(Move(g="G0", z=0.5))
        for lev in levels:
            z = -lev
            use_tabs = z_tab is not None and z < z_tab - 1e-6

            def in_tab(s: float) -> bool:
                return use_tabs and any(a - 1e-6 <= s <= b + 1e-6 for a, b in iv)
            zc = z_tab if in_tab(0.0) else z
            mv.append(Move(g="G1", z=zc, f=cut.plunge))
            for (p, s), (q, s2) in zip(pts, pts[1:]):
                mid = (s + s2) / 2
                want = z_tab if in_tab(mid) else z
                if abs(want - zc) > 1e-6:
                    mv.append(Move(g="G1", z=want, f=cut.plunge))
                    zc = want
                mv.append(Move(g="G1", x=round(q[0], 4), y=round(q[1], 4), f=cut.feed))
        mv.append(Move(g="G0", z=cut.clear_z))
    return mv


# ================================================================== tasca

@dataclass
class PocketPlan:
    rings: List[List[Loop]]           # per k: anelli a distanza r + k*passo dalla parete
    safe: np.ndarray                  # dove puo' stare il centro fresa
    uncut_mm2: float


def pocket_plan(region: np.ndarray, cv: Canvas, r: float, stepover: float) -> PocketPlan:
    d = inside_dist(region, cv.cell)
    rings: List[List[Loop]] = []
    k = 0
    while True:
        lvl = r + k * stepover
        m = d >= lvl
        if not m.any():
            break
        lps = loops(m, cv)
        if not lps:
            break
        rings.append(lps)
        k += 1
        if k > 5000:
            break
    safe = d >= r - 0.5 * cv.cell
    covered = grow(safe, r + 0.5 * cv.cell, cv.cell)
    uncut = area_mm2(region & ~covered, cv.cell)
    return PocketPlan(rings, safe, uncut)


def _ramp_then_loop(lp: Loop, z_from: float, z_to: float) -> List[Move]:
    """Discesa a rampa lungo l'anello (anche piu' giri se e' corto), poi un
    giro completo alla quota finale dal punto dove la rampa e' finita."""
    out: List[Move] = []
    body = lp[:-1]
    n = len(body)
    if n < 2:
        out.append(Move(g="G1", z=z_to))
        return out
    slope = math.tan(math.radians(RAMP_DEG))
    z = z_from
    i = 0
    per = _perimeter(lp)
    if per < 0.6:                       # anello quasi puntiforme: discesa lenta
        out.append(Move(g="G1", z=z_to))
        return out
    guard = 0
    while z > z_to + 1e-6 and guard < 200000:
        a, b = body[i % n], body[(i + 1) % n]
        z = max(z_to, z - math.dist(a, b) * slope)
        out.append(Move(g="G1", x=round(b[0], 4), y=round(b[1], 4), z=round(z, 4)))
        i += 1
        guard += 1
    start = i % n
    for j in range(1, n + 1):
        b = body[(start + j) % n]
        out.append(Move(g="G1", x=round(b[0], 4), y=round(b[1], 4)))
    return out


def pocket_moves(plan: PocketPlan, cv: Canvas, depth: float, cut: Cut, tool_d: float,
                 label: str = "tasca") -> List[Move]:
    mv: List[Move] = [Move(comment=label)]
    levels = depth_levels(depth, cut.stepdown)
    pos: Optional[Point] = None
    z_top = 0.0
    for lev in levels:
        z = -lev
        down = False                     # la fresa e' gia' a quota z?
        for k in range(len(plan.rings) - 1, -1, -1):
            for lp in _nearest_order(plan.rings[k], pos or (0.0, 0.0)):
                if len(lp) < 3:
                    continue
                if down and pos is not None and math.dist(pos, lp[0]) <= tool_d and \
                        _inside(plan.safe, cv, pos, lp[0]):
                    mv.append(Move(g="G1", x=round(lp[0][0], 4), y=round(lp[0][1], 4), f=cut.feed))
                    for b in lp[1:]:
                        mv.append(Move(g="G1", x=round(b[0], 4), y=round(b[1], 4), f=cut.feed))
                else:
                    mv.append(Move(g="G0", z=round(z_top + 0.5, 4)))
                    mv.append(Move(g="G0", x=round(lp[0][0], 4), y=round(lp[0][1], 4)))
                    ramp_f = min(cut.feed, cut.plunge * 2)
                    for m in _ramp_then_loop(lp, z_top + 0.2, z):
                        m.f = ramp_f if m.z is not None else cut.feed
                        mv.append(m)
                down = True
                pos = lp[-1]
        z_top = z
    mv.append(Move(g="G0", z=cut.clear_z))
    return mv


# ============================================================ fresa a V

@dataclass
class VSeg:
    pts: List[Point]
    z: float


def _medial_band(mask: np.ndarray, d: np.ndarray, cell: float, step: float) -> np.ndarray:
    """Pixel vicini alla linea mediana (rami verso gli spigoli compresi):
    due pixel vicini hanno il punto di bordo piu' vicino lontano fra loro.
    I bordi curvi danno separazioni piccole (in proporzione alla distanza)
    e vengono scartati."""
    full = mask
    box = _box(full, 2)
    if box is None:
        return np.zeros_like(full)
    mask = np.pad(full[box], 1)
    d = np.pad(d[box], 1)
    _d, idx = ndi.distance_transform_edt(mask, return_indices=True)
    iy, ix = idx[0].astype(np.float32), idx[1].astype(np.float32)
    sep = np.zeros(mask.shape, np.float32)
    for sy, sx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a_y, a_x = np.roll(iy, (-sy, -sx), (0, 1)), np.roll(ix, (-sy, -sx), (0, 1))
        s = np.hypot(iy - a_y, ix - a_x)
        sep = np.maximum(sep, s)
    d_px = d / cell
    ma = mask & (sep > np.maximum(2.5, 0.6 * d_px))
    ma &= d > 0
    rad = max(1, int(round(1.1 * step / cell)))
    yy, xx = np.mgrid[-rad:rad + 1, -rad:rad + 1]
    foot = (xx * xx + yy * yy) <= rad * rad
    band = np.zeros_like(full)
    band[box] = ndi.binary_dilation(ma, structure=foot)[1:-1, 1:-1]
    return band


def vcarve_segments(mask: np.ndarray, cv: Canvas, angle_deg: float, max_depth: float,
                    step: Optional[float] = None) -> Tuple[List[VSeg], dict]:
    """Tratti da incidere con la fresa a V (angolo pieno angle_deg)."""
    cell = cv.cell
    tanh = math.tan(math.radians(angle_deg / 2))
    step = step or max(3 * cell, 0.12)
    d = inside_dist(mask, cell)
    dmax = float(d.max()) if d.size else 0.0
    if dmax <= 0:
        return [], {"depth": 0.0, "flat": False}
    d_cap = max_depth * tanh                     # oltre: fondo piatto
    near_ma = _medial_band(mask, d, cell, step)
    segs: List[VSeg] = []
    j = 1
    while True:
        dj = j * step
        if dj > dmax + 1e-9:
            break
        z = -min(dj / tanh, max_depth)
        flat = dj >= d_cap - 1e-9
        for lp in loops(d >= dj, cv, tol=0.5 * cell):
            keep = []
            for (x, y) in lp:
                r, c = _px(cv, x, y)
                r = min(max(r, 0), d.shape[0] - 1)
                c = min(max(c, 0), d.shape[1] - 1)
                keep.append(flat or bool(near_ma[r, c]))
            # tratti consecutivi da tenere (l'anello e' chiuso)
            if all(keep):
                segs.append(VSeg(list(lp), z))
                continue
            run: List[Point] = []
            n = len(lp)
            first_false = keep.index(False)
            for t in range(1, n + 1):
                idx = (first_false + t) % n
                if keep[idx]:
                    run.append(lp[idx])
                else:
                    if len(run) >= 2:
                        segs.append(VSeg(run, z))
                    elif len(run) == 1:
                        segs.append(VSeg([run[0], run[0]], z))
                    run = []
            if len(run) >= 2:
                segs.append(VSeg(run, z))
        j += 1
        if j > 4000:
            break
    need = dmax / tanh
    return segs, {"depth": round(min(need, max_depth), 3), "flat": need > max_depth + 1e-6,
                  "needed": round(need, 3)}


def vcarve_moves(segs: List[VSeg], cut: Cut, label: str = "incisione a V") -> List[Move]:
    """Tratti ordinati per vicinanza; si resta giu' fra tratti alla stessa
    quota quando il salto e' minimo, altrimenti si risale a +1 mm."""
    mv: List[Move] = [Move(comment=label), Move(g="G0", z=cut.clear_z)]
    rest = list(segs)
    pos: Point = (0.0, 0.0)
    cur_z: Optional[float] = None
    hop = 1.0
    while rest:
        best = None
        for k, s in enumerate(rest):
            for rev in (False, True):
                p = s.pts[-1] if rev else s.pts[0]
                dd = (p[0] - pos[0]) ** 2 + (p[1] - pos[1]) ** 2
                if best is None or dd < best[0]:
                    best = (dd, k, rev)
        _dd, k, rev = best
        s = rest.pop(k)
        pts = s.pts[::-1] if rev else s.pts
        levels = depth_levels(-s.z, cut.stepdown)
        close = cur_z is not None and abs(cur_z - s.z) < 1e-6 and len(levels) == 1 and \
            math.dist(pos, pts[0]) < 0.35
        if close:
            mv.append(Move(g="G1", x=round(pts[0][0], 4), y=round(pts[0][1], 4), f=cut.feed))
        else:
            mv.append(Move(g="G0", z=hop))
            mv.append(Move(g="G0", x=round(pts[0][0], 4), y=round(pts[0][1], 4)))
        route = list(pts)
        for li, lev in enumerate(levels):
            mv.append(Move(g="G1", z=-lev, f=cut.plunge))
            for q in route[1:]:
                mv.append(Move(g="G1", x=round(q[0], 4), y=round(q[1], 4), f=cut.feed))
            if li < len(levels) - 1:
                route.reverse()
        pos = route[-1]
        cur_z = s.z
    mv.append(Move(g="G0", z=cut.clear_z))
    return mv


def line_moves(paths: List[List[Point]], depth: float, cut: Cut, label: str) -> List[Move]:
    """Percorsi sulla linea (smusso con la V, solchi, linee del puzzle)."""
    mv: List[Move] = [Move(comment=label), Move(g="G0", z=cut.clear_z)]
    levels = depth_levels(depth, cut.stepdown)
    pos: Point = (0.0, 0.0)
    rest = [list(p) for p in paths if len(p) >= 2]
    while rest:
        best = None
        for k, p in enumerate(rest):
            closed = p[0] == p[-1]
            for rev in ((False,) if closed else (False, True)):
                q = p[-1] if rev else p[0]
                dd = (q[0] - pos[0]) ** 2 + (q[1] - pos[1]) ** 2
                if best is None or dd < best[0]:
                    best = (dd, k, rev)
        _dd, k, rev = best
        route = rest.pop(k)
        if rev:
            route.reverse()
        closed = route[0] == route[-1]
        mv.append(Move(g="G0", z=1.0))
        mv.append(Move(g="G0", x=round(route[0][0], 4), y=round(route[0][1], 4)))
        for li, lev in enumerate(levels):
            mv.append(Move(g="G1", z=-lev, f=cut.plunge))
            for q in route[1:]:
                mv.append(Move(g="G1", x=round(q[0], 4), y=round(q[1], 4), f=cut.feed))
            if not closed and li < len(levels) - 1:
                route.reverse()
        pos = route[-1]
        mv.append(Move(g="G0", z=1.0))
    mv.append(Move(g="G0", z=cut.clear_z))
    return mv


def drill_moves(centers: List[Point], depth: float, cut: Cut, label: str = "fori") -> List[Move]:
    mv: List[Move] = [Move(comment=label)]
    levels = depth_levels(depth, max(cut.stepdown, 0.5))
    for x, y in centers:
        mv.append(Move(g="G0", z=cut.clear_z))
        mv.append(Move(g="G0", x=round(x, 4), y=round(y, 4)))
        mv.append(Move(g="G0", z=0.5))
        for lev in levels:
            mv.append(Move(g="G1", z=-lev, f=cut.plunge))
            mv.append(Move(g="G0", z=0.5))
    mv.append(Move(g="G0", z=cut.clear_z))
    return mv


def start_moves(rpm: int, clear_z: float, title: str) -> List[Move]:
    return [Move(comment=title), Move(g="G0", z=clear_z), Move(m="M3", s=int(rpm)),
            Move(dwell_ms=3000)]


def shift_moves(moves: List[Move], dx: float, dy: float) -> List[Move]:
    """Sposta in XY (dalla tela centrata allo zero nell'angolo del grezzo)."""
    out = []
    for m in moves:
        if m.x is not None or m.y is not None:
            m = Move(**{**m.__dict__,
                        "x": None if m.x is None else round(m.x + dx, 4),
                        "y": None if m.y is None else round(m.y + dy, 4)})
        out.append(m)
    return out


def estimate_minutes(moves: List[Move], rapid: float = 3000.0) -> float:
    """Tempo con le discese (3D) e i rapidi alla velocita' della macchina."""
    t = 0.0
    pos = [0.0, 0.0, 0.0]
    feed = 1000.0
    for m in moves:
        if m.dwell_ms:
            t += m.dwell_ms / 60000.0
        if m.g not in ("G0", "G1"):
            continue
        q = [pos[0] if m.x is None else m.x, pos[1] if m.y is None else m.y,
             pos[2] if m.z is None else m.z]
        d = math.dist(pos, q)
        if m.g == "G0":
            t += d / rapid
        else:
            if m.f:
                feed = m.f
            t += d / max(feed, 1.0)
        pos = q
    return round(t, 1)
