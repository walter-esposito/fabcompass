"""Idee da stampare (2026-11-20): sagoma dalla foto, formine per biscotti,
timbri, portafoto, vasi e portapenne, scatole con coperchio, medagliette
per animali, lampada litofania. Codice originale di FabCompass.

Usano il motore di signs3d (tela a pixel, extrude chiuso, prism) e si
registrano nelle sue tabelle KINDS/BUILDERS: l'API e l'interfaccia sono
quelle della scheda "Idee da stampare".
"""

from __future__ import annotations

import base64
import io
import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from . import cutout
from . import photo3d
from . import signs3d as S
from .signs3d import (Canvas, Model, Part, _choice, _Ctx, _f, FONT_FIELD, bbox, check_text,
                      dilate, erode, extrude, fill_holes, is_thin, merge, prism, star_pts,
                      text_width)

Mesh = Tuple[np.ndarray, np.ndarray]


def _img(p: dict, key: str = "image") -> bytes:
    b = p.get(key) or ""
    if not b:
        raise ValueError("Carica un'immagine (passo 2).")
    try:
        return base64.b64decode(b, validate=False)
    except Exception:
        raise ValueError("Immagine non valida.") from None


def _move(m: Mesh, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0) -> Mesh:
    v, f = m
    if len(f) == 0:
        return m
    v = v.copy()
    v[:, 0] += dx
    v[:, 1] += dy
    v[:, 2] += dz
    return v, f


def _mask_to_canvas(cv: Canvas, mask: np.ndarray, w: float, h: float,
                    cx: float = 0.0, cy: float = 0.0) -> np.ndarray:
    """Una maschera (righe dall'alto) messa sulla tela larga w e alta h mm,
    centrata in (cx, cy)."""
    nx, ny = max(1, int(round(w / cv.cell))), max(1, int(round(h / cv.cell)))
    im = Image.fromarray(mask.astype(np.uint8) * 255, "L").resize((nx, ny), Image.BILINEAR)
    small = np.asarray(im) > 127
    out = cv.blank()
    c0, r0 = cv.px(cx - w / 2, cy + h / 2)
    c0, r0 = int(round(c0)), int(round(r0))
    out[r0:r0 + ny, c0:c0 + nx] = small[:max(0, min(ny, cv.ny - r0)), :max(0, min(nx, cv.nx - c0))]
    return out


def _labels_to_canvas(cv: Canvas, lab: np.ndarray, w: float, h: float) -> np.ndarray:
    nx, ny = max(1, int(round(w / cv.cell))), max(1, int(round(h / cv.cell)))
    im = Image.fromarray(lab.astype(np.uint8), "L").resize((nx, ny), Image.NEAREST)
    out = np.zeros((cv.ny, cv.nx), np.uint8)
    c0, r0 = cv.px(-w / 2, h / 2)
    c0, r0 = int(round(c0)), int(round(r0))
    out[r0:r0 + ny, c0:c0 + nx] = np.asarray(im)[:max(0, min(ny, cv.ny - r0)), :max(0, min(nx, cv.nx - c0))]
    return out


def _smooth(m: np.ndarray, mm: float, cell: float) -> np.ndarray:
    """Toglie peli e fessure piu' piccoli di mm (apertura + chiusura)."""
    m = dilate(erode(m, mm / 2, cell), mm / 2, cell)
    return erode(dilate(m, mm / 2, cell), mm / 2, cell)


def _model(parts: List[Part], colors: List[str], labels: List[str], notes: List[str],
           view: Optional[np.ndarray] = None, **kw) -> Model:
    meshes = [p.mesh for p in parts if len(p.mesh[1])]
    v = np.concatenate([m[0] for m in meshes])
    lo, hi = v.min(0), v.max(0)
    return Model(parts, colors, labels, float(hi[0] - lo[0]), float(hi[1] - lo[1]),
                 float(hi[2] - lo[2]), notes, view=view, **kw)


def _view_from(cv: Canvas, layers: Sequence[Tuple[int, np.ndarray]]) -> np.ndarray:
    view = np.full((cv.ny, cv.nx), -1, np.int8)
    for c, m in layers:
        view[m] = c
    return view


# ================================================================== sagoma

def build_sagoma(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    mask, rgb, how = cutout.subject_mask(_img(p), "persona" if p["subject"] == "persona" else "auto")
    mask, rgb = cutout.crop_to(mask, rgb)
    if how == "sfondo":
        ctx.notes.append("Non ho potuto usare il ritaglio automatico: ho stimato lo sfondo dai "
                         "bordi. Se il ritaglio non va, usa una foto con lo sfondo uniforme.")
    H = p["height"]
    W = H * mask.shape[1] / mask.shape[0]
    if W > S.MAX_SIDE:
        raise ValueError(f"La sagoma verrebbe larga {W:.0f} mm: scegli un'altezza minore.")
    if p["palette"] == "foto":
        # bordo e retro bianchi (come un adesivo) + 3 colori presi dalla foto
        pal = np.vstack([[[255.0, 255.0, 255.0]], cutout.palette(rgb, mask, 3)])
        cols = cutout.hex_colors(pal)
        auto = True
    else:
        pal = cutout.parse_hex(colors)
        cols = list(colors)
        auto = False
    lab = cutout.quantize(rgb, pal)
    cell = 0.3 if preview else 0.15
    margin = 50.0
    cv = Canvas(W + 6, H + 2 * margin, cell)
    ctx.cell = cell
    subj = _smooth(_mask_to_canvas(cv, mask, W, H), 0.8, cell)
    labels_cv = _labels_to_canvas(cv, lab, W, H)
    border = fill_holes(dilate(subj, 1.6, cell)) if p["fill"] == "si" else dilate(subj, 1.6, cell)
    x0, y0, x1, y1 = bbox(border, cv)
    # piede che entra nella base: largo quanto il fondo della figura
    band = border & cv.rect(-W, y0, W, y0 + 8)
    bx0, _b, bx1, _t = bbox(band, cv)
    tab_w = max(15.0, min(50.0, bx1 - bx0))
    tcx = (bx0 + bx1) / 2
    tab = cv.rect(tcx - tab_w / 2, y0 - 7, tcx + tab_w / 2, y0 + 1)
    figure = border | tab
    T, top = 3.0, 0.6
    parts = [Part("Retro e bordo", 0, extrude(figure, 0, T - top, cv))]
    face_layers = []
    top_mask = figure & ~subj
    for c in range(4):
        m = subj & (labels_cv == c)
        if c == 0:
            m = m | top_mask
        if m.any():
            face_layers.append((c, m))
    for c, m in face_layers:
        parts.append(Part(f"Colore {c + 1}", c, extrude(m, T - top, T, cv)))
    thin = [c for c, m in face_layers if c and is_thin(m, cell)]
    if thin:
        ctx.notes.append("I dettagli più piccoli della foto (sotto 0,8 mm) si perdono: è "
                         "normale. Con una sagoma più alta si vedono meglio.")
    # base con la fessura (pezzo a parte, sotto la figura)
    bw = max(tab_w + 30, 0.6 * (x1 - x0), 50.0)
    bd, bh = 26.0, 10.0
    bcy = y0 - 7 - 8 - bd / 2
    base = cv.rect(tcx - bw / 2, bcy - bd / 2, tcx + bw / 2, bcy + bd / 2, 6)
    slot = cv.rect(tcx - tab_w / 2 - 0.3, bcy + 2 - (T + 0.35) / 2,
                   tcx + tab_w / 2 + 0.3, bcy + 2 + (T + 0.35) / 2)
    parts.append(Part("Base", 0, merge([extrude(base, 0, bh - 7, cv),
                                        extrude(base & ~slot, bh - 7, bh, cv)])))
    name = check_text(p["name"], p["face"], "Nome sulla base")
    if name:
        lh = S.fit_height(name, p["face"], 6.0, bw - 10)
        tm = cv.text(name, p["face"], lh, tcx, bcy - bd / 2 + 2.5 + lh / 2) & erode(base, 1, cell)
        parts.append(Part("Nome", 3, extrude(tm, bh, bh + 0.6, cv)))
    else:
        tm = cv.blank()
    view = _view_from(cv, [(0, figure), (0, base)] + face_layers + [(3, tm)])
    ctx.notes.append("La sagoma si stampa sdraiata; poi infila il piedino nella fessura "
                     "della base.")
    return _model(parts, cols, ["Retro e bordo", "Colore 2", "Colore 3", "Colore 4"],
                  ctx.notes, view, auto_colors=auto, sizes={"width": round(W, 1)})


# ================================================================= formine

def _shape(cv: Canvas, name: str, S_: float) -> np.ndarray:
    r = S_ / 2
    if name == "cuore":
        t = np.linspace(0, 2 * math.pi, 200)
        x = 16 * np.sin(t) ** 3
        y = 13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)
        k = S_ / 34.0
        return cv.polygon(list(zip(x * k, (y + 2.5) * k)))
    if name == "stella":
        m = cv.polygon(star_pts(0, -0.05 * S_, r * 1.02, 5, 0.5))
        return dilate(erode(m, 1.5, cv.cell), 1.5, cv.cell)
    if name == "fiore":
        cs = [(0.3 * r * math.cos(a), 0.3 * r * math.sin(a), 0.42 * r)
              for a in np.radians(np.arange(0, 360, 60) + 90)]
        return cv.circles(cs + [(0, 0, 0.45 * r)])
    if name == "nuvola":
        return cv.circles([(-0.5 * r, -0.15 * r, 0.42 * r), (0, 0.15 * r, 0.55 * r),
                           (0.5 * r, -0.12 * r, 0.42 * r)]) | cv.rect(-0.5 * r, -0.57 * r, 0.5 * r, -0.1 * r)
    if name == "albero":
        tri = [[(-w * r, y0 * r), (w * r, y0 * r), (0, y1 * r)] for w, y0, y1 in
               ((0.95, -0.55, 0.05), (0.75, -0.2, 0.55), (0.55, 0.2, 1.0))]
        return cv.polygons(tri) | cv.rect(-0.15 * r, -1.0 * r, 0.15 * r, -0.5 * r)
    if name == "casetta":
        return cv.rect(-0.7 * r, -r, 0.7 * r, 0.15 * r) | cv.polygon(
            [(-0.95 * r, 0.1 * r), (0.95 * r, 0.1 * r), (0, r)])
    if name == "orsetto":
        return cv.circles([(0, -0.1 * r, 0.75 * r), (-0.6 * r, 0.55 * r, 0.3 * r),
                           (0.6 * r, 0.55 * r, 0.3 * r)])
    if name == "luna":
        return cv.ellipse(0, 0, r) & ~cv.ellipse(0.42 * r, 0.25 * r, 0.8 * r)
    return cv.ellipse(0, 0, r)


def build_formina(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    S_ = p["size"]
    cell = 0.2 if preview else 0.1
    cv = Canvas(S_ * 1.4 + 12, S_ * 1.4 + 12, cell)
    if p["source"] == "forma":
        m = _shape(cv, p["shape"], S_)
    elif p["source"] == "parola":
        word = check_text(p["word"], p["face"], "Parola")
        if not word:
            raise ValueError("Scrivi la parola o la lettera.")
        h = S.fit_height(word, p["face"], S_, S_ * 1.4)
        m = cv.text(word, p["face"], h, 0, 0)
    else:
        mask, _rgb, _how = cutout.subject_mask(_img(p), "auto")
        mask, _rgb = cutout.crop_to(mask, _rgb)
        k = S_ / max(mask.shape)
        m = _mask_to_canvas(cv, mask, mask.shape[1] * k, mask.shape[0] * k)
    # niente dettagli che una formina non puo' tagliare (< 2 mm)
    m = fill_holes(_smooth(m, 2.0, cell)) if p["source"] != "parola" else _smooth(m, 1.2, cell)
    if not m.any():
        raise ValueError("La forma è troppo piccola: aumenta la misura.")
    H = p["height"]
    low = dilate(m, 0.6, cell) & ~erode(m, 0.6, cell)
    sharp = dilate(m, 0.4, cell) & ~erode(m, 0.4, cell)
    flange = dilate(m, 4.6, cell) & ~erode(m, 0.6, cell)
    parts = [Part("Formina", 0, merge([extrude(flange, 0, 1.6, cv),
                                       extrude(low, 1.6, H - 3, cv),
                                       extrude(sharp, H - 3, H, cv)]))]
    narrow = m & ~dilate(erode(m, 2.5, cell), 2.5, cell)
    if narrow.sum() * cell * cell > 30:
        ctx.notes.append("Alcune parti sono strette (meno di 5 mm): l'impasto può restare "
                         "attaccato. Ingrandisci la formina o scegli una forma più semplice.")
    ctx.notes.append("Stampala così (bordo largo sul piatto): per usarla capovolgila e premi sul "
                     "bordo largo. Usa PLA o PETG per alimenti e lavala a mano.")
    return _model(parts, colors, ["Formina"], ctx.notes, _view_from(cv, [(0, flange | low)]))


# ================================================================== timbro

def build_timbro(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    W = p["width"]
    cell = 0.1
    cv = Canvas(W + 10, W + 10, cell)
    face = p["face"]
    if p["source"] == "testo":
        l1 = check_text(p["text"], face, "Scritta")
        l2 = check_text(p["text2"], face, "Seconda riga")
        if not l1:
            raise ValueError("Scrivi la scritta del timbro.")
        inner = W * (0.72 if p["shape"] == "cerchio" else 0.86)
        h1 = S.fit_height(l1, face, W * 0.22, inner)
        h2 = S.fit_height(l2, face, h1 * 0.6, inner) if l2 else 0
        gap = 0.35 * h1 if l2 else 0
        tot = h1 + gap + h2
        ink = cv.text(l1, face, h1, 0, tot / 2 - h1 / 2)
        if l2:
            ink |= cv.text(l2, face, h2, 0, -tot / 2 + h2 / 2)
        cw, ch = inner, tot
    else:
        im = cutout.ink_mask(_img(p))
        rows, cols = np.flatnonzero(im.any(1)), np.flatnonzero(im.any(0))
        if rows.size == 0:
            raise ValueError("Nel logo non c'è niente di scuro da stampare.")
        im = im[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        k = W * 0.8 / max(im.shape)
        cw, ch = im.shape[1] * k, im.shape[0] * k
        ink = _mask_to_canvas(cv, im, cw, ch)
    if p["shape"] == "cerchio":
        plate = cv.ellipse(0, 0, W / 2)
    else:
        ph = max(ch + 8, 14.0)
        plate = cv.rect(-W / 2, -ph / 2, W / 2, ph / 2, 2.5)
    if p["border"] == "si":
        ring = erode(plate, 1.0, cell)
        ink |= ring & ~erode(ring, 1.2, cell)
    ink &= erode(plate, 0.8, cell)
    ink = np.fliplr(ink)                      # a specchio: sulla carta si legge dritto
    if is_thin(ink, cell):
        ctx.notes.append("Alcune linee sono più sottili di 0,8 mm: nel timbro verrebbero "
                         "male. Ingrandisci il timbro o usa lettere più grosse.")
    T = 4.0
    peg = 8.0
    sock = cv.rect(-(peg + 0.4) / 2, -(peg + 0.4) / 2, (peg + 0.4) / 2, (peg + 0.4) / 2)
    parts = [Part("Timbro", 0, merge([extrude(plate & ~sock, 0, 2.5, cv), extrude(plate, 2.5, T, cv)])),
             Part("Rilievo", 1, extrude(ink, T, T + 1.5, cv))]
    # manico a parte: pomello sul piatto, gambo, piolo quadrato da incollare
    x0, y0, x1, y1 = bbox(plate, cv)
    hr = max(9.0, min(16.0, 0.3 * W))
    hx = x1 + hr + 6
    cv2 = Canvas(2 * hr + 4, 2 * hr + 4, 0.2)
    knob = cv2.ellipse(0, 0, hr)
    stem = cv2.ellipse(0, 0, max(5.5, 0.55 * hr))
    pg = cv2.rect(-peg / 2, -peg / 2, peg / 2, peg / 2)
    handle = merge([extrude(knob, 0, 6, cv2), extrude(stem, 6, 24, cv2), extrude(pg, 24, 26.2, cv2)])
    parts.append(Part("Manico", 0, _move(handle, hx)))
    ctx.notes.append("Incolla il piolo del manico nel foro quadrato dietro al timbro. "
                     "La scritta è a specchio apposta: sulla carta si legge dritta.")
    view = _view_from(cv, [(0, plate), (1, np.fliplr(ink))])
    return _model(parts, colors, ["Timbro e manico", "Rilievo"], ctx.notes, view)


# ============================================================== portafoto

PHOTO_SIZES = {"10x15": (100, 150), "9x13": (90, 130), "13x18": (130, 180), "10x10": (100, 100)}


def build_portafoto(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    pw, ph = PHOTO_SIZES[p["photo"]]
    if p["orient"] == "orizzontale":
        pw, ph = ph, pw
    b = p["border"]
    W, H = pw + 2 * b, ph + 2 * b
    if max(W, H) > S.MAX_SIDE:
        ctx.notes.append(f"La cornice misura {W:.0f} x {H:.0f} mm: controlla che stia sul piatto.")
    cell = 0.3 if preview else 0.2
    cv = Canvas(W, H, cell)
    outer = cv.rect(-W / 2, -H / 2, W / 2, H / 2, min(8.0, b / 2))
    window = cv.rect(-pw / 2 + 3, -ph / 2 + 3, pw / 2 - 3, ph / 2 - 3, 1)
    pocket = cv.rect(-pw / 2 - 0.5, -ph / 2 - 0.5, pw / 2 + 0.5, ph / 2 + 0.5)
    back_open = cv.rect(-pw / 2 + 5, -ph / 2 + 5, pw / 2 - 5, ph / 2 - 5, 1)
    face = p["face"]
    deco = cv.blank()
    txt = check_text(p["text"], face, "Scritta")
    if txt:
        lh = S.fit_height(txt, face, min(0.55 * b, 12.0), W - 2 * b)
        deco |= cv.text(txt, face, lh, 0, -H / 2 + b / 2)
    if p["deco"] != "nessuna":
        s = min(0.5 * b, 10.0)
        for sx in (-1, 1):
            for sy in (-1, 1):
                cx, cy = sx * (W / 2 - b / 2), sy * (H / 2 - b / 2)
                if p["deco"] == "stelle":
                    deco |= cv.polygon(star_pts(cx, cy, s / 2, 5, 0.5))
                else:
                    k = s / 34.0
                    t = np.linspace(0, 2 * math.pi, 120)
                    hx = 16 * np.sin(t) ** 3 * k + cx
                    hy = (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t) + 2.5) * k + cy
                    deco |= cv.polygon(list(zip(hx, hy)))
    deco &= erode(outer & ~window, 1.0, cell)
    # davanti sul piatto: decorazioni intarsiate nei primi strati, a specchio
    mdeco = np.fliplr(deco)
    front = outer & ~window
    parts = [Part("Cornice", 0, merge([extrude(front & ~mdeco, 0, 0.6, cv),
                                       extrude(front, 0.6, 2.0, cv),
                                       extrude(outer & ~pocket, 2.0, 3.2, cv),
                                       extrude(outer & ~back_open, 3.2, 4.8, cv)]))]
    if mdeco.any():
        parts.append(Part("Scritta e decorazioni", 1, extrude(mdeco, 0, 0.6, cv)))
    # supporto inclinato a parte, stampato DENTRO la finestra della cornice
    # (vuota da parte a parte): accanto, con la torre di spurgo dei colori,
    # il piatto non bastava ("conflitto con la torre" in OrcaSlicer)
    slot = 4.8 + 1.4
    tilt = math.radians(15)
    sw = min(50.0, pw - 10 - 6)
    depth_max = ph - 10 - 6
    yb = 5 + slot
    back_h = min(0.45 * H, (depth_max - yb - 8) / math.sin(tilt) if depth_max > yb + 8 else 0.0)
    back_h = max(25.0, min(back_h, 70.0))
    sd = min(yb + 30, depth_max)
    stand = merge([
        prism([(0, 0), (sd, 0), (sd, 3), (0, 3)], -sw / 2, sw / 2),
        prism([(0, 0), (5, 0), (5, 10), (0, 10)], -sw / 2, sw / 2),
        prism([(yb, 2.5), (yb + back_h * math.sin(tilt), 3 + back_h * math.cos(tilt)),
               (yb + back_h * math.sin(tilt) + 6, 3 + back_h * math.cos(tilt)),
               (sd, 2.5)], -sw / 2, sw / 2),
    ])
    sv = stand[0]
    stand = _move(stand, 0, -(sv[:, 1].max() + sv[:, 1].min()) / 2)
    parts.append(Part("Supporto", 0, stand))
    ctx.notes.append("La cornice si stampa a faccia in giù (davanti liscio). Per mettere la "
                     "foto piegala appena e infilala dal retro sotto i bordini.")
    view = _view_from(cv, [(0, front), (1, deco)])
    return _model(parts, colors, ["Cornice", "Scritta e decorazioni"], ctx.notes, view)


# ================================================================ vasi

def _profile(name: str, t: np.ndarray) -> np.ndarray:
    if name == "bombato":
        return 0.7 + 0.3 * np.sin(np.pi * t)
    if name == "cono":
        return 0.62 + 0.38 * t
    if name == "clessidra":
        return 1.0 - 0.3 * np.sin(np.pi * t)
    return np.ones_like(t)


def build_vaso(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    H, D = p["height"], p["diameter"]
    R = D / 2
    n = int(p["waves"])
    pat = p["pattern"]
    twist = math.radians(p["twist"])
    nth = 360 if not preview else 180
    nz = max(8, int(H / (0.8 if not preview else 2.0)))
    th = np.linspace(0, 2 * math.pi, nth, endpoint=False)
    zs = np.linspace(0, H, nz + 1)

    def radius(z: np.ndarray, off: float = 0.0) -> np.ndarray:
        t = (z / H)[:, None]
        r = R * _profile(p["shape"], t)
        ang = th[None, :] + twist * t
        if pat == "onde":
            r = r * (1 + 0.07 * np.cos(n * ang))
        elif pat == "sfaccettato":
            seg = 2 * math.pi / n
            r = r * math.cos(math.pi / n) / np.cos(np.mod(ang, seg) - seg / 2)
        elif pat == "righe":
            r = r * (1 + 0.035 * np.sign(np.cos(n * ang)) * (np.abs(np.cos(n * ang)) ** 0.3))
        return r - off

    def ring(z, r):
        return np.stack([r * np.cos(th)[None, :], r * np.sin(th)[None, :],
                         np.broadcast_to(z[:, None], r.shape)], -1)

    O = ring(zs, radius(zs))                           # (nz+1, nth, 3)
    verts = [O.reshape(-1, 3)]
    tris = []

    def idx(k, j, base, nth=nth):
        return base + k * nth + (j % nth)

    nzz = nz + 1
    for k in range(nz):
        for j in range(nth):
            a, b = idx(k, j, 0), idx(k, j + 1, 0)
            c, d = idx(k + 1, j + 1, 0), idx(k + 1, j, 0)
            tris += [(a, b, c), (a, c, d)]
    nv = nzz * nth
    bottom_c = nv
    verts.append(np.array([[0, 0, 0]]))
    nv += 1
    for j in range(nth):
        tris.append((bottom_c, idx(0, j + 1, 0), idx(0, j, 0)))
    vase = p["kind"] == "vaso"
    if vase:
        top_c = nv
        verts.append(np.array([[0, 0, H]]))
        nv += 1
        for j in range(nth):
            tris.append((top_c, idx(nz, j, 0), idx(nz, j + 1, 0)))
    else:
        wall, floor = p["wall"], 2.0
        zi = np.linspace(floor, H, max(4, nz) + 1)
        I = ring(zi, radius(zi, wall))
        ib = nv
        verts.append(I.reshape(-1, 3))
        nk = len(zi)
        nv += nk * nth
        for k in range(nk - 1):
            for j in range(nth):
                a, b = idx(k, j, ib), idx(k, j + 1, ib)
                c, d = idx(k + 1, j + 1, ib), idx(k + 1, j, ib)
                tris += [(a, c, b), (a, d, c)]       # verso l'asse
        for j in range(nth):                          # bordo in alto
            o0, o1 = idx(nz, j, 0), idx(nz, j + 1, 0)
            i0, i1 = idx(nk - 1, j, ib), idx(nk - 1, j + 1, ib)
            tris += [(o0, o1, i1), (o0, i1, i0)]
        fc = nv
        verts.append(np.array([[0, 0, floor]]))
        nv += 1
        for j in range(nth):                          # fondo interno
            tris.append((fc, idx(0, j, ib), idx(0, j + 1, ib)))
        if float(radius(zi, wall).min()) < 3:
            raise ValueError("Le pareti sono troppo spesse per questo diametro.")
    v = np.concatenate(verts)
    f = np.array(tris, np.int64)
    if S.signed_volume((v, f)) < 0:
        f = f[:, ::-1].copy()
    parts = [Part("Vaso" if vase else "Portapenne", 0, (v, f))]
    ps: Dict[str, str] = {}
    if vase:
        ps = {"spiral_mode": "1", "wall_loops": "1", "top_shell_layers": "0",
              "bottom_shell_layers": "4", "sparse_infill_density": "0%"}
        ctx.notes.append("Si stampa in «modalità vaso»: una sola parete continua, veloce e "
                         "senza giunture (la imposto io). Non è a tenuta d'acqua garantita: "
                         "per i fiori freschi metti dentro un bicchiere.")
    # vista dall'alto: sagoma della bocca
    cv = Canvas(2.4 * R, 2.4 * R, 0.25)
    top = radius(np.array([H]))[0]
    poly = list(zip(top * np.cos(th), top * np.sin(th)))
    view = _view_from(cv, [(0, cv.polygon(poly))])
    return _model(parts, colors, ["Vaso"], ctx.notes, view, process_set=ps)


# ================================================================ scatole

def build_scatola(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    W, D, H = p["width"], p["depth"], p["height"]
    wall, floor, r = 2.0, 2.0, p["radius"]
    nx, ny = int(p["cols"]), int(p["rows"])
    lid = p["lid"] == "si"
    cell = 0.3 if preview else 0.2
    gap = 12.0
    cv = Canvas(2 * W + gap + 10, D, cell)
    bx = -(W + gap) / 2           # centro della scatola
    lx = (W + gap) / 2            # centro del coperchio
    outer = cv.rect(bx - W / 2, -D / 2, bx + W / 2, D / 2, r)
    inner = cv.rect(bx - W / 2 + wall, -D / 2 + wall, bx + W / 2 - wall, D / 2 - wall, max(0.0, r - wall))
    walls = outer & ~inner
    div = cv.blank()
    iw, idp = W - 2 * wall, D - 2 * wall
    for i in range(1, nx):
        x = bx - iw / 2 + i * iw / nx
        div |= cv.rect(x - 0.8, -idp / 2, x + 0.8, idp / 2)
    for i in range(1, ny):
        y = -idp / 2 + i * idp / ny
        div |= cv.rect(bx - iw / 2, y - 0.8, bx + iw / 2, y + 0.8)
    div &= inner
    div_h = H - 5.5 if lid else H - 1
    parts = [Part("Scatola", 0, merge([extrude(outer, 0, floor, cv), extrude(walls, floor, H, cv),
                                       extrude(div, floor, max(floor + 2, div_h), cv)]))]
    view_l = [(0, outer)]
    if lid:
        louter = cv.rect(lx - W / 2, -D / 2, lx + W / 2, D / 2, r)
        c = 0.3                                     # gioco fra coperchio e scatola
        lin = cv.rect(lx - W / 2 + wall + c, -D / 2 + wall + c, lx + W / 2 - wall - c,
                      D / 2 - wall - c, max(0.0, r - wall - c))
        lip = lin & ~erode(lin, 1.6, cell)
        face = p["face"]
        txt = check_text(p["text"], face, "Scritta sul coperchio")
        tm = mt = cv.blank()
        if txt:
            lh = S.fit_height(txt, face, min(0.3 * D, 16.0), W - 10)
            tm = cv.text(txt, face, lh, lx, 0) & erode(louter, 2, cell)
            # coperchio stampato capovolto: scritta a specchio. fliplr specchia
            # attorno al centro della tela (x -> -x): si disegna in -lx
            mt = np.fliplr(cv.text(txt, face, lh, -lx, 0)) & erode(louter, 2, cell)
        parts.append(Part("Coperchio", 1, merge([extrude(louter & ~mt, 0, 0.6, cv),
                                                 extrude(louter, 0.6, 2.0, cv),
                                                 extrude(lip, 2.0, 5.0, cv)])))
        if mt.any():
            parts.append(Part("Scritta", 2, extrude(mt, 0, 0.6, cv)))
        view_l += [(1, louter), (2, tm)]
        ctx.notes.append("Il coperchio si stampa capovolto: la scritta è sul lato del piatto, "
                         "liscia e a filo.")
    view_l[0] = (0, walls | div)        # dall'alto: pareti e scomparti
    return _model(parts, colors, ["Scatola", "Coperchio", "Scritta"], ctx.notes,
                  _view_from(cv, view_l))


# ============================================================ medagliette

def build_medaglietta(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    Sz = p["size"]
    cell = 0.1 if not preview else 0.15
    cv = Canvas(Sz * 1.8, Sz * 1.4, cell)
    shp = p["shape"]
    if shp == "osso":
        w, h = Sz * 1.7, Sz * 0.72
        r = h * 0.33
        body = cv.rect(-w / 2 + r, -h * 0.27, w / 2 - r, h * 0.27) | cv.circles(
            [(-w / 2 + r, h / 2 - r, r), (-w / 2 + r, -h / 2 + r, r),
             (w / 2 - r, h / 2 - r, r), (w / 2 - r, -h / 2 + r, r)])
        hole_c = (-w / 2 + r * 0.9, 0.0)
        txt_w, txt_h, txt_cy = w - 4 * r, h * 0.5, 0.0
        # dietro c'e' piu' posto: dal foro alla punta destra
        bl, br = hole_c[0] + 2.2 + 2.5, w / 2 - 2.5
        back_w, back_cx = br - bl, (bl + br) / 2
    elif shp == "cuore":
        t = np.linspace(0, 2 * math.pi, 200)
        k = Sz / 32.0
        body = cv.polygon(list(zip(16 * np.sin(t) ** 3 * k,
                                   (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t)
                                    - np.cos(4 * t) + 2.5) * k)))
        hole_c = (0.0, Sz * 0.28)
        txt_w, txt_h, txt_cy = Sz * 0.62, Sz * 0.28, -Sz * 0.05
    elif shp == "scudo":
        r = Sz / 2
        body = cv.polygon([(-r, r), (r, r), (r, 0), (0, -1.15 * r), (-r, 0)])
        body = dilate(erode(body, 2, cell), 2, cell)
        hole_c = (0.0, r - 4.0)
        txt_w, txt_h, txt_cy = Sz * 0.75, Sz * 0.3, -Sz * 0.05
    else:
        body = cv.ellipse(0, 0, Sz / 2)
        hole_c = (0.0, Sz / 2 - 4.0)
        txt_w, txt_h, txt_cy = Sz * 0.78, Sz * 0.3, -Sz * 0.04
    if shp != "osso":
        back_w, back_cx = txt_w * 1.1, 0.0
    hole = cv.circles([(hole_c[0], hole_c[1], 2.2)])
    keep = dilate(hole, 1.8, cell)
    face = p["face"]
    name = check_text(p["name"], face, "Nome")
    if not name:
        raise ValueError("Scrivi il nome dell'animale.")
    lh = S.fit_height(name, face, txt_h, txt_w)
    front = cv.text(name, face, lh, 0, txt_cy)
    if p["paw"] == "si" and shp != "osso":
        pr = lh * 0.35
        py = txt_cy - lh / 2 - pr * 1.6
        front |= cv.circles([(0, py - pr * 0.3, pr * 0.75), (-pr * 0.95, py + pr * 0.6, pr * 0.32),
                             (-pr * 0.32, py + pr * 1.0, pr * 0.32), (pr * 0.32, py + pr * 1.0, pr * 0.32),
                             (pr * 0.95, py + pr * 0.6, pr * 0.32)])
    phone = check_text(p["phone"], face, "Telefono")
    back = cv.blank()
    if phone:
        ph = S.fit_height(phone, face, txt_h * 0.7, back_w)
        back = cv.text(phone, face, ph, back_cx, txt_cy)
    safe = erode(body, 1.2, cell) & ~keep
    front &= safe
    back = np.fliplr(back & safe)             # sul lato del piatto, a specchio
    T = 3.2
    body_h = body & ~hole
    parts = [Part("Medaglietta", 0, merge([extrude(body_h & ~back, 0, 0.6, cv),
                                           extrude(body_h, 0.6, T - 0.6, cv),
                                           extrude(body_h & ~front, T - 0.6, T, cv)]))]
    if back.any():
        parts.append(Part("Telefono (dietro)", 1, extrude(back, 0, 0.6, cv)))
    parts.append(Part("Nome", 1, extrude(front, T - 0.6, T, cv)))
    if is_thin(front, cell) or is_thin(back, cell):
        ctx.notes.append("Alcune lettere sono più sottili di 0,8 mm: scegli una medaglietta più "
                         "grande o un carattere più pieno.")
    ctx.notes.append("Scritte a filo su entrambi i lati: non si consumano. Il telefono è sul "
                     "retro (stampato sul piatto).")
    return _model(parts, colors, ["Medaglietta", "Scritte"], ctx.notes,
                  _view_from(cv, [(0, body_h), (1, front)]))


# ================================================================ lampada

def _crop_aspect(data: bytes, aspect_h_over_w: float, fill: bool = True) -> bytes:
    """Foto adattata al cilindro: fill = riempi (taglia i bordi), altrimenti
    intera al centro e il resto bianco (in controluce: chiaro)."""
    im = cutout.load_image(data).convert("RGB")
    w, h = im.size
    if not fill:
        H = h
        W = int(round(H / aspect_h_over_w))
        if W < w:                              # foto piu' larga del cilindro
            W, H = w, int(round(w * aspect_h_over_w))
        bg = Image.new("RGB", (W, H), (255, 255, 255))
        bg.paste(im, ((W - w) // 2, (H - h) // 2))
        buf = io.BytesIO()
        bg.save(buf, "PNG")
        return buf.getvalue()
    if h / w > aspect_h_over_w:
        nh = int(w * aspect_h_over_w)
        im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    else:
        nw = int(h / aspect_h_over_w)
        im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def build_lampada(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    D, H = p["diameter"], p["height"]
    circ = math.pi * D
    frame = 3.0
    data = _crop_aspect(_img(p), (H - 2 * frame) / circ, p["fit"] == "riempi")
    lp = photo3d.LithoParams(shape="cilindro", width=circ, min_t=0.8, max_t=3.0, frame=frame)
    r = photo3d.build_lithophane(data, lp, preview=preview)
    litho = merge(r["meshes"])
    R = D / 2
    Rout = R + lp.max_t + 5
    bh = 20.0
    cell = 0.3 if preview else 0.2
    cv = Canvas(2 * Rout, 2 * Rout, cell)
    disk = cv.ellipse(0, 0, Rout)
    pocket = cv.ellipse(0, 0, 20.5)
    groove = cv.ellipse(0, 0, R + lp.max_t + 0.5) & ~cv.ellipse(0, 0, R - 0.5)
    slabs = [extrude(disk, 0, 2, cv)]
    if p["led"] == "usb":
        chan = cv.rect(0, -4, Rout + 2, 4)
        slabs += [extrude(disk & ~pocket & ~chan, 2, 9, cv), extrude(disk & ~pocket, 9, bh - 3, cv)]
        ctx.notes.append("Dal lato della base esce un canale per il cavo USB della lucina.")
    else:
        slabs += [extrude(disk & ~pocket, 2, bh - 3, cv)]
    slabs.append(extrude(disk & ~pocket & ~groove, bh - 3, bh, cv))
    base = _move(merge(slabs), R + lp.max_t + Rout + 10)
    parts = [Part("Litofania", 0, litho), Part("Base", 1, base)]
    ctx.notes.append("Stampa la litofania in bianco: strati da 0,12 mm e riempimento al 100% "
                     "(li imposto io). Poi appoggiala nella scanalatura della base e metti "
                     "una candelina LED (Ø 38–40 mm) al centro. Mai candele vere.")
    if 2 * (R + lp.max_t + Rout + 10) > S.MAX_SIDE:
        ctx.notes.append("Litofania e base insieme sono larghe: se non stanno sul piatto, "
                         "stampale in due volte.")
    return _model(parts, colors, ["Litofania", "Base"], ctx.notes, None,
                  process_set=photo3d.litho_process(), image_png=r["light_png"])


# ================================================================= schema

HANG = S.HANG
FACE = _f("face", "Carattere", FONT_FIELD, "pieno")

NEW_KINDS: Dict[str, dict] = {
    "sagoma": {
        "label": "Sagoma dalla foto", "group": "Dalle foto",
        "desc": "Una figurina in piedi a colori ritagliata dalla tua foto, con la base e il nome. "
                "Funziona meglio con una persona intera su uno sfondo semplice.",
        "colors": [("Retro e bordo", "#ffffff"), ("Colore 2", "#c69c84"), ("Colore 3", "#2f5d8a"),
                   ("Colore 4", "#222222")],
        "fields": [
            _f("image", "Foto (PNG o JPEG)", "image", "", assist="sagoma", required=True),
            _choice("subject", "Nella foto c'è", "persona",
                    [("persona", "Una persona"), ("altro", "Un animale o un oggetto")], section="foto"),
            _f("height", "Altezza della sagoma (mm)", "number", 100, min=50, max=200, step=5),
            _choice("palette", "Colori", "foto",
                    [("foto", "Bianco + 3 presi dalla foto (consigliato)"), ("miei", "Scelti da me")]),
            _f("name", "Nome sulla base (facoltativo)", "text", "", max=18),
            FACE,
            _choice("fill", "Spazi vuoti (fra braccia e corpo)", "no",
                    [("no", "Lasciali vuoti"), ("si", "Riempili")], advanced=True),
        ],
    },
    "formina": {
        "label": "Formina per biscotti", "group": "Cucina",
        "desc": "Formina tagliabiscotti da una forma pronta, da un tuo disegno o da una parola.",
        "colors": [("Formina", "#f2c14e")],
        "fields": [
            _choice("source", "Da cosa", "forma",
                    [("forma", "Una forma pronta"), ("immagine", "Un disegno o una foto"),
                     ("parola", "Una parola o lettera")]),
            _choice("shape", "Forma", "cuore",
                    [("cuore", "Cuore"), ("stella", "Stella"), ("cerchio", "Cerchio"),
                     ("fiore", "Fiore"), ("nuvola", "Nuvola"), ("albero", "Albero di Natale"),
                     ("casetta", "Casetta"), ("orsetto", "Orsetto"), ("luna", "Luna")],
                    show_if={"source": ["forma"]}),
            _f("image", "Disegno (nero su bianco) o foto", "image", "", assist="disegno", required=True,
               show_if={"source": ["immagine"]}),
            _f("word", "Parola o lettera", "text", "CIAO", max=8, show_if={"source": ["parola"]}),
            _f("face", "Carattere", FONT_FIELD, "arrotondato", show_if={"source": ["parola"]}),
            _f("size", "Grandezza (mm)", "number", 70, min=30, max=150, step=5),
            _f("height", "Altezza (mm)", "number", 15, min=10, max=25, step=1, advanced=True),
        ],
    },
    "timbro": {
        "label": "Timbro", "group": "Casa e ufficio",
        "desc": "Timbro con la tua scritta o il tuo logo (già a specchio) e il manico da incollare.",
        "colors": [("Timbro e manico", "#333333"), ("Rilievo", "#e0e0e0")],
        "fields": [
            _choice("source", "Cosa stampare", "testo", [("testo", "Una scritta"), ("logo", "Un logo")]),
            _f("text", "Scritta", "text", "Ciao", max=20, show_if={"source": ["testo"]}),
            _f("text2", "Seconda riga (facoltativa)", "text", "MAKER LAB", max=26,
               show_if={"source": ["testo"]}),
            _f("image", "Logo (nero su bianco o PNG trasparente)", "image", "", assist="disegno", required=True,
               show_if={"source": ["logo"]}),
            _choice("shape", "Forma", "rettangolo", [("rettangolo", "Rettangolo"), ("cerchio", "Tondo")]),
            _f("width", "Larghezza (mm)", "number", 45, min=20, max=90, step=1),
            _f("face", "Carattere", FONT_FIELD, "pieno", show_if={"source": ["testo"]}),
            _choice("border", "Cornice", "si", [("si", "Sì"), ("no", "No")], advanced=True),
        ],
    },
    "portafoto": {
        "label": "Portafoto", "group": "Casa e ufficio",
        "desc": "Cornice per una foto stampata, con scritta e decorazioni e un supporto per tenerla in piedi.",
        "colors": [("Cornice", "#f4f1ea"), ("Scritta e decorazioni", "#c0392b")],
        "fields": [
            _choice("photo", "Misura della foto (cm)", "10x15",
                    [("9x13", "9 × 13"), ("10x15", "10 × 15"), ("13x18", "13 × 18"), ("10x10", "10 × 10")]),
            _choice("orient", "Verso", "verticale", [("verticale", "In verticale"), ("orizzontale", "In orizzontale")]),
            _f("text", "Scritta sotto (facoltativa)", "text", "Ti voglio bene", max=24),
            _choice("deco", "Decorazioni negli angoli", "cuori",
                    [("nessuna", "Nessuna"), ("cuori", "Cuori"), ("stelle", "Stelle")]),
            _f("face", "Carattere", FONT_FIELD, "corsivo"),
            _f("border", "Larghezza della cornice (mm)", "number", 18, min=12, max=30, step=1, advanced=True),
        ],
    },
    "vaso": {
        "label": "Vaso o portapenne", "group": "Casa e ufficio",
        "desc": "Vaso decorativo (una parete, velocissimo) o portapenne robusto, con forme, onde e torsione.",
        "colors": [("Vaso", "#7fb8a4")],
        "fields": [
            _choice("kind", "Cosa", "vaso", [("vaso", "Vaso (una parete)"), ("portapenne", "Portapenne")]),
            _choice("shape", "Forma", "bombato",
                    [("cilindro", "Dritto"), ("bombato", "Bombato"), ("cono", "Svasato"), ("clessidra", "Clessidra")]),
            _choice("pattern", "Superficie", "onde",
                    [("liscio", "Liscia"), ("onde", "A onde"), ("sfaccettato", "Sfaccettata"), ("righe", "A righe")]),
            _f("height", "Altezza (mm)", "number", 120, min=40, max=220, step=5),
            _f("diameter", "Diametro (mm)", "number", 80, min=40, max=160, step=5),
            _f("twist", "Torsione (gradi)", "number", 60, min=0, max=360, step=15),
            _f("waves", "Onde / lati", "number", 8, min=3, max=24, step=1, advanced=True),
            _f("wall", "Spessore delle pareti del portapenne (mm)", "number", 2.4, min=1.6, max=5, step=0.2,
               advanced=True, show_if={"kind": ["portapenne"]}),
        ],
    },
    "scatola": {
        "label": "Scatola con coperchio", "group": "Casa e ufficio",
        "desc": "Scatolina con divisori e coperchio a incastro, con la scritta sul coperchio.",
        "colors": [("Scatola", "#3d5a80"), ("Coperchio", "#98c1d9"), ("Scritta", "#293241")],
        "fields": [
            _f("width", "Larghezza (mm)", "number", 90, min=30, max=200, step=5),
            _f("depth", "Profondità (mm)", "number", 60, min=30, max=200, step=5),
            _f("height", "Altezza (mm)", "number", 35, min=12, max=120, step=1),
            _f("cols", "Scomparti in larghezza", "number", 3, min=1, max=8, step=1),
            _f("rows", "Scomparti in profondità", "number", 1, min=1, max=8, step=1),
            _choice("lid", "Coperchio", "si", [("si", "Sì"), ("no", "No")]),
            _f("text", "Scritta sul coperchio (facoltativa)", "text", "VITI", max=16),
            FACE,
            _f("radius", "Angoli arrotondati (mm)", "number", 4, min=0, max=15, step=1, advanced=True),
        ],
    },
    "medaglietta": {
        "label": "Medaglietta per animali", "group": "Animali",
        "desc": "Medaglietta per il collare con il nome davanti e il telefono dietro, a filo (non si consumano).",
        "colors": [("Medaglietta", "#1d3557"), ("Scritte", "#f1faee")],
        "fields": [
            _f("name", "Nome", "text", "Fido", max=12),
            _f("phone", "Telefono (dietro)", "text", "333 1234567", max=18),
            _choice("shape", "Forma", "osso",
                    [("osso", "Osso"), ("cerchio", "Tonda"), ("cuore", "Cuore"), ("scudo", "Scudo")]),
            _f("size", "Grandezza (mm)", "number", 38, min=25, max=50, step=1),
            _f("face", "Carattere", FONT_FIELD, "pieno"),
            _choice("paw", "Zampetta", "no", [("si", "Sì"), ("no", "No")], show_if={"shape": ["cerchio", "cuore", "scudo"]}),
        ],
    },
    "lampada": {
        "label": "Lampada litofania", "group": "Dalle foto",
        "desc": "La tua foto su un cilindro che si accende con una candelina LED, con la base già pronta.",
        "colors": [("Litofania", "#ffffff"), ("Base", "#333333")],
        "fields": [
            _f("image", "Foto (PNG o JPEG)", "image", "", assist="foto", required=True),
            _f("diameter", "Diametro (mm)", "number", 80, min=60, max=120, step=5),
            _f("height", "Altezza (mm)", "number", 100, min=60, max=180, step=5),
            _choice("fit", "La foto", "intera",
                    [("intera", "Intera (il resto del giro resta chiaro)"),
                     ("riempi", "Riempie tutto il giro (taglia sopra e sotto)")], section="foto"),
            _choice("led", "Luce", "candela",
                    [("candela", "Candelina LED a pila"), ("usb", "Lucina USB (canale per il cavo)")]),
        ],
    },
}

S.KINDS.update(NEW_KINDS)
S.BUILDERS.update({
    "sagoma": build_sagoma, "formina": build_formina, "timbro": build_timbro,
    "portafoto": build_portafoto, "vaso": build_vaso, "scatola": build_scatola,
    "medaglietta": build_medaglietta, "lampada": build_lampada,
})
