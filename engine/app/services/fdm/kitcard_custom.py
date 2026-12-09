"""Kit card generate (2026-12-09): oltre ai 4 modelli pronti di kitcard.py,
carte fatte da una sagoma o da un modello 3D dell'utente.

- «croce»: la sagoma (da un'immagine, un disegno, un testo o l'IA locale)
  stampata due volte con le fessure a meta', come l'albero di Natale: le due
  copie si incastrano a croce e stanno in piedi da sole. La fessura cade in
  una colonna piena della sagoma vicino al centro, con almeno WALL di
  materiale ai lati; se la sagoma tocca terra in un punto solo, sotto c'e'
  un piedino.
- «zampe»: un profilo (un animale, un'auto) con due paia di zampe che si
  infilano dal basso, come il dinosauro. Le fessure cadono nei punti bassi
  del profilo a sinistra e a destra; le zampe sono piu' alte dove il corpo e'
  piu' alto, cosi' il corpo resta dritto.
- «fette»: un modello 3D (STL, 3MF, OBJ) tagliato in fette verticali nei due
  versi che si incastrano a griglia, come i modellini di cartone: in ogni
  incrocio la fetta di un verso ha la fessura dall'alto e l'altra dal basso,
  fino a meta' del materiale in comune. Piu' carte se i pezzi non stanno su
  una.

Il resto (telaio, attacchi, numeri, giro di prova) e' quello di kitcard.py.
Codice originale.
"""

from __future__ import annotations

import io
import math
from typing import Dict, List, Optional, Tuple

import numpy as np
import trimesh
from PIL import Image, ImageDraw
from scipy import ndimage

from . import cutout, fonts3d
from . import kitcard as K
from .split import _manifold

KINDS = ("croce", "zampe", "fette")
WALL = 1.6          # materiale ai lati di una fessura, almeno
SMOOTH = 0.8        # via i dettagli piu' sottili di 2 x SMOOTH mm
OVER = 5.0          # «zampe»: quanto la fessura entra nel corpo
CONTOUR_PX = 500    # lato lungo della sagoma per i contorni
MIN_PIECE = 30.0    # mm2: pezzi di fetta piu' piccoli si lasciano fuori


class CustomError(K.KitCardError):
    pass


# ------------------------------------------------------------ sagome


def mask_from_image(data: bytes) -> np.ndarray:
    """Il soggetto di una foto o di un disegno (vero = pieno), riga 0 in alto."""
    try:
        m, _rgb, _how = cutout.subject_mask(data, "auto")
    except Exception as exc:
        raise CustomError("Non riesco a leggere l'immagine: usa un JPG o un PNG.") from exc
    return _clean(np.asarray(m, bool))


def mask_from_text(text: str) -> np.ndarray:
    """Un testo in carattere pieno, con una barra sotto che tiene unite le lettere."""
    text = " ".join(text.split())[:24]
    if not text:
        raise CustomError("Scrivi il testo, per esempio un nome.")
    px = 200
    font = fonts3d._font("pieno", px)
    x0, y0, x1, y1 = font.getbbox(text)
    w, h = x1 - x0 + 40, y1 - y0 + 40
    im = Image.new("L", (w, h + px // 4), 0)
    d = ImageDraw.Draw(im)
    d.text((20 - x0, 20 - y0), text, fill=255, font=font)
    m = np.asarray(im) > 127
    rows = np.nonzero(m.any(axis=1))[0]
    cols = np.nonzero(m.any(axis=0))[0]
    # la barra: dal fondo delle lettere piu' basse (senza le gambe di g, p, q)
    bottoms = [np.nonzero(m[:, c])[0].max() for c in cols]
    base = int(np.percentile(bottoms, 70))
    bar = max(8, int(0.12 * (rows[-1] - rows[0])))
    m[base - bar // 2:base + bar, cols[0]:cols[-1] + 1] = True
    return _clean(m)


def _clean(m: np.ndarray) -> np.ndarray:
    if m.sum() < 50:
        raise CustomError("Non trovo un soggetto nell'immagine: prova con un disegno scuro su fondo chiaro.")
    lab, n = ndimage.label(m)
    if n > 1:
        sizes = ndimage.sum(m, lab, range(1, n + 1))
        m = lab == (int(np.argmax(sizes)) + 1)
    m = ndimage.binary_fill_holes(m)
    rows = np.nonzero(m.any(axis=1))[0]
    cols = np.nonzero(m.any(axis=0))[0]
    return m[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


def outline(mask: np.ndarray, size: float):
    """Sagoma in mm (CrossSection), col lato piu' lungo di `size` mm, spigolo
    in basso a sinistra in (0, 0). I dettagli piu' sottili di 2 x SMOOTH si
    tolgono."""
    from ..laser.raster import mask_contours

    mf = _manifold()
    height = size * mask.shape[0] / max(mask.shape)
    k = CONTOUR_PX / max(mask.shape)
    if k < 1:
        im = Image.fromarray(mask.astype(np.uint8) * 255).resize(
            (max(1, int(mask.shape[1] * k)), max(1, int(mask.shape[0] * k))), Image.BILINEAR)
        mask = np.asarray(im) > 127
    cell = height / mask.shape[0]
    loops = mask_contours(mask, cell, 0.0, height, tol=cell * 0.6)
    if not loops:
        raise CustomError("Non trovo il contorno della sagoma.")
    cs = mf.CrossSection([[(float(x), float(y)) for x, y in p] for p in loops], mf.FillRule.EvenOdd)
    cs = cs.offset(-SMOOTH, mf.JoinType.Round).offset(SMOOTH, mf.JoinType.Round)
    parts = cs.decompose()
    if not parts:
        raise CustomError("La sagoma è troppo sottile: scegli una dimensione più grande.")
    cs = max(parts, key=lambda c: c.area())
    x0, y0, _x1, _y1 = K._bounds(cs)
    return cs.translate((-x0, -y0))


class _Raster:
    """La sagoma come immagine (RES mm per pixel, pari-dispari come i
    contorni): «dentro o fuori» senza ripassare i poligoni a ogni punto."""
    RES = 0.2

    def __init__(self, polys):
        pts = np.concatenate([np.asarray(p, float) for p in polys])
        self.x0, self.y0 = pts.min(0) - 1.0
        x1, y1 = pts.max(0) + 1.0
        w, h = int((x1 - self.x0) / self.RES) + 2, int((y1 - self.y0) / self.RES) + 2
        acc = np.zeros((h, w), bool)
        for p in polys:
            im = Image.new("1", (w, h), 0)
            ImageDraw.Draw(im).polygon([((x - self.x0) / self.RES, (y - self.y0) / self.RES) for x, y in p], fill=1)
            acc ^= np.asarray(im, bool)
        self.a = acc

    def __call__(self, x: float, y: float) -> bool:
        c, r = int(round((x - self.x0) / self.RES)), int(round((y - self.y0) / self.RES))
        return 0 <= r < self.a.shape[0] and 0 <= c < self.a.shape[1] and bool(self.a[r, c])


def _column(polys, x: float, y0: float, y1: float, step: float = 0.4) -> List[Tuple[float, float]]:
    """Tratti pieni della verticale x fra y0 e y1 (polys: poligoni o _Raster)."""
    inside = polys if isinstance(polys, _Raster) else _Raster(polys)
    ys = np.arange(y0 - step, y1 + 2 * step, step)
    ins = [inside(x, float(y)) for y in ys]
    out, start = [], None
    for y, i in zip(ys, ins):
        if i and start is None:
            start = float(y)
        if not i and start is not None:
            out.append((start, float(y) - step))
            start = None
    return out


def _walls_ok(polys, x: float, ya: float, yb: float, half: float) -> bool:
    """Ai lati della fessura (x +- half) c'e' materiale da ya a yb."""
    for y in np.arange(ya, yb + 0.01, 0.8):
        for sx in (-1, 1):
            if not polys(x + sx * half, float(y)):
                return False
    return True


# ------------------------------------------------------------ croce


def croce(cs) -> Tuple[List[K.Part], List[str], List[str]]:
    mf = _manifold()
    notes: List[str] = []
    x0, y0, x1, y1 = K._bounds(cs)
    w, h = x1 - x0, y1 - y0
    # tocca terra in un punto solo? un piedino sotto
    polys = cs.to_polygons()
    v = np.concatenate([np.asarray(p, float) for p in polys])
    foot = v[v[:, 1] <= y0 + 1.0]
    if foot[:, 0].max() - foot[:, 0].min() < max(12.0, 0.25 * w):
        fw = max(24.0, 0.45 * w)
        cx = float(foot[:, 0].mean())
        # il piedino sale finche' la sagoma e' larga abbastanza per la fessura
        ras = _Raster(polys)
        need = K.T + K.CLEAR + 2 * WALL + 2.0
        top = y0 + 2.0
        for y in np.arange(y0, y0 + 0.5 * h, 0.4):
            if ras(cx - need / 2, float(y)) and ras(cx + need / 2, float(y)) and ras(cx, float(y)):
                top = float(y) + 2.0
                break
        cs = cs + mf.CrossSection.square((fw, top - y0 + 2.0)).translate((cx - fw / 2, y0 - 2.0))
        x0, y0, x1, y1 = K._bounds(cs)
        cs = cs.translate((-x0, -y0))
        x0, y0, x1, y1 = K._bounds(cs)
        w, h = x1 - x0, y1 - y0
        notes.append("La sagoma toccava terra in un punto solo: sotto c'è un piedino per farla stare in piedi.")
    polys = _Raster(cs.to_polygons())
    half = (K.T + K.CLEAR) / 2 + WALL
    cx = x0 + w / 2
    best = None
    for x in np.arange(x0 + half + 1, x1 - half - 1, 0.5):
        col = _column(polys, float(x), y0, y1)
        if len(col) != 1:
            continue
        a, b = col[0]
        if b - a < 0.5 * h or a > y0 + 0.15 * h:
            continue
        # materiale ai lati dal fondo a poco sopra la meta': li' si tengono
        # le due meta' di ogni copia (la punta, piu' stretta, la incide la fessura)
        if not _walls_ok(polys, float(x), a + 1.0, (a + b) / 2 + 0.2 * (b - a), half):
            continue
        score = (b - a) - 0.6 * abs(x - cx)
        if best is None or score > best[0]:
            best = (score, float(x), a, b)
    if best is None:
        raise CustomError("La sagoma non ha una parte piena abbastanza larga dal basso all'alto per la fessura "
                          "a croce: prova «con zampe», una dimensione più grande o una sagoma più piena.")
    _s, x, a, b = best
    mid = (a + b) / 2
    pa = K.Part("sagoma A", [], cuts=[K.slot_up(x, mid + K.SLOT_EXTRA)], cs=cs)
    pb = K.Part("sagoma B", [], cuts=[K.slot_down(x, mid - K.SLOT_EXTRA)], cs=cs)
    steps = ["Stacca {sagoma A} e {sagoma B} e togli i residui degli attacchi.",
             "Tieni {sagoma A} con la fessura in basso e {sagoma B} con la fessura in alto.",
             "Infila {sagoma B} dall'alto dentro {sagoma A}, a croce, finché le basi sono pari."]
    return [pa, pb], steps, notes


# ------------------------------------------------------------ zampe


def zampe(cs) -> Tuple[List[K.Part], List[str], List[str]]:
    x0, y0, x1, y1 = K._bounds(cs)
    w, h = x1 - x0, y1 - y0
    polys = _Raster(cs.to_polygons())
    half = (K.T + K.CLEAR) / 2 + WALL
    spots = []
    for lo, hi in ((0.12, 0.45), (0.55, 0.88)):
        best = None
        for x in np.arange(x0 + lo * w, x0 + hi * w, 0.5):
            col = _column(polys, float(x), y0, y1)
            if not col:
                continue
            a, b = col[0]
            if b - a < OVER + WALL + 1:
                continue
            if not _walls_ok(polys, float(x), a + 0.8, a + OVER + WALL, half):
                continue
            score = -a + 0.2 * (b - a)
            if best is None or score > best[0]:
                best = (score, float(x), a)
        if best is None:
            raise CustomError("Non trovo due punti pieni nella parte bassa del profilo per le zampe: "
                              "prova «a croce» o una dimensione più grande.")
        spots.append(best[1:])
    leg_h = float(np.clip(0.3 * h, 16.0, 36.0))
    leg_w = float(np.clip(0.4 * h, 24.0, 44.0))
    low = min(a for _x, a in spots)
    body = K.Part("corpo", [], cuts=[K.slot_up(x, a + OVER) for x, a in spots], cs=cs)
    legs = []
    for (x, a), name in zip(spots, ("zampe davanti", "zampe dietro")):
        lh = leg_h + (a - low)
        foot = 0.27 * leg_w
        notch = min(0.55 * leg_h, lh - OVER - 4.0)
        pts = [(0, 0), (foot, 0), (foot, notch), (leg_w - foot, notch), (leg_w - foot, 0),
               (leg_w, 0), (leg_w, lh), (0, lh)]
        legs.append(K.Part(name, pts, cuts=[K.slot_down(leg_w / 2, lh - OVER)]))
    if abs(spots[0][1] - spots[1][1]) < 0.3:
        legs = [K.Part("zampe", legs[0].outline, cuts=legs[0].cuts, copies=2)]
        steps = ["Stacca {corpo} e le due {zampe}.",
                 "Infila le {zampe} dal basso nelle due fessure di {corpo}, a croce.",
                 "Spingi finché le fessure sono tutte dentro: sta in piedi da solo."]
    else:
        steps = ["Stacca {corpo}, {zampe davanti} e {zampe dietro}.",
                 "Infila {zampe davanti} nella fessura a sinistra di {corpo} e {zampe dietro} in quella a destra, "
                 "dal basso, a croce: sono alte diverse apposta, così il corpo resta dritto.",
                 "Spingi finché le fessure sono tutte dentro: sta in piedi da solo."]
    return [body] + legs, steps, []


# ------------------------------------------------------------ fette


def load_model(data: bytes, filename: str):
    """Modello 3D -> Manifold (mm, z in alto)."""
    mf = _manifold()
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "stl").lower()
    if ext not in ("stl", "3mf", "obj"):
        raise CustomError("Usa un file STL, 3MF o OBJ.")
    try:
        sc = trimesh.load(io.BytesIO(data), file_type=ext, force="scene")
        mesh = sc.to_geometry() if hasattr(sc, "to_geometry") else sc.dump(concatenate=True)
    except Exception as exc:
        raise CustomError("Non riesco a leggere il modello 3D.") from exc
    if mesh is None or len(mesh.faces) == 0:
        raise CustomError("Il file non contiene un modello 3D.")
    mesh.merge_vertices()
    m = mf.Manifold(mf.Mesh(vert_properties=np.asarray(mesh.vertices, np.float32),
                            tri_verts=np.asarray(mesh.faces, np.uint32)))
    if m.is_empty():
        raise CustomError("Il modello ha dei buchi (non è chiuso): ripara la STL e riprova.")
    return m


def fette(m, longest: float, n: int) -> Tuple[List[K.Part], List[str], List[str]]:
    mf = _manifold()
    lo, hi = np.asarray(m.bounding_box()[:3]), np.asarray(m.bounding_box()[3:])
    size = hi - lo
    if size[2] <= 0:
        raise CustomError("Il modello è piatto: per le fette serve un modello con un'altezza.")
    k = longest / float(size.max())
    m = m.translate(tuple(-lo)).scale((k, k, k))
    sx, sy, sz = size * k
    n = int(min(8, max(2, n)))
    step = max(sx, sy) / n
    nx = max(2, int(round(sx / step)))
    ny = max(2, int(round(sy / step)))
    xs = [(i + 0.5) * sx / nx for i in range(nx)]
    ys = [(j + 0.5) * sy / ny for j in range(ny)]
    # fetta X a x=c: piano (y, z); fetta Y a y=c: piano (x, z)
    to_x = m.transform(np.array([[0, 1, 0, 0], [0, 0, 1, 0], [1, 0, 0, 0]], float))
    to_y = m.transform(np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0]], float))
    sec_x = [to_x.slice(c) for c in xs]
    sec_y = [to_y.slice(c) for c in ys]
    sw = K.T + K.CLEAR
    cuts_x: List[list] = [[] for _ in xs]
    cuts_y: List[list] = [[] for _ in ys]
    for i, cx in enumerate(xs):
        px = sec_x[i].to_polygons()
        if not px:
            continue
        px = _Raster(px)
        for j, cy in enumerate(ys):
            for a, b in _column(px, cy, 0.0, sz, step=0.3):
                if b - a < 0.6:
                    continue
                mid = (a + b) / 2
                cuts_x[i].append(K._rect(cy - sw / 2, mid - K.SLOT_EXTRA, cy + sw / 2, b + 0.6))
                cuts_y[j].append(K._rect(cx - sw / 2, a - 0.6, cx + sw / 2, mid + K.SLOT_EXTRA))
    parts: List[K.Part] = []
    notes: List[str] = []
    dropped = 0
    for tag, secs, cuts in (("X", sec_x, cuts_x), ("Y", sec_y, cuts_y)):
        for i, (cs, cut) in enumerate(zip(secs, cuts)):
            if cs.is_empty():
                continue
            whole = cs
            for c in cut:
                whole = whole - mf.CrossSection([K._ccw(list(c))], mf.FillRule.Positive)
            comps = [c for c in whole.decompose() if c.area() >= MIN_PIECE]
            dropped += len(whole.decompose()) - len(comps)
            for q, comp in enumerate(sorted(comps, key=lambda c: K._bounds(c)[0])):
                name = f"fetta {tag}{i + 1}" + (f"{'abcdefgh'[q]}" if len(comps) > 1 and q < 8 else "")
                parts.append(K.Part(name, [], cs=comp))
    if not parts:
        raise CustomError("Il modello non dà fette utilizzabili: prova una dimensione più grande.")
    if dropped:
        notes.append(f"{dropped} pezzetti troppo piccoli sono stati lasciati fuori.")
    names_x = sorted({p.name for p in parts if p.name.startswith("fetta X")}, key=_natural)
    names_y = sorted({p.name for p in parts if p.name.startswith("fetta Y")}, key=_natural)
    steps = ["Stacca tutti i pezzi e togli i residui degli attacchi.",
             "Metti in piedi le fette X, in ordine e con le fessure in alto: "
             + ", ".join("{" + nm + "}" for nm in names_x) + ".",
             "Infila dall'alto le fette Y, a croce e in ordine, con le fessure in basso: "
             + ", ".join("{" + nm + "}" for nm in names_y) + ".",
             "Spingi finché tutte le fessure sono dentro: le fette si tengono a griglia."]
    notes.append(f"{nx} fette in un verso e {ny} nell'altro, a {step:.0f} mm l'una dall'altra.")
    return parts, steps, notes


def _natural(s: str):
    import re

    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


# ------------------------------------------------------------ tutto insieme


def build(kind: str, size: float, bed: Tuple[float, float] = (180.0, 180.0), *,
          image: Optional[bytes] = None, text: str = "", model: Optional[bytes] = None,
          model_name: str = "", slices: int = 4, title: str = "") -> Dict[str, object]:
    if kind not in KINDS:
        raise CustomError("Tipo sconosciuto: " + ", ".join(KINDS))
    if not 30 <= size <= 200:
        raise CustomError("Dimensione fra 30 e 200 mm.")
    if kind == "fette":
        if not model:
            raise CustomError("Carica un modello 3D (STL, 3MF o OBJ).")
        parts, steps, notes = fette(load_model(model, model_name or "modello.stl"), size, slices)
        name = title or (model_name.rsplit(".", 1)[0] if model_name else "Modello a fette")
        max_cards = 6
    else:
        if image:
            mask = mask_from_image(image)
        elif text.strip():
            mask = mask_from_text(text)
        else:
            raise CustomError("Scegli un'immagine o scrivi un testo.")
        cs = outline(mask, size)
        parts, steps, notes = croce(cs) if kind == "croce" else zampe(cs)
        name = title or (text.strip()[:20] if text.strip() and not image else
                         ("La mia sagoma" if kind == "croce" else "Il mio animale"))
        max_cards = 2
    r = K.build_parts("custom", name[:24], parts, steps, bed, max_cards=max_cards)
    r["notes"] = notes
    r["kind"] = kind
    return r
