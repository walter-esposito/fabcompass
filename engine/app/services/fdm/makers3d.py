"""Generatori da officina e da regalo (2026-12-10, richiesta dell'utente
dopo la ricerca su cosa manca rispetto ai generatori piu' usati). Codice
originale.

Fra le «Idee da stampare»: ingranaggi, orologio da parete, dadi da gioco,
campionario dei filamenti, decorazioni di Natale. Le stesse misure (ruote,
quadrante, sagome) servono anche al laser e alla CNC (laser/ideas.py,
cnc/ideas.py).
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import gears as G
from . import signs3d as S
from .ideas3d import _model
from .parametric3d import _from_mf, _mf, _to_mf, _view
from .signs3d import FONT_FIELD, Canvas, Part, _choice, _Ctx, _f, check_text, dilate, erode, extrude, merge

Pt = Tuple[float, float]

MODULES = [("1", "1 mm (denti piccoli)"), ("1.5", "1,5 mm"), ("2", "2 mm (consigliato)"),
           ("2.5", "2,5 mm"), ("3", "3 mm (denti grandi)")]
QUARTZ_HOLE = 8.3       # foro per il perno del meccanismo al quarzo (8 mm + gioco)


# ------------------------------------------------------------ comuni


def _cs(pts):
    mf = _mf()
    return mf.CrossSection([[(float(x), float(y)) for x, y in pts]])


def _circle(r: float, seg: int = 64):
    return _mf().CrossSection.circle(r, seg)


def _bore_cs(kind: str, d: float):
    """Foro del mozzo: tondo, a D (albero dei motorini) o esagonale (dado)."""
    mf = _mf()
    if kind == "esagono":
        r = d / math.sqrt(3)          # d = misura fra le facce
        return _cs([(r * math.cos(a), r * math.sin(a)) for a in np.radians(np.arange(0, 360, 60))])
    c = _circle(d / 2, 48)
    if kind == "d":
        cut = mf.CrossSection.square((d, d)).translate((d / 2 - d * 0.15, -d / 2))
        c = c - cut
    return c


def _gear_solid(z: int, m: float, th: float, bore: float, bore_kind: str, backlash: float):
    mf = _mf()
    cs = _cs(G.gear_outline(z, m, backlash))
    if bore > 0:
        cs = cs - _bore_cs(bore_kind, bore)
    r, _rb, _ra, rf = G.radii(z, m)
    # alleggerimento: fori tondi nelle ruote grandi
    if rf - bore / 2 > 18:
        rh = (rf - bore / 2) * 0.22
        rc = bore / 2 + (rf - bore / 2) * 0.5
        n = 5 if rf > 40 else 4
        for i in range(n):
            a = 2 * math.pi * i / n
            cs = cs - _circle(rh, 40).translate((rc * math.cos(a), rc * math.sin(a)))
    return cs.extrude(th)


# ------------------------------------------------------------ ingranaggi


def build_ingranaggi(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    mf = _mf()
    m = float(p["module"])
    z1, z2 = int(p["teeth1"]), int(p["teeth2"])
    th = float(p["thickness"])
    bore = float(p["bore"])
    bl = 0.15
    ctx.notes += G.check_pair(z1, z2, m)
    what = p["what"]
    parts: List[Part] = []
    labels = ["Ruota 1", "Ruota 2", "Base con i perni"]
    r1 = G.radii(z1, m)
    if bore >= 2 * r1[3] - 4:
        raise ValueError("Il foro è più grande della ruota piccola: riduci il foro o aumenta i denti.")
    g1 = _gear_solid(z1, m, th, bore, p["bore_kind"], bl)
    parts.append(Part(f"Ruota da {z1} denti", 0, _from_mf(g1)))
    if what in ("coppia", "base"):
        d = G.center_distance(z1, z2, m)
        g2 = _gear_solid(z2, m, th, bore, p["bore_kind"], bl)
        # posate sul piatto lontane fra loro (si montano poi sulla base)
        sep = r1[2] + G.radii(z2, m)[2] + 6
        parts.append(Part(f"Ruota da {z2} denti", 1, _from_mf(g2.translate((sep, 0, 0)))))
        ctx.notes.append(f"Distanza fra i centri: {d:.2f} mm (modulo {m:g} × ({z1} + {z2}) / 2). "
                         f"Rapporto {z2}:{z1} = {z2 / z1:.2f}: la ruota piccola fa {z2 / z1:.2f} giri "
                         "per ogni giro della grande.")
        if what == "base":
            pin_r = bore / 2 - 0.25
            if p["bore_kind"] != "tondo" or pin_r < 1.5:
                raise ValueError("La base con i perni vuole un foro tondo di almeno 4 mm.")
            ra2 = G.radii(z2, m)[2]
            W = r1[2] + d + ra2 + 12
            Hh = 2 * max(r1[2], ra2) + 12
            x0 = -(r1[2] + 6)
            plate = mf.Manifold.cube((W, Hh, 3.0)).translate((x0, -Hh / 2, 0))
            pins = [mf.Manifold.cylinder(th + 1.5, pin_r, pin_r * 0.85, 40).translate((cx, 0, 3.0))
                    for cx in (0.0, d)]
            base = mf.Manifold.batch_boolean([plate] + pins, mf.OpType.Add)
            base = base.translate((0, -(Hh / 2 + max(r1[2], ra2) + 8), 0))
            parts.append(Part("Base con i perni", 2, _from_mf(base)))
            ctx.notes.append("Infila le ruote sui perni della base: girando la piccola, la grande gira al "
                             "contrario. Se girano dure, passa il foro con una punta da trapano.")
    elif what == "cremagliera":
        n = max(4, int(p["rack_teeth"]))
        h = 8.0 + 1.25 * m
        rack = _cs(G.rack_outline(m, n, h, bl)).extrude(th)
        rack = rack.translate((-n * math.pi * m / 2, -(r1[2] + h + m + 8), 0))
        parts.append(Part(f"Cremagliera da {n} denti", 1, _from_mf(rack)))
        ctx.notes.append(f"La cremagliera avanza di {math.pi * m * z1:.1f} mm per ogni giro della ruota.")
        labels = ["Ruota", "Cremagliera", ""]
    ctx.notes.append("Stampa in piano, con il 100% di riempimento per denti robusti (o 4 pareti). "
                     "PETG o PLA vanno bene; un filo di grasso al silicone le fa girare più dolci.")
    view = _view([(pt.color, pt.mesh) for pt in parts], 120)
    return _model(parts, colors, labels, ctx.notes, view)


# ------------------------------------------------------------ orologio


ROMAN = ["XII", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI"]


def clock_face(cv: Canvas, D: float, style: str, face: str, text: str, shape: str
               ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(sagoma, segni in rilievo/incisi, foro) del quadrante, centrato in 0."""
    R = D / 2
    if shape == "quadrato":
        body = cv.rect(-R, -R, R, R, D * 0.06)
    elif shape == "esagono":
        body = cv.polygon([(R * math.cos(a), R * math.sin(a)) for a in np.radians(np.arange(30, 390, 60))])
    else:
        body = cv.ellipse(0, 0, R)
    marks = cv.blank()
    rr = R * (0.80 if shape == "tondo" else 0.78)
    for h in range(12):
        a = math.pi / 2 - h * math.pi / 6
        x, y = rr * math.cos(a), rr * math.sin(a)
        if style == "tacche":
            l, w = (D * 0.07, D * 0.018) if h % 3 == 0 else (D * 0.045, D * 0.012)
            r0 = R * 0.9 - l
            p0 = (r0 * math.cos(a), r0 * math.sin(a))
            p1 = ((r0 + l) * math.cos(a), (r0 + l) * math.sin(a))
            marks |= cv.stroke([p0, p1], w)
        elif style == "punti":
            marks |= cv.circles([(R * 0.86 * math.cos(a), R * 0.86 * math.sin(a), D * (0.022 if h % 3 else 0.034))])
        else:
            lab = ROMAN[h] if style == "romani" else str(12 if h == 0 else h)
            hh = D * (0.085 if style == "romani" else 0.11)
            hh = S.fit_height(lab, face, hh, D * 0.2)
            marks |= cv.text(lab, face, hh, x, y)
    if text.strip():
        t = check_text(text, face, "Scritta")
        hh = S.fit_height(t, face, D * 0.07, D * 0.45)
        marks |= cv.text(t, face, hh, 0, R * 0.33)
    hole = cv.ellipse(0, 0, QUARTZ_HOLE / 2)
    marks &= erode(body, 2.0, cv.cell) & ~cv.ellipse(0, 0, QUARTZ_HOLE / 2 + 6)
    return body, marks, hole


CLOCK_FIELDS = [
    _f("size", "Diametro (mm)", "number", 200, min=120, max=400, step=10),
    _choice("shape", "Forma", "tondo", [("tondo", "Tondo"), ("quadrato", "Quadrato"), ("esagono", "Esagono")]),
    _choice("style", "Numeri", "arabi", [("arabi", "1, 2, 3…"), ("romani", "Romani (XII, III…)"),
                                          ("tacche", "Solo tacche"), ("punti", "Solo punti")]),
    _f("text", "Scritta (facoltativa)", "text", "", max=24),
    _f("face", "Carattere", FONT_FIELD, "pieno"),
]


def build_orologio(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    D = float(p["size"])
    cell = 0.35 if preview else 0.25
    cv = Canvas(D + 4, D + 4, cell)
    body, marks, hole = clock_face(cv, D, p["style"], p["face"], p["text"], p["shape"])
    base = body & ~hole
    th = 3.0
    parts = [Part("Quadrante", 0, extrude(base, 0, th, cv)),
             Part("Numeri", 1, extrude(marks & base, th, th + 0.8, cv))]
    ctx.notes += [
        "Serve un meccanismo al quarzo per orologi da parete (perno da 8 mm, filetto lungo almeno "
        "5 mm) con le lancette: si avvita da dietro con il dado del perno.",
        "Il quadrante è spesso 3 mm: va bene per i meccanismi più comuni. I numeri escono in rilievo di "
        "0,8 mm, nel secondo colore se la stampante è multicolore (o cambia filamento a quell'altezza).",
    ]
    if D > 175:
        ctx.notes.append(f"Un quadrante da {D:.0f} mm non sta su un piatto da 18 cm: scegli una "
                         "stampante più grande, oppure fallo al laser o con la CNC.")
    return _model(parts, colors, ["Quadrante", "Numeri"], ctx.notes, _view_masks(cv, [(0, base), (1, marks & base)]))


# ------------------------------------------------------------ quadrante da polso
# (2026-12-11, richiesta dell'utente). Misure di partenza del movimento piu'
# usato per i «mod» (Seiko NH35/NH36: quadrante da 28,5 mm, data a ore 3).
# Foro centrale e posizione della data non hanno una misura ufficiale
# pubblica: sono campi da correggere con una stampa di prova.

WATCH_TOP = 0.2         # ultimo strato: indici e scritte a filo (o incisi)
WATCH_STYLES = [("bastoncini", "Bastoncini"), ("quattro", "12, 3, 6, 9 e bastoncini"),
                ("romani", "XII, III, VI, IX e bastoncini"), ("punti", "Punti")]
WATCH_DATES = [("no", "Nessuna"), ("3", "A ore 3 (NH35/NH36 normale)"), ("430", "A ore 4 e mezza")]


def _capsule(cv: Canvas, p0: Pt, p1: Pt, w: float) -> np.ndarray:
    """Bastoncino con le punte tonde come sagoma piena (le linee spesse di
    Pillow in obliquo escono a «osso» con le celle grandi del laser)."""
    (x0, y0), (x1, y1) = p0, p1
    a = math.atan2(y1 - y0, x1 - x0)
    r = w / 2
    pts = [(x1 + r * math.cos(a + t), y1 + r * math.sin(a + t)) for t in np.linspace(-math.pi / 2, math.pi / 2, 12)]
    pts += [(x0 + r * math.cos(a + t), y0 + r * math.sin(a + t)) for t in np.linspace(math.pi / 2, 3 * math.pi / 2, 12)]
    return cv.polygon(pts)


def watch_face(cv: Canvas, D: float, style: str, face: str, top: str, bottom: str,
               hole_d: float, date: str, date_r: float
               ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, List[str]]:
    """(disco, indici e scritte, buchi, avvisi) del quadrante da polso, centrato in 0."""
    R = D / 2
    warn: List[str] = []
    body = cv.ellipse(0, 0, R)
    holes = cv.ellipse(0, 0, hole_d / 2)
    date_a = None
    if date in ("3", "430"):
        date_a = 0.0 if date == "3" else -math.pi / 4
        w, h = 2.6, 2.2     # finestra: larga in direzione del raggio, alta di traverso
        ca, sa = math.cos(date_a), math.sin(date_a)
        rect = [(date_r - w / 2, -h / 2), (date_r + w / 2, -h / 2),
                (date_r + w / 2, h / 2), (date_r - w / 2, h / 2)]
        holes |= cv.polygon([(x * ca - y * sa, x * sa + y * ca) for x, y in rect])
    marks = cv.blank()
    r_out = R * 0.88
    for h in range(12):
        a = math.pi / 2 - h * math.pi / 6
        ca, sa = math.cos(a), math.sin(a)
        if date_a is not None and abs(math.remainder(a - date_a, 2 * math.pi)) < 0.2:
            continue        # la finestra della data prende il posto dell'indice
        big = h % 3 == 0
        if style in ("quattro", "romani") and big:
            lab = (["XII", "III", "VI", "IX"] if style == "romani" else ["12", "3", "6", "9"])[h // 3]
            hh = S.fit_height(lab, face, max(3.0, D * 0.11), D * 0.2)
            rr = r_out - hh * 0.62
            marks |= cv.text(lab, face, hh, rr * ca, rr * sa)
        elif style == "punti":
            rd = D * (0.04 if big else 0.028)
            rr = r_out - rd
            marks |= cv.circles([(rr * ca, rr * sa, max(rd, 0.45))])
        else:
            ln = R * (0.2 if big else 0.14)
            wd = max(0.7, D * (0.05 if big else 0.032))
            r0 = r_out - ln
            if big and h == 0 and style == "bastoncini":
                for off in (-0.75, 0.75):   # a ore 12 due bastoncini affiancati
                    ox, oy = off * wd * sa, -off * wd * ca
                    marks |= _capsule(cv, (r0 * ca + ox, r0 * sa + oy), (r_out * ca + ox, r_out * sa + oy), wd)
            else:
                marks |= _capsule(cv, (r0 * ca, r0 * sa), (r_out * ca, r_out * sa), wd)
    for txt, y, campo in ((top, R * 0.38, "Scritta in alto"), (bottom, -R * 0.36, "Scritta in basso")):
        if txt.strip():
            t = check_text(txt, face, campo)
            hh = S.fit_height(t, face, D * 0.075, D * 0.42)
            if hh < 1.6:
                warn.append(f"«{t}» viene alta solo {hh:.1f} mm: con un ugello da 0,4 si legge male. "
                            "Accorciala, o stampa con un ugello da 0,2.")
            marks |= cv.text(t, face, hh, 0, y)
    marks &= erode(body, 0.5, cv.cell) & ~dilate(holes, 0.6, cv.cell)
    return body, marks, holes, warn


# Sfondo del quadrante (2026-12-11, richiesta dell'utente): motivi come
# quelli dei quadranti veri (soleil, guilloché, clous de Paris) o
# un'immagine. I motivi sono linee (polilinee in mm): la stampante le scava
# nell'ultimo strato, il laser le incide a vettori, la CNC le segue con la
# fresa a V. Lo stesso disegno per i tre processi.

WATCH_DECORS = [("liscio", "Liscio"), ("raggi", "Raggi (soleil)"), ("cerchi", "Cerchi concentrici"),
                ("onde", "Onde (guilloché)"), ("quadretti", "Quadretti (clous de Paris)"),
                ("righe", "Righe"), ("immagine", "Un'immagine mia")]
PATTERNS = [k for k, _ in WATCH_DECORS if k not in ("liscio", "immagine")]
DECOR_DENSITY = {"fitto": 0.75, "normale": 1.0, "largo": 1.4}


def _ring(r: float, wob: float = 0.0, k: int = 0, ph: float = 0.0) -> List[Pt]:
    n = max(48, int(2 * math.pi * r / 0.25))
    t = np.linspace(0, 2 * math.pi, n + 1)
    rr = r + wob * np.sin(k * t + ph)
    return list(zip((rr * np.cos(t)).tolist(), (rr * np.sin(t)).tolist()))


def decor_paths(D: float, kind: str, step: float) -> List[List[Pt]]:
    """Linee del motivo su tutto il disco (poi si tagliano con clip_paths)."""
    R = D / 2 + step
    out: List[List[Pt]] = []
    if kind == "raggi":
        r0 = max(2.0, R * 0.12)
        n0 = max(8, int(2 * math.pi * r0 / step))
        lv = max(0, int(math.log2(R / r0)))
        n = n0 * 2 ** lv
        for j in range(n):
            k = next(i for i in range(lv + 1) if j % (2 ** (lv - i)) == 0)
            a = 2 * math.pi * j / n
            r = r0 * 2 ** k
            out.append([(r * math.cos(a), r * math.sin(a)), (R * math.cos(a), R * math.sin(a))])
    elif kind == "cerchi":
        r = step * 1.5
        while r < R:
            out.append(_ring(r))
            r += step
    elif kind == "onde":
        r, i = step * 3.0, 0
        while r < R:
            k = max(6, int(round(2 * math.pi * r / (step * 4.5))))
            out.append(_ring(r, step * 0.28, k, i * 0.35))
            r += step
            i += 1
    elif kind in ("quadretti", "righe"):
        dirs = [45.0, -45.0] if kind == "quadretti" else [90.0]
        s = step * (1.6 if kind == "quadretti" else 1.0)
        for deg in dirs:
            a = math.radians(deg)
            ux, uy = math.cos(a), math.sin(a)
            nx_, ny_ = -uy, ux
            o = -R
            while o <= R:
                out.append([(o * nx_ - R * ux, o * ny_ - R * uy), (o * nx_ + R * ux, o * ny_ + R * uy)])
                o += s
    return out


def clip_paths(paths: List[List[Pt]], allowed: np.ndarray, cv: Canvas, keep: float = 0.2
               ) -> List[List[Pt]]:
    """Pezzi delle linee che cadono dentro la maschera (campionate fitte,
    poi un punto ogni ~keep mm)."""
    out: List[List[Pt]] = []
    ds = cv.cell * 0.7
    for pth in paths:
        pts = np.asarray(pth, float)
        dense = [pts[:1]]
        for p0, p1 in zip(pts[:-1], pts[1:]):
            n = max(1, int(math.ceil(float(np.hypot(*(p1 - p0))) / ds)))
            dense.append(p0 + (p1 - p0) * (np.arange(1, n + 1)[:, None] / n))
        q = np.concatenate(dense)
        cx = np.floor((q[:, 0] + cv.w / 2) / cv.cell).astype(int)
        cy = np.floor((cv.h / 2 - q[:, 1]) / cv.cell).astype(int)
        ok = (cx >= 0) & (cx < cv.nx) & (cy >= 0) & (cy < cv.ny)
        ins = np.zeros(len(q), bool)
        ins[ok] = allowed[cy[ok], cx[ok]]
        edges = np.flatnonzero(np.diff(np.r_[0, ins.astype(np.int8), 0]))
        every = max(1, int(keep / ds))
        for s, e in zip(edges[::2], edges[1::2]):
            if (e - s) * ds < 0.4:
                continue
            idx = list(range(s, e - 1, every)) + [e - 1]
            out.append([(float(q[i, 0]), float(q[i, 1])) for i in idx])
    return out


def draw_paths(cv: Canvas, paths: List[List[Pt]], width: float) -> np.ndarray:
    wp = max(1, int(round(width / cv.cell)))
    r = width / 2 / cv.cell

    def fn(d):
        for pth in paths:
            px = [cv.px(x, y) for x, y in pth]
            d.line(px, fill=255, width=wp, joint="curve")
            for x, y in (px[0], px[-1]):
                d.ellipse([x - r, y - r, x + r, y + r], fill=255)
    return cv.draw(fn)


def image_in_box(cv: Canvas, data: bytes, W: float, H: float, cx: float = 0.0, cy: float = 0.0,
                 what: str = "nell'immagine") -> np.ndarray:
    """Disegno o logo (nero su bianco o PNG trasparente) adattato al
    riquadro W x H centrato in (cx, cy), senza deformarlo."""
    from PIL import Image

    from . import cutout
    ink = cutout.ink_mask(data)
    rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if rows.size == 0:
        raise ValueError(f"{what[0].upper() + what[1:]} non trovo niente di scuro: usa un disegno nero "
                         "su fondo bianco (o un PNG trasparente).")
    ink = ink[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    h, w = ink.shape
    s = min(W / w, H / h)                           # mm per pixel dell'immagine
    W, H = w * s, h * s
    nx, ny = max(1, int(round(W / cv.cell))), max(1, int(round(H / cv.cell)))
    part = np.asarray(Image.fromarray(ink.astype(np.uint8) * 255).resize((nx, ny), Image.BILINEAR)) > 127
    out = cv.blank()
    c0, r0 = (int(round(v)) for v in cv.px(cx - W / 2, cy + H / 2))
    rs, cs_ = slice(max(0, r0), min(cv.ny, r0 + ny)), slice(max(0, c0), min(cv.nx, c0 + nx))
    out[rs, cs_] = part[rs.start - r0:rs.stop - r0, cs_.start - c0:cs_.stop - c0]
    return out


def decor_image(cv: Canvas, D: float, data: bytes) -> np.ndarray:
    """Disegno o logo dentro il giro degli indici: diagonale 0,66 D."""
    from . import cutout
    ink = cutout.ink_mask(data)
    rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if rows.size == 0:
        raise ValueError("Nell'immagine dello sfondo non trovo niente di scuro: usa un disegno nero "
                         "su fondo bianco (o un PNG trasparente).")
    h, w = rows[-1] - rows[0] + 1, cols[-1] - cols[0] + 1
    k = D * 0.66 / math.hypot(w, h)
    return image_in_box(cv, data, w * k, h * k)


def watch_decor(cv: Canvas, D: float, p: dict, body: np.ndarray, marks: np.ndarray,
                holes: np.ndarray, step: float, gap: float, edge: float, img_bytes=None
                ) -> Tuple[List[List[Pt]], np.ndarray]:
    """(linee del motivo, maschera dell'immagine), gia' tenute lontane da
    bordo, indici, scritte, foro e finestra."""
    kind = p.get("decor", "liscio")
    allowed = erode(body, edge, cv.cell) & ~dilate(marks, gap, cv.cell) & ~dilate(holes, gap + 0.3, cv.cell)
    if kind == "immagine":
        data = img_bytes(p, "decor_img") if img_bytes else None
        if not data:
            raise ValueError("Carica l'immagine per lo sfondo.")
        return [], decor_image(cv, D, data) & allowed
    if kind not in PATTERNS:
        return [], cv.blank()
    st = step * DECOR_DENSITY.get(p.get("decor_step", "normale"), 1.0)
    return clip_paths(decor_paths(D, kind, st), allowed, cv), cv.blank()


def decor_fields() -> List[dict]:
    return [
        _choice("decor", "Sfondo", "liscio", WATCH_DECORS),
        _f("decor_img", "Immagine dello sfondo (disegno nero su bianco)", "image", "", assist="disegno",
           required=True, show_if={"decor": ["immagine"]}),
        _choice("decor_step", "Righe del motivo", "normale",
                [("fitto", "Fitte"), ("normale", "Normali"), ("largo", "Larghe")],
                show_if={"decor": PATTERNS}),
    ]


WATCH_BASE_FIELDS = [
    _f("size", "Diametro del quadrante (mm)", "number", 28.5, min=20, max=45, step=0.1),
    _choice("style", "Indici", "bastoncini", WATCH_STYLES),
    _f("top", "Scritta in alto (facoltativa)", "text", "", max=14),
    _f("bottom", "Scritta in basso (facoltativa)", "text", "", max=16),
    _f("face", "Carattere", FONT_FIELD, "pieno"),
    _choice("date", "Finestra della data", "no", WATCH_DATES),
]
WATCH_ADV_FIELDS = [
    _f("hole", "Foro centrale (mm)", "number", 2.5, min=1.2, max=5, step=0.1, advanced=True),
    _f("date_r", "Distanza della finestra dal centro (mm)", "number", 10.8, min=6, max=18, step=0.1,
       advanced=True, show_if={"date": ["3", "430"]}),
]
WATCH_FIELDS = WATCH_BASE_FIELDS + decor_fields() + [
    _choice("marks", "Indici e scritte", "colore", [("colore", "A filo, in un secondo colore"),
                                                   ("incisi", "Incisi (un colore solo)")]),
    _choice("decor_color", "Lo sfondo", "inciso", [("inciso", "Inciso"), ("colore", "Nel colore degli indici")],
            show_if={"marks": ["colore"], "decor": [k for k, _ in WATCH_DECORS if k != "liscio"]}),
    _choice("thickness", "Spessore", "0.6", [("0.6", "0,6 mm (consigliato)"), ("0.8", "0,8 mm"),
                                            ("1.0", "1 mm")], advanced=True),
] + WATCH_ADV_FIELDS


def watch_parts(cv: Canvas, p: dict):
    """watch_face con i campi dell'idea."""
    return watch_face(cv, float(p["size"]), p["style"], p["face"], p.get("top", ""), p.get("bottom", ""),
                      float(p["hole"]), p["date"], float(p.get("date_r", 10.8)))


def build_polso(p: dict, colors: List[str], preview: bool) -> S.Model:
    from .ideas3d import _img

    ctx = _Ctx(0)
    D = float(p["size"])
    cell = 0.05 if preview else 0.03
    cv = Canvas(D + 2, D + 2, cell, margin=2.0)
    body, marks, holes, warn = watch_parts(cv, p)
    lines, img = watch_decor(cv, D, p, body, marks, holes, step=1.3, gap=0.5, edge=0.6,
                             img_bytes=lambda q, k: _img(q, k))
    deco = img | (draw_paths(cv, lines, 0.45) if lines else cv.blank())
    th = float(p["thickness"])
    disc = body & ~holes
    z1 = th - WATCH_TOP
    inlay = p["marks"] == "colore"
    deco_col = inlay and p.get("decor_color") == "colore"
    deco &= disc & ~marks
    top2 = disc & (marks | (deco if deco_col else False))       # secondo colore nell'ultimo strato
    dig = disc & (marks | deco)                                 # tutto quello che non e' quadrante
    plate = _to_mf(extrude(disc, 0, th, cv))
    if dig.any():
        plate = plate - _to_mf(extrude(dig, z1, th + 0.05, cv))
    parts = [Part("Quadrante", 0, _from_mf(plate))]
    if inlay and top2.any():
        parts.append(Part("Indici", 1, extrude(top2, z1, th, cv)))
    ctx.notes += [
        "Il quadrante non ha i piedini: si fissa sul movimento con i bollini biadesivi per quadranti "
        "(«dial dots»), come si fa spesso nei mod.",
        f"È spesso {str(th).replace('.', ',')} mm, più di un quadrante di metallo (circa 0,4): prima di chiudere la cassa "
        "controlla che la lancetta delle ore non lo tocchi. Indici e scritte sono a filo, quindi non "
        "sporgono sotto le lancette.",
        "Il foro centrale e la finestra della data cambiano da un movimento all'altro: stampa prima "
        "una prova, appoggiala sul movimento e correggi le misure fra le impostazioni avanzate.",
        "Stampa a 0,1-0,12 mm per strato se puoi, con la stiratura (ironing) per una faccia liscia. "
        "Un ugello da 0,2 rende le scritte molto più nitide.",
    ]
    if inlay:
        ctx.notes.append("Gli indici sono nell'ultimo strato, nel secondo colore: con un filamento che "
                         "si illumina al buio si leggono anche di notte. Senza stampante multicolore, "
                         "cambia filamento all'ultimo strato.")
    else:
        ctx.notes.append(f"Indici e scritte sono incisi profondi {WATCH_TOP:.1f} mm: puoi riempirli "
                         "con un pennarello a vernice e pulire la superficie.")
    if deco.any() and not deco_col:
        ctx.notes.append("Lo sfondo è inciso nell'ultimo strato (0,2 mm): si vede quando la luce lo "
                         "prende di lato, come i quadranti veri. Con la stiratura attiva resta più netto.")
    if p["date"] == "430":
        ctx.notes.append("Con la finestra a ore 4 e mezza i numeri della data si leggono inclinati: "
                         "è normale nei movimenti montati con la corona a ore 4.")
    ctx.notes += warn
    view = _view_masks(cv, [(0, disc), (1, top2)])
    return _model(parts, colors, ["Quadrante", "Indici"], ctx.notes, view)

def _view_masks(cv: Canvas, layers):
    view = np.full((cv.ny, cv.nx), -1, np.int8)
    for c, m in layers:
        view[m] = c
    return view


# ------------------------------------------------------------ dadi


PIPS = {1: [(0, 0)], 2: [(-1, -1), (1, 1)], 3: [(-1, -1), (0, 0), (1, 1)],
        4: [(-1, -1), (1, -1), (-1, 1), (1, 1)], 5: [(-1, -1), (1, -1), (0, 0), (-1, 1), (1, 1)],
        6: [(-1, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (1, 1)]}
# faccia -> rotazione che porta la normale +z su quella faccia (opposte sommano 7)
FACE_ROT = {1: (0, 0, 0), 6: (180, 0, 0), 2: (90, 0, 0), 5: (-90, 0, 0), 3: (0, 90, 0), 4: (0, -90, 0)}
DICE_SIDES = (4, 6, 8, 10, 12, 20)
DICE_ICONS = [("cuore", "Cuore"), ("stella", "Stella"), ("fiore", "Fiore"), ("luna", "Luna"),
              ("nuvola", "Nuvola"), ("albero", "Albero"), ("casetta", "Casetta"), ("orsetto", "Orsetto"),
              ("cerchio", "Pallino"), ("mia", "Immagine mia")]


def _die_vertices(n: int) -> np.ndarray:
    phi = (1 + 5 ** 0.5) / 2
    if n == 4:
        return np.array([(1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1)], float)
    if n == 6:
        return np.array([(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float)
    if n == 8:
        return np.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)], float)
    if n == 12:
        v = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
        for a in (-1, 1):
            for b in (-1, 1):
                v += [(0, a / phi, b * phi), (a / phi, b * phi, 0), (a * phi, 0, b / phi)]
        return np.array(v, float)
    if n == 20:
        v = []
        for a in (-1, 1):
            for b in (-1, 1):
                v += [(0, a, b * phi), (a, b * phi, 0), (a * phi, 0, b)]
        return np.array(v, float)
    # d10: trapezoedro pentagonale (facce a aquilone piane)
    c = math.cos(math.radians(36))
    h = 0.105
    H = h * (1 + c) / (1 - c)
    v = [(0, 0, H), (0, 0, -H)]
    v += [(math.cos(math.radians(72 * k)), math.sin(math.radians(72 * k)), h) for k in range(5)]
    v += [(math.cos(math.radians(72 * k + 36)), math.sin(math.radians(72 * k + 36)), -h) for k in range(5)]
    return np.array(v, float)


def _die_faces(V: np.ndarray) -> List[Tuple[np.ndarray, float, np.ndarray]]:
    """(normale, distanza dal centro, indici dei vertici) di ogni faccia."""
    from scipy.spatial import ConvexHull
    eq = ConvexHull(V).equations
    faces = []
    for e in eq:
        nrm, d = e[:3], -e[3]
        if any(np.dot(f[0], nrm) > 0.9999 for f in faces):
            continue
        idx = np.flatnonzero(np.abs(V @ nrm - d) < 1e-6)
        faces.append((nrm, d, idx))
    return faces


def _die_numbers(faces) -> List[int]:
    """Numero di ogni faccia: le opposte sommano n+1, come nei dadi veri."""
    n = len(faces)
    num = [0] * n
    k = 1
    for i, (nrm, _d, _ix) in enumerate(faces):
        if num[i]:
            continue
        j = next((j for j, f in enumerate(faces) if not num[j] and j != i and np.dot(f[0], nrm) < -0.9999), None)
        num[i] = k
        if j is not None:
            num[j] = n + 1 - k
        k += 1
    return num


def _frame(nrm: np.ndarray, up: np.ndarray, origin: np.ndarray) -> np.ndarray:
    """Matrice 3x4 che porta il piano xy della faccia (y = «su») sulla faccia."""
    z = nrm / np.linalg.norm(nrm)
    y = up - np.dot(up, z) * z
    y /= np.linalg.norm(y)
    x = np.cross(y, z)
    return np.column_stack([x, y, z, origin])


def _mask_cs(mask: np.ndarray, cv: Canvas):
    from .signs3d import _rects, no_diagonals
    mf = _mf()
    rows, cols = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    if rows.size == 0:
        return None
    ra, ca = int(rows[0]), int(cols[0])
    g = no_diagonals(mask[ra:rows[-1] + 1, ca:cols[-1] + 1])
    sq = []
    for c0, c1, r0, r1 in _rects(g):
        x0 = (ca + c0) * cv.cell - cv.w / 2
        y1 = cv.h / 2 - (ra + r1) * cv.cell
        sq.append(mf.CrossSection.square(((c1 - c0) * cv.cell, (r1 - r0) * cv.cell)).translate((x0, y1)))
    return mf.CrossSection.batch_boolean(sq, mf.OpType.Add).offset(0.01, mf.JoinType.Miter)


def _fit_cs(cs, W: float, H: float, cx: float = 0.0, cy: float = 0.0):
    """Ridimensiona il disegno 2D perché stia nel riquadro W x H centrato in (cx, cy)."""
    (x0, y0, x1, y1) = cs.bounds()
    w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    k = min(W / w, H / h)
    return cs.translate((-(x0 + x1) / 2, -(y0 + y1) / 2)).scale((k, k)).translate((cx, cy))


def _die_label(text: str, W: float, H: float, cx: float = 0.0, cy: float = 0.0, underline: bool = False):
    from .kitcard import _text_cs
    mf = _mf()
    cs = _text_cs(text, 0, 0, 10.0)
    if cs is None:
        return None
    if underline:                                   # 6 e 9 con la lineetta sotto
        (x0, y0, x1, y1) = cs.bounds()
        bar = mf.CrossSection.square(((x1 - x0) * 0.8, 1.2)).translate((x0 + (x1 - x0) * 0.1, y0 - 2.6))
        cs = cs + bar
    return _fit_cs(cs, W, H, cx, cy)


def _die_icon(p: dict, i: int, W: float, H: float, img_bytes=None):
    from .ideas3d import _shape
    name = p.get(f"icon{i}", "cuore")
    cv = Canvas(12, 12, 0.05, margin=1)
    if name == "mia":
        data = img_bytes(p, f"img{i}") if img_bytes and p.get(f"img{i}") else None
        if not data:
            raise ValueError(f"Faccia {i}: carica l'immagine (un disegno scuro su fondo chiaro).")
        mask = image_in_box(cv, data, 10, 10, 0, 0, f"nell'immagine della faccia {i}")
    else:
        mask = _shape(cv, name, 10)
    cs = _mask_cs(mask, cv)
    return None if cs is None else _fit_cs(cs, W, H)


def _face_mark(p: dict, sides: int, i: int, ri: float, img_bytes=None):
    """Segno 2D della faccia i (1..sides), centrato in 0, «su» = +y."""
    mf = _mf()
    kind = p["kind"]
    if kind == "puntini" and sides == 6:             # come il dado di prima: s = ri / 0,38
        k = ri * 0.26 / 0.38
        pr = ri * 0.09 / 0.38
        return mf.CrossSection.batch_boolean(
            [mf.CrossSection.circle(pr, 32).translate((x * k, y * k)) for x, y in PIPS[i]], mf.OpType.Add)
    if kind == "scritte":
        label = p.get(f"face{i}", "").strip()
        if not label:
            return None
        t = check_text(label, "pieno", f"Faccia {i}").upper()
        if sides == 6:                                # misure del dado di prima
            from .kitcard import _text_cs
            s = ri / 0.38
            return _text_cs(t, 0, 0, min(s * 0.5, s * 0.75 / max(1, len(t)) * 1.6))
        return _die_label(t, ri * 1.45, ri * (0.9 if len(t) <= 2 else 0.6))
    if kind == "immagini":
        return _die_icon(p, i, ri * 1.3, ri * 1.3, img_bytes)
    t = str(i)
    return _die_label(t, ri * 1.3, ri * 0.95, underline=sides >= 8 and t in ("6", "9"))


def build_dado(p: dict, colors: List[str], preview: bool, img_bytes=None) -> S.Model:
    from .ideas3d import _img
    img_bytes = img_bytes or (lambda q, key: _img(q, key))
    ctx = _Ctx(0)
    mf = _mf()
    sides = int(p.get("sides", "6"))
    s = float(p["size"])
    seg = 24 if preview else 40
    depth = max(0.8, s * 0.05)
    V = _die_vertices(sides)
    faces = _die_faces(V)
    r_in = faces[0][1]
    scale = (s / 4 if sides == 4 else s / 2) / r_in
    V = V * scale
    faces = [(nrm, d * scale, ix) for nrm, d, ix in faces]
    R = s / 2 if sides != 4 else s / 4                 # distanza centro-facce
    r = s * (0.12 if sides == 6 else 0.07 if sides == 4 else 0.05)
    shrink = (R - r) / R
    body = mf.Manifold.batch_hull([mf.Manifold.sphere(r, seg).translate(tuple(v * shrink)) for v in V])
    marks = []
    if sides == 6:
        for n in range(1, 7):
            cs = _face_mark(p, 6, n, s * 0.5 - r, img_bytes)
            if cs is None:
                continue
            marks.append(cs.extrude(depth + 0.01).translate((0, 0, R - depth)).rotate(FACE_ROT[n]))
        bottom = np.array([0, 0, -1.0])
    else:
        nums = _die_numbers(faces) if sides != 4 else list(range(1, 5))
        for fi, (nrm, d, ix) in enumerate(faces):
            P = V[ix] * shrink
            c = P.mean(axis=0)
            c = c + (d - np.dot(c, nrm)) * nrm      # sul piano della faccia
            # «su»: verso la punta per il d10, verso un vertice per gli altri
            far = P[np.argmax(np.linalg.norm(P - c, axis=1))] if sides == 10 else P[np.argmax(P @ np.array([0.13, 0.29, 0.95]))]
            u = (far - c) / np.linalg.norm(far - c)
            w = np.cross(nrm, u)
            P2 = P[np.argsort([math.atan2(np.dot(q - c, w), np.dot(q - c, u)) for q in P])]
            ri = min(np.linalg.norm(np.cross(b - a, a - c)) / np.linalg.norm(b - a)
                     for a, b in zip(P2, np.roll(P2, -1, axis=0)))
            if sides == 4:
                # tre numeri per faccia, ognuno verso il suo vertice: si legge quello in alto
                vi = [k for k in range(4) if k in set(ix.tolist())]
                for k in vi:
                    q = V[k] * shrink
                    cs = _die_label(str(k + 1), ri * 0.75, ri * 0.6, 0, ri * 0.95)
                    marks.append(cs.extrude(depth + 0.01).translate((0, 0, -depth)).transform(_frame(nrm, q - c, c)))
                continue
            n = nums[fi]
            cs = _face_mark(p, sides, n, ri, img_bytes)
            if cs is None:
                continue
            marks.append(cs.extrude(depth + 0.01).translate((0, 0, -depth)).transform(_frame(nrm, far - c, c)))
        hi = max(range(len(faces)), key=lambda k: (nums[k] if sides != 4 else -k))
        bottom = faces[hi][0]
    if not marks:
        raise ValueError("Scrivi almeno una faccia.")
    allm = mf.Manifold.batch_boolean(marks, mf.OpType.Add)
    inlay = body ^ allm
    body = body - allm
    # posato su una faccia: la normale della faccia «bottom» va verso -z
    b = bottom / np.linalg.norm(bottom)
    tgt = np.array([0, 0, -1.0])
    ax = np.cross(b, tgt)
    if np.linalg.norm(ax) < 1e-9:
        Rm = np.eye(3) if np.dot(b, tgt) > 0 else np.diag([1.0, -1.0, -1.0])
    else:
        ax /= np.linalg.norm(ax)
        a = math.acos(max(-1.0, min(1.0, float(np.dot(b, tgt)))))
        K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
        Rm = np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K
    M = np.column_stack([Rm, np.zeros(3)])
    body, inlay = body.transform(M), inlay.transform(M)
    z0 = body.bounding_box()[2]
    body, inlay = body.translate((0, 0, -z0)), inlay.translate((0, 0, -z0))
    parts = [Part("Dado", 0, _from_mf(body)), Part("Segni", 1, _from_mf(inlay))]
    ctx.notes.append("Con due colori i segni escono pieni e a filo; con un colore solo restano incisi "
                     "(puoi ripassarli con un pennarello o lo smalto).")
    if p["kind"] == "puntini" and sides != 6:
        ctx.notes.append("I puntini ci sono solo sul dado a 6 facce: qui ho messo i numeri.")
    if sides == 4:
        ctx.notes.append("Nel dado a 4 facce vale il numero che sta in alto, sulla punta: è ripetuto sulle tre facce che vedi.")
    elif p["kind"] in ("puntini", "numeri"):
        ctx.notes.append(f"Le facce opposte sommano {sides + 1}, come nei dadi veri.")
        if sides >= 8:
            ctx.notes.append("Il 6 e il 9 hanno una lineetta sotto, per non confonderli.")
    if sides == 20 and s < 24:
        ctx.notes.append("Il dado a 20 facce ha facce piccole: da 24-30 mm i segni si leggono meglio.")
    ctx.notes.append("Stampa con il dado appoggiato su una faccia, com'è sul piatto: niente supporti.")
    view = _view([(0, parts[0].mesh), (1, parts[1].mesh)], s * 1.6)
    return _model(parts, colors, ["Dado", "Segni"], ctx.notes, view)


# ------------------------------------------------------------ campionario


def build_campionario(p: dict, colors: List[str], preview: bool) -> S.Model:
    ctx = _Ctx(0)
    W, H = 75.0, 40.0
    cell = 0.2
    cv = Canvas(W + 4, H + 4, cell)
    x0, y0 = -W / 2, -H / 2
    card = cv.rect(x0, y0, x0 + W, y0 + H, 4)
    hole = cv.ellipse(x0 + 7, y0 + H - 7, 2.6)
    face = p["face"]
    name = check_text(p["name"], face, "Nome")
    l2 = " · ".join(t for t in (p["brand"].strip(), p["temp"].strip()) if t)
    ink = cv.blank()
    if name:
        ink |= cv.text(name, face, S.fit_height(name, face, 8, W - 22), x0 + W / 2 + 4, y0 + H - 9)
    if l2:
        t2 = check_text(l2, face, "Marca e temperatura")
        ink |= cv.text(t2, face, S.fit_height(t2, face, 5, W - 10), 0, y0 + H - 19)
    # gradini di spessore: si vede come cambia il colore con lo spessore
    steps = [0.4, 0.8, 1.2, 1.6, 2.0]
    sw = (W - 8) / len(steps)
    meshes = []
    base_th = 2.4
    top = card & ~hole
    lower = cv.blank()
    for i, t in enumerate(steps):
        r = cv.rect(x0 + 4 + i * sw, y0 + 4, x0 + 4 + (i + 1) * sw, y0 + 14) & top
        meshes.append(extrude(r, 0, t, cv))
        lower |= r
    rest = top & ~lower
    meshes.append(extrude(rest & ~ink, 0, base_th, cv))
    if p["text_mode"] == "rilievo":
        meshes.append(extrude(ink & rest, 0, base_th + 0.6, cv))
    else:
        meshes.append(extrude(ink & rest, 0, base_th - 0.6, cv))
    for i, t in enumerate(steps):
        lab = f"{t:.1f}".replace(".", ",")
        x = x0 + 4 + (i + 0.5) * sw
        m = cv.text(lab, "pieno", 2.6, x, y0 + 17.5) & rest & ~ink
        meshes.append(extrude(m, base_th, base_th + 0.4, cv))
    parts = [Part("Tessera", 0, merge(meshes))]
    ctx.notes.append("Stampa una tessera per ogni bobina, con il suo filamento: i gradini da 0,4 a 2 mm "
                     "mostrano quanto è trasparente il colore. Il foro serve per tenerle in un anello.")
    return _model(parts, colors, ["Tessera"], ctx.notes, _view_masks(cv, [(0, top)]))


# ------------------------------------------------------------ decorazioni di Natale


def snowflake(cv: Canvas, R: float, seed: int) -> np.ndarray:
    """Fiocco di neve a 6 braccia, diverso per ogni numero."""
    rng = random.Random(seed)
    arm: List[Tuple[Pt, Pt, float]] = [((0.0, 0.0), (R, 0.0), R * 0.09)]
    for _ in range(rng.randint(2, 4)):
        t = rng.uniform(0.3, 0.85)
        ln = R * rng.uniform(0.18, 0.4) * (1 - t * 0.5)
        ang = math.radians(rng.choice((45, 55, 60)))
        w = R * rng.uniform(0.05, 0.08)
        base = (R * t, 0.0)
        for sg in (1, -1):
            arm.append((base, (base[0] + ln * math.cos(ang), sg * ln * math.sin(ang)), w))
    m = cv.ellipse(0, 0, R * 0.2)
    for k in range(6):
        a = math.pi / 2 + k * math.pi / 3           # un braccio in alto: ci va l'occhiello
        ca, sa = math.cos(a), math.sin(a)
        for (x0, y0), (x1, y1), w in arm:
            m |= cv.stroke([(x0 * ca - y0 * sa, x0 * sa + y0 * ca), (x1 * ca - y1 * sa, x1 * sa + y1 * ca)], w)
    return m


def ornament_shape(cv: Canvas, shape: str, size: float, seed: int = 1) -> np.ndarray:
    R = size / 2
    if shape == "pallina":
        return cv.ellipse(0, -R * 0.08, R * 0.92) | cv.rect(-R * 0.18, R * 0.7, R * 0.18, R * 0.98, 1)
    if shape == "stella":
        return cv.polygon(S.star_pts(0, 0, R, 5, 0.45))
    if shape == "albero":
        return (cv.polygon([(0, R), (R * 0.75, -R * 0.55), (-R * 0.75, -R * 0.55)])
                | cv.rect(-R * 0.14, -R, R * 0.14, -R * 0.5))
    if shape == "fiocco":
        return snowflake(cv, R, seed)
    if shape == "cuore":
        t = np.linspace(0, 2 * math.pi, 200)
        k = size / 34.0
        return cv.polygon(list(zip(16 * np.sin(t) ** 3 * k,
                                   (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t)
                                    - np.cos(4 * t) + 2.5) * k)))
    return cv.ellipse(0, 0, R)


def ornament_hole(cv: Canvas, body: np.ndarray, r: float = 2.0) -> Tuple[np.ndarray, np.ndarray]:
    """Occhiello in cima (anello pieno attorno al foro), sull'asse della
    forma e appoggiato al punto piu' alto di quell'asse: nel cuore sta
    nell'incavo, nel fiocco sulla punta del braccio. Prima si prendeva la
    riga piu' alta della forma e il suo centro, che nel cuore e nel fiocco
    cade nel vuoto fra due punte: l'occhiello restava staccato (2026-12-11)."""
    cols = np.flatnonzero(body.any(axis=0))
    cx_px = (cols[0] + cols[-1]) / 2 if cols.size else cv.nx / 2
    band = max(1, int(round(0.8 / cv.cell)))
    c = int(round(cx_px))
    rows = np.flatnonzero(body[:, max(0, c - band):c + band + 1].any(axis=1))
    top_row = int(rows[0]) if rows.size else int(np.flatnonzero(body.any(axis=1))[0])
    x = cx_px * cv.cell - cv.w / 2
    y = cv.h / 2 - top_row * cv.cell + r + 0.6     # l'anello entra 1,6 mm nella forma
    ring = cv.ellipse(x, y, r + 2.2)
    hole = cv.ellipse(x, y, r)
    return ring, hole


ORNAMENT_SHAPES = [("pallina", "Pallina"), ("stella", "Stella"), ("albero", "Alberello"),
                   ("fiocco", "Fiocco di neve"), ("cuore", "Cuore")]


ORNAMENT_TH = 3.0
ORNAMENT_FACE = 0.6     # a testa in giu': nome a filo nei primi 3 strati


ORNAMENT_MIN_INK = 3.0     # mm: sotto, lettere e disegni non si leggono piu'


def fit_in_shape(cv: Canvas, inside: np.ndarray, render, target_y: float, what: str) -> np.ndarray:
    """Mette il nome (o il disegno) tutto dentro la forma. render(s, cy) da'
    la maschera in scala s (1 = misura piena) con il riferimento in (0, cy).
    Si misura l'inchiostro vero a s=1, poi si cerca la scala piu' grande
    (al massimo 1) per cui il suo rettangolo sta dentro `inside`, nella
    posizione piu' vicina a target_y. Prima stava sempre a -0,05 della
    grandezza e con la larghezza fissa: andava bene solo nella pallina, nel
    cuore, nella stella e nell'alberello usciva dal bordo e restava
    tagliato (2026-12-13)."""
    ref = render(1.0, 0.0)
    if not ref.any():
        return ref
    x0, y0, x1, y1 = S.bbox(ref, cv)
    off = (y0 + y1) / 2
    c = int(round(cv.nx / 2))                       # colonna di x = 0
    right_part, left_part = inside[:, c:], inside[:, :c][:, ::-1]

    def run(a: np.ndarray) -> np.ndarray:
        full = a.all(axis=1)
        first = np.argmin(a, axis=1)
        return np.where(full, a.shape[1], first) * cv.cell

    right, left = run(right_part), run(left_part)
    for s in np.arange(1.0, 0.0, -0.02):
        h = (y1 - y0) * s
        if h < ORNAMENT_MIN_INK:
            break
        ok = (left >= -x0 * s + cv.cell) & (right >= x1 * s + cv.cell)
        n = int(math.ceil(h / cv.cell)) + 2
        if ok.sum() < n:
            continue
        win = np.lib.stride_tricks.sliding_window_view(ok, n).all(axis=1)
        starts = np.flatnonzero(win)
        if starts.size == 0:
            continue
        centers = cv.h / 2 - (starts + n / 2) * cv.cell
        cy = float(centers[np.argmin(np.abs(centers - target_y))])
        return render(float(s), cy - off * s) & inside
    raise ValueError(f"{what} non entra in questa forma: accorcialo, scegli una forma più larga "
                     "o una grandezza maggiore.")


def ornament_ink(cv: Canvas, p: dict, body: np.ndarray, size: float, img_bytes=None) -> np.ndarray:
    """Nome o disegno al centro della decorazione (niente nel fiocco di neve)."""
    if p["shape"] == "fiocco":
        return cv.blank()
    inside = erode(body, 1.5, cv.cell)
    if p.get("content", "nome") == "immagine":
        data = img_bytes(p, "image") if img_bytes else None
        if not data:
            raise ValueError("Carica il disegno da mettere sulla decorazione.")
        return fit_in_shape(cv, inside, lambda s, cy: image_in_box(
            cv, data, size * 0.55 * s, size * 0.45 * s, 0, cy, "nel disegno"), -size * 0.05, "Il disegno")
    txt = p["text"].strip()
    if not txt:
        return cv.blank()
    face = p["face"]
    t = check_text(txt, face, "Nome")
    hh = S.fit_height(t, face, size * 0.2, size * 0.62)
    return fit_in_shape(cv, inside, lambda s, cy: cv.text(t, face, hh * s, 0, cy), -size * 0.05, "Il nome")


def build_decorazione(p: dict, colors: List[str], preview: bool) -> S.Model:
    from .ideas3d import _img

    ctx = _Ctx(0)
    size = float(p["size"])
    cell = 0.2
    cv = Canvas(size + 18, size + 18, cell)
    body = ornament_shape(cv, p["shape"], size, int(p["seed"]))
    ring, hole = ornament_hole(cv, body)
    body = (body | ring) & ~hole
    ink = ornament_ink(cv, p, body, size, img_bytes=lambda q, k: _img(q, k))
    th = ORNAMENT_TH
    if p.get("side") == "giu" and ink.any():
        # stampata a testa in giu': il nome sta sul piatto, a filo e liscio.
        # Visto da sotto e' a specchio: fliplr specchia attorno al centro
        # della tela (le forme sono simmetriche, il nome e' centrato in x=0)
        mink = np.fliplr(ink) & body
        plate = _to_mf(extrude(body, 0, th, cv)) - _to_mf(extrude(mink, -0.05, ORNAMENT_FACE, cv))
        parts = [Part("Decorazione", 0, _from_mf(plate)),
                 Part("Nome", 1, extrude(mink, 0, ORNAMENT_FACE, cv))]
        ctx.notes.append("Si stampa a testa in giù: il nome (o il disegno) è sul lato del piatto, a filo, "
                         "liscio come la superficie del piatto (lucida o ruvida). Con due colori esce "
                         "nell'altro colore; con un colore solo resta inciso. Nel file è a specchio: "
                         "girata, si legge dritto.")
    else:
        parts = [Part("Decorazione", 0, extrude(body, 0, th, cv))]
        if ink.any():
            parts.append(Part("Nome", 1, extrude(ink, th, th + 0.8, cv)))
        ctx.notes.append("Con due colori il nome esce in rilievo nell'altro colore. Per averlo "
                         "piatto e liscio scegli «a testa in giù».")
    ctx.notes.insert(0, "Passa un nastrino nel foro in cima.")
    if p["shape"] == "fiocco":
        ctx.notes.append("Ogni «variante» dà un fiocco di neve diverso: provane qualcuna.")
    return _model(parts, colors, ["Decorazione", "Nome"], ctx.notes, _view_masks(cv, [(0, body), (1, ink)]))


NOT_FLAKE = ["pallina", "stella", "albero", "cuore"]


def ornament_content_fields(text_default: str, face_default: str) -> List[dict]:
    return [
        _choice("content", "Al centro", "nome",
                [("nome", "Un nome o una scritta"), ("immagine", "Un disegno o un logo")],
                show_if={"shape": NOT_FLAKE}),
        _f("text", "Nome (facoltativo)", "text", text_default, max=12,
           show_if={"shape": NOT_FLAKE, "content": ["nome"]}),
        _f("image", "Disegno (nero su bianco)", "image", "", assist="disegno", required=True,
           show_if={"shape": NOT_FLAKE, "content": ["immagine"]}),
    ]


NEW_KINDS: Dict[str, dict] = {
    "ingranaggi": {
        "label": "Ingranaggi", "group": "Officina",
        "desc": "Ruote dentate che ingranano davvero (profilo a evolvente): una ruota, una coppia con la "
                "base e i perni per vederle girare, o ruota e cremagliera.",
        "colors": [("Ruota 1", "#e07a5f"), ("Ruota 2", "#3d85c6"), ("Base", "#9aa5b1")],
        "fields": [
            _choice("what", "Cosa stampare", "base",
                    [("ruota", "Una ruota"), ("coppia", "Due ruote che ingranano"),
                     ("base", "Due ruote con la base e i perni"), ("cremagliera", "Ruota e cremagliera")]),
            _choice("module", "Modulo (grandezza dei denti)", "2", MODULES),
            _f("teeth1", "Denti della ruota piccola", "number", 12, min=8, max=80, step=1),
            _f("teeth2", "Denti della ruota grande", "number", 24, min=8, max=120, step=1,
               show_if={"what": ["coppia", "base"]}),
            _f("rack_teeth", "Denti della cremagliera", "number", 10, min=4, max=40, step=1,
               show_if={"what": ["cremagliera"]}),
            _f("thickness", "Spessore (mm)", "number", 8, min=3, max=30, step=1),
            _f("bore", "Foro centrale (mm, 0 = nessuno)", "number", 5, min=0, max=30, step=0.5),
            _choice("bore_kind", "Forma del foro", "tondo",
                    [("tondo", "Tondo"), ("d", "A D (albero dei motorini)"), ("esagono", "Esagonale (per un dado)")],
                    advanced=True),
        ],
    },
    "orologio": {
        "label": "Orologio da parete", "group": "Arredo e luci",
        "desc": "Quadrante con numeri, tacche o punti in rilievo e una scritta, con il foro per un "
                "meccanismo al quarzo da 8 mm.",
        "colors": [("Quadrante", "#f4f1ea"), ("Numeri", "#222222")],
        "fields": CLOCK_FIELDS,
    },
    "polso": {
        "label": "Quadrante per orologio da polso", "group": "Arredo e luci",
        "desc": "Quadrante sottile per un orologio da polso (di serie 28,5 mm, per i movimenti NH35/NH36) "
                "con indici, scritte, uno sfondo a raggi, onde o quadretti (o una tua immagine) e la finestra "
                "della data.",
        "colors": [("Quadrante", "#1c2833"), ("Indici", "#f4f1ea")],
        "fields": WATCH_FIELDS,
    },
    "dado": {
        "label": "Dado da gioco", "group": "Giochi",
        "desc": "Un dado da 4, 6, 8, 10, 12 o 20 facce con puntini, numeri, le tue parole o piccole "
                "immagini, con i segni pieni in un secondo colore.",
        "colors": [("Dado", "#f4f1ea"), ("Segni", "#c62828")],
        "fields": [
            _choice("sides", "Facce", "6", [(str(n), f"{n} facce") for n in DICE_SIDES]),
            _f("size", "Misura (mm, da faccia a faccia)", "number", 20, min=12, max=40, step=1),
            _choice("kind", "Sulle facce", "puntini", [("puntini", "Puntini (solo 6 facce)"), ("numeri", "Numeri"),
                                                       ("scritte", "Parole mie"), ("immagini", "Piccole immagini")]),
            *[_f(f"face{i}", f"Faccia {i}", "text", str(i), max=6,
                 show_if={"kind": ["scritte"], "sides": [str(n) for n in DICE_SIDES if n >= i]})
              for i in range(1, 21)],
            *[f for i in range(1, 21) for f in (
                _choice(f"icon{i}", f"Faccia {i}", DICE_ICONS[(i - 1) % 9][0], DICE_ICONS,
                        show_if={"kind": ["immagini"], "sides": [str(n) for n in DICE_SIDES if n >= i]}),
                _f(f"img{i}", f"Immagine della faccia {i}", "image", "",
                   show_if={"kind": ["immagini"], f"icon{i}": ["mia"],
                            "sides": [str(n) for n in DICE_SIDES if n >= i]}))],
        ],
    },
    "campionario": {
        "label": "Campionario dei filamenti", "group": "Officina",
        "desc": "Una tessera per ogni bobina con nome, marca e temperatura, e cinque gradini di "
                "spessore per vedere quanto è trasparente il colore.",
        "colors": [("Tessera", "#3d85c6")],
        "fields": [
            _f("name", "Nome del filamento", "text", "PLA Blu", max=20),
            _f("brand", "Marca (facoltativa)", "text", "", max=16),
            _f("temp", "Temperatura (facoltativa)", "text", "210°C", max=10),
            _choice("text_mode", "Scritta", "rilievo", [("rilievo", "In rilievo"), ("incisa", "Incisa")]),
            _f("face", "Carattere", FONT_FIELD, "pieno"),
        ],
    },
    "decorazione": {
        "label": "Decorazione di Natale", "group": "Stencil e decorazioni",
        "desc": "Pallina, stella, alberello, cuore o fiocco di neve da appendere, con un nome o un disegno "
                "nell'altro colore: in rilievo, oppure piatto e liscio stampandola a testa in giù.",
        "colors": [("Decorazione", "#c62828"), ("Nome", "#f4f1ea")],
        "fields": [
            _choice("shape", "Forma", "pallina", ORNAMENT_SHAPES),
            *ornament_content_fields("Giulia", "arrotondato"),
            _choice("side", "Come stamparla", "su",
                    [("su", "Nome in rilievo, sopra"),
                     ("giu", "A testa in giù: nome piatto e liscio, sul lato del piatto")],
                    show_if={"shape": NOT_FLAKE}),
            _f("size", "Grandezza (mm)", "number", 70, min=40, max=140, step=5),
            _f("face", "Carattere", FONT_FIELD, "arrotondato", show_if={"shape": NOT_FLAKE, "content": ["nome"]}),
            _f("seed", "Variante del fiocco", "number", 1, min=1, max=999, step=1, show_if={"shape": ["fiocco"]}),
        ],
    },
}

S.KINDS.update(NEW_KINDS)
S.BUILDERS.update({"ingranaggi": build_ingranaggi, "orologio": build_orologio, "polso": build_polso,
                   "dado": build_dado,
                   "campionario": build_campionario, "decorazione": build_decorazione})
