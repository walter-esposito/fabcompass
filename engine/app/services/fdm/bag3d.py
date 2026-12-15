"""Borsa montabile (2026-12-15, richiesta dell'utente: vestiti, borse,
cinture e scarpe stampati; terzo passo dopo il tessuto a maglie e il tulle).

Pannelli piatti (davanti, dietro, due fianchi, fondo; a scelta coperchio
con pattina e manici) che si uniscono con cerniere: lungo ogni bordo da
unire i due pannelli hanno dei «rulli» (cilindri con un foro) alternati,
e nel foro si infila un pezzo di filamento da 1,75 mm come perno. Niente
supporti e niente colla; la borsa si piega come una scatola di cartone.

Geometria di una cerniera (pannello stampato sul piatto, z da 0 a t):
- l'asse sta sul bordo del pannello, all'altezza R;
- nei tratti suoi il pannello ha un rullo a «D» (cerchio di raggio R più
  il rettangolo sotto, per appoggiare bene sul piatto) che sporge di R
  oltre il bordo, con il foro del perno;
- nei tratti dell'altro pannello il bordo è scavato fino a R + gioco,
  così il rullo dell'altro ci gira dentro;
- piegando un pannello di 90° verso l'interno (la faccia in alto di
  stampa è l'interno della borsa) le parti non si toccano: lo controlla
  tests/test_bag.py girando la cerniera di prova.
I tratti sono in numero dispari e simmetrici: il bordo si può montare in
tutti e due i versi.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import signs3d as S
from .ideas3d import _model
from .parametric3d import _from_mf, _mf
from .signs3d import Canvas, Part, _choice, _Ctx, _f

Seg = Tuple[float, float, bool]          # inizio, fine lungo il bordo, rullo di questo pezzo?

# per filamento: spessore dei pannelli, raggio dei rulli, gioco, diametro del foro del perno
MATERIALS: Dict[str, Dict[str, float]] = {
    "pla": {"t": 2.0, "R": 3.5, "c": 0.4, "hole": 2.2},
    "petg": {"t": 2.0, "R": 3.5, "c": 0.45, "hole": 2.25},
    "tpu": {"t": 2.4, "R": 3.8, "c": 0.5, "hole": 2.3},
}
KNUCKLE = 12.0           # lunghezza di un tratto di cerniera (circa)
MAGNET_D, MAGNET_H = 10.0, 2.0
GAP_LAYOUT = 10.0
SEGS = 32


# ------------------------------------------------------------ cerniere

def segments(L: float, mine_even: bool, margin: Optional[float] = None) -> List[Seg]:
    """Tratti di una cerniera lungo un bordo lungo L: numero dispari, i pari
    a un pezzo e i dispari all'altro, con un margine libero agli angoli."""
    m = min(8.0, L * 0.15) if margin is None else margin
    usable = L - 2 * m
    n = max(3, int(round(usable / KNUCKLE)))
    if n % 2 == 0:
        n += 1
    while n > 3 and (usable - (n - 1) * 0.5) / n < 6:
        n -= 2
    c = 0.5
    seg = (usable - (n - 1) * c) / n
    if seg < 4:
        raise ValueError(f"Un bordo di {L:.0f} mm è troppo corto per la cerniera: allunga il pezzo.")
    out = []
    for i in range(n):
        s0 = m + i * (seg + c)
        out.append((s0, s0 + seg, (i % 2 == 0) == mine_even))
    return out


def foot_segments(centers: List[float], foot: float, mine_feet: bool) -> List[Seg]:
    """Cerniera dei manici: un tratto largo quanto il piede del manico,
    fra due tratti del pannello."""
    out: List[Seg] = []
    side = 10.0
    for cx in centers:
        a, b = cx - foot / 2, cx + foot / 2
        if mine_feet:
            out.append((a, b, True))
        else:
            out += [(a - 0.5 - side, a - 0.5, True), (a, b, False), (b + 0.5, b + 0.5 + side, True)]
    return out


class Panel:
    """Pannello rettangolare w × h (fra gli assi delle cerniere) con le
    cerniere sui bordi: edges[nome] = tratti, nome in bottom/top/left/right."""

    def __init__(self, name: str, w: float, h: float, color: int = 0):
        self.name, self.w, self.h, self.color = name, w, h, color
        self.edges: Dict[str, List[Seg]] = {}
        self.add_cs = []          # sagome 2D in più (linguette)
        self.cut_cs = []          # fori passanti
        self.bosses: List[Tuple[float, float, str]] = []   # calamite: x, y, "sotto" o "sopra"
        self.decor: Optional[str] = None
        self.keep_out = []        # zone senza trafori


def _edge_frame(p: Panel, edge: str):
    """(origine, direzione lungo il bordo, direzione verso fuori)."""
    return {"bottom": ((0.0, 0.0), (1, 0), (0, -1)), "top": ((0.0, p.h), (1, 0), (0, 1)),
            "left": ((0.0, 0.0), (0, 1), (-1, 0)), "right": ((p.w, 0.0), (0, 1), (1, 0))}[edge]


def _rect_cs(x0, y0, x1, y1):
    mf = _mf()
    return mf.CrossSection.square((x1 - x0, y1 - y0)).translate((x0, y0))


def _along_rect(p: Panel, edge: str, s0: float, s1: float, d0: float, d1: float):
    """Rettangolo fra s0 e s1 lungo il bordo e fra d0 e d1 verso fuori."""
    (ox, oy), (ax, ay), (nx, ny) = _edge_frame(p, edge)
    xs = [ox + ax * s + nx * d for s in (s0, s1) for d in (d0, d1)]
    ys = [oy + ay * s + ny * d for s in (s0, s1) for d in (d0, d1)]
    return _rect_cs(min(xs), min(ys), max(xs), max(ys))


def _knuckle(p: Panel, edge: str, s0: float, s1: float, R: float):
    """Rullo a «D» lungo il bordo, da s0 a s1: cilindro di raggio R con
    l'asse sul bordo all'altezza R, più il rettangolo sotto l'asse."""
    mf = _mf()
    L = s1 - s0
    (ox, oy), (ax, _ay), _n = _edge_frame(p, edge)
    cyl = mf.Manifold.cylinder(L, R, R, SEGS)
    if ax:          # bordo lungo x
        k = cyl.rotate((0, 90, 0)) + mf.Manifold.cube((L, 2 * R, R)).translate((0, -R, -R))
        return k.translate((ox + s0, oy, R))
    k = cyl.rotate((-90, 0, 0)) + mf.Manifold.cube((2 * R, L, R)).translate((-R, 0, -R))
    return k.translate((ox, oy + s0, R))


def _pin_hole(p: Panel, edge: str, R: float, d: float):
    mf = _mf()
    (ox, oy), (ax, ay), _n = _edge_frame(p, edge)
    L = (p.w if ax else p.h) + 40
    h = mf.Manifold.cylinder(L, d / 2, d / 2, 24)
    if ax:
        return h.rotate((0, 90, 0)).translate((ox - 20, oy, R))
    return h.rotate((-90, 0, 0)).translate((ox, oy - 20, R))


def panel_solid(p: Panel, k: Dict[str, float]):
    """Solido del pannello (manifold), sul piatto."""
    mf = _mf()
    t, R, c, hole = k["t"], k["R"], k["c"], k["hole"]
    cs = _rect_cs(0, 0, p.w, p.h)
    for a in p.add_cs:
        cs = cs + a
    for edge, segs in p.edges.items():
        for s0, s1, mine in segs:
            if not mine:
                cs = cs - _along_rect(p, edge, s0 - c, s1 + c, -(R + c), 1.0)
    for h in p.cut_cs:
        cs = cs - h
    if p.decor == "esagoni":
        cs = cs - _hex_holes(p, k)
    solid = cs.extrude(t)
    extra = []
    for edge, segs in p.edges.items():
        for s0, s1, mine in segs:
            if mine:
                extra.append(_knuckle(p, edge, s0, s1, R))
    boss_h = t + 1.4
    for x, y, _side in p.bosses:
        extra.append(mf.Manifold.cylinder(boss_h, MAGNET_D / 2 + 2.5, MAGNET_D / 2 + 2.5, SEGS).translate((x, y, 0)))
    if extra:
        solid = mf.Manifold.batch_boolean([solid] + extra, mf.OpType.Add)
    cuts = [_pin_hole(p, e, R, hole) for e, segs in p.edges.items() if any(m for _a, _b, m in segs)]
    for x, y, side in p.bosses:
        r = MAGNET_D / 2 + 0.15
        dz = MAGNET_H + 0.1
        z0 = -1.0 if side == "sotto" else boss_h - dz
        cuts.append(mf.Manifold.cylinder(dz + 1.0, r, r, SEGS).translate((x, y, z0)))
    if cuts:
        solid = solid - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
    return solid


def _hex_holes(p: Panel, k: Dict[str, float]):
    """Trafori esagonali (alleggeriscono e decorano), lontani dai bordi."""
    mf = _mf()
    r, rib, border = 6.0, 3.0, 12.0
    R2 = r + rib / math.sqrt(3)
    dx, dy = 1.5 * R2, math.sqrt(3) * R2
    holes = []
    nx, ny = int(p.w / dx) + 2, int(p.h / dy) + 2
    hx = mf.CrossSection.circle(r, 6)
    for i in range(nx):
        for j in range(ny):
            x, y = i * dx, j * dy + (dy / 2 if i % 2 else 0)
            if x - r < border or x + r > p.w - border or y - r < border or y + r > p.h - border:
                continue
            if any(x0 - r < x < x1 + r and y0 - r < y < y1 + r for x0, y0, x1, y1 in p.keep_out):
                continue
            holes.append(hx.translate((x, y)))
    if not holes:
        return mf.CrossSection()
    return mf.CrossSection.batch_boolean(holes, mf.OpType.Add)


def _rounded(x0, y0, x1, y1, r):
    mf = _mf()
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    pts = [(x0 + r, y0 + r), (x1 - r, y0 + r), (x1 - r, y1 - r), (x0 + r, y1 - r)]
    return mf.CrossSection.batch_hull([mf.CrossSection.circle(r, SEGS).translate(q) for q in pts])


# ------------------------------------------------------------ manico

def handle_solid(span: float, height: float, k: Dict[str, float], foot: float):
    """Manico ad arco stampato piatto: due gambe larghe «foot» con il rullo
    in fondo (asse a y = 0), unite da un arco in alto."""
    mf = _mf()
    a = span / 2
    w = foot
    r_arc = a
    top = max(height - r_arc, 10.0)
    pts = [(-a, 0.0), (-a, top)]
    for i in range(1, 24):
        th = math.pi - math.pi * i / 24
        pts.append((a * math.cos(th), top + r_arc * math.sin(th)))
    pts += [(a, top), (a, 0.0)]
    circ = mf.CrossSection.circle(w / 2, SEGS)
    pieces = [mf.CrossSection.batch_hull([circ.translate(p0), circ.translate(p1)]) for p0, p1 in zip(pts, pts[1:])]
    cs = mf.CrossSection.batch_boolean(pieces, mf.OpType.Add)
    cs = cs ^ _rect_cs(-a - w, 0.0, a + w, top + r_arc + w)
    th = k["t"] + 1.5
    solid = cs.extrude(th)
    foot_edge = Panel("Manico", 2 * a + w, 1)
    knuckles = [_knuckle(foot_edge, "bottom", cx - w / 2, cx + w / 2, k["R"]) for cx in (-a, a)]
    solid = mf.Manifold.batch_boolean([solid] + knuckles, mf.OpType.Add)
    pin = mf.Manifold.cylinder(2 * a + 2 * w + 10, k["hole"] / 2, k["hole"] / 2, 24).rotate((0, 90, 0))
    solid = solid - pin.translate((-a - w - 5, 0, k["R"]))
    return solid


# ------------------------------------------------------------ borsa

def bag_panels(p: dict, k: Dict[str, float]) -> List[Tuple[Panel, object]]:
    """Pannelli della borsa (con le cerniere già decise)."""
    W, H, D = float(p["width"]), float(p["height"]), float(p["depth"])
    lid = p["closure"] == "coperchio"
    handles = p["handles"]
    if lid and handles == "manici":
        raise ValueError("Con il coperchio i manici stampati non hanno posto: scegli le maniglie nei pannelli "
                         "o gli anelli per la tracolla.")
    if handles == "fessura" and (W < 110 or H < 80):
        raise ValueError("Per la maniglia nel pannello servono almeno 110 mm di larghezza e 80 di altezza.")
    decor = p.get("decor") or "pieno"
    front = Panel("Davanti", W, H)
    # col coperchio il dietro è più alto: i rulli fra coperchio e pattina
    # restano sopra il bordo del davanti
    lift = k["R"] + 2.5 if lid else 0.0
    back = Panel("Dietro", W, H + lift)
    # anche i fianchi arrivano sotto il coperchio; le cerniere degli angoli
    # restano quelle lunghe H, contate dal fondo
    sides = [Panel("Fianco sinistro", D, H + lift), Panel("Fianco destro", D, H + lift)]
    bottom = Panel("Fondo", W, D)
    for pn in (front, back):
        pn.edges["bottom"] = segments(W, True)
        pn.edges["left"] = segments(H, True)
        pn.edges["right"] = segments(H, True)
        pn.decor = decor
    for sd in sides:
        sd.edges["bottom"] = segments(D, True)
        sd.edges["left"] = segments(H, False)
        sd.edges["right"] = segments(H, False)
        sd.decor = decor
    for e, L in (("bottom", W), ("top", W), ("left", D), ("right", D)):
        bottom.edges[e] = segments(L, False)
    out: List[Tuple[Panel, object]] = [(front, None), (back, None), (sides[0], None), (sides[1], None),
                                       (bottom, None)]
    if handles == "fessura":
        sw = min(100.0, W - 40)
        for pn in (front, back) if not lid else (back,):
            y1 = H - 14
            pn.cut_cs.append(_rounded(W / 2 - sw / 2, y1 - 24, W / 2 + sw / 2, y1, 12))
            pn.keep_out.append((W / 2 - sw / 2 - 6, y1 - 30, W / 2 + sw / 2 + 6, y1 + 6))
    if handles == "anelli":
        for sd in sides:
            tw = min(40.0, D - 4)
            sw = tw - 10
            top = sd.h
            tab = _rounded(D / 2 - tw / 2, top - 6, D / 2 + tw / 2, top + 18, 5)
            sd.add_cs.append(tab)
            sd.cut_cs.append(_rounded(D / 2 - sw / 2, top + 5, D / 2 + sw / 2, top + 12, 3))
    if handles == "manici":
        span = min(max(W * 0.45, 70.0), 140.0)
        foot = 16.0
        feet = [W / 2 - span / 2, W / 2 + span / 2]
        for pn in (front, back):
            pn.edges["top"] = foot_segments(feet, foot, False)
        hh = 110.0
        for i in range(2):
            out.append((None, ("Manico", span, hh, foot)))
    if lid:
        # la pattina scende davanti al pannello del davanti, a mezzo millimetro
        # dalla faccia esterna (calamite quasi a contatto)
        LD = D + 4.0
        hf = min(max(H * 0.45, 45.0), 120.0)
        cover = Panel("Coperchio", W, LD, 1)
        flap = Panel("Pattina", W, hf, 1)
        back.edges["top"] = segments(W, True)
        cover.edges["bottom"] = segments(W, False)
        cover.edges["top"] = segments(W, True)
        flap.edges["top"] = segments(W, False)
        xs = [W / 2] if W < 160 else [W / 4 + 10, 3 * W / 4 - 10]
        for x in xs:
            flap.bosses.append((x, 14.0, "sopra"))
            yf = H + lift - hf + 14.0
            front.bosses.append((x, yf, "sotto"))
            front.keep_out.append((x - 12, yf - 12, x + 12, yf + 12))
        out += [(cover, None), (flap, None)]
    return out


def _layout(items: List[Tuple[str, int, object]]) -> List[Tuple[str, int, object]]:
    """Dispone i pezzi in file (dal più alto), centrati sull'origine."""
    boxes = []
    for name, col, m in items:
        b = m.bounding_box()
        boxes.append((name, col, m.translate((-b[0], -b[1], -b[2])), b[3] - b[0], b[4] - b[1]))
    area = sum(w * h for _n, _c, _m, w, h in boxes)
    row_w = max(max(w for *_x, w, _h in boxes), math.sqrt(area) * 1.3)
    boxes.sort(key=lambda b: -b[4])
    placed, x, y, row_h = [], 0.0, 0.0, 0.0
    for name, col, m, w, h in boxes:
        if x > 0 and x + w > row_w:
            x, y, row_h = 0.0, y + row_h + GAP_LAYOUT, 0.0
        placed.append((name, col, m.translate((x, y, 0))))
        x += w + GAP_LAYOUT
        row_h = max(row_h, h)
    lo = np.min([m.bounding_box()[:2] for _n, _c, m in placed], axis=0)
    hi = np.max([m.bounding_box()[3:5] for _n, _c, m in placed], axis=0)
    cx, cy = (lo + hi) / 2
    return [(n, c, m.translate((-cx, -cy, 0))) for n, c, m in placed]


def _view(placed, cell: float) -> Tuple[Canvas, np.ndarray]:
    """Vista dall'alto: contorni pieni e fori vuoti (area con segno)."""
    bb = np.array([m.bounding_box() for _n, _c, m in placed])
    x0, y0 = float(bb[:, 0].min()), float(bb[:, 1].min())
    W, H = float(bb[:, 3].max()) - x0, float(bb[:, 4].max()) - y0
    cv = Canvas(W, H, cell, margin=4.0)
    sx, sy = x0 + W / 2, y0 + H / 2      # la tela è centrata sull'origine

    def signed(pg):
        a = np.asarray(pg)
        return 0.5 * float(np.sum(a[:, 0] * np.roll(a[:, 1], -1) - np.roll(a[:, 0], -1) * a[:, 1]))

    view = np.full((cv.ny, cv.nx), -1, np.int8)
    for _n, col, m in placed:
        polys = [pg for pg in m.project().to_polygons() if len(pg) >= 3]
        outer = [pg for pg in polys if signed(pg) > 0]
        holes = [pg for pg in polys if signed(pg) <= 0]

        def fn(d, outer=outer, holes=holes):
            for pg in outer:
                d.polygon([cv.px(x - sx, y - sy) for x, y in pg], fill=255)
            for pg in holes:
                d.polygon([cv.px(x - sx, y - sy) for x, y in pg], fill=0)
        view[cv.draw(fn)] = col
    return cv, view


def assembled(p: dict):
    """Borsa montata, per i controlli e la miniatura: [(nome, colore,
    solido)] con gli assi delle cerniere sugli spigoli della scatola
    0..W × 0..D × 0..H (dentro la borsa la faccia di stampa in alto).
    Solo rotazioni, niente specchi: i pezzi stampati si montano così."""
    full = dict(p)
    k = dict(MATERIALS[full["material"]])
    R = k["R"]
    W, H, D = float(full["width"]), float(full["height"]), float(full["depth"])
    lift = R + 2.5 if full["closure"] == "coperchio" else 0.0
    out = []
    panels = bag_panels(full, k)

    def tf(m, rows):
        return m.transform(np.array(rows, float))

    for pn, extra in panels:
        if pn is None:
            continue
        T = {
            "Fondo": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, -R]],
            "Davanti": [[-1, 0, 0, W], [0, 0, 1, -R], [0, 1, 0, 0]],
            "Dietro": [[1, 0, 0, 0], [0, 0, -1, D + R], [0, 1, 0, 0]],
            "Fianco sinistro": [[0, 0, 1, -R], [1, 0, 0, 0], [0, 1, 0, 0]],
            "Fianco destro": [[0, 0, -1, W + R], [-1, 0, 0, D], [0, 1, 0, 0]],
            "Coperchio": [[1, 0, 0, 0], [0, -1, 0, D], [0, 0, -1, H + lift + R]],
            "Pattina": [[-1, 0, 0, W], [0, 0, 1, -4 - R], [0, 1, 0, H + lift - pn.h]],
        }[pn.name]
        out.append((pn.name, pn.color, tf(panel_solid(pn, k), T)))
    hd = [e for pn, e in panels if pn is None]
    if hd:
        _n, span, hh, foot = hd[0]
        h = handle_solid(span, hh, k, foot)
        out.append(("Manico davanti", 1, tf(h, [[-1, 0, 0, W / 2], [0, 0, 1, -R], [0, 1, 0, H]])))
        out.append(("Manico dietro", 1, tf(h, [[1, 0, 0, W / 2], [0, 0, -1, D + R], [0, 1, 0, H]])))
    return out


PIECES = {
    "tutti": None,
    "davanti": ("Davanti",),
    "dietro": ("Dietro",),
    "fianchi": ("Fianco sinistro", "Fianco destro"),
    "fondo": ("Fondo",),
    "coperchio": ("Coperchio", "Pattina"),
    "manici": ("Manico",),
}


def build_borsa(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    mat = p["material"]
    k = dict(MATERIALS[mat])
    if float(p.get("hole") or 0) > 0:
        k["hole"] = float(p["hole"])
    if p["what"] == "prova":
        return _build_test(k, mat, colors, ctx)
    panels = bag_panels(p, k)
    want = PIECES[p["pieces"]]
    items = []
    for pn, extra in panels:
        if pn is not None:
            if want is None or pn.name in want:
                items.append((pn.name, pn.color, panel_solid(pn, k)))
        else:
            _n, span, hh, foot = extra
            if want is None or "Manico" in want:
                items.append(("Manico", 1, handle_solid(span, hh, k, foot)))
    if not items:
        raise ValueError("Questa borsa non ha questo pezzo (niente coperchio o niente manici): "
                         "scegli un altro pezzo in «Pezzi da stampare».")
    placed = _layout(items)
    parts = [Part(n, c, _from_mf(m)) for n, c, m in placed]
    cv, view = _view(placed, max(0.3, _span(placed) / 900))
    ctx.notes += _notes(p, k, mat, panels)
    return _model(parts, colors, ["Borsa", "Coperchio e manici"], ctx.notes, view,
                  process_set={"enable_support": "0"}, bridges_only=True,
                  sizes={"pezzi": float(len(items))})


def _span(placed) -> float:
    bb = np.array([m.bounding_box() for _n, _c, m in placed])
    return float(max(bb[:, 3].max() - bb[:, 0].min(), bb[:, 4].max() - bb[:, 1].min()))


def test_pair(k: Dict[str, float]) -> Tuple[Panel, Panel]:
    """Due pezzetti 50 × 35 uniti da una cerniera (A sopra, B sotto)."""
    a, b = Panel("Prova A", 50, 35), Panel("Prova B", 50, 35)
    a.edges["top"] = segments(50, True)
    b.edges["bottom"] = segments(50, False)
    return a, b


def _build_test(k, mat, colors, ctx) -> S.Model:
    a, b = test_pair(k)
    placed = _layout([(a.name, 0, panel_solid(a, k)), (b.name, 0, panel_solid(b, k))])
    parts = [Part(n, c, _from_mf(m)) for n, c, m in placed]
    cv, view = _view(placed, 0.2)
    ctx.notes += [
        f"Prova della cerniera: due pezzetti da unire con un pezzo di filamento da 1,75 mm (foro da {k['hole']:.2f} mm).".replace(".", ",", 1).replace("1,75", "1,75"),
        "Taglia 6 cm di filamento dritto, infilalo nei rulli e piega: deve girare senza forzare e senza ballare. "
        "Se entra duro aumenta «Foro del perno» di 0,1 mm; se balla abbassalo.",
        _material_note(mat),
    ]
    return _model(parts, colors, ["Borsa", "Coperchio e manici"], ctx.notes, view,
                  process_set={"enable_support": "0"}, bridges_only=True, sizes={"pezzi": 2.0})


def _material_note(mat: str) -> str:
    if mat == "tpu":
        return ("TPU: la borsa viene morbida e si schiaccia; stampa lento (20-30 mm/s). I perni restano di "
                "filamento rigido (PLA o PETG).")
    if mat == "petg":
        return "PETG: più robusto del PLA e regge il caldo dell'auto; asciuga il filamento."
    return "PLA: il più facile e rigido; non lasciarla al sole in macchina (si deforma sopra i 50-55 °C)."


def _notes(p, k, mat, panels) -> List[str]:
    W, H, D = float(p["width"]), float(p["height"]), float(p["depth"])
    sizes = []
    for pn, extra in panels:
        if pn is not None:
            sizes.append(f"{pn.name.lower()} {pn.w:.0f}×{pn.h:.0f}")
    out = [
        f"Borsa {W:.0f} × {H:.0f} × {D:.0f} mm. Pezzi: " + ", ".join(sizes) + " mm (più i rulli delle cerniere).",
        "Se i pezzi non stanno tutti sul piatto, stampali uno alla volta con «Pezzi da stampare».",
        "Perni: pezzi di filamento da 1,75 mm, dritti (tagliali da un tratto di bobina e raddrizzali), lunghi "
        "quanto il bordo. Prima prova la cerniera con la «Prova della cerniera».",
        "Montaggio: stendi il fondo con davanti, dietro e fianchi intorno, a croce, e infila i perni del fondo. "
        "Poi alza i pannelli e infila dall'alto i perni degli angoli.",
        "Ferma i perni piegando la punta con una pinza o con una goccia di colla, così non scivolano fuori.",
    ]
    if p["closure"] == "coperchio":
        out.append("Calamite: rotonde 10 × 2 mm, a coppie. Quelle della pattina vanno nei fori sul lato interno, "
                   "quelle del davanti nei fori sul lato esterno (sotto la pattina). Prima di incollarle controlla "
                   "che si attirino; una goccia di colla istantanea le ferma.")
    if p["handles"] == "anelli":
        out.append("Anelli: nelle asole dei fianchi passa una cinghia da 25-30 mm, un cordino o una striscia di "
                   "«Tessuto a maglie».")
    if p["handles"] == "manici":
        out.append("Manici: ogni piede ha un rullo che va fra i due rulli del bordo alto; infila un perno per piede.")
    out.append(_material_note(mat))
    out.append("Per una borsa morbida dentro puoi cucire o incollare una fodera di stoffa ai pannelli.")
    return out


BAG_FIELDS = [
    _choice("what", "Cosa stampare", "borsa",
            [("borsa", "La borsa"), ("prova", "Prova della cerniera (due pezzetti)")]),
    _choice("material", "Filamento", "pla", [("pla", "PLA"), ("petg", "PETG"), ("tpu", "TPU (morbido)")]),
    _f("width", "Larghezza (mm)", "number", 180, min=80, max=300, step=5, show_if={"what": ["borsa"]}),
    _f("height", "Altezza (mm)", "number", 140, min=60, max=300, step=5, show_if={"what": ["borsa"]}),
    _f("depth", "Profondità (mm)", "number", 60, min=40, max=150, step=5, show_if={"what": ["borsa"]}),
    _choice("handles", "Per portarla", "fessura",
            [("fessura", "Maniglie nei pannelli"), ("manici", "Manici stampati"),
             ("anelli", "Anelli per una tracolla"), ("nessuno", "Niente (pochette)")],
            show_if={"what": ["borsa"]}),
    _choice("closure", "Chiusura", "aperta",
            [("aperta", "Aperta"), ("coperchio", "Coperchio con pattina e calamite 10 × 2")],
            show_if={"what": ["borsa"]}),
    _choice("decor", "Pannelli", "pieno", [("pieno", "Pieni"), ("esagoni", "Traforati a esagoni")],
            show_if={"what": ["borsa"]}),
    _choice("pieces", "Pezzi da stampare", "tutti",
            [("tutti", "Tutti i pezzi"), ("davanti", "Davanti"), ("dietro", "Dietro"),
             ("fianchi", "I due fianchi"), ("fondo", "Fondo"), ("coperchio", "Coperchio e pattina"),
             ("manici", "Manici")],
            show_if={"what": ["borsa"]}),
    _f("hole", "Foro del perno (mm, 0 = di serie)", "number", 0, min=0, max=3, step=0.05, advanced=True),
]

KINDS = {
    "borsa": {
        "label": "Borsa montabile", "group": "Moda e tessuti",
        "desc": "Una borsa a pannelli che si montano con cerniere e perni di filamento, senza colla: maniglie, "
                "manici o tracolla, coperchio con calamite, pannelli pieni o traforati. Anche in TPU.",
        "colors": [("Borsa", "#c98b6b"), ("Coperchio e manici", "#5b4a42")],
        "fields": BAG_FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"borsa": build_borsa})
