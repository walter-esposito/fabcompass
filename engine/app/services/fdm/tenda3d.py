"""Tenda antimosche a piastrine (2026-12-15; rifatta il 2026-12-17 come i pezzi
veri: «sono uno solo piegato in due e infilato», e studiando il brevetto
italiano scaduto/ritirato EP0440004 del 1991 sullo stesso genere).

Disegno nostro: ogni piastrina è UNA striscia stampata piatta, due metà uguali
unite in mezzo da una cerniera sottile. Ogni metà ha una fessura a buco di
serratura: un foro tondo in basso e un taglio stretto che sale verso la
cerniera. Piegata in due, le due fessure combaciano.

Montaggio (come le tende vere): si piega la piastrina nuova e se ne infila UNA
metà di taglio nella fessura della piastrina di sopra (il taglio stretto più il
foro sono più lunghi della metà è larga), si fa scendere la cerniera nel foro
tondo e la si gira piatta. La cerniera, larga, resta nel foro e non risale nel
taglio stretto; le due metà pendono davanti e dietro alla piastrina di sopra e
ne tengono unite le due metà. Niente colla, niente perni.

Coordinate della striscia: cerniera al centro (s = 0), metà «A» verso +y,
metà «B» verso -y, specchiata: piegando A su B il punto (x, s) va su (x, -s).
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
HL = 10.0                # lunghezza della cerniera (abbraccia le due metà della piastrina sopra)
HWID = 10.0              # larghezza della cerniera
HALF = 44.0              # dal centro della cerniera alla punta di una metà
WIDE = 26.0              # larghezza massima
HOLE_S, HOLE_R = 35.0, 5.4            # foro tondo dove sta la cerniera della piastrina sotto
SLIT_PLAY = 0.9          # il taglio stretto è largo spessore + questo
PITCH = 37.0             # di quanto scende ogni piastrina nella fila appesa
STRAND = WIDE + 0.5      # distanza fra due file: i fianchi si sfiorano
GAP = 3.0                # aria fra le strisce sul piatto
HANGER_LEN = 44.0
HANGER_W = 24.0
HANGER_DX, HANGER_DY = 28.0, 62.0     # passo degli attacchi sul piatto
PROCESS = {"enable_support": "0", "brim_type": "no_brim", "layer_height": "0.2",
           "initial_layer_print_height": "0.2", "elefant_foot_compensation": "0.1",
           "wall_loops": "2", "top_shell_layers": "3", "bottom_shell_layers": "3"}

# contorno di metà A (lato destro, dalla cerniera alla punta): (x, s)
# fianchi DRITTI (richiesta dell'utente): appese, le file si toccano e non lasciano passare le mosche.
# Si allarga a tutta larghezza entro NECK dalla cerniera: quel tratto stretto resta coperto dalla
# punta della piastrina sopra (la cerniera appoggia in fondo al suo foro).
NECK = 8.5
_HALF = [(HWID / 2, HL / 2), (HWID / 2, HL / 2 + 0.5), (WIDE / 2, NECK), (WIDE / 2, HALF - 1.0),
         (WIDE / 2 - 1.0, HALF)]


def _cs(points):
    return _mf().CrossSection([points])


def _area(pts):
    a = np.asarray(pts)
    return float(np.sum(a[:, 0] * np.roll(a[:, 1], -1) - np.roll(a[:, 0], -1) * a[:, 1]))


def _rhombus(cx, cy, d):
    return _cs([(cx, cy + d / 2), (cx - d / 2, cy), (cx, cy - d / 2), (cx + d / 2, cy)])


def half_cs():
    right = _HALF
    left = [(-x, s) for x, s in reversed(right)]
    pts = right + left
    return _cs(list(reversed(pts)) if _area(pts) < 0 else pts)


def slit_w(T: float) -> float:
    return T + SLIT_PLAY


def opening() -> float:
    """Lunghezza della fessura (foro + taglio): deve far passare una metà di taglio."""
    return WIDE + 1.0


def keyhole_cs(T: float, hole_s: float = HOLE_S):
    """Foro tondo per la cerniera e taglio stretto che sale verso la cerniera
    (verso s più piccoli); misure per una fessura con il foro centrato in hole_s."""
    mf = _mf()
    hole = mf.CrossSection.circle(HOLE_R, 64).translate((0, hole_s))
    top = hole_s + HOLE_R - opening()
    w = slit_w(T)
    slit = mf.CrossSection.square((w, hole_s - top)).translate((-w / 2, top))
    return hole + slit


def decor_cs(style: str):
    mf = _mf()
    holes = []
    if style == "rombi":
        for x in (-7.0, 7.0):
            holes += [_rhombus(x, s, 3.4) for s in (15.0, 20.5, 26.0)]
        holes += [_rhombus(0, 9.5, 2.8)]
    elif style == "righe":
        for x in (-7.0, 7.0):
            holes += [mf.CrossSection.square((6.0, 1.2), True).translate((x, s)) for s in (15.0, 19.0, 23.0, 27.0)]
    return mf.CrossSection.batch_boolean(holes, mf.OpType.Add) if holes else None


def strip_cs(style: str, T: float):
    """Le due metà piatte, senza cerniera (A in alto, B specchiata in basso)."""
    a = half_cs() - keyhole_cs(T)
    d = decor_cs(style)
    if d is not None:
        a = a - d
    return a, a.mirror((0, 1))


def hinge_cs():
    return _mf().CrossSection.square((HWID, HL + 1.0), True)


def strip(style: str, k: Dict[str, float]):
    """Una piastrina stampabile: metà spesse T, cerniera sottile H."""
    a, b = strip_cs(style, k["T"])
    return (a + b).extrude(k["T"]) + hinge_cs().extrude(k["H"])


def hanger_cs(kind: str, T: float):
    """Attacco in cima alla fila: foro per una vite o anello per un bastone,
    in basso la stessa fessura delle piastrine dove si aggancia la prima."""
    mf = _mf()
    w = HANGER_W
    if kind == "bastone":
        ring = mf.CrossSection.circle(11.0, 64).translate((0, 4.0))
        base = mf.CrossSection.square((w, HANGER_LEN - 4)).translate((-w / 2, -HANGER_LEN))
        cs = (ring + base) - mf.CrossSection.circle(7.0, 64).translate((0, 4.0))
    else:
        cs = mf.CrossSection.square((w, HANGER_LEN)).translate((-w / 2, -HANGER_LEN))
        cs = cs.offset(-1.5, mf.JoinType.Round).offset(1.5, mf.JoinType.Round)
        cs = cs - mf.CrossSection.circle(2.3, 32).translate((0, -6.0))
    # fessura col foro in basso: (s cresce verso il basso nella striscia, qui y scende)
    bottom = HALF - HOLE_S            # stessa traversina delle piastrine
    key = keyhole_cs(T, 0.0).mirror((0, 1)).translate((0, -HANGER_LEN + bottom))
    return cs - key


def hanger(kind: str, k: Dict[str, float]):
    return hanger_cs(kind, k["T"]).extrude(2 * k["T"])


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
        laid = [("Attacco", 0, hanger(p["hanger"], k).rotate((0, 0, 90)).translate((0, WIDE + GAP, 0)))]
        for i in range(2):
            laid.append((f"Piastrina {i + 1}", (i % 2) if two else 0, lay.translate((0, -i * (WIDE + GAP), 0))))
        notes = [
            "Prova: un attacco e due piastrine. Piega la prima piastrina in due sulla cerniera, infila una metà "
            "di taglio nella fessura dell'attacco, fai scendere la cerniera nel foro tondo e girala piatta: "
            "le due metà pendono davanti e dietro all'attacco.",
            "Aggancia la seconda alla prima allo stesso modo, nella fessura in fondo alla prima. Tira la fila: "
            "non deve sganciarsi. Si stacca solo girando la piastrina di taglio e sfilandola dalla fessura.",
            "La cerniera è sottile apposta: piegala piano. In PLA scaldala prima con un phon.",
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
        "Ogni piastrina è una striscia sola: piegala in due sulla cerniera, infila una metà di taglio nella "
        "fessura della piastrina di sopra, fai scendere la cerniera nel foro tondo in fondo e girala piatta.",
        "La cerniera resta nel foro e tiene unite le due metà della piastrina di sopra: niente colla.",
        "La prima di ogni fila si aggancia alla fessura dell'«Attacco» (scegli «Attacchi» in «Cosa stampare»).",
        "Prima di tutto stampa la «Prova» e controlla che la cerniera si pieghi senza spezzarsi.",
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
                "piega in due e si aggancia nella fessura di quella sopra. Con trafori e uno o due colori, sulla "
                "misura della tua porta.",
        "colors": [("Piastrine", "#4a7fc1"), ("Secondo colore", "#f2f2f2")],
        "fields": FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"tenda": build_tenda})
