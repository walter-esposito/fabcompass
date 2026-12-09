"""Foto a colori FDM (fasi 3 e 4 di docs/photo_print.md, 2026-11-21).
Codice originale FabCompass.

MOSAICO: la foto ridotta a 2-6 colori (quelli delle bobine), stampata come
lastra piatta: ogni colore e' una parte "a filo" nei primi strati della
faccia (meglio con la faccia sul piatto: viene liscia e i cambi colore
stanno tutti nei primi 3 strati). Resa da illustrazione/poster.

FOTO A COLORI CMY + BIANCO (luce normale, non in controluce): su una base
bianca opaca, per ogni pixel una pila di strati ciano, magenta e giallo
(dal basso). Ogni strato copre una parte di cio' che sta sotto e filtra la
luce del suo colore: ciano su giallo da' verde. Il numero di strati di
ogni colore per pixel e' quello che si avvicina di piu' al colore della
foto (tabella di tutte le combinazioni, distanza nello spazio Lab). La
trasparenza dei filamenti (TD: spessore oltre il quale il colore sotto
non si vede piu') si misura con la stampa di prova a gradini.

Modello per strato di spessore h di un filamento di colore C:
   a = 1 - 0.05 ** (h / TD)                (a spessore TD resta il 5%)
   filtro = (C/255) ** (2 h / TD)            (uno strato sottile filtra poco)
   colore = a * C + (1 - a) * colore_sotto * filtro
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage as ndi

from .photo3d import (PLA_DENSITY, Mesh, _bounds, _png, _rgb, _usable, _public, box_mesh,
                      load_image_rgb, signed_volume, voxel_mesh)

# ------------------------------------------------------------------ colore

def _hex(rgb: Sequence[float]) -> str:
    return "#%02x%02x%02x" % tuple(int(round(max(0, min(255, v)))) for v in rgb)


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """RGB 0..255 (..., 3) -> CIE Lab (D65)."""
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], -1)


def _nearest(lab_px: np.ndarray, lab_pal: np.ndarray, chunk: int = 20000) -> Tuple[np.ndarray, np.ndarray]:
    """Indice e distanza del colore piu' vicino per ogni pixel (N,3)."""
    idx = np.empty(len(lab_px), np.int32)
    dist = np.empty(len(lab_px), np.float32)
    for s in range(0, len(lab_px), chunk):
        d = ((lab_px[s:s + chunk, None, :] - lab_pal[None, :, :]) ** 2).sum(-1)
        idx[s:s + chunk] = d.argmin(1)
        dist[s:s + chunk] = np.sqrt(d.min(1))
    return idx, dist


def _sample(img: Image.Image, n: int = 4000) -> np.ndarray:
    w, h = img.size
    s = min(1.0, math.sqrt(n / (w * h)))
    im = img.resize((max(1, int(w * s)), max(1, int(h * s))), Image.BOX)
    return np.asarray(im, np.float64).reshape(-1, 3)


def kmeans_palette(img: Image.Image, k: int, iters: int = 25) -> List[str]:
    """k colori rappresentativi della foto (k-means in Lab), dal piu'
    scuro al piu' chiaro."""
    px = _sample(img, 6000)
    lab = rgb_to_lab(px)
    rng = np.random.default_rng(7)
    # inizializzazione k-means++
    cent = [lab[rng.integers(len(lab))]]
    for _ in range(1, k):
        d = np.min([((lab - c) ** 2).sum(1) for c in cent], axis=0)
        cent.append(lab[rng.choice(len(lab), p=d / d.sum()) if d.sum() > 0 else rng.integers(len(lab))])
    cent = np.array(cent)
    for _ in range(iters):
        lab_idx, _d = _nearest(lab, cent)
        new = np.array([lab[lab_idx == j].mean(0) if (lab_idx == j).any() else cent[j] for j in range(k)])
        if np.allclose(new, cent, atol=0.05):
            break
        cent = new
    lab_idx, _d = _nearest(lab, cent)
    cols = [px[lab_idx == j].mean(0) if (lab_idx == j).any() else np.array([128.0] * 3) for j in range(k)]
    cols.sort(key=lambda c: rgb_to_lab(c)[0])
    return [_hex(c) for c in cols]


def palette_error(img: Image.Image, colors: Sequence[str]) -> float:
    """Errore medio (Delta E) della foto ridotta a questi colori."""
    lab = rgb_to_lab(_sample(img))
    pal = rgb_to_lab(np.array([_rgb(c) for c in colors]))
    return float(_nearest(lab, pal)[1].mean())


def suggest_mosaic(img: Image.Image, spools: List[dict], k: int) -> Tuple[List[dict], Optional[float]]:
    """k bobine che riproducono meglio la foto (errore medio minimo):
    scelta golosa + scambi finche' migliora."""
    cand = _usable(spools)
    if len(cand) < k:
        return [], None
    lab = rgb_to_lab(_sample(img))
    pal = rgb_to_lab(np.array([s["_rgb"] for s in cand]))
    D = np.sqrt(((lab[:, None, :] - pal[None, :, :]) ** 2).sum(-1))       # (pixel, bobina)

    def cost(sel):
        return float(D[:, list(sel)].min(1).mean())
    chosen: List[int] = []
    for _ in range(k):
        best = min((i for i in range(len(cand)) if i not in chosen), key=lambda i: cost(chosen + [i]))
        chosen.append(best)
    improved = True
    while improved:
        improved = False
        for a in range(k):
            for i in range(len(cand)):
                if i in chosen:
                    continue
                trial = chosen[:a] + [i] + chosen[a + 1:]
                if cost(trial) < cost(chosen) - 1e-6:
                    chosen = trial
                    improved = True
    chosen.sort(key=lambda i: rgb_to_lab(cand[i]["_rgb"])[0])
    return [_public(cand[i], None) for i in chosen], round(cost(chosen), 1)


# ================================================================ MOSAICO

@dataclass
class MosaicParams:
    width: float = 100.0
    colors: Sequence[str] = ("#1a1a1a", "#c8323c", "#e8c547", "#f4f4f0")
    thickness: float = 2.0          # lastra
    inlay: float = 0.6              # profondita' dei colori nella faccia
    pixel: float = 0.5              # lato del "tassello" (circa l'ugello)
    frame: float = 3.0              # cornice nel primo colore
    face_down: bool = True          # faccia con la foto sul piatto (liscia)
    dither: bool = False            # puntinatura (piu' sfumature, piu' cambi)
    autocontrast: bool = True


def _check_mosaic(p: MosaicParams) -> None:
    if not 20 <= p.width <= 250:
        raise ValueError("Larghezza tra 20 e 250 mm.")
    if not 2 <= len(p.colors) <= 6:
        raise ValueError("Da 2 a 6 colori.")
    for c in p.colors:
        _rgb(c)
    if not 0.3 <= p.pixel <= 2.0:
        raise ValueError("Dettaglio (tassello) tra 0,3 e 2 mm.")
    if not 0.2 <= p.inlay < p.thickness <= 10:
        raise ValueError("Spessore: la profondità dei colori deve essere minore della lastra (al massimo 10 mm).")
    if not 0 <= p.frame <= 20:
        raise ValueError("Cornice tra 0 e 20 mm.")


def _mode_filter(lbl: np.ndarray, k: int, passes: int = 2) -> np.ndarray:
    """Toglie i tasselli isolati (piu' piccoli dell'ugello): ogni pixel
    prende il colore piu' frequente nel suo intorno 3x3."""
    for _ in range(passes):
        counts = np.stack([ndi.uniform_filter((lbl == j).astype(np.float32), 3, mode="nearest")
                           for j in range(k)])
        lbl = counts.argmax(0).astype(lbl.dtype)
    return lbl


def mosaic_labels(img: Image.Image, p: MosaicParams, max_px: int) -> Tuple[np.ndarray, float]:
    """Etichetta di colore per tassello (ny, nx) e lato del tassello."""
    if p.autocontrast:
        img = ImageOps.autocontrast(img, cutoff=1)
    inner_w = max(1.0, p.width - 2 * p.frame)
    w, h = img.size
    inner_h = inner_w * h / w
    px = max(p.pixel, math.sqrt(inner_w * inner_h / max_px))
    nx, ny = max(2, int(round(inner_w / px))), max(2, int(round(inner_h / px)))
    small = img.resize((nx, ny), Image.LANCZOS)
    pal = np.array([_rgb(c) for c in p.colors])
    if p.dither:
        pimg = Image.new("P", (1, 1))
        flat = [int(v) for c in pal for v in c] + [0] * (768 - 3 * len(pal))
        pimg.putpalette(flat)
        q = small.quantize(palette=pimg, dither=Image.Dither.FLOYDSTEINBERG)
        lbl = np.asarray(q, np.int32)
        lbl = np.clip(lbl, 0, len(pal) - 1)
    else:
        lab = rgb_to_lab(np.asarray(small, np.float64).reshape(-1, 3))
        idx, _d = _nearest(lab, rgb_to_lab(pal))
        lbl = _mode_filter(idx.reshape(ny, nx), len(pal))
    return lbl, inner_w / nx


def build_mosaic(data: bytes, p: MosaicParams, preview: bool = False) -> dict:
    _check_mosaic(p)
    img = load_image_rgb(data)
    lbl, px = mosaic_labels(img, p, 12000 if preview else 90000)
    ny, nx = lbl.shape
    inner_w, inner_h = nx * px, ny * px
    W, H = inner_w + 2 * p.frame, inner_h + 2 * p.frame
    if p.face_down:
        lbl_geo = lbl[:, ::-1]                     # vista da sotto: a specchio
        z0, z1 = 0.0, p.inlay
    else:
        lbl_geo = lbl
        z0, z1 = p.thickness - p.inlay, p.thickness
    plate = box_mesh(-W / 2, -H / 2, 0, W / 2, H / 2, p.thickness)
    xs = -inner_w / 2 + np.arange(nx + 1) * px
    ys = inner_h / 2 - np.arange(ny + 1) * px
    meshes: List[Mesh] = [plate]
    grams = []
    for j in range(1, len(p.colors)):         # parte 0 = lastra (primo colore)
        occ = (lbl_geo == j)[None, :, :]
        meshes.append(voxel_mesh(occ, xs, ys, np.array([z0, z1])))
    area = px * px
    for j in range(len(p.colors)):
        n = int((lbl == j).sum())
        vol = n * area * p.inlay if j else W * H * p.thickness - (lbl != 0).sum() * area * p.inlay
        grams.append(round(vol / 1000 * PLA_DENSITY, 1))
    pal = np.array([_rgb(c) for c in p.colors])
    sim = pal[lbl]
    if p.frame > 0:
        f = max(1, int(round(p.frame / px)))
        sim = np.pad(sim, ((f, f), (f, f), (0, 0)), mode="constant")
        sim[:f, :] = sim[-f:, :] = sim[:, :f] = sim[:, -f:] = pal[0]
    k = max(1, int(round(600 / max(sim.shape[:2]))))
    sim_img = np.kron(sim, np.ones((k, k, 1)))
    w, d, h = _bounds([m for m in meshes if len(m[1])])
    return {"meshes": meshes, "width_mm": w, "depth_mm": d, "height_mm": h,
            "grams": grams, "sim_png": _png(sim_img),
            "error": round(palette_error(img, p.colors), 1)}


def mosaic_process(p: MosaicParams) -> Dict[str, str]:
    return {"layer_height": "0.2", "initial_layer_print_height": "0.2"}


# ===================================================== CMY + bianco (luce)

CMYW = ("#f4f4f0", "#00aeef", "#ec008c", "#fff200")       # bianco, C, M, Y
TD_DEFAULT = (1.2, 1.2, 1.2)                               # mm, da misurare


@dataclass
class CmyParams:
    width: float = 100.0
    colors: Sequence[str] = CMYW
    td: Sequence[float] = TD_DEFAULT
    base: float = 1.0               # base bianca (riflette la luce)
    layer: float = 0.08
    first_layer: float = 0.2
    levels: int = 8                 # gradini per colore (0..levels)
    pixel: float = 0.4
    frame: float = 3.0
    autocontrast: bool = True


def _check_cmy(p: CmyParams) -> None:
    if not 20 <= p.width <= 200:
        raise ValueError("Larghezza tra 20 e 200 mm.")
    if len(p.colors) != 4 or len(p.td) != 3:
        raise ValueError("Servono 4 colori (bianco, ciano, magenta, giallo) e 3 TD.")
    for c in p.colors:
        _rgb(c)
    for t in p.td:
        if not 0.1 <= float(t) <= 10:
            raise ValueError("TD dei filamenti tra 0,1 e 10 mm (fai la stampa di prova).")
    if not 0.04 <= p.layer <= 0.2:
        raise ValueError("Altezza strato tra 0,04 e 0,2 mm.")
    if not 0.6 <= p.base <= 4:
        raise ValueError("Base bianca tra 0,6 e 4 mm.")
    if not 2 <= p.levels <= 10:
        raise ValueError("Gradini per colore tra 2 e 10.")
    if not 0.3 <= p.pixel <= 2.0:
        raise ValueError("Dettaglio tra 0,3 e 2 mm.")


def _snap_base(p: CmyParams) -> float:
    k = max(0, math.ceil((p.base - p.first_layer) / p.layer - 1e-9))
    return round(p.first_layer + k * p.layer, 4)


def max_layers(p: CmyParams) -> List[int]:
    """Strati massimi di ogni colore: fino al suo TD (oltre non cambia)."""
    return [max(1, int(math.ceil(float(t) / p.layer - 1e-9))) for t in p.td]


def stack_color(n: Sequence[int], p: CmyParams) -> np.ndarray:
    """Colore che si vede con n[c] strati di C, M, Y sopra il bianco."""
    out = _rgb(p.colors[0]).astype(float)
    for c in range(3):
        col = _rgb(p.colors[c + 1]).astype(float)
        a = 1 - 0.05 ** (p.layer / float(p.td[c]))
        # filtro di un solo strato: piu' debole quanto piu' lo strato e'
        # sottile rispetto al TD (uno strato sottile lascia passare quasi tutto)
        tint = (np.maximum(col, 25.0) / 255.0) ** (2.0 * p.layer / float(p.td[c]))
        for _ in range(int(n[c])):
            out = a * col + (1 - a) * out * tint
    return out


def cmy_table(p: CmyParams) -> Tuple[np.ndarray, np.ndarray]:
    """Tutte le combinazioni (strati C, M, Y) e il colore che danno."""
    mx = max_layers(p)
    # gradini fitti vicino a zero (i colori tenui cambiano molto col
    # primo strato), radi verso il massimo
    steps = [sorted({int(round(m * (i / p.levels) ** 1.8)) for i in range(p.levels + 1)} | {1})
             for m in mx]
    combos = np.array(list(itertools.product(*steps)), np.int32)
    cols = np.array([stack_color(c, p) for c in combos])
    return combos, cols


def cmy_layers(img: Image.Image, p: CmyParams, max_px: int) -> Tuple[np.ndarray, np.ndarray, float]:
    """Per tassello: strati di C, M, Y (ny, nx, 3) e colore simulato."""
    if p.autocontrast:
        img = ImageOps.autocontrast(img, cutoff=1)
    inner_w = max(1.0, p.width - 2 * p.frame)
    w, h = img.size
    inner_h = inner_w * h / w
    px = max(p.pixel, math.sqrt(inner_w * inner_h / max_px))
    nx, ny = max(2, int(round(inner_w / px))), max(2, int(round(inner_h / px)))
    small = np.asarray(img.resize((nx, ny), Image.LANCZOS), np.float64)
    combos, cols = cmy_table(p)
    idx, _d = _nearest(rgb_to_lab(small.reshape(-1, 3)), rgb_to_lab(cols))
    return combos[idx].reshape(ny, nx, 3), cols[idx].reshape(ny, nx, 3), inner_w / nx


def build_cmy(data: bytes, p: CmyParams, preview: bool = False) -> dict:
    _check_cmy(p)
    img = load_image_rgb(data)
    n, sim, px = cmy_layers(img, p, 3500 if preview else 60000)
    return _cmy_meshes(n, sim, px, p, error=None)


def _cmy_meshes(n: np.ndarray, sim: np.ndarray, px: float, p: CmyParams, error) -> dict:
    ny, nx, _ = n.shape
    inner_w, inner_h = nx * px, ny * px
    W, H = inner_w + 2 * p.frame, inner_h + 2 * p.frame
    base = _snap_base(p)
    white = box_mesh(-W / 2, -H / 2, 0, W / 2, H / 2, base)
    nz = int(n.sum(-1).max()) if n.size else 0
    xs = -inner_w / 2 + np.arange(nx + 1) * px
    ys = inner_h / 2 - np.arange(ny + 1) * px
    zs = base + np.arange(nz + 1) * p.layer
    meshes: List[Mesh] = [white]
    start = np.zeros((ny, nx), np.int32)
    vols = []
    for c in range(3):
        occ = np.zeros((max(nz, 1), ny, nx), bool)
        for li in range(nz):
            occ[li] = (li >= start) & (li < start + n[..., c])
        meshes.append(voxel_mesh(occ, xs, ys, zs) if nz else (np.zeros((0, 3)), np.zeros((0, 3), np.int64)))
        vols.append(float(n[..., c].sum() * px * px * p.layer))
        start = start + n[..., c]
    grams = [round(W * H * base / 1000 * PLA_DENSITY, 1)] + [round(v / 1000 * PLA_DENSITY, 1) for v in vols]
    if p.frame > 0:
        f = max(1, int(round(p.frame / px)))
        sim = np.pad(sim, ((f, f), (f, f), (0, 0)), mode="constant")
        wc = _rgb(p.colors[0])
        sim[:f, :] = sim[-f:, :] = sim[:, :f] = sim[:, -f:] = wc
    k = max(1, int(round(600 / max(sim.shape[:2]))))
    w, d, h = _bounds([m for m in meshes if len(m[1])])
    out = {"meshes": meshes, "width_mm": w, "depth_mm": d, "height_mm": h, "grams": grams,
           "sim_png": _png(np.kron(sim, np.ones((k, k, 1)))), "max_layers": max_layers(p)}
    if error is not None:
        out["error"] = error
    return out


# --------------------------------------------- stampa di prova (gradini TD)

CALIB_STEPS = 12


def build_cmy_calibration(p: CmyParams) -> dict:
    """Tre file di gradini (ciano, magenta, giallo) su base bianca: il
    gradino k ha k strati; a destra un blocco pieno (2 x 12 strati).
    L'utente guarda da quale gradino il colore e' uguale al blocco pieno:
    TD = gradino x altezza strato. Una tacca bianca ogni 4 gradini."""
    _check_cmy(p)
    step_w, row_h, gap = 6.0, 9.0, 3.0
    full = 2 * CALIB_STEPS
    W = (CALIB_STEPS + 2) * step_w + 6
    H = 3 * row_h + 4 * gap
    base = _snap_base(p)
    meshes: List[Mesh] = [box_mesh(-W / 2, -H / 2, 0, W / 2, H / 2, base)]
    for c in range(3):
        y1 = H / 2 - gap - c * (row_h + gap)
        y0 = y1 - row_h
        parts = []
        for k in range(1, CALIB_STEPS + 1):
            x0 = -W / 2 + 3 + (k - 1) * step_w
            parts.append(box_mesh(x0, y0, base, x0 + step_w, y1, base + k * p.layer))
        x0 = -W / 2 + 3 + CALIB_STEPS * step_w + 2
        parts.append(box_mesh(x0, y0, base, x0 + step_w * 2 - 2, y1, base + full * p.layer))
        v = np.concatenate([m[0] for m in parts])
        f = np.concatenate([m[1] + sum(len(q[0]) for q in parts[:i]) for i, m in enumerate(parts)])
        meshes.append((v, f))
    # tacche bianche (rilievo di 0,4 mm sul bordo basso) ai gradini 4, 8, 12
    for k in (4, 8, 12):
        x = -W / 2 + 3 + (k - 0.5) * step_w
        t = box_mesh(x - 0.6, -H / 2 + 0.6, base, x + 0.6, -H / 2 + 2.2, base + 0.4)
        v0, f0 = meshes[0]
        meshes[0] = (np.concatenate([v0, t[0]]), np.concatenate([f0, t[1] + len(v0)]))
    sim = np.zeros((int(H * 6), int(W * 6), 3))
    sim[:] = _rgb(p.colors[0])
    for c in range(3):
        y1 = int((gap + c * (row_h + gap)) * 6)
        for k in range(1, CALIB_STEPS + 1):
            n = [0, 0, 0]
            n[c] = k
            x0 = int((3 + (k - 1) * step_w) * 6)
            sim[y1:y1 + int(row_h * 6), x0:x0 + int(step_w * 6) - 2] = stack_color(n, p)
        n = [0, 0, 0]
        n[c] = full
        x0 = int((3 + CALIB_STEPS * step_w + 2) * 6)
        sim[y1:y1 + int(row_h * 6), x0:x0 + int((step_w * 2 - 2) * 6)] = stack_color(n, p)
    w, d, h = _bounds(meshes)
    return {"meshes": meshes, "width_mm": w, "depth_mm": d, "height_mm": h,
            "grams": [round(W * H * base / 1000 * PLA_DENSITY, 1), 0.5, 0.5, 0.5],
            "sim_png": _png(sim), "steps": CALIB_STEPS, "layer": p.layer}


def cmy_process(p: CmyParams) -> Dict[str, str]:
    return {"layer_height": f"{p.layer:g}", "initial_layer_print_height": f"{p.first_layer:g}",
            "sparse_infill_density": "100%"}
