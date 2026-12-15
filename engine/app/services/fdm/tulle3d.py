"""Stampa sul tulle (2026-12-15, richiesta dell'utente: vestiti stampati,
secondo passo dopo il tessuto a maglie).

Tecnica: la stampante fa i primi due strati (0,4 mm) di tanti pezzetti
staccati, poi si ferma da sola; si stende il tulle teso sul piatto, si
riprende e il resto dei pezzetti si stampa sopra il tulle e si salda agli
strati sotto attraverso i buchi della rete. Il tulle resta chiuso in mezzo
a ogni pezzetto: il foglio si piega fra un pezzetto e l'altro, come le
squame di un costume.

La pausa si mette nel G-code dopo lo slicing con il comando di pausa della
stampante (lo stesso del cambio filamento, color_swaps.insert_pauses):
il generatore la chiede con Model.pauses.
"""

from __future__ import annotations

import math
from typing import List, Tuple

import numpy as np

from . import signs3d as S
from .ideas3d import _model, _view_from
from .signs3d import Canvas, Part, _choice, _Ctx, _f, extrude

Pt = Tuple[float, float]

LAYER = 0.2
BASE = 0.4                                       # due strati sotto il tulle
TOP = {"pla": 0.8, "petg": 0.8, "tpu": 1.2}      # sopra il tulle
SIZES = {"piccoli": 6.0, "medi": 10.0, "grandi": 16.0}
GAPS = {"stretto": 1.0, "medio": 2.0, "largo": 3.5}
TEST_SIDE = 50.0

PROCESS = {"layer_height": "0.2", "initial_layer_print_height": "0.2", "enable_support": "0",
           "brim_type": "no_brim", "skirt_loops": "0", "sparse_infill_density": "100%"}

PAUSE_MESSAGE = "Stendi il tulle teso sul piatto, fissalo e riprendi"


# ------------------------------------------------------------------ forme

def _ngon(n: int, r: float, rot: float = 0.0) -> List[Pt]:
    return [(r * math.cos(rot + 2 * math.pi * i / n), r * math.sin(rot + 2 * math.pi * i / n)) for i in range(n)]


def _star(e: float) -> List[Pt]:
    R, r = e / 2, e / 2 * 0.5
    return [((R if i % 2 == 0 else r) * math.cos(math.pi / 2 + math.pi * i / 5),
             (R if i % 2 == 0 else r) * math.sin(math.pi / 2 + math.pi * i / 5)) for i in range(10)]


def _heart(e: float) -> List[Pt]:
    pts = []
    for i in range(72):
        t = 2 * math.pi * i / 72
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((x, y + 2.5))
    k = e / 34.0
    return [(x * k, y * k) for x, y in pts]


def _scale(e: float) -> List[Pt]:
    """Squama a «U» con la punta in basso: rettangolo sopra, mezzo cerchio sotto."""
    r = e / 2
    pts = [(-r, 0.35 * e), (r, 0.35 * e)]
    for i in range(25):
        a = -math.pi * i / 24
        pts.append((r * math.cos(a), r * math.sin(a)))
    return pts


def _diamond(e: float) -> List[Pt]:
    return [(0, e / 2 * 1.3), (e / 2, 0), (0, -e / 2 * 1.3), (-e / 2, 0)]


# passo dei pezzetti in x e in y, righe sfalsate di mezzo passo (gli esagoni
# hanno il loro reticolo a nido d'ape, in centers)
PATTERNS = {
    "squame": lambda e, g: (e + g, 0.85 * e + g, True),
    "pois": lambda e, g: (e + g, (e + g) * math.sqrt(3) / 2, True),
    "stelle": lambda e, g: (e + g, e + g, True),
    "cuori": lambda e, g: (e + g, 0.95 * e + g, True),
    "fiori": lambda e, g: (e + g, (e + g) * math.sqrt(3) / 2, True),
    "rombi": lambda e, g: (e + g, 1.3 * e + g, True),
}


def _element(pattern: str, e: float, x: float, y: float) -> Tuple[List[List[Pt]], List[Tuple[float, float, float]]]:
    """(poligoni, cerchi) di un pezzetto centrato in (x, y)."""
    def mv(pts):
        return [(x + a, y + b) for a, b in pts]
    if pattern == "pois":
        return [], [(x, y, e / 2)]
    if pattern == "fiori":
        r = e * 0.22
        return [], [(x, y, r)] + [(x + (e / 2 - r) * math.cos(math.pi / 2 + 2 * math.pi * i / 5),
                                   y + (e / 2 - r) * math.sin(math.pi / 2 + 2 * math.pi * i / 5), r)
                                  for i in range(5)]
    shape = {"esagoni": lambda: _ngon(6, e / 2),
             "stelle": lambda: _star(e),
             "cuori": lambda: _heart(e),
             "squame": lambda: [(a, b - 0.075 * e) for a, b in _scale(e)],
             "rombi": lambda: _diamond(e)}[pattern]()
    return [mv(shape)], []


def _half_extent(pattern: str, e: float) -> Tuple[float, float]:
    if pattern == "rombi":
        return e / 2, e / 2 * 1.3
    if pattern == "squame":
        return e / 2, 0.425 * e
    return e / 2, e / 2


def centers(pattern: str, shape: str, W: float, H: float, e: float, g: float) -> List[Pt]:
    """Centri dei pezzetti che stanno tutti dentro la forma."""
    hx, hy = _half_extent(pattern, e)
    if pattern == "esagoni":
        R = e / 2 + g / math.sqrt(3)              # spazio g fra i lati
        dx, dy = 1.5 * R, math.sqrt(3) * R
        cols, rows = int(W / dx) + 2, int(H / dy) + 2
        cand = [(i * dx, j * dy + (dy / 2 if i % 2 else 0.0))
                for i in range(-cols, cols + 1) for j in range(-rows, rows + 1)]
        hy = e / 2 * math.sqrt(3) / 2
    else:
        dx, dy, offset = PATTERNS[pattern](e, g)
        cols, rows = int(W / dx) + 2, int(H / dy) + 2
        cand = [(i * dx + (dx / 2 if (offset and j % 2) else 0.0), j * dy)
                for j in range(-rows, rows + 1) for i in range(-cols, cols + 1)]
    out = []
    for x, y in cand:
        if shape == "cerchio":
            if math.hypot(x, y) + max(hx, hy) > min(W, H) / 2 + 1e-6:
                continue
        elif abs(x) + hx > W / 2 + 1e-6 or abs(y) + hy > H / 2 + 1e-6:
            continue
        out.append((x, y))
    # centra il disegno nell'area
    if out:
        mx = (min(p[0] for p in out) + max(p[0] for p in out)) / 2
        my = (min(p[1] for p in out) + max(p[1] for p in out)) / 2
        if shape != "cerchio":
            out = [(x - mx, y - my) for x, y in out]
    return out


def top_height(material: str, extra: float) -> float:
    return round(TOP[material] + (extra if extra > 0 else 0.0), 2)


def layout(p: dict) -> Tuple[Canvas, "np.ndarray", List[Pt]]:
    """(tela, maschera dei pezzetti vista dall'alto, centri)."""
    pattern = p["pattern"]
    test = p["what"] == "prova"
    W, H = (TEST_SIDE, TEST_SIDE) if test else (float(p["width"]), float(p["height"]))
    shape = "rettangolo" if test else p["shape"]
    e = SIZES[p["size"]]
    g = GAPS[p["gap"]]
    cs = centers(pattern, shape, W, H, e, g)
    if not cs:
        raise ValueError("L'area è troppo piccola per questi pezzetti: allargala o scegli pezzetti piccoli.")
    if len(cs) > 3000:
        raise ValueError("Troppi pezzetti (più di 3000): riduci l'area o scegli pezzetti più grandi.")
    cv = Canvas(W, H, max(0.1, max(W, H) / 1500), margin=4.0)
    polys: List[List[Pt]] = []
    circles: List[Tuple[float, float, float]] = []
    for x, y in cs:
        pp, cc = _element(pattern, e, x, y)
        polys += pp
        circles += cc
    mask = cv.blank()
    if polys:
        mask |= cv.polygons(polys)
    if circles:
        mask |= cv.circles(circles)
    return cv, mask, cs


def build_tulle(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    mat = p["material"]
    test = p["what"] == "prova"
    cv, mask, cs = layout(p)
    top = top_height(mat, float(p.get("thick") or 0))
    z_top = round(BASE + top, 2)
    parts = [Part("Sotto il tulle", 0, extrude(mask, 0.0, BASE, cv)),
             Part("Sopra il tulle", 0, extrude(mask, BASE, z_top, cv))]
    view = _view_from(cv, [(0, mask)])
    ctx.notes += _notes(mat, len(cs), z_top, test)
    m = _model(parts, colors, ["Pezzetti"], ctx.notes, view, process_set=dict(PROCESS),
               sizes={"pezzetti": float(len(cs)), "pausa_mm": BASE, "spessore_mm": z_top})
    m.pauses = [{"z": BASE, "message": PAUSE_MESSAGE}]
    return m


def _material_note(mat: str) -> str:
    if mat == "tpu":
        return ("TPU: i pezzetti restano morbidi e il tulle si piega anche sopra di loro. Stampa lento "
                "(20-30 mm/s) e con poca retrazione.")
    if mat == "petg":
        return "PETG: tiene bene il tulle e regge il calore più del PLA; asciuga il filamento prima."
    return "PLA: il più facile; i pezzetti sono rigidi, il tulle si piega solo negli spazi fra loro."


def _notes(mat: str, n: int, z_top: float, test: bool) -> List[str]:
    out = []
    if test:
        out.append("Prova piccola (5 × 5 cm): serve a vedere se il tulle resta preso prima di stampare un pezzo grande.")
    out += [
        f"{n} pezzetti alti {z_top:.1f} mm. ".replace(".", ",", 1) +
        "La stampa si ferma da sola dopo i primi due strati (a 0,4 mm).",
        "Prima di iniziare: taglia il tulle 4-5 cm più grande del disegno. Il tulle sintetico (nylon o poliestere) "
        "va bene, quello a maglia fine tiene di più.",
        "Alla pausa: stendi il tulle sopra i pezzetti, tirato ma non deformato, e fissalo fuori dal disegno con "
        "nastro di carta o mollette sul bordo del piatto. Niente nastro dove passa l'ugello. Poi riprendi "
        "dallo schermo della stampante.",
        "Alla pausa puoi anche cambiare filamento: la parte sopra il tulle verrà dell'altro colore.",
        "Se l'ugello trascina il tulle, tiralo di più e attiva l'alzata in Z (z-hop) nel profilo della stampante.",
        "Alla fine stacca tutto insieme, piano, partendo da un angolo. Per vedere se tiene, tira il tulle di "
        "lato vicino a un pezzetto: non deve sfilarsi.",
        _material_note(mat),
        "Lava a mano in acqua tiepida. Il tulle sintetico non si stira: il ferro lo scioglie.",
    ]
    return out


TULLE_FIELDS = [
    _choice("what", "Cosa stampare", "tulle",
            [("tulle", "Il disegno sul tulle"), ("prova", "Prova piccola (5 × 5 cm)")]),
    _choice("pattern", "Disegno", "squame",
            [("squame", "Squame (drago, sirena)"), ("esagoni", "Esagoni (nido d'ape, armatura)"),
             ("pois", "Pois"), ("stelle", "Stelle"), ("cuori", "Cuori"), ("fiori", "Fiori"),
             ("rombi", "Rombi")]),
    _choice("material", "Filamento", "pla", [("pla", "PLA"), ("petg", "PETG"), ("tpu", "TPU (morbido)")]),
    _choice("shape", "Forma dell'area", "rettangolo", [("rettangolo", "Rettangolo"), ("cerchio", "Cerchio")],
            show_if={"what": ["tulle"]}),
    _f("width", "Larghezza (mm)", "number", 150, min=30, max=350, step=5, show_if={"what": ["tulle"]}),
    _f("height", "Altezza (mm)", "number", 150, min=30, max=350, step=5, show_if={"what": ["tulle"]}),
    _choice("size", "Pezzetti", "medi", [("piccoli", "Piccoli (6 mm)"), ("medi", "Medi (10 mm)"),
                                         ("grandi", "Grandi (16 mm)")]),
    _choice("gap", "Spazio fra i pezzetti", "medio",
            [("stretto", "Stretto (1 mm, più rigido)"), ("medio", "Medio (2 mm)"),
             ("largo", "Largo (3,5 mm, più morbido)")]),
    _f("thick", "Spessore in più sopra il tulle (mm)", "number", 0, min=0, max=3, step=0.2, advanced=True),
]

KINDS = {
    "tulle": {
        "label": "Stampa sul tulle", "group": "Moda e tessuti",
        "desc": "Pezzetti stampati attraverso il tulle: la stampa si ferma da sola, stendi il tulle e riprendi. "
                "Esce un tessuto morbido con squame, esagoni, stelle o fiori, per costumi, gonne e borse. "
                "Anche in TPU.",
        "colors": [("Pezzetti", "#7fb8a8")],
        "fields": TULLE_FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"tulle": build_tulle})
