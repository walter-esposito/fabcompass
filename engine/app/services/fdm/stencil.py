"""Stencil (2026-11-23): mascherine con motivi di Natale, fiori, Pasqua e
Halloween (o una scritta) da stampare in 3D o tagliare col laser.

Codice e disegni originali di FabCompass: ogni motivo e' fatto di forme
semplici (cerchi, ellissi, poligoni, linee spesse) sulla tela di signs3d.

Uno stencil e' un foglio con dei buchi: le parti di foglio chiuse dentro
un buco (il centro di una margherita, gli occhi della zucca, l'interno
della "O") cadrebbero. `bridge` le tiene attaccate con dei ponticelli,
scelti dove il collegamento e' piu' corto, finche' il foglio e' un pezzo
unico. Lo stesso disegno serve a FDM (lastrina estrusa) e laser (taglio
dei contorni: vedi laser/ideas.py).
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Sequence, Tuple

import numpy as np
from scipy import ndimage

from . import signs3d as S
from .signs3d import (Canvas, Model, Part, _choice, _Ctx, _f, FONT_FIELD, check_text, dilate,
                      erode, extrude, star_pts)

Pt = Tuple[float, float]


# ================================================================ disegno

class Pen:
    """Disegna in coordinate normalizzate: (0, 0) centro del motivo,
    1 = meta' del lato del riquadro (s/2 mm)."""

    def __init__(self, cv: Canvas, cx: float, cy: float, s: float):
        self.cv, self.cx, self.cy, self.r = cv, cx, cy, s / 2

    def p(self, x: float, y: float) -> Pt:
        return self.cx + x * self.r, self.cy + y * self.r

    def poly(self, pts: Sequence[Pt]) -> np.ndarray:
        return self.cv.polygon([self.p(x, y) for x, y in pts])

    def circle(self, x: float, y: float, rad: float) -> np.ndarray:
        return self.cv.circles([(*self.p(x, y), rad * self.r)])

    def ellipse(self, x: float, y: float, rx: float, ry: float, deg: float = 0.0) -> np.ndarray:
        a = math.radians(deg)
        pts = []
        for t in np.linspace(0, 2 * math.pi, 72, endpoint=False):
            ex, ey = rx * math.cos(t), ry * math.sin(t)
            pts.append((x + ex * math.cos(a) - ey * math.sin(a), y + ex * math.sin(a) + ey * math.cos(a)))
        return self.poly(pts)

    def line(self, pts: Sequence[Pt], w: float) -> np.ndarray:
        return self.cv.stroke([self.p(x, y) for x, y in pts], w * self.r)

    def rect(self, x0: float, y0: float, x1: float, y1: float, rr: float = 0.0) -> np.ndarray:
        (a, b), (c, d) = self.p(x0, y0), self.p(x1, y1)
        return self.cv.rect(a, b, c, d, rr * self.r)

    def star(self, x: float, y: float, rad: float, n: int = 5, inner: float = 0.45,
             rot: float = 90.0) -> np.ndarray:
        cx, cy = self.p(x, y)
        return self.cv.polygon(star_pts(cx, cy, rad * self.r, n, inner, rot))


def _arc(x: float, y: float, rad: float, a0: float, a1: float, n: int = 24) -> List[Pt]:
    return [(x + rad * math.cos(math.radians(a)), y + rad * math.sin(math.radians(a)))
            for a in np.linspace(a0, a1, n)]


# ---------------------------------------------------------------- Natale

def m_stella(d: Pen) -> np.ndarray:
    return d.star(0, -0.04, 0.98, 5, 0.42)


def m_albero(d: Pen) -> np.ndarray:
    tiers = d.poly([(-0.85, -0.55), (0.85, -0.55), (0, 0.0)]) | \
        d.poly([(-0.68, -0.22), (0.68, -0.22), (0, 0.38)]) | \
        d.poly([(-0.5, 0.12), (0.5, 0.12), (0, 0.66)])
    return tiers | d.rect(-0.13, -0.92, 0.13, -0.5) | d.star(0, 0.8, 0.2, 5, 0.45)


def m_fiocco(d: Pen) -> np.ndarray:
    m = d.cv.blank()
    for a in range(90, 450, 60):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        m |= d.line([(0, 0), (0.92 * ca, 0.92 * sa)], 0.11)
        for k, ln in ((0.5, 0.3), (0.74, 0.2)):
            bx, by = k * ca, k * sa
            for da in (-45, 45):
                b = math.radians(a + da)
                m |= d.line([(bx, by), (bx + ln * math.cos(b), by + ln * math.sin(b))], 0.08)
    return m | d.circle(0, 0, 0.18)


def m_pallina(d: Pen) -> np.ndarray:
    ball = d.circle(0, -0.18, 0.72)
    cap = d.rect(-0.2, 0.5, 0.2, 0.7, 0.04)
    ring = d.line(_arc(0, 0.8, 0.13, -30, 210), 0.07)
    # due fasce di foglio attraverso la pallina: decorazione e piu' rigidita'
    bands = d.line([(-0.8, -0.02), (0.8, 0.12)], 0.08) | d.line([(-0.8, -0.42), (0.8, -0.28)], 0.08)
    return (ball & ~bands) | cap | ring


def m_campana(d: Pen) -> np.ndarray:
    side = [(-0.12, 0.72), (-0.34, 0.6), (-0.42, 0.3), (-0.48, -0.1), (-0.62, -0.42),
            (-0.78, -0.58)]
    pts = side + [(x * -1, y) for x, y in reversed(side)]
    bell = d.poly(pts) | d.circle(0, 0.7, 0.14)
    return bell | d.circle(0, -0.74, 0.14) | d.line(_arc(0, 0.92, 0.09, -20, 200), 0.06)


def m_bastoncino(d: Pen) -> np.ndarray:
    path = [(0.3, -0.92), (0.3, 0.32)] + _arc(-0.05, 0.32, 0.35, 0, 180, 20)[1:] + [(-0.4, 0.1)]
    cane = d.line(path, 0.26)
    stripes = d.cv.blank()
    for y in np.arange(-0.85, 0.3, 0.26):
        stripes |= d.line([(0.0, y - 0.08), (0.6, y + 0.12)], 0.07)
    return cane & ~stripes


def m_pupazzo(d: Pen) -> np.ndarray:
    body = d.circle(0, -0.5, 0.45) | d.circle(0, 0.1, 0.33) | d.circle(0, 0.58, 0.24)
    hat = d.rect(-0.3, 0.74, 0.3, 0.8) | d.rect(-0.18, 0.78, 0.18, 1.0, 0.03)
    # sciarpa: una striscia di foglio fra testa e corpo (niente isole)
    scarf = d.rect(-0.4, 0.33, 0.4, 0.4)
    return (body & ~scarf) | hat


def m_regalo(d: Pen) -> np.ndarray:
    box = d.rect(-0.72, -0.88, 0.72, 0.34)
    lid = d.rect(-0.8, 0.34, 0.8, 0.56)
    ribbon = d.rect(-0.07, -0.9, 0.07, 0.6) | d.rect(-0.82, 0.4, 0.82, 0.48)
    bow = d.ellipse(-0.26, 0.74, 0.26, 0.14, 25) | d.ellipse(0.26, 0.74, 0.26, 0.14, -25)
    return ((box | lid) & ~ribbon) | bow


def m_agrifoglio(d: Pen) -> np.ndarray:
    leaves = d.cv.blank()
    for x, deg in ((-0.42, 30), (0.42, -30)):
        leaf = d.ellipse(x, -0.12, 0.55, 0.24, deg)
        bites = d.cv.blank()
        for t in np.linspace(-0.4, 0.4, 4):
            a = math.radians(deg)
            for side in (-1, 1):
                bx = x + t * math.cos(a) - side * 0.27 * math.sin(a)
                by = -0.12 + t * math.sin(a) + side * 0.27 * math.cos(a)
                bites |= d.circle(bx, by, 0.055)
        vein = d.line([(x - 0.42 * math.cos(math.radians(deg)), -0.12 - 0.42 * math.sin(math.radians(deg))),
                       (x + 0.42 * math.cos(math.radians(deg)), -0.12 + 0.42 * math.sin(math.radians(deg)))], 0.05)
        leaves |= leaf & ~bites & ~vein
    berries = d.circle(-0.14, 0.36, 0.17) | d.circle(0.16, 0.38, 0.17) | d.circle(0.0, 0.62, 0.17)
    return leaves | berries


# ---------------------------------------------------------------- Fiori

def m_fiore(d: Pen) -> np.ndarray:
    petals = d.cv.blank()
    for a in range(90, 450, 60):
        petals |= d.circle(0.48 * math.cos(math.radians(a)), 0.48 * math.sin(math.radians(a)), 0.36)
    return (petals & ~d.circle(0, 0, 0.3)) | d.circle(0, 0, 0.22)


def m_margherita(d: Pen) -> np.ndarray:
    petals = d.cv.blank()
    for a in range(0, 360, 30):
        petals |= d.ellipse(0.58 * math.cos(math.radians(a)), 0.58 * math.sin(math.radians(a)),
                            0.36, 0.1, a)
    return (petals & ~d.circle(0, 0, 0.3)) | d.circle(0, 0, 0.22)


def m_tulipano(d: Pen) -> np.ndarray:
    cup = d.poly([(-0.42, 0.05), (-0.5, 0.75), (-0.22, 0.48), (0, 0.85), (0.22, 0.48),
                  (0.5, 0.75), (0.42, 0.05)]) | d.ellipse(0, 0.08, 0.42, 0.28)
    stem = d.line([(0, -0.2), (0.02, -0.95)], 0.08)
    leaf = d.ellipse(-0.25, -0.55, 0.32, 0.1, 50) | d.ellipse(0.25, -0.62, 0.3, 0.09, -45)
    return cup | stem | leaf


def m_foglia(d: Pen) -> np.ndarray:
    leaf = d.ellipse(0, 0.05, 0.42, 0.85)
    veins = d.line([(0, -0.8), (0, 0.85)], 0.06)
    for y in (-0.35, 0.05, 0.45):
        veins |= d.line([(0, y), (-0.32, y + 0.22)], 0.05) | d.line([(0, y), (0.32, y + 0.22)], 0.05)
    return (leaf & ~veins) | d.line([(0, -0.82), (0, -1.0)], 0.07)


def m_cuore(d: Pen) -> np.ndarray:
    t = np.linspace(0, 2 * math.pi, 120)
    x = 16 * np.sin(t) ** 3
    y = 13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)
    return d.poly(list(zip(x / 17.0, (y + 2.5) / 17.0)))


def m_farfalla(d: Pen) -> np.ndarray:
    wings = d.ellipse(-0.42, 0.3, 0.42, 0.3, 35) | d.ellipse(0.42, 0.3, 0.42, 0.3, -35) | \
        d.ellipse(-0.34, -0.36, 0.3, 0.22, -30) | d.ellipse(0.34, -0.36, 0.3, 0.22, 30)
    spots = d.circle(-0.45, 0.34, 0.1) | d.circle(0.45, 0.34, 0.1)
    body = d.ellipse(0, -0.05, 0.07, 0.6)
    gap = d.rect(-0.12, -1, 0.12, 1)
    antennae = d.line([(0, 0.5), (-0.25, 0.92)], 0.04) | d.line([(0, 0.5), (0.25, 0.92)], 0.04)
    return ((wings & ~spots) & ~gap) | body | antennae


# ---------------------------------------------------------------- Pasqua

def _egg(d: Pen, x: float = 0.0, y: float = 0.0, k: float = 1.0) -> List[Pt]:
    pts = []
    for t in np.linspace(0, 2 * math.pi, 90, endpoint=False):
        rx = 0.66 * (1 - 0.12 * math.sin(t))
        pts.append((x + k * rx * math.cos(t), y + k * 0.92 * math.sin(t)))
    return pts


def m_uovo(d: Pen) -> np.ndarray:
    egg = d.poly(_egg(d))
    zig = []
    for i, x in enumerate(np.linspace(-0.75, 0.75, 9)):
        zig.append((x, 0.12 if i % 2 else -0.04))
    bands = d.line(zig, 0.07) | d.line([(x, y - 0.42) for x, y in zig], 0.07) | \
        d.line([(-0.6, 0.48), (0.6, 0.48)], 0.07)
    dots = d.circle(-0.22, 0.28, 0.06) | d.circle(0.22, 0.28, 0.06) | d.circle(0, -0.62, 0.07)
    return egg & ~bands & ~dots


def m_coniglio(d: Pen) -> np.ndarray:
    body = d.ellipse(0.05, -0.5, 0.5, 0.42) | d.circle(-0.05, 0.05, 0.3)
    ears = d.ellipse(-0.2, 0.55, 0.11, 0.38, 12) | d.ellipse(0.12, 0.55, 0.11, 0.38, -12)
    tail = d.circle(0.58, -0.5, 0.15)
    feet = d.ellipse(-0.2, -0.9, 0.22, 0.08)
    return body | ears | tail | feet


def m_pulcino(d: Pen) -> np.ndarray:
    body = d.circle(0.05, -0.35, 0.52) | d.circle(-0.15, 0.35, 0.33)
    beak = d.poly([(-0.46, 0.4), (-0.7, 0.32), (-0.46, 0.25)])
    tuft = d.line(_arc(-0.15, 0.78, 0.12, 200, 360), 0.06)
    eye = d.circle(-0.22, 0.44, 0.06)
    wing = d.line(_arc(0.1, -0.3, 0.3, 120, 240), 0.06)
    legs = d.line([(-0.1, -0.84), (-0.16, -0.98)], 0.06) | d.line([(0.2, -0.84), (0.26, -0.98)], 0.06)
    return ((body | beak | tuft) & ~eye & ~wing) | legs


def m_carota(d: Pen) -> np.ndarray:
    root = d.poly([(-0.32, 0.4), (0.32, 0.4), (0.04, -0.95), (-0.04, -0.95)])
    lines = d.line([(-0.22, 0.05), (0.02, 0.0)], 0.05) | d.line([(0.0, -0.35), (0.16, -0.38)], 0.05)
    tops = d.ellipse(-0.18, 0.7, 0.09, 0.3, 20) | d.ellipse(0, 0.75, 0.09, 0.33) | \
        d.ellipse(0.18, 0.7, 0.09, 0.3, -20)
    return (root & ~lines) | tops


# ---------------------------------------------------------------- Halloween

def m_zucca(d: Pen) -> np.ndarray:
    body = d.ellipse(-0.42, -0.12, 0.42, 0.62) | d.ellipse(0.42, -0.12, 0.42, 0.62) | \
        d.ellipse(0, -0.12, 0.5, 0.68)
    stem = d.poly([(-0.08, 0.62), (0.08, 0.62), (0.16, 0.95), (0.02, 0.97)])
    leaf = d.ellipse(0.3, 0.7, 0.18, 0.07, 20)
    # spicchi: strisce di foglio curve fra uno spicchio e l'altro (niente
    # isole, come le zucche degli stencil classici)
    ribs = d.cv.blank()
    for x in (-0.48, -0.17, 0.17, 0.48):
        ribs |= d.line([(x * (0.5 + 0.6 * math.cos(t)), -0.12 + 0.74 * math.sin(t))
                        for t in np.linspace(math.radians(80), math.radians(-80), 12)], 0.055)
    return (body & ~ribs) | stem | leaf


def m_pipistrello(d: Pen) -> np.ndarray:
    wing = [(0.12, 0.12), (0.4, 0.4), (0.72, 0.42), (0.98, 0.22), (0.86, 0.02), (0.72, -0.12),
            (0.6, 0.02), (0.46, -0.16), (0.32, -0.02), (0.18, -0.2)]
    pts = wing + [(-x, y) for x, y in reversed(wing)]
    head = d.circle(0, 0.08, 0.18) | d.poly([(-0.16, 0.12), (-0.12, 0.38), (-0.04, 0.2)]) | \
        d.poly([(0.16, 0.12), (0.12, 0.38), (0.04, 0.2)])
    body = d.ellipse(0, -0.12, 0.14, 0.24)
    return d.poly(pts) | head | body


def m_fantasma(d: Pen) -> np.ndarray:
    top = _arc(0, 0.25, 0.55, 0, 180, 30)
    bottom = []
    for i, x in enumerate(np.linspace(-0.55, 0.55, 7)):
        bottom.append((x, -0.85 if i % 2 == 0 else -0.68))
    ghost = d.poly(top + [(-0.55, 0.25)] + bottom + [(0.55, 0.25)])
    eyes = d.ellipse(-0.18, 0.3, 0.09, 0.14) | d.ellipse(0.18, 0.3, 0.09, 0.14)
    mouth = d.ellipse(0, -0.02, 0.12, 0.16)
    return ghost & ~eyes & ~mouth


def m_gatto(d: Pen) -> np.ndarray:
    body = d.ellipse(0.0, -0.45, 0.42, 0.48)
    head = d.circle(0.0, 0.32, 0.3)
    ears = d.poly([(-0.28, 0.42), (-0.24, 0.8), (-0.06, 0.58)]) | d.poly([(0.28, 0.42), (0.24, 0.8),
                                                                       (0.06, 0.58)])
    tail = d.line([(0.35, -0.8), (0.72, -0.7), (0.82, -0.35), (0.7, -0.05)], 0.12)
    return body | head | ears | tail


def m_cappello(d: Pen) -> np.ndarray:
    cone = d.poly([(-0.42, -0.42), (0.42, -0.42), (0.18, 0.3), (0.5, 0.82), (0.0, 0.42)])
    brim = d.ellipse(0, -0.5, 0.92, 0.16)
    band = d.rect(-0.45, -0.38, 0.45, -0.26)
    return ((cone | brim) & ~band) | d.rect(-0.08, -0.37, 0.08, -0.27)


def m_luna(d: Pen) -> np.ndarray:
    moon = d.circle(-0.1, 0, 0.78) & ~d.circle(0.25, 0.18, 0.66)
    return moon | d.star(0.55, -0.45, 0.18, 5, 0.45) | d.star(0.62, 0.55, 0.12, 5, 0.45)


Motif = Callable[[Pen], np.ndarray]

THEMES: Dict[str, Tuple[str, List[Tuple[str, str, Motif]]]] = {
    "natale": ("Natale", [
        ("stella", "Stella", m_stella), ("albero", "Albero", m_albero),
        ("fiocco", "Fiocco di neve", m_fiocco), ("pallina", "Pallina", m_pallina),
        ("campana", "Campana", m_campana), ("bastoncino", "Bastoncino di zucchero", m_bastoncino),
        ("pupazzo", "Pupazzo di neve", m_pupazzo), ("regalo", "Pacco regalo", m_regalo),
        ("agrifoglio", "Agrifoglio", m_agrifoglio)]),
    "fiori": ("Fiori", [
        ("fiore", "Fiore", m_fiore), ("margherita", "Margherita", m_margherita),
        ("tulipano", "Tulipano", m_tulipano), ("foglia", "Foglia", m_foglia),
        ("cuore", "Cuore", m_cuore), ("farfalla", "Farfalla", m_farfalla)]),
    "pasqua": ("Pasqua", [
        ("uovo", "Uovo decorato", m_uovo), ("coniglio", "Coniglietto", m_coniglio),
        ("pulcino", "Pulcino", m_pulcino), ("carota", "Carota", m_carota),
        ("fiore_p", "Fiore", m_fiore)]),
    "halloween": ("Halloween", [
        ("zucca", "Zucca", m_zucca), ("pipistrello", "Pipistrello", m_pipistrello),
        ("fantasma", "Fantasma", m_fantasma), ("gatto", "Gatto nero", m_gatto),
        ("cappello", "Cappello da strega", m_cappello), ("luna", "Luna e stelle", m_luna)]),
}


def motif(theme: str, mid: str) -> Motif:
    for k, _label, fn in THEMES[theme][1]:
        if k == mid:
            return fn
    raise ValueError("Motivo non valido.")


# ---------------------------------------------------------------- la tua immagine

def image_motif(image_b64: str, invert: bool = False) -> Motif:
    """Un disegno, un logo o una foto caricati diventano il motivo: le zone
    scure sono i buchi (stessa lettura di "Da foto a linee", services/trace.py:
    logo o disegno su carta scelti da soli, puntini tolti)."""
    from .. import trace
    from .ideas3d import _mask_to_canvas

    if not image_b64:
        raise ValueError("Carica la tua immagine (PNG o JPEG).")
    try:
        mask, _t, _src = trace.make_mask(trace._decode(image_b64), invert=invert)
    except trace.TraceError as exc:
        raise ValueError(str(exc)) from None
    if mask.sum() < 20:
        raise ValueError("Nell'immagine non trovo zone scure: prova «Disegno chiaro su fondo scuro».")
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    mask = mask[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    h, w = mask.shape

    def draw(d: Pen) -> np.ndarray:
        s = 2 * d.r
        k = s / max(h, w)
        m = _mask_to_canvas(d.cv, mask, w * k, h * k, d.cx, d.cy)
        # niente filini piu' sottili di ~0,6 mm: non si stampano/tagliano
        m = dilate(erode(m, 0.3, d.cv.cell), 0.3, d.cv.cell)
        # ne' briciole (una riga sottile della foto spezzata in trattini)
        lab, n = ndimage.label(m)
        if n:
            sizes = ndimage.sum(m, lab, range(1, n + 1))
            keep = np.zeros(n + 1, bool)
            keep[1:] = sizes * d.cv.cell ** 2 >= 4.0
            m = keep[lab]
        return m
    return draw


# ================================================================ ponticelli

def bridge(material: np.ndarray, holes: np.ndarray, width_mm: float, cell: float,
           max_rounds: int = 12) -> Tuple[np.ndarray, int]:
    """Collega al foglio le isole (parti di foglio chiuse dentro un buco)
    con ponticelli larghi width_mm, scelti nella direzione piu' corta.
    Ritorna (foglio con i ponticelli, numero di ponticelli)."""
    mat = material.copy()
    half = max(1, int(round(width_mm / cell / 2)))
    count = 0
    for _ in range(max_rounds):
        lab, n = ndimage.label(mat)
        if n <= 1:
            break
        sizes = ndimage.sum(mat, lab, range(1, n + 1))
        main = int(np.argmax(sizes)) + 1
        for comp in range(1, n + 1):
            if comp == main:
                continue
            rr, cc = np.nonzero(lab == comp)
            r0, c0 = rr.mean(), cc.mean()
            i = int(np.argmin((rr - r0) ** 2 + (cc - c0) ** 2))
            r, c = int(rr[i]), int(cc[i])
            # distanza da un'altra parte di foglio nelle 4 direzioni
            cand = []
            for dname, line in (("su", lab[:r, c][::-1]), ("giu", lab[r + 1:, c]),
                                ("sx", lab[r, :c][::-1]), ("dx", lab[r, c + 1:])):
                hit = np.nonzero((line != comp) & (line > 0))[0]
                if hit.size:
                    # salta i pixel della stessa isola prima del buco
                    cand.append((int(hit[0]), dname))
            if not cand:
                continue
            cand.sort()
            dirs = [cand[0]]
            # isole grandi: un secondo ponticello dalla parte opposta
            opp = {"su": "giu", "giu": "su", "sx": "dx", "dx": "sx"}[cand[0][1]]
            if len(rr) * cell * cell > 40 * width_mm * width_mm / 4:
                dirs += [x for x in cand if x[1] == opp][:1]
            for dist, dname in dirs:
                if dname == "su":
                    mat[r - dist - 1:r + 1, max(0, c - half):c + half + 1] = True
                elif dname == "giu":
                    mat[r:r + dist + 2, max(0, c - half):c + half + 1] = True
                elif dname == "sx":
                    mat[max(0, r - half):r + half + 1, c - dist - 1:c + 1] = True
                else:
                    mat[max(0, r - half):r + half + 1, c:c + dist + 2] = True
                count += 1
    return mat & (material | holes), count


# ================================================================ composizione

def layout(p: dict, cell: float) -> Tuple[Canvas, np.ndarray, np.ndarray, List[str]]:
    """Tela, foglio (con i ponticelli) e buchi dello stencil, note."""
    notes: List[str] = []
    W, H = p["width"], p["height"]
    m = p["margin"]
    cv = Canvas(W, H, cell, margin=4.0)
    sheet = cv.rect(-W / 2, -H / 2, W / 2, H / 2, min(6.0, m / 2))
    holes = cv.blank()
    face = p["face"]
    text = check_text(p["text"], face, "Scritta") if p.get("text") else ""
    inner_w, inner_h = W - 2 * m, H - 2 * m
    if inner_w < 15 or inner_h < 15:
        raise ValueError("Il foglio è troppo piccolo per il bordo scelto: ingrandiscilo o riduci il bordo.")
    text_h = 0.0
    if text:
        want = min(float(p["text_size"]), 0.6 * inner_h)
        text_h = S.fit_height(text, face, want, inner_w)
        if text_h < 0.95 * float(p["text_size"]):
            notes.append(f"La scritta non ci sta: lettere ridotte a {text_h:.0f} mm. "
                         "Allarga il foglio o accorcia la scritta per averle più grandi.")
        ty = -H / 2 + m + text_h / 2
        holes |= cv.text(text, face, text_h, 0, ty)
    theme = p["theme"]
    own = image_motif(p.get("image") or "", p.get("invert") == "si") if theme == "immagine" else None
    choice = p.get("motif_" + theme, "")
    area_h = inner_h - (text_h * 1.35 if text else 0)
    area_cy = H / 2 - m - area_h / 2
    if p["layout"] == "singolo":
        s = min(inner_w, area_h)
        holes |= (own or motif(theme, choice))(Pen(cv, 0, area_cy, s))
    else:
        s = min(p["size"], inner_w, area_h)
        gap = max(4.0, 0.18 * s)
        step = s + gap
        rows = max(1, int((area_h + gap) // step))
        # righe sfalsate di mezzo passo (effetto "sparso"): serve mezzo
        # passo in piu' di larghezza, altrimenti una fila sola dritta
        stagger = rows > 1 and int((inner_w - step / 2 + gap) // step) >= 2
        cols = max(1, int((inner_w - (step / 2 if stagger else 0) + gap) // step))
        x0 = -(cols - 1) * step / 2
        y0 = area_cy + (rows - 1) * step / 2
        if own is not None:
            fns = [own]
        elif p["layout"] == "misti":
            fns = [fn for _k, _l, fn in THEMES[theme][1]]
        else:
            fns = [motif(theme, choice)]
        i = 0
        for r in range(rows):
            dx = (step / 4 if r % 2 else -step / 4) if stagger else 0.0
            for c in range(cols):
                holes |= fns[i % len(fns)](Pen(cv, x0 + c * step + dx, y0 - r * step, s))
                i += 1
    # i buchi restano dentro il bordo pieno
    holes &= erode(sheet, m * 0.6, cell)
    if not holes.any():
        raise ValueError("Il motivo è troppo piccolo: aumenta la grandezza.")
    material, n = bridge(sheet & ~holes, holes, p["bridge"], cell)
    holes = sheet & ~material
    if n:
        notes.append("Aggiunto 1 ponticello per tenere attaccata una parte interna del disegno." if n == 1
                     else f"Aggiunti {n} ponticelli per tenere attaccate le parti interne del disegno.")
    # buchi stretti: conta solo se sono una parte non piccola del disegno
    # (le punte di una stella da sole non contano)
    thin = holes & ~dilate(erode(holes, 0.6, cell), 0.6, cell)
    if thin.sum() > 0.06 * holes.sum() and thin.sum() * cell * cell > 5.0:
        notes.append("Alcuni buchi sono molto stretti (sotto 1,2 mm): il colore passa poco. "
                     "Ingrandisci i motivi se vuoi un segno più pieno.")
    return cv, material, holes, notes


# ================================================================ campi

def fields(laser: bool) -> List[dict]:
    themes = [(k, v[0]) for k, v in THEMES.items()] + [("immagine", "La tua immagine")]
    out = [
        _choice("theme", "Tema", "natale", themes),
        _f("image", "La tua immagine (PNG o JPEG, le parti scure diventano buchi)", "image", "", assist="disegno",
           required=True, show_if={"theme": ["immagine"]}),
        _choice("invert", "Disegno chiaro su fondo scuro", "no", [("no", "No"), ("si", "Sì")],
                show_if={"theme": ["immagine"]}, advanced=True),
    ]
    for k, (_name, items) in THEMES.items():
        out.append(_choice("motif_" + k, "Motivo", items[0][0], [(i, lab) for i, lab, _fn in items],
                           show_if={"theme": [k], "layout": ["singolo", "ripetuto"]}))
    out += [
        _choice("layout", "Disposizione", "singolo",
                [("singolo", "Un motivo grande"), ("ripetuto", "Lo stesso motivo ripetuto"),
                 ("misti", "Tutti i motivi del tema, alternati")]),
        # con la propria immagine "alternati" vale come "ripetuto"
        _f("size", "Grandezza dei motivi (mm)", "number", 30, min=12, max=120, step=1,
           show_if={"layout": ["ripetuto", "misti"]}),
        _f("text", "Scritta (facoltativa)", "text", "", max=24),
        _f("text_size", "Altezza delle lettere (mm)", "number", 20, min=5, max=120, step=1),
        _f("face", "Carattere", FONT_FIELD, "pieno"),
        _f("width", "Larghezza del foglio (mm)", "number", 150,
           min=50, max=250 if not laser else 600, step=5),
        _f("height", "Altezza del foglio (mm)", "number", 150,
           min=50, max=250 if not laser else 600, step=5),
        _f("margin", "Bordo pieno attorno (mm)", "number", 15, min=6, max=60, step=1, advanced=True),
        _f("bridge", "Larghezza dei ponticelli (mm)", "number", 2.0 if not laser else 1.5,
           min=0.8, max=6, step=0.1, advanced=True),
    ]
    if not laser:
        out.append(_f("thickness", "Spessore (mm)", "number", 1.2, min=0.6, max=3, step=0.1,
                      advanced=True))
    return out


DESC = ("Mascherina per decorare con spray, spugnetta, zucchero a velo o cacao: motivi di Natale, "
        "fiori, Pasqua e Halloween o la tua immagine, anche ripetuti, con una scritta. Le parti interne restano "
        "attaccate con dei ponticelli.")


# ================================================================ FDM

def build_stencil(p: dict, colors: List[str], preview: bool) -> Model:
    cell = 0.25 if preview else 0.12
    cv, material, _holes, notes = layout(p, cell)
    ctx = _Ctx(0)
    ctx.notes += notes
    ctx.notes.append("Stampalo piatto, primo strato lento e senza tesa (brim). Per alimenti usa "
                     "PLA o PETG nuovi, lavalo a mano e non lasciarlo a contatto a lungo.")
    from .ideas3d import _model, _view_from
    parts = [Part("Stencil", 0, extrude(material, 0, p["thickness"], cv))]
    return _model(parts, colors, ["Stencil"], ctx.notes, _view_from(cv, [(0, material)]))


S.KINDS["stencil"] = {
    "label": "Stencil", "group": "Stencil e decorazioni", "desc": DESC,
    "colors": [("Stencil", "#7fb3d5")],
    "fields": fields(laser=False),
}
S.BUILDERS["stencil"] = build_stencil
