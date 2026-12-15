"""Tenda antimosche a piastrine (2026-12-15, richiesta dell'utente: «quella
degli anni '80/'90 a rombi doppi da infilare una dentro l'altra»).

Disegno nostro dello stesso genere (non la copia di un prodotto): ogni
piastrina è una lastrina piatta a due rombi con i trafori a rombetti; in basso
ha un collo con una testa a «T», in alto un foro a «T» aperto verso il bordo.
La testa della piastrina sopra sta DENTRO il foro di quella sotto, sullo stesso
piano: la fila appesa tira e la testa si appoggia sulle due spalle sopra il
foro, quindi non si sfila.

Si stampa piatta e GIÀ UNITA: le teste nascono dentro i fori con un po' d'aria
intorno (print-in-place su un solo piano, niente sbalzi). Per unire o staccare
due spezzoni a mano: si gira una piastrina di 90° (di taglio), la testa passa
nel foro, poi si raddrizza.
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import numpy as np

from . import signs3d as S
from .belt3d import BEDS, view_of
from .ideas3d import _model
from .parametric3d import _from_mf, _mf
from .signs3d import Part, _choice, _Ctx, _f

# per filamento: spessore e gioco (nel piano) fra testa e foro
MATERIALS: Dict[str, Dict[str, float]] = {
    "petg": {"T": 1.6, "c": 0.5},
    "pla": {"T": 1.6, "c": 0.45},
    "tpu": {"T": 1.8, "c": 0.6},
}
LB = 52.0                # lunghezza del corpo (due rombi)
WIDE = 24.0              # larghezza massima
HW, HH, NECK = 12.0, 3.5, 4.0     # testa a T: larga, alta; collo
SHOULDER = 3.2           # plastica sopra il foro (regge il peso della fila)
GAPV = 2.0               # aria fra il fondo di una piastrina e la cima della successiva
PITCH = LB + GAPV
STRAND = 25.0            # distanza fra due file
ROW_GAP = 2.5
HANGER_LEN = 16.0
HANGER_DX, HANGER_DY = 25.0, 44.0     # passo degli attacchi sul piatto
PROCESS = {"enable_support": "0", "brim_type": "no_brim", "layer_height": "0.2",
           "initial_layer_print_height": "0.2", "elefant_foot_compensation": "0.1",
           "wall_loops": "2", "top_shell_layers": "3", "bottom_shell_layers": "3"}

# contorno a due rombi (metà destra, dall'alto in basso; y=0 è il bordo in alto)
_BODY = [(10.0, 0.0), (12.0, -13.0), (5.0, -26.0), (12.0, -39.0), (4.0, -LB)]


def _cs(points):
    return _mf().CrossSection([points])


def body_cs():
    right = _BODY
    left = [(-x, y) for x, y in reversed(right)]
    return _cs(list(reversed(right + left)))      # antiorario


def _rhombus(cx, cy, d):
    return _cs([(cx, cy + d / 2), (cx - d / 2, cy), (cx, cy - d / 2), (cx + d / 2, cy)])


def decor_cs(style: str):
    mf = _mf()
    holes = []
    if style == "rombi":
        for cy in (-15.5, -39.0):
            for dx, dy in ((0, 2.7), (0, -2.7), (2.7, 0), (-2.7, 0)):
                holes.append(_rhombus(dx, cy + dy, 3.6))
        holes += [_rhombus(0, -26.0, 3.0)]
    elif style == "righe":
        for cy in (-15.5, -39.0):
            for dy in (-3.0, 0.0, 3.0):
                holes.append(mf.CrossSection.square((9.0, 1.4), True).translate((0, cy + dy)))
    return mf.CrossSection.batch_boolean(holes, mf.OpType.Add) if holes else None


def slot_cs(c: float):
    """Foro a T in alto: canale aperto per il collo + foro per la testa."""
    mf = _mf()
    hole_h = HH + 2 * c
    chan = mf.CrossSection.square((NECK + 2 * c, SHOULDER + 2)).translate((-(NECK + 2 * c) / 2, -SHOULDER - 0.5))
    hole = mf.CrossSection.square((HW + 2 * c, hole_h)).translate((-(HW + 2 * c) / 2, -SHOULDER - hole_h))
    return (chan + hole)


def hook_cs(bottom_y: float, c: float):
    """Collo e testa a T sotto un pezzo che finisce a «bottom_y»: la testa
    cade al centro del foro del pezzo dopo (cima a bottom_y - GAPV)."""
    mf = _mf()
    top_next = bottom_y - GAPV
    head_top = top_next - SHOULDER - c
    neck = mf.CrossSection.square((NECK, bottom_y + 0.5 - head_top + 0.5)).translate((-NECK / 2, head_top - 0.5))
    head = mf.CrossSection.square((HW - 1.0, HH - 1.0)).translate((-(HW - 1.0) / 2, head_top - HH + 0.5))
    head = head.offset(0.5, mf.JoinType.Round, circular_segments=12)
    return neck + head


def plate_cs(style: str, c: float):
    cs = body_cs() - slot_cs(c)
    d = decor_cs(style)
    if d is not None:
        cs = cs - d
    return cs + hook_cs(-LB, c)


def hanger_cs(kind: str, c: float):
    """Attacco in cima alla fila: foro per una vite o anello per un bastone."""
    mf = _mf()
    if kind == "bastone":
        ring = mf.CrossSection.circle(11.0, 64).translate((0, 4.0)) - mf.CrossSection.circle(7.0, 64).translate((0, 4.0))
        base = mf.CrossSection.square((18.0, HANGER_LEN - 4)).translate((-9.0, -HANGER_LEN))
        cs = (ring + base) - mf.CrossSection.circle(7.0, 64).translate((0, 4.0))   # il bastone ci passa dentro
    else:
        cs = mf.CrossSection.square((20.0, HANGER_LEN)).translate((-10.0, -HANGER_LEN))
        cs = cs.offset(-1.5, mf.JoinType.Round).offset(1.5, mf.JoinType.Round)
        cs = cs - mf.CrossSection.circle(2.3, 32).translate((0, -7.0))
    return cs + hook_cs(-HANGER_LEN, c)


def chain(cs_list, T: float):
    """Pezzi in fila verso il basso, a passo fisso (l'attacco è più corto)."""
    out, y = [], 0.0
    for name, cs, length in cs_list:
        out.append((name, cs.extrude(T).translate((0, y, 0))))
        y -= length + GAPV
    return out


def _row(n: int, style: str, k: Dict[str, float]):
    cs = plate_cs(style, k["c"])
    return chain([(f"Piastrina {i + 1}", cs, LB) for i in range(n)], k["T"])


def plan(p: dict) -> Dict[str, float]:
    strands = max(1, int(math.ceil(float(p["door_w"]) * 10 / STRAND)))
    per = max(1, int(math.ceil((float(p["door_h"]) * 10 - HANGER_LEN - GAPV) / PITCH)))
    side = BEDS[p["bed"]] - 10
    k_row = max(1, int((side - 12) // PITCH))
    rows = max(1, int((side + ROW_GAP) // (WIDE + ROW_GAP)))
    total = strands * per
    per_bed = k_row * rows
    hangers_bed = max(1, int((side + ROW_GAP) // HANGER_DX)) * max(1, int(side // HANGER_DY))
    return {"strands": strands, "per": per, "k": k_row, "rows": rows, "total": total,
            "per_bed": per_bed, "beds": int(math.ceil(total / per_bed)),
            "hangers_bed": hangers_bed, "hanger_beds": int(math.ceil(strands / hangers_bed))}


def _rotate_rows(rows_items, side: float):
    """Ogni fila in orizzontale (verso il basso → +x), una sotto l'altra."""
    out = []
    for r, items in enumerate(rows_items):
        for name, col, m in items:
            out.append((name, col, m.rotate((0, 0, 90)).translate((0, -r * (WIDE + ROW_GAP), 0))))
    return out


def build_tenda(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    k = dict(MATERIALS[p["material"]])
    if float(p.get("gap") or 0) > 0:
        k["c"] = float(p["gap"])
    pl = plan(p)
    side = BEDS[p["bed"]] - 10
    what = p["what"]
    if what == "prova":
        items = chain([("Attacco", hanger_cs(p["hanger"], k["c"]), HANGER_LEN)] +
                      [(f"Piastrina {i + 1}", plate_cs(p["decor"], k["c"]), LB) for i in range(2)], k["T"])
        laid = [(n, (i % 2) if p["colors"] == "alterne" else 0, m.rotate((0, 0, 90))) for i, (n, m) in enumerate(items)]
        notes = [
            "Prova: un attacco e due piastrine stampati già uniti. Staccali dal piatto e prova a piegarli: "
            "devono muoversi liberi. Se sono incollati aumenta «Gioco della testa» di 0,1 mm.",
            "Prova anche a staccarne una: girala di taglio (90°) e la testa esce dal foro; per rimetterla fai "
            "il contrario.",
        ]
    elif what == "attacchi":
        n = min(pl["strands"], pl["hangers_bed"])
        cols = max(1, int((side + ROW_GAP) // HANGER_DX))
        laid = []
        for i in range(n):
            m = chain([("Attacco", hanger_cs(p["hanger"], k["c"]), HANGER_LEN)], k["T"])[0][1]
            laid.append((f"Attacco {i + 1}", 0, m.translate(((i % cols) * HANGER_DX, -(i // cols) * HANGER_DY, 0))))
        notes = [f"Attacchi: ne servono {pl['strands']}, uno per fila; su questo piatto ce ne sono {n}: "
                 + (f"stampalo {pl['hanger_beds']} volte." if pl["hanger_beds"] > 1 else "basta questo piatto.")]
    else:
        rows = []
        for r in range(pl["rows"]):
            col = (r % 2) if p["colors"] == "file" else 0
            rows.append([(f"Fila {r + 1} – {n}", (i % 2) if p["colors"] == "alterne" else col, m)
                         for i, (n, m) in enumerate(_row(pl["k"], p["decor"], k))])
        laid = _rotate_rows(rows, side)
        notes = _notes(p, pl)
    bb = np.array([m.bounding_box() for _n, _c, m in laid])
    cx, cy = (bb[:, 0].min() + bb[:, 3].max()) / 2, (bb[:, 1].min() + bb[:, 4].max()) / 2
    laid = [(n, c, m.translate((-cx, -cy, 0))) for n, c, m in laid]
    w, d = bb[:, 3].max() - bb[:, 0].min(), bb[:, 4].max() - bb[:, 1].min()
    if max(w, d) > side + 0.5:
        raise ValueError("Non sta sul piatto scelto: scegli il piatto della tua stampante.")
    parts = [Part(n, c, _from_mf(m)) for n, c, m in laid]
    view = view_of(laid, max(0.2, max(w, d) / 900))
    two = p["colors"] in ("file", "alterne")
    return _model(parts, colors, ["Piastrine", "Secondo colore"] if two else ["Piastrine"], notes, view,
                  process_set=dict(PROCESS), bridges_only=True,
                  sizes={"file": float(pl["strands"]), "piastrine": float(pl["total"]),
                         "piatti": float(pl["beds"])})


def _notes(p, pl) -> List[str]:
    grams = pl["total"] * 1.8 * MATERIALS[p["material"]]["T"] / 1.6
    out = [
        f"Porta {float(p['door_w']):.0f} × {float(p['door_h']):.0f} cm: {pl['strands']} file da {pl['per']} "
        f"piastrine, {pl['total']} piastrine in tutto (circa {grams / 1000:.1f} kg di filamento).".replace(".0 kg", " kg"),
        f"Su questo piatto: {pl['rows']} spezzoni da {pl['k']} piastrine già unite ({pl['per_bed']} piastrine). " +
        (f"Stampalo {pl['beds']} volte." if pl["beds"] > 1 else "Basta questo piatto."),
        "Le piastrine escono già unite: staccale dal piatto e piegale per sbloccarle.",
        "Per allungare una fila unisci gli spezzoni a mano: gira l'ultima piastrina di taglio (90°), infila la "
        "testa nel foro a T della prima dello spezzone dopo e raddrizzala. Per staccarle fai il contrario.",
        "In cima a ogni fila va un «Attacco» (scegli «Attacchi» in «Cosa stampare»).",
        "È un lavoro lungo: comincia da una finestra piccola o da qualche fila e allarga col tempo.",
    ]
    if p["material"] == "pla":
        out.append("PLA: al sole diretto di una porta d'estate si deforma: meglio PETG.")
    elif p["material"] == "tpu":
        out.append("TPU: piastrine morbide e silenziose, ma pesano di più e si stampano lente.")
    else:
        out.append("PETG: regge il sole e gli urti: il più adatto a una porta.")
    return out


FIELDS = [
    _choice("what", "Cosa stampare", "piatto",
            [("piatto", "Un piatto di piastrine (già unite)"), ("attacchi", "Attacchi per la cima delle file"),
             ("prova", "Prova: attacco e due piastrine")]),
    _choice("material", "Filamento", "petg", [("petg", "PETG (consigliato)"), ("pla", "PLA"), ("tpu", "TPU (morbido)")]),
    _f("door_w", "Larghezza della porta (cm)", "number", 90, min=20, max=250, step=1),
    _f("door_h", "Altezza della porta (cm)", "number", 220, min=30, max=300, step=1),
    _choice("decor", "Trafori", "rombi", [("rombi", "Rombetti"), ("righe", "Righe"), ("pieno", "Pieno")],
            show_if={"what": ["piatto", "prova"]}),
    _choice("colors", "Colori", "uno",
            [("uno", "Un colore"), ("file", "File alternate in due colori"),
             ("alterne", "Piastrine alternate in due colori")], show_if={"what": ["piatto", "prova"]}),
    _choice("hanger", "Attacco in cima", "vite",
            [("vite", "Con foro per una vite (su un listello)"), ("bastone", "Ad anello per un bastone fino a 14 mm")],
            show_if={"what": ["attacchi", "prova"]}),
    _choice("bed", "Piatto della stampante", "25",
            [("18", "18 cm (A1 mini, Prusa Mini)"), ("22", "22 cm (Ender 3, Kobra)"),
             ("25", "25 cm (A1, P1S, X1, MK4)"), ("27", "27 cm (Snapmaker U1)"), ("35", "35 cm")]),
    _f("gap", "Gioco della testa (mm, 0 = di serie)", "number", 0, min=0, max=1.2, step=0.05, advanced=True),
]

KINDS = {
    "tenda": {
        "label": "Tenda antimosche a piastrine", "group": "Casa e ufficio",
        "desc": "La tenda per la porta fatta di piastrine a due rombi agganciate una sotto l'altra: si stampano "
                "piatte e già unite, con trafori e uno o due colori, sulla misura della tua porta.",
        "colors": [("Piastrine", "#4a7fc1"), ("Secondo colore", "#f2f2f2")],
        "fields": FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"tenda": build_tenda})
