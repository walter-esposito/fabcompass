"""Scarpe aperte in TPU: ciabatta, infradito e sandalo (2026-12-15,
richiesta dell'utente: vestiti, borse, cinture e scarpe stampati).

Codice nostro. L'idea di suola in TPU con le fasce stampate a parte viene
dai progetti aperti di scarpe stampate (per esempio dnewcome/3dp-shoes,
licenza MIT); qui non c'è niente di copiato.

- Suola: sagoma del piede (destro, il sinistro è lo specchio) ricavata
  dalla taglia europea; sotto un battistrada a rombi, dentro riempimento
  gyroid morbido.
- Fasce: strisce di TPU che entrano dall'alto in fessure vicino al bordo
  della suola, sotto girano verso il centro in un incavo e si agganciano
  a due pioli (stampati nell'incavo, dal piatto in su). Una goccia di
  colla le ferma per sempre. Niente da forzare nelle fessure.
- Se la suola non sta sul piatto la gira; se non basta la divide in due
  metà con due code di rondine da incollare.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import signs3d as S
from .belt3d import BEDS, view_of
from .ideas3d import _model
from .parametric3d import _from_mf, _mf
from .signs3d import Part, _choice, _Ctx, _f

Pt = Tuple[float, float]

SOLE_T = 9.0           # spessore della suola
TREAD = 1.2            # altezza dei tasselli del battistrada
ST = 2.0               # spessore delle fasce
SLOT_INSET = 7.0       # fessura: distanza dal bordo della suola
RECESS = 16.0          # incavo sotto: lunghezza verso il centro
PEGS = (7.0, 12.0)     # pioli: distanza dalla fessura
PEG_D, STRAP_HOLE = 3.0, 3.6
PROCESS = {"enable_support": "0", "sparse_infill_density": "25%", "sparse_infill_pattern": "gyroid",
           "wall_loops": "3", "top_shell_layers": "5", "bottom_shell_layers": "4", "brim_type": "no_brim"}

# mezze larghezze (laterale, mediale) in frazioni della larghezza della
# pianta, a una frazione t della lunghezza (0 = tallone, 1 = punta)
_PROFILE = [(0.00, 0.00, 0.00), (0.02, 0.20, 0.20), (0.08, 0.31, 0.31), (0.20, 0.34, 0.31),
            (0.35, 0.38, 0.25), (0.50, 0.44, 0.30), (0.64, 0.50, 0.46), (0.72, 0.49, 0.52),
            (0.82, 0.42, 0.52), (0.90, 0.32, 0.46), (0.96, 0.17, 0.33)]


def foot_length(eu: float) -> float:
    """Lunghezza del piede (mm) dalla taglia europea (punto di Parigi)."""
    return (eu / 1.5 - 1.5) * 10


def _chaikin(pts: List[Pt], n: int = 3) -> List[Pt]:
    for _ in range(n):
        out = []
        for i in range(len(pts)):
            a, b = np.array(pts[i]), np.array(pts[(i + 1) % len(pts)])
            out += [tuple(0.75 * a + 0.25 * b), tuple(0.25 * a + 0.75 * b)]
        pts = out
    return pts


def outline(eu: float, wide: bool, left: bool = False) -> List[Pt]:
    """Sagoma della suola, in senso antiorario (x laterale > 0 per il destro)."""
    FL = foot_length(eu)
    SL = FL + 12.0
    Wb = FL * (0.42 if wide else 0.39) + 8.0
    lat = [(lw * Wb, t * SL) for t, lw, _mw in _PROFILE]
    med = [(-mw * Wb, t * SL) for t, _lw, mw in _PROFILE]
    tip = (-0.14 * Wb, SL)
    pts = lat + [(0.02 * Wb, SL - 2.0), tip] + med[::-1][:-1]
    pts = _chaikin(pts, 3)
    if left:
        pts = [(-x, y) for x, y in pts][::-1]
    a = np.asarray(pts)
    if np.sum(a[:, 0] * np.roll(a[:, 1], -1) - np.roll(a[:, 0], -1) * a[:, 1]) < 0:
        pts = pts[::-1]
    return pts


def edge_x(poly: List[Pt], y: float) -> Tuple[float, float]:
    """Bordo sinistro e destro della sagoma all'altezza y."""
    xs = []
    n = len(poly)
    for i in range(n):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]
        if (y0 - y) * (y1 - y) <= 0 and y0 != y1:
            xs.append(x0 + (x1 - x0) * (y - y0) / (y1 - y0))
    return min(xs), max(xs)


# ------------------------------------------------------------ attacchi delle fasce

class Anchor:
    """Fessura per una fascia: centro (x, y), larghezza della fascia, verso
    dove va l'incavo sotto (+1/-1 lungo x, oppure "y-" verso il tallone)."""

    def __init__(self, x: float, y: float, width: float, inward):
        self.x, self.y, self.w, self.inward = x, y, width, inward


def anchors(style: str, poly: List[Pt], eu: float, left: bool) -> Tuple[List[Anchor], List[dict]]:
    """Fessure nella suola e fasce che ci vanno (con le loro misure)."""
    FL = foot_length(eu)
    SL = FL + 12.0
    s = -1.0 if left else 1.0          # lato laterale

    def side_pair(t: float, w: float):
        # la fessura è dritta e il bordo curvo: lontana dal bordo per tutta
        # la sua lunghezza (più un millimetro agli angoli)
        y = t * SL
        ys = np.linspace(y - w / 2 - 1.5, y + w / 2 + 1.5, 9)
        x0 = max(edge_x(poly, yy)[0] for yy in ys)
        x1 = min(edge_x(poly, yy)[1] for yy in ys)
        a = Anchor(x0 + SLOT_INSET, y, w, +1)
        b = Anchor(x1 - SLOT_INSET, y, w, -1)
        return a, b, x1 - x0 - 2 * SLOT_INSET

    out, straps = [], []
    if style == "ciabatta":
        a, b, d = side_pair(0.62, 45.0)
        out += [a, b]
        straps.append({"name": "Fascia", "w": 45.0, "span": d, "h": 0.17 * FL})
    elif style == "sandalo":
        a, b, d = side_pair(0.78, 25.0)
        c, e, d2 = side_pair(0.50, 30.0)
        out += [a, b, c, e]
        straps += [{"name": "Fascia sulle dita", "w": 25.0, "span": d, "h": 0.11 * FL},
                   {"name": "Fascia sul collo del piede", "w": 30.0, "span": d2, "h": 0.21 * FL}]
    elif style in ("chiusa", "sneaker", "calzino"):
        pass                                # scarpa chiusa: la tomaia è stampata con la suola
    else:  # infradito
        a, b, _d = side_pair(0.60, 14.0)
        gx0, gx1 = edge_x(poly, 0.82 * SL)
        # fra alluce e secondo dito: verso il lato mediale
        gx = gx0 + (gx1 - gx0) * (0.36 if not left else 0.64)
        post = Anchor(gx, 0.82 * SL, 10.0, "y-")
        out += [a, b, post]
        h = 0.08 * FL
        arms = [math.dist((gx, 0.82 * SL, h), (an.x, an.y, 0.0)) * 1.1 for an in (a, b)]
        straps.append({"name": "Infradito", "w": 14.0, "arms": arms, "post": h, "y": True})
    return out, straps


def _anchor_cuts(an: Anchor):
    """(fessura passante, incavo sotto, pioli) di un attacco."""
    mf = _mf()
    sl, th = an.w + 1.0, ST + 0.8
    rd = ST + 0.4
    if an.inward == "y-":
        slot = mf.Manifold.cube((sl, th, SOLE_T + 2)).translate((an.x - sl / 2, an.y - th / 2, -1))
        rec = mf.Manifold.cube((sl, RECESS + th / 2, rd + 1)).translate((an.x - sl / 2, an.y - RECESS, -1))
        pegs = [(an.x, an.y - d) for d in PEGS]
    else:
        g = an.inward
        slot = mf.Manifold.cube((th, sl, SOLE_T + 2)).translate((an.x - th / 2, an.y - sl / 2, -1))
        x0 = an.x - th / 2 if g > 0 else an.x - RECESS
        rec = mf.Manifold.cube((RECESS + th / 2, sl, rd + 1)).translate((x0, an.y - sl / 2, -1))
        pegs = [(an.x + g * d, an.y) for d in PEGS]
    pillars = [mf.Manifold.cylinder(rd, PEG_D / 2, PEG_D / 2, 24).translate((px, py, 0)) for px, py in pegs]
    return slot + rec, pillars


def sole_solid(eu: float, wide: bool, left: bool, style: str, tread: str):
    mf = _mf()
    poly = outline(eu, wide, left)
    cs = mf.CrossSection([poly])
    body = cs.extrude(SOLE_T - TREAD).translate((0, 0, TREAD))
    rim = cs - cs.offset(-2.5, mf.JoinType.Round)
    if tread == "liscio":
        lugs = cs
    else:
        sq = mf.CrossSection.square((8.0, 8.0), True).rotate(45)
        b = cs.bounds()
        step = 8.0 * math.sqrt(2) + 2.0
        tiles = []
        for i in range(int((b[2] - b[0]) / step) + 3):
            for j in range(int((b[3] - b[1]) / (step / 2)) + 3):
                x = b[0] + i * step + (step / 2 if j % 2 else 0)
                y = b[1] + j * step / 2
                tiles.append(sq.translate((x, y)))
        lugs = (mf.CrossSection.batch_boolean(tiles, mf.OpType.Add) ^ cs) + rim
    sole = body + lugs.extrude(TREAD + 0.01)
    ans, _straps = anchors(style, poly, eu, left)
    cuts, pillars = [], []
    for an in ans:
        c, p = _anchor_cuts(an)
        cuts.append(c)
        pillars += p
    sole = sole - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
    return mf.Manifold.batch_boolean([sole] + pillars, mf.OpType.Add), poly


# scarpa chiusa (sabot / mocassino): tomaia stampata sopra la suola
WALL = 2.0               # spessore delle pareti dritte
ROOF_WALL = 3.2          # sul tetto inclinato (spessore vero ~1,8 mm)
SIDE_H = 16.0            # pareti dritte prima che la punta si chiuda
ROOF_K = math.tan(math.radians(55))     # la punta rientra a 55° dalla verticale
DZ = 0.25
OPEN_T = 0.60            # dove comincia l'apertura (frazione della suola dal tallone)


def _collar(y: float, SL: float) -> float:
    """Altezza delle pareti dietro (sopra la suola), dal tallone all'apertura."""
    pts = [(0.0, 42.0), (0.12, 40.0), (0.30, 30.0), (0.48, 20.0), (OPEN_T, SIDE_H)]
    t = y / SL
    for (t0, h0), (t1, h1) in zip(pts, pts[1:]):
        if t <= t1:
            return h0 + (h1 - h0) * (t - t0) / (t1 - t0) if t1 > t0 else h1
    return SIDE_H


def upper_solid(poly: List[Pt], eu: float):
    """Tomaia: pareti dritte tutto intorno, punta chiusa a tetto (55°),
    dietro tallone e fianchi dritti con l'apertura a U."""
    mf = _mf()
    SL = foot_length(eu) + 12.0
    O = mf.CrossSection([poly]).offset(-0.3, mf.JoinType.Round)
    slabs, h = [], 0.0
    while True:
        out = O.offset(-max(0.0, (h - SIDE_H) * ROOF_K), mf.JoinType.Round) if h > SIDE_H else O
        if out.area() < 1.0:
            break
        inn = O.offset(-max(WALL, (h - SIDE_H) * ROOF_K + ROOF_WALL), mf.JoinType.Round)
        ring = out - inn if inn.area() > 0 else out
        slabs.append(ring.extrude(DZ + 0.01).translate((0, 0, SOLE_T + h)))
        h += DZ
    cap = mf.Manifold.batch_boolean(slabs, mf.OpType.Add)
    b = O.bounds()
    y_open = OPEN_T * SL
    big = 400.0
    # dietro l'apertura: via tutto sopra SIDE_H, poi pareti dritte fino al colletto
    back = mf.Manifold.cube((big, y_open - b[1] + 10, big)).translate((-big / 2, b[1] - 10, SOLE_T + SIDE_H))
    cap = cap - back
    prof = [(b[1] - 10, 0.0)] + [(y, _collar(y, SL)) for y in np.linspace(b[1], y_open, 30)] + [(y_open, 0.0)]
    side = mf.CrossSection([[(y, z) for y, z in reversed(prof)]])    # antiorario
    collar = side.extrude(big).rotate((90, 0, 90)).translate((-big / 2, 0, 0))
    ring = (O - O.offset(-WALL, mf.JoinType.Round)).extrude(60.0).translate((0, 0, SOLE_T))
    walls = ring ^ collar.translate((0, 0, SOLE_T))
    # gola a U davanti all'apertura
    inner = O.offset(-WALL, mf.JoinType.Round)
    ib = inner.bounds()
    cx = (ib[0] + ib[2]) / 2
    rx = (ib[2] - ib[0]) * 0.30
    throat = mf.CrossSection.circle(1.0, 64).scale((rx, 32.0)).translate((cx, y_open)) ^ inner
    cut = throat.extrude(big).translate((0, 0, SOLE_T + SIDE_H))
    return (cap + walls) - cut


# sneaker (2026-12-15, rifatta su richiesta dell'utente: la prima era una
# scatola). La tomaia nasce da una forma del piede («forma da calzolaio»):
# sezioni arrotondate, punta bassa, collo del piede alto, tallone avvolto.
# Dove il piede è troppo piatto per stamparlo senza supporti il soffitto si
# alza quanto basta perché nessuno strato sporga più di 55°. Tomaia sottile
# con una rete di rombi orientati sulla superficie: si piega, avvolge e
# respira; due chiusure: lacci (fessura, occhielli, linguetta) o calzino.
SNK_CELL = 0.5
SNK_DZ = 0.4
SKIN = 1.6               # spessore della tomaia
THROAT_W = 26.0          # fessura dei lacci
EYELET_D = 4.2
EYELETS = 6
MESH_STEP = 8.0          # passo della rete di rombi
MESH_HOLE = 4.6          # diagonale di un rombo


def _last_shape(t):
    """(altezza del piede sopra la soletta, esponente della sezione) lungo il
    piede, t = 0 tallone ... 1 punta. Esponente alto = fianchi dritti."""
    T = [0.0, 0.18, 0.33, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95, 1.0]
    H = [80.0, 80.0, 74.0, 64.0, 55.0, 45.0, 37.0, 31.0, 23.0, 14.0]
    P = [6.0, 5.0, 3.0, 2.6, 2.4, 2.4, 2.4, 2.4, 2.2, 2.0]
    return np.interp(t, T, H), np.interp(t, T, P)


def _collar_h(t):
    """Bordo del colletto (sopra la soletta): alto dietro, più basso sotto le caviglie."""
    return np.interp(t, [0.0, 0.10, 0.22, 0.30, 0.36], [50.0, 48.0, 40.0, 42.0, 60.0])


def _grid(poly: List[Pt]):
    from PIL import Image, ImageDraw
    a = np.asarray(poly)
    x0, y0 = a[:, 0].min() - 4, a[:, 1].min() - 4
    x1, y1 = a[:, 0].max() + 4, a[:, 1].max() + 4
    nx, ny = int((x1 - x0) / SNK_CELL) + 1, int((y1 - y0) / SNK_CELL) + 1
    img = Image.new("L", (nx, ny), 0)
    # riga 0 = y1 (in alto), come vuole mask_contours
    ImageDraw.Draw(img).polygon([((x - x0) / SNK_CELL, (y1 - y) / SNK_CELL) for x, y in a], fill=1)
    X = x0 + (np.arange(nx) + 0.5) * SNK_CELL
    Y = y1 - (np.arange(ny) + 0.5) * SNK_CELL
    return np.asarray(img, bool), X, Y, x0, y1


def sneaker_fields(poly: List[Pt], eu: float):
    """Soffitto (z_in) e fuori (z_out) della tomaia come mappe di altezze sopra
    la soletta, più le zone da aprire. Tutto in una griglia da SNK_CELL mm."""
    from scipy import ndimage as ndi
    SL = foot_length(eu) + 12.0
    inside, X, Y, xl, yt = _grid(poly)
    d_edge = ndi.distance_transform_edt(inside) * SNK_CELL
    omega = d_edge >= SKIN + 0.3                        # pianta della cavità
    ymin = float(np.asarray(poly)[:, 1].min())
    T = (Y - ymin) / SL
    z_last = np.full(inside.shape, -1.0)
    for r in range(len(Y)):
        cols = np.nonzero(omega[r])[0]
        if len(cols) < 2:
            continue
        xa, xb = X[cols[0]] - SNK_CELL / 2, X[cols[-1]] + SNK_CELL / 2
        xc, hw = (xa + xb) / 2, (xb - xa) / 2
        H, p = _last_shape(T[r])
        u = np.clip(np.abs(X[cols] - xc) / hw, 0, 1)
        z_last[r, cols] = H * (1 - u ** p) ** (1 / p)
    # soffitto stampabile: z*(p) = max sui livelli h di h + distanza(p, fuori dal piede a quota h) / k
    z_in = np.where(omega, 0.0, -1.0)
    for h in np.arange(0.0, float(z_last.max()) + 1.0, 1.0):
        m = z_last >= h
        if not m.any():
            break
        z_in = np.maximum(z_in, np.where(m, h + ndi.distance_transform_edt(m) * SNK_CELL / ROOF_K, -1.0))
    z_in = np.where(omega, z_in, -1e3)
    # fuori: il soffitto gonfiato di SKIN in ogni direzione (semisfera)
    r = int(math.ceil(SKIN / SNK_CELL))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1] * SNK_CELL
    rr = np.hypot(xx, yy)
    foot = rr <= SKIN + 1e-6
    struct = np.where(foot, np.sqrt(np.clip(SKIN ** 2 - rr ** 2, 0, None)), 0.0)
    z_out = ndi.grey_dilation(z_in, footprint=foot, structure=struct)
    z_out = np.where(inside, z_out, -1e3)
    collar = np.where(T[:, None] < 0.36, _collar_h(T)[:, None], 1e3) * np.ones_like(z_in)
    return {"z_in": z_in, "z_out": z_out, "collar": collar, "omega": omega, "X": X, "Y": Y,
            "xl": xl, "yt": yt, "SL": SL, "ymin": ymin, "T": T}


def _mask_cs(mask, x_left, y_top):
    from ..laser.raster import mask_contours
    mf = _mf()
    loops = mask_contours(mask, SNK_CELL, x_left, y_top, tol=SNK_CELL * 0.6)
    if not loops:
        return None
    return mf.CrossSection([[(float(x), float(y)) for x, y in p] for p in loops], mf.FillRule.EvenOdd)


def _opening_mask(F, laces: bool):
    """Pianta dell'apertura davanti al colletto: fessura dei lacci o, senza
    lacci, una gola corta che si allarga per infilare il piede."""
    X, Y, SL, ymin = F["X"], F["Y"], F["SL"], F["ymin"]
    om = F["omega"]
    cx = np.array([X[np.nonzero(row)[0]].mean() if row.any() else 0.0 for row in om])[:, None]
    T = F["T"][:, None]
    W = THROAT_W if laces else 18.0
    end = 0.70 if laces else 0.50
    half = np.where(T <= end, W / 2, np.sqrt(np.clip((W / 2) ** 2 - ((T - end) * SL) ** 2, 0, None)))
    m = (np.abs(X[None, :] - cx) <= half) & (T >= 0.20)
    from scipy import ndimage as ndi
    inner = ndi.binary_erosion(om, iterations=int(5.0 / SNK_CELL))
    return m & inner, cx[:, 0]


def sneaker_upper(poly: List[Pt], eu: float, laces: bool = True, mesh: bool = True):
    mf = _mf()
    F = sneaker_fields(poly, eu)
    z_in, z_out, collar = F["z_in"], F["z_out"], F["collar"]
    hole, cxs = _opening_mask(F, laces)
    runs, h, prev = [], 0.0, None
    top = float(np.minimum(z_out, collar).max())
    while h <= top:
        ring = (z_out >= h) & (z_in < h) & (collar >= h) & ~hole
        key = hash(np.packbits(ring).tobytes())
        if key == prev:
            runs[-1][2] += SNK_DZ
        else:
            runs.append([ring, h, SNK_DZ])
            prev = key
        h += SNK_DZ
    slabs = []
    for ring, h0, dh in runs:
        cs = _mask_cs(ring, F["xl"], F["yt"])
        if cs is not None and cs.area() > 0.5:
            slabs.append(cs.extrude(dh + 0.01).translate((0, 0, SOLE_T + h0)))
    up = mf.Manifold.batch_boolean(slabs, mf.OpType.Add)
    cuts = []
    eyes = _eyelet_points(F, cxs) if laces else []
    for p, n in eyes:
        cuts.append(_oriented_hole(p, n, EYELET_D, round_=True))
    if mesh:
        for p, n in _mesh_points(F, cxs, hole, eyes, laces):
            cuts.append(_oriented_hole(p, n, MESH_HOLE))
    if cuts:
        up = up - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
    return up


def _surface_at(F, x, y, z):
    """Punto sul soffitto vicino a (x, y) e normale verso fuori."""
    X, Y, z_in = F["X"], F["Y"], F["z_in"]
    c = int(np.clip(round((x - X[0]) / SNK_CELL), 1, len(X) - 2))
    r = int(np.clip(round((Y[0] - y) / SNK_CELL), 1, len(Y) - 2))
    gx = (z_in[r, c + 1] - z_in[r, c - 1]) / (2 * SNK_CELL)
    gy = (z_in[r - 1, c] - z_in[r + 1, c]) / (2 * SNK_CELL)
    n = np.array([-gx, -gy, 1.0])
    n /= np.linalg.norm(n)
    return np.array([x, y, SOLE_T + z]), n


def _ring_points(F, z: float):
    """Contorno della cavità a quota z (sopra la soletta), in mm."""
    from ..laser.raster import mask_contours
    loops = mask_contours(F["z_in"] >= z, SNK_CELL, F["xl"], F["yt"], tol=SNK_CELL)
    return [np.asarray(lp, float) for lp in loops if len(lp) > 8]


def _walk(loop, step, phase):
    seg = np.diff(np.vstack([loop, loop[:1]]), axis=0)
    L = np.hypot(seg[:, 0], seg[:, 1])
    cum = np.concatenate([[0], np.cumsum(L)])
    out = []
    s = phase
    while s < cum[-1]:
        i = int(np.searchsorted(cum, s, side="right") - 1)
        f = (s - cum[i]) / max(L[i], 1e-9)
        out.append(loop[i] + f * seg[i])
        s += step
    return out


def _eyelet_points(F, cxs):
    SL, ymin = F["SL"], F["ymin"]
    out = []
    for i in range(EYELETS):
        t = 0.40 + i * (0.66 - 0.40) / (EYELETS - 1)
        y = ymin + t * SL
        r = int(np.clip(round((F["Y"][0] - y) / SNK_CELL), 0, len(F["Y"]) - 1))
        for sgn in (-1, 1):
            x = cxs[r] + sgn * (THROAT_W / 2 + 5.5)
            c = int(np.clip(round((x - F["X"][0]) / SNK_CELL), 0, len(F["X"]) - 1))
            out.append(_surface_at(F, x, y, float(F["z_in"][r, c])))
    return out


def _mesh_points(F, cxs, hole, eyes, laces):
    """Rete di rombi: righe di punti lungo i contorni a quote diverse, sfalsate."""
    from scipy import ndimage as ndi
    keep_out = ndi.binary_dilation(hole, iterations=int(6.0 / SNK_CELL))
    SL, ymin = F["SL"], F["ymin"]
    pts = []
    zmax = float(F["z_in"].max())
    for k, z in enumerate(np.arange(9.0, zmax, MESH_STEP * 0.75)):
        for loop in _ring_points(F, z):
            for x, y in _walk(loop, MESH_STEP, (k % 2) * MESH_STEP / 2):
                t = (y - ymin) / SL
                if t > 0.93 or (t < 0.36 and z > float(_collar_h(t)) - 7):
                    continue                                   # punta e bordo del colletto pieni
                r = int(np.clip(round((F["Y"][0] - y) / SNK_CELL), 0, len(F["Y"]) - 1))
                c = int(np.clip(round((x - F["X"][0]) / SNK_CELL), 0, len(F["X"]) - 1))
                if keep_out[r, c]:
                    continue
                if any(math.dist((x, y), (e[0][0], e[0][1])) < 9 for e in eyes):
                    continue
                pts.append(_surface_at(F, x, y, z))
    # sul tetto (sopra le dita) i contorni si stringono: niente punti troppo vicini
    out = []
    for p, n in pts:
        if all(np.linalg.norm(p - q) >= MESH_STEP * 0.8 for q, _n in out[-60:]):
            out.append((p, n))
    return out


def _oriented_hole(p, n, size, round_=False):
    """Foro passante lungo la normale n: rombo con la punta in alto (stampabile
    anche di fianco) o tondo per gli occhielli."""
    mf = _mf()
    if round_:
        cs = mf.CrossSection.circle(size / 2, 24)
    else:
        cs = mf.CrossSection.square((size / math.sqrt(2), size / math.sqrt(2)), True).rotate(45)
    prism = cs.extrude(10.0).translate((0, 0, -5.0))
    up = np.array([0.0, 0.0, 1.0])
    u = np.cross(up, n)
    if np.linalg.norm(u) < 1e-3:
        u = np.array([1.0, 0.0, 0.0])
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    c = p + n * (SKIN / 2)
    M = [[u[0], v[0], n[0], c[0]], [u[1], v[1], n[1], c[1]], [u[2], v[2], n[2], c[2]]]
    return prism.transform(M)


def tongue_solid(eu: float):
    """Linguetta piatta da infilare sotto i lacci."""
    mf = _mf()
    SL = foot_length(eu) + 12.0
    L = (0.70 - 0.20) * SL + 30.0
    W = THROAT_W + 26.0
    cs = mf.CrossSection.square((W - 16, L - 16)).translate((-(W - 16) / 2, 8)).offset(8.0, mf.JoinType.Round)
    loop = mf.CrossSection.square((16.0, 14.0)).translate((-8.0, L - 2)) - \
        mf.CrossSection.square((10.0, 6.0)).translate((-5.0, L + 2))
    return (cs + loop).extrude(1.6)


def _half_ellipse(a: float, b: float) -> float:
    return math.pi * (3 * (a + b) - math.sqrt((3 * a + b) * (a + 3 * b))) / 2


def strap_length(st: dict) -> float:
    """Lunghezza stesa di una fascia: arco sopra il piede + i due tratti
    dentro la suola e nell'incavo."""
    return _half_ellipse(st["span"] / 2, st["h"]) + 2 * (SOLE_T + RECESS)


def _end_holes(_mf=None, _length: float = 0.0):
    """Fori per i pioli, dalla punta della fascia (allineati ai pioli)."""
    return [RECESS - PEGS[1], RECESS - PEGS[0]]


def strap_solid(st: dict):
    mf = _mf()
    w = st["w"]
    holes = []
    if st.get("y"):
        # infradito a «Y» stampato piatto: il nodo in alto, il palo verso il basso
        arms = []
        tails = SOLE_T + RECESS
        for sgn, L in zip((-1, 1), st["arms"]):
            Lt = L + tails
            ang = math.radians(sgn * 55)
            arm = mf.CrossSection.square((w, Lt)).translate((-w / 2, 0))
            ends = [(0.0, Lt - d) for d in _end_holes(mf, Lt)]
            arm_h = [mf.CrossSection.circle(STRAP_HOLE / 2, 24).translate(e) for e in ends]
            arm = arm - mf.CrossSection.batch_boolean(arm_h, mf.OpType.Add)
            arms.append(arm.rotate(math.degrees(-ang)))
        Lp = st["post"] + tails
        post = mf.CrossSection.square((10.0, Lp)).translate((-5.0, -Lp))
        post = post - mf.CrossSection.batch_boolean(
            [mf.CrossSection.circle(STRAP_HOLE / 2, 24).translate((0.0, -Lp + d)) for d in _end_holes(mf, Lp)],
            mf.OpType.Add)
        node = mf.CrossSection.circle(w * 0.75, 40)
        cs = mf.CrossSection.batch_boolean(arms + [post, node], mf.OpType.Add)
        return cs.extrude(ST)
    L = strap_length(st)
    cs = mf.CrossSection.square((L, w))
    for d in _end_holes(mf, L):
        for x in (d, L - d):
            holes.append(mf.CrossSection.circle(STRAP_HOLE / 2, 24).translate((x, w / 2)))
    cs = cs - mf.CrossSection.batch_boolean(holes, mf.OpType.Add)
    return cs.extrude(ST)


# ------------------------------------------------------------ piatti

def fit(m, side: float):
    """Gira il pezzo finché sta nel quadrato del piatto; None se non ci sta."""
    for ang in range(0, 91, 3):
        r = m.rotate((0, 0, ang))
        b = r.bounding_box()
        if b[3] - b[0] <= side and b[4] - b[1] <= side:
            return r.translate((-(b[0] + b[3]) / 2, -(b[1] + b[4]) / 2, -b[2]))
    return None


def fit_tf(m, side: float):
    """Come fit, ma restituisce la trasformazione (per girare più parti insieme).
    Prova gli angoli sui punti dell'involucro in pianta (veloce anche con pezzi pesanti)."""
    from scipy.spatial import ConvexHull
    xy = np.asarray(m.to_mesh().vert_properties)[:, :2]
    xy = xy[ConvexHull(xy).vertices]
    z0 = float(m.bounding_box()[2])
    for ang in range(0, 91, 3):
        r = math.radians(ang)
        c, s_ = math.cos(r), math.sin(r)
        q = xy @ np.array([[c, s_], [-s_, c]])
        lo, hi = q.min(0), q.max(0)
        if hi[0] - lo[0] <= side and hi[1] - lo[1] <= side:
            cx, cy = (lo + hi) / 2
            return lambda x, ang=ang, cx=float(cx), cy=float(cy): x.rotate((0, 0, ang)).translate((-cx, -cy, -z0))
    return None


def split_halves(sole, poly: List[Pt], height: float = SOLE_T + 4):
    """Due metà con due code di rondine a metà lunghezza."""
    mf = _mf()
    ys = [p[1] for p in poly]
    ym = (min(ys) + max(ys)) / 2
    xs = [p[0] for p in poly]
    x0, x1 = min(xs) - 20, max(xs) + 20
    back = mf.CrossSection.square((x1 - x0, ym - min(ys) + 20)).translate((x0, min(ys) - 20))
    wdt = (max(xs) - min(xs))
    for cx in (min(xs) + wdt * 0.3, min(xs) + wdt * 0.7):
        tab = mf.CrossSection([[(cx - 5, ym), (cx + 5, ym), (cx + 8, ym + 10), (cx - 8, ym + 10)]])
        back = back + tab
    prism = back.extrude(height).translate((0, 0, -2))
    loose = back.offset(0.15, mf.JoinType.Miter).extrude(height).translate((0, 0, -2))
    return sole ^ prism, sole - loose


def closed_parts(p: dict) -> Tuple[List[list], List[str]]:
    """Scarpa chiusa: per ogni piede suola (colore 1) e tomaia (colore 2)
    insieme sullo stesso piatto, intere o in due metà."""
    eu = float(p["size"])
    side = BEDS[p["bed"]] - 10
    plates, notes = [], []
    for left in (False, True):
        foot = "sinistra" if left else "destra"
        sole, poly = sole_solid(eu, p["fit"] == "larga", left, "chiusa", p["tread"])
        if p["style"] in ("sneaker", "calzino"):
            upper = sneaker_upper(poly, eu, laces=p["style"] == "sneaker", mesh=p.get("mesh", "rombi") == "rombi")
        else:
            upper = upper_solid(poly, eu)
        tf = fit_tf(sole + upper, side)
        if tf is not None:
            plates.append([(f"Suola {foot}", 0, tf(sole)), (f"Tomaia {foot}", 1, tf(upper))])
            continue
        H = float(upper.bounding_box()[5]) + 4
        sb, sf = split_halves(sole, poly, H)
        ub, uf = split_halves(upper, poly, H)
        for half, s_, u_ in (("tallone", sb, ub), ("punta", sf, uf)):
            tf = fit_tf(s_ + u_, side)
            if tf is None:
                raise ValueError("Questa scarpa non sta su questo piatto nemmeno divisa in due: scegli un piatto "
                                 "più grande.")
            plates.append([(f"Suola {foot}, {half}", 0, tf(s_)), (f"Tomaia {foot}, {half}", 1, tf(u_))])
        if not notes:
            notes.append("La scarpa non sta intera sul piatto: è divisa in due metà (tallone e punta) con due code "
                         "di rondine nella suola. Incastrale e incolla bene suola e tomaia con colla per TPU "
                         "(o colla per scarpe).")
    if p["style"] == "sneaker":
        from .belt3d import pack
        tg = tongue_solid(eu)
        tongues = []
        for foot in ("destra", "sinistra"):
            tf = fit_tf(tg, side)
            if tf is None:
                raise ValueError("La linguetta non sta su questo piatto: scegli un piatto più grande.")
            tongues.append((f"Linguetta {foot}", 1, tf(tg)))
        plates += pack(tongues, side)
    return plates, notes


def build_parts(p: dict) -> Tuple[List[Tuple[str, int, object]], List[str]]:
    eu = float(p["size"])
    wide = p["fit"] == "larga"
    style = p["style"]
    side = BEDS[p["bed"]] - 10
    items: List[Tuple[str, int, object]] = []
    notes: List[str] = []
    straps_all = []
    for left in (False, True):
        foot = "sinistra" if left else "destra"
        sole, poly = sole_solid(eu, wide, left, style, p["tread"])
        f = fit(sole, side)
        if f is not None:
            items.append((f"Suola {foot}", 0, f))
        else:
            back, front = split_halves(sole, poly)
            fb, ff = fit(back, side), fit(front, side)
            if fb is None or ff is None:
                raise ValueError("Questa suola non sta su questo piatto nemmeno divisa in due: scegli un piatto "
                                 "più grande.")
            items += [(f"Suola {foot}, tallone", 0, fb), (f"Suola {foot}, punta", 0, ff)]
            if not notes:
                notes.append("La suola non sta intera sul piatto: è divisa in due metà con due code di rondine. "
                             "Incastrale e incollale con colla istantanea per TPU (o colla per scarpe).")
        _a, straps = anchors(style, poly, eu, left)
        straps_all += [(f"{st['name']} {foot}", st) for st in straps]
    for name, st in straps_all:
        m = strap_solid(st)
        f = fit(m, side)
        if f is None:
            raise ValueError(f"«{name}» non sta su questo piatto: scegli un piatto più grande.")
        items.append((name, 1, f))
    return items, notes


def plates_of(items, side: float):
    """Una suola (o mezza) per piatto; le fasce insieme su uno o più piatti."""
    from .belt3d import pack
    soles = [[it] for it in items if it[0].startswith("Suola")]
    straps = [it for it in items if not it[0].startswith("Suola")]
    return soles + (pack(straps, side) if straps else [])


def build_scarpa(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    side = BEDS[p["bed"]] - 10
    if p["style"] in ("chiusa", "sneaker", "calzino"):
        plates, extra = closed_parts(p)
    else:
        items, extra = build_parts(p)
        plates = plates_of(items, side)
    sel = int(p["plate"])
    if sel > len(plates):
        raise ValueError(f"Queste scarpe stanno su {len(plates)} piatti: scegli un numero da 1 a {len(plates)} "
                         "(0 = tutti, solo per vederli).")
    if sel == 0:
        shown, x = [], 0.0
        for pl in plates:
            bb = np.array([m.bounding_box() for _n, _c, m in pl])
            shown += [(nm, c, m.translate((x - bb[:, 0].min(), -bb[:, 1].min(), 0))) for nm, c, m in pl]
            x += bb[:, 3].max() - bb[:, 0].min() + 20
        chosen = shown
    else:
        chosen = plates[sel - 1]
    bb = np.array([m.bounding_box() for _n, _c, m in chosen])
    cx, cy = (bb[:, 0].min() + bb[:, 3].max()) / 2, (bb[:, 1].min() + bb[:, 4].max()) / 2
    chosen = [(n, c, m.translate((-cx, -cy, 0))) for n, c, m in chosen]
    parts = [Part(n, c, _from_mf(m)) for n, c, m in chosen]
    span = float(max(bb[:, 3].max() - bb[:, 0].min(), bb[:, 4].max() - bb[:, 1].min()))
    view = view_of(chosen, max(0.25, span / 1000))
    ctx.notes += _notes(p, plates, sel, extra)
    return _model(parts, colors, ["Suole", "Fasce e tomaie"], ctx.notes, view, process_set=dict(PROCESS),
                  sizes={"piatti": float(len(plates)), "piede_mm": foot_length(float(p["size"]))})


def _notes(p, plates, sel, extra) -> List[str]:
    FL = foot_length(float(p["size"]))
    name = {"ciabatta": "Ciabatte", "infradito": "Infradito", "sandalo": "Sandali",
            "chiusa": "Scarpe chiuse", "sneaker": "Sneaker con i lacci",
            "calzino": "Sneaker senza lacci"}[p["style"]]
    out = [f"{name} numero {float(p['size']):.0f} (piede lungo circa {f"{FL / 10:.1f}".replace(".", ",")} cm): {len(plates)} piatti.",
           "Piatti: " + "; ".join(f"{i + 1} = " + ", ".join(nm.lower() for nm, _c, _m in pl)
                                  for i, pl in enumerate(plates)) + "."]
    if sel == 0:
        out.append(f"Qui vedi tutti i pezzi. Per stampare scegli «Piatto da stampare» da 1 a {len(plates)}.")
    out += extra
    if p["style"] in ("sneaker", "calzino"):
        out.append("La tomaia segue la forma del piede; solo sopra le dita il soffitto sale un po' a punta: è il "
                   "minimo perché nessuno strato sporga più di 55° e si stampi senza supporti.")
        if p.get("mesh", "rombi") == "rombi":
            out.append("La rete di rombi la rende morbida: si piega, avvolge il piede e fa passare l'aria. I rombi "
                       "hanno la punta in alto, così si stampano anche sui fianchi.")
    if p["style"] == "sneaker":
        out.append(f"Lacci: {EYELETS} coppie di occhielli, servono lacci da 100-120 cm. La linguetta (stampata a "
                   "parte) va sotto i lacci; il passante in cima tiene il laccio dell'ultimo giro.")
    elif p["style"] == "calzino":
        out.append("Senza lacci: la gola davanti si apre quando infili il piede e poi si richiude. Se entra duro "
                   "scegli «Pianta: larga».")
    if p["style"] in ("chiusa", "sneaker", "calzino"):
        return out + [
            "Solo TPU (95A). Stampa lento, 20-30 mm/s, con poca retrazione e la ventola accesa: dove si chiude, "
            "la tomaia non sporge mai più di 55° e si stampa senza supporti.",
            "Suola e tomaia sono un pezzo solo; con una stampante a più colori escono in due colori.",
            "Misura prima il piede: in piedi, dal tallone alla punta del dito più lungo. Dentro c'è circa 7 mm di "
            "spazio in più; se il piede è largo scegli «Pianta: larga».",
            "Il TPU non respira: mettile con le calze e lasciale asciugare. Sul bagnato e sulle piastrelle il TPU "
            "scivola: attenzione. Sono scarpe da casa, giardino e spiaggia, non da corsa.",
        ]
    out += [
        "Solo TPU (95A va bene; 85A più morbido ma più difficile). Stampa lento, 20-30 mm/s, con poca "
        "retrazione. La suola ha dentro un riempimento a onde (gyroid) che la rende morbida.",
        "Misura prima il piede: in piedi, dal tallone alla punta del dito più lungo. Se è più lungo di quanto "
        "scritto sopra, sali di un numero.",
        "Montaggio: infila ogni estremità della fascia dall'alto nella sua fessura, girala sotto la suola verso "
        "il centro e premi i due fori sui due pioli dell'incavo. Prova la scarpa, poi una goccia di colla "
        "istantanea nell'incavo ferma tutto.",
        "Sotto, il battistrada fa presa sull'asciutto; sul bagnato e sulle piastrelle il TPU scivola: "
        "attenzione. Sono scarpe da casa, piscina e spiaggia, non da corsa.",
    ]
    return out


FIELDS = [
    _choice("style", "Modello", "ciabatta",
            [("ciabatta", "Ciabatta (una fascia larga)"), ("infradito", "Infradito"),
             ("sandalo", "Sandalo (due fasce)"), ("chiusa", "Scarpa chiusa (tipo mocassino)"),
             ("sneaker", "Sneaker con i lacci"), ("calzino", "Sneaker senza lacci (tipo calzino)")]),
    _f("size", "Numero (taglia europea)", "number", 40, min=28, max=48, step=1),
    _choice("fit", "Pianta", "normale", [("normale", "Normale"), ("larga", "Larga")]),
    _choice("mesh", "Tomaia", "rombi", [("rombi", "Rete a rombi (morbida, respira)"), ("pieno", "Piena")],
            show_if={"style": ["sneaker", "calzino"]}),
    _choice("tread", "Sotto la suola", "rombi", [("rombi", "Battistrada a rombi"), ("liscio", "Liscio")]),
    _choice("bed", "Piatto della stampante", "25",
            [("18", "18 cm (A1 mini, Prusa Mini)"), ("22", "22 cm (Ender 3, Kobra)"),
             ("25", "25 cm (A1, P1S, X1, MK4)"), ("27", "27 cm (Snapmaker U1)"), ("35", "35 cm")]),
    _f("plate", "Piatto da stampare (0 = vedi tutti)", "number", 0, min=0, max=20, step=1),
]

KINDS = {
    "scarpa": {
        "label": "Ciabatte, sandali e scarpe", "group": "Moda e tessuti",
        "desc": "Scarpe in TPU sul tuo numero: ciabatte, infradito e sandali con fasce che si agganciano sotto, "
                "oppure scarpa chiusa e sneaker stampate in un pezzo. Se non sta sul piatto si divide da sola in due.",
        "colors": [("Suole", "#2f3a45"), ("Fasce e tomaie", "#d9734e")],
        "fields": FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"scarpa": build_scarpa})
