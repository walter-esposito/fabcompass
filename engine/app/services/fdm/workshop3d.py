"""Altri generatori FDM (2026-12-10): cassetti compatibili Gridfinity,
scatola per l'elettronica, paralume traforato, animale snodato stampato
gia' montato. Codice originale.

Gridfinity e' uno standard aperto (griglia da 42 mm, altezze a multipli di
7 mm): qui ne rifacciamo le misure, non i file. Il profilo del piede e'
quello pubblicato: smusso 0,8 + dritto 1,8 + smusso 2,15 = 4,75 mm.
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import numpy as np

from . import cutout
from . import signs3d as S
from .ideas3d import _img, _mask_to_canvas, _model, _smooth
from .parametric3d import _from_mf, _mf, _view
from .signs3d import Canvas, Part, _choice, _Ctx, _f, bbox, dilate, extrude

# ------------------------------------------------------------ comuni


def _rrect(w: float, h: float, r: float):
    """Rettangolo con gli angoli tondi, centrato in 0."""
    mf = _mf()
    r = max(0.01, min(r, w / 2 - 0.01, h / 2 - 0.01))
    sq = mf.CrossSection.square((w - 2 * r, h - 2 * r), True)
    return sq.offset(r, mf.JoinType.Round, 2.0, 48)


def _slab(cs, z0: float, z1: float):
    return cs.extrude(z1 - z0).translate((0, 0, z0))


# ------------------------------------------------------------ gridfinity

GF = 42.0            # passo della griglia
GF_H = 7.0           # un'unita' di altezza
GF_CLEAR = 0.5       # il contenitore e' 41,5 mm


def _gf_foot():
    """Piede di una cella (convesso: inviluppo di strati), z da 0 a 4,75."""
    mf = _mf()
    t = 0.01
    layers = [(0.0, 35.6, 0.8), (0.8, 37.2, 1.6), (2.6, 37.2, 1.6), (4.75 - t, 41.5, 3.75)]
    return mf.Manifold.batch_hull([_slab(_rrect(s, s, r), z, z + t) for z, s, r in layers])


def _gf_pocket():
    """Incavo di una cella della base (z da 0 a 4,65, aperto sotto)."""
    mf = _mf()
    t = 0.01
    layers = [(-1.0, 35.6, 0.8), (0.0, 35.6, 0.8), (0.7, 37.0, 1.5), (2.5, 37.0, 1.5),
              (4.65, 41.3, 3.65), (5.5, 41.3, 3.65)]
    return mf.Manifold.batch_hull([_slab(_rrect(s, s, r), z, z + t) for z, s, r in layers])


def gf_bin(nx: int, ny: int, units: int, cols: int, rows: int, magnets: bool, scoop: bool,
           wall: float = 1.2, floor: float = 1.0):
    mf = _mf()
    W, D = nx * GF - GF_CLEAR, ny * GF - GF_CLEAR
    top = units * GF_H
    zb = 4.75
    feet = []
    foot = _gf_foot()
    for i in range(nx):
        for j in range(ny):
            cx, cy = (i - (nx - 1) / 2) * GF, (j - (ny - 1) / 2) * GF
            f = foot.translate((cx, cy, 0))
            if magnets:
                for sx in (-13, 13):
                    for sy in (-13, 13):
                        f = f - mf.Manifold.cylinder(2.4, 3.25, 3.25, 32).translate((cx + sx, cy + sy, -0.01))
            feet.append(f)
    body = _slab(_rrect(W, D, 3.75), zb - 0.01, top)
    solid = mf.Manifold.batch_boolean(feet + [body], mf.OpType.Add)
    iw, idp = W - 2 * wall, D - 2 * wall
    cav = _slab(_rrect(iw, idp, 3.75 - wall), zb + floor, top + 1)
    solid = solid - cav
    # pareti interne
    div = 1.2
    walls = []
    for c in range(1, cols):
        x = -iw / 2 + iw * c / cols
        walls.append(mf.Manifold.cube((div, idp, top - zb - floor)).translate((x - div / 2, -idp / 2, zb + floor)))
    for r in range(1, rows):
        y = -idp / 2 + idp * r / rows
        walls.append(mf.Manifold.cube((iw, div, top - zb - floor)).translate((-iw / 2, y - div / 2, zb + floor)))
    if scoop:
        # raccordo sul fondo davanti: le viti si prendono con un dito
        R = min(12.0, (top - zb - floor) * 0.6)
        blk = mf.Manifold.cube((iw, R, R)).translate((-iw / 2, -idp / 2, zb + floor))
        cyl = mf.Manifold.cylinder(iw + 2, R, R, 64).rotate((0, 90, 0)).translate(
            (-iw / 2 - 1, -idp / 2 + R, zb + floor + R))
        walls.append(blk - cyl)
    if walls:
        solid = mf.Manifold.batch_boolean([solid] + walls, mf.OpType.Add)
    return solid


def gf_baseplate(nx: int, ny: int):
    mf = _mf()
    W, D = nx * GF, ny * GF
    plate = _slab(_rrect(W, D, 4.0), 0, 4.65)
    pockets = [_gf_pocket().translate(((i - (nx - 1) / 2) * GF, (j - (ny - 1) / 2) * GF, 0))
               for i in range(nx) for j in range(ny)]
    return plate - mf.Manifold.batch_boolean(pockets, mf.OpType.Add)


def _split_counts(n: int, most: int) -> List[int]:
    k = math.ceil(n / most)
    base = [n // k] * k
    for i in range(n % k):
        base[i] += 1
    return base


def build_gridfinity(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    parts: List[Part] = []
    labels = ["Contenitore", "Base"]
    if p["what"] == "contenitore":
        nx, ny, h = int(p["nx"]), int(p["ny"]), int(p["units"])
        b = gf_bin(nx, ny, h, int(p["cols"]), int(p["rows"]), p["magnets"] == "si", p["scoop"] == "si")
        parts.append(Part(f"Contenitore {nx}×{ny}×{h}", 0, _from_mf(b)))
        ctx.notes += [
            f"Contenitore da {nx}×{ny} celle, alto {h} unità ({h * GF_H:.0f} mm): entra in qualsiasi base "
            "compatibile Gridfinity.",
            "Stampa senza supporti, con il fondo sul piatto. Due pareti (0,8-1,2 mm) bastano.",
        ]
        if p["magnets"] == "si":
            ctx.notes.append("I fori sotto i piedi sono per calamite da 6 × 2 mm: incollale con una goccia "
                             "di colla. Senza calamite il contenitore resta comunque fermo.")
    else:
        nx, ny = int(p["bx"]), int(p["by"])
        most = max(1, int(float(p["bed"]) // GF))
        xs, ys = _split_counts(nx, most), _split_counts(ny, most)
        y = 0.0
        k = 0
        for cy in ys:
            x = 0.0
            for cx in xs:
                bp = gf_baseplate(cx, cy).translate((x + cx * GF / 2, y + cy * GF / 2, 0))
                parts.append(Part(f"Base {cx}×{cy}", 1, _from_mf(bp)))
                x += cx * GF + 6
                k += 1
            y += cy * GF + 6
        labels = ["", "Base"]
        if k > 1:
            ctx.notes.append(f"La base da {nx}×{ny} celle non sta sul piatto: l'ho divisa in {k} pezzi. "
                             "Accostali sul cassetto: si tengono fermi a vicenda (o uniscili con nastro "
                             "biadesivo sotto). Stampali uno alla volta.")
        ctx.notes.append("Misura il fondo del cassetto e dividi per 42: è il numero di celle che ci stanno. "
                         "La base è aperta sotto: si stampa veloce, senza supporti.")
    view = _view([(pt.color, pt.mesh) for pt in parts], 120)
    return _model(parts, colors, labels, ctx.notes, view)


# ------------------------------------------------------------ scatola per l'elettronica

# scheda: (larghezza, profondita', fori (x, y) dall'angolo in basso a sinistra)
BOARDS: Dict[str, Tuple[float, float, List[Tuple[float, float]]]] = {
    "uno": (68.6, 53.3, [(14.0, 2.5), (15.3, 50.7), (66.1, 7.6), (66.1, 35.5)]),
    "rpi": (85.0, 56.0, [(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)]),
    "rpizero": (65.0, 30.0, [(3.5, 3.5), (61.5, 3.5), (3.5, 26.5), (61.5, 26.5)]),
    "esp32": (55.0, 28.5, []),
}
# aperture sul lato: (larghezza, altezza) del foro
PORTS = {"usbc": (10.5, 4.5), "microusb": (9.5, 4.5), "usba": (14.5, 7.5), "jack": (9.0, 9.0),
         "cavo": (6.5, 6.5)}
SIDES = ("left", "right", "front", "back")


def build_elettronica(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    mf = _mf()
    if p["board"] == "mia":
        bw, bd = float(p["pcb_w"]), float(p["pcb_d"])
        ins = float(p["hole_inset"])
        holes = [(ins, ins), (bw - ins, ins), (ins, bd - ins), (bw - ins, bd - ins)] if ins > 0 else []
    else:
        bw, bd, holes = BOARDS[p["board"]]
    wall, fl = 2.0, 2.0
    gap = float(p["gap"])
    so = float(p["standoff"])
    ih = float(p["inner_h"])
    iw, idp = bw + 2 * gap, bd + 2 * gap
    W, D = iw + 2 * wall, idp + 2 * wall
    H = fl + so + ih
    r = 3.0
    box = _slab(_rrect(W, D, r), 0, H) - _slab(_rrect(iw, idp, max(0.5, r - wall)), fl, H + 1)
    ox, oy = -bw / 2, -bd / 2
    posts = []
    for hx, hy in holes:
        x, y = ox + hx, oy + hy
        post = mf.Manifold.cylinder(so, 3.0, 3.0, 32).translate((x, y, fl - 0.01))
        post = post - mf.Manifold.cylinder(so + 1, 1.25, 1.25, 24).translate((x, y, fl + 0.6))
        posts.append(post)
    if not holes:
        # niente fori: due binari dove appoggia la scheda
        for sy in (-1, 1):
            posts.append(mf.Manifold.cube((bw * 0.8, 3.0, so)).translate(
                (-bw * 0.4, sy * (bd / 2 - 1.5) - 1.5, fl - 0.01)))
        ctx.notes.append("Questa scheda non ha i fori di fissaggio: appoggia su due binari. Fermala con "
                         "una goccia di colla a caldo o un pezzetto di biadesivo.")
    box = mf.Manifold.batch_boolean([box] + posts, mf.OpType.Add)
    # aperture sui lati, all'altezza di un connettore montato sopra la scheda
    zc = fl + so + 1.6 + 2.5
    for side in SIDES:
        port = p.get("port_" + side, "nessuna")
        if port == "nessuna":
            continue
        pw, ph = PORTS[port]
        rr = ph / 2 - 0.05 if port in ("jack", "cavo") else min(1.5, ph / 2 - 0.1)
        prism = _rrect(pw, ph, rr).extrude(wall + 4).translate((0, 0, -(wall + 4) / 2))   # asse Z
        if side in ("left", "right"):
            prism = prism.rotate((0, 90, 0)).translate(
                (-W / 2 + wall / 2 if side == "left" else W / 2 - wall / 2, 0, zc))
        else:
            prism = prism.rotate((90, 0, 0)).translate(
                (0, -D / 2 + wall / 2 if side == "front" else D / 2 - wall / 2, zc))
        box = box - prism
    if p["vents"] == "si":
        n = max(2, int((iw - 10) // 6))
        cuts = []
        for sy in (-1, 1):
            for i in range(n):
                x = -((n - 1) * 6) / 2 + i * 6
                cuts.append(mf.Manifold.cube((2.5, wall + 2, min(14.0, H - fl - 6))).translate(
                    (x - 1.25, sy * (D / 2 - wall / 2) - wall / 2 - 1, fl + 3)))
        box = box - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
    # coperchio: piastra + bordino che entra dentro (gioco 0,2 mm per lato)
    lt = 2.0
    lid = _slab(_rrect(W, D, r), 0, lt)
    lip = _slab(_rrect(iw - 0.4, idp - 0.4, max(0.5, r - wall - 0.2)), lt - 0.01, lt + 3.0) - \
        _slab(_rrect(iw - 3.6, idp - 3.6, 0.5), lt, lt + 4)
    lid = lid + lip
    if p["lid_vents"] == "si":
        n = max(2, int((iw - 14) // 5))
        cuts = [mf.Manifold.cube((2.0, idp * 0.6, lt + 2)).translate((-((n - 1) * 5) / 2 + i * 5 - 1, -idp * 0.3, -1))
                for i in range(n)]
        lid = lid - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
    lid = lid.translate((W + 8, 0, 0))
    parts = [Part("Scatola", 0, _from_mf(box)), Part("Coperchio", 1, _from_mf(lid))]
    ctx.notes += [
        f"Interno {iw:.1f} × {idp:.1f} mm, alto {so + ih:.0f} mm sopra il fondo. Le colonnine hanno il "
        "foro per viti M3 autofilettanti da 6-8 mm (o per gli inserti a caldo M2,5).",
        "Il coperchio ha un bordino che entra a pressione: stampalo con la piastra sul piatto. Se entra "
        "troppo duro passa una lima sul bordino; se balla, una goccia di colla a caldo.",
    ]
    if any(p.get("port_" + s, "nessuna") != "nessuna" for s in SIDES):
        ctx.notes.append("Le aperture sono all'altezza di un connettore montato sopra la scheda. Se la tua "
                         "presa è più in alto o più in basso, allarga il foro con una lima: è plastica.")
    view = _view([(pt.color, pt.mesh) for pt in parts], 120)
    return _model(parts, colors, ["Scatola", "Coperchio"], ctx.notes, view)


# ------------------------------------------------------------ paralume

HOLDERS = {"e27": 40.5, "e14": 29.0, "led": 0.0}


def _hole_shape(kind: str, s: float):
    mf = _mf()
    if kind == "tondi":
        return mf.CrossSection.circle(s / 2, 32)
    if kind == "esagoni":
        r = s / 2
        return mf.CrossSection([[(r * math.cos(a), r * math.sin(a)) for a in np.radians(np.arange(30, 390, 60))]])
    if kind == "stelle":
        return mf.CrossSection([S.star_pts(0, 0, s / 2, 5, 0.45)])
    if kind == "rombi":
        r = s / 2
        return mf.CrossSection([[(0, -r * 1.3), (r * 0.8, 0), (0, r * 1.3), (-r * 0.8, 0)]])
    # cuori
    t = np.linspace(0, 2 * math.pi, 60, endpoint=False)
    k = s / 34.0
    pts = list(zip(16 * np.sin(t) ** 3 * k,
                   (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t) + 2.5) * k))
    return mf.CrossSection([pts[::-1]])          # in senso antiorario


def build_paralume(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    mf = _mf()
    H, Db = float(p["height"]), float(p["diameter"])
    Dt = Db * (float(p["top"]) / 100.0)
    wall = 1.6
    Rb, Rt = Db / 2, Dt / 2
    seg = 120 if preview else 240
    hd = HOLDERS[p["holder"]]
    ring_o = hd / 2 + 5
    if hd > 0 and Rt - wall < ring_o + 4:
        raise ValueError("La bocca in alto è troppo stretta per l'anello del portalampada: "
                         "allarga il diametro o la bocca in alto.")
    outer = mf.Manifold.cylinder(H, Rb, Rt, seg)
    inner = mf.Manifold.cylinder(H + 2, Rb - wall, Rt - wall, seg).translate((0, 0, -1))
    shade = outer - inner
    s = float(p["hole"])
    band0, band1 = 10.0, H - 10.0
    rows = max(1, int((band1 - band0) // (s * 1.25)))
    cuts = []
    # prisma del foro con l'asse radiale (X), lungo abbastanza da passare la parete
    prism = _hole_shape(p["pattern"], s).extrude(wall * 6).translate((0, 0, -wall * 3)).rotate((0, 90, 0))
    for r in range(rows):
        z = band0 + (r + 0.5) * (band1 - band0) / rows
        R = Rb + (Rt - Rb) * z / H
        n = max(6, int(2 * math.pi * R // (s * 1.35)))
        off = 180.0 / n if r % 2 else 0.0
        for i in range(n):
            cuts.append(prism.rotate((0, 0, 0)).translate((R, 0, z)).rotate((0, 0, 360.0 * i / n + off)))
    if cuts:
        shade = shade - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
    if hd > 0:
        # crociera in alto con l'anello per il portalampada
        t = 3.0
        hub = mf.Manifold.cylinder(t, ring_o, ring_o, 64) - \
            mf.Manifold.cylinder(t + 2, hd / 2, hd / 2, 64).translate((0, 0, -1))
        arms = [mf.Manifold.cube((Rt - wall / 2 - ring_o + 2, 6.0, t)).translate((ring_o - 1, -3.0, 0)).rotate(
            (0, 0, 120 * k)) for k in range(3)]
        shade = shade + mf.Manifold.batch_boolean([hub] + arms, mf.OpType.Add).translate((0, 0, H - t))
        ctx.notes.append(f"In alto c'è la crociera con il foro da {hd:g} mm per l'anello del portalampada "
                         f"{p['holder'].upper()}: svita l'anello, infila il paralume, riavvita.")
    else:
        ctx.notes.append("Senza portalampada: mettilo sopra un lumino LED o una striscia LED. Niente "
                         "candele vere: la plastica si deforma e brucia.")
    ctx.notes += [
        "Usa una lampadina LED (scalda poco): con le lampadine a incandescenza o alogene il PLA si deforma.",
        "Stampalo con la bocca larga sul piatto, senza supporti: i fori piccoli fanno da soli il ponte. "
        "PLA bianco o chiaro fa passare la luce più morbida.",
    ]
    parts = [Part("Paralume", 0, _from_mf(shade))]
    view = _view([(0, parts[0].mesh)], 120)
    return _model(parts, colors, ["Paralume"], ctx.notes, view)


# ------------------------------------------------------------ snodato


def _preset_body(cv: Canvas, kind: str, L: float) -> np.ndarray:
    if kind == "serpente":
        h = L * 0.11
        xs = np.linspace(-L / 2, L / 2, 200)
        top = [(x, h * (0.55 + 0.45 * min(1, (x + L / 2) / (L * 0.8)))) for x in xs]
        body = cv.polygon(top + [(x, -y) for x, y in reversed(top)])
        return body | cv.ellipse(L / 2 - h * 0.2, 0, h * 1.5, h * 1.25)
    if kind == "pesce":
        b = cv.ellipse(L * 0.08, 0, L * 0.38, L * 0.2)
        tail = cv.polygon([(-L * 0.22, 0), (-L / 2, L * 0.17), (-L * 0.44, 0), (-L / 2, -L * 0.17)])
        return b | tail
    # drago: corpo lungo con la coda a punta, la testa, le corna e le punte sul dorso
    xs = np.linspace(-L / 2, L * 0.32, 200)
    h = L * 0.1

    def ht(x):
        return h * (0.15 + 0.85 * min(1, (x + L / 2) / (L * 0.5)))
    top = [(x, ht(x)) for x in xs]
    body = cv.polygon(top + [(x, -y) for x, y in reversed(top)])
    head = cv.polygon([(L * 0.28, h * 1.2), (L * 0.5, h * 0.45), (L * 0.5, -h * 0.45), (L * 0.28, -h * 1.2)])
    horns = cv.polygon([(L * 0.33, h * 0.9), (L * 0.3, h * 1.9), (L * 0.38, h * 0.95)])
    spikes = cv.blank()
    for x in np.linspace(-L * 0.3, L * 0.22, 9):
        spikes |= cv.polygon([(x - h * 0.35, ht(x) - 0.5), (x, ht(x) + h * 0.45), (x + h * 0.35, ht(x) - 0.5)])
    return body | head | horns | spikes


def build_snodato(p: dict, colors: List[str], preview: bool) -> S.Model:
    """Animale piatto a segmenti con gli snodi gia' montati. Ogni snodo: il
    pezzo a sinistra finisce con una pallina (vista dall'alto) su un collo,
    il pezzo a destra ha l'incavo con 0,45 mm di gioco e una fessura a
    ventaglio per il collo. Attorno all'incavo il pezzo di sinistra resta
    fuori da un cerchio centrato sullo snodo: ruotando non si toccano."""
    ctx = _Ctx(0)
    L, T = float(p["length"]), float(p["thickness"])
    g = 0.45
    cell = 0.15 if not preview else 0.25
    if p["source"] == "foto":
        mask, rgb, _how = cutout.subject_mask(_img(p), "auto")
        mask, rgb = cutout.crop_to(mask, rgb)
        H = L * mask.shape[0] / mask.shape[1]
        cv = Canvas(L + 10, H + 10, cell)
        body = S.fill_holes(_smooth(_mask_to_canvas(cv, mask, L, H), 1.0, cell))
    else:
        cv = Canvas(L + 10, L * 0.6, cell)
        body = _preset_body(cv, p["source"], L)
    if not body.any():
        raise ValueError("Non trovo la sagoma nella foto: usa una foto con lo sfondo semplice.")
    x0, y0, x1, y1 = bbox(body, cv)
    n = int(p["segments"])
    XX = ((np.arange(cv.nx) + 0.5) * cell - cv.w / 2)[None, :].repeat(cv.ny, 0)
    YY = (cv.h / 2 - (np.arange(cv.ny) + 0.5) * cell)[:, None].repeat(cv.nx, 1)
    cuts = list(np.linspace(x0, x1, n + 1)[1:-1])
    seg_id = np.zeros(body.shape, np.int32)
    for c in cuts:
        seg_id += XX > c
    out = [body & (seg_id == k) for k in range(n)]
    skipped = 0
    for k, c in enumerate(cuts):
        col = body & (np.abs(XX - c) < cell * 1.5)
        seglen = min(c - (cuts[k - 1] if k else x0), (cuts[k + 1] if k + 1 < len(cuts) else x1) - c)
        r = 0.0
        if col.any():
            yy = YY[col]
            yc, half = (float(yy.min()) + float(yy.max())) / 2, (float(yy.max()) - float(yy.min())) / 2
            r = min((0.92 * half - g) / 1.45, 0.92 * half - g - 1.6, 7.0, seglen * 0.28)
        if r < 2.0:
            skipped += 1                       # troppo sottile: i due pezzi restano uniti
            out[k + 1] = out[k + 1] | out[k]
            out[k] = np.zeros_like(body)
            continue
        rho = r + g + max(1.6, r * 0.45)       # raggio esterno dell'incavo
        cx = c + rho * 0.35
        dd = np.hypot(XX - cx, YY - yc)
        nw = r * 0.9                           # collo della pallina
        open_half = min(60.0, math.degrees(math.asin(min(0.95, (nw / 2 + g) / (r + g)))) + 18.0)
        ang = np.degrees(np.abs(np.arctan2(YY - yc, -(XX - cx))))
        socket = (dd <= r + g) | ((ang <= open_half) & (dd <= rho + 1))
        A, B = out[k], out[k + 1]
        newB = ((B & (XX >= cx + rho * 0.35)) | (body & (dd <= rho))) & ~socket
        neck = (np.abs(YY - yc) <= nw / 2) & (XX <= cx) & (XX >= cx - rho - g - 2) & body
        newA = (A & (dd > rho + g) & (XX <= cx - rho * 0.3)) | (dd <= r) | neck
        out[k], out[k + 1] = newA, newB
    out = [pc for pc in out if pc.any()]
    if skipped:
        ctx.notes.append(f"{skipped} snodi cadevano in punti troppo sottili e li ho saltati: in quei punti "
                         "il corpo resta rigido.")
    # sicurezza: fra due pezzi diversi almeno il gioco
    for k in range(len(out) - 1):
        rest = np.zeros_like(body)
        for pc in out[k + 1:]:
            rest |= pc
        out[k] &= ~dilate(rest, g * 0.9, cell)
    if p["eye"] == "si":
        ex, ey = x1 - (x1 - x0) * 0.06, (y0 + y1) / 2 + (y1 - y0) * 0.12
        out[-1] = out[-1] & ~cv.ellipse(ex, ey, max(1.5, (y1 - y0) * 0.04))
    union = np.zeros_like(body)
    for pc in out:
        union |= pc
    mesh = extrude(union, 0, T, cv)
    parts = [Part("Snodato", 0, mesh)]
    ctx.notes += [
        f"{len(out)} segmenti con gli snodi già montati: si stampa tutto in un pezzo, piatto, senza "
        "supporti. Appena tolto dal piatto piegalo piano a destra e a sinistra per staccare gli snodi.",
        "Il gioco negli snodi è di 0,45 mm: se dopo la stampa gli snodi restano incollati, la prima "
        "riga è troppo schiacciata. Abbassa la «Compensazione piede d'elefante» o alza lo zero.",
    ]
    view = np.full((cv.ny, cv.nx), -1, np.int8)
    view[union] = 0
    return _model(parts, colors, ["Snodato"], ctx.notes, view)


# ------------------------------------------------------------ schema

PORT_OPTS = [("nessuna", "Nessuna"), ("usbc", "USB-C"), ("microusb", "Micro USB"), ("usba", "USB-A"),
             ("jack", "Jack di alimentazione"), ("cavo", "Passacavo tondo")]

NEW_KINDS: Dict[str, dict] = {
    "gridfinity": {
        "label": "Cassetti in ordine (Gridfinity)", "group": "Officina",
        "desc": "Contenitori e basi compatibili con Gridfinity, lo standard aperto a griglia da 42 mm: "
                "la base va nel cassetto, i contenitori si spostano e si incastrano dove vuoi.",
        "colors": [("Contenitore", "#3d85c6"), ("Base", "#9aa5b1")],
        "fields": [
            _choice("what", "Cosa stampare", "contenitore",
                    [("contenitore", "Un contenitore"), ("base", "La base per il cassetto")]),
            _f("nx", "Celle in larghezza", "number", 2, min=1, max=6, step=1, show_if={"what": ["contenitore"]}),
            _f("ny", "Celle in profondità", "number", 1, min=1, max=6, step=1, show_if={"what": ["contenitore"]}),
            _f("units", "Altezza (unità da 7 mm)", "number", 6, min=2, max=15, step=1,
               show_if={"what": ["contenitore"]}),
            _f("cols", "Scomparti in larghezza", "number", 1, min=1, max=6, step=1,
               show_if={"what": ["contenitore"]}),
            _f("rows", "Scomparti in profondità", "number", 1, min=1, max=4, step=1,
               show_if={"what": ["contenitore"]}),
            _choice("scoop", "Fondo curvo davanti (per prendere le viti)", "no", [("no", "No"), ("si", "Sì")],
                    show_if={"what": ["contenitore"]}),
            _choice("magnets", "Fori per le calamite", "no", [("no", "No"), ("si", "Sì (6 × 2 mm)")],
                    advanced=True, show_if={"what": ["contenitore"]}),
            _f("bx", "Celle in larghezza", "number", 5, min=1, max=20, step=1, show_if={"what": ["base"]}),
            _f("by", "Celle in profondità", "number", 4, min=1, max=20, step=1, show_if={"what": ["base"]}),
            _f("bed", "Lato del piatto della stampante (mm)", "number", 220, min=150, max=400, step=10,
               show_if={"what": ["base"]}),
        ],
    },
    "elettronica": {
        "label": "Scatola per l'elettronica", "group": "Officina",
        "desc": "Scatola con il coperchio per Arduino, Raspberry Pi, ESP32 o la tua scheda: le colonnine "
                "per le viti, le aperture per USB e alimentazione, le feritoie per l'aria.",
        "colors": [("Scatola", "#2f3437"), ("Coperchio", "#9aa5b1")],
        "fields": [
            _choice("board", "Scheda", "uno", [("uno", "Arduino Uno"), ("rpi", "Raspberry Pi 4/5"),
                                               ("rpizero", "Raspberry Pi Zero"), ("esp32", "ESP32 DevKit"),
                                               ("mia", "La mia scheda (misure)")]),
            _f("pcb_w", "Larghezza della scheda (mm)", "number", 60, min=15, max=200, step=0.5,
               show_if={"board": ["mia"]}),
            _f("pcb_d", "Profondità della scheda (mm)", "number", 40, min=15, max=200, step=0.5,
               show_if={"board": ["mia"]}),
            _f("hole_inset", "Fori: distanza dal bordo (mm, 0 = senza fori)", "number", 3.5, min=0, max=10,
               step=0.5, show_if={"board": ["mia"]}),
            _f("inner_h", "Spazio sopra la scheda (mm)", "number", 20, min=8, max=80, step=1),
            _choice("port_left", "Apertura a sinistra", "usbc", PORT_OPTS),
            _choice("port_right", "Apertura a destra", "nessuna", PORT_OPTS),
            _choice("port_front", "Apertura davanti", "nessuna", PORT_OPTS, advanced=True),
            _choice("port_back", "Apertura dietro", "nessuna", PORT_OPTS, advanced=True),
            _choice("vents", "Feritoie sui lati", "si", [("si", "Sì"), ("no", "No")]),
            _choice("lid_vents", "Feritoie sul coperchio", "no", [("no", "No"), ("si", "Sì")]),
            _f("standoff", "Altezza delle colonnine (mm)", "number", 5, min=3, max=15, step=0.5, advanced=True),
            _f("gap", "Spazio attorno alla scheda (mm)", "number", 2, min=0.5, max=10, step=0.5, advanced=True),
        ],
    },
    "paralume": {
        "label": "Paralume traforato", "group": "Arredo e luci",
        "desc": "Paralume con i fori a stelle, cuori, esagoni o rombi che disegnano la luce sulle "
                "pareti, per portalampada E27/E14 o per un lumino LED.",
        "colors": [("Paralume", "#f4f1ea")],
        "fields": [
            _f("height", "Altezza (mm)", "number", 140, min=60, max=250, step=5),
            _f("diameter", "Diametro in basso (mm)", "number", 140, min=60, max=250, step=5),
            _f("top", "Bocca in alto (% del basso)", "number", 75, min=40, max=110, step=5),
            _choice("pattern", "Motivo dei fori", "stelle", [("stelle", "Stelle"), ("cuori", "Cuori"),
                                                            ("esagoni", "Esagoni"), ("rombi", "Rombi"),
                                                            ("tondi", "Tondi")]),
            _f("hole", "Grandezza dei fori (mm)", "number", 12, min=5, max=30, step=1),
            _choice("holder", "Portalampada", "e27", [("e27", "E27 (attacco grande)"),
                                                     ("e14", "E14 (attacco piccolo)"),
                                                     ("led", "Nessuno: lumino LED")]),
        ],
    },
    "snodato": {
        "label": "Animale snodato", "group": "Giochi",
        "desc": "Serpente, pesce, drago o la sagoma di una tua foto, a segmenti con gli snodi già "
                "montati: esce dalla stampante e si muove subito.",
        "colors": [("Snodato", "#43a047")],
        "fields": [
            _choice("source", "Forma", "serpente", [("serpente", "Serpente"), ("pesce", "Pesce"),
                                                    ("drago", "Drago"), ("foto", "Dalla mia foto")]),
            _f("image", "Foto (animale di profilo, sfondo semplice)", "image", "", assist="foto",
               show_if={"source": ["foto"]}),
            _f("length", "Lunghezza (mm)", "number", 160, min=80, max=250, step=5),
            _f("segments", "Segmenti", "number", 8, min=3, max=16, step=1),
            _f("thickness", "Spessore (mm)", "number", 6, min=4, max=12, step=0.5),
            _choice("eye", "Occhio", "si", [("si", "Sì"), ("no", "No")]),
        ],
    },
}

S.KINDS.update(NEW_KINDS)
S.BUILDERS.update({"gridfinity": build_gridfinity, "elettronica": build_elettronica,
                   "paralume": build_paralume, "snodato": build_snodato})


# ------------------------------------------------------------ mappa in rilievo


MAP_LAYERS = [("terreno", "Solo il terreno"), ("strade", "Terreno, strade e acqua"),
              ("edifici", "Anche gli edifici (città, zona fino a 3 km)")]
# larghezza delle strade sulla mappa (mm): almeno 2 linee dell'ugello da 0,4
MAP_ROAD_MM = {"motorway": 2.2, "trunk": 2.0, "primary": 1.7, "secondary": 1.5, "tertiary": 1.3,
               "residential": 1.0, "unclassified": 1.0, "living_street": 0.9, "pedestrian": 0.9,
               "service": 0.8}


def _hillshade(T: np.ndarray, cell: float) -> np.ndarray:
    """Luce da nord-ovest come sulle carte: 0,45 (in ombra) ... 1 (al sole)."""
    gy, gx = np.gradient(T.astype(np.float64), cell)
    nz = 1.0 / np.sqrt(gx ** 2 + gy ** 2 + 1.0)
    L = np.array([-1.0, 1.0, 1.4])
    L /= np.linalg.norm(L)
    # riga 0 = nord: la y della tela va al contrario delle righe
    shade = (-gx * L[0] + gy * L[1] + L[2]) * nz
    return np.clip(0.45 + 0.55 * shade, 0.3, 1.0)


def _map_view(T: np.ndarray, cell: float, idx: np.ndarray, colors: List[str], round_: bool,
              px: int = 640) -> bytes:
    """Vista dall'alto: colori dei pezzi con le ombre del rilievo (prima era
    il disegno dei triangoli, che sui rilievi fitti veniva a righe)."""
    import io

    from PIL import Image
    pal = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in colors], np.float64)
    rgb = pal[np.clip(idx, 0, len(colors) - 1)] * _hillshade(T, cell)[..., None]
    a = np.full(T.shape, 255, np.uint8)
    if round_:
        n = T.shape[0]
        yy, xx = np.mgrid[0:n, 0:n]
        a[(xx - (n - 1) / 2) ** 2 + (yy - (n - 1) / 2) ** 2 > ((n - 1) / 2) ** 2] = 0
    img = Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), a]), "RGBA")
    img = img.resize((px, px), Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _draped(T: np.ndarray, cell: float, W: float, mask: np.ndarray, cv: Canvas, lo: float, hi: float):
    """Strato che segue il terreno (da T+lo a T+hi) solo dentro la maschera:
    strade e acqua in un altro colore, appoggiate sul rilievo."""
    from .parametric3d import _to_mf
    from .photo3d import sheet_mesh
    if not mask.any():
        return None
    lay = sheet_mesh(np.ones_like(T), cell,
                     lambda U, V, D: np.stack([U - W / 2, V - W / 2, T + lo + D * (hi - lo)], -1))
    prism = extrude(mask, float(T.min()) + lo - 1, float(T.max()) + hi + 1, cv)
    return _to_mf(lay) ^ _to_mf(prism)


MAP_BUILDING_SOURCES = [("osm_ms", "OpenStreetMap + Microsoft dove mancano"), ("osm", "Solo OpenStreetMap")]
MAP_MIN_BUILDING_MM2 = 0.6                           # ~0,8 x 0,8 mm: due passate dell'ugello
MAP_SHED_M2 = 15.0                                   # sotto: baracche e box, non si mettono


def _buildings(T: np.ndarray, cell: float, W: float, blds: List[dict], scale: float, exag: float):
    """Edifici appoggiati sul terreno: pianta da OpenStreetMap, altezza vera
    (o tipica) per l'esagerazione scelta. Si tolgono quelli troppo piccoli."""
    mf = _mf()
    n = T.shape[0]
    solids, skipped, enlarged = [], 0, 0
    for b in blds:
        polys = []
        for ring in b["outer"] + b["inner"]:
            pts = [(x * scale, y * scale) for x, y in ring[:-1]]
            if len(pts) >= 3:
                polys.append(pts)
        if not polys:
            continue
        cs = mf.CrossSection(polys, mf.FillRule.EvenOdd).simplify(0.03)
        a = cs.area()
        if a < MAP_MIN_BUILDING_MM2:
            if a / (scale * scale) < MAP_SHED_M2:    # baracche e box: restano fuori
                skipped += 1
                continue
            # casa piccola: la allargo fino a ~0,8 x 0,8 mm invece di toglierla
            grow = (math.sqrt(MAP_MIN_BUILDING_MM2) - math.sqrt(max(a, 1e-6))) / 2
            cs = cs.offset(grow, mf.JoinType.Miter)
            enlarged += 1
        (x0, y0), (x1, y1) = cs.bounds()[:2], cs.bounds()[2:]
        if x1 < -W / 2 or x0 > W / 2 or y1 < -W / 2 or y0 > W / 2:
            continue
        c0 = int(np.clip((x0 + W / 2) / cell, 0, n - 1))
        c1 = int(np.clip((x1 + W / 2) / cell, 0, n - 1))
        r0 = int(np.clip((W / 2 - y1) / cell, 0, n - 1))
        r1 = int(np.clip((W / 2 - y0) / cell, 0, n - 1))
        ground = T[r0:r1 + 1, c0:c1 + 1]
        z0 = float(ground.min()) - 0.3
        top = float(ground.mean()) + max(0.6, b["h"] * scale * exag)
        solids.append(cs.extrude(top - z0).translate((0, 0, z0)))
    if not solids:
        return None, skipped, enlarged
    return mf.Manifold.batch_boolean(solids, mf.OpType.Add), skipped, enlarged


def build_mappa(p: dict, colors: List[str], preview: bool) -> S.Model:
    from .. import maps
    from .parametric3d import _to_mf
    from .photo3d import sheet_mesh
    ctx = _Ctx(0)
    W = float(p["width"])
    km = float(p["size_km"])
    layers = p.get("layers", "terreno")
    if layers == "edifici" and km > maps.MAX_BUILDING_ZONE_M / 1000:
        raise ValueError("Con gli edifici la zona va al massimo da 3 km di lato (meglio 0,5-2 km): "
                         "da più lontano le case verrebbero più piccole dell'ugello.")
    if layers == "terreno":
        cell = 1.0 if preview else 0.4
    else:
        cell = 0.6 if preview else 0.3
    n = max(40, int(W / cell))
    el, name, notes = maps.terrain(p["place"], km, n, n, p.get("center", ""))
    ctx.notes += notes
    scale = W / (km * 1000.0)                       # mm per metro
    z = (el - el.min()) * scale * float(p["exag"])
    zmax = float(p["max_h"])
    if z.max() > zmax:
        z *= zmax / z.max()
        ctx.notes.append(f"Il rilievo è stato schiacciato a {zmax:g} mm di altezza massima.")
    base = float(p["base"])
    T = (base + z).astype(np.float64)
    cellx = W / (n - 1)
    idx = np.zeros(T.shape, np.int64)               # colore di ogni punto per la vista dall'alto
    parts_mf: List[Tuple[str, int, object]] = []
    terrain = _to_mf(sheet_mesh(T, cellx, lambda U, V, D: np.stack([U - W / 2, V - W / 2, D], -1)))
    parts_mf.append((maps.short_name(name) or "Mappa", 0, terrain))
    if layers != "terreno":
        from PIL import Image
        lat, lon, _nm = maps.locate(p["place"], p.get("center", ""))
        cv = Canvas(W, W, cellx, margin=0)
        small = km <= 1.5
        roads, water, rivers = maps.features(lat, lon, km * 1000.0, small_roads=small)
        k = scale

        def to_mm(pts):
            return [(x * k, y * k) for x, y in pts]

        wat = cv.polygons([to_mm(w) for w in water]) if water else cv.blank()
        for wd, pts in rivers:
            wat |= cv.stroke(to_mm(pts), max(1.2, wd * 8.0 * k) if wd >= 3 else max(0.8, 6.0 * k))
        rd = cv.blank()
        for kind, pts in roads:
            if kind in MAP_ROAD_MM:
                rd |= cv.stroke(to_mm(pts), MAP_ROAD_MM[kind])
        wat &= ~rd

        def grid(m):
            return np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize((n, n), Image.NEAREST)) > 127
        bld_mask = cv.blank()
        if layers == "edifici":
            blds, real = maps.buildings(lat, lon, km * 1000.0)
            n_osm, extra = len(blds), []
            if p.get("b_source", "osm_ms") == "osm_ms":
                try:
                    extra = maps.missing_buildings(blds, maps.ms_buildings(lat, lon, km * 1000.0), km * 1000.0)
                except Exception:
                    ctx.notes.append("Non sono riuscito a scaricare gli edifici di Microsoft (serve internet "
                                     "la prima volta): ci sono solo quelli di OpenStreetMap.")
                extra = [dict(b, h=b["h"] if b["h"] > 0 else maps.DEFAULT_BUILDING_H) for b in extra]
                blds = blds + extra
            solid, skipped, enlarged = _buildings(T, cellx, W, blds, scale, float(p.get("b_exag", 2.0)))
            if solid is not None:
                parts_mf.append(("Edifici", 1, solid))
                bld_mask = cv.polygons([to_mm(r) for b in blds for r in b["outer"]])
            if blds:
                ctx.notes.append(f"Edifici da OpenStreetMap: {n_osm}, di cui {real} con l'altezza vera; "
                                 "gli altri hanno un'altezza tipica per il loro tipo.")
                if extra:
                    ctx.notes.append(f"Edifici da Microsoft dove OpenStreetMap non li ha: {len(extra)}, "
                                     "riconosciuti dalle foto satellitari, con l'altezza stimata.")
                    ctx.notes.append(maps.ATTR_MS)
                if enlarged:
                    ctx.notes.append(f"{enlarged} case erano più piccole dell'ugello: le ho allargate quanto basta "
                                     "per stamparle (con una zona più piccola restano in scala).")
                if skipped:
                    ctx.notes.append(f"{skipped} baracche e box sotto i {MAP_SHED_M2:g} m² non ci sono.")
            else:
                ctx.notes.append("In OpenStreetMap non ci sono edifici in questa zona.")
        rd_part = _draped(T, cellx, W, rd, cv, -0.4, 0.5)
        if rd_part is not None:
            parts_mf.append(("Strade", 2, rd_part))
        wat_part = _draped(T, cellx, W, wat, cv, -0.4, 0.2)
        if wat_part is not None:
            parts_mf.append(("Acqua", 3, wat_part))
        idx[grid(wat)] = 3
        idx[grid(rd)] = 2
        idx[grid(bld_mask)] = 1
        if not small:
            ctx.notes.append("Sulle zone oltre 1,5 km metto solo le strade principali: le vie piccole "
                             "verrebbero più sottili dell'ugello.")
        ctx.notes.append(maps.ATTR_BUILDINGS if layers == "edifici" else maps.ATTRIBUTION)
        from .. import maps_local
        local = maps_local.covering_name(maps._bbox(lat, lon, km * 1000.0))
        if local:
            ctx.notes.append(f"Edifici, strade e acqua presi dalla mappa scaricata sul PC ({local}).")
    mf = _mf()
    top = max(float(m.bounding_box()[5]) for _n, _c, m in parts_mf) + 2
    clip = (mf.Manifold.cylinder(top + 2, W / 2, W / 2, 180).translate((0, 0, -1)) if p["shape"] == "tondo"
            else mf.Manifold.cube((W, W, top + 2)).translate((-W / 2, -W / 2, -1)))
    parts = []
    for nm, c, m in parts_mf:
        m = m ^ clip
        if not m.is_empty():
            parts.append(Part(nm, c, _from_mf(m)))
    hi = base + float(z.max())
    ctx.notes.append(f"Base {base:g} mm, cime a {hi:.1f} mm. Stampa con strati da 0,12-0,16 mm: "
                     "i rilievi vengono più morbidi.")
    if layers == "terreno":
        ctx.notes.append(f"Per le cime innevate cambia filamento (bianco) a circa {base + float(z.max()) * 0.75:.1f} mm; "
                         f"per l'acqua stampa i primi {base:g} mm in blu.")
    else:
        ctx.notes.append("Ogni cosa ha il suo pezzo: terreno, edifici, strade e acqua si possono stampare "
                         "in colori diversi; con un colore solo esce comunque in rilievo.")
    png = _map_view(T, cellx, idx, colors, p["shape"] == "tondo")
    return _model(parts, colors, ["Terreno", "Edifici", "Strade", "Acqua"], ctx.notes, None, image_png=png)


S.KINDS["mappa"] = {
    "label": "Mappa in rilievo", "group": "Arredo e luci",
    "desc": "Scrivi un luogo (la tua città, una montagna, un'isola): scarico le quote del terreno e, se "
            "vuoi, strade, acqua ed edifici da OpenStreetMap, e diventa un rilievo 3D da stampare. "
            "Serve internet (o la mappa della nazione scaricata).",
    "colors": [("Terreno", "#8d9f6a"), ("Edifici", "#e9e4da"), ("Strade", "#55575c"), ("Acqua", "#3f7fcf")],
    "fields": [
        _f("place", "Luogo (o coordinate)", "text", "Monte Bianco", max=80),
        _f("center", "Centro della zona", "text", "", max=40, hidden=True),
        _choice("layers", "Cosa metterci sopra", "terreno", MAP_LAYERS),
        _f("size_km", "Lato della zona (km)", "number", 15, min=0.3, max=300, step=0.1),
        _f("width", "Lato del modello (mm)", "number", 120, min=40, max=250, step=5),
        _f("exag", "Esagerazione delle altezze", "number", 1.5, min=1, max=10, step=0.5),
        _f("b_exag", "Altezza degli edifici (esagerazione)", "number", 2, min=1, max=6, step=0.5,
           show_if={"layers": ["edifici"]}),
        _choice("b_source", "Da dove prendere gli edifici", "osm_ms", MAP_BUILDING_SOURCES,
                show_if={"layers": ["edifici"]}),
        _f("max_h", "Altezza massima del rilievo (mm)", "number", 30, min=3, max=80, step=1, advanced=True),
        _f("base", "Spessore della base (mm)", "number", 3, min=1, max=10, step=0.5),
        _choice("shape", "Forma", "quadrato", [("quadrato", "Quadrata"), ("tondo", "Tonda")]),
    ],
}
S.BUILDERS["mappa"] = build_mappa
