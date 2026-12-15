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


def split_halves(sole, poly: List[Pt]):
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
    prism = back.extrude(SOLE_T + 4).translate((0, 0, -2))
    loose = back.offset(0.15, mf.JoinType.Miter).extrude(SOLE_T + 4).translate((0, 0, -2))
    return sole ^ prism, sole - loose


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
    return _model(parts, colors, ["Suole", "Fasce"], ctx.notes, view, process_set=dict(PROCESS),
                  sizes={"piatti": float(len(plates)), "piede_mm": foot_length(float(p["size"]))})


def _notes(p, plates, sel, extra) -> List[str]:
    FL = foot_length(float(p["size"]))
    name = {"ciabatta": "Ciabatte", "infradito": "Infradito", "sandalo": "Sandali"}[p["style"]]
    out = [f"{name} numero {float(p['size']):.0f} (piede lungo circa {f"{FL / 10:.1f}".replace(".", ",")} cm): {len(plates)} piatti.",
           "Piatti: " + "; ".join(f"{i + 1} = " + ", ".join(nm.lower() for nm, _c, _m in pl)
                                  for i, pl in enumerate(plates)) + "."]
    if sel == 0:
        out.append(f"Qui vedi tutti i pezzi. Per stampare scegli «Piatto da stampare» da 1 a {len(plates)}.")
    out += extra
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
             ("sandalo", "Sandalo (due fasce)")]),
    _f("size", "Numero (taglia europea)", "number", 40, min=28, max=48, step=1),
    _choice("fit", "Pianta", "normale", [("normale", "Normale"), ("larga", "Larga")]),
    _choice("tread", "Sotto la suola", "rombi", [("rombi", "Battistrada a rombi"), ("liscio", "Liscio")]),
    _choice("bed", "Piatto della stampante", "25",
            [("18", "18 cm (A1 mini, Prusa Mini)"), ("22", "22 cm (Ender 3, Kobra)"),
             ("25", "25 cm (A1, P1S, X1, MK4)"), ("27", "27 cm (Snapmaker U1)"), ("35", "35 cm")]),
    _f("plate", "Piatto da stampare (0 = vedi tutti)", "number", 0, min=0, max=20, step=1),
]

KINDS = {
    "scarpa": {
        "label": "Ciabatte, infradito e sandali", "group": "Moda e tessuti",
        "desc": "Scarpe aperte in TPU sul tuo numero: suola morbida con battistrada e fasce che si agganciano "
                "sotto, senza cuciture. Se la suola non sta sul piatto si divide da sola in due.",
        "colors": [("Suole", "#2f3a45"), ("Fasce", "#d9734e")],
        "fields": FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"scarpa": build_scarpa})
