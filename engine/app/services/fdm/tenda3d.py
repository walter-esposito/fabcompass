"""Tenda antimosche a piastrine (2026-12-15; rifatta il 2026-12-17 sulla
richiesta dell'utente: «i pezzi veri sono uno solo piegato in due e infilato»).

Disegno nostro dello stesso genere (non la copia di un prodotto): ogni
piastrina è UNA striscia stampata piatta, due metà uguali unite in mezzo da una
cerniera sottile. Per montarla si infila la striscia nella fessura in fondo
alla piastrina di sopra, la si piega in due sulla cerniera e le due metà si
chiudono una sull'altra con due perni a scatto. La cerniera abbraccia la
traversina sotto la fessura: la fila diventa una catenella, ogni anello dentro
quello di sopra, come le tende vere.

Coordinate della striscia: cerniera al centro (s = 0), metà «A» verso +y con i
perni, metà «B» verso -y con i fori dei perni. Piegando A su B (giro attorno
all'asse x) il punto (x, s) va su (x, -s): perni, fessure e trafori sono
specchiati e combaciano.
"""

from __future__ import annotations

import math
from typing import Dict, List

import numpy as np

from . import signs3d as S
from .belt3d import BEDS, view_of
from .ideas3d import _model
from .parametric3d import _from_mf, _mf
from .signs3d import Part, _choice, _Ctx, _f

# per filamento: spessore della striscia, della cerniera, densità (g/cm³)
MATERIALS: Dict[str, Dict[str, float]] = {
    "petg": {"T": 1.2, "H": 0.6, "rho": 1.27},
    "pla": {"T": 1.2, "H": 0.6, "rho": 1.24},
    "tpu": {"T": 1.4, "H": 0.8, "rho": 1.21},
}
HL = 9.0                 # lunghezza della cerniera (abbraccia la traversina della piastrina sopra)
HWID = 8.0               # larghezza della cerniera
HALF = 41.0              # dal centro della cerniera alla punta di una metà
WIDE = 27.0              # larghezza massima
SLOT_W, SLOT_S = 10.5, (33.5, 37.5)   # fessura per la piastrina sotto (traversina da 37,5 a 41)
PEGS = [(-6.0, 26.0), (6.0, 26.0)]    # perni sulla metà A, fori sulla metà B
PEG_R, HEAD_R, HEAD_TOP_R, HEAD_H, SPLIT = 2.0, 2.55, 1.8, 1.4, 1.2
HOLE_W, HOLE_L = 4.4, 5.4             # foro del perno, allungato per perdonare la piega
PITCH = 37.0             # di quanto scende ogni piastrina nella fila appesa
STRAND = 28.0            # distanza fra due file
GAP = 3.0                # aria fra le strisce sul piatto
HANGER_LEN = 20.0
HANGER_DX, HANGER_DY = 25.0, 46.0     # passo degli attacchi sul piatto
PROCESS = {"enable_support": "0", "brim_type": "no_brim", "layer_height": "0.2",
           "initial_layer_print_height": "0.2", "elefant_foot_compensation": "0.1",
           "wall_loops": "2", "top_shell_layers": "3", "bottom_shell_layers": "3"}

# contorno di metà A (lato destro, dalla cerniera alla punta): (x, s)
_HALF = [(HWID / 2, HL / 2), (HWID / 2, HL / 2 + 2.0), (13.5, 13.0), (10.5, 22.0), (13.5, 30.0),
         (9.0, 39.0), (6.0, HALF)]


def _cs(points):
    return _mf().CrossSection([points])


def _mirror(cs):
    return cs.mirror((0, 1))


def _rhombus(cx, cy, d):
    return _cs([(cx, cy + d / 2), (cx - d / 2, cy), (cx, cy - d / 2), (cx + d / 2, cy)])


def half_cs():
    right = _HALF
    left = [(-x, s) for x, s in reversed(right)]
    pts = right + left
    return _cs(list(reversed(pts)) if _area(pts) < 0 else pts)


def _area(pts):
    a = np.asarray(pts)
    return float(np.sum(a[:, 0] * np.roll(a[:, 1], -1) - np.roll(a[:, 0], -1) * a[:, 1]))


def decor_cs(style: str):
    mf = _mf()
    holes = []
    if style == "rombi":
        holes += [_rhombus(0, 14.5, 3.4), _rhombus(-4.2, 18.0, 3.4), _rhombus(4.2, 18.0, 3.4),
                  _rhombus(0, 21.5, 3.4), _rhombus(0, 26.0, 3.0)]
    elif style == "righe":
        for s in (14.5, 18.0, 21.5):
            holes.append(mf.CrossSection.square((9.0, 1.4), True).translate((0, s)))
    return mf.CrossSection.batch_boolean(holes, mf.OpType.Add) if holes else None


def slot_cs():
    lo, hi = SLOT_S
    return _mf().CrossSection.square((SLOT_W, hi - lo)).translate((-SLOT_W / 2, lo))


def strip_cs(style: str):
    """Le due metà piatte, senza cerniera (A in alto, B specchiata in basso)."""
    mf = _mf()
    a = half_cs() - slot_cs()
    d = decor_cs(style)
    if d is not None:
        a = a - d
    b = _mirror(a)
    holes = []
    for x, s in PEGS:
        r = HOLE_W / 2
        ob = mf.CrossSection.circle(r, 32).translate((x, -s - (HOLE_L - HOLE_W) / 2)) + \
            mf.CrossSection.circle(r, 32).translate((x, -s + (HOLE_L - HOLE_W) / 2)) + \
            mf.CrossSection.square((HOLE_W, HOLE_L - HOLE_W), True).translate((x, -s))
        holes.append(ob)
    b = b - mf.CrossSection.batch_boolean(holes, mf.OpType.Add)
    return a, b


def hinge_cs():
    return _mf().CrossSection.square((HWID, HL + 1.0), True)


def peg(x: float, s: float, T: float):
    """Perno a scatto: gambo che attraversa la metà B, testa a cono spaccata."""
    mf = _mf()
    shaft_h = T + 0.2
    shaft = mf.Manifold.cylinder(shaft_h + 0.01, PEG_R, PEG_R, 32)
    head = mf.Manifold.cylinder(HEAD_H, HEAD_R, HEAD_TOP_R, 32).translate((0, 0, shaft_h))
    p = shaft + head
    cut = mf.Manifold.cube((SPLIT, 2 * HEAD_R + 1, shaft_h + HEAD_H)).translate(
        (-SPLIT / 2, -HEAD_R - 0.5, 0.4))
    return (p - cut).translate((x, s, T))


def strip(style: str, k: Dict[str, float]):
    """Una piastrina stampabile: metà spesse T, cerniera sottile H, perni su A."""
    a, b = strip_cs(style)
    m = (a + b).extrude(k["T"]) + hinge_cs().extrude(k["H"])
    for x, s in PEGS:
        m = m + peg(x, s, k["T"])
    return m


def hanger_cs(kind: str):
    """Attacco in cima alla fila: foro per una vite o anello per un bastone,
    in basso la fessura dove si infila la prima piastrina."""
    mf = _mf()
    if kind == "bastone":
        ring = mf.CrossSection.circle(11.0, 64).translate((0, 4.0)) - mf.CrossSection.circle(7.0, 64).translate((0, 4.0))
        base = mf.CrossSection.square((18.0, HANGER_LEN - 4)).translate((-9.0, -HANGER_LEN))
        cs = (ring + base) - mf.CrossSection.circle(7.0, 64).translate((0, 4.0))
    else:
        cs = mf.CrossSection.square((20.0, HANGER_LEN)).translate((-10.0, -HANGER_LEN))
        cs = cs.offset(-1.5, mf.JoinType.Round).offset(1.5, mf.JoinType.Round)
        cs = cs - mf.CrossSection.circle(2.3, 32).translate((0, -6.0))
    lo, hi = SLOT_S
    slot = mf.CrossSection.square((SLOT_W, hi - lo)).translate((-SLOT_W / 2, -HANGER_LEN + HALF - hi))  # traversina come nelle piastrine
    return cs - slot


def hanger(kind: str, k: Dict[str, float]):
    return hanger_cs(kind).extrude(2 * k["T"])


def plan(p: dict) -> Dict[str, float]:
    strands = max(1, int(math.ceil(float(p["door_w"]) * 10 / STRAND)))
    per = max(1, int(math.ceil((float(p["door_h"]) * 10 - HANGER_LEN) / PITCH)))
    side = BEDS[p["bed"]] - 10
    cols = max(1, int((side + GAP) // (2 * HALF + GAP)))
    rows = max(1, int((side + GAP) // (WIDE + GAP)))
    total = strands * per
    per_bed = cols * rows
    hangers_bed = max(1, int((side + 2) // HANGER_DX)) * max(1, int(side // HANGER_DY))
    return {"strands": strands, "per": per, "cols": cols, "rows": rows, "total": total,
            "per_bed": per_bed, "beds": int(math.ceil(total / per_bed)),
            "hangers_bed": hangers_bed, "hanger_beds": int(math.ceil(strands / hangers_bed))}


def build_tenda(p: dict, colors: List[str], preview: bool) -> S.Model:
    _Ctx(0)
    k = dict(MATERIALS[p["material"]])
    pl = plan(p)
    side = BEDS[p["bed"]] - 10
    what = p["what"]
    two = p["colors"] in ("file", "alterne")
    one = strip(p["decor"], k)
    grams = one.volume() / 1000 * k["rho"]
    lay = one.rotate((0, 0, 90))         # lunga in orizzontale
    if what == "prova":
        laid = [("Attacco", 0, hanger(p["hanger"], k).translate((0, 14.0, 0)))]
        for i in range(2):
            laid.append((f"Piastrina {i + 1}", (i % 2) if two else 0,
                         lay.translate((0, -18.0 - i * (WIDE + GAP), 0))))
        notes = [
            "Prova: un attacco e due piastrine. Infila la prima piastrina nella fessura dell'attacco fino alla "
            "cerniera, piegala in due e premi i due perni nei loro fori finché scattano.",
            "Poi infila la seconda nella fessura in fondo alla prima e chiudila allo stesso modo: tira la fila, "
            "non deve aprirsi. Se i perni entrano troppo duri ristampa in PETG, se escono da soli prova il TPU.",
            "La cerniera è sottile apposta: piegala piano una volta sola. In PLA scaldala prima con un phon.",
        ]
    elif what == "attacchi":
        n = min(pl["strands"], pl["hangers_bed"])
        cols = max(1, int((side + 2) // HANGER_DX))
        h = hanger(p["hanger"], k)
        laid = [(f"Attacco {i + 1}", 0, h.translate(((i % cols) * HANGER_DX, -(i // cols) * HANGER_DY, 0)))
                for i in range(n)]
        notes = [f"Attacchi: ne servono {pl['strands']}, uno per fila; su questo piatto ce ne sono {n}: "
                 + (f"stampalo {pl['hanger_beds']} volte." if pl["hanger_beds"] > 1 else "basta questo piatto.")]
    else:
        laid = []
        for r in range(pl["rows"]):
            for c in range(pl["cols"]):
                i = r * pl["cols"] + c
                col = (i % 2 if p["colors"] == "alterne" else r % 2) if two else 0
                laid.append((f"Piastrina {i + 1}", col,
                             lay.translate((c * (2 * HALF + GAP), -r * (WIDE + GAP), 0))))
        notes = _notes(p, pl, grams)
    bb = np.array([m.bounding_box() for _n, _c, m in laid])
    cx, cy = (bb[:, 0].min() + bb[:, 3].max()) / 2, (bb[:, 1].min() + bb[:, 4].max()) / 2
    laid = [(n, c, m.translate((-cx, -cy, 0))) for n, c, m in laid]
    w, d = bb[:, 3].max() - bb[:, 0].min(), bb[:, 4].max() - bb[:, 1].min()
    if max(w, d) > side + 0.5:
        raise ValueError("Non sta sul piatto scelto: scegli il piatto della tua stampante.")
    parts = [Part(n, c, _from_mf(m)) for n, c, m in laid]
    view = view_of(laid, max(0.2, max(w, d) / 900))
    return _model(parts, colors, ["Piastrine", "Secondo colore"] if two else ["Piastrine"], notes, view,
                  process_set=dict(PROCESS), bridges_only=True,
                  sizes={"file": float(pl["strands"]), "piastrine": float(pl["total"]),
                         "piatti": float(pl["beds"])})


def _notes(p, pl, grams) -> List[str]:
    kg = pl["total"] * grams / 1000
    out = [
        f"Porta {float(p['door_w']):.0f} × {float(p['door_h']):.0f} cm: {pl['strands']} file da {pl['per']} "
        f"piastrine, {pl['total']} piastrine in tutto (circa {kg:.1f} kg di filamento).".replace(".0 kg", " kg"),
        f"Su questo piatto ci sono {pl['per_bed']} piastrine. " +
        (f"Stampalo {pl['beds']} volte." if pl["beds"] > 1 else "Basta questo piatto."),
        "Ogni piastrina è una striscia sola: si infila nella fessura in fondo alla piastrina di sopra fino alla "
        "cerniera in mezzo, si piega in due e si premono i due perni nei fori dell'altra metà finché scattano.",
        "La prima di ogni fila si infila nella fessura dell'«Attacco» (scegli «Attacchi» in «Cosa stampare»).",
        "Prima di tutto stampa la «Prova» e controlla che i perni tengano e la cerniera non si spezzi.",
        "È un lavoro lungo: comincia da una finestra piccola o da qualche fila e allarga col tempo.",
    ]
    if p["colors"] == "alterne":
        out.append("Due colori: metà piastrine per colore, montale alternate nella stessa fila.")
    elif p["colors"] == "file":
        out.append("Due colori: metà piastrine per colore, monta ogni fila di un colore solo.")
    if p["material"] == "pla":
        out.append("PLA: la cerniera si può spezzare piegandola a freddo (scaldala col phon) e al sole "
                   "d'estate le piastrine si deformano: meglio PETG.")
    elif p["material"] == "tpu":
        out.append("TPU: piastrine morbide e silenziose, ma pesano di più e si stampano lente.")
    else:
        out.append("PETG: la cerniera si piega senza rompersi e regge il sole: il più adatto a una porta.")
    return out


FIELDS = [
    _choice("what", "Cosa stampare", "piatto",
            [("piatto", "Un piatto di piastrine"), ("attacchi", "Attacchi per la cima delle file"),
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
]

KINDS = {
    "tenda": {
        "label": "Tenda antimosche a piastrine", "group": "Casa e ufficio",
        "desc": "La tenda per la porta fatta di piastrine come quelle vere: ogni piastrina è una striscia che si "
                "infila in quella di sopra, si piega in due e si chiude con due perni a scatto. Con trafori e uno o "
                "due colori, sulla misura della tua porta.",
        "colors": [("Piastrine", "#4a7fc1"), ("Secondo colore", "#f2f2f2")],
        "fields": FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"tenda": build_tenda})
