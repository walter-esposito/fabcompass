"""Insegne e retrò (2026-11-20): generatori di pezzi piatti a strati colorati.

Codice originale di FabCompass. Le idee (insegna neon, targa, portachiavi in
stile videogioco, tramonto anni '80, insegna da spiaggia, poster western,
supporto per controller) sono generi comuni; niente è copiato da altri
generatori.

Come funziona (motore comune a tutti i generatori piatti):
- ogni strato colorato è una maschera bool disegnata su una tela a
  `cell` mm per pixel (Pillow: poligoni, ellissi, linee, font TTF di
  fonts3d o il font a puntini 5x7);
- allargamenti/restringimenti (alone, bordo, margini) con una
  convoluzione a disco via FFT (numpy, niente dipendenze nuove);
- `extrude` trasforma una maschera in un solido CHIUSO e leggero:
  rettangoli di corse di pixel (come fonts3d.grid_rects), facce sopra e
  sotto triangolate "a cerniera" includendo i vertici dei rettangoli
  vicini (niente giunzioni a T), pareti solo sul contorno. I triangoli
  crescono col contorno, non con l'area;
- un pezzo = una lista di parti (nome, filamento, mesh) che diventa un
  3MF con UN oggetto e una parte per colore (color_export.write_3mf).
Gli strati alti poggiano sempre su quelli sotto (niente sbalzi); le
parti non si sovrappongono.
"""

from __future__ import annotations

import base64
import io
import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from . import fonts3d
from .card3d import FONT as DOT_FONT

Mesh = Tuple[np.ndarray, np.ndarray]
Pt = Tuple[float, float]

MIN_FEATURE = 0.8   # mm: sotto, con ugello 0,4 il dettaglio non viene
MAX_SIDE = 250.0    # mm: oltre non sta sui piatti delle stampanti comuni


# ====================================================================== tela

class Canvas:
    """Tela centrata sull'origine (x a destra, y in alto), in mm."""

    def __init__(self, w: float, h: float, cell: float, margin: float = 12.0):
        self.cell = cell
        self.nx = int(math.ceil((w + 2 * margin) / cell))
        self.ny = int(math.ceil((h + 2 * margin) / cell))
        self.w = self.nx * cell
        self.h = self.ny * cell

    def px(self, x: float, y: float) -> Tuple[float, float]:
        return ((x + self.w / 2) / self.cell, (self.h / 2 - y) / self.cell)

    def blank(self) -> np.ndarray:
        return np.zeros((self.ny, self.nx), bool)

    def draw(self, fn: Callable[[ImageDraw.ImageDraw], None]) -> np.ndarray:
        img = Image.new("L", (self.nx, self.ny), 0)
        fn(ImageDraw.Draw(img))
        return np.asarray(img) > 127

    def polygon(self, pts: Sequence[Pt]) -> np.ndarray:
        return self.draw(lambda d: d.polygon([self.px(x, y) for x, y in pts], fill=255))

    def polygons(self, polys: Sequence[Sequence[Pt]]) -> np.ndarray:
        def fn(d):
            for pts in polys:
                d.polygon([self.px(x, y) for x, y in pts], fill=255)
        return self.draw(fn)

    def ellipse(self, cx: float, cy: float, rx: float, ry: Optional[float] = None) -> np.ndarray:
        ry = rx if ry is None else ry
        a, b = self.px(cx - rx, cy + ry), self.px(cx + rx, cy - ry)
        return self.draw(lambda d: d.ellipse([a, b], fill=255))

    def circles(self, cs: Sequence[Tuple[float, float, float]]) -> np.ndarray:
        def fn(d):
            for cx, cy, r in cs:
                d.ellipse([self.px(cx - r, cy + r), self.px(cx + r, cy - r)], fill=255)
        return self.draw(fn)

    def rect(self, x0: float, y0: float, x1: float, y1: float, r: float = 0.0) -> np.ndarray:
        a, b = self.px(x0, y1), self.px(x1, y0)
        rr = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2)) / self.cell
        return self.draw(lambda d: d.rounded_rectangle([a, b], radius=rr, fill=255))

    def stroke(self, pts: Sequence[Pt], width: float) -> np.ndarray:
        """Linea spessa con estremi e giunti arrotondati."""
        wp = max(1, int(round(width / self.cell)))
        r = width / 2

        def fn(d):
            d.line([self.px(x, y) for x, y in pts], fill=255, width=wp, joint="curve")
            for x, y in (pts[0], pts[-1]):
                d.ellipse([self.px(x - r, y + r), self.px(x + r, y - r)], fill=255)
        return self.draw(fn)

    def text(self, text: str, face: str, h: float, cx: float, cy: float) -> np.ndarray:
        """Scritta con lettere maiuscole alte h mm, centrata in (cx, cy)."""
        if not text:
            return self.blank()
        if fonts3d.is_classic(face):
            dot = h / 7.0
            n = len(text)
            x0 = cx - (6 * n - 1) * dot / 2
            y_top = cy + h / 2
            rects = []
            for i, ch in enumerate(text.upper()):
                glyph = DOT_FONT[ch]
                for r in range(7):
                    for c in range(5):
                        if glyph[r] & (1 << c):
                            bx = x0 + (6 * i + c) * dot
                            by = y_top - r * dot
                            rects.append((bx, by - dot, bx + dot, by))

            def fn(d):
                for x0_, y0_, x1_, y1_ in rects:
                    d.rectangle([self.px(x0_, y1_), self.px(x1_, y0_)], fill=255)
            return self.draw(fn)
        f = fonts3d._font(face, max(4, int(round(200 * (h / self.cell) / _cap200(face)))))
        l, _t, r, _b = f.getbbox(text, anchor="ls")
        bx, by = self.px(cx, cy - h / 2)
        return self.draw(lambda d: d.text((bx - (l + r) / 2, by), text, font=f,
                                          fill=255, anchor="ls"))


def _cap200(face: str) -> float:
    f = fonts3d._font(face, 200)
    _l, t, _r, b = f.getbbox("H", anchor="ls")
    return float(b - t)


def check_text(text: str, face: str, campo: str) -> str:
    text = " ".join(str(text).split())
    if fonts3d.is_classic(face):
        for ch in text.upper():
            if ch not in DOT_FONT:
                raise ValueError(f"{campo}: il carattere «{ch}» non c'è nel font a "
                                 "puntini; scegli un altro carattere o toglilo")
        return text.upper()
    return fonts3d.check_text(text, campo)


def text_width(text: str, face: str, h: float) -> float:
    """Larghezza dell'inchiostro in mm con lettere alte h."""
    if not text:
        return 0.0
    if fonts3d.is_classic(face):
        return (6 * len(text) - 1) * h / 7.0
    f = fonts3d._font(face, 200)
    l, _t, r, _b = f.getbbox(text, anchor="ls")
    return (r - l) / _cap200(face) * h


def fit_height(text: str, face: str, h: float, max_w: float) -> float:
    w = text_width(text, face, h)
    return h if w <= max_w or w == 0 else h * max_w / w


# ============================================================ morfologia

@dataclass
class _Ctx:
    cell: float
    notes: List[str] = field(default_factory=list)


def _disk(r: int) -> np.ndarray:
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    return (x * x + y * y <= r * r + r).astype(np.float32)


def _fast(n: int) -> int:
    return int(math.ceil(n / 64.0) * 64)


def dilate(mask: np.ndarray, mm: float, cell: float) -> np.ndarray:
    r = int(round(mm / cell))
    if r <= 0 or not mask.any():
        return mask.copy()
    ny, nx = mask.shape
    s = (_fast(ny + 2 * r + 1), _fast(nx + 2 * r + 1))
    F = np.fft.rfft2(mask.astype(np.float32), s=s) * np.fft.rfft2(_disk(r), s=s)
    return np.fft.irfft2(F, s=s)[r:r + ny, r:r + nx] > 0.5


def erode(mask: np.ndarray, mm: float, cell: float) -> np.ndarray:
    return ~dilate(~mask, mm, cell)


def fill_holes(mask: np.ndarray) -> np.ndarray:
    """Riempie i buchi chiusi (es. l'occhiello della "o"). scipy c'e' gia'
    fra le dipendenze (lo richiede svgpathtools); floodfill di Pillow e'
    in Python puro e su una tela grande impiega secondi."""
    from scipy.ndimage import binary_fill_holes
    return binary_fill_holes(mask)


def no_diagonals(mask: np.ndarray) -> np.ndarray:
    """Pixel che si toccano solo per lo spigolo diventano uniti (si
    accende un pixel vicino): altrimenti il solido avrebbe spigoli
    condivisi da 4 facce (non chiuso per lo slicer)."""
    m = mask.copy()
    for _ in range(50):
        a, b, c, d = m[:-1, :-1], m[:-1, 1:], m[1:, :-1], m[1:, 1:]
        d1 = a & d & ~b & ~c
        d2 = b & c & ~a & ~d
        if not (d1.any() or d2.any()):
            break
        m[:-1, 1:] |= d1
        m[:-1, :-1] |= d2
    return m


def thin_fraction(mask: np.ndarray, cell: float, mm: float = MIN_FEATURE) -> float:
    """Parte della maschera più sottile di mm (non resiste a un'apertura)."""
    n = int(mask.sum())
    if n == 0:
        return 0.0
    # tolleranza di un pixel: a bassa risoluzione (anteprima) una linea da
    # 1 mm puo' risultare da 2 pixel e sembrerebbe sottile
    mm = max(0.4, mm - cell)
    kept = dilate(erode(mask, mm / 2, cell), mm / 2, cell) & mask
    return 1.0 - kept.sum() / n


def is_thin(mask: np.ndarray, cell: float) -> bool:
    """Vero se una parte non piccola della maschera e' sotto 0,8 mm: piu'
    del 4% e piu' di 4 mm² (le punte di una stella da sole non contano)."""
    f = thin_fraction(mask, cell)
    return f > 0.04 and f * mask.sum() * cell * cell > 4.0


def bbox(mask: np.ndarray, cv: Canvas) -> Tuple[float, float, float, float]:
    """(x0, y0, x1, y1) in mm della maschera."""
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    if rows.size == 0:
        return (0.0, 0.0, 0.0, 0.0)
    x0 = cols[0] * cv.cell - cv.w / 2
    x1 = (cols[-1] + 1) * cv.cell - cv.w / 2
    y1 = cv.h / 2 - rows[0] * cv.cell
    y0 = cv.h / 2 - (rows[-1] + 1) * cv.cell
    return (x0, y0, x1, y1)


# ================================================================= mesh

def _rects(g: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """Corse orizzontali unite fra righe uguali: (c0, c1, r0, r1)."""
    out: List[Tuple[int, int, int, int]] = []
    open_: Dict[Tuple[int, int], int] = {}
    ny = g.shape[0]
    for r in range(ny + 1):
        runs = set()
        if r < ny:
            row = np.concatenate([[False], g[r], [False]])
            d = np.flatnonzero(row[1:] != row[:-1])
            runs = {(int(d[i]), int(d[i + 1])) for i in range(0, len(d), 2)}
        for key in [k for k in open_ if k not in runs]:
            out.append((key[0], key[1], open_.pop(key), r))
        for key in runs:
            open_.setdefault(key, r)
    return out


def extrude(mask: np.ndarray, z0: float, z1: float, cv: Canvas) -> Mesh:
    """Solido chiuso della maschera fra z0 e z1 (coordinate della tela)."""
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    if rows.size == 0 or z1 <= z0:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    ra, ca = int(rows[0]), int(cols[0])
    g = no_diagonals(mask[ra:rows[-1] + 1, ca:cols[-1] + 1])
    rects = _rects(g)
    P: Dict[int, set] = defaultdict(set)
    for c0, c1, r0, r1 in rects:
        P[r0].update((c0, c1))
        P[r1].update((c0, c1))
    Ps = {r: np.array(sorted(s)) for r, s in P.items()}
    vid: Dict[Tuple[int, int, int], int] = {}
    tris: List[Tuple[int, int, int]] = []

    def v(c: int, r: int, k: int) -> int:
        key = (c, r, k)
        i = vid.get(key)
        if i is None:
            i = vid[key] = len(vid)
        return i

    def quad(a, b, c, d, out):
        # a,b,c,d = (c, r, k); verso: normale (indice: x=c, y=-r, z=k) su out
        pa, pb, pc = (np.array([p[0], -p[1], p[2]], float) for p in (a, b, c))
        n = np.cross(pb - pa, pc - pa)
        ia, ib, ic, id_ = v(*a), v(*b), v(*c), v(*d)
        if np.dot(n, out) >= 0:
            tris.extend([(ia, ib, ic), (ia, ic, id_)])
        else:
            tris.extend([(ia, ic, ib), (ia, id_, ic)])

    def chain(r: int, c0: int, c1: int) -> List[int]:
        a = Ps[r]
        sel = a[(a >= c0) & (a <= c1)].tolist()
        if sel[0] != c0:
            sel.insert(0, c0)
        if sel[-1] != c1:
            sel.append(c1)
        return sel

    for c0, c1, r0, r1 in rects:
        B, T = chain(r1, c0, c1), chain(r0, c0, c1)   # r1 = in basso
        i = j = 0
        while i < len(B) - 1 or j < len(T) - 1:
            if j == len(T) - 1 or (i < len(B) - 1 and B[i + 1] <= T[j + 1]):
                tri = ((B[i], r1), (B[i + 1], r1), (T[j], r0))
                i += 1
            else:
                tri = ((B[i], r1), (T[j + 1], r0), (T[j], r0))
                j += 1
            a, b, c = tri
            tris.append((v(a[0], a[1], 1), v(b[0], b[1], 1), v(c[0], c[1], 1)))
            tris.append((v(a[0], a[1], 0), v(c[0], c[1], 0), v(b[0], b[1], 0)))
        quad((c0, r1, 0), (c0, r0, 0), (c0, r0, 1), (c0, r1, 1), (-1, 0, 0))
        quad((c1, r1, 0), (c1, r0, 0), (c1, r0, 1), (c1, r1, 1), (1, 0, 0))
    ny, nx = g.shape
    zero = np.zeros(nx, bool)
    for r in range(ny + 1):
        above = g[r - 1] if r > 0 else zero
        below = g[r] if r < ny else zero
        diff = above ^ below
        if not diff.any():
            continue
        row = np.concatenate([[False], diff, [False]])
        d = np.flatnonzero(row[1:] != row[:-1])
        pts_r = Ps.get(r, np.array([], int))
        for k in range(0, len(d), 2):
            a, b = int(d[k]), int(d[k + 1])
            xs = sorted(set(pts_r[(pts_r >= a) & (pts_r <= b)].tolist()) | {a, b})
            out = (0, 1, 0) if below[a] else (0, -1, 0)
            for x0, x1 in zip(xs, xs[1:]):
                quad((x0, r, 0), (x1, r, 0), (x1, r, 1), (x0, r, 1), out)
    keys = np.array(list(vid.keys()), dtype=np.float64)
    verts = np.empty((len(keys), 3))
    verts[:, 0] = (keys[:, 0] + ca) * cv.cell - cv.w / 2
    verts[:, 1] = cv.h / 2 - (keys[:, 1] + ra) * cv.cell
    verts[:, 2] = np.where(keys[:, 2] > 0, z1, z0)
    return verts, np.array(tris, dtype=np.int64)


def prism(poly: Sequence[Pt], x0: float, x1: float) -> Mesh:
    """Prisma lungo X di un poligono CONVESSO nel piano (y, z)."""
    n = len(poly)
    verts = np.array([(x, y, z) for x in (x0, x1) for y, z in poly], float)
    tris = [(0, i + 1, i) for i in range(1, n - 1)]
    tris += [(n, n + i, n + i + 1) for i in range(1, n - 1)]
    for i in range(n):
        j = (i + 1) % n
        tris += [(i, j, n + j), (i, n + j, n + i)]
    f = np.array(tris, np.int64)
    if signed_volume((verts, f)) < 0:
        f = f[:, ::-1].copy()
    return verts, f


def signed_volume(m: Mesh) -> float:
    v, f = m
    if len(f) == 0:
        return 0.0
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def merge(meshes: Sequence[Mesh]) -> Mesh:
    vs, fs, off = [], [], 0
    for v, f in meshes:
        if len(f) == 0:
            continue
        vs.append(v)
        fs.append(f + off)
        off += len(v)
    if not vs:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    return np.concatenate(vs), np.concatenate(fs)


# ============================================================== forme

def star_pts(cx: float, cy: float, r: float, points: int = 5, inner: float = 0.45,
             rot: float = 90.0) -> List[Pt]:
    out = []
    for i in range(points * 2):
        a = math.radians(rot + i * 180.0 / points)
        rr = r if i % 2 == 0 else r * inner
        out.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return out


def palm(cv: Canvas, bx: float, by: float, h: float, lean: float = 1.0) -> np.ndarray:
    """Palma stilizzata: tronco curvo che si assottiglia, 7 foglie che si
    aprono e ricadono, 3 noci di cocco. lean +1 piega verso destra, -1
    verso sinistra (specchiata). (bx, by) = piede del tronco, h = altezza."""
    s = 1.0 if lean >= 0 else -1.0
    top = (bx + s * 0.18 * h, by + h)
    circles = []
    for i in range(41):
        t = i / 40
        circles.append((bx + s * 0.18 * h * t ** 1.8, by + h * t, h * (0.038 - 0.016 * t)))
    m = cv.circles(circles)
    leaves = []
    # (angolo di partenza, lunghezza, quanto ricade)
    for a_deg, lk, droop in ((8, 0.5, 1.0), (35, 0.52, 0.8), (62, 0.42, 0.55), (95, 0.36, 0.5),
                             (125, 0.44, 0.6), (150, 0.52, 0.85), (176, 0.48, 1.0)):
        a = math.radians(a_deg)
        L = lk * h
        left, right = [], []
        for k in range(21):
            t = k / 20
            x = L * t * math.cos(a)
            y = L * t * math.sin(a) - droop * L * t * t * 0.9
            dx = L * math.cos(a)
            dy = L * math.sin(a) - 2 * droop * L * t * 0.9
            ln = math.hypot(dx, dy) or 1.0
            nx_, ny_ = -dy / ln, dx / ln
            w = 0.045 * h * math.sin(math.pi * min(1.0, 0.08 + t * 0.95)) ** 0.6
            left.append((top[0] + s * (x + nx_ * w), top[1] + y + ny_ * w))
            right.append((top[0] + s * (x - nx_ * w), top[1] + y - ny_ * w))
        leaves.append(left + right[::-1])
    m |= cv.polygons(leaves)
    m |= cv.circles([(top[0] + s * dx * h, top[1] - 0.045 * h, 0.028 * h)
                     for dx in (-0.045, 0.0, 0.045)])
    return m


def sun_rays(cv: Canvas, cx: float, cy: float, n: int, r_far: float) -> np.ndarray:
    """Raggi art déco a spicchi alterni sopra (cx, cy), da 0 a 180 gradi."""
    polys = []
    step = 180.0 / (2 * n - 1)
    for i in range(0, 2 * n - 1, 2):
        a0, a1 = math.radians(i * step), math.radians((i + 1) * step)
        polys.append([(cx, cy), (cx + r_far * math.cos(a0), cy + r_far * math.sin(a0)),
                      (cx + r_far * math.cos(a1), cy + r_far * math.sin(a1))])
    return cv.polygons(polys)


def waves(cv: Canvas, x0: float, x1: float, y: float, amp: float, period: float,
          thick: float) -> np.ndarray:
    xs = np.linspace(x0, x1, max(16, int((x1 - x0) / 0.5)))
    top = [(x, y + amp * math.sin(2 * math.pi * x / period)) for x in xs]
    bot = [(x, yy - thick) for x, yy in top[::-1]]
    return cv.polygon(top + bot)


def keyholes(cv: Canvas, backing: np.ndarray, ctx: _Ctx) -> Tuple[np.ndarray, np.ndarray]:
    """Asole per appendere al chiodo, dal retro: (sagoma sul retro,
    canale per la testa della vite). Vuote se non c'è posto.

    Sul retro c'è il foro largo (8,4 mm, entra la testa della vite) con
    un'asola stretta (4,2 mm) verso l'alto; dentro, un canale largo quanto
    la testa: la vite scorre in alto e il pezzo resta appeso."""
    x0, y0, x1, y1 = bbox(backing, cv)
    bw = x1 - x0
    xs = [(x0 + x1) / 2] if bw < 70 else [(x0 + x1) / 2 - 0.28 * bw, (x0 + x1) / 2 + 0.28 * bw]
    # centri ammessi: almeno 4,2 (raggio) + 3 mm di parete dal bordo
    ok = erode(backing, 7.2, cv.cell)
    y = y1 - 10.0
    while y > (y0 + y1) / 2 - 10:
        good = True
        for x in xs:
            for t in np.linspace(0, 8, 9):
                c, r = cv.px(x, y + t)
                ci, ri = int(c), int(r)
                if not (0 <= ri < cv.ny and 0 <= ci < cv.nx and ok[ri, ci]):
                    good = False
                    break
            if not good:
                break
        if good:
            wide, narrow = cv.blank(), cv.blank()
            for x in xs:
                wide |= cv.circles([(x, y, 4.2), (x, y + 8, 4.2)]) | cv.rect(x - 4.2, y, x + 4.2, y + 8)
                narrow |= cv.circles([(x, y, 4.2), (x, y + 8, 2.1)]) | cv.rect(x - 2.1, y, x + 2.1, y + 8)
            return narrow, wide
        y -= 1.0
    ctx.notes.append("Non c'è posto per le asole da appendere sul retro: incollalo o "
                     "allarga il fondo.")
    return cv.blank(), cv.blank()


# ================================================================ modello

@dataclass
class Part:
    name: str
    color: int
    mesh: Mesh


@dataclass
class Model:
    parts: List[Part]
    colors: List[str]
    labels: List[str]
    width: float
    depth: float
    height: float
    notes: List[str]
    sizes: Dict[str, float] = field(default_factory=dict)
    # vista dall'alto a colori (indice di filamento per pixel, -1 = vuoto)
    view: Optional[np.ndarray] = None
    # impostazioni dello slicer imposte dal pezzo (es. modalita' vaso)
    process_set: Dict[str, str] = field(default_factory=dict)
    # colori scelti dal generatore (es. presi dalla foto): non quelli passati
    auto_colors: bool = False
    # le parti sospese sono solo ponti corti fra pareti (es. il tetto dei
    # mattoncini): il controllo non propone i supporti
    bridges_only: bool = False
    # anteprima gia' pronta (es. litofania in controluce) al posto della vista
    image_png: Optional[bytes] = None
    # oggetto 3D da foto: come passare dai mm del pezzo alle coordinate del
    # modello (per i ritocchi cliccati sull'anteprima 3D)
    edit_frame: Optional[dict] = None
    # dati in più per l'interfaccia (pupazzetto: filamento di ogni parte)
    extra: Optional[dict] = None
    # pause a metà stampa chieste dal pezzo (stampa sul tulle): [{z, message}]
    pauses: List[dict] = field(default_factory=list)


def view_png(model: "Model", max_px: int = 900) -> bytes:
    """PNG (trasparente fuori dal pezzo) di come verra' visto dall'alto."""
    import io
    if model.image_png:
        return model.image_png
    v = model.view
    if v is None:
        return b""
    rows = np.flatnonzero((v >= 0).any(axis=1))
    cols = np.flatnonzero((v >= 0).any(axis=0))
    v = v[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    pal = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] + [255] for c in model.colors]
                   + [[0, 0, 0, 0]], np.uint8)
    img = Image.fromarray(pal[np.where(v >= 0, v, len(model.colors))], "RGBA")
    k = max(img.size) / max_px
    if k > 1:
        img = img.resize((max(1, int(img.size[0] / k)), max(1, int(img.size[1] / k))),
                         Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _flat_model(cv: Canvas, ctx: _Ctx, base: np.ndarray, base_t: float,
                items: Sequence[Tuple[Optional[int], np.ndarray, float]], raise_t: float,
                colors: List[str], labels: List[str],
                back: Optional[Tuple[np.ndarray, np.ndarray]] = None,
                holes: Optional[np.ndarray] = None,
                second: Sequence[Tuple[int, np.ndarray]] = (),
                second_t: float = 0.0) -> Model:
    """Fondo (filamento 0, spessore base_t) + elementi in rilievo (colore,
    maschera, distanza da tenere dagli elementi meno importanti) alti
    raise_t, in ordine di importanza; second = un secondo livello sopra
    i primi (es. tubi sopra l'alone)."""
    if holes is not None:
        base = base & ~holes
    occupied = np.zeros_like(base)
    keep = np.zeros_like(base)
    by_color: Dict[int, np.ndarray] = {}
    inner = erode(base, 0.6, cv.cell)
    if holes is not None:
        inner &= ~dilate(holes, 1.2, cv.cell)
    for color, m, gap in items:
        m = m & inner & ~keep
        keep |= dilate(m, gap, cv.cell) if gap > 0 else m
        if color is None:      # solo spazio da tenere libero (es. dietro una scritta)
            continue
        occupied |= m
        by_color[color] = by_color.get(color, np.zeros_like(base)) | m
    parts: List[Part] = []
    if back is not None and (back[0].any() or back[1].any()):
        narrow, wide = back
        t1, t2 = 1.2, 2.4
        parts.append(Part(labels[0], 0, merge([
            extrude(base & ~narrow, 0.0, t1, cv),
            extrude(base & ~wide, t1, t2, cv),
            extrude(base, t2, base_t, cv)])))
    else:
        parts.append(Part(labels[0], 0, extrude(base, 0.0, base_t, cv)))
    for color, m in sorted(by_color.items()):
        if m.any():
            parts.append(Part(labels[color], color, extrude(m, base_t, base_t + raise_t, cv)))
    top = base_t + raise_t
    for color, m in second:
        m = m & occupied
        if m.any():
            parts.append(Part(labels[color] + " (sopra)", color,
                              extrude(m, base_t + raise_t, base_t + raise_t + second_t, cv)))
            top = base_t + raise_t + second_t
    thin = [labels[c] for c, m in by_color.items() if is_thin(m, cv.cell)]
    if thin:
        ctx.notes.append("Alcuni dettagli di " + ", ".join(thin) + " sono più sottili di "
                         "0,8 mm: con l'ugello da 0,4 possono venire male. Ingrandisci il "
                         "pezzo o le scritte.")
    view = np.where(base, 0, -1).astype(np.int8)
    for color, m in sorted(by_color.items()):
        view[m] = color
    for color, m in second:
        view[m & occupied] = color
    x0, y0, x1, y1 = bbox(base, cv)
    return Model(parts, colors, labels, x1 - x0, y1 - y0, top, ctx.notes, view=view)


# ============================================================ parametri

FONT_FIELD = "font"


def _f(key, label, type_, default, **kw) -> dict:
    d = {"key": key, "label": label, "type": type_, "default": default}
    d.update(kw)
    return d


def _choice(key, label, default, options, **kw) -> dict:
    return _f(key, label, "choice", default, options=[list(o) for o in options], **kw)


HANG = _choice("hang", "Per appenderlo", "asole",
               [("asole", "Asole sul retro"), ("nessuno", "Nessuno")], advanced=True)

KINDS: Dict[str, dict] = {
    "neon": {
        "label": "Insegna neon", "group": "Insegne",
        "desc": "Il tuo nome a tubi colorati con l'alone, su un fondo scuro. Da appendere al muro.",
        "colors": [("Fondo", "#151515"), ("Alone", "#ff2fd0"), ("Tubi", "#ffe3fa")],
        "fields": [
            _f("text", "Scritta", "text", "Ciao", max=20),
            _f("text2", "Seconda riga (facoltativa)", "text", "", max=24),
            _f("face", "Carattere", FONT_FIELD, "corsivo"),
            _f("height", "Altezza delle lettere (mm)", "number", 30, min=15, max=80, step=1),
            _choice("style", "Lettere", "tubo", [("tubo", "Tubo neon (contorno)"), ("pieno", "Piene")]),
            _choice("underline", "Sottolineatura", "onda",
                    [("nessuna", "Nessuna"), ("dritta", "Dritta"), ("onda", "A onda")]),
            _choice("backing", "Fondo", "lettere",
                    [("lettere", "Segue le lettere"), ("rettangolo", "Rettangolo"), ("pillola", "Pillola")]),
            _f("height2", "Altezza seconda riga (mm)", "number", 14, min=8, max=40, step=1, advanced=True),
            _f("tube", "Spessore del tubo (mm)", "number", 2.0, min=1.2, max=4, step=0.1, advanced=True),
            _f("glow", "Larghezza dell'alone (mm)", "number", 3.0, min=1, max=8, step=0.5, advanced=True),
            _f("margin", "Margine del fondo (mm)", "number", 4.0, min=2, max=15, step=0.5, advanced=True),
            HANG,
        ],
    },
    "videogioco": {
        "label": "Portachiavi videogioco", "group": "Portachiavi",
        "desc": "Scritte grosse con il bordo scuro, come nelle schermate dei videogiochi: "
                "titolo, risultato, stelle o punteggio.",
        "colors": [("Bordo", "#111111"), ("Lettere", "#ffffff"), ("Dettagli", "#ffc400")],
        "fields": [
            _choice("style", "Stile", "scritta",
                    [("scritta", "Una parola"), ("titolo", "Titolo su 3 righe"),
                     ("risultato", "Risultato con punteggio"), ("stelle", "Stelle sopra la parola"),
                     ("punteggio", "Punteggio")]),
            _f("text", "Parola principale", "text", "PLAYER 1", max=16),
            _f("top", "Riga sopra", "text", "GAME", max=16, show_if={"style": ["titolo", "risultato"]}),
            _f("bottom", "Riga sotto", "text", "OVER", max=16, show_if={"style": ["titolo"]}),
            _f("score", "Punteggio", "text", "+1000", max=12, show_if={"style": ["risultato", "punteggio"]}),
            _f("stars", "Stelle piene (su 5)", "number", 3, min=0, max=5, step=1,
               show_if={"style": ["stelle"]}),
            _f("face", "Carattere", FONT_FIELD, "pieno"),
            _f("height", "Altezza delle lettere (mm)", "number", 9, min=5, max=20, step=0.5),
            _choice("ring", "Anello", "sinistra",
                    [("sinistra", "A sinistra"), ("sopra", "Sopra"), ("nessuno", "Nessuno")]),
            _f("outline", "Spessore del bordo (mm)", "number", 2.2, min=1.2, max=4, step=0.1, advanced=True),
        ],
    },
    "targa": {
        "label": "Targa retrò", "group": "Insegne",
        "desc": "Targa in stile americano con la tua scritta, il bordo in rilievo, i fori e un simbolo.",
        "colors": [("Targa", "#f3f1ea"), ("Scritta e bordo", "#1d2d6b"), ("Dettagli", "#c8102e")],
        "fields": [
            _f("text", "Scritta grande", "text", "ORCA 01", max=10),
            _f("top", "Scritta in alto", "text", "ITALIA", max=18),
            _f("bottom", "Scritta in basso", "text", "MAKER LAB", max=22),
            _choice("motif", "Simbolo", "stella",
                    [("nessuno", "Nessuno"), ("stella", "Stella"), ("sole", "Sole"), ("palma", "Palma")]),
            _f("width", "Larghezza (mm)", "number", 180, min=110, max=250, step=5),
            _f("face", "Carattere", FONT_FIELD, "alto"),
            _choice("holes", "Fori per le viti", "si", [("si", "4 fori"), ("no", "Nessuno")], advanced=True),
        ],
    },
    "ricercato": {
        "label": "Poster «Ricercato»", "group": "Insegne",
        "desc": "Il manifesto del vecchio West con il tuo nome, il motivo e la taglia.",
        "colors": [("Carta", "#e8d5a3"), ("Scritte", "#3b2412"), ("Dettagli", "#9b2226")],
        "fields": [
            _f("name", "Nome", "text", "WALTER", max=14),
            _f("crime", "Perché è ricercato", "text", "LADRO DI BOBINE", max=26),
            _f("reward", "Taglia", "text", "TAGLIA 5.000 $", max=18),
            _f("photo", "Foto al centro (facoltativa)", "image", "", assist="foto"),
            _choice("photo_style", "Stile della foto", "contrasto",
                    [("contrasto", "Bianco e nero"), ("righe", "A righe, come una vecchia incisione")]),
            _choice("photo_contrast", "Contrasto della foto", "forte",
                    [("normale", "Normale"), ("forte", "Forte"), ("molto", "Molto forte")]),
            _f("photo_tone", "Più chiara o più scura (1 chiara, 9 scura)", "number", 5, min=1, max=9, step=1),
            _choice("photo_bg", "Sfondo della foto", "togli",
                    [("togli", "Toglilo (solo il soggetto)"), ("tieni", "Tienilo")], advanced=True),
            _f("title", "Titolo", "text", "RICERCATO", max=12, advanced=True),
            _f("subtitle", "Sottotitolo", "text", "VIVO O MORTO", max=20, advanced=True),
            _f("width", "Larghezza (mm)", "number", 120, min=80, max=180, step=5),
            _f("face", "Carattere", FONT_FIELD, "legno"),
            HANG,
        ],
    },
    "synthwave": {
        "label": "Tramonto anni '80", "group": "Quadretti",
        "desc": "Sole a strisce, montagne, pavimento a griglia e palme: il tramonto synthwave da appendere.",
        "colors": [("Sfondo", "#2a0e4f"), ("Sole", "#ff8a3d"), ("Griglia e montagne", "#19e3ff"),
                   ("Palme, scritta e cornice", "#ff3fa4")],
        "fields": [
            _choice("shape", "Forma", "rettangolo",
                    [("rettangolo", "Rettangolo"), ("cerchio", "Cerchio"), ("arco", "Arco")]),
            _f("width", "Larghezza (mm)", "number", 150, min=90, max=250, step=5),
            _f("text", "Scritta (facoltativa)", "text", "RETRO", max=16),
            _f("face", "Carattere", FONT_FIELD, "corsivo"),
            _choice("palms", "Palme", "entrambe",
                    [("entrambe", "Ai due lati"), ("sinistra", "A sinistra"),
                     ("destra", "A destra"), ("nessuna", "Nessuna")]),
            _choice("mountains", "Montagne", "si", [("si", "Sì"), ("no", "No")]),
            _f("sun", "Grandezza del sole (%)", "number", 70, min=40, max=90, step=5, advanced=True),
            _f("stripes", "Strisce del sole", "number", 5, min=0, max=8, step=1, advanced=True),
            _f("rows", "Righe della griglia", "number", 6, min=3, max=10, step=1, advanced=True),
            _choice("stars", "Stelline nel cielo", "si", [("si", "Sì"), ("no", "No")], advanced=True),
            HANG,
        ],
    },
    "spiaggia": {
        "label": "Insegna da spiaggia", "group": "Quadretti",
        "desc": "Insegna art déco: sole con i raggi, onde, palme e il nome del tuo locale.",
        "colors": [("Sfondo", "#f6ead4"), ("Sole e raggi", "#f29e4c"), ("Onde", "#16808a"),
                   ("Palme, scritta e cornice", "#0b3c49")],
        "fields": [
            _f("text", "Scritta", "text", "BEACH CLUB", max=16),
            _f("text2", "Sottotitolo (facoltativo)", "text", "DAL 1985", max=22),
            _choice("shape", "Forma", "arco", [("arco", "Arco"), ("rettangolo", "Rettangolo")]),
            _f("width", "Larghezza (mm)", "number", 160, min=100, max=250, step=5),
            _f("face", "Carattere", FONT_FIELD, "alto"),
            _choice("palms", "Palme", "entrambe",
                    [("entrambe", "Ai due lati"), ("sinistra", "A sinistra"),
                     ("destra", "A destra"), ("nessuna", "Nessuna")]),
            _f("rays", "Raggi del sole", "number", 13, min=7, max=21, step=2, advanced=True),
            _f("wave_rows", "File di onde", "number", 3, min=1, max=4, step=1, advanced=True),
            HANG,
        ],
    },
    "controller": {
        "label": "Supporto per controller", "group": "Oggetti",
        "desc": "Supporto da scrivania per 1 o 2 controller, con il tuo nome sul davanti.",
        "colors": [("Supporto", "#222222"), ("Scritta", "#ffffff"), ("Simbolo", "#ff7a29")],
        "fields": [
            _choice("count", "Quanti controller", "1", [("1", "Uno"), ("2", "Due")]),
            _f("tag", "Scritta sul davanti", "text", "PLAYER 1", max=14),
            _f("face", "Carattere", FONT_FIELD, "pieno"),
            _choice("emblem", "Simbolo", "sole",
                    [("sole", "Sole a strisce"), ("stella", "Stella"), ("nessuno", "Nessuno")]),
            _f("cwidth", "Larghezza del controller (mm)", "number", 155, min=100, max=200, step=1),
            _f("thick", "Spessore del controller in basso (mm)", "number", 34, min=18, max=60, step=1),
            _f("tilt", "Inclinazione all'indietro (gradi)", "number", 15, min=0, max=30, step=1,
               advanced=True),
            _f("back", "Altezza dello schienale (mm)", "number", 70, min=40, max=120, step=1,
               advanced=True),
            _f("front", "Altezza del davanti (mm)", "number", 22, min=14, max=40, step=1, advanced=True),
            _f("letter", "Altezza delle lettere (mm)", "number", 10, min=5, max=24, step=0.5,
               advanced=True),
        ],
    },
}


def kinds() -> List[dict]:
    faces = [[f["id"], f["label"]] for f in fonts3d.faces()]
    out = []
    for k, d in KINDS.items():
        fields = []
        for f in d["fields"]:
            f = dict(f)
            if f["type"] == FONT_FIELD:
                f["type"] = "choice"
                f["options"] = faces
            fields.append(f)
        out.append({"id": k, "label": d["label"], "group": d["group"], "desc": d["desc"],
                    "colors": [{"label": l, "default": c} for l, c in d["colors"]],
                    "fields": fields, **({"model": d["model"]} if d.get("model") else {}),
                    **({"model_if": d["model_if"]} if d.get("model_if") else {}),
                    # campo che dice quanti colori si usano (gli altri non si mostrano)
                    **({"colors_field": d["colors_field"]} if d.get("colors_field") else {})})
    return out


def parse_params(kind: str, raw: Optional[dict]) -> dict:
    if kind not in KINDS:
        raise ValueError("tipo non valido: " + ", ".join(KINDS))
    return parse_fields(KINDS[kind]["fields"], raw)


def parse_fields(fields: List[dict], raw: Optional[dict]) -> dict:
    """Valori dei campi (default, controlli e messaggi in italiano); i campi
    "file" valgono come "image" (base64)."""
    raw = raw or {}
    out = {}
    for f in fields:
        if f["type"] == "file":
            f = dict(f, type="image")
        k, lab = f["key"], f["label"]
        v = raw.get(k, f["default"])
        if f["type"] == "number":
            try:
                v = float(str(v).replace(",", "."))
            except ValueError:
                raise ValueError(f"{lab}: serve un numero") from None
            if not f["min"] <= v <= f["max"]:
                raise ValueError(f"{lab}: scegli un valore da {f['min']:g} a {f['max']:g}")
        elif f["type"] == "text":
            v = " ".join(str(v).split())
            if len(v) > f["max"]:
                raise ValueError(f"{lab}: al massimo {f['max']} caratteri")
        elif f["type"] == FONT_FIELD:
            v = fonts3d.check_face(str(v))
        elif f["type"] == "scan":           # id di un oggetto di «Copia un oggetto»
            v = str(v or "")[:40]
        elif f["type"] == "image":
            v = str(v or "")
            if "," in v[:100]:
                v = v.split(",", 1)[1]           # data:image/png;base64,...
            if len(v) > 21 * 1024 * 1024:
                raise ValueError(f"{lab}: immagine troppo grande (massimo 15 MB)")
        else:
            opts = [o[0] for o in f["options"]]
            if str(v) not in opts:
                raise ValueError(f"{lab}: scegli fra " + ", ".join(opts))
            v = str(v)
        out[k] = v
    return out


# ============================================================ generatori

def _cell(size: float, preview: bool) -> float:
    c = max(0.1, size / 1600.0)
    return round(max(0.2, size / 900.0) if preview else c, 3)


def _check_side(w: float, h: float, ctx: _Ctx) -> None:
    if max(w, h) > MAX_SIDE:
        ctx.notes.append(f"Il pezzo misura {w:.0f} x {h:.0f} mm: controlla che stia sul "
                         "piatto della tua stampante.")


def _fit(text: str, face: str, h: float, max_w: float, ctx: _Ctx, campo: str) -> float:
    h2 = fit_height(text, face, h, max_w)
    if h2 < 0.8 * h:   # piccoli adattamenti: normali, non serve dirlo
        ctx.notes.append(f"{campo}: lettere ridotte a {h2:.1f} mm".replace(".", ",")
                         + " per stare nel pezzo.")
    return h2


def build_neon(p: dict, colors: List[str], preview: bool) -> Model:
    face = p["face"]
    t1 = check_text(p["text"], face, "Scritta")
    t2 = check_text(p["text2"], face, "Seconda riga")
    if not t1:
        raise ValueError("Scrivi la scritta dell'insegna.")
    ctx = _Ctx(0)
    h1 = _fit(t1, face, p["height"], 220.0, ctx, "Scritta")
    h2 = _fit(t2, face, min(p["height2"], h1), 220.0, ctx, "Seconda riga") if t2 else 0.0
    w = max(text_width(t1, face, h1), text_width(t2, face, h2))
    gap = 0.45 * h1
    total = h1 + (gap + h2 if t2 else 0)
    under = p["underline"] != "nessuna"
    pad = p["tube"] + p["glow"] + p["margin"]
    W = w + 2 * pad
    H = total + 2 * pad + (0.5 * h1 if under else 0) + 0.4 * h1
    cv = Canvas(W, H, _cell(max(W, H), preview))
    ctx.cell = cv.cell
    y1 = total / 2 - h1 / 2 + (0.2 * h1 if under else 0)
    letters = cv.text(t1, face, h1, 0, y1)
    y_low, h_low = y1, h1
    if t2:
        y_low = y1 - h1 / 2 - gap - h2 / 2
        h_low = h2
        letters |= cv.text(t2, face, h2, 0, y_low)
    tw = p["tube"]
    if p["style"] == "tubo":
        tubes = dilate(letters, tw / 2, cv.cell) & ~erode(letters, tw / 2, cv.cell)
    else:
        tubes = letters
    if under:
        L = 0.9 * w
        yu = y_low - h_low / 2 - 0.38 * h1
        uw = tw if p["style"] == "tubo" else max(2.4, 0.1 * h1)
        if p["underline"] == "dritta":
            pts = [(-L / 2, yu), (L / 2, yu)]
        else:
            pts = [(-L / 2 + L * i / 40, yu + 0.07 * L * math.sin(math.pi * (i / 40 - 0.15)) - 0.03 * L)
                   for i in range(41)]
        tubes |= cv.stroke(pts, uw)
    glow = fill_holes(dilate(tubes, p["glow"], cv.cell))
    if p["backing"] == "lettere":
        backing = fill_holes(dilate(glow, p["margin"], cv.cell))
    else:
        x0, y0, x1, y1b = bbox(glow, cv)
        m = p["margin"]
        hh = y1b - y0 + 2 * m
        r = hh / 2 if p["backing"] == "pillola" else min(6.0, 0.15 * hh)
        extra = hh / 2 * 0.6 if p["backing"] == "pillola" else 0
        backing = cv.rect(x0 - m - extra, y0 - m, x1 + m + extra, y1b + m, r)
    back = keyholes(cv, backing, ctx) if p["hang"] == "asole" else None
    model = _flat_model(cv, ctx, backing, 3.2, [(1, glow, 0)], 0.8, colors,
                        [c[0] for c in KINDS["neon"]["colors"]], back=back,
                        second=[(2, tubes)], second_t=1.0)
    _check_side(model.width, model.depth, ctx)
    model.sizes = {"letter_height": round(h1, 1)}
    return model


def build_videogioco(p: dict, colors: List[str], preview: bool) -> Model:
    face, h = p["face"], p["height"]
    st = p["style"]
    lines: List[Tuple[str, float, int]] = []    # (testo, altezza, colore)
    main = check_text(p["text"], face, "Parola principale")
    if st == "titolo":
        lines = [(check_text(p["top"], face, "Riga sopra"), 0.55 * h, 1), (main, h, 1),
                 (check_text(p["bottom"], face, "Riga sotto"), 0.55 * h, 1)]
    elif st == "risultato":
        lines = [(check_text(p["top"], face, "Riga sopra"), 0.6 * h, 1), (main, h, 1),
                 (check_text(p["score"], face, "Punteggio"), 0.8 * h, 2)]
    elif st == "punteggio":
        lines = [(check_text(p["score"], face, "Punteggio"), h, 2)]
        if main:
            lines.insert(0, (main, 0.55 * h, 1))
    else:
        lines = [(main, h, 1)]
    lines = [ln for ln in lines if ln[0]]
    if not lines:
        raise ValueError("Scrivi almeno una parola.")
    ctx = _Ctx(0)
    max_w = 75.0
    k = min(1.0, min(max_w / max(text_width(t, face, hh), 0.1) for t, hh, _ in lines))
    if k < 0.999:
        ctx.notes.append(f"Lettere ridotte a {h * k:.1f} mm".replace(".", ",")
                         + " per stare in un portachiavi (massimo 75 mm di scritta).")
    lines = [(t, hh * k, c) for t, hh, c in lines]
    star_h = 0.95 * h * k if st == "stelle" else 0.0
    gap = 0.32 * h * k
    total = sum(hh for _t, hh, _c in lines) + gap * (len(lines) - 1) + (star_h + gap if star_h else 0)
    w = max(max(text_width(t, face, hh) for t, hh, _ in lines), 5 * star_h * 1.12)
    o = p["outline"]
    W, H = w + 2 * o + 24, total + 2 * o + 24
    cv = Canvas(W, H, _cell(max(W, H), preview))
    ctx.cell = cv.cell
    ink: Dict[int, np.ndarray] = {1: cv.blank(), 2: cv.blank()}
    y = total / 2
    if star_h:
        r = star_h / 2
        for i in range(5):
            cx = (i - 2) * star_h * 1.12
            s = cv.polygon(star_pts(cx, y - r, r, inner=0.5))
            if i < int(p["stars"]):
                ink[2] |= s
            else:
                ink[1] |= s & ~erode(s, 1.0, cv.cell)
        y -= star_h + gap
    for t, hh, c in lines:
        ink[c] |= cv.text(t, face, hh, 0, y - hh / 2)
        y -= hh + gap
    allink = ink[1] | ink[2]
    base = fill_holes(dilate(allink, o, cv.cell))
    x0, y0, x1, y1 = bbox(base, cv)
    hole = cv.blank()
    if p["ring"] != "nessuno":
        if p["ring"] == "sinistra":
            cx, cy = x0 - 4.5, (y0 + y1) / 2
            tab = cv.circles([(cx, cy, 5.5)]) | cv.rect(cx, cy - 4, x0 + 6, cy + 4, 2)
        else:
            cx, cy = (x0 + x1) / 2, y1 + 4.5
            tab = cv.circles([(cx, cy, 5.5)]) | cv.rect(cx - 4, y1 - 6, cx + 4, cy, 2)
        base |= tab
        hole = cv.circles([(cx, cy, 2.3)])
    model = _flat_model(cv, ctx, base, 2.4, [(2, ink[2], 0), (1, ink[1], 0)], 1.0, colors,
                        [c[0] for c in KINDS["videogioco"]["colors"]], holes=hole)
    model.sizes = {"letter_height": round(h * k, 1)}
    return model


def _motif(cv: Canvas, kind: str, cx: float, cy: float, s: float) -> np.ndarray:
    if kind == "stella":
        return cv.polygon(star_pts(cx, cy, s / 2))
    if kind == "sole":
        m = cv.ellipse(cx, cy, 0.26 * s)
        polys = []
        for i in range(12):
            a = math.radians(i * 30)
            b0, b1 = a - 0.09, a + 0.09
            polys.append([(cx + 0.33 * s * math.cos(b0), cy + 0.33 * s * math.sin(b0)),
                          (cx + 0.5 * s * math.cos(a), cy + 0.5 * s * math.sin(a)),
                          (cx + 0.33 * s * math.cos(b1), cy + 0.33 * s * math.sin(b1))])
        return m | cv.polygons(polys)
    if kind == "palma":
        return palm(cv, cx - 0.12 * s, cy - s / 2, s * 0.92, 1.0)
    return cv.blank()


def build_targa(p: dict, colors: List[str], preview: bool) -> Model:
    face = p["face"]
    W = p["width"]
    H = W / 2
    ctx = _Ctx(0)
    cv = Canvas(W, H, _cell(W, preview))
    ctx.cell = cv.cell
    base = cv.rect(-W / 2, -H / 2, W / 2, H / 2, 0.06 * W)
    rim_in = cv.rect(-W / 2 + 2.5, -H / 2 + 2.5, W / 2 - 2.5, H / 2 - 2.5, 0.06 * W - 2.5)
    rim = rim_in & ~erode(rim_in, 2.0, cv.cell)
    holes = cv.blank()
    if p["holes"] == "si":
        sw, sh = max(9.0, 0.055 * W), max(4.5, 0.026 * W)
        for sx in (-0.29 * W, 0.29 * W):
            for sy in (-0.33 * H, 0.33 * H):
                holes |= cv.rect(sx - sw / 2, sy - sh / 2, sx + sw / 2, sy + sh / 2, sh / 2)
    main = check_text(p["text"], face, "Scritta grande")
    top = check_text(p["top"], face, "Scritta in alto")
    bottom = check_text(p["bottom"], face, "Scritta in basso")
    if not main:
        raise ValueError("Scrivi la scritta grande della targa.")
    ms = 0.34 * H if p["motif"] != "nessuno" else 0.0
    mgap = 0.04 * W if ms else 0.0
    hm = _fit(main, face, 0.4 * H, 0.84 * W - ms - mgap, ctx, "Scritta grande")
    wm = text_width(main, face, hm)
    group = wm + ms + mgap
    text1 = cv.text(main, face, hm, -group / 2 + ms + mgap + wm / 2, -0.03 * H)
    motif = _motif(cv, p["motif"], -group / 2 + ms / 2, -0.03 * H, ms) if ms else cv.blank()
    free = 2 * (0.29 * W - 0.055 * W / 2 - 3) if p["holes"] == "si" else 0.8 * W
    ht = _fit(top, face, 0.12 * H, free, ctx, "Scritta in alto") if top else 0
    hb = _fit(bottom, face, 0.09 * H, free, ctx, "Scritta in basso") if bottom else 0
    dets = cv.text(top, face, ht, 0, 0.33 * H) | cv.text(bottom, face, hb, 0, -0.35 * H)
    model = _flat_model(cv, ctx, base, 2.4,
                        [(1, rim, 0), (1, text1, 0), (2, motif, 0), (2, dets, 0)], 1.0,
                        colors, [c[0] for c in KINDS["targa"]["colors"]], holes=holes)
    model.sizes = {"letter_height": round(hm, 1)}
    return model


def _photo_ink(data: str, cv: Canvas, w: float, h: float, cx: float, cy: float,
               style: str, keep_bg: bool = False, contrast: str = "forte",
               tone: float = 5.0) -> np.ndarray:
    """La foto dei manifesti «Ricercato» (2026-11-25, richiesta dell'utente):
    come sui manifesti veri, stampata a inchiostro. «righe»: righe
    orizzontali piu' spesse dove la foto e' scura (incisione); «contrasto»:
    bianco e nero pieno. Righe e spazi mai sotto ~0,5 mm (ugello 0,4).
    Sfondo tolto (come i ritratti dei manifesti, su carta chiara) con il
    ritaglio del soggetto delle sagome, salvo keep_bg.
    contrast (normale / forte / molto): «forte» stende i grigi del solo
    soggetto (equalizzazione) e tira fuori occhi, naso e bocca anche dalle
    foto con il viso tutto chiaro; «molto» in piu' rinforza i contorni.
    tone 1..9: 1 piu' chiara (meno inchiostro), 9 piu' scura."""
    from .cutout import subject_mask
    try:
        raw = base64.b64decode(data, validate=False)
        if keep_bg:
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("L")
            m = Image.new("L", im.size, 255)
        else:
            mask, rgb, _how = subject_mask(raw, "oggetto")
            white = Image.new("RGB", rgb.size, (255, 255, 255))
            m = Image.fromarray(mask.astype(np.uint8) * 255, "L").resize(rgb.size)
            im = Image.composite(rgb, white, m).convert("L")
    except ValueError:
        raise
    except Exception:
        raise ValueError("Foto al centro: immagine non valida (usa PNG o JPEG).") from None
    nx, ny = max(1, int(round(w / cv.cell))), max(1, int(round(h / cv.cell)))
    im = ImageOps.fit(im, (nx, ny), Image.LANCZOS, centering=(0.5, 0.4))
    m = ImageOps.fit(m, (nx, ny), Image.BILINEAR, centering=(0.5, 0.4))
    if contrast in ("forte", "molto"):
        im = ImageOps.equalize(im, mask=m.point(lambda v: 255 if v > 127 else 0))
    else:
        im = ImageOps.autocontrast(im, cutoff=1)
    g = np.asarray(im, np.float64) / 255.0
    if contrast == "molto":
        # contrasto locale: ogni zona contro la sua media (occhi, naso e
        # bocca escono anche da un viso tutto chiaro)
        blur = np.asarray(im.filter(ImageFilter.GaussianBlur(max(2, nx / 14))), np.float64) / 255.0
        g = np.clip(g + 1.3 * (g - blur), 0.0, 1.0)
    subj = np.asarray(m) > 127
    g[~subj] = 1.0                                     # fuori dal soggetto: carta
    tone = min(9.0, max(1.0, float(tone)))
    if style == "contrasto":
        ink = (1.0 - g) > 0.65 - 0.05 * (tone - 1)     # 5 -> 0,45

        ink = dilate(erode(ink, 0.3, cv.cell), 0.3, cv.cell)
        ink = erode(dilate(ink, 0.3, cv.cell), 0.3, cv.cell)
    else:
        # grigi piu' chiari: l'inchiostro va sulle ombre, non sui mezzi toni
        dark = 1.0 - g ** (0.6 * 1.3 ** (tone - 5))
        pitch = max(1.4, h / 42.0)
        y = (np.arange(ny) + 0.5) * cv.cell
        d = np.abs((y % pitch) / pitch - 0.5) * pitch       # distanza dal centro della riga
        t = 0.5 + dark * (pitch - 1.0)                       # spessore: 0,5 .. pitch-0,5 mm
        ink = (d[:, None] < t / 2) & (dark > 0.3)
    if not keep_bg:
        # contorno sottile del soggetto, come nelle incisioni: una testa
        # chiara non si perde nella carta
        ink |= subj & ~erode(subj, 0.7, cv.cell)
    out = cv.blank()
    c0, r0 = cv.px(cx - w / 2, cy + h / 2)
    c0, r0 = int(round(c0)), int(round(r0))
    rr, cc = max(0, min(ny, cv.ny - r0)), max(0, min(nx, cv.nx - c0))
    out[r0:r0 + rr, c0:c0 + cc] = ink[:rr, :cc]
    return out


def build_ricercato(p: dict, colors: List[str], preview: bool) -> Model:
    face = p["face"]
    W = p["width"]
    photo = p.get("photo") or ""
    # con la foto il manifesto e' piu' alto: il ritratto sta fra il
    # sottotitolo e il nome, come sui manifesti del vecchio West
    H = round((1.55 if photo else 1.35) * W, 1)
    ctx = _Ctx(0)
    cv = Canvas(W, H, _cell(H, preview))
    ctx.cell = cv.cell
    base = cv.rect(-W / 2, -H / 2, W / 2, H / 2, 2.0)
    fr = cv.rect(-W / 2 + 3, -H / 2 + 3, W / 2 - 3, H / 2 - 3, 1.5)
    frame = fr & ~erode(fr, 1.8, cv.cell)
    fr2 = cv.rect(-W / 2 + 6, -H / 2 + 6, W / 2 - 6, H / 2 - 6, 1.0)
    frame |= fr2 & ~erode(fr2, 1.0, cv.cell)
    mw = W - 22
    if photo:
        rows = [("title", 0.1 * W, 0.395, 1, "Titolo"), ("subtitle", 0.055 * W, 0.315, 2, "Sottotitolo"),
                ("name", 0.12 * W, -0.155, 1, "Nome"), ("crime", 0.05 * W, -0.24, 1, "Perché è ricercato"),
                ("reward", 0.08 * W, -0.365, 2, "Taglia")]
        sub_y, line_y = 0.315, -0.295
    else:
        rows = [("title", 0.1 * W, 0.355, 1, "Titolo"), ("subtitle", 0.055 * W, 0.245, 2, "Sottotitolo"),
                ("name", 0.14 * W, 0.03, 1, "Nome"), ("crime", 0.05 * W, -0.125, 1, "Perché è ricercato"),
                ("reward", 0.08 * W, -0.3, 2, "Taglia")]
        sub_y, line_y = 0.245, -0.21
    ink = {1: cv.blank(), 2: cv.blank()}
    for key, hh, fy, c, lab in rows:
        t = check_text(p[key], face, lab)
        if t:
            ink[c] |= cv.text(t, face, _fit(t, face, hh, mw, ctx, lab), 0, fy * H)
    # stelline decorative ai lati del sottotitolo e una riga sopra la taglia
    st = check_text(p["subtitle"], face, "Sottotitolo")
    sw = text_width(st, face, 0.055 * W) if st else 0
    sx = min(W / 2 - 12, sw / 2 + 7)
    ink[2] |= cv.polygons([star_pts(-sx, sub_y * H, 3.2), star_pts(sx, sub_y * H, 3.2)])
    ink[1] |= cv.rect(-0.3 * W, line_y * H - 0.6, 0.3 * W, line_y * H + 0.6)
    if photo:
        pw, ph, py = 0.62 * W, 0.335 * H, 0.09 * H
        box = cv.rect(-pw / 2 - 2.2, py - ph / 2 - 2.2, pw / 2 + 2.2, py + ph / 2 + 2.2)
        ink[1] |= box & ~erode(box, 1.2, cv.cell)
        ink[1] |= _photo_ink(photo, cv, pw, ph, 0.0, py, p.get("photo_style", "contrasto"),
                             keep_bg=p.get("photo_bg") == "tieni",
                             contrast=p.get("photo_contrast", "forte"), tone=p.get("photo_tone", 5))
    back = keyholes(cv, base, ctx) if p["hang"] == "asole" else None
    return _flat_model(cv, ctx, base, 3.2, [(1, frame, 0), (2, ink[2], 0), (1, ink[1], 0)], 1.0,
                       colors, [c[0] for c in KINDS["ricercato"]["colors"]], back=back)


def _shape(cv: Canvas, shape: str, W: float, H: float) -> np.ndarray:
    if shape == "cerchio":
        return cv.ellipse(0, 0, W / 2)
    if shape == "arco":
        cy = H / 2 - W / 2
        return cv.ellipse(0, cy, W / 2) | cv.rect(-W / 2, -H / 2, W / 2, cy, 0)
    return cv.rect(-W / 2, -H / 2, W / 2, H / 2, 3.0)


def _palms(cv: Canvas, which: str, W: float, y: float, h: float, inset: float) -> np.ndarray:
    m = cv.blank()
    if which in ("entrambe", "sinistra"):
        m |= palm(cv, -W / 2 + inset, y, h, 1.0)
    if which in ("entrambe", "destra"):
        m |= palm(cv, W / 2 - inset, y, h, -1.0)
    return m


def build_synthwave(p: dict, colors: List[str], preview: bool) -> Model:
    W = p["width"]
    shape = p["shape"]
    H = W if shape == "cerchio" else round(1.1 * W, 1) if shape == "arco" else round(0.68 * W, 1)
    ctx = _Ctx(0)
    cv = Canvas(W, H, _cell(max(W, H), preview))
    ctx.cell = cv.cell
    base = _shape(cv, shape, W, H)
    frame_w = max(2.5, 0.025 * W)
    inside = erode(base, frame_w, cv.cell)
    frame = base & ~inside
    hz = -0.12 * H
    x0, y0, x1, y1 = bbox(inside, cv)
    face = p["face"]
    text = check_text(p["text"], face, "Scritta")
    th = 0.0
    tmask = cv.blank()
    if text:
        th = _fit(text, face, 0.13 * H, 0.8 * W, ctx, "Scritta")
        ty = y1 - 0.06 * H - th / 2 if shape != "cerchio" else y1 - 0.16 * H - th / 2
        tmask = cv.text(text, face, th, 0, ty)
    R = p["sun"] / 100 * min(0.42 * W, 0.48 * (y1 - hz))
    sun = cv.ellipse(0, hz, R) & cv.rect(-W, hz, W, H)
    # strisce: tagli orizzontali nella meta' bassa del sole, piu' larghi in
    # basso; fasce e tagli mai sotto 1,2 mm (ugello 0,4)
    n = int(p["stripes"])
    if n:
        span = 0.6 * R
        pitch = span / n
        for i in range(n):
            g = max(1.2, pitch * (0.25 + 0.35 * (n - i) / n))
            g = min(g, pitch - 1.2)
            if g >= 1.2:
                yb = hz + i * pitch
                sun &= ~cv.rect(-W, yb, W, yb + g)
    grid = cv.blank()
    if True:
        rows = int(p["rows"])
        lw = max(1.2, 0.008 * W)
        floor_bot = y0
        for i in range(1, rows + 1):
            t = (i / rows) ** 1.7
            yy = hz - t * (hz - floor_bot)
            grid |= cv.rect(-W, yy - lw * (0.6 + 0.5 * t), W, yy + lw * (0.6 + 0.5 * t))
        grid |= cv.rect(-W, hz - lw, W, hz)
        for k in range(-6, 7):
            xb = k * W / 5.0
            grid |= cv.stroke([(xb * 0.06, hz), (xb, floor_bot - 5)], lw)
        grid &= cv.rect(-W, -H, W, hz)
    mount = cv.blank()
    if p["mountains"] == "si":
        rng = np.random.default_rng(80)
        pts = [(-W / 2 - 2, hz)]
        k = 9
        for i in range(k + 1):
            x = -W / 2 + W * (i + 0.5) / (k + 1)
            peak = 0.5 + 0.5 * rng.random()
            # più alte ai lati, basse in mezzo per lasciar vedere il sole
            side = min(1.0, (abs(x) / (0.5 * W)) ** 1.5 + 0.1)
            pts.append((x - W / (k + 1) / 2, hz + 0.02 * H))
            pts.append((x, hz + (0.06 + 0.16 * peak * side) * H))
        pts.append((W / 2 + 2, hz))
        mount = cv.polygon(pts)
        # crinale: solo il bordo, cosi' il sole dietro resta visibile
        mount = mount & ~erode(mount, max(1.2, 0.009 * W), cv.cell) | (mount & cv.rect(-W, hz, W, hz + 1.5))
    stars = cv.blank()
    if p["stars"] == "si":
        rng = np.random.default_rng(7)
        cs = []
        for _ in range(14):
            x = rng.uniform(x0 + 6, x1 - 6)
            yy = rng.uniform(hz + 0.15 * H, y1 - 4)
            if math.hypot(x, yy - hz) > R + 5:
                cs.append(star_pts(x, yy, rng.uniform(1.8, 3.2), 4, 0.3))
        stars = cv.polygons(cs) & ~dilate(tmask, 1.5, cv.cell)
    palms = _palms(cv, p["palms"], W, hz - 0.22 * H, 0.52 * H, 0.12 * W) & inside
    items = [(3, frame, 0), (3, tmask, 1.2), (3, palms, 1.0), (2, mount, 0.8), (2, grid, 0),
             (1, sun, 0), (3, stars, 0)]
    back = keyholes(cv, base, ctx) if p["hang"] == "asole" else None
    model = _flat_model(cv, ctx, base, 3.2, items, 1.0, colors,
                        [c[0] for c in KINDS["synthwave"]["colors"]], back=back)
    _check_side(model.width, model.depth, ctx)
    return model


def build_spiaggia(p: dict, colors: List[str], preview: bool) -> Model:
    W = p["width"]
    shape = p["shape"]
    H = round(1.05 * W, 1) if shape == "arco" else round(0.7 * W, 1)
    ctx = _Ctx(0)
    cv = Canvas(W, H, _cell(max(W, H), preview))
    ctx.cell = cv.cell
    base = _shape(cv, shape, W, H)
    frame_w = max(2.5, 0.022 * W)
    inside = erode(base, frame_w, cv.cell)
    frame = base & ~inside
    x0, y0, x1, y1 = bbox(inside, cv)
    rows = int(p["wave_rows"])
    wave_top = y0 + (0.07 + 0.065 * rows) * H
    face = p["face"]
    text = check_text(p["text"], face, "Scritta")
    sub = check_text(p["text2"], face, "Sottotitolo")
    if not text:
        raise ValueError("Scrivi la scritta dell'insegna.")
    th = _fit(text, face, 0.14 * H, 0.82 * W, ctx, "Scritta")
    sh = _fit(sub, face, 0.055 * H, 0.6 * W, ctx, "Sottotitolo") if sub else 0
    ty = wave_top + 0.6 * (y1 - wave_top) if shape == "arco" else wave_top + 0.62 * (y1 - wave_top)
    tmask = cv.text(text, face, th, 0, ty)
    smask = cv.text(sub, face, sh, 0, ty - th / 2 - 0.05 * H - sh / 2) if sub else cv.blank()
    plate = cv.rect(-text_width(text, face, th) / 2 - 4, ty - th / 2 - 3,
                    text_width(text, face, th) / 2 + 4, ty + th / 2 + 3, 2)
    sun_r = 0.17 * W
    sun = cv.ellipse(0, wave_top, sun_r) & cv.rect(-W, wave_top, W, H)
    rays = sun_rays(cv, 0, wave_top, int(p["rays"]), 2 * max(W, H)) & ~dilate(sun, 2.5, cv.cell)
    rays &= cv.rect(-W, wave_top, W, H)
    wv = cv.blank()
    period = W / 5.5
    for i in range(rows):
        yy = wave_top - 0.015 * H - i * 0.065 * H
        wv |= waves(cv, -W, W, yy, 0.018 * H, period, max(2.0, 0.03 * H))
    palms = _palms(cv, p["palms"], W, wave_top - 0.03 * H, 0.34 * H, 0.13 * W) & inside
    items = [(3, frame, 0), (3, tmask | smask, 0), (None, plate, 0), (3, palms, 1.0),
             (2, wv, 0), (1, sun, 0), (1, rays, 0)]
    back = keyholes(cv, base, ctx) if p["hang"] == "asole" else None
    model = _flat_model(cv, ctx, base, 3.2, items, 1.0, colors,
                        [c[0] for c in KINDS["spiaggia"]["colors"]], back=back)
    _check_side(model.width, model.depth, ctx)
    return model


def build_controller(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    n = int(p["count"])
    seat = 0.62 * p["cwidth"]
    W = n * seat + (n - 1) * 8 + 8
    thick, tilt, back, front = p["thick"] + 2.0, math.radians(p["tilt"]), p["back"], p["front"]
    base_t, wall = 4.0, 5.0
    yb = wall + thick                        # inizio dello schienale
    top_y = yb + back * math.sin(tilt)
    top_z = base_t + back * math.cos(tilt)
    depth = top_y + 8 + 16
    x0, x1 = -W / 2, W / 2
    parts_m = [
        prism([(0, 0), (depth, 0), (depth, base_t), (0, base_t)], x0, x1),
        prism([(0, 0), (wall, 0), (wall, front), (0, front)], x0, x1),
        prism([(yb, base_t - 0.5), (top_y, top_z), (top_y + 8, top_z),
               (top_y + 8 + 16, base_t - 0.5)], x0, x1),
    ]
    if n == 2:
        # divisorio fra i due posti, basso per non intralciare
        parts_m.append(prism([(wall - 0.5, base_t - 0.5), (yb + 0.5, base_t - 0.5),
                              (yb + 0.5, base_t + 12), (wall - 0.5, base_t + 12)], -4, 4))
    stand = merge(parts_m)
    # scritta e simbolo in rilievo sulla faccia davanti (y = 0), 1 mm in fuori
    face = p["face"]
    tag = check_text(p["tag"], face, "Scritta sul davanti")
    lh = min(p["letter"], front - 6)
    es = lh * 1.25 if p["emblem"] != "nessuno" else 0.0
    space = W - 12 - (es + 4 if es else 0)
    lh = _fit(tag, face, lh, space, ctx, "Scritta sul davanti") if tag else lh
    tw = text_width(tag, face, lh)
    group = tw + (es + 4 if es and tag else es)
    cv = Canvas(W, front, 0.1 if not preview else 0.2, margin=4)
    zc = front / 2
    ink_t = cv.text(tag, face, lh, -group / 2 + (es + 4 if es and tag else es) + tw / 2, 0) \
        if tag else cv.blank()
    ink_e = cv.blank()
    if es:
        ex = -group / 2 + es / 2
        if p["emblem"] == "stella":
            ink_e = cv.polygon(star_pts(ex, 0, es / 2))
        else:
            ink_e = cv.ellipse(ex, 0, es / 2)
            pitch = max(2.6, es * 0.13)
            for i in range(4):
                yy = -es / 2 + es * 0.22 + i * pitch
                if yy + 1.0 > 0:
                    break
                ink_e &= ~cv.rect(ex - es, yy, ex + es, yy + max(1.1, pitch * (0.5 - 0.06 * i)))
    labels = [c[0] for c in KINDS["controller"]["colors"]]
    parts = [Part(labels[0], 0, stand)]

    def on_front(m: np.ndarray) -> Mesh:
        v, f = extrude(m, 0.0, 1.0, cv)
        if len(f) == 0:
            return v, f
        w = np.empty_like(v)
        w[:, 0] = v[:, 0]
        w[:, 1] = -v[:, 2]
        w[:, 2] = v[:, 1] + zc
        return w, f
    for color, m in ((1, ink_t), (2, ink_e)):
        if m.any():
            parts.append(Part(labels[color], color, on_front(m)))
            if is_thin(m, cv.cell):
                ctx.notes.append(f"Alcuni dettagli di {labels[color]} sono più sottili di "
                                 "0,8 mm: con l'ugello da 0,4 ingrandisci le lettere.")
    ctx.notes.append("Si stampa così com'è, appoggiato sul fondo: niente supporti.")
    view = np.zeros(ink_t.shape, np.int8)
    view[ink_t] = 1
    view[ink_e] = 2
    view[:, :int(4 / cv.cell)] = -1
    view[:, -int(4 / cv.cell):] = -1
    view[:int(4 / cv.cell)] = -1
    view[-int(4 / cv.cell):] = -1
    return Model(parts, colors, labels, W, depth + 1.0, max(top_z, front), ctx.notes,
                 {"letter_height": round(lh, 1)}, view=view)


BUILDERS = {
    "neon": build_neon, "videogioco": build_videogioco, "targa": build_targa,
    "ricercato": build_ricercato, "synthwave": build_synthwave, "spiaggia": build_spiaggia,
    "controller": build_controller,
}


def build(kind: str, params: Optional[dict], colors: Optional[List[str]] = None,
          multicolor: bool = True, preview: bool = False) -> Model:
    p = parse_params(kind, params)
    defaults = [c for _l, c in KINDS[kind]["colors"]]
    cols = list(colors) if colors else defaults
    if len(cols) != len(defaults):
        raise ValueError(f"servono {len(defaults)} colori")
    for c in cols:
        if not (isinstance(c, str) and len(c) == 7 and c[0] == "#"
                and all(ch in "0123456789abcdefABCDEF" for ch in c[1:])):
            raise ValueError(f"colore non valido (aspettato #rrggbb): {c!r}")
    # un solo filamento: chi divide in zone di colore (oggetto da foto) le salta
    p["_one_color"] = not multicolor
    model = BUILDERS[kind](p, cols, preview)
    if not model.auto_colors:
        model.colors = cols
    if not multicolor:
        model.parts = [Part(pt.name, 0, pt.mesh) for pt in model.parts]
        if model.view is not None:
            model.view = np.where(model.view >= 0, 0, -1).astype(np.int8)
    return model


def used_colors(model: Model) -> List[int]:
    return sorted({pt.color for pt in model.parts})


def filename(kind: str, params: Optional[dict]) -> str:
    p = params or {}
    txt = str(p.get("text") or p.get("name") or p.get("tag") or kind)
    safe = "".join(ch for ch in txt if ch.isalnum())[:12] or kind
    return f"{kind}_{safe}.3mf"


# Altri generatori (sagoma, formine, timbri, portafoto, vasi, scatole,
# medagliette, lampada): si registrano in KINDS/BUILDERS.
from . import ideas3d  # noqa: E402,F401
from . import parametric3d  # noqa: E402,F401
from . import bricks3d  # noqa: E402,F401
from . import bricks_catalog  # noqa: E402,F401
from . import stencil  # noqa: E402,F401
from . import relief3d  # noqa: E402,F401
from . import photo_object  # noqa: E402,F401
from . import makers3d  # noqa: E402,F401
from . import workshop3d  # noqa: E402,F401
from . import fabric3d  # noqa: E402,F401
from . import tulle3d  # noqa: E402,F401
from . import bag3d  # noqa: E402,F401
from . import garment3d  # noqa: E402,F401
from . import belt3d  # noqa: E402,F401
from . import shoe3d  # noqa: E402,F401
from . import tenda3d  # noqa: E402,F401
