"""Tessuto a maglie stampato già agganciato (2026-12-15, richiesta
dell'utente: vestiti, borse, cinture e scarpe stampati; si parte dal
tessuto). Codice originale: i progetti trovati (Xipit senza licenza,
jonbruner MPL, «tessuto NASA») sono serviti solo come idea.

Ogni maglia è un anello quadrato non piatto, fatto solo di parallelepipedi:
- 4 pilastri agli angoli (±d), alti h;
- 2 barre basse lungo X (y = ±d), da z = 0 a b, appoggiate sul piatto;
- 2 barre alte lungo Y (x = ±d), da z = h − b a h: sono ponti fra due
  pilastri, si stampano senza supporti.
Le maglie stanno sui nodi del reticolo generato da (s·d, s·d) e (s·d, −s·d)
con s = 4/3: ogni maglia passa sotto le barre alte e sopra le barre basse
delle quattro vicine in diagonale (numero di allacciamento 1, verificato
in tests/test_fabric.py) e lascia lo stesso spazio libero, (2 − s)·d = (2s − 2)·d,
verso tutti i pilastri delle altre. Escono dal piatto già agganciate: il
foglio si piega in tutte le direzioni.

Il gioco fra le maglie (g) è la misura che conta: troppo poco e le maglie
si saldano, troppo e il tessuto è molle. «Prova del gioco» stampa tre
campioncini con giochi diversi. Il TPU vuole pezzi più grossi e più gioco
(i ponti cedono un po').
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import numpy as np

from . import signs3d as S
from .ideas3d import _model, _view_from
from .parametric3d import _from_mf, _mf
from .signs3d import Canvas, Part, _choice, _Ctx, _f, extrude, merge

Mesh = Tuple[np.ndarray, np.ndarray]
Box = Tuple[float, float, float, float, float, float]     # x0, y0, z0, x1, y1, z1

S_RATIO = 4.0 / 3.0
# per materiale: lato dei pilastri e larghezza delle barre, spessore delle
# barre, gioco di serie (per lato), spazio verticale in più sotto i ponti
MATERIALS: Dict[str, Dict[str, float]] = {
    "pla": {"p": 1.6, "b": 1.0, "gap": 0.35, "sag": 0.2},
    "petg": {"p": 1.6, "b": 1.0, "gap": 0.4, "sag": 0.25},
    "tpu": {"p": 2.0, "b": 1.2, "gap": 0.5, "sag": 0.4},
}
SIZES = {"piccola": 0.0, "media": 1.0, "grande": 2.5}    # mm in più sul mezzo lato minimo
TEST_STEPS = (-0.1, 0.0, 0.1)


def dims(material: str, size: str, gap: float) -> Dict[str, float]:
    m = MATERIALS[material]
    p, b = m["p"], m["b"]
    # spazio libero verso i pilastri degli altri: (2/3)·d >= p + gap + 0.3
    d_min = 1.5 * (p + gap + 0.3)
    d = round(max(3.5, d_min) + SIZES[size], 2)
    h = round(2 * b + gap + m["sag"], 2)
    return {"p": p, "b": b, "gap": gap, "d": d, "h": h, "s": S_RATIO * d}


def link_boxes(cx: float, cy: float, k: Dict[str, float]) -> List[Box]:
    d, p, b, h = k["d"], k["p"], k["b"], k["h"]
    q = p / 2
    out: List[Box] = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            out.append((cx + sx * d - q, cy + sy * d - q, 0, cx + sx * d + q, cy + sy * d + q, h))
    for sy in (-1, 1):            # barre basse lungo X
        out.append((cx - d - q, cy + sy * d - q, 0, cx + d + q, cy + sy * d + q, b))
    for sx in (-1, 1):            # barre alte lungo Y (ponti)
        out.append((cx + sx * d - q, cy - d - q, h - b, cx + sx * d + q, cy + d + q, h))
    return out


def centers(shape: str, W: float, H: float, k: Dict[str, float]) -> List[Tuple[float, float, int]]:
    """Centri delle maglie che stanno tutte dentro la forma (con la
    famiglia 0/1 a scacchi, per i due colori)."""
    s, d, q = k["s"], k["d"], k["p"] / 2
    ext = d + q
    n = int(math.ceil((W + H) / s)) + 2
    out = []
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            x, y = s * (i + j), s * (i - j)
            if shape == "cerchio":
                r = min(W, H) / 2
                if math.hypot(abs(x) + ext, abs(y) + ext) > r + 1e-6:
                    continue
            elif abs(x) + ext > W / 2 + 1e-6 or abs(y) + ext > H / 2 + 1e-6:
                continue
            out.append((x, y, (i + j) % 2))
    return out


def _link_mesh(k: Dict[str, float]) -> Mesh:
    mf = _mf()
    solids = [mf.Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))
              for x0, y0, z0, x1, y1, z1 in link_boxes(0.0, 0.0, k)]
    return _from_mf(mf.Manifold.batch_boolean(solids, mf.OpType.Add))


def _copies(tmpl: Mesh, pts: List[Tuple[float, float]], dx: float = 0.0) -> Mesh:
    v0, f0 = tmpl
    if not pts:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    off = np.array([(x + dx, y, 0.0) for x, y in pts])
    v = (v0[None, :, :] + off[:, None, :]).reshape(-1, 3)
    f = (f0[None, :, :] + (np.arange(len(pts)) * len(v0))[:, None, None]).reshape(-1, 3)
    return v, f


def _view(cv: Canvas, layers: List[Tuple[int, List[Box]]]):
    out = []
    for c, boxes in layers:
        def fn(dr, boxes=boxes):
            for x0, y0, _z0, x1, y1, _z1 in boxes:
                a, b = cv.px(x0, y1), cv.px(x1, y0)
                dr.rectangle([a[0], a[1], b[0], b[1]], fill=255)
        out.append((c, cv.draw(fn)))
    return _view_from(cv, out)


PROCESS = {"enable_support": "0", "brim_type": "no_brim", "skirt_loops": "1",
           "sparse_infill_density": "100%"}


def build_tessuto(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    mat = p["material"]
    base_gap = float(p["gap"]) if float(p["gap"]) > 0 else MATERIALS[mat]["gap"]
    if p["what"] == "prova":
        return _build_test(p, colors, mat, base_gap, ctx)
    k = dims(mat, p["mesh"], base_gap)
    W, H = float(p["width"]), float(p["height"])
    cs = centers(p["shape"], W, H, k)
    if len(cs) < 2:
        raise ValueError("Il tessuto è troppo piccolo per queste maglie: allarga le misure o scegli maglie piccole.")
    if len(cs) > 4000:
        raise ValueError("Troppe maglie (più di 4000): riduci le misure o scegli maglie più grandi.")
    tmpl = _link_mesh(k)
    two = p["colors"] == "due"
    fam = [[(x, y) for x, y, f in cs if f == 0 or not two], [(x, y) for x, y, f in cs if two and f == 1]]
    parts = [Part("Tessuto", 0, _copies(tmpl, fam[0]))]
    if two and fam[1]:
        parts.append(Part("Tessuto (secondo colore)", 1, _copies(tmpl, fam[1])))
    cv = Canvas(W, H, max(0.2, max(W, H) / 600))
    view = _view(cv, [(i, [bx for x, y in fam[i] for bx in link_boxes(x, y, k)]) for i in (0, 1) if fam[i]])
    ctx.notes += _notes(mat, k, len(cs))
    if two:
        ctx.notes.append("Due colori: ogni strato usa tutti e due i filamenti. Va benissimo su una stampante a più "
                         "testine (come la Snapmaker U1); con un AMS ogni cambio spreca filamento, quindi con "
                         "un solo ugello conviene un colore.")
    return _model(parts, colors, ["Tessuto", "Secondo colore"], ctx.notes, view, process_set=dict(PROCESS),
                  bridges_only=True, sizes={"maglie": float(len(cs)), "gioco_mm": k["gap"], "spessore_mm": k["h"]})


def _build_test(p: dict, colors: List[str], mat: str, base_gap: float, ctx: _Ctx) -> S.Model:
    """Tre campioncini 4 × 4 maglie con il gioco di serie −0,1 / 0 / +0,1
    mm, numerati 1-2-3 da una targhetta staccata davanti a ognuno."""
    meshes, view_boxes = [], []
    x = 0.0
    gaps = [round(max(0.15, base_gap + dg), 2) for dg in TEST_STEPS]
    blocks = []
    for gap in gaps:
        k = dims(mat, "piccola", gap)
        side = 2 * (2 * k["s"]) + 2 * (k["d"] + k["p"] / 2)
        cs = centers("rettangolo", side + 0.01, side + 0.01, k)
        blocks.append((k, cs, side))
    total = sum(b[2] for b in blocks) + 8 * (len(blocks) - 1)
    x = -total / 2
    cv = Canvas(total + 4, blocks[0][2] + 16, 0.2)
    tags = cv.blank()
    for n, (k, cs, side) in enumerate(blocks, 1):
        cx = x + side / 2
        tmpl = _link_mesh(k)
        meshes.append(_copies(tmpl, [(cx + a, b) for a, b, _f in cs]))
        view_boxes += [bx for a, b, _f in cs for bx in link_boxes(cx + a, b, k)]
        # targhetta col numero, staccata davanti al campione
        y0 = -side / 2 - 11
        plate = cv.rect(cx - 6, y0, cx + 6, y0 + 8, 1.5)
        num = cv.text(str(n), "pieno", 6, cx, y0 + 4)
        tags |= plate
        meshes.append(extrude(plate & ~num, 0, 1.2, cv))
        meshes.append(extrude(plate & num, 0, 0.6, cv))
        x += side + 8
    view = _view(cv, [(0, view_boxes)])
    view[tags] = 0
    ctx.notes.append("Prova del gioco: tre campioncini con " + ", ".join(
        f"{i} = {g:.2f} mm".replace(".", ",") for i, g in enumerate(gaps, 1)) + " di gioco fra le maglie.")
    ctx.notes.append("Quando sono freddi piegali: scegli il numero più basso le cui maglie si muovono tutte "
                     "senza forzare. Se anche l'1 si muove bene ma è molle, scegli l'1. Scrivi quel gioco in "
                     "«Gioco fra le maglie» per il tessuto vero.")
    ctx.notes.append(_material_note(mat))
    return _model([Part("Prova del gioco", 0, merge(meshes))], colors, ["Tessuto", "Secondo colore"], ctx.notes, view,
                  process_set=dict(PROCESS), bridges_only=True)


def _material_note(mat: str) -> str:
    if mat == "tpu":
        return ("TPU: stampa lento (20-30 mm/s), con poca retrazione e la ventola al massimo sui ponti. "
                "Il tessuto viene morbido e silenzioso, ma un po' più spesso.")
    if mat == "petg":
        return "PETG: più resistente del PLA e meno rigido; asciuga il filamento, i fili sui ponti saldano le maglie."
    return "PLA: il più facile da stampare; il tessuto è rigido e tintinna, ma si piega bene."


def _notes(mat: str, k: Dict[str, float], n: int) -> List[str]:
    return [
        f"{n} maglie già agganciate fra loro, spesse {k['h']:.1f} mm, con {k['gap']:.2f} mm di gioco.".replace(".", ",", 2),
        "Si stampa così com'è, senza supporti e senza brim: le barre in alto sono ponti corti. Non spostarlo "
        "durante la stampa.",
        "Appena staccato dal piatto piega il tessuto in tutte le direzioni, maglia per maglia: si liberano quelle "
        "appena attaccate. Se molte restano saldate, fai la «Prova del gioco» e aumenta il gioco.",
        _material_note(mat),
        "Lavalo a mano in acqua tiepida. Il PLA si deforma sopra i 50-55 °C (per esempio in macchina al sole).",
    ]


FABRIC_FIELDS = [
    _choice("what", "Cosa stampare", "tessuto",
            [("tessuto", "Il tessuto"), ("prova", "Prova del gioco (tre campioncini)")]),
    _choice("material", "Filamento", "pla", [("pla", "PLA"), ("petg", "PETG"), ("tpu", "TPU (morbido)")]),
    _choice("shape", "Forma", "rettangolo", [("rettangolo", "Rettangolo"), ("cerchio", "Cerchio")],
            show_if={"what": ["tessuto"]}),
    _f("width", "Larghezza (mm)", "number", 120, min=30, max=350, step=5, show_if={"what": ["tessuto"]}),
    _f("height", "Altezza (mm)", "number", 120, min=30, max=350, step=5, show_if={"what": ["tessuto"]}),
    _choice("mesh", "Maglie", "media", [("piccola", "Piccole (più fitto, più lento)"), ("media", "Medie"),
                                        ("grande", "Grandi (più leggero e veloce)")],
            show_if={"what": ["tessuto"]}),
    _choice("colors", "Colori", "uno", [("uno", "Un colore"), ("due", "Due colori a scacchi")],
            show_if={"what": ["tessuto"]}),
    _f("gap", "Gioco fra le maglie (mm, 0 = di serie per il filamento)", "number", 0, min=0, max=1.0,
       step=0.05, advanced=True),
]

KINDS = {
    "tessuto": {
        "label": "Tessuto a maglie", "group": "Moda e tessuti",
        "desc": "Un foglio di maglie che esce dalla stampante già agganciato e si piega come una stoffa, in PLA, "
                "PETG o TPU: per borse, gonne, top, bracciali e cosplay. Con la prova del gioco per la tua stampante.",
        "colors": [("Tessuto", "#a8b4c4"), ("Secondo colore", "#e0a526")],
        "fields": FABRIC_FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"tessuto": build_tessuto})
