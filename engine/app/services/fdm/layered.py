"""Quadro a strati con la luce (2026-12-10, richiesta dell'utente). Codice originale.

Un'immagine divisa in 2-5 lastre che si infilano una dietro l'altra nelle
fessure di una base; nella base corre una striscia LED che illumina il
bordo di sotto delle lastre.

- Toni: i pixel del soggetto si dividono per scurezza in N fasce di area
  simile (1 = la piu' chiara, N = la piu' scura); il bianco (o lo sfondo
  tolto) resta vuoto.
- Stampa 3D: lastre sottili (pelle SKIN) con in rilievo i toni dalla loro
  fascia in su: la lastra dietro (1) ha tutto il soggetto, quella davanti
  (N) solo le parti piu' scure. In controluce le parti scure attraversano
  piu' plastica (come una litofania); di fronte si vede la profondita'.
- Laser: lastre di plexiglass trasparente con incisa ognuna la sua fascia
  (davanti la piu' scura); l'incisione si illumina dal bordo.
- Base (stampata o in compensato a strati incollati): le fessure sono
  passanti e le lastre poggiano alle estremita' su due gradini; in mezzo,
  sotto, il canale della striscia LED, aperto dietro per il cavo e senza
  fondo (si stampa capovolta senza ponti; la striscia sta sul tavolo).

Misure in mm. Lastra: x da 0 a plate_w, y da 0 (bordo che va nella
fessura) a plate_h, z = spessore (rilievo verso l'alto = davanti).
Base: x da 0 a base_w, y da 0 (davanti) a base_d, z verso l'alto.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import trimesh
from PIL import Image
from scipy import ndimage

from . import cutout
from .split import _manifold

LAYERS = (2, 3, 4, 5)
MARGIN = 4.0         # cornice attorno all'immagine
SLOT_ZONE = 8.0      # parte bassa della lastra che entra nella fessura
GAP_IMG = 2.0        # fra la parte nella fessura e l'immagine
SKIN = 0.6           # stampa 3D: pelle sottile della lastra
T_FDM = 1.6          # stampa 3D: spessore pieno (cornice, rilievo)
CELL_FDM = 0.2       # mm per pixel dei toni per la stampa 3D
OPEN_MM = 0.4        # via i dettagli piu' sottili (mm)
MIN_AREA = 1.5       # mm2: macchioline piu' piccole si tolgono
MAJORITY_MM = 0.9    # finestra del filtro a maggioranza sulle fasce
# base
SIDE = 8.0           # bordo a destra e a sinistra delle fessure
FRONT = 8.0          # davanti alla prima fessura
BACK = 8.0           # dietro l'ultima fessura
LEDGE = 8.0          # quanto la lastra poggia alle estremita'
CHANNEL_H = 7.0      # altezza del canale della striscia LED
SLOT_DEPTH = 8.0     # profondita' delle fessure (base stampata)
CLEAR_FDM = 0.2      # gioco della fessura sulla base stampata
CLEAR_LASER = 0.15   # gioco della fessura sulla base al laser (dopo il kerf)
CLEAR_LEN = 0.6      # gioco sulla lunghezza della fessura
NUM_SIZE = 4.0


class LayeredError(ValueError):
    pass


# ------------------------------------------------------------ immagine e toni


@dataclass
class Source:
    rgb: Image.Image
    mask: Optional[np.ndarray]   # soggetto (vero) o None = tutta l'immagine
    notes: List[str]

    @property
    def aspect(self) -> float:
        return self.rgb.width / self.rgb.height


def load(data: bytes, background: str = "tieni") -> Source:
    """L'immagine ritagliata sul soggetto (o sulle parti non bianche)."""
    if not data:
        raise LayeredError("Carica un'immagine.")
    notes: List[str] = []
    try:
        if background == "togli":
            m, rgb, how = cutout.subject_mask(data, "auto")
            m, rgb = cutout.crop_to(m, rgb)
            if how == "sfondo":
                notes.append("Ritaglio automatico non disponibile: ho stimato lo sfondo dai bordi.")
            return Source(rgb, np.asarray(m, bool), notes)
        im = cutout.load_image(data)
    except LayeredError:
        raise
    except ValueError as exc:
        raise LayeredError(str(exc)) from exc
    mask = None
    if cutout.has_alpha(im):
        mask = np.asarray(im.convert("RGBA"))[..., 3] > 127
        rgb = cutout.rgb_on_white(im)
    else:
        rgb = im.convert("RGB")
    ink = 1.0 - np.asarray(rgb.convert("L"), np.float32) / 255.0 > 0.12
    if mask is not None:
        ink &= mask
    if ink.sum() < 50:
        raise LayeredError("Nell'immagine non trovo niente di scuro: usa una foto o un disegno su "
                           "fondo chiaro.")
    rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    box = (int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1)
    if mask is not None:
        mask = mask[box[1]:box[3], box[0]:box[2]]
    return Source(rgb.crop(box), mask, notes)


def _thresholds(vals: np.ndarray, n: int) -> np.ndarray:
    """Soglie fra n gruppi di tono (k-medie 1D sull'istogramma, partenza a
    passi uguali fra il piu' chiaro e il piu' scuro): i grigi piatti di un logo restano interi, le foto si dividono
    per toni simili."""
    hist, edges = np.histogram(vals, bins=256, range=(0.0, 1.0))
    mid = (edges[:-1] + edges[1:]) / 2
    lo, hi = np.quantile(vals, [0.01, 0.99])
    c = np.linspace(lo, hi, n)
    for _ in range(50):
        th = (np.sort(c)[1:] + np.sort(c)[:-1]) / 2
        g = np.searchsorted(th, mid)
        new = np.array([np.average(mid[g == i], weights=hist[g == i]) if hist[g == i].sum() else c[i]
                        for i in range(n)])
        if np.allclose(new, c, atol=1e-4):
            break
        c = np.sort(new)
    c = np.sort(c)
    return (c[1:] + c[:-1]) / 2


def _majority(b: np.ndarray, n: int, k: int) -> np.ndarray:
    """Ogni pixel prende la fascia piu' presente attorno (k x k): via le
    righine di una fascia di mezzo sul bordo fra due toni."""
    score = np.stack([ndimage.uniform_filter((b == i).astype(np.float32), k) for i in range(n + 1)])
    return score.argmax(axis=0).astype(np.int8)


def bands(src: Source, n: int, nx: int, ny: int, invert: bool = False,
          cell: float = CELL_FDM) -> Tuple[np.ndarray, List[str]]:
    """Fascia di tono di ogni pixel (riga 0 in alto): 0 = vuoto, 1 = la piu'
    chiara ... n = la piu' scura. Fasce di area simile."""
    if n not in LAYERS:
        raise LayeredError("Lastre: da 2 a 5.")
    g = np.asarray(src.rgb.convert("L").resize((nx, ny), Image.LANCZOS), np.float32) / 255.0
    d = g if invert else 1.0 - g
    d = ndimage.gaussian_filter(d, 0.8)
    if src.mask is not None:
        # sfondo tolto: tutto il soggetto ha un tono, anche le parti chiare
        valid = np.asarray(Image.fromarray(src.mask.astype(np.uint8) * 255).resize(
            (nx, ny), Image.BILINEAR)) > 127
    else:
        valid = d > 0.12
    notes: List[str] = []
    if valid.sum() < 50:
        raise LayeredError("Nell'immagine non trovo niente da dividere in strati.")
    vals = d[valid]
    qs = _thresholds(vals, n)
    out = np.zeros(d.shape, np.int8)
    out[valid] = 1 + (vals[:, None] > qs[None, :]).sum(axis=1)
    out = _majority(out, n, max(3, int(round(MAJORITY_MM / cell)) | 1))
    counts = np.bincount(out.ravel(), minlength=n + 1)[1:]
    used = int((counts >= 0.02 * counts.sum()).sum())
    if used < n:
        notes.append(f"L'immagine ha pochi toni: ne trovo {used} invece di {n}, qualche lastra resta "
                     "quasi vuota. Scegli meno lastre o un'immagine con più sfumature.")
    return out, notes


def clean(m: np.ndarray, cell: float) -> np.ndarray:
    """Via i dettagli piu' sottili di OPEN_MM e le macchioline."""
    r = max(1, int(round(OPEN_MM / 2 / cell)))
    st = ndimage.generate_binary_structure(2, 1)
    m = ndimage.binary_opening(m, st, iterations=r)
    m = ndimage.binary_closing(m, st, iterations=r)
    lab, k = ndimage.label(m)
    if k:
        sizes = ndimage.sum(m, lab, range(1, k + 1)) * cell * cell
        keep = np.zeros(k + 1, bool)
        keep[1:] = sizes >= MIN_AREA
        m = keep[lab]
    return m


def layer_masks(b: np.ndarray, n: int, cell: float, cumulative: bool) -> List[np.ndarray]:
    """Maschere delle lastre, dalla 1 (dietro) alla n (davanti)."""
    return [clean(b >= i if cumulative else b == i, cell) for i in range(1, n + 1)]


PALETTE = [(198, 222, 255), (140, 186, 245), (80, 140, 220), (40, 90, 175), (18, 45, 110)]


def composite_png(b: np.ndarray, n: int, max_px: int = 600) -> bytes:
    """Le fasce a colori (chiaro = dietro, scuro = davanti), per l'anteprima."""
    pal = np.array([(255, 255, 255)] + [PALETTE[round(i * 4 / max(1, n - 1))] for i in range(n)], np.uint8)
    im = Image.fromarray(pal[b])
    if max(im.size) > max_px:
        k = max_px / max(im.size)
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.NEAREST)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def mask_png(m: np.ndarray, max_px: int = 300) -> bytes:
    im = Image.fromarray(np.where(m, 30, 255).astype(np.uint8))
    if max(im.size) > max_px:
        k = max_px / max(im.size)
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.BILINEAR)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ------------------------------------------------------------ misure


@dataclass
class Dims:
    n: int
    img_w: float
    img_h: float
    spacing: float
    plate_t: float
    clear: float

    @property
    def plate_w(self) -> float:
        return self.img_w + 2 * MARGIN

    @property
    def plate_h(self) -> float:
        return SLOT_ZONE + GAP_IMG + self.img_h + MARGIN

    @property
    def img_x0(self) -> float:
        return MARGIN

    @property
    def img_y1(self) -> float:
        """Bordo alto dell'immagine sulla lastra."""
        return SLOT_ZONE + GAP_IMG + self.img_h

    @property
    def slot_w(self) -> float:
        return self.plate_t + self.clear

    @property
    def slot_len(self) -> float:
        return self.plate_w + CLEAR_LEN

    @property
    def base_w(self) -> float:
        return self.slot_len + 2 * SIDE

    @property
    def base_d(self) -> float:
        return FRONT + self.slot_w + (self.n - 1) * self.spacing + BACK

    def slot_y(self, k: int) -> float:
        """Centro della fessura della lastra k (1 = dietro, n = davanti)."""
        return FRONT + self.slot_w / 2 + (self.n - k) * self.spacing

    @property
    def channel(self) -> Tuple[float, float, float, float]:
        """Canale della striscia LED (x0, y0, x1, y1): fino al bordo dietro."""
        x0 = SIDE + CLEAR_LEN / 2 + LEDGE
        return x0, FRONT - 3.0, self.base_w - x0, self.base_d


def dims(aspect: float, size: float, n: int, spacing: float, plate_t: float, clear: float) -> Dims:
    if not 40 <= size <= 250:
        raise LayeredError("Grandezza dell'immagine fra 40 e 250 mm.")
    if not 4 <= spacing <= 25:
        raise LayeredError("Distanza fra le lastre fra 4 e 25 mm.")
    if not 1.0 <= plate_t <= 6.0:
        raise LayeredError("Spessore delle lastre fra 1 e 6 mm.")
    if n not in LAYERS:
        raise LayeredError("Lastre: da 2 a 5.")
    if spacing < plate_t + 2:
        raise LayeredError("Le lastre sono troppo vicine per il loro spessore: aumenta la distanza.")
    w, h = (size, size / aspect) if aspect >= 1 else (size * aspect, size)
    d = Dims(n, round(w, 1), round(h, 1), spacing, plate_t, clear)
    if d.plate_w - 2 * LEDGE < 12:
        raise LayeredError("L'immagine è troppo stretta per la striscia LED: scegli una grandezza "
                           "maggiore.")
    return d


# ------------------------------------------------------------ stampa 3D


def _mesh_bytes(m) -> Tuple[bytes, List[float]]:
    g = m.to_mesh()
    mesh = trimesh.Trimesh(np.asarray(g.vert_properties)[:, :3], np.asarray(g.tri_verts))
    mesh.apply_translation(-mesh.bounds[0])
    buf = io.BytesIO()
    mesh.export(buf, file_type="stl")
    return buf.getvalue(), [round(float(v), 1) for v in mesh.extents]


def _mask_cs(mask: np.ndarray, cell: float, x_left: float, y_top: float):
    from ..laser.raster import mask_contours

    mf = _manifold()
    loops = mask_contours(mask, cell, x_left, y_top, tol=cell * 0.5)
    if not loops:
        return None
    return mf.CrossSection([[(float(x), float(y)) for x, y in p] for p in loops], mf.FillRule.EvenOdd)


def _num_cs(k: int, cx: float, cy: float, size: float = NUM_SIZE):
    from .kitcard import _text_cs

    return _text_cs(str(k), cx, cy, size)


def fdm_plate(mask: np.ndarray, dm: Dims, k: int, cell: float = CELL_FDM):
    """Lastra k stampata: pelle sottile, cornice e parte nella fessura piene,
    toni in rilievo; il numero inciso sulla parte che va nella fessura."""
    mf = _manifold()
    pw, ph = dm.plate_w, dm.plate_h
    outline = mf.CrossSection.square((pw, ph))
    window = mf.CrossSection.square((pw - 2 * MARGIN, ph - SLOT_ZONE - MARGIN)).translate((MARGIN, SLOT_ZONE))
    # piena, meno la tasca (finestra senza i toni) sopra la pelle: la tasca
    # sta tutta dentro il contorno, niente facce esterne sovrapposte
    pocket = window
    cs = _mask_cs(mask, cell, dm.img_x0, dm.img_y1)
    if cs is not None:
        pocket = window - cs
    solid = outline.extrude(T_FDM)
    if not pocket.is_empty():
        solid = solid - pocket.extrude(T_FDM).translate((0, 0, SKIN))
    num = _num_cs(k, pw / 2, SLOT_ZONE / 2)
    if num is not None:
        solid = solid - num.extrude(0.6).translate((0, 0, T_FDM - 0.6))
    return solid


def fdm_base(dm: Dims):
    """Base diritta (z in alto): fessure passanti, canale aperto sotto e dietro."""
    mf = _manifold()
    h = CHANNEL_H + SLOT_DEPTH
    base = mf.Manifold.cube((dm.base_w, dm.base_d, h))
    x0, y0, x1, y1 = dm.channel
    base = base - mf.Manifold.cube((x1 - x0, y1 - y0 + 1, CHANNEL_H + 1)).translate((x0, y0, -1))
    cuts = []
    for k in range(1, dm.n + 1):
        cuts.append(mf.Manifold.cube((dm.slot_len, dm.slot_w, SLOT_DEPTH + 2)).translate(
            (SIDE, dm.slot_y(k) - dm.slot_w / 2, CHANNEL_H)))
        num = _num_cs(k, SIDE / 2, dm.slot_y(k), min(NUM_SIZE, dm.spacing - dm.slot_w - 1))
        if num is not None:
            cuts.append(num.extrude(0.8).translate((0, 0, h - 0.6)))
    return mf.Manifold.batch_boolean([base] + cuts, mf.OpType.Subtract)


def assembled(plates: List, dm: Dims, base) -> bytes:
    """Base con le lastre infilate, per l'anteprima."""
    parts = [base]
    for k, p in enumerate(plates, start=1):
        if p is None:
            continue
        # lastra in piedi: y -> z, il rilievo (z) verso il davanti (y negativa)
        up = p.rotate((90, 0, 0))
        parts.append(up.translate((SIDE + CLEAR_LEN / 2, dm.slot_y(k) + dm.plate_t / 2, CHANNEL_H)))
    mf = _manifold()
    return _mesh_bytes(mf.Manifold.batch_boolean(parts, mf.OpType.Add))[0]


def _pack(n: int, w: float, h: float, bed: Tuple[float, float], gap: float = 5.0) -> List[List[Tuple[int, float, float, bool]]]:
    """Lastre uguali sui piatti, a griglia (girate se ne stanno di piu')."""
    best = None
    for rot in (False, True):
        ww, hh = (h, w) if rot else (w, h)
        cols = int((bed[0] - 6 + gap) // (ww + gap))
        rows = int((bed[1] - 6 + gap) // (hh + gap))
        if cols * rows > 0 and (best is None or cols * rows > best[0] * best[1]):
            best = (cols, rows, rot, ww, hh)
    if best is None:
        raise LayeredError(f"Le lastre ({w:.0f} x {h:.0f} mm) non stanno sul piatto della stampante: "
                           "scegli una grandezza minore.")
    cols, rows, rot, ww, hh = best
    per = cols * rows
    out = []
    for start in range(0, n, per):
        plate = []
        for i, k in enumerate(range(start, min(n, start + per))):
            plate.append((k, (i % cols) * (ww + gap), (i // cols) * (hh + gap), rot))
        out.append(plate)
    return out


def build_fdm(data: bytes, n: int = 3, size: float = 100.0, spacing: float = 8.0,
              background: str = "tieni", invert: bool = False, plates: str = "stampate",
              acrylic_t: float = 3.0, bed: Tuple[float, float] = (180.0, 180.0)) -> Dict[str, object]:
    """Lastre (se plates == "stampate") e base da stampare, con le anteprime.
    plates == "plexiglass": solo la base, per lastre di plexiglass di acrylic_t mm."""
    src = load(data, background)
    printed = plates == "stampate"
    dm = dims(src.aspect, size, n, spacing, T_FDM if printed else acrylic_t, CLEAR_FDM)
    nx, ny = max(1, int(round(dm.img_w / CELL_FDM))), max(1, int(round(dm.img_h / CELL_FDM)))
    b, notes = bands(src, n, nx, ny, invert, CELL_FDM)
    notes = src.notes + notes
    masks = layer_masks(b, n, CELL_FDM, cumulative=printed)
    mf = _manifold()
    base = fdm_base(dm)
    solids = [fdm_plate(m, dm, k) for k, m in enumerate(masks, start=1)] if printed else []
    if not printed:
        # anteprima con lastre lisce dello spessore giusto
        flat = mf.Manifold.cube((dm.plate_w, dm.plate_h, acrylic_t))
        solids_view = [flat] * n
    else:
        solids_view = solids
    prints = []
    if printed:
        for i, group in enumerate(_pack(n, dm.plate_w, dm.plate_h, bed)):
            placed = []
            for k, x, y, rot in group:
                s = solids[k]
                if rot:
                    s = s.rotate((0, 0, 90)).translate((dm.plate_h, 0, 0))
                placed.append(s.translate((x, y, 0)))
            stl, ext = _mesh_bytes(mf.Manifold.batch_boolean(placed, mf.OpType.Add))
            ks = [k + 1 for k, *_ in group]
            prints.append({"what": "lastre", "plates": ks, "stl": stl, "size": ext[:2]})
    bw, bd = dm.base_w, dm.base_d
    if max(bw, bd) > max(bed) - 10 or min(bw, bd) > min(bed) - 10:
        raise LayeredError(f"La base ({bw:.0f} x {bd:.0f} mm) non sta sul piatto: scegli una grandezza "
                           "minore o meno lastre.")
    # base capovolta: le fessure sul piatto, il canale verso l'alto, niente ponti
    base_print = base.rotate((0, 180, 0))
    if bw > bed[0] - 10:
        base_print = base_print.rotate((0, 0, 90))
    stl, ext = _mesh_bytes(base_print)
    prints.append({"what": "base", "plates": [], "stl": stl, "size": ext[:2]})
    if printed:
        notes.append("Lastre: stampale in bianco o in naturale/trasparente (la luce passa), con il "
                     "rilievo verso l'alto. La base va bene in qualsiasi colore.")
    else:
        notes.append(f"Base per lastre di plexiglass da {acrylic_t:g} mm, larghe {dm.plate_w:.1f} mm "
                     f"e alte {dm.plate_h:.1f} mm: falle al laser con «Quadro a strati» e la stessa "
                     "immagine e grandezza.")
    return {
        "dims": {"plate_w": round(dm.plate_w, 1), "plate_h": round(dm.plate_h, 1),
                 "plate_t": dm.plate_t, "base_w": round(bw, 1), "base_d": round(bd, 1),
                 "base_h": CHANNEL_H + SLOT_DEPTH, "channel_w": round(dm.channel[2] - dm.channel[0], 1),
                 "spacing": spacing, "n": n},
        "composite_png": composite_png(b, n),
        "layer_pngs": [mask_png(m) for m in masks],
        "assembled_stl": assembled(solids_view, dm, base),
        "prints": prints,
        "notes": notes,
    }


# ------------------------------------------------------------ laser


def laser_base_layers(dm: Dims, t: float) -> Tuple[int, int]:
    """(strati del canale, strati con le fessure) per un materiale di t mm."""
    return max(1, round(CHANNEL_H / t)), max(1, math.ceil(SLOT_DEPTH / t))
