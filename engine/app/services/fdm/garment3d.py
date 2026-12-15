"""Pannelli per vestiti (2026-12-15, richiesta dell'utente: vestiti, borse,
cinture e scarpe stampati; quarto passo dopo tessuto a maglie, tulle e
borsa).

Ogni pezzo del capo (teli della gonna, davanti e dietro del top, un
rettangolo libero) è «Tessuto a maglie» (fabric3d) ritagliato sulla sua
sagoma: restano solo le maglie che ci stanno tutte dentro. Un pezzo più
grande del piatto si divide in riquadri, uno per piatto. Le cuciture fra
i pezzi e le divisioni fra i riquadri si chiudono con anellini (di metallo
da bigiotteria da 8 mm, oppure stampati in TPU o PETG) infilati nelle
maglie del bordo, una ogni due.

Le misure sono in centimetri, come quelle del metro da sarta.
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import numpy as np

from . import fabric3d as F
from . import signs3d as S
from .ideas3d import _model
from .parametric3d import _from_mf, _mf
from .signs3d import Canvas, Part, _choice, _Ctx, _f

Pt = Tuple[float, float]

BEDS = {"18": 180.0, "22": 220.0, "25": 250.0, "27": 270.0, "35": 350.0}
EDGE = 10.0            # margine dal bordo del piatto
PIECE_GAP = 16.0       # fra un pezzo e l'altro nell'anteprima
TILE_GAP = 5.0         # fra i riquadri dello stesso pezzo
RING = {"r_out": 4.6, "r_in": 3.0, "t": 1.6, "slit": 1.2}


# ------------------------------------------------------------ geometria 2D

def inside(poly: List[Pt], x: float, y: float) -> bool:
    """Punto dentro il poligono (regola pari/dispari)."""
    n, ok = len(poly), False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            ok = not ok
        j = i
    return ok


def skirt_pieces(waist_cm: float, length_cm: float, flare: str, max_w: float) -> Tuple[List[Tuple[str, List[Pt], int]], int]:
    """Teli della gonna: trapezi (vita in alto, orlo in basso)."""
    waist = waist_cm * 10 * 1.04           # un filo di agio
    hem = waist * {"dritta": 1.4, "svasata": 2.0, "ruota": 3.0}[flare]
    L = length_cm * 10
    # abbastanza teli perché ognuno stia in larghezza sul piatto
    n = max(4, int(math.ceil(hem / (max_w * 0.92))))
    if n % 2:
        n += 1
    top, bot = waist / n, hem / n
    poly = [(-bot / 2, 0.0), (bot / 2, 0.0), (top / 2, L), (-top / 2, L)]
    return [("Telo", poly, n)], n


def top_pieces(bust_cm: float, length_cm: float) -> List[Tuple[str, List[Pt], int]]:
    """Top senza maniche: davanti e dietro con le spalline, scollo a U
    profondo davanti e basso dietro. Le spalline si uniscono sulle spalle."""
    W = bust_cm * 10 / 2 * 1.06
    L = length_cm * 10
    ah = min(110.0, L * 0.4)       # incavo del braccio, in altezza
    sw = max(32.0, W * 0.12)       # larghezza della spallina
    neck_front = min(120.0, L * 0.35)
    return [("Davanti", _neck(W, L, sw, ah, neck_front), 1),
            ("Dietro", _neck(W, L, sw, ah, neck_front * 0.4), 1)]


def _neck(W, L, sw, ah, depth) -> List[Pt]:
    """Sagoma del top (semplice e senza auto-intersezioni): rettangolo con
    gli incavi tondi delle braccia e lo scollo a U fra le spalline."""
    x1 = W / 2
    inner = x1 - min(70.0, W * 0.2)               # dove finisce l'incavo (verso il centro)
    nx = inner - sw                                # bordo dello scollo
    pts: List[Pt] = [(-x1, 0.0), (x1, 0.0), (x1, L - ah)]
    # incavo destro: quarto di ellisse scavato (centro nell'angolo in alto)
    for a in np.linspace(0, math.pi / 2, 12)[1:]:
        pts.append((x1 - (x1 - inner) * math.sin(a), L - ah * math.cos(a)))
    pts.append((nx, L))
    # scollo a U: da (nx, L) giù fino a L - depth e su fino a (-nx, L)
    for a in np.linspace(0, math.pi, 17)[1:-1]:
        pts.append((nx * math.cos(a), L - depth * math.sin(a)))
    pts.append((-nx, L))
    pts.append((-inner, L))
    for a in np.linspace(math.pi / 2, 0, 12)[1:]:
        pts.append((-x1 + (x1 - inner) * math.sin(a), L - ah * math.cos(a)))
    return pts


def rect_piece(w_cm: float, h_cm: float) -> List[Tuple[str, List[Pt], int]]:
    W, H = w_cm * 10, h_cm * 10
    return [("Pannello", [(-W / 2, 0.0), (W / 2, 0.0), (W / 2, H), (-W / 2, H)], 1)]


# ------------------------------------------------------------ maglie e riquadri

def link_centers(poly: List[Pt], k: Dict[str, float]) -> List[Tuple[float, float, int]]:
    """Centri delle maglie (reticolo del «Tessuto a maglie») che stanno
    tutte dentro la sagoma."""
    s, ext = k["s"], k["d"] + k["p"] / 2
    xs, ys = [q[0] for q in poly], [q[1] for q in poly]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    probes = [(a * ext, b * ext) for a in (-1, 0, 1) for b in (-1, 0, 1)]
    out = []
    for u in range(int(math.floor(x0 / s)) - 1, int(math.ceil(x1 / s)) + 2):
        for w in range(int(math.floor(y0 / s)) - 1, int(math.ceil(y1 / s)) + 2):
            if (u - w) % 2:
                continue
            x, y = s * u, s * w
            if all(inside(poly, x + a, y + b) for a, b in probes):
                out.append((x, y, u % 2))
    return out


def tiles(cs: List[Tuple[float, float, int]], max_side: float, k: Dict[str, float]):
    """Divide le maglie di un pezzo in riquadri che stanno sul piatto:
    ([((riga, colonna), maglie)], colonne, righe)."""
    ext = k["d"] + k["p"] / 2
    xs = np.array([c[0] for c in cs])
    ys = np.array([c[1] for c in cs])
    span_x = xs.max() - xs.min() + 2 * ext
    span_y = ys.max() - ys.min() + 2 * ext
    nx = max(1, int(math.ceil(span_x / max_side)))
    ny = max(1, int(math.ceil(span_y / max_side)))
    # le maglie sul confine sporgono: riquadri un po' più stretti del piatto
    while span_x / nx + 2 * ext > max_side and nx < 60:
        nx += 1
    while span_y / ny + 2 * ext > max_side and ny < 60:
        ny += 1
    wx, wy = span_x / nx, span_y / ny
    out: Dict[Tuple[int, int], list] = {}
    for c in cs:
        ix = min(nx - 1, int((c[0] - xs.min() + ext) / wx))
        iy = min(ny - 1, int((c[1] - ys.min() + ext) / wy))
        out.setdefault((iy, ix), []).append(c)
    return [(key, out[key]) for key in sorted(out)], nx, ny


def ring_solid(n: int):
    """n anellini aperti (a «C»), stampati piatti in fila."""
    mf = _mf()
    r = RING
    ring = (mf.CrossSection.circle(r["r_out"], 40) - mf.CrossSection.circle(r["r_in"], 40)
            - mf.CrossSection.square((r["slit"], r["r_out"] + 1)).translate((-r["slit"] / 2, 0)))
    cols = max(1, int(math.ceil(math.sqrt(n))))
    step = 2 * r["r_out"] + 3
    items = [ring.translate(((i % cols) * step, (i // cols) * step)) for i in range(n)]
    cs = mf.CrossSection.batch_boolean(items, mf.OpType.Add)
    return cs.extrude(r["t"])


# ------------------------------------------------------------ costruzione

def plan(p: dict) -> Tuple[Dict[str, float], List[dict], str]:
    """Pezzi del capo divisi in riquadri: [{piece, tile, centers}], numerati
    come i piatti. Torna anche una descrizione delle misure."""
    mat = p["material"]
    gap = float(p["gap"]) if float(p.get("gap") or 0) > 0 else F.MATERIALS[mat]["gap"]
    k = F.dims(mat, p["mesh"], gap)
    max_side = BEDS[p["bed"]] - EDGE
    g = p["garment"]
    if g == "gonna":
        pieces, n = skirt_pieces(float(p["waist"]), float(p["length"]), p["flare"], max_side)
        what = f"gonna da {float(p['waist']):.0f} cm di vita, lunga {float(p['length']):.0f} cm, {n} teli"
    elif g == "top":
        pieces = top_pieces(float(p["bust"]), float(p["length"]))
        what = f"top da {float(p['bust']):.0f} cm di busto, lungo {float(p['length']):.0f} cm"
    else:
        pieces = rect_piece(float(p["pw"]), float(p["ph"]))
        what = f"pannello {float(p['pw']):.0f} × {float(p['ph']):.0f} cm"
    plates: List[dict] = []
    for name, poly, count in pieces:
        cs = link_centers(poly, k)
        if not cs:
            raise ValueError(f"«{name}» è troppo stretto per queste maglie: scegli maglie piccole o misure più grandi.")
        tl, nx, ny = tiles(cs, max_side, k)
        for (iy, ix), cc in tl:
            label = "" if len(tl) == 1 else f" (riquadro {iy + 1}-{ix + 1})"
            plates.append({"piece": name, "label": label, "centers": cc, "poly": poly, "ix": ix, "iy": iy,
                           "nx": nx, "ny": ny, "count": count})
    return k, plates, what


def build_vestito(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    mat = p["material"]
    if p["what"] == "anellini":
        n = int(p["rings"])
        solid = ring_solid(n)
        v, f = _from_mf(solid)
        b = solid.bounding_box()
        v = v - np.array([(b[0] + b[3]) / 2, (b[1] + b[4]) / 2, 0])
        cv = Canvas(b[3] - b[0], b[4] - b[1], 0.15, margin=3)
        proj = solid.translate((-(b[0] + b[3]) / 2, -(b[1] + b[4]) / 2, 0)).project().to_polygons()
        view = np.full((cv.ny, cv.nx), -1, np.int8)

        def area(pg):
            a = np.asarray(pg)
            return float(np.sum(a[:, 0] * np.roll(a[:, 1], -1) - np.roll(a[:, 0], -1) * a[:, 1]))

        def fn(d):
            for pg in sorted((pg for pg in proj if len(pg) >= 3), key=lambda pg: -area(pg)):
                d.polygon([cv.px(x, y) for x, y in pg], fill=255 if area(pg) > 0 else 0)
        view[cv.draw(fn)] = 0
        ctx.notes += [f"{n} anellini aperti da {2 * RING['r_out']:.1f} mm.".replace(".", ",", 1),
                      "Stampali in TPU o PETG: si aprono girando le punte in direzioni opposte, si infilano in "
                      "due maglie di bordo e si richiudono. In PLA si spezzano: per il PLA meglio anellini di "
                      "metallo da 8 mm (da bigiotteria)."]
        return _model([Part("Anellini", 0, (v, f))], colors, ["Tessuto", "Anellini"], ctx.notes, view,
                      process_set={"enable_support": "0", "brim_type": "no_brim"}, sizes={"anellini": float(n)})
    k, plates, what = plan(p)
    tmpl = F._link_mesh(k)
    sel = int(p["plate"])
    if sel > len(plates):
        raise ValueError(f"Questo capo ha {len(plates)} piatti: scegli un numero da 1 a {len(plates)} "
                         "(0 = tutti, solo per vederli).")
    ext = k["d"] + k["p"] / 2
    meshes, boxes = [], []
    x_cursor = 0.0
    chosen = plates if sel == 0 else [plates[sel - 1]]
    # anteprima: i riquadri di un pezzo vicini fra loro, i pezzi in fila
    by_piece: Dict[str, List[dict]] = {}
    for t in chosen:
        by_piece.setdefault(t["piece"], []).append(t)
    for _name, tl in by_piece.items():
        allc = [c for t in tl for c in t["centers"]]
        x0 = min(c[0] for c in allc) - ext
        x1 = max(c[0] for c in allc) + ext
        for t in tl:
            ox = x_cursor - x0
            oy = 0.0
            if sel == 0:
                # allarga un poco le divisioni fra i riquadri per vederle
                ox += t["ix"] * TILE_GAP
                oy = t["iy"] * TILE_GAP
            pts = [(cx + ox, cy + oy) for cx, cy, _f in t["centers"]]
            if sel != 0:
                mx = (min(q[0] for q in pts) + max(q[0] for q in pts)) / 2
                my = (min(q[1] for q in pts) + max(q[1] for q in pts)) / 2
                pts = [(a - mx, b - my) for a, b in pts]
            meshes.append(F._copies(tmpl, pts))
            boxes += [bx for x, y in pts for bx in F.link_boxes(x, y, k)]
        x_cursor += (x1 - x0) + PIECE_GAP + 8 * TILE_GAP
    v = np.concatenate([m[0] for m in meshes])
    f = np.concatenate([m[1] + off for m, off in zip(meshes, np.cumsum([0] + [len(m[0]) for m in meshes[:-1]]))])
    lo, hi = v.min(0), v.max(0)
    v = v - np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, 0])
    shift = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2)
    boxes = [(a - shift[0], b - shift[1], c, d - shift[0], e - shift[1], g) for a, b, c, d, e, g in boxes]
    W, H = float(hi[0] - lo[0]), float(hi[1] - lo[1])
    cv = Canvas(W, H, max(0.25, max(W, H) / 1100), margin=4)
    view = F._view(cv, [(0, boxes)])
    n_links = sum(len(t["centers"]) for t in chosen)
    rings = _rings_needed(p, plates, k)
    ctx.notes += _notes(p, what, plates, sel, n_links, rings, k)
    return _model([Part("Tessuto", 0, (v, f))], colors, ["Tessuto", "Anellini"], ctx.notes, view,
                  process_set=dict(F.PROCESS), bridges_only=True,
                  sizes={"piatti": float(len(plates)), "maglie": float(n_links), "anellini": float(rings)})


def _rings_needed(p: dict, plates: List[dict], k: Dict[str, float]) -> int:
    """Anellini: uno ogni due maglie di bordo lungo ogni cucitura e ogni
    divisione fra riquadri (le maglie di bordo distano 2s)."""
    seams = 0.0
    L = float(p.get("length") or 0) * 10
    names = list(dict.fromkeys(t["piece"] for t in plates))
    if p["garment"] == "gonna":
        seams += plates[0]["count"] * L * 1.05     # un telo accanto all'altro, in giro
    elif p["garment"] == "top":
        seams += 2 * L * 0.6 + 2 * 40             # fianchi e spalle
    for name in names:
        t = next(t for t in plates if t["piece"] == name)
        xs, ys = [q[0] for q in t["poly"]], [q[1] for q in t["poly"]]
        seams += t["count"] * ((t["nx"] - 1) * (max(ys) - min(ys)) + (t["ny"] - 1) * (max(xs) - min(xs)))
    return int(math.ceil(seams / (2 * k["s"]) * 1.1))


def _notes(p, what, plates, sel, n_links, rings, k) -> List[str]:
    total = sum(t["count"] for t in plates)
    out = [f"{what[0].upper()}{what[1:]}: " + (f"{len(plates)} piatti diversi, {total} stampe in tutto."
                                             if total > len(plates) else f"{len(plates)} piatti."),
           "Piatti: " + "; ".join(f"{i + 1} = {t['piece'].lower()}{t['label']}"
                                  + (f", da stampare {t['count']} volte" if t["count"] > 1 else "")
                                  for i, t in enumerate(plates)) + "."]
    if sel == 0:
        out.append("Qui vedi tutti i pezzi insieme. Per stampare scegli «Piatto da stampare» da 1 a "
                   f"{len(plates)}: ogni piatto entra sulla stampante.")
    else:
        out.append(f"Piatto {sel}: {plates[sel - 1]['piece'].lower()}{plates[sel - 1]['label']}, {n_links} maglie.")
    out += [
        f"Per unire servono circa {rings} anellini: di metallo da 8 mm (bigiotteria) oppure stampati in TPU "
        "con «Cosa stampare: Anellini».",
        "Cuciture: accosta i due bordi e infila un anellino in una maglia di bordo per lato, ogni due maglie. "
        "Le divisioni fra i riquadri dello stesso pezzo si chiudono allo stesso modo.",
    ]
    if p["garment"] == "gonna":
        out.append("Lascia aperta una cucitura per 15-20 cm dalla vita e chiudila con un nastro passato nelle "
                   "maglie, come un corsetto. In vita passa un nastro o un elastico nella prima fila di maglie.")
    if p["garment"] == "top":
        out.append("Unisci i fianchi (davanti con dietro) e le spalline sulle spalle. Sotto puoi mettere una "
                   "canottiera o una fodera: il tessuto a maglie lascia vedere.")
    out.append(F._material_note(p["material"]))
    out.append("Prima di un capo intero stampa la «Prova del gioco» del «Tessuto a maglie» con lo stesso filamento.")
    return out


FIELDS = [
    _choice("what", "Cosa stampare", "pannelli",
            [("pannelli", "I pannelli del capo"), ("anellini", "Anellini per unire (TPU o PETG)")]),
    _choice("garment", "Capo", "gonna",
            [("gonna", "Gonna a teli"), ("top", "Top senza maniche"), ("pannello", "Pannello libero (rettangolo)")],
            show_if={"what": ["pannelli"]}),
    _choice("material", "Filamento", "tpu", [("tpu", "TPU (morbido, consigliato)"), ("petg", "PETG"), ("pla", "PLA")],
            show_if={"what": ["pannelli"]}),
    _f("waist", "Giro vita (cm)", "number", 72, min=40, max=140, step=1, show_if={"garment": ["gonna"]}),
    _f("bust", "Giro busto (cm)", "number", 88, min=60, max=150, step=1, show_if={"garment": ["top"]}),
    _f("length", "Lunghezza (cm)", "number", 45, min=20, max=110, step=1, show_if={"garment": ["gonna", "top"]}),
    _choice("flare", "Forma della gonna", "svasata",
            [("dritta", "Dritta"), ("svasata", "Svasata"), ("ruota", "Molto ampia")],
            show_if={"garment": ["gonna"]}),
    _f("pw", "Larghezza (cm)", "number", 40, min=5, max=150, step=1, show_if={"garment": ["pannello"]}),
    _f("ph", "Altezza (cm)", "number", 30, min=5, max=150, step=1, show_if={"garment": ["pannello"]}),
    _choice("bed", "Piatto della stampante", "25",
            [("18", "18 cm (A1 mini, Prusa Mini)"), ("22", "22 cm (Ender 3, Kobra)"),
             ("25", "25 cm (A1, P1S, X1, MK4)"), ("27", "27 cm (Snapmaker U1)"), ("35", "35 cm")],
            show_if={"what": ["pannelli"]}),
    _f("plate", "Piatto da stampare (0 = vedi tutti)", "number", 0, min=0, max=200, step=1,
       show_if={"what": ["pannelli"]}),
    _choice("mesh", "Maglie", "media", [("piccola", "Piccole (più fitte)"), ("media", "Medie"),
                                        ("grande", "Grandi (più leggere)")], show_if={"what": ["pannelli"]}),
    _f("rings", "Quanti anellini", "number", 60, min=1, max=400, step=1, show_if={"what": ["anellini"]}),
    _f("gap", "Gioco fra le maglie (mm, 0 = di serie)", "number", 0, min=0, max=1.0, step=0.05, advanced=True),
]

KINDS = {
    "vestito": {
        "label": "Pannelli per vestiti", "group": "Moda e tessuti",
        "desc": "Gonna a teli, top o un pannello libero in tessuto a maglie, sulle tue misure: i pezzi grandi si "
                "dividono da soli in piatti e si uniscono con anellini. Meglio in TPU.",
        "colors": [("Tessuto", "#7a8fb0"), ("Anellini", "#d0b060")],
        "fields": FIELDS,
    },
}

S.KINDS.update(KINDS)
S.BUILDERS.update({"vestito": build_vestito})
