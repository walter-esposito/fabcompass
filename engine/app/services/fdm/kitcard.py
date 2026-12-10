"""Kit card da montare (2026-12-08).

Una "kit card" e' una carta stampata in un colpo solo, come lo stampo di un
modellino: i pezzi stanno in una cornice, attaccati ai canali con attacchi
sottili; si staccano con le dita o con un tronchesino e si montano.

Prima fase: modelli piatti pronti (sagome di spessore T che si incastrano a
croce o passano in una fessura), disegnati qui. Per ogni carta:

1. i pezzi si dispongono in file (dal piu' alto), con un canale sotto ogni
   fila e la cornice intorno, il nome del modello in alto;
2. ogni pezzo ha un attacco nel punto piu' basso (e uno in alto se il canale
   e' vicino), alto solo GATE_H dal piatto: si spezza pulito;
3. accanto all'attacco c'e' il numero del pezzo, in rilievo;
4. prima di dare la carta si controlla che sia un pezzo unico e che,
   tolti gli attacchi, ogni pezzo esca intero e staccato (il "giro di prova").

Idee prese da 3d-card di drkostas (MIT, https://github.com/drkostas/3d-card):
attacchi bassi nel piano del telaio, numeri sul telaio, giro di prova.
Codice e modelli originali. Booleane con manifold3d (Apache-2.0).
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import trimesh

from . import fonts3d
from .split import _manifold

Pt = Tuple[float, float]

T = 2.4            # spessore dei pezzi
CLEAR = 0.25       # gioco delle fessure a croce (totale)
PRESS = 0.15       # gioco delle fessure passanti (ali, tenute a pressione)
SLOT_EXTRA = 0.5   # fessure a croce piu' lunghe: tocca la base, non il fondo
FRAME_H = 1.6      # spessore di cornice, canali e cartellini
FRAME_W = 3.0      # larghezza della cornice
RUNNER_W = 1.6     # larghezza dei canali
GATE_W = 1.0       # attacco: largo 1 mm...
GATE_H = 1.0       # ...e alto 1 mm dal piatto
GATE_IN = 0.6      # quanto l'attacco entra nel pezzo
GAP_LOW = 6.5      # tra il canale e il fondo dei pezzi (ci sta il numero)
GAP_HIGH = 2.5     # tra la cima dei pezzi e il canale sopra
PART_GAP = 4.0     # tra due pezzi della stessa fila
TOP_GATE_MAX = 12.0  # attacco in alto solo se il canale e' vicino
TAG_W, TAG_H = 6.0, 4.6
NUM_SIZE = 3.4
EMBOSS = 0.6
TITLE_H = 9.0
TITLE_SIZE = 5.0
MARGIN = 10.0      # dal bordo del piatto


class KitCardError(ValueError):
    pass


@dataclass
class Part:
    """Sagoma piatta: contorno, buchi/fessure da togliere, quante copie."""
    name: str
    outline: List[Pt]
    cuts: List[List[Pt]] = field(default_factory=list)
    circles: List[Tuple[float, float, float]] = field(default_factory=list)  # x, y, r
    copies: int = 1
    cs: object = None      # sagoma gia' pronta (CrossSection), al posto di outline


@dataclass
class Model:
    id: str
    title: str
    desc: str
    parts: List[Part]
    steps: List[str]          # {nome} = numeri del pezzo
    size: Tuple[float, float, float]   # misure montato (mm, a scala 1)


# ------------------------------------------------------------ geometria 2D


def _ccw(pts: List[Pt]) -> List[Pt]:
    a = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        a += x0 * y1 - x1 * y0
    return pts if a > 0 else list(reversed(pts))


def _sc(pts: List[Pt], s: float, dx: float = 0.0, dy: float = 0.0) -> List[Pt]:
    return [(x * s + dx, y * s + dy) for x, y in pts]


def _rect(x0: float, y0: float, x1: float, y1: float) -> List[Pt]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def slot_up(x: float, y_to: float, w: float = T + CLEAR) -> List[Pt]:
    """Fessura che sale dal fondo del pezzo fino a y_to."""
    return _rect(x - w / 2, -1e3, x + w / 2, y_to)


def slot_down(x: float, y_from: float, w: float = T + CLEAR) -> List[Pt]:
    """Fessura che scende dalla cima del pezzo fino a y_from."""
    return _rect(x - w / 2, y_from, x + w / 2, 1e3)


def _section(part: Part):
    mf = _manifold()
    cs = part.cs if part.cs is not None else mf.CrossSection([_ccw(list(part.outline))], mf.FillRule.Positive)
    holes = [mf.CrossSection([_ccw(list(c))], mf.FillRule.Positive) for c in part.cuts]
    for x, y, r in part.circles:
        holes.append(mf.CrossSection.circle(r, 48).translate((x, y)))
    for h in holes:
        cs = cs - h
    return cs


# ------------------------------------------------------------ modelli


def _tree(s: float) -> List[Part]:
    pts = _sc([(-7, 0), (7, 0), (7, 10), (32, 10), (14, 30), (26, 30), (10, 52),
               (20, 52), (0, 80), (-20, 52), (-10, 52), (-26, 30), (-14, 30),
               (-32, 10), (-7, 10)], s)
    mid = 40 * s
    balls = [(-18 * s, 16 * s, 1.6), (18 * s, 16 * s, 1.6), (-12 * s, 36 * s, 1.5),
             (12 * s, 36 * s, 1.5), (0, 62 * s, 1.4)]
    # le due fessure si sovrappongono di SLOT_EXTRA per parte: gli angoli
    # in fondo alle fessure escono arrotondati e il primo strato allargato,
    # e con i fondi a filo l'albero restava sollevato (2026-12-09)
    a = Part("albero A", pts, cuts=[slot_up(0, mid + SLOT_EXTRA)], circles=balls)
    b = Part("albero B", pts, cuts=[slot_down(0, mid - SLOT_EXTRA)],
             circles=[c for c in balls if abs(c[0]) > 3])
    return [a, b]


def _plane(s: float) -> List[Part]:
    body = _sc([(0, 10), (4, 15), (14, 18), (30, 19), (34, 23), (46, 24), (52, 19),
                (88, 17), (98, 19), (104, 34), (112, 34), (110, 17), (112, 12),
                (96, 8), (30, 6), (12, 6), (4, 7)], s)
    root, tail = 26 * s, 12 * s
    w_slot = T + PRESS
    wing_slot = _rect(38 * s, 12 * s - w_slot / 2, 38 * s + root + PRESS, 12 * s + w_slot / 2)
    tail_slot = _rect(90 * s, 13.5 * s - w_slot / 2, 90 * s + tail + PRESS, 13.5 * s + w_slot / 2)
    fus = Part("fusoliera", body, cuts=[wing_slot, tail_slot], circles=[(40 * s, 20.5 * s, 1.3), (45 * s, 21 * s, 1.3)])
    wing = Part("ala", _sc([(-60, 7), (-8, 0), (8, 0), (60, 7), (60, 18), (8, 26), (-8, 26), (-60, 18)], s))
    stab = Part("timone orizzontale", _sc([(-23, 3), (-5, 0), (5, 0), (23, 3), (23, 10), (5, 12), (-5, 12), (-23, 10)], s))
    return [fus, wing, stab]


AXLE_R = T * math.sqrt(2) / 2 + 0.25   # foro tondo: l'asse quadrato gira


def _car(s: float) -> List[Part]:
    body = _sc([(4, 2), (92, 2), (96, 6), (96, 16), (88, 19), (72, 21), (62, 32),
                (34, 32), (26, 22), (8, 20), (2, 16), (2, 6)], s)
    windows = [_sc([(36, 23), (46, 23), (46, 29.5), (38.5, 29.5)], s),
               _sc([(50, 23), (62, 23), (57, 29.5), (50, 29.5)], s)]
    axles = [(20 * s, 9 * s, AXLE_R), (76 * s, 9 * s, AXLE_R)]
    car = Part("carrozzeria", body, cuts=windows, circles=axles)
    r = 10 * s
    sq = T + 0.05
    wheel_pts = [(r * math.cos(a), r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 64, endpoint=False)]
    spokes = [(0.55 * r * math.cos(a), 0.55 * r * math.sin(a), max(0.8, 0.16 * r))
              for a in np.linspace(0, 2 * math.pi, 5, endpoint=False)]
    wheel = Part("ruota", wheel_pts, cuts=[_rect(-sq / 2, -sq / 2, sq / 2, sq / 2)], circles=spokes, copies=4)
    length = T + 2 * (0.8 + T + 1.0)
    axle = Part("asse", _rect(0, 0, length, T), copies=2)
    return [car, wheel, axle]


def _dino(s: float) -> List[Part]:
    body = _sc([(0, 20), (14, 23), (28, 28), (40, 33), (56, 34), (66, 32), (74, 38),
                (80, 52), (84, 64), (88, 70), (96, 72), (102, 70), (100, 66), (92, 64),
                (88, 56), (84, 42), (80, 28), (74, 20), (62, 15), (44, 13), (30, 14),
                (20, 17), (10, 19)], s)
    over = 5 * s     # meta' della sovrapposizione fra corpo e zampe

    def bottom_at(x: float) -> float:
        # fondo del corpo in x (lato di sotto del contorno)
        lows = []
        for (x0, y0), (x1, y1) in zip(body, body[1:] + body[:1]):
            if min(x0, x1) <= x <= max(x0, x1) and x0 != x1:
                lows.append(y0 + (y1 - y0) * (x - x0) / (x1 - x0))
        return min(lows)

    xs = (34 * s, 66 * s)
    dino = Part("corpo", body, cuts=[slot_up(x, bottom_at(x) + over) for x in xs],
                circles=[(97 * s, 69.5 * s, 1.0)])
    legs = _sc([(0, 0), (8, 0), (8, 14), (22, 14), (22, 0), (30, 0), (30, 24), (0, 24)], s)
    leg = Part("zampe", legs, cuts=[slot_down(15 * s, 24 * s - over)], copies=2)
    return [dino, leg]


MODELS: Dict[str, Tuple[str, str, Callable[[float], List[Part]], List[str], Tuple[float, float, float]]] = {
    "albero": ("Albero di Natale", "Due sagome che si incastrano a croce, con le palline.", _tree,
               ["Stacca {albero A} e {albero B}.",
                "Tieni {albero A} con la fessura in basso e {albero B} con la fessura in alto.",
                "Infila {albero B} dall'alto dentro {albero A}, a croce, finché le basi sono pari."],
               (64, 64, 80)),
    "aereo": ("Aereo", "La fusoliera con due fessure: ala e timone ci passano dentro.", _plane,
              ["Stacca tutti i pezzi e togli i residui degli attacchi.",
               "Infila {ala} nella fessura grande di {fusoliera}, finché è al centro.",
               "Infila {timone orizzontale} nella fessura piccola, vicino alla coda."],
              (112, 120, 34)),
    "auto": ("Automobile", "Le ruote girano davvero: gli assi quadrati girano nei fori tondi.", _car,
             ["Stacca tutti i pezzi e togli i residui degli attacchi, soprattutto dagli {asse}.",
              "Spingi un {asse} in una {ruota} finché esce di poco dall'altra parte.",
              "Infila l'asse in un foro di {carrozzeria} e spingi la seconda {ruota} dall'altro lato.",
              "Fai lo stesso con l'altro asse. Le ruote devono girare: se strisciano, allontanale un poco."],
             (96, 12, 33)),
    "dinosauro": ("Dinosauro", "Il corpo a collo lungo e due paia di zampe a incastro.", _dino,
                  ["Stacca {corpo} e le due {zampe}.",
                   "Infila le {zampe} dal basso nelle due fessure di {corpo}, a croce.",
                   "Spingi finché le fessure sono tutte dentro: il dinosauro sta in piedi da solo."],
                  (102, 30, 82)),
}


def models() -> List[dict]:
    return [{"id": k, "title": v[0], "desc": v[1], "size": list(v[4])} for k, v in MODELS.items()]


# ------------------------------------------------------------ carta


@dataclass
class _Placed:
    n: int
    name: str
    cs: object          # CrossSection gia' al suo posto
    box: Tuple[float, float, float, float]


def _inside(polys, x: float, y: float) -> bool:
    """Punto dentro la sagoma (pari/dispari sui contorni, buchi compresi)."""
    hit = False
    for poly in polys:
        n = len(poly)
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                hit = not hit
    return hit


def _gate_spot(cs, cx: float, box: Tuple[float, float, float, float], low: bool
               ) -> Optional[Tuple[float, float]]:
    """Dove attaccare il pezzo al canale (x, y del bordo del pezzo): vicino
    al centro, con l'attacco tutto sul pieno e il suo tratto libero fino al
    canale. Prima andava sul vertice piu' vicino al centro: sull'albero era
    l'angolo della fessura, l'attacco finiva per meta' nella fessura e,
    staccato, lasciava li' uno spunzone che fermava l'altro pezzo un paio di
    millimetri sopra il piano (2026-12-09)."""
    mf = _manifold()
    x0, y0, x1, y1 = box
    r = (T + CLEAR) / 2 + 0.4
    closed = cs.offset(r, mf.JoinType.Round).offset(-r, mf.JoinType.Round)
    polys = [[(float(a), float(b)) for a, b in poly] for poly in cs.to_polygons()]
    shut = [[(float(a), float(b)) for a, b in poly] for poly in closed.to_polygons()]
    half = GATE_W / 2
    sgn = 1.0 if low else -1.0
    start = y0 if low else y1
    grid = np.arange(x0 + half, x1 - half + 1e-9, 0.2)
    for g in sorted(grid, key=lambda v: abs(v - cx)):
        xs = (g - half - 0.05, g, g + half + 0.05)
        edge = None
        for k in range(31):
            yy = start + sgn * (0.05 + 0.1 * k)
            if all(_inside(polys, x, yy) for x in xs):
                edge = yy - sgn * 0.05
                break
        if edge is None:
            continue
        if not all(_inside(polys, x, edge + sgn * d) for x in xs for d in (0.3, GATE_IN - 0.05)):
            continue
        # nel tratto fino al canale niente fessure: punti che la sagoma
        # "chiusa" copre ma il pezzo no (dentro e' giusto che tocchi il pezzo)
        path = list(np.arange(start - sgn * 0.5, edge + sgn * GATE_IN, sgn * 0.1))
        # (con 0,3 mm di margine: lo spunzone staccato non deve sfiorarla)
        wide = (g - half - 0.35, g, g + half + 0.35)
        if any(_inside(shut, x, float(yy)) and not _inside(polys, x, float(yy)) for x in wide for yy in path):
            continue
        return float(g), float(edge)
    return None


def _bounds(cs) -> Tuple[float, float, float, float]:
    b = cs.bounds()
    return float(b[0]), float(b[1]), float(b[2]), float(b[3])


def _verts(cs) -> np.ndarray:
    polys = cs.to_polygons()
    return np.concatenate([np.asarray(p, dtype=float) for p in polys]) if polys else np.zeros((0, 2))


def _text_cs(text: str, cx: float, cy: float, size: float):
    """Testo in rilievo (font pieno) centrato in (cx, cy)."""
    mf = _manifold()
    w = fonts3d.text_width(text, size, "pieno")
    rects = fonts3d.text_rects(text, cx - w / 2, cy + size / 2, size, "pieno")
    if not rects:
        return None
    # un filo piu' grosse: lettere che si toccano solo in un angolo farebbero
    # spigoli non chiusi nell'STL
    return mf.CrossSection.batch_boolean(
        [mf.CrossSection.square((x1 - x0, y1 - y0)).translate((x0, y0)) for x0, y0, x1, y1 in rects],
        mf.OpType.Add).offset(0.03, mf.JoinType.Miter)


def _layout(items, max_w: float, title: str, start: int = 1):
    """File da sinistra a destra (dal pezzo piu' alto), poi la fila sopra.
    -> (pezzi al loro posto, y dei canali, larghezza interna, carta l x p)."""
    items = sorted(items, key=lambda it: -(_bounds(it[1])[3]))
    rows: List[List[Tuple[str, object]]] = [[]]
    used = 0.0
    for name, cs in items:
        w = _bounds(cs)[2]
        if rows[-1] and used + PART_GAP + w > max_w:
            rows.append([])
            used = 0.0
        used += (PART_GAP if rows[-1] else 0.0) + w
        rows[-1].append((name, cs))
    inner_w = max(sum(_bounds(cs)[2] for _, cs in r) + PART_GAP * (len(r) + 1) for r in rows)
    inner_w = max(inner_w, fonts3d.text_width(title.upper(), TITLE_SIZE, "pieno") + 8)
    placed: List[_Placed] = []
    runners_y: List[float] = []       # y del bordo basso di ogni canale
    y = 0.0
    n = start - 1
    for r in rows:
        runners_y.append(y)
        base = y + RUNNER_W + GAP_LOW
        x = PART_GAP
        for name, cs in r:
            n += 1
            moved = cs.translate((x, base))
            placed.append(_Placed(n, name, moved, _bounds(moved)))
            x += _bounds(cs)[2] + PART_GAP
        y = base + max(_bounds(cs)[3] for _, cs in r) + GAP_HIGH
    runners_y.append(y)
    inner_h = y + RUNNER_W
    return placed, runners_y, inner_w, inner_w + 2 * FRAME_W, inner_h + FRAME_W + TITLE_H


def build(model_id: str, scale: float = 1.0, bed: Tuple[float, float] = (180.0, 180.0)) -> Dict[str, object]:
    """La carta del modello: STL, misure, pezzi numerati, istruzioni."""
    if model_id not in MODELS:
        raise KitCardError("Modello sconosciuto: " + ", ".join(MODELS))
    if not 0.6 <= scale <= 2.0:
        raise KitCardError("Dimensione fra 60% e 200%.")
    title, _, make, steps, _ = MODELS[model_id]
    return build_parts(model_id, title, make(scale), steps, bed)


def build_parts(model_id: str, title: str, parts: List[Part], steps: List[str],
                bed: Tuple[float, float] = (180.0, 180.0), max_cards: int = 1) -> Dict[str, object]:
    """Una o piu' carte (max_cards) con questi pezzi: i pezzi si dividono fra
    le carte solo se non stanno su una. I numeri continuano da una carta
    all'altra; le istruzioni usano {nome} come nei modelli pronti."""
    max_w = bed[0] - 2 * MARGIN - 2 * FRAME_W
    sections = [(p, _section(p)) for p in parts]
    for p, cs in sections:
        if cs.area() < 1.0 or len(cs.decompose()) != 1:
            raise KitCardError(f"Il pezzo «{p.name}» si rompe in più parti: scegli una dimensione più grande.")

    def items_for(turn: bool):
        out = []
        for p, cs in sections:
            x0, y0, x1, y1 = _bounds(cs)
            if turn != (x1 - x0 > max_w):
                cs = cs.rotate(90)
                x0, y0, x1, y1 = _bounds(cs)
            out.extend([(p.name, cs.translate((-x0, -y0)))] * p.copies)
        return out

    def fit(items, start):
        """La disposizione migliore di questi pezzi, o None se non stanno."""
        best = None
        for turn in (False, True):
            lay = _layout(items[turn], max_w, title, start)
            ok = lay[3] <= bed[0] - MARGIN and lay[4] <= bed[1] - MARGIN
            if ok and (best is None or lay[3] * lay[4] < best[3] * best[4]):
                best = lay
        return best

    both = {False: items_for(False), True: items_for(True)}
    idx = list(range(len(both[False])))
    groups: List[List[int]] = []

    def fits(ids: List[int]) -> bool:
        return fit({k: [both[k][i] for i in ids] for k in (False, True)}, 1) is not None

    # una carta alla volta: si aggiunge il pezzo piu' grande che ci sta ancora
    left = sorted(idx, key=lambda i: -(_bounds(both[False][i][1])[2] * _bounds(both[False][i][1])[3]))
    while left:
        first = left.pop(0)
        if not fits([first]):
            x0, y0, x1, y1 = _bounds(both[False][first][1])
            raise KitCardError(f"Il pezzo «{both[False][first][0]}» ({x1 - x0:.0f} x {y1 - y0:.0f} mm) non sta "
                               "sul piatto: scegli una dimensione più piccola.")
        group = [first]
        for i in list(left):
            if fits(group + [i]):
                group.append(i)
                left.remove(i)
        groups.append(sorted(group))
    if len(groups) > max_cards:
        raise KitCardError("La carta non sta sul piatto: scegli una dimensione più piccola.")
    cards = []
    placed_all: List[_Placed] = []
    for gi, ids in enumerate(groups):
        start = 1 + sum(len(g) for g in groups[:gi])
        lay = fit({k: [both[k][i] for i in ids] for k in (False, True)}, start)
        name = title if len(groups) == 1 else f"{title} {gi + 1}/{len(groups)}"
        card = _card(lay, name)
        cards.append(card)
        placed_all.extend(card["placed"])

    numbers_by_name: Dict[str, List[int]] = {}
    for p in placed_all:
        numbers_by_name.setdefault(p.name, []).append(p.n)

    def label(name: str) -> str:
        ns = numbers_by_name.get(name, [])
        return f"{name} ({', '.join(map(str, ns))})" if ns else name

    out_steps = []
    for st in steps:
        for name in numbers_by_name:
            st = st.replace("{" + name + "}", label(name))
        out_steps.append(st)
    first = cards[0]
    return {
        "model": model_id,
        "title": title,
        "stl": first["stl"],
        "size": first["size"],
        "cards": [{"stl": c["stl"], "size": c["size"], "parts": [p.n for p in c["placed"]],
                   "objects": c["objects"]} for c in cards],
        "parts": [{"n": p.n, "name": p.name,
                   "size": [round(p.box[2] - p.box[0], 1), round(p.box[3] - p.box[1], 1), T]}
                  for p in placed_all],
        "steps": out_steps,
        "gates": sum(c["gates"] for c in cards),
    }


def _card(lay, title: str) -> Dict[str, object]:
    """Una carta (telaio, attacchi, numeri, pezzi) da una disposizione."""
    mf = _manifold()
    placed, runners_y, inner_w, card_w, card_d = lay
    inner_h = runners_y[-1] + RUNNER_W

    # telaio: cornice + canali (il primo e l'ultimo canale sono la cornice)
    sq = lambda x0, y0, x1, y1: mf.CrossSection.square((x1 - x0, y1 - y0)).translate((x0, y0))  # noqa: E731
    frame = [sq(-FRAME_W, -FRAME_W, inner_w + FRAME_W, card_d - FRAME_W) - sq(0, 0, inner_w, inner_h)]
    frame.append(sq(0, inner_h - RUNNER_W, inner_w, inner_h + TITLE_H))   # banda del nome
    for ry in runners_y[1:-1]:
        frame.append(sq(0, ry, inner_w, ry + RUNNER_W))
    frame.append(sq(0, 0, inner_w, RUNNER_W))
    gates = []
    tags = []
    numbers = []
    for p in placed:
        v = _verts(p.cs)
        x0, y0, x1, y1 = p.box
        row = next(i for i in range(len(runners_y) - 1) if runners_y[i] <= y0 <= runners_y[i + 1])
        low = runners_y[row] + RUNNER_W
        high = runners_y[row + 1]
        cx = (x0 + x1) / 2
        # attacco in basso: il punto piu' basso, il piu' vicino al centro
        lows = v[v[:, 1] <= y0 + 0.3]
        spot = _gate_spot(p.cs, cx, p.box, low=True)
        if spot is not None:
            gx, gy = spot
        else:
            gx, gy = lows[np.argmin(np.abs(lows[:, 0] - cx))]
            gx = float(np.clip(gx, x0 + GATE_W / 2, x1 - GATE_W / 2))
        gates.append(sq(gx - GATE_W / 2, low - 0.2, gx + GATE_W / 2, gy + GATE_IN))
        # secondo attacco: in alto se il canale e' vicino, se no in basso dall'altra parte
        highs = v[v[:, 1] >= y1 - 0.3]
        if high - y1 <= TOP_GATE_MAX:
            spot = _gate_spot(p.cs, cx, p.box, low=False)
            if spot is not None:
                hx, hy = spot
            else:
                hx, hy = highs[np.argmin(np.abs(highs[:, 0] - cx))]
                hx = float(np.clip(hx, x0 + GATE_W / 2, x1 - GATE_W / 2))
            gates.append(sq(hx - GATE_W / 2, hy - GATE_IN, hx + GATE_W / 2, high + 0.2))
        elif x1 - x0 > 20:
            other = v[(np.abs(v[:, 0] - gx) > (x1 - x0) / 3) & (v[:, 1] <= y0 + 8)]
            if len(other):
                ox, oy = other[np.argmin(other[:, 1])]
                ox = float(np.clip(ox, x0 + GATE_W / 2, x1 - GATE_W / 2))
                gates.append(sq(ox - GATE_W / 2, low - 0.2, ox + GATE_W / 2, oy + GATE_IN))
        # cartellino col numero, accanto all'attacco, verso il centro del pezzo
        right = gx + GATE_W / 2 + 0.8 + TAG_W <= x1 + PART_GAP / 2 - 0.5
        tx0 = gx + GATE_W / 2 + 0.8 if right else gx - GATE_W / 2 - 0.8 - TAG_W
        tags.append(sq(tx0, low - 0.2, tx0 + TAG_W, low + TAG_H))
        numbers.append(_text_cs(str(p.n), tx0 + TAG_W / 2, low + TAG_H / 2, NUM_SIZE))

    title_cs = _text_cs(title.upper(), inner_w / 2, inner_h + TITLE_H / 2 - 0.4, TITLE_SIZE)

    def ext(css, h, z0=0.0):
        css = [c for c in css if c is not None]
        if not css:
            return None
        return mf.CrossSection.batch_boolean(css, mf.OpType.Add).extrude(h).translate((0, 0, z0))

    skeleton = ext(frame + tags, FRAME_H)
    raised = ext(numbers + [title_cs], EMBOSS, FRAME_H)
    gate_solid = ext(gates, GATE_H)
    part_solids = [p.cs.extrude(T) for p in placed]
    skeleton = skeleton + raised

    # giro di prova: carta in un pezzo solo; senza attacchi ogni pezzo esce intero
    card = mf.Manifold.batch_boolean([skeleton, gate_solid] + part_solids, mf.OpType.Add)
    pieces = card.decompose()
    if len(pieces) != 1:
        raise KitCardError(f"Carta non valida: {len(pieces)} pezzi staccati invece di uno.")
    loose = mf.Manifold.batch_boolean([skeleton] + part_solids, mf.OpType.Add).decompose()
    want = sorted([s.volume() for s in part_solids] + [skeleton.volume()])
    got = sorted([s.volume() for s in loose])
    if len(got) != len(want) or any(abs(g - w) > 0.5 for g, w in zip(got, want)):
        raise KitCardError("Carta non valida: un pezzo resta attaccato al telaio anche senza attacchi.")
    for p in placed:
        if p.cs.area() < 1.0 or len(p.cs.decompose()) != 1:
            raise KitCardError(f"Il pezzo {p.n} ({p.name}) si rompe in più parti: scegli una dimensione più grande.")

    g = card.to_mesh()
    mesh = trimesh.Trimesh(np.asarray(g.vert_properties)[:, :3], np.asarray(g.tri_verts))
    shift = -mesh.bounds[0]
    mesh.apply_translation(shift)
    buf = io.BytesIO()
    mesh.export(buf, file_type="stl")

    # oggetti separati per i colori per pezzo (2026-12-10): telaio con gli
    # attacchi (tagliati a filo dei pezzi) e un oggetto per ogni pezzo
    def arrays(m):
        g = m.to_mesh()
        v = np.asarray(g.vert_properties)[:, :3].astype(np.float64) + shift
        return v, np.asarray(g.tri_verts).astype(np.int64)

    all_parts = mf.Manifold.batch_boolean(part_solids, mf.OpType.Add)
    frame_solid = skeleton + (gate_solid - all_parts)
    objects = [("Cornice", "", *arrays(frame_solid))]
    objects += [(f"{p.n}. {p.name}", p.name, *arrays(sol)) for p, sol in zip(placed, part_solids)]

    return {"stl": buf.getvalue(), "size": [round(float(v), 1) for v in mesh.extents],
            "placed": placed, "gates": len(gates), "objects": objects}


def color_3mf(card: Dict[str, object], colors: Dict[str, str]) -> bytes:
    """3MF con un colore per gruppo di pezzi (2026-12-10): colors = nome del
    pezzo -> #rrggbb, piu' "Cornice" per telaio e attacchi. Gruppi con lo
    stesso colore usano lo stesso filamento."""
    from . import color_export
    hexes: List[str] = []
    objs = []
    for oname, group, v, f in card["objects"]:
        c = str(colors.get(group or "Cornice") or colors.get("Cornice") or "#f2f2f2").lower()
        if c not in hexes:
            hexes.append(c)
        objs.append((oname, hexes.index(c), v.tolist(), f.tolist()))
    return color_export.write_3mf(objs, dict(enumerate(hexes)), assembly_name="Kit card")


def distinct_colors(card: Dict[str, object], colors: Dict[str, str]) -> int:
    return len({str(colors.get(g or "Cornice") or colors.get("Cornice") or "#f2f2f2").lower()
                for _n, g, _v, _f in card["objects"]})
