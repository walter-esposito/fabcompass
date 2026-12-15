"""Cintura a maglie (2026-12-15, richiesta dell'utente: vestiti, borse,
cinture e scarpe stampati).

Maglie rigide (o morbide in TPU) unite dalle stesse cerniere della borsa
(bag3d): rulli alternati e un pezzo di filamento da 1,75 mm come perno.
Le cerniere si piegano solo verso la faccia in alto di stampa, che diventa
il lato verso il corpo: la cintura si avvolge in vita e resta dritta fuori.

Chiusura: una placca (la fibbia) attaccata alla prima maglia, con un piolo
stampato sul lato verso il corpo; la coda della cintura passa dietro la
placca e il piolo entra in uno dei suoi fori. Si regola scegliendo il foro
e si accorcia togliendo maglie (come un cinturino d'orologio).
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import numpy as np

from . import signs3d as S
from .bag3d import Panel, panel_solid, segments
from .ideas3d import _model
from .parametric3d import _from_mf, _mf
from .signs3d import Canvas, Part, _choice, _Ctx, _f

# per filamento: spessore, raggio dei rulli, gioco, foro del perno
MATERIALS: Dict[str, Dict[str, float]] = {
    "pla": {"t": 2.5, "R": 3.8, "c": 0.4, "hole": 2.2},
    "petg": {"t": 2.5, "R": 3.8, "c": 0.45, "hole": 2.25},
    "tpu": {"t": 2.8, "R": 4.2, "c": 0.5, "hole": 2.3},
}
BEDS = {"18": 180.0, "22": 220.0, "25": 250.0, "27": 270.0, "35": 350.0}
LINK_LEN = 40.0          # lunghezza di una maglia (fra gli assi)
BUCKLE_LEN = 60.0
PEG_D, HOLE_D = 6.0, 6.8
TAIL_HOLES = 6
OVERLAP = 110.0          # la coda passa dietro la fibbia
GAP = 6.0


def belt_k(mat: str, hole: float = 0.0) -> Dict[str, float]:
    k = dict(MATERIALS[mat])
    if hole > 0:
        k["hole"] = hole
    return k


def pieces(p: dict) -> Tuple[List[Tuple[str, int, object]], int, float]:
    """(pezzi [(nome, colore, solido)], numero di maglie, lunghezza)."""
    mf = _mf()
    k = belt_k(p["material"], float(p.get("hole") or 0))
    w = float(p["width"])
    total = float(p["waist"]) * 10 + OVERLAP
    n = max(TAIL_HOLES + 2, int(math.ceil((total - BUCKLE_LEN) / LINK_LEN)))
    two = p["colors"] == "due"
    out = []
    # fibbia: rulli sul bordo destro (verso la prima maglia), piolo vicino al bordo sinistro
    bk = Panel("Fibbia", BUCKLE_LEN, w, 1 if two else 0)
    bk.edges["right"] = segments(w, False)
    buckle = panel_solid(bk, k)
    peg_h = k["t"] + k["t"] + 1.5
    peg = mf.Manifold.cylinder(peg_h - 0.8, PEG_D / 2, PEG_D / 2, 40).translate((16, w / 2, 0))
    tip = mf.Manifold.cylinder(0.8, PEG_D / 2, PEG_D / 2 - 0.6, 40).translate((16, w / 2, peg_h - 0.8))
    out.append(("Fibbia", bk.color, buckle + peg + tip))
    link = Panel("Maglia", LINK_LEN, w)
    link.edges["left"] = segments(w, True)
    link.edges["right"] = segments(w, False)
    plain = panel_solid(link, k)
    tail = Panel("Maglia con foro", LINK_LEN, w)
    tail.edges["left"] = segments(w, True)
    tail.edges["right"] = segments(w, False)
    tail.cut_cs.append(mf.CrossSection.circle(HOLE_D / 2, 40).translate((LINK_LEN / 2, w / 2)))
    holed = panel_solid(tail, k)
    last = Panel("Ultima maglia", LINK_LEN, w)
    last.edges["left"] = segments(w, True)
    last.cut_cs.append(mf.CrossSection.circle(HOLE_D / 2, 40).translate((LINK_LEN / 2, w / 2)))
    end = panel_solid(last, k)
    for i in range(n):
        col = (i % 2) if two else 0
        if i == n - 1:
            out.append((f"Maglia {i + 1} (punta)", col, end))
        elif i >= n - TAIL_HOLES:
            out.append((f"Maglia {i + 1} (con foro)", col, holed))
        else:
            out.append((f"Maglia {i + 1}", col, plain))
    return out, n, BUCKLE_LEN + n * LINK_LEN


def pack(items: List[Tuple[str, int, object]], side: float) -> List[List[Tuple[str, int, object]]]:
    """Divide i pezzi sui piatti (quadrati di lato «side»), nell'ordine e in
    parti uguali: prima conta quanti piatti servono, poi li riempie alla pari."""
    first = _fill(items, side, len(items))
    if len(first) <= 1:
        return first
    per = int(math.ceil(len(items) / len(first)))
    while True:
        plates = _fill(items, side, per)
        if len(plates) == len(first):
            return plates
        per += 1


def _fill(items, side: float, per: int) -> List[List[Tuple[str, int, object]]]:
    plates: List[List[Tuple[str, int, object]]] = []
    cur: List[Tuple[str, int, object]] = []
    x = y = row = 0.0
    for name, col, m in items:
        b = m.bounding_box()
        w, h = b[3] - b[0], b[4] - b[1]
        if w > side or h > side:
            raise ValueError(f"«{name}» è più grande del piatto: scegli un piatto più grande o una cintura più stretta.")
        if x > 0 and x + w > side:
            x, y, row = 0.0, y + row + GAP, 0.0
        if y + h > side or len(cur) >= per:
            plates.append(cur)
            cur, x, y, row = [], 0.0, 0.0, 0.0
        cur.append((name, col, m.translate((x - b[0], y - b[1], -b[2]))))
        x += w + GAP
        row = max(row, h)
    if cur:
        plates.append(cur)
    return plates


def _center(items):
    bb = np.array([m.bounding_box() for _n, _c, m in items])
    cx = (bb[:, 0].min() + bb[:, 3].max()) / 2
    cy = (bb[:, 1].min() + bb[:, 4].max()) / 2
    return [(n, c, m.translate((-cx, -cy, 0))) for n, c, m in items]


def view_of(items, cell: float) -> np.ndarray:
    """Vista dall'alto dei pezzi (centrati), fori compresi."""
    bb = np.array([m.bounding_box() for _n, _c, m in items])
    W = float(bb[:, 3].max() - bb[:, 0].min())
    H = float(bb[:, 4].max() - bb[:, 1].min())
    cv = Canvas(W, H, cell, margin=4.0)

    def area(pg):
        a = np.asarray(pg)
        return float(np.sum(a[:, 0] * np.roll(a[:, 1], -1) - np.roll(a[:, 0], -1) * a[:, 1]))

    view = np.full((cv.ny, cv.nx), -1, np.int8)
    for _n, col, m in items:
        polys = [pg for pg in m.project().to_polygons() if len(pg) >= 3]

        def fn(d, polys=polys):
            for pg in sorted(polys, key=lambda pg: -area(pg)):
                d.polygon([cv.px(x, y) for x, y in pg], fill=255 if area(pg) > 0 else 0)
        view[cv.draw(fn)] = col
    return view


def build_cintura(p: dict, colors: List[str], preview: bool) -> S.Model:
    if p.get("tipo") == "arrotolata":
        return build_arrotolata(p, colors)
    ctx = _Ctx(0)
    if p["what"] == "prova":
        k = belt_k(p["material"], float(p.get("hole") or 0))
        a, b = Panel("Prova A", LINK_LEN, float(p["width"])), Panel("Prova B", LINK_LEN, float(p["width"]))
        a.edges["right"] = segments(float(p["width"]), False)
        b.edges["left"] = segments(float(p["width"]), True)
        items = _center(pack([("Prova A", 0, panel_solid(a, k)), ("Prova B", 0, panel_solid(b, k))], 400)[0])
        ctx.notes += [
            "Prova della cerniera: due maglie da unire con un pezzo di filamento da 1,75 mm.",
            "Infila il perno: deve girare senza forzare e senza ballare. Se entra duro aumenta «Foro del perno» "
            "di 0,1 mm; se balla abbassalo.",
        ]
        parts = [Part(n, c, _from_mf(m)) for n, c, m in items[0:2]]
        return _model(parts, colors, ["Cintura", "Secondo colore"], ctx.notes, view_of(items, 0.2),
                      process_set={"enable_support": "0"}, bridges_only=True, sizes={"piatti": 1.0})
    items, n, length = pieces(p)
    side = BEDS[p["bed"]] - 10
    plates = pack(items, side)
    sel = int(p["plate"])
    if sel > len(plates):
        raise ValueError(f"Questa cintura sta su {len(plates)} piatti: scegli un numero da 1 a {len(plates)} "
                         "(0 = tutti, solo per vederli).")
    if sel == 0:
        shown, x = [], 0.0
        for pl in plates:
            bb = np.array([m.bounding_box() for _n, _c, m in pl])
            shown += [(nm, c, m.translate((x - bb[:, 0].min(), 0, 0))) for nm, c, m in pl]
            x += bb[:, 3].max() - bb[:, 0].min() + 25
        chosen = _center(shown)
    else:
        chosen = _center(plates[sel - 1])
    parts = [Part(nm, c, _from_mf(m)) for nm, c, m in chosen]
    span = max(float(np.ptp([m.bounding_box()[0::3] for _n, _c, m in chosen])), 50.0)
    view = view_of(chosen, max(0.25, span / 1000))
    ctx.notes += _notes(p, n, length, plates, sel)
    return _model(parts, colors, ["Cintura", "Secondo colore"], ctx.notes, view,
                  process_set={"enable_support": "0"}, bridges_only=True,
                  sizes={"piatti": float(len(plates)), "maglie": float(n), "lunghezza_mm": length})


def build_arrotolata(p: dict, colors: List[str]) -> S.Model:
    """Cintura in un pezzo: in piedi, arrotolata a spirale, cerniere stampate già unite."""
    from . import beltroll3d as RB
    two = p["colors"] == "due" and p["what"] == "cintura"
    if p["what"] == "prova":
        items = RB.straight_test(p)
        notes = [
            "Prova della cerniera stampata già unita: tre maglie dritte, meno di un'ora.",
            "Appena finita, senza staccarla, piega le maglie avanti e indietro: devono girare. Se sono "
            "incollate aumenta «Gioco della cerniera» di 0,1 mm; se ballano troppo abbassalo.",
        ]
        n = 3
    else:
        chained, n, length = RB.chain(p)
        side = BEDS[p["bed"]] - 10
        items = RB.fit(chained, side)
        if items is None:
            b = np.array([m.bounding_box() for _n, m in chained])
            big = max(b[:, 3].max() - b[:, 0].min(), b[:, 4].max() - b[:, 1].min())
            raise ValueError(f"Arrotolata, questa cintura è larga circa {big / 10:.0f} cm e non sta sul piatto da "
                             f"{p['bed']} cm: scegli un piatto più grande oppure «Maglie con perni», che si "
                             "stampa a pezzi su più piatti.")
        notes = _roll_notes(p, n, length)
    parts = [Part(nm, (i % 2) if two else 0, _from_mf(m)) for i, (nm, m) in enumerate(items)]
    shown = [(nm, (i % 2) if two else 0, m) for i, (nm, m) in enumerate(items)]
    span = max(float(np.ptp([m.bounding_box()[0::3] for _n, _c, m in shown])), 50.0)
    return _model(parts, colors, ["Cintura", "Secondo colore"], notes, view_of(shown, max(0.2, span / 900)),
                  process_set=dict(RB.PROCESS), bridges_only=True,
                  sizes={"piatti": 1.0, "maglie": float(n)})


def _roll_notes(p, n, length) -> List[str]:
    from . import beltroll3d as RB
    out = [
        f"Cintura per {float(p['waist']):.0f} cm di vita: fibbia e {n} maglie, lunga {length / 10:.0f} cm, "
        "stampata in un pezzo solo, in piedi e arrotolata: esce già unita, niente da montare.",
        "Le cerniere sono stampate una dentro l'altra con un filo d'aria: NON usare supporti (sono già spenti) e "
        "lascia la compensazione del piede d'elefante che metto io (0,15 mm), così il primo strato non le salda.",
        "Appena finita, prima di staccarla, piega ogni cerniera avanti e indietro con decisione: si sbloccano "
        "con un piccolo «clic». Poi srotolala.",
        "Il primo strato deve essere perfetto: fai prima la «Prova della cerniera» (tre maglie, meno di un'ora).",
        f"Chiusura: il piolo della fibbia (verso il corpo) entra in uno dei {RB.TAIL_HOLES} fori in punta, un "
        f"foro ogni {RB.PITCH / 10:.1f} cm".replace(".", ",") + ".",
        "Più forte a trazione delle maglie con perni: le maglie tirano lungo le linee di stampa e ogni perno, "
        "largo 5 mm, è tenuto da tre dischi.",
        "Non si accorcia togliendo maglie: se è troppo lunga ristampala con il giro vita giusto.",
    ]
    if p["material"] == "tpu":
        out.append("TPU: le cerniere stampate unite in TPU sono difficili (il TPU si appiccica); ho messo più gioco. "
                   "Fai prima la prova.")
    elif p["material"] == "pla":
        out.append("PLA: va bene, ma al caldo (auto al sole) si deforma: per l'estate meglio PETG.")
    else:
        out.append("PETG: il più robusto per l'uso di tutti i giorni.")
    return out


def _notes(p, n, length, plates, sel) -> List[str]:
    out = [f"Cintura per {float(p['waist']):.0f} cm di vita: fibbia e {n} maglie, lunga {length / 10:.0f} cm, "
           f"{len(plates)} piatti.",
           "Piatti: " + "; ".join(f"{i + 1} = " + ", ".join(nm.lower() for nm, _c, _m in pl[:1]) +
                                  (f" … {pl[-1][0].lower()}" if len(pl) > 1 else "")
                                  for i, pl in enumerate(plates)) + "."]
    if sel == 0:
        out.append(f"Qui vedi tutti i pezzi. Per stampare scegli «Piatto da stampare» da 1 a {len(plates)}.")
    out += [
        f"Perni: {n} pezzi di filamento da 1,75 mm dritti, lunghi quanto la cintura è larga "
        f"({float(p['width']):.0f} mm). Ferma le punte piegandole o con una goccia di colla.",
        "Monta le maglie in ordine (fibbia, 1, 2, 3…) con il lato liscio, quello che era sul piatto, verso fuori: "
        "le cerniere si piegano solo verso il corpo.",
        f"Chiusura: la punta passa dietro la fibbia e il piolo entra in uno dei {TAIL_HOLES} fori. "
        "Se è troppo lunga togli una maglia prima della punta.",
    ]
    if p["material"] == "tpu":
        out.append("TPU: cintura morbida e silenziosa; i perni restano di filamento rigido (PLA o PETG).")
    elif p["material"] == "pla":
        out.append("PLA: rigida e lucida; al caldo (auto al sole) si deforma: per l'estate meglio PETG.")
    else:
        out.append("PETG: il più robusto per l'uso di tutti i giorni.")
    return out


FIELDS = [
    _choice("tipo", "Come è fatta", "perni",
            [("perni", "Maglie unite con perni di filamento (su più piatti)"),
             ("arrotolata", "Arrotolata, stampata in un pezzo (cerniere già unite)")]),
    _choice("what", "Cosa stampare", "cintura",
            [("cintura", "La cintura"), ("prova", "Prova della cerniera")]),
    _choice("material", "Filamento", "petg", [("petg", "PETG (consigliato)"), ("pla", "PLA"), ("tpu", "TPU (morbido)")]),
    _f("waist", "Giro vita dove la porti (cm)", "number", 90, min=50, max=160, step=1, show_if={"what": ["cintura"]}),
    _choice("width", "Altezza della cintura", "35",
            [("30", "30 mm"), ("35", "35 mm"), ("40", "40 mm")]),
    _choice("colors", "Colori", "uno", [("uno", "Un colore"), ("due", "Maglie alternate in due colori")],
            show_if={"what": ["cintura"]}),
    _choice("bed", "Piatto della stampante", "25",
            [("18", "18 cm (A1 mini, Prusa Mini)"), ("22", "22 cm (Ender 3, Kobra)"),
             ("25", "25 cm (A1, P1S, X1, MK4)"), ("27", "27 cm (Snapmaker U1)"), ("35", "35 cm")],
            show_if={"what": ["cintura"]}),
    _f("plate", "Piatto da stampare (0 = vedi tutti)", "number", 0, min=0, max=50, step=1,
       show_if={"what": ["cintura"], "tipo": ["perni"]}),
    _f("hole", "Foro del perno (mm, 0 = di serie)", "number", 0, min=0, max=3, step=0.05, advanced=True,
       show_if={"tipo": ["perni"]}),
    _f("gap", "Gioco della cerniera (mm, 0 = di serie)", "number", 0, min=0, max=1.2, step=0.05, advanced=True,
       show_if={"tipo": ["arrotolata"]}),
]

KINDS = {
    "cintura": {
        "label": "Cintura a maglie", "group": "Moda e tessuti",
        "desc": "Una cintura di maglie con fibbia a piolo, in PETG, PLA o TPU, anche a due colori: a pezzi uniti "
                "da perni di filamento, oppure arrotolata e stampata in un pezzo solo con le cerniere già unite.",
        "colors": [("Cintura", "#3b3b3b"), ("Secondo colore", "#b08d57")],
        "fields": FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"cintura": build_cintura})
