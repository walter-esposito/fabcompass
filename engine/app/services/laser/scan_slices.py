"""«Oggetto copiato» a fette (2026-12-26): l'oggetto diviso in strati spessi
come il pannello, da tagliare e incollare uno sull'altro. Su ogni fetta: il
numero e il contorno della fetta che ci va sopra (restano coperti), e due fori
per gli stecchini che tengono tutto allineato.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

import numpy as np

from ..fdm.signs3d import Canvas, _choice, _f
from ..scan3d import shape as SP
from . import raster as R

MIN_PART = 12.0        # mm²
GAP = 3.0
MAX_SLICES = 150


def _mask(cs, cell: float) -> Tuple[np.ndarray, float, float]:
    """Sezione disegnata su una griglia: (maschera, x sinistra, y alta)."""
    x0, y0, x1, y1 = cs.bounds()
    cv = Canvas(x1 - x0, y1 - y0, cell, margin=1.0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    m = cv.blank()
    for pg in cs.to_polygons():
        m ^= cv.polygon([(float(x) - cx, float(y) - cy) for x, y in pg])
    return m, cx - cv.w / 2, cy + cv.h / 2


def _spot(cs, cell: float = 0.3) -> Optional[Tuple[float, float, float]]:
    """Centro e raggio del cerchio più grande che sta nella sezione."""
    from scipy.ndimage import distance_transform_edt
    if cs.is_empty():
        return None
    m, x, y = _mask(cs, cell)
    dist = distance_transform_edt(np.pad(m, 1))[1:-1, 1:-1] * cell
    r, c = np.unravel_index(int(dist.argmax()), dist.shape)
    return x + (c + 0.5) * cell, y - (r + 0.5) * cell, float(dist[r, c])


def _pins(parts: List, hole: float) -> Tuple[List[Tuple[float, float]], int]:
    """Due punti che attraversano più fette possibili partendo dalla prima."""
    best, common = ([], 0), None
    for k, cs in enumerate(parts, start=1):
        safe = cs.offset(-(hole / 2 + 2.5), _round())
        common = safe if common is None else common ^ safe
        if common.is_empty():
            break
        pts = np.array([q for pg in common.to_polygons() for q in pg])
        far = np.linalg.norm(pts[:, None] - pts[None], axis=2) if len(pts) < 1500 else np.zeros((1, 1))
        i, j = np.unravel_index(int(far.argmax()), far.shape)
        if far[i, j] < hole + 5:
            break
        best = ([tuple(map(float, pts[i])), tuple(map(float, pts[j]))], k)
    return best if best[1] >= 3 else ([], 0)


def _round():
    import manifold3d as mf
    return mf.JoinType.Round


def _label(text: str, x: float, y: float, size: float, ctx) -> list:
    cell = ctx.cell
    cv = Canvas(size * len(text) * 1.1 + 2, size + 2, cell, margin=0.5)
    ink = cv.text(text, "pieno", size, 0, 0)
    # tutte le scritte sulle stesse righe, come un'incisione sola
    top = round((y + cv.h / 2) / cell) * cell
    rows = R.mask_to_rows(ink, cell, x - cv.w / 2, top, ctx.ep, ctx.es)
    return [[(a, round(b, 4), c, round(d, 4), p, f) for a, b, c, d, p, f in row] for row in rows]


def build(p: dict, ctx) -> R.Program:
    import manifold3d as mf

    from ..cnc.sheet import layout
    from .ideas import _cs_paths
    c = ctx.cut()
    if c is None:
        raise ValueError("Le fette vanno tagliate: scegli un materiale che il tuo laser taglia (compensato, MDF, "
                         "cartone…) e lascia acceso il taglio.")
    v, f, name = SP.load(p["scan"])
    t, real_h = float(p["thickness"]), float(np.ptp(v[:, 2]))
    if p["direction"] == "piedi":
        v = SP.turn(v, "davanti")
    v = v - [*(v[:, :2].max(0) + v[:, :2].min(0)) / 2, v[:, 2].min()]
    w, h, d = (float(x) for x in np.ptp(v, axis=0))
    bed = ctx.machine.get("bed") or {}
    bw, bh = float(bed.get("x") or 300), float(bed.get("y") or 300)
    # la fetta più grande deve stare sul foglio, anche girata
    top = max(min((bw - 6) / w, (bh - 6) / h), min((bw - 6) / h, (bh - 6) / w))
    s = float(p["height"]) / real_h if p["height"] > 0 else min(1.0, top)
    if s > top + 1e-6:
        raise ValueError(f"Così grande non sta sul foglio da {bw:g} × {bh:g} mm: altezza massima "
                         f"{real_h * top:.0f} mm.")
    if p["height"] <= 0 and top < 1:
        ctx.notes.append(f"Rimpicciolito al {100 * s:.0f}% dell'originale per stare sul foglio.")
    n = max(1, round(d * s / t))
    if n > MAX_SLICES:
        raise ValueError(f"Servirebbero {n} fette: usa un pannello più spesso o un'altezza più piccola.")
    v = v * s

    parts, lost = [], 0
    for cs in SP.slices(v, f, n):
        bits = cs.decompose()
        keep = [b for b in bits if b.area() >= MIN_PART]
        lost += len(bits) - len(keep)
        parts.append(mf.CrossSection.batch_boolean(keep, mf.OpType.Add) if keep else mf.CrossSection())
    while parts and parts[-1].is_empty():
        parts.pop()
    if not parts:
        raise ValueError("Troppo piccolo per farne delle fette: aumenta l'altezza.")
    if any(x.is_empty() for x in parts):
        raise ValueError("Una fetta è troppo piccola da tagliare: aumenta l'altezza dell'oggetto.")
    n = len(parts)

    hole = float(p["pin"])
    pins, upto = _pins(parts, hole) if hole > 0 else ([], 0)
    drill = mf.CrossSection()
    for x, y in pins:
        drill += mf.CrossSection.circle(hole / 2, 40).translate((x, y))

    sizes = [(b[2] - b[0], b[3] - b[1]) for b in (x.bounds() for x in parts)]
    sheets, big = layout(sizes, (bw, bh), GAP, 1.0)
    placed = sum(len(x) for x in sheets)
    if big or placed < n:
        raise ValueError("Servono troppi fogli: riduci l'altezza o usa un pannello più spesso.")
    k = int(p["sheet"])
    if k > len(sheets):
        raise ValueError(f"I fogli sono {len(sheets)}: scegli un numero da 1 a {len(sheets)}.")

    cuts, guides, rows, blind = [], [], [], 0
    for i, X, Y, rot in sheets[k - 1]:
        b = parts[i].bounds()

        def put(cs):
            cs = cs.translate((-b[0], -b[1]))
            return (cs.rotate(90).translate((b[3] - b[1], 0)) if rot else cs).translate((X, Y))
        piece = parts[i] - drill if i < upto else parts[i]
        grown = put(piece).offset(ctx.kerf / 2, _round()) if ctx.kerf > 0 else put(piece)
        cuts += _cs_paths(grown)
        if i + 1 == n:
            continue
        # tutto quello che si incide resta sotto la fetta seguente
        under = parts[i + 1].offset(-0.4, _round()) ^ parts[i].offset(-0.6, _round())
        guides += _cs_paths(put(under))
        free = under.offset(-0.5, _round()) - (drill.offset(0.8, _round()) if i < upto else mf.CrossSection())
        bits = parts[i].decompose()
        for j, bit in enumerate(bits):
            txt = str(i + 1) + ("" if len(bits) == 1 else "abcdefghij"[j % 10])
            spot = _spot(put(free ^ bit))
            size = min(6.0, 2 * spot[2] / (0.42 * len(txt) ** 2 + 1) ** 0.5) if spot else 0
            if size < 1.8:
                blind += 1
                continue
            rows += _label(txt, spot[0], spot[1], size, ctx)

    ops: List[object] = []
    if rows:
        rows.sort(key=lambda r: -r[0][1])
        ops.append(R.RasterOp(R.merge_rows(rows), "numeri"))
    if guides:
        ops.append(R.VectorOp(guides, ctx.ep, ctx.es, 1, "contorno della fetta sopra", "line"))
    ops.append(R.VectorOp(R.order_cuts(cuts), c[0], c[1], c[2], "taglio", "cut"))

    tall = n * t
    ctx.notes.append(f"Copia di «{name}»: {n} fette da {t:g} mm. Misura il pannello con il calibro: "
                     f"{n} fette fanno {tall:.0f} mm, l'oggetto è {d * s:.0f} mm.")
    if len(sheets) > 1:
        ids = sorted(i + 1 for i, *_ in sheets[k - 1])
        ctx.notes.append(f"Servono {len(sheets)} fogli: questo è il {k} ({len(ids)} fette). Quando hai finito, "
                         "cambia «Foglio da preparare» e fai il prossimo.")
    first = "dal basso" if p["direction"] == "piatte" else "da dietro"
    ctx.notes.append(f"Incolla le fette in ordine, {first}: la 1 è la prima. Il contorno inciso mostra dove va la "
                     "fetta seguente; numeri e contorni restano nascosti.")
    if pins:
        ctx.notes.append(f"Infila due stecchini da {hole:g} mm nei fori: tengono allineate le fette da 1 a {upto}.")
    elif hole > 0:
        ctx.notes.append("L'oggetto è troppo stretto per gli stecchini: allinea le fette sul contorno inciso.")
    if blind:
        ctx.notes.append("Qualche fetta è troppo piccola per il numero: scrivilo a matita appena la togli dal foglio.")
    if lost:
        ctx.notes.append("Qualche pezzetto staccato era troppo piccolo da tagliare: l'ho tolto.")
    ctx.notes.append("I lati vengono a gradini: con la carta vetro si ammorbidiscono, oppure lasciali così.")
    return R.Program(ops, ctx.notes).moved_to_origin()


KIND = {
    "label": "Oggetto copiato, a fette", "group": "Idee",
    "desc": "L'oggetto ripreso con «Copia un oggetto» rifatto a strati: il laser taglia le fette numerate, tu le "
            "incolli una sull'altra.",
    "fields": [
        _f("scan", "Oggetto", "scan", "", required=True),
        _f("thickness", "Spessore del pannello (misuralo!) (mm)", "number", 3, min=0.5, max=12, step=0.1),
        _choice("direction", "Come metterle", "piatte", [("piatte", "Una sopra l'altra"),
                                                       ("piedi", "In piedi, una davanti all'altra")]),
        _f("sheet", "Foglio da preparare", "number", 1, min=1, max=12, step=1),
        _f("height", "Altezza dell'oggetto (mm, 0 = come l'originale)", "number", 0, min=0, max=1500, step=1,
           advanced=True),
        _f("pin", "Fori per gli stecchini (mm, 0 = senza)", "number", 3, min=0, max=10, step=0.5, advanced=True),
    ],
}
