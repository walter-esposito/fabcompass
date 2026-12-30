"""Laser: preset dei materiali e generatori (2026-11-21). Codice originale.

Generatori: foto incisa, scritta piena, portachiavi, targhetta,
sottobicchiere, segnalibro, griglia di prova potenza/velocita', il tuo
disegno (SVG/DXF: riempi, incidi il contorno, taglia). Tutti diventano un
raster.Program (righe + percorsi), poi copie/incastro sul foglio.
I disegni si fanno con la tela di fdm/signs3d (stessi font e forme del 3D).
"""

from __future__ import annotations

import base64
import io
import math
import tempfile
from pathlib import Path as FsPath
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from ..fdm import cutout
from ..fdm import layered as LY
from ..fdm import stencil as ST
from ..fdm import signs3d as S
from ..fdm.signs3d import Canvas, _choice, _f, FONT_FIELD, bbox, check_text, dilate, erode, star_pts
from . import raster as R
from . import wavelengths as W

# ================================================================ preset

# Valori di partenza per un laser a diodo da 10 W ottici (scalati sulla
# potenza della macchina): incisione = potenza %, velocita' mm/min;
# taglio = potenza %, velocita', passate. Sempre da verificare con la
# griglia di prova sullo stesso materiale.
MATERIALS: Dict[str, dict] = {
    "compensato_3": {"name": "Compensato 3 mm (pioppo/betulla)", "engrave": (35, 3000), "cut": (100, 300, 2)},
    "mdf_3": {"name": "MDF 3 mm", "engrave": (35, 3000), "cut": (100, 250, 2)},
    "legno": {"name": "Legno massello (solo incisione)", "engrave": (40, 2500), "cut": None},
    "cartone": {"name": "Cartone 3 mm", "engrave": (15, 4000), "cut": (60, 800, 1)},
    "cartoncino": {"name": "Carta e cartoncino", "engrave": (8, 6000), "cut": (35, 1500, 1)},
    "pelle": {"name": "Pelle naturale (no similpelle)", "engrave": (25, 4000), "cut": (90, 400, 2)},
    "sughero": {"name": "Sughero", "engrave": (20, 4000), "cut": (80, 600, 1)},
    "acrilico_nero": {"name": "Plexiglass NERO 3 mm", "engrave": (30, 3000), "cut": (100, 150, 3)},
    "ardesia": {"name": "Ardesia (solo incisione)", "engrave": (60, 2000), "cut": None, "invert": True},
    "alluminio_anod": {"name": "Alluminio anodizzato (solo incisione)", "engrave": (90, 1500), "cut": None,
                       "invert": True},
    # 2026-12-06: materiali che dipendono dal tipo di laser (vedi wavelengths.py)
    "acrilico_trasparente": {"name": "Plexiglass TRASPARENTE 3 mm", "engrave": (30, 3000), "cut": (100, 150, 3)},
    "vetro": {"name": "Vetro (solo incisione)", "engrave": (40, 2000), "cut": None},
    "acciaio_inox": {"name": "Acciaio inox (solo incisione)", "engrave": (100, 800), "cut": None},
}


def presets(machine: dict) -> List[dict]:
    """Preset scalati sulla potenza della macchina (riferimento 10 W)."""
    laser = machine.get("laser") or {}
    watt = float(laser.get("max_power_w") or 10)
    vmax = float(laser.get("max_speed") or (machine.get("limits") or {}).get("max_feed") or 6000)
    k = watt / 10.0
    out = []
    for mid, m in MATERIALS.items():
        ep, es = m["engrave"]
        e_speed = int(min(vmax, 12000, es * k) // 100 * 100)
        cut = None
        if m["cut"]:
            cp, cs, passes = m["cut"]
            if k >= 1:
                cut = {"power": cp, "speed": int(min(vmax, cs * min(k, 2))), "passes": max(1, math.ceil(passes / k))}
            else:
                cut = {"power": cp, "speed": int(cs * max(k, 0.3)), "passes": math.ceil(passes / k)}
        verdict, why = W.check(mid, machine)
        out.append({"id": mid, "name": m["name"], "engrave": {"power": ep, "speed": e_speed},
                    "cut": cut, "invert": bool(m.get("invert")),
                    "fit": verdict, "fit_note": why, "blocked": verdict == W.NO})
    return out


def preset_for(machine: dict, material: str) -> dict:
    for p in presets(machine):
        if p["id"] == material:
            return p
    raise ValueError("materiale non valido")


# ============================================================== aiuti

def _img_bytes(p: dict, key: str = "image") -> bytes:
    b = p.get(key) or ""
    if not b:
        raise ValueError("Carica un'immagine (passo 2).")
    return base64.b64decode(b)


class Ctx:
    def __init__(self, machine: dict, pre: dict, interval: float, kerf: float, do_cut: bool = True):
        self.machine = machine
        self.pre = pre
        self.cell = interval
        self.kerf = kerf
        self.do_cut = do_cut
        self.notes: List[str] = []

    @property
    def ep(self):
        return self.pre["engrave"]["power"]

    @property
    def es(self):
        return self.pre["engrave"]["speed"]

    def cut(self) -> Optional[Tuple[float, float, int]]:
        """Potenza, velocita', passate del taglio; None = niente taglio
        (scelto dall'utente o materiale che il laser a diodo non taglia)."""
        if not self.do_cut:
            return None
        c = self.pre.get("cut")
        if not c:
            note = ("Questo materiale non si taglia con un laser a diodo: incido soltanto "
                    "(ritaglia il pezzo a mano o compralo già della misura giusta).")
            if note not in self.notes:
                self.notes.append(note)
            return None
        return c["power"], c["speed"], c["passes"]


def _program(cv: Canvas, ctx: Ctx, engrave: Optional[np.ndarray] = None,
             cut: Optional[np.ndarray] = None, levels: Optional[np.ndarray] = None,
             angle: float = 0.0) -> R.Program:
    x_left, y_top = -cv.w / 2, cv.h / 2
    ops: List[object] = []
    rows: List = []
    if levels is not None and levels.any():
        lo = max(5.0, ctx.ep * 0.25)
        rows += R.levels_to_rows(levels, cv.cell, x_left, y_top, lo, ctx.ep, ctx.es)
    if engrave is not None and engrave.any():
        rows += R.mask_to_rows(engrave, cv.cell, x_left, y_top, ctx.ep, ctx.es, angle)
    if rows:
        rows.sort(key=lambda r: -r[0][1])
        ops.append(R.RasterOp(R.merge_rows(rows), "incisione"))
    cp_ = ctx.cut() if cut is not None and cut.any() else None
    if cp_:
        cp, cs, passes = cp_
        grown = dilate(cut, ctx.kerf / 2, cv.cell) if ctx.kerf > 0 else cut
        loops = R.mask_contours(grown, cv.cell, x_left, y_top)
        ops.append(R.VectorOp(R.order_cuts(loops), cp, cs, passes, "taglio", "cut"))
    prog = R.Program(ops, ctx.notes)
    if not ops:
        raise ValueError("Non c'è niente da incidere o tagliare.")
    return prog.moved_to_origin()


def _hole(cv: Canvas, x: float, y: float, r: float = 2.5) -> np.ndarray:
    return cv.circles([(x, y, r)])


def _text_block(cv: Canvas, lines: List[Tuple[str, float]], face: str, cy: float, max_w: float,
                gap_k: float = 0.35) -> np.ndarray:
    lines = [(t, S.fit_height(t, face, h, max_w)) for t, h in lines if t]
    if not lines:
        return cv.blank()
    tot = sum(h for _t, h in lines) + gap_k * lines[0][1] * (len(lines) - 1)
    y = cy + tot / 2
    m = cv.blank()
    for t, h in lines:
        m |= cv.text(t, face, h, 0, y - h / 2)
        y -= h + gap_k * lines[0][1]
    return m


def _shape(cv: Canvas, shape: str, W: float, H: float) -> np.ndarray:
    if shape in ("tondo", "cerchio"):
        return cv.ellipse(0, 0, W / 2, H / 2)
    if shape == "ovale":
        return cv.ellipse(0, 0, W / 2, H / 2)
    if shape == "pillola":
        return cv.rect(-W / 2, -H / 2, W / 2, H / 2, H / 2)
    if shape == "esagono":
        r = W / 2
        return cv.polygon([(r * math.cos(a), r * math.sin(a)) for a in np.radians(np.arange(0, 360, 60))])
    if shape == "cuore":
        t = np.linspace(0, 2 * math.pi, 200)
        k = W / 34.0
        return cv.polygon(list(zip(16 * np.sin(t) ** 3 * k,
                                   (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t)
                                    - np.cos(4 * t) + 2.5) * k)))
    if shape == "osso":
        r = H * 0.33
        return cv.rect(-W / 2 + r, -H * 0.27, W / 2 - r, H * 0.27) | cv.circles(
            [(-W / 2 + r, H / 2 - r, r), (-W / 2 + r, -H / 2 + r, r),
             (W / 2 - r, H / 2 - r, r), (W / 2 - r, -H / 2 + r, r)])
    if shape == "scudo":
        r = W / 2
        m = cv.polygon([(-r, H / 2), (r, H / 2), (r, 0), (0, -H / 2), (-r, 0)])
        return dilate(erode(m, 2, cv.cell), 2, cv.cell)
    return cv.rect(-W / 2, -H / 2, W / 2, H / 2, min(4.0, 0.1 * min(W, H)))


RING_OUT = 6.0      # raggio esterno dell'occhiello (mm)
RING_HOLE = 2.5     # foro per l'anellino (5 mm)


def _add_ring(cv: Canvas, body: np.ndarray, side: str) -> Tuple[np.ndarray, np.ndarray]:
    """Occhiello da portachiavi attaccato al pezzo: sporge dal punto piu'
    esterno del lato scelto (cercato nella meta' centrale, cosi' su una
    testa va in cima e non su un orecchio), con un collo pieno che lo
    lega bene al pezzo. Restituisce (pezzo con occhiello, foro)."""
    ys, xs = np.nonzero(body)
    r0, r1, c0, c1 = ys.min(), ys.max(), xs.min(), xs.max()
    cell = cv.cell

    def xy(c, r):
        return (c + 0.5) * cell - cv.w / 2, cv.h / 2 - (r + 0.5) * cell
    if side == "sopra":
        lo, hi = c0 + (c1 - c0) // 4, c1 - (c1 - c0) // 4
        cols = np.arange(lo, hi + 1)
        tops = np.array([np.argmax(body[:, c]) if body[:, c].any() else 10 ** 9 for c in cols])
        i = int(np.argmin(np.abs(tops - tops.min()) + 0.001 * np.abs(cols - (c0 + c1) / 2)))
        x, y = xy(cols[i], tops[i])
        cx, cy = x, y + RING_OUT - 1.5
        neck = cv.rect(cx - RING_OUT * 0.75, cy - RING_OUT - 3.0, cx + RING_OUT * 0.75, cy)
    else:
        lo, hi = r0 + (r1 - r0) // 4, r1 - (r1 - r0) // 4
        rows = np.arange(lo, hi + 1)
        if side == "sinistra":
            ends = np.array([np.argmax(body[r]) if body[r].any() else 10 ** 9 for r in rows])
            best = ends.min()
        else:
            ends = np.array([body.shape[1] - 1 - np.argmax(body[r][::-1]) if body[r].any() else -1
                             for r in rows])
            best = ends.max()
        i = int(np.argmin(np.abs(ends - best) + 0.001 * np.abs(rows - (r0 + r1) / 2)))
        x, y = xy(ends[i], rows[i])
        sgn = -1 if side == "sinistra" else 1
        cx, cy = x + sgn * (RING_OUT - 1.5), y
        a, b = sorted((cx, cx - sgn * (RING_OUT + 3.0)))
        neck = cv.rect(a, cy - RING_OUT * 0.75, b, cy + RING_OUT * 0.75)
    hole = cv.circles([(cx, cy, RING_HOLE)])
    full = body | cv.circles([(cx, cy, RING_OUT)]) | neck
    # raccordo morbido fra occhiello e pezzo (niente spigoli vivi nel taglio)
    full = erode(dilate(full, 1.5, cell), 1.5, cell) | body
    return full, hole


# ================================================ immagine facoltativa

class Pic:
    """Immagine facoltativa accanto alla scritta (2026-11-25, richiesta
    dell'utente): una foto incisa a puntini o un disegno/logo inciso pieno,
    caricata dal PC o creata con l'IA (ImageAssist nel frontend)."""

    def __init__(self, kind: str, aspect: float, gray=None, mask=None, ink=None):
        self.kind = kind          # "foto" | "disegno"
        self.aspect = aspect      # larghezza / altezza
        self.gray = gray          # foto: PIL (RGB su bianco)
        self.mask = mask          # foto: maschera del soggetto (sfondo tolto) o None
        self.ink = ink            # disegno: maschera bool dell'inchiostro

    def fit(self, w: float, h: float) -> Tuple[float, float]:
        """La misura piu' grande che entra in w x h senza deformare."""
        if w / h > self.aspect:
            return h * self.aspect, h
        return w, w / self.aspect

    def place(self, cv: Canvas, ctx: Ctx, cx: float, cy: float, w: float, h: float
              ) -> Tuple[np.ndarray, np.ndarray]:
        """(inchiostro pieno, livelli della foto) sulla tela, centrata in cx, cy."""
        w, h = self.fit(w, h)
        nx, ny = max(1, int(round(w / cv.cell))), max(1, int(round(h / cv.cell)))
        c0, r0 = cv.px(cx - w / 2, cy + h / 2)
        c0, r0 = max(0, int(round(c0))), max(0, int(round(r0)))
        ink = cv.blank()
        levels = np.zeros((cv.ny, cv.nx), np.float32)
        if self.kind == "foto":
            burn = R.prepare_gray(self.gray, nx, ny, 0, 10, invert=bool(ctx.pre.get("invert")),
                                  mask=self.mask)
            part = R.dither(burn, "puntini")
            levels[r0:r0 + ny, c0:c0 + nx] = part[:cv.ny - r0, :cv.nx - c0]
        else:
            im = Image.fromarray(self.ink.astype(np.uint8) * 255).resize((nx, ny), Image.BILINEAR)
            part = np.asarray(im) > 127
            ink[r0:r0 + ny, c0:c0 + nx] = part[:cv.ny - r0, :cv.nx - c0]
        return ink, levels


def _pic(p: dict, ctx: Ctx) -> Optional[Pic]:
    kind = p.get("pic", "nessuna")
    if kind == "foto":
        data = _img_bytes(p, "pic_photo")
        if p.get("pic_bg") == "togli":
            m, rgb, how = cutout.subject_mask(data, "auto")
            m, rgb = cutout.crop_to(m, rgb)
            if how == "sfondo":
                ctx.notes.append("Ritaglio automatico non disponibile: ho stimato lo sfondo dai bordi.")
            return Pic("foto", rgb.width / rgb.height, gray=rgb, mask=m)
        im = cutout.load_image(data).convert("RGB")
        return Pic("foto", im.width / im.height, gray=im)
    if kind == "disegno":
        ink = cutout.ink_mask(_img_bytes(p, "pic_draw"))
        rows = np.flatnonzero(ink.any(axis=1))
        cols = np.flatnonzero(ink.any(axis=0))
        if rows.size == 0:
            raise ValueError("Nel disegno non trovo niente di scuro: usa un disegno nero su fondo "
                             "bianco (o un PNG trasparente).")
        ink = ink[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        return Pic("disegno", ink.shape[1] / ink.shape[0], ink=ink)
    return None


def _pic_fields(pos: bool = True, size: Optional[float] = None) -> List[dict]:
    on = {"pic": ["foto", "disegno"]}
    out = [
        _choice("pic", "Immagine (facoltativa)", "nessuna",
                [("nessuna", "Nessuna"), ("foto", "Una foto (a puntini)"),
                 ("disegno", "Un disegno o logo (pieno)")]),
        _f("pic_photo", "Foto (PNG o JPEG)", "image", "", assist="foto", required=True,
           show_if={"pic": ["foto"]}),
        _f("pic_draw", "Disegno o logo (PNG o JPEG, nero su bianco)", "image", "", assist="disegno",
           required=True, show_if={"pic": ["disegno"]}),
        _choice("pic_bg", "Sfondo della foto", "tieni",
                [("tieni", "Tienilo"), ("togli", "Toglilo (IA sul PC)")], show_if={"pic": ["foto"]}),
    ]
    if pos:
        out.append(_choice("pic_pos", "Dove va l'immagine", "sopra",
                           [("sopra", "Sopra la scritta"), ("sinistra", "A sinistra della scritta")],
                           show_if=on))
    if size:
        out.append(_f("pic_size", "Altezza dell'immagine (mm)", "number", size, min=5, max=300, step=1,
                      show_if=on))
    return out


# =========================================================== generatori

def build_foto(p: dict, ctx: Ctx) -> R.Program:
    data = _img_bytes(p)
    im = cutout.load_image(data)
    mask = None
    W = p["width"]
    H = W * im.height / im.width
    if p["background"] == "ritaglia" or p["frame"] == "contorno":
        m, rgb, how = cutout.subject_mask(data, "persona" if p["subject"] == "persona" else "auto")
        m, rgb = cutout.crop_to(m, rgb)
        im, mask = rgb, m
        H = W * im.height / im.width
        if how == "sfondo":
            ctx.notes.append("Ritaglio automatico non disponibile: ho stimato lo sfondo dai bordi.")
    cell = ctx.cell
    ring = p.get("ring", "no") if p["frame"] != "nessuno" else "no"
    pad = 6.0 + (2 * RING_OUT + 2 if ring != "no" else 0)
    cv = Canvas(W + 2 * pad, H + 2 * pad, cell)
    nx, ny = int(round(W / cell)), int(round(H / cell))
    burn = R.prepare_gray(im, nx, ny, p["brightness"], p["contrast"],
                          invert=(p["negative"] == "si") != bool(ctx.pre.get("invert")),
                          mask=mask if p["background"] == "ritaglia" else None)
    lv = R.dither(burn, p["dither"])
    levels = np.zeros((cv.ny, cv.nx), np.float32)
    c0, r0 = cv.px(-W / 2, H / 2)
    c0, r0 = int(round(c0)), int(round(r0))
    levels[r0:r0 + ny, c0:c0 + nx] = lv[:cv.ny - r0, :cv.nx - c0]
    cut = None
    if p["frame"] == "rettangolo":
        cut = cv.rect(-W / 2 - 2, -H / 2 - 2, W / 2 + 2, H / 2 + 2, 2)
    elif p["frame"] == "cerchio":
        r = min(W, H) / 2
        cut = cv.ellipse(0, 0, r + 1)
        levels *= cv.ellipse(0, 0, r)
    elif p["frame"] == "contorno" and mask is not None:
        big = np.zeros((cv.ny, cv.nx), bool)
        mm = Image.fromarray(mask.astype(np.uint8) * 255).resize((nx, ny), Image.BILINEAR)
        big[r0:r0 + ny, c0:c0 + nx] = (np.asarray(mm) > 127)[:cv.ny - r0, :cv.nx - c0]
        cut = S.fill_holes(dilate(big, 2.0, cell))
    if ring != "no" and cut is not None and cut.any():
        cut, hole = _add_ring(cv, cut, ring)
        levels *= ~dilate(hole, 1.5, cell)
        cut &= ~hole
    if p["dither"] == "sfumature":
        ctx.notes.append("Sfumature: la potenza cambia lungo la riga. Su legno chiaro dà toni "
                         "morbidi; se escono macchie usa «puntini».")
    return _program(cv, ctx, levels=levels, cut=cut)


def build_scritta(p: dict, ctx: Ctx) -> R.Program:
    face = p["face"]
    t1 = check_text(p["text"], face, "Scritta")
    t2 = check_text(p["text2"], face, "Seconda riga")
    pic = _pic(p, ctx)
    if not t1 and not t2 and pic is None:
        raise ValueError("Scrivi la scritta (o aggiungi un'immagine).")
    if not t1:
        t1, t2 = t2, ""
    h = p["height"]
    w = max(S.text_width(t1, face, h), S.text_width(t2, face, h * 0.55) if t2 else 0)
    H = (h * (1.9 if t2 else 1.0)) if t1 else 0.0
    pw = ph = 0.0
    gap = max(3.0, 0.4 * h) if t1 and pic else 0.0
    if pic:
        ph = p["pic_size"]
        pw = ph * pic.aspect
    side = pic is not None and p.get("pic_pos") == "sinistra"
    tot_w = pw + gap + w if side else max(w, pw)
    tot_h = max(H, ph) if side else ph + gap + H
    cv = Canvas(tot_w + 30, tot_h + 30, ctx.cell)
    if side:
        tx, ty, px_, py_ = -tot_w / 2 + pw + gap + w / 2, 0.0, -tot_w / 2 + pw / 2, 0.0
    else:
        tx, ty, px_, py_ = 0.0, -tot_h / 2 + H / 2, 0.0, tot_h / 2 - ph / 2
    ink = cv.blank()
    if t1:
        ink = np.roll(_text_block(cv, [(t1, h), (t2, h * 0.55)], face, ty, 1e6),
                      int(round(tx / cv.cell)), axis=1)
    levels = None
    shape = ink.copy()
    if pic:
        pink, levels = pic.place(cv, ctx, px_, py_, pw, ph)
        ink |= pink
        if pic.kind == "foto":
            if pic.mask is not None:
                shape |= S.fill_holes(dilate(levels > 0, 1.0, cv.cell))
            else:
                shape |= cv.rect(px_ - pw / 2, py_ - ph / 2, px_ + pw / 2, py_ + ph / 2)
        else:
            shape |= pink
    cut = None
    m = p["margin"]
    if p["cut"] == "rettangolo":
        x0, y0, x1, y1 = bbox(shape, cv)
        cut = cv.rect(x0 - m, y0 - m, x1 + m, y1 + m, min(6.0, m))
    elif p["cut"] == "lettere":
        cut = S.fill_holes(dilate(shape, m, cv.cell))
    return _program(cv, ctx, engrave=ink, cut=cut, levels=levels, angle=float(p["angle"]))


def build_portachiavi(p: dict, ctx: Ctx) -> R.Program:
    face = p["face"]
    txt = check_text(p["text"], face, "Scritta")
    W = p["size"]
    shape = p["shape"]
    cv = Canvas(W * 2 + 20, W * 1.2 + 20, ctx.cell)
    if shape == "lettere":
        if not txt:
            raise ValueError("Scrivi la scritta del portachiavi.")
        if p.get("pic", "nessuna") != "nessuna":
            ctx.notes.append("Con la forma «Segue la scritta» l'immagine non c'è: scegli un'altra forma.")
        h = S.fit_height(txt, face, W * 0.3, W * 1.6)
        ink = cv.text(txt, face, h, 0, 0)
        body = S.fill_holes(dilate(ink, 3.0, cv.cell))
        x0, y0, x1, y1 = bbox(body, cv)
        hx, hy = x0 - 2.0, (y0 + y1) / 2
        body |= cv.circles([(hx, hy, 6.0)]) | cv.rect(hx, hy - 4, x0 + 6, hy + 4, 2)
        hole = _hole(cv, hx, hy)
        ink &= ~dilate(hole, 1.5, cv.cell)
        return _program(cv, ctx, engrave=ink & ~cv.blank(), cut=body & ~hole)
    H = W * (0.55 if shape == "osso" else 1.0 if shape in ("tondo", "cuore", "scudo") else 0.6)
    Wd = W * 1.55 if shape == "osso" else W
    body = _shape(cv, shape, Wd, H)
    if shape == "osso":
        hx, hy = -Wd / 2 + H * 0.3, 0.0
        tw, cy = Wd - 2 * H * 0.7, 0.0
    elif shape == "cuore":
        hx, hy = 0.0, H * 0.28
        tw, cy = W * 0.5, H * 0.02
    else:
        hx, hy = (0.0, H / 2 - 5.0) if shape in ("tondo", "scudo") else (-Wd / 2 + 5.5, 0.0)
        tw, cy = (W * 0.75, -H * 0.05) if shape in ("tondo", "scudo") else (Wd - 16, 0.0)
    hole = _hole(cv, hx, hy)
    pic = _pic(p, ctx)
    levels = None
    if pic and txt:
        # sotto il centro le forme tonde si stringono: scritta piu' corta
        narrow = shape in ("tondo", "scudo", "cuore")
        ink = _text_block(cv, [(txt, H * 0.18)], face, cy - H * 0.2, tw * (0.75 if narrow else 1.0))
        pink, levels = pic.place(cv, ctx, 0.0, cy + H * 0.13, tw, H * 0.34)
        ink |= pink
    elif pic:
        ink, levels = pic.place(cv, ctx, 0.0, cy, tw, H * 0.55)
    else:
        ink = _text_block(cv, [(txt, H * 0.3)], face, cy, tw) if txt else cv.blank()
    if p["border"] == "si":
        ring = erode(body, 1.5, cv.cell)
        ink |= ring & ~erode(ring, 0.8, cv.cell)
    keep = erode(body, 1.0, cv.cell) & ~dilate(hole, 1.5, cv.cell)
    ink &= keep
    if levels is not None:
        levels *= keep
    return _program(cv, ctx, engrave=ink, cut=body & ~hole, levels=levels)


def build_targhetta(p: dict, ctx: Ctx) -> R.Program:
    face = p["face"]
    W, H = p["width"], p["height"]
    cv = Canvas(W + 20, H + 20, ctx.cell)
    body = _shape(cv, p["shape"], W, H)
    holes = cv.blank()
    if p["holes"] == "si":
        hx = W / 2 - max(6.0, 0.08 * W) if p["shape"] != "ovale" else W / 2 - 0.12 * W
        holes = cv.circles([(-hx, 0, 2.0), (hx, 0, 2.0)])
    tw = W - 2 * (max(6.0, 0.08 * W) + 6 if p["holes"] == "si" else 8)
    t1 = check_text(p["text"], face, "Scritta")
    t2 = check_text(p["text2"], face, "Seconda riga")
    pic = _pic(p, ctx)
    levels = None
    if pic is None:
        ink = _text_block(cv, [(t1, H * 0.38), (t2, H * 0.18)], face, 0, tw)
    elif not (t1 or t2):
        ink, levels = pic.place(cv, ctx, 0.0, 0.0, tw, H * 0.72)
    elif p.get("pic_pos") == "sinistra":
        pw, _ph = pic.fit(tw * 0.4, H * 0.72)
        gap = 0.05 * W
        rest = tw - pw - gap
        x_txt = -tw / 2 + pw + gap + rest / 2
        ink = np.roll(_text_block(cv, [(t1, H * 0.34), (t2, H * 0.16)], face, 0, rest),
                      int(round(x_txt / cv.cell)), axis=1)
        pink, levels = pic.place(cv, ctx, -tw / 2 + pw / 2, 0.0, pw, H * 0.72)
        ink |= pink
    else:
        hi = H - 12.0                     # dentro il bordino
        ink = _text_block(cv, [(t1, hi * 0.24), (t2, hi * 0.12)], face, -hi * 0.26, tw)
        pink, levels = pic.place(cv, ctx, 0.0, hi * 0.27, tw, hi * 0.42)
        ink |= pink
    if p["border"] == "si":
        ring = erode(body, 2.5, cv.cell)
        ink |= ring & ~erode(ring, 0.8, cv.cell)
    keep = ~dilate(holes, 1.5, cv.cell) & erode(body, 1.0, cv.cell)
    ink &= keep
    if levels is not None:
        levels *= keep
    return _program(cv, ctx, engrave=ink, cut=body & ~holes, levels=levels)


def build_sottobicchiere(p: dict, ctx: Ctx) -> R.Program:
    face = p["face"]
    D = p["size"]
    cv = Canvas(D + 20, D + 20, ctx.cell)
    shape = {"tondo": "tondo", "quadrato": "rettangolo", "esagono": "esagono"}[p["shape"]]
    body = _shape(cv, shape, D, D)
    inner = erode(body, 4.0, cv.cell)
    ink = cv.blank()
    levels = None
    deco = p["deco"]
    txt = check_text(p["text"], face, "Scritta")
    if deco == "foto":
        data = _img_bytes(p)
        im = cutout.load_image(data)
        n = int(round(D / cv.cell))
        side = min(im.width, im.height)
        # foto alte: si tiene la parte alta (di solito c'e' il viso)
        top = int((im.height - side) * 0.15)
        im = im.crop(((im.width - side) // 2, top, (im.width - side) // 2 + side, top + side))
        burn = R.prepare_gray(im, n, n, invert=bool(ctx.pre.get("invert")))
        lv = R.dither(burn, "puntini")
        levels = np.zeros((cv.ny, cv.nx), np.float32)
        c0, r0 = cv.px(-D / 2, D / 2)
        c0, r0 = int(round(c0)), int(round(r0))
        levels[r0:r0 + n, c0:c0 + n] = lv[:cv.ny - r0, :cv.nx - c0]
        levels *= inner
        if txt:
            ctx.notes.append("Con la foto la scritta non c'è: il sottobicchiere è tutto foto.")
    else:
        if txt:
            ink |= _text_block(cv, [(txt, D * 0.14)], face, 0, D * 0.7)
        if deco == "raggi":
            polys = []
            for i in range(24):
                a0, a1 = math.radians(i * 15), math.radians(i * 15 + 6)
                polys.append([(0, 0), (D * math.cos(a0), D * math.sin(a0)), (D * math.cos(a1), D * math.sin(a1))])
            ink |= cv.polygons(polys) & ~cv.ellipse(0, 0, D * 0.3) & inner & ~dilate(ink, 2, cv.cell)
        elif deco == "stelle":
            for i in range(10):
                a = math.radians(i * 36 + 18)
                ink |= cv.polygon(star_pts(D * 0.36 * math.cos(a), D * 0.36 * math.sin(a), D * 0.04))
        elif deco == "cornice":
            ring = erode(body, 3.0, cv.cell)
            ink |= ring & ~erode(ring, 1.2, cv.cell)
            ring2 = erode(body, 5.5, cv.cell)
            ink |= ring2 & ~erode(ring2, 0.6, cv.cell)
    return _program(cv, ctx, engrave=ink & erode(body, 1.0, cv.cell), cut=body, levels=levels)


def build_segnalibro(p: dict, ctx: Ctx) -> R.Program:
    face = p["face"]
    W, H = p["width"], p["height"]
    cv = Canvas(W + 20, H + 20, ctx.cell)
    body = cv.rect(-W / 2, -H / 2, W / 2, H / 2, min(6.0, W / 6))
    hole = _hole(cv, 0, H / 2 - 7, 2.5)
    txt = check_text(p["text"], face, "Scritta")
    ink = cv.blank()
    if txt:
        # scritta in verticale: si disegna orizzontale su una tela ruotata
        cv2 = Canvas(H + 20, W + 20, ctx.cell)
        h = S.fit_height(txt, face, W * 0.45, H - 30)
        t = cv2.text(txt, face, h, -5, 0)
        t = np.rot90(t, 1)
        r0 = (cv.ny - t.shape[0]) // 2
        c0 = (cv.nx - t.shape[1]) // 2
        ink[max(0, r0):max(0, r0) + t.shape[0], max(0, c0):max(0, c0) + t.shape[1]] = \
            t[:cv.ny - max(0, r0), :cv.nx - max(0, c0)]
    pat = p["pattern"]
    if pat != "nessuno":
        free = erode(body, 3, cv.cell) & ~dilate(ink, 2.5, cv.cell) & ~dilate(hole, 4, cv.cell)
        dec = cv.blank()
        step = W * 0.42
        for row in range(int(H / step) + 2):
            for col in (-1, 1):
                x = col * W * 0.3
                y = -H / 2 + step * (row + 0.5)
                if pat == "stelle":
                    dec |= cv.polygon(star_pts(x, y, W * 0.09))
                elif pat == "cuori":
                    k = W * 0.18 / 34
                    tt = np.linspace(0, 2 * math.pi, 80)
                    dec |= cv.polygon(list(zip(16 * np.sin(tt) ** 3 * k + x,
                                               (13 * np.cos(tt) - 5 * np.cos(2 * tt) - 2 * np.cos(3 * tt)
                                                - np.cos(4 * tt)) * k + y)))
        if pat == "onde":
            for i in range(-2, 3):
                xs = np.linspace(-H / 2, H / 2, 200)
                pts = [(i * W * 0.17 + 1.5 * math.sin(y / 6), y) for y in xs]
                dec |= cv.stroke(pts, 0.8)
        ink |= dec & free
    return _program(cv, ctx, engrave=ink & erode(body, 1, cv.cell), cut=body & ~hole)


def build_prova(p: dict, ctx: Ctx) -> R.Program:
    """Griglia potenza (righe) x velocita' (colonne): ogni casella col suo
    valore, etichette incise a parte con il preset."""
    nr, nc = int(p["rows"]), int(p["cols"])
    p0, p1 = p["power_min"], p["power_max"]
    v0, v1 = p["speed_min"], p["speed_max"]
    if p0 >= p1 or v0 >= v1:
        raise ValueError("Il minimo deve essere più piccolo del massimo.")
    cell_mm, gap = 8.0, 3.0
    powers = [round(p0 + (p1 - p0) * i / max(1, nr - 1)) for i in range(nr)]
    speeds = [int(round((v0 + (v1 - v0) * j / max(1, nc - 1)) / 50) * 50) for j in range(nc)]
    lab_w = 14.0
    cv = Canvas(lab_w + nc * (cell_mm + gap) + 10, 12 + nr * (cell_mm + gap) + 10, ctx.cell)
    x0 = -cv.w / 2 + 8 + lab_w
    y_top = cv.h / 2 - 8 - 10
    rows: List = []
    vec_paths: List[Tuple[float, float, List[R.Path]]] = []
    face = "pieno"
    labels = cv.blank()
    for i, pw in enumerate(powers):
        cy = y_top - i * (cell_mm + gap) - cell_mm / 2
        labels |= cv.text(f"{pw}%", face, 3.0, x0 - lab_w / 2 - 1, cy)
        for j, sp in enumerate(speeds):
            cx0 = x0 + j * (cell_mm + gap)
            if p["mode"] == "taglio":
                sq = [(cx0, cy - 3), (cx0 + 6, cy - 3), (cx0 + 6, cy + 3), (cx0, cy + 3), (cx0, cy - 3)]
                vec_paths.append((pw, sp, [sq]))
            else:
                y = cy + cell_mm / 2 - ctx.cell / 2
                while y > cy - cell_mm / 2:
                    rows.append([(cx0, y, cx0 + cell_mm, y, float(pw), float(sp))])
                    y -= ctx.cell
    for j, sp in enumerate(speeds):
        labels |= cv.text(str(sp), face, 2.4, x0 + j * (cell_mm + gap) + cell_mm / 2, y_top + 5.5)
    lab_rows = R.mask_to_rows(labels, cv.cell, -cv.w / 2, cv.h / 2, ctx.ep, ctx.es)
    ops: List[object] = [R.RasterOp(R.merge_rows(lab_rows + rows), "griglia di prova")]
    for pw, sp, paths in vec_paths:
        ops.append(R.VectorOp(paths, pw, sp, 1, f"prova taglio {pw}% {sp}", "cut"))
    ctx.notes.append("Righe = potenza, colonne = velocità (mm/min). Scegli la casella più bella "
                     "e scrivi quei valori in «Impostazioni avanzate».")
    if p["mode"] == "taglio":
        ctx.notes.append("Taglio: la casella giusta è quella più veloce che cade da sola.")
    return R.Program(ops, ctx.notes).moved_to_origin()


def build_disegno(p: dict, ctx: Ctx) -> R.Program:
    from ..cnc.pipeline import load_shapes, offset_contour
    raw = _img_bytes(p, "file")
    head = raw[:400].lower()
    ext = ".svg" if (b"<svg" in head or b"<?xml" in head) else ".dxf"
    with tempfile.TemporaryDirectory() as d:
        fp = FsPath(d) / f"disegno{ext}"
        fp.write_bytes(raw)
        shapes = load_shapes(fp)
    if not shapes:
        raise ValueError("Nel file non ci sono forme: usa un SVG o DXF con linee e contorni.")
    k = p["scale"] / 100.0
    shapes = [([(x * k, y * k) for x, y in pts], closed) for pts, closed in shapes]
    xs = [x for pts, _c in shapes for x, _y in pts]
    ys = [y for pts, _c in shapes for _x, y in pts]
    bx0, by0, bx1, by1 = min(xs), min(ys), max(xs), max(ys)
    ops: List[object] = []
    if p["inside"] == "riempi":
        W, H = bx1 - bx0, by1 - by0
        cell = ctx.cell
        img = Image.new("1", (int(W / cell) + 3, int(H / cell) + 3), 0)
        acc = np.zeros((img.height, img.width), bool)
        for pts, closed in shapes:
            if not closed or len(pts) < 3:
                continue
            one = Image.new("1", img.size, 0)
            ImageDraw.Draw(one).polygon([((x - bx0) / cell + 1, (by1 - y) / cell + 1) for x, y in pts], fill=1)
            acc ^= np.asarray(one, bool)            # pari-dispari: i fori restano vuoti
        rows = R.mask_to_rows(acc, cell, bx0 - cell, by1 + cell, ctx.ep, ctx.es, float(p["angle"]))
        if rows:
            ops.append(R.RasterOp(R.merge_rows(rows), "riempimento"))
    paths = [list(pts) + ([pts[0]] if closed else []) for pts, closed in shapes if len(pts) >= 2]
    if p["outline"] == "incidi":
        ops.append(R.VectorOp(paths, ctx.ep, ctx.es, 1, "contorni", "line"))
    elif p["outline"] == "taglia" and ctx.cut():
        cp, cs, passes = ctx.cut()
        cuts = []
        for pts, closed in shapes:
            if closed and len(pts) >= 3:
                d = 1.0 if R.signed_area(list(pts) + [pts[0]]) >= 0 else -1.0
                off = offset_contour(list(pts), ctx.kerf / 2, direction=d) if ctx.kerf else list(pts)
                cuts.append(list(off) + [off[0]])
            elif len(pts) >= 2:
                cuts.append(list(pts))
        ops.append(R.VectorOp(R.order_cuts(cuts), cp, cs, passes, "taglio", "cut"))
    if not ops:
        raise ValueError("Scegli cosa fare: riempire l'interno, incidere o tagliare il contorno.")
    return R.Program(ops, ctx.notes).moved_to_origin()


# ================================================================ schema

# ------------------------------------------- quadro a strati (2026-12-10)
# fdm/layered.py: l'immagine divisa in lastre che si infilano nelle fessure
# di una base con la striscia LED. Due idee: le lastre (plexiglass
# trasparente inciso, si illumina dal bordo) e la base (compensato a strati
# incollati). Stessa immagine, grandezza e lastre = misure che combaciano,
# anche con le lastre o la base stampate in 3D.


def _layout(sizes: List[Tuple[float, float]], max_w: float, gap: float = 3.0
            ) -> Tuple[List[Tuple[float, float]], float, float]:
    """Pezzi in file da sinistra a destra (in basso a sinistra di ognuno)."""
    pos, x, y, row_h, tot_w = [], 0.0, 0.0, 0.0, 0.0
    for w, h in sizes:
        if x > 0 and x + w > max_w:
            x, y, row_h = 0.0, y + row_h + gap, 0.0
        pos.append((x, y))
        x += w + gap
        row_h = max(row_h, h)
        tot_w = max(tot_w, x - gap)
    return pos, tot_w, y + row_h


def _quadro_common(p: dict, ctx: Ctx, plate_t: float) -> Tuple["LY.Source", "LY.Dims"]:
    src = LY.load(_img_bytes(p), p["background"])
    ctx.notes += src.notes
    return src, LY.dims(src.aspect, p["size"], int(p["layers"]), p["spacing"], plate_t, LY.CLEAR_LASER)


def build_quadro_lastre(p: dict, ctx: Ctx) -> R.Program:
    src, dm = _quadro_common(p, ctx, 3.0)
    cell = ctx.cell
    n = dm.n
    nx, ny = max(1, int(round(dm.img_w / cell))), max(1, int(round(dm.img_h / cell)))
    b, notes = LY.bands(src, n, nx, ny, invert=p["glow"] == "chiare", cell=cell)
    ctx.notes += notes
    masks = LY.layer_masks(b, n, cell, cumulative=False)
    bed_w = float((ctx.machine.get("bed") or {}).get("x") or 300)
    pos, tw, th = _layout([(dm.plate_w, dm.plate_h)] * n, max(bed_w - 10, dm.plate_w))
    cv = Canvas(tw, th, cell, margin=2.0)
    engrave, cut = cv.blank(), cv.blank()
    for k, ((x, y), m) in enumerate(zip(pos, masks), start=1):
        X, Y = x - tw / 2, y - th / 2
        cut |= cv.rect(X, Y, X + dm.plate_w, Y + dm.plate_h, 1.0)
        c0, r0 = cv.px(X + LY.MARGIN, Y + dm.img_y1)
        c0, r0 = int(round(c0)), int(round(r0))
        engrave[r0:r0 + ny, c0:c0 + nx] |= m[:cv.ny - r0, :cv.nx - c0]
        engrave |= cv.text(str(k), "pieno", LY.NUM_SIZE, X + dm.plate_w / 2, Y + LY.SLOT_ZONE / 2)
    ctx.notes.append(f"{n} lastre da {dm.plate_w:.1f} x {dm.plate_h:.1f} mm: la 1 va dietro, la {n} "
                     "davanti (il numero è inciso in basso, dove entra nella fessura).")
    ctx.notes.append("Lascia la pellicola protettiva sul lato sotto; incidi sul lato sopra e poi "
                     "togli tutto. Una lastra sola alla volta va bene uguale: i numeri dicono l'ordine.")
    return _program(cv, ctx, engrave=engrave, cut=cut)


def build_quadro_base(p: dict, ctx: Ctx) -> R.Program:
    src, dm = _quadro_common(p, ctx, p["plate_t"])
    t = p["sheet_t"]
    n_ch, n_sl = LY.laser_base_layers(dm, t)
    bw, bd = dm.base_w, dm.base_d
    cell = ctx.cell
    bed_w = float((ctx.machine.get("bed") or {}).get("x") or 300)
    pos, tw, th = _layout([(bw, bd)] * (n_ch + n_sl), max(bed_w - 10, bw))
    cv = Canvas(tw, th, cell, margin=2.0)
    engrave, cut = cv.blank(), cv.blank()
    cx0, cy0, cx1, cy1 = dm.channel
    for i, (x, y) in enumerate(pos):
        X, Y = x - tw / 2, y - th / 2
        piece = cv.rect(X, Y, X + bw, Y + bd, 1.5)
        if i < n_sl:
            for k in range(1, dm.n + 1):
                sy = Y + dm.slot_y(k)
                piece &= ~cv.rect(X + LY.SIDE, sy - dm.slot_w / 2, X + LY.SIDE + dm.slot_len, sy + dm.slot_w / 2)
                if i == 0:
                    engrave |= cv.text(str(k), "pieno", min(LY.NUM_SIZE, dm.spacing - dm.slot_w - 1),
                                       X + LY.SIDE / 2, sy)
        else:
            piece &= ~cv.rect(X + cx0, Y + cy0, X + cx1, Y + bd + 2)
        cut |= piece
    ctx.notes.append(f"Base {bw:.0f} x {bd:.0f} mm: {n_sl} strati con le fessure (quello con i numeri "
                     f"sopra) e {n_ch} a U, aperti dietro per il cavo. Incollali allineando i bordi: "
                     "prima le U, poi quelli con le fessure.")
    ctx.notes.append(f"Fessure per lastre da {dm.plate_t:g} mm: misura il tuo plexiglass con il calibro, "
                     "può essere 2,8 o 3,2 mm.")
    ctx.notes.append(f"Striscia LED (USB) lunga al massimo {dm.channel[2] - dm.channel[0] - 2:.0f} mm: va "
                     "sul tavolo, dentro il canale, con i LED verso l'alto.")
    return _program(cv, ctx, engrave=engrave, cut=cut)


def _quadro_fields(base: bool) -> List[dict]:
    out = [
        _f("image", "Immagine (PNG o JPEG)", "image", "", assist="disegno", required=True),
        _choice("layers", "Quante lastre", "3", [("2", "2"), ("3", "3"), ("4", "4"), ("5", "5")]),
        _f("size", "Lato più lungo dell'immagine (mm)", "number", 100, min=40, max=250, step=5),
        _choice("background", "Sfondo", "tieni", [("tieni", "Tienilo (il bianco resta vuoto)"),
                                                  ("togli", "Toglilo (IA sul PC)")]),
        _f("spacing", "Distanza fra le lastre (mm)", "number", 8, min=4, max=25, step=1),
    ]
    if base:
        out += [_f("plate_t", "Spessore delle lastre (mm)", "number", 3.0, min=1, max=6, step=0.1),
                _f("sheet_t", "Spessore del materiale della base (mm)", "number", 3.0, min=1.5, max=6,
                   step=0.5)]
    else:
        out.append(_choice("glow", "Cosa si illumina", "scure",
                           [("scure", "Le parti scure (disegni, loghi)"),
                            ("chiare", "Le parti chiare (foto al buio)")]))
    return out


QUADRO_DESC = ("L'immagine divisa in lastre una dietro l'altra, che si infilano in una base con la "
               "striscia LED. Con la stessa immagine e grandezza lastre e base combaciano, anche se "
               "una delle due la stampi in 3D.")

# ------------------------------------------- officina e regali (2026-12-10)
# Ingranaggi, orologio, decorazioni di Natale (stesse forme della stampa 3D,
# fdm/makers3d.py e fdm/gears.py), puzzle col nome, scatola con la
# cerniera flessibile. I contorni precisi (ruote, cerniera) sono vettori.


def _cs_paths(cs) -> List[List[Tuple[float, float]]]:
    out = []
    for poly in cs.to_polygons():
        pts = [(float(x), float(y)) for x, y in poly]
        if len(pts) >= 3:
            out.append(pts + [pts[0]])
    return out


def _vector_program(ctx: Ctx, cut_cs, lines: Optional[List] = None,
                    engrave_cv: Optional[Tuple[Canvas, np.ndarray]] = None) -> R.Program:
    """Taglio vettoriale (con il kerf) di una CrossSection, linee tagliate
    prima (cerniera), incisione facoltativa dalla tela."""
    import manifold3d as mf

    ops: List[object] = []
    if engrave_cv is not None and engrave_cv[1].any():
        cv, ink = engrave_cv
        rows = R.mask_to_rows(ink, cv.cell, -cv.w / 2, cv.h / 2, ctx.ep, ctx.es)
        rows.sort(key=lambda r: -r[0][1])
        ops.append(R.RasterOp(R.merge_rows(rows), "incisione"))
    c = ctx.cut()
    if c is None:
        raise ValueError("Questo pezzo va tagliato: scegli un materiale che il tuo laser taglia "
                         "(compensato, MDF, cartone…).")
    cp, cs_, passes = c
    grown = cut_cs.offset(ctx.kerf / 2, mf.JoinType.Round) if ctx.kerf > 0 else cut_cs
    loops = R.order_cuts(_cs_paths(grown))
    if lines:
        ops.append(R.VectorOp(lines, cp, cs_, passes, "cerniera", "cut"))
    ops.append(R.VectorOp(loops, cp, cs_, passes, "taglio", "cut"))
    return R.Program(ops, ctx.notes).moved_to_origin()


def build_ingranaggi_l(p: dict, ctx: Ctx) -> R.Program:
    import manifold3d as mf

    from ..fdm import gears as GR

    m = float(p["module"])
    z1, z2 = int(p["teeth1"]), int(p["teeth2"])
    bore = float(p["bore"])
    ctx.notes += GR.check_pair(z1, z2, m)
    r1 = GR.radii(z1, m)
    hole = lambda: mf.CrossSection.circle(bore / 2, 48)  # noqa: E731
    g1 = mf.CrossSection([GR.gear_outline(z1, m)])
    if bore > 0:
        g1 = g1 - hole()
    shapes = [g1]
    if p["what"] in ("coppia", "base"):
        d = GR.center_distance(z1, z2, m)
        r2 = GR.radii(z2, m)
        g2 = mf.CrossSection([GR.gear_outline(z2, m)])
        if bore > 0:
            g2 = g2 - hole()
        shapes.append(g2.translate((r1[2] + r2[2] + 4, 0)))
        ctx.notes.append(f"Distanza fra i centri: {d:.2f} mm. Rapporto {z2}:{z1}.")
        if p["what"] == "base":
            if bore <= 0:
                raise ValueError("Per la base serve il foro centrale (per una vite o un tondino).")
            W = r1[2] + d + r2[2] + 12
            Hh = 2 * max(r1[2], r2[2]) + 12
            plate = mf.CrossSection.square((W, Hh)).translate((-(r1[2] + 6), -Hh / 2))
            plate = plate - hole() - hole().translate((d, 0))
            shapes.append(plate.translate((0, -(Hh / 2 + max(r1[2], r2[2]) + 4))))
            ctx.notes.append("Sulla base i fori sono della stessa misura di quelli delle ruote: infila "
                             "una vite o un tondino in ogni foro e incollalo alla base.")
    elif p["what"] == "cremagliera":
        n = max(4, int(p["rack_teeth"]))
        h = 8.0 + 1.25 * m
        rack = mf.CrossSection([GR.rack_outline(m, n, h)])
        shapes.append(rack.translate((-n * math.pi * m / 2, -(r1[2] + h + m + 6))))
    cs = mf.CrossSection.batch_boolean(shapes, mf.OpType.Add)
    ctx.notes.append("Le ruote tagliate dal compensato da 3 mm sono sottili: incollane due o tre una "
                     "sull'altra per un ingranaggio più robusto.")
    return _vector_program(ctx, cs)


def build_orologio_l(p: dict, ctx: Ctx) -> R.Program:
    from ..fdm import makers3d as MK

    D = float(p["size"])
    cv = Canvas(D + 6, D + 6, ctx.cell)
    body, marks, hole = MK.clock_face(cv, D, p["style"], p["face"], p["text"], p["shape"])
    ctx.notes.append("Serve un meccanismo al quarzo da parete con perno da 8 mm: il foro è già "
                     "della misura giusta. Su compensato da 3-4 mm il dado del perno stringe bene.")
    return _program(cv, ctx, engrave=marks & body, cut=body & ~hole)


def build_decorazione_l(p: dict, ctx: Ctx) -> R.Program:
    from ..fdm import makers3d as MK

    size = float(p["size"])
    cv = Canvas(size + 18, size + 18, ctx.cell)
    body = MK.ornament_shape(cv, p["shape"], size, int(p["seed"]))
    ring, hole = MK.ornament_hole(cv, body)
    body = (body | ring) & ~hole
    ink = MK.ornament_ink(cv, p, body, size, img_bytes=_img_bytes)
    if p["border"] == "si":
        rim = erode(body, 2.0, cv.cell)
        ink |= rim & ~erode(rim, 0.7, cv.cell) & ~dilate(hole, 2.0, cv.cell)
    return _program(cv, ctx, engrave=ink, cut=body)


def build_puzzle_nome(p: dict, ctx: Ctx) -> R.Program:
    face = p["face"]
    name = check_text(p["text"], face, "Nome").upper().strip()
    if not name or len(name) > 10:
        raise ValueError("Scrivi un nome da 1 a 10 lettere.")
    hl = float(p["height"])
    margin = max(12.0, hl * 0.25)
    gap = max(5.0, hl * 0.1)
    cell = ctx.cell
    widths = []
    for ch in name:
        if ch == " ":
            widths.append(hl * 0.4)
            continue
        tmp = Canvas(hl * 1.8, hl * 1.6, cell)
        x0, _y0, x1, _y1 = bbox(tmp.text(ch, face, hl, 0, 0), tmp)
        widths.append(x1 - x0)
    W = sum(widths) + gap * (len(widths) - 1) + 2 * margin
    H = hl + 2 * margin
    back = p["backing"] == "si"
    cv = Canvas(W + 4, (2 * H + 6 if back else H) + 4, cell)
    by = (H + 6) / 2 if back else 0.0
    board = cv.rect(-W / 2, by - H / 2, W / 2, by + H / 2, 8)
    pieces = cv.blank()
    x = -W / 2 + margin
    for ch, w in zip(name, widths):
        if ch != " ":
            # lettera piena: i buchi di A, O, R restano attaccati alla lettera
            pieces |= S.fill_holes(cv.text(ch, face, hl, x + w / 2, by))
        x += w + gap
    cut = board & ~pieces
    if back:
        cut |= cv.rect(-W / 2, -by - H / 2, W / 2, -by + H / 2, 8)
        ctx.notes.append("Il secondo pannello è il fondo: incollalo sotto la tavola, così le lettere "
                         "restano nelle loro tasche.")
    ctx.notes.append("Smussa i bordi delle lettere con la carta vetro e usa vernici adatte ai "
                     "bambini. Puoi incollare un pomello su ogni lettera per prenderla meglio.")
    return _program(cv, ctx, cut=cut)


def _hinge_lines(x0: float, length: float, y0: float, h: float, pitch: float = 1.6,
                 gap: float = 3.0, seg: float = 14.0) -> List[List[Tuple[float, float]]]:
    """Cerniera flessibile: righe di tagli sfalsati, perpendicolari alla striscia."""
    lines = []
    n = max(2, int(length / pitch))
    for i in range(n + 1):
        x = x0 + i * length / n
        if i % 2 == 0:
            y = y0 + gap
            while y < y0 + h - gap:
                y1 = min(y + seg, y0 + h - gap)
                lines.append([(x, y), (x, y1)])
                y = y1 + gap
        else:
            y = y0
            first = True
            while y < y0 + h:
                ya = y0 - 1.0 if first else y
                yb = min(y + seg / 2 if first else y + seg, y0 + h + 1.0)
                if yb > ya:
                    lines.append([(x, max(ya, y0 - 1.0)), (x, yb)])
                y = yb + gap
                first = False
    return lines


def build_scatola_cerniera(p: dict, ctx: Ctx) -> R.Program:
    import manifold3d as mf

    W, D, Hh, r = float(p["width"]), float(p["depth"]), float(p["height"]), float(p["radius"])
    t = float(p["thickness"])
    r = max(12.0, min(r, min(W, D) / 2))
    def panel(w, d, rr):
        return mf.CrossSection.square((w - 2 * rr, d)).translate((-(w / 2 - rr), -d / 2)) + \
            mf.CrossSection.square((w, d - 2 * rr)).translate((-w / 2, -(d / 2 - rr))) + \
            mf.CrossSection.batch_boolean([mf.CrossSection.circle(rr, 64).translate((sx * (w / 2 - rr), sy * (d / 2 - rr)))
                                           for sx in (-1, 1) for sy in (-1, 1)], mf.OpType.Add)
    base = panel(W, D, r)
    # la parete gira attorno al fondo: lunghezza sulla linea media della parete
    rm = r + t / 2
    straight_w, straight_d = W - 2 * r, D - 2 * r
    arc = math.pi * rm / 2
    L = 2 * straight_w + 2 * straight_d + 4 * arc
    strip = mf.CrossSection.square((L, Hh))
    lines = []
    x = 0.0
    for seg_len in (straight_w, straight_d, straight_w, straight_d):
        x += seg_len
        lines += _hinge_lines(x - 2.0, arc + 4.0, 0.0, Hh)
        x += arc
    lid = panel(W, D, r)
    lip = panel(W - 2 * t - 0.4, D - 2 * t - 0.4, max(2.0, r - t - 0.2))
    gap = 6.0
    shapes = [base.translate((W / 2, D / 2)),
              lid.translate((W * 1.5 + gap, D / 2)),
              lip.translate((W * 2.5 + 2 * gap, D / 2)),
              strip.translate((0, D + gap))]
    moved_lines = [[(a, b + D + gap) for a, b in ln] for ln in lines]
    cs = mf.CrossSection.batch_boolean(shapes, mf.OpType.Add)
    ctx.notes.append(f"La parete è una striscia lunga {L:.0f} mm: la cerniera la fa piegare negli angoli. "
                     "Piegala piano, avvolgila attorno al fondo e incollala; incolla il pezzo più "
                     "piccolo sotto il coperchio, così il coperchio sta fermo.")
    ctx.notes.append("La cerniera funziona su compensato o MDF da 3 mm. Se la striscia è più lunga del "
                     "piano del laser, riduci le misure.")
    return _vector_program(ctx, cs, moved_lines)


FACE = _f("face", "Carattere", FONT_FIELD, "pieno")
MATERIAL_FIELD = "material"

def build_stencil(p: dict, ctx: Ctx) -> R.Program:
    """Stencil (fdm/stencil.py): si taglia il contorno del foglio e dei buchi."""
    cv, material, _holes, notes = ST.layout(p, ctx.cell)
    ctx.notes += notes
    ctx.notes.append("Per gli stencil usa carta, cartoncino o cartone sottile: si tagliano bene e "
                     "restano piatti. Fissa il foglio al piano perché non si sollevi durante il taglio.")
    return _program(cv, ctx, cut=material)


def MK_ornament_fields() -> List[dict]:
    from ..fdm import makers3d as MK
    return MK.ornament_content_fields("", "corsivo")


KINDS: Dict[str, dict] = {
    "foto": {"label": "Foto incisa", "group": "Foto",
             "desc": "Incidi una foto su legno, cartone, pelle o ardesia, come i software dei laser: a "
                     "puntini o a sfumature. Puoi togliere lo sfondo e ritagliare la forma.",
             "fields": [
                 _f("image", "Foto (PNG o JPEG)", "image", "", assist="foto", required=True),
                 _f("width", "Larghezza (mm)", "number", 100, min=20, max=400, step=5),
                 _choice("dither", "Come rendere i grigi", "puntini",
                         [("puntini", "Puntini (consigliato)"), ("retino", "Retino ordinato"),
                          ("sfumature", "Sfumature (potenza variabile)"), ("soglia", "Bianco e nero")]),
                 _choice("background", "Sfondo", "tieni", [("tieni", "Tienilo"), ("ritaglia", "Toglilo (IA sul PC)")]),
                 _choice("frame", "Ritaglia il pezzo", "nessuno",
                         [("nessuno", "No, solo incisione"), ("rettangolo", "Rettangolo"),
                          ("cerchio", "Cerchio"), ("contorno", "Seguendo il soggetto")]),
                 _choice("ring", "Occhiello per portachiavi", "no",
                         [("no", "No"), ("sopra", "In alto"), ("sinistra", "A sinistra"),
                          ("destra", "A destra")],
                         show_if={"frame": ["rettangolo", "cerchio", "contorno"]}),
                 _choice("subject", "Nella foto c'è", "persona",
                         [("persona", "Una persona"), ("altro", "Altro")],
                         show_if={"background": ["ritaglia"]}),
                 _f("brightness", "Luminosità", "number", 0, min=-50, max=50, step=5, advanced=True),
                 _f("contrast", "Contrasto", "number", 10, min=-50, max=50, step=5, advanced=True),
                 _choice("negative", "Negativo", "no", [("no", "No"), ("si", "Sì")], advanced=True),
             ]},
    "scritta": {"label": "Scritta piena", "group": "Scritte e forme",
                "desc": "Una scritta incisa piena (non solo il contorno), da sola o ritagliata come "
                        "targhetta. Puoi aggiungere una foto o un disegno, tuoi o creati con l'IA.",
                "fields": [
                    _f("text", "Scritta", "text", "Ciao", max=30),
                    _f("text2", "Seconda riga (facoltativa)", "text", "", max=40),
                    FACE,
                    _f("height", "Altezza delle lettere (mm)", "number", 20, min=3, max=150, step=1),
                    *_pic_fields(size=40),
                    _choice("cut", "Ritaglia", "no",
                            [("no", "No"), ("rettangolo", "Rettangolo attorno"), ("lettere", "Seguendo le lettere")]),
                    _f("margin", "Margine del ritaglio (mm)", "number", 4, min=1, max=20, step=0.5, advanced=True),
                    _choice("angle", "Direzione delle righe", "0",
                            [("0", "Orizzontali"), ("45", "Diagonali"), ("90", "Verticali")], advanced=True),
                ]},
    "portachiavi": {"label": "Portachiavi in legno", "group": "Idee",
                    "desc": "Portachiavi ritagliato con il nome inciso e il foro per l'anello.",
                    "fields": [
                        _f("text", "Scritta", "text", "Luca", max=14),
                        _choice("shape", "Forma", "tondo",
                                [("tondo", "Tondo"), ("rettangolo", "Rettangolo"), ("osso", "Osso"),
                                 ("cuore", "Cuore"), ("scudo", "Scudo"), ("lettere", "Segue la scritta")]),
                        _f("size", "Grandezza (mm)", "number", 45, min=25, max=90, step=1),
                        FACE,
                        *_pic_fields(pos=False),
                        _choice("border", "Bordino inciso", "si", [("si", "Sì"), ("no", "No")], advanced=True),
                    ]},
    "targhetta": {"label": "Targhetta / insegna", "group": "Idee",
                  "desc": "Targhetta per porta, scrivania o regalo, con 1–2 righe, bordino e fori.",
                  "fields": [
                      _f("text", "Scritta", "text", "Studio Rossi", max=30),
                      _f("text2", "Seconda riga (facoltativa)", "text", "Maker", max=40),
                      _choice("shape", "Forma", "rettangolo",
                              [("rettangolo", "Rettangolo"), ("ovale", "Ovale"), ("pillola", "Pillola")]),
                      _f("width", "Larghezza (mm)", "number", 150, min=40, max=400, step=5),
                      _f("height", "Altezza (mm)", "number", 50, min=20, max=200, step=5),
                      FACE,
                      *_pic_fields(),
                      _choice("holes", "Fori per le viti", "si", [("si", "Sì"), ("no", "No")]),
                      _choice("border", "Bordino inciso", "si", [("si", "Sì"), ("no", "No")], advanced=True),
                  ]},
    "sottobicchiere": {"label": "Sottobicchiere", "group": "Idee",
                       "desc": "Sottobicchiere con scritta e decorazione, o con una tua foto.",
                       "fields": [
                           _choice("shape", "Forma", "tondo",
                                   [("tondo", "Tondo"), ("quadrato", "Quadrato"), ("esagono", "Esagono")]),
                           _f("size", "Misura (mm)", "number", 95, min=60, max=150, step=5),
                           _f("text", "Scritta", "text", "Casa Rossi", max=20),
                           _choice("deco", "Decorazione", "cornice",
                                   [("nessuna", "Nessuna"), ("cornice", "Cornice"), ("raggi", "Raggi"),
                                    ("stelle", "Stelle"), ("foto", "Una foto")]),
                           _f("image", "Foto", "image", "", assist="foto", required=True, show_if={"deco": ["foto"]}),
                           FACE,
                       ]},
    "segnalibro": {"label": "Segnalibro", "group": "Idee",
                   "desc": "Segnalibro con il nome in verticale, un motivo e il foro per il nastrino.",
                   "fields": [
                       _f("text", "Scritta", "text", "Buona lettura", max=24),
                       _choice("pattern", "Motivo", "stelle",
                               [("nessuno", "Nessuno"), ("stelle", "Stelle"), ("cuori", "Cuori"), ("onde", "Onde")]),
                       _f("width", "Larghezza (mm)", "number", 45, min=30, max=70, step=1),
                       _f("height", "Lunghezza (mm)", "number", 150, min=100, max=220, step=5),
                       _f("face", "Carattere", FONT_FIELD, "corsivo"),
                   ]},
    # material: materiale proposto quando si sceglie l'idea (il cartoncino
    # si taglia in fretta; sul compensato lo stencil verrebbe lento e rigido)
    "stencil": {"label": "Stencil", "group": "Idee", "desc": ST.DESC, "fields": ST.fields(laser=True),
                "material": "cartoncino"},
    "quadro_lastre": {"label": "Quadro a strati: le lastre", "group": "Idee",
                      "desc": QUADRO_DESC + " Lastre in plexiglass trasparente: serve un laser CO2 o UV.",
                      "fields": _quadro_fields(False), "material": "acrilico_trasparente"},
    "quadro_base": {"label": "Quadro a strati: la base", "group": "Idee",
                    "desc": QUADRO_DESC + " Base in compensato o MDF a strati incollati.",
                    "fields": _quadro_fields(True), "material": "compensato_3"},
    "ingranaggi": {"label": "Ingranaggi", "group": "Officina",
                   "desc": "Ruote dentate che ingranano davvero (profilo a evolvente): una ruota, una coppia "
                           "con la base, o ruota e cremagliera. Contorni tagliati precisi.",
                   "fields": [
                       _choice("what", "Cosa tagliare", "coppia",
                               [("ruota", "Una ruota"), ("coppia", "Due ruote che ingranano"),
                                ("base", "Due ruote con la base"), ("cremagliera", "Ruota e cremagliera")]),
                       _choice("module", "Modulo (grandezza dei denti)", "3",
                               [("2", "2 mm"), ("3", "3 mm (consigliato)"), ("4", "4 mm"), ("5", "5 mm")]),
                       _f("teeth1", "Denti della ruota piccola", "number", 12, min=8, max=80, step=1),
                       _f("teeth2", "Denti della ruota grande", "number", 24, min=8, max=120, step=1,
                          show_if={"what": ["coppia", "base"]}),
                       _f("rack_teeth", "Denti della cremagliera", "number", 10, min=4, max=40, step=1,
                          show_if={"what": ["cremagliera"]}),
                       _f("bore", "Foro centrale (mm, 0 = nessuno)", "number", 4, min=0, max=30, step=0.5),
                   ]},
    "orologio": {"label": "Orologio da parete", "group": "Idee",
                 "desc": "Quadrante tondo, quadrato o esagonale con numeri, tacche o punti incisi, una "
                         "scritta e il foro per il meccanismo al quarzo.",
                 "fields": [
                     _f("size", "Diametro (mm)", "number", 250, min=120, max=500, step=10),
                     _choice("shape", "Forma", "tondo", [("tondo", "Tondo"), ("quadrato", "Quadrato"),
                                                         ("esagono", "Esagono")]),
                     _choice("style", "Numeri", "arabi", [("arabi", "1, 2, 3…"), ("romani", "Romani (XII, III…)"),
                                                          ("tacche", "Solo tacche"), ("punti", "Solo punti")]),
                     _f("text", "Scritta (facoltativa)", "text", "", max=24),
                     _f("face", "Carattere", FONT_FIELD, "pieno"),
                 ]},
    "decorazione": {"label": "Decorazione di Natale", "group": "Idee",
                    "desc": "Pallina, stella, alberello, cuore o fiocco di neve da appendere, con un nome "
                            "o un disegno inciso.",
                    "fields": [
                        _choice("shape", "Forma", "fiocco",
                                [("pallina", "Pallina"), ("stella", "Stella"), ("albero", "Alberello"),
                                 ("fiocco", "Fiocco di neve"), ("cuore", "Cuore")]),
                        *MK_ornament_fields(),
                        _f("size", "Grandezza (mm)", "number", 80, min=40, max=200, step=5),
                        _f("face", "Carattere", FONT_FIELD, "corsivo",
                           show_if={"shape": ["pallina", "stella", "albero", "cuore"], "content": ["nome"]}),
                        _choice("border", "Bordino inciso", "si", [("si", "Sì"), ("no", "No")]),
                        _f("seed", "Variante del fiocco", "number", 1, min=1, max=999, step=1,
                           show_if={"shape": ["fiocco"]}),
                    ]},
    "puzzle_nome": {"label": "Puzzle col nome", "group": "Idee",
                    "desc": "Tavoletta con il nome di un bambino: ogni lettera si stacca e torna al suo "
                            "posto. Con il fondo da incollare le lettere restano nelle loro tasche.",
                    "fields": [
                        _f("text", "Nome", "text", "LUCA", max=10),
                        _f("height", "Altezza delle lettere (mm)", "number", 60, min=30, max=120, step=5),
                        _f("face", "Carattere", FONT_FIELD, "arrotondato"),
                        _choice("backing", "Fondo da incollare sotto", "si", [("si", "Sì"), ("no", "No")]),
                    ]},
    "scatola_cerniera": {"label": "Scatola con cerniera flessibile", "group": "Idee",
                         "desc": "Scatola con gli angoli tondi: la parete è una striscia sola che si piega "
                                 "grazie a una cerniera di tagli, con fondo e coperchio.",
                         "material": "compensato_3",
                         "fields": [
                             _f("width", "Larghezza (mm)", "number", 100, min=50, max=250, step=5),
                             _f("depth", "Profondità (mm)", "number", 70, min=40, max=250, step=5),
                             _f("height", "Altezza (mm)", "number", 50, min=20, max=150, step=5),
                             _f("radius", "Raggio degli angoli (mm)", "number", 20, min=12, max=60, step=1),
                             _f("thickness", "Spessore del materiale (mm)", "number", 3, min=2, max=4, step=0.5),
                         ]},
    "prova": {"label": "Griglia di prova", "group": "Prove",
              "desc": "Prova potenza e velocità su un ritaglio del tuo materiale: poi usi i valori della "
                      "casella venuta meglio.",
              "fields": [
                  _choice("mode", "Cosa provare", "incisione", [("incisione", "Incisione"), ("taglio", "Taglio")]),
                  _f("power_min", "Potenza minima (%)", "number", 20, min=1, max=100, step=5),
                  _f("power_max", "Potenza massima (%)", "number", 100, min=5, max=100, step=5),
                  _f("speed_min", "Velocità minima (mm/min)", "number", 500, min=50, max=20000, step=50),
                  _f("speed_max", "Velocità massima (mm/min)", "number", 4000, min=100, max=30000, step=50),
                  _f("rows", "Righe (potenze)", "number", 5, min=2, max=10, step=1),
                  _f("cols", "Colonne (velocità)", "number", 5, min=2, max=10, step=1),
              ]},
    "disegno": {"label": "Il tuo disegno (SVG/DXF)", "group": "Scritte e forme",
                "desc": "Carica un disegno: puoi riempire l'interno delle forme (incisione piena), "
                        "incidere il contorno o tagliarlo, e farne tante copie.",
                "fields": [
                    _f("file", "Disegno (SVG o DXF)", "file", "", required=True),
                    _choice("inside", "Interno delle forme chiuse", "riempi",
                            [("riempi", "Riempi (incisione piena)"), ("niente", "Lascia vuoto")]),
                    _choice("outline", "Contorno", "niente",
                            [("niente", "Niente"), ("incidi", "Incidi la linea"), ("taglia", "Taglia")]),
                    _f("scale", "Scala (%)", "number", 100, min=5, max=1000, step=5),
                    _choice("angle", "Direzione delle righe", "0",
                            [("0", "Orizzontali"), ("45", "Diagonali"), ("90", "Verticali")], advanced=True),
                ]},
}

BUILDERS = {"foto": build_foto, "scritta": build_scritta, "portachiavi": build_portachiavi,
            "targhetta": build_targhetta, "sottobicchiere": build_sottobicchiere,
            "segnalibro": build_segnalibro, "prova": build_prova, "disegno": build_disegno,
            "stencil": build_stencil, "quadro_lastre": build_quadro_lastre,
            "quadro_base": build_quadro_base, "ingranaggi": build_ingranaggi_l,
            "orologio": build_orologio_l, "decorazione": build_decorazione_l,
            "puzzle_nome": build_puzzle_nome, "scatola_cerniera": build_scatola_cerniera}

INTERVALS = {"fine": 0.08, "normale": 0.1, "veloce": 0.15}


def kinds() -> List[dict]:
    faces = [[f["id"], f["label"]] for f in S.fonts3d.faces()]
    out = []
    for k, d in KINDS.items():
        fields = []
        for f in d["fields"]:
            f = dict(f)
            if f["type"] == FONT_FIELD:
                f["type"] = "choice"
                f["options"] = faces
            fields.append(f)
        item = {"id": k, "label": d["label"], "group": d["group"], "desc": d["desc"], "fields": fields}
        if d.get("material"):
            item["material"] = d["material"]
        out.append(item)
    return out


def parse(kind: str, raw: Optional[dict]) -> dict:
    if kind not in KINDS:
        raise ValueError("tipo non valido: " + ", ".join(KINDS))
    return S.parse_fields(KINDS[kind]["fields"], raw)


def build(kind: str, params: Optional[dict], machine: dict, material: str = "compensato_3",
          overrides: Optional[dict] = None, quality: str = "normale",
          do_cut: bool = True, for_export: bool = False) -> R.Program:
    """for_export: solo per scaricare l'SVG (2026-12-10): un materiale che
    questo laser non lavora non blocca, il file serve per un altro laser."""
    p = parse(kind, params)
    pre = preset_for(machine, material)
    if pre["blocked"] and not for_export:
        raise ValueError(pre["fit_note"])
    export_note = ("Questo file è per un altro laser: " + pre["fit_note"]) if pre["blocked"] else None
    fit_note = pre["fit_note"] if pre["fit"] == W.TRICK else None
    ov = overrides or {}
    pre = {"engrave": dict(pre["engrave"]), "cut": dict(pre["cut"]) if pre["cut"] else None,
           "invert": pre["invert"]}
    for key, sub, name in (("engrave_power", "engrave", "power"), ("engrave_speed", "engrave", "speed"),
                           ("cut_power", "cut", "power"), ("cut_speed", "cut", "speed"),
                           ("cut_passes", "cut", "passes")):
        if ov.get(key) not in (None, "") and pre.get(sub) is not None:
            v = float(ov[key])
            if name == "power" and not 1 <= v <= 100:
                raise ValueError("Potenza fra 1 e 100%.")
            if name == "speed" and not 10 <= v <= 30000:
                raise ValueError("Velocità fra 10 e 30000 mm/min.")
            if name == "passes" and not 1 <= v <= 20:
                raise ValueError("Passate fra 1 e 20.")
            pre[sub][name] = int(v) if name == "passes" else v
    if quality not in INTERVALS:
        raise ValueError("qualità: fine, normale o veloce")
    kerf = float(((machine.get("laser") or {}).get("kerf")) or 0.1)
    ctx = Ctx(machine, pre, INTERVALS[quality], kerf, do_cut)
    if fit_note:
        ctx.notes.append(fit_note)
    if export_note:
        ctx.notes.append(export_note)
    prog = BUILDERS[kind](p, ctx)
    return prog


# ------------------------------------------------------------ mappa della citta' (2026-12-10)


def build_mappa_citta(p: dict, ctx: Ctx) -> R.Program:
    from .. import maps
    W = float(p["size"])
    km = float(p["size_km"])
    shape = p["shape"]
    title = (p["title"] or "").strip()
    face = p["face"]
    th_h = W * 0.09 if title else 0.0
    H = W + (th_h * 1.8 if title else 0)
    cv = Canvas(W + 6, H + 6, ctx.cell)
    lat, lon, name = maps.locate(p["place"], p.get("center", ""))
    roads, water, rivers = maps.features(lat, lon, km * 1000.0, p["small"] == "si")
    if not roads:
        raise ValueError("In questa zona non trovo strade: controlla il luogo o allarga la zona.")
    k = W / (km * 1000.0)                    # mm per metro
    cy = th_h * 0.9 if title else 0.0         # centro della mappa (sopra il titolo)
    if shape == "tondo":
        frame = cv.ellipse(0, cy, W / 2)
    elif shape == "cuore":
        frame = _shape(cv, "cuore", W, W)
        frame = np.roll(frame, -int(round(cy / cv.cell)), axis=0)
    else:
        frame = cv.rect(-W / 2, cy - W / 2, W / 2, cy + W / 2, 3)
    lw = float(p["line"])
    lines = [(pts, max(0.25, maps.ROAD_W[kind] * lw * 0.5)) for kind, pts in roads]
    polys = []
    if p["water"] == "si":
        polys = water
        lines += [(pts, wd * lw * 0.6) for wd, pts in rivers]

    def draw(d):                       # tutto in una passata: migliaia di strade
        for poly in polys:
            if len(poly) > 2:
                d.polygon([cv.px(x * k, y * k + cy) for x, y in poly], fill=255)
        for pts, w in lines:
            xy = [cv.px(x * k, y * k + cy) for x, y in pts]
            wp = max(1, int(round(w / cv.cell)))
            d.line(xy, fill=255, width=wp, joint="curve")
            rp = w / 2 / cv.cell
            for ex, ey in (xy[0], xy[-1]):
                d.ellipse([ex - rp, ey - rp, ex + rp, ey + rp], fill=255)
    ink = cv.draw(draw)
    inner = erode(frame, 2.5, cv.cell)
    ink &= inner
    body = frame
    if title:
        lab = check_text(title, face, "Titolo")
        tw = S.fit_height(lab, face, th_h, W * 0.9)
        ty = cy - W / 2 - th_h * 0.85
        tink = cv.text(lab, face, tw, 0, ty)
        band = cv.rect(-W / 2, ty - th_h * 0.8, W / 2, cy, 3)
        body = frame | band
        ink |= tink
    if p["border"] == "si":
        ink |= frame & ~erode(frame, 1.0, cv.cell)
    ctx.notes += [maps.place_note(lat, lon, name, p.get("center", "")), maps.ATTRIBUTION,
                  "Le strade sono incise: su compensato chiaro o sughero vengono scure e nitide. "
                  "Per un regalo: aggiungi il titolo con la data o le coordinate."]
    return _program(cv, ctx, engrave=ink & body, cut=body)


KINDS["mappa_citta"] = {
    "label": "Mappa della città", "group": "Idee",
    "desc": "Le strade della tua città, del quartiere o di un luogo del cuore incise nel legno, "
            "tonda, quadrata o a cuore, con il titolo sotto. Serve internet.",
    "fields": [
        _f("place", "Luogo (o coordinate)", "text", "Piazza del Duomo, Milano", max=80),
        _f("center", "Centro della zona", "text", "", max=40, hidden=True),
        _f("size_km", "Lato della zona (km)", "number", 2, min=0.3, max=15, step=0.1),
        _f("size", "Lato della mappa (mm)", "number", 180, min=60, max=400, step=5),
        _choice("shape", "Forma", "tondo", [("tondo", "Tonda"), ("quadrato", "Quadrata"), ("cuore", "Cuore")]),
        _f("title", "Titolo sotto (facoltativo)", "text", "Milano", max=30),
        _f("face", "Carattere", FONT_FIELD, "alto"),
        _choice("water", "Fiumi e laghi", "si", [("si", "Sì"), ("no", "No")]),
        _choice("small", "Anche vie piccole e sentieri", "si", [("si", "Sì"), ("no", "No: solo strade")]),
        _f("line", "Spessore delle strade", "number", 1, min=0.4, max=3, step=0.1, advanced=True),
        _choice("border", "Bordino inciso", "si", [("si", "Sì"), ("no", "No")]),
    ],
}
BUILDERS["mappa_citta"] = build_mappa_citta


# ------------------------------------------------------------ quadrante da polso (2026-12-11)


def build_polso_l(p: dict, ctx: Ctx) -> R.Program:
    """Stesso quadrante della stampa 3D: indici e immagine incisi a righe,
    il motivo dello sfondo a vettori (linee nitide anche a 0,1 mm)."""
    from ..fdm import makers3d as MK

    D = float(p["size"])
    cv = Canvas(D + 4, D + 4, ctx.cell, margin=3.0)
    body, marks, holes, warn = MK.watch_parts(cv, p)
    lines, img = MK.watch_decor(cv, D, p, body, marks, holes, step=0.5, gap=0.3, edge=0.4,
                                img_bytes=_img_bytes)
    disc = body & ~holes
    engrave = disc & (marks | img)
    x_left, y_top = -cv.w / 2, cv.h / 2
    ops: List[object] = []
    rows = R.mask_to_rows(engrave, cv.cell, x_left, y_top, ctx.ep, ctx.es) if engrave.any() else []
    if rows:
        rows.sort(key=lambda r: -r[0][1])
        ops.append(R.RasterOp(R.merge_rows(rows), "incisione"))
    if lines:
        ops.append(R.VectorOp(lines, ctx.ep, ctx.es, 1, "motivo dello sfondo", "line"))
    c = ctx.cut()
    if c:
        cp, cs_, passes = c
        grown = dilate(disc, ctx.kerf / 2, cv.cell) if ctx.kerf > 0 else disc
        loops = R.mask_contours(grown, cv.cell, x_left, y_top)
        ops.append(R.VectorOp(R.order_cuts(loops), cp, cs_, passes, "taglio", "cut"))
        ctx.notes.append("Per un quadrante tagliato serve materiale sottile (0,3-0,8 mm): impiallacciatura "
                         "di legno, cartoncino o pelle sottile. Il compensato da 3 mm è troppo spesso per "
                         "stare sotto le lancette.")
    else:
        ctx.notes.append("Sul metallo il laser a diodo incide soltanto: usa un quadrante grezzo già forato "
                         f"da {D:g} mm (si trovano per NH35/NH36) o un disco anodizzato, e centralo bene "
                         "con il contorno prima di incidere. La finestra della data va poi aperta a mano.")
    ctx.notes += [
        "Il quadrante non ha i piedini: si fissa sul movimento con i bollini biadesivi per quadranti "
        "(«dial dots»).",
        "Foro centrale e finestra della data cambiano da un movimento all'altro: prova prima su un "
        "cartoncino, appoggialo sul movimento e correggi le misure fra le impostazioni avanzate.",
        "Il motivo dello sfondo sono linee sottili: se si vedono poco, abbassa la velocità o fai una "
        "seconda passata.",
    ] + warn
    if not ops:
        raise ValueError("Non c'è niente da incidere o tagliare.")
    return R.Program(ops, ctx.notes).moved_to_origin()


def _polso_laser_fields() -> List[dict]:
    from ..fdm import makers3d as MK
    return MK.WATCH_BASE_FIELDS + MK.decor_fields() + MK.WATCH_ADV_FIELDS


KINDS["polso"] = {
    "label": "Quadrante per orologio da polso", "group": "Idee",
    "desc": "Quadrante da 28,5 mm (movimenti NH35/NH36) con indici, scritte, uno sfondo a raggi, onde o "
            "quadretti o una tua immagine: inciso su alluminio anodizzato o tagliato da materiale sottile.",
    "fields": _polso_laser_fields(),
}
BUILDERS["polso"] = build_polso_l


# ------------------------------------------------ oggetto copiato dal video (2026-12-26)

from . import scan_slices as _SCAN  # noqa: E402

KINDS["oggetto"] = _SCAN.KIND
BUILDERS["oggetto"] = _SCAN.build
