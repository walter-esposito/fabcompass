"""Foto -> modelli stampabili FDM (2026-11-15).

Due modalita' (analisi completa in docs/photo_print.md):

- LITOFANIA: lastra di spessore variabile, si guarda in controluce. Dove
  la foto e' scura la lastra e' spessa (max_t), dove e' chiara e' sottile
  (min_t). Forme: piatta (in piedi con piede d'appoggio, o sdraiata),
  curva (arco) e cilindro (paralume). Un solo filamento, meglio bianco.
- FOTO A STRATI (scala di grigi, tecnica "alla HueForge"): rilievo
  sdraiato, piu' alto dove la foto e' chiara; il filamento CAMBIA a quote
  precise (dal piu' scuro al piu' chiaro): piu' strato chiaro c'e' sopra
  quello scuro, piu' il punto appare chiaro. I cambi sono scritti nel 3MF
  (Metadata/custom_gcode_per_layer.xml): verificato con la CLI di
  OrcaSlicer 2.4.2 (cambio testina T1/T2 esattamente alle quote scelte).

Geometria: griglia di punti sull'immagine (passo `cell`) -> "foglio"
chiuso con superficie in rilievo, superficie di fondo e pareti di bordo
(o chiuso ad anello per il cilindro), tutto vettoriale con numpy.
Orientamento delle facce verificato col volume con segno.

Immagini: PNG o JPEG via Pillow (licenza HPND), con rotazione EXIF e
trasparenza su bianco.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageOps

MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_POINTS = 250_000      # punti della griglia del modello per la stampa
PREVIEW_POINTS = 25_000   # anteprima 3D leggera nel browser
SIM_POINTS = 200_000      # immagine simulata (controluce / colori)
PLA_DENSITY = 1.24        # g/cm3, per la stima dei grammi
SHAPES = ("piatta", "curva", "cilindro")

Mesh = Tuple[np.ndarray, np.ndarray]   # (vertici Nx3 float, triangoli Mx3 int)


# ------------------------------------------------------------------ immagine

def load_image(data: bytes) -> Image.Image:
    """Foto PNG/JPEG -> immagine in scala di grigi (L), ruotata secondo
    l'EXIF, trasparenza su bianco. ValueError col motivo se il file non
    va bene."""
    if not data:
        raise ValueError("Nessuna immagine: carica una foto PNG o JPEG.")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Immagine troppo grande (massimo 15 MB): riducila e riprova.")
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as exc:  # file non immagine, troncato, troppo grande
        raise ValueError("File non riconosciuto: carica una foto PNG o JPEG.") from exc
    if im.format not in ("PNG", "JPEG", "MPO"):
        raise ValueError("Formato non supportato: carica una foto PNG o JPEG.")
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P", "PA"):
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        im = bg
    return im.convert("L")


def _grid(img: Image.Image, width_mm: float, cell: float, max_points: int,
          closed: bool = False) -> Tuple[np.ndarray, float, float]:
    """Luminosita' 0..1 (1 = bianco) campionata su una griglia di passo
    ~cell mm per un pezzo largo width_mm; il passo cresce se i punti
    superano max_points. Ritorna (L[ny, nx], passo, altezza in mm)."""
    w, h = img.size
    height_mm = width_mm * h / w
    cell = max(cell, math.sqrt(width_mm * height_mm / max_points))
    nx = max(2, int(round(width_mm / cell)) + (0 if closed else 1))
    ny = max(2, int(round(height_mm / cell)) + 1)
    cell = width_mm / (nx if closed else nx - 1)
    small = img.resize((nx, ny), Image.LANCZOS)
    lum = np.asarray(small, dtype=np.float32) / 255.0
    return lum, cell, (ny - 1) * cell


def _prepare(img: Image.Image, autocontrast: bool, negative: bool) -> Image.Image:
    if autocontrast:
        img = ImageOps.autocontrast(img, cutoff=1)
    if negative:
        img = ImageOps.invert(img)
    return img


# --------------------------------------------------------------------- mesh

def sheet_mesh(T: np.ndarray, cell: float,
               mapping: Callable[[np.ndarray, np.ndarray, np.ndarray], np.ndarray],
               closed: bool = False) -> Mesh:
    """Solido chiuso da una griglia di spessori T[ny, nx] (riga 0 = alto
    dell'immagine): superficie a spessore T, superficie a spessore 0 e
    pareti di bordo (closed: la colonna nx-1 si unisce alla 0, niente
    pareti laterali). mapping(u, v, d) -> punti (..., 3) in mm."""
    ny, nx = T.shape
    u = np.arange(nx, dtype=np.float64) * cell
    v = (ny - 1 - np.arange(ny, dtype=np.float64)) * cell
    U, V = np.meshgrid(u, v)
    outer = mapping(U, V, T.astype(np.float64)).reshape(-1, 3)
    inner = mapping(U, V, np.zeros_like(U)).reshape(-1, 3)
    verts = np.concatenate([outer, inner])
    n = ny * nx
    idx = np.arange(n).reshape(ny, nx)
    right = np.roll(idx, -1, axis=1) if closed else idx
    cols = slice(None) if closed else slice(0, nx - 1)
    a = idx[:-1, cols]
    b = (right[:-1, :] if closed else idx[:-1, 1:])
    c = idx[1:, cols]
    d = (right[1:, :] if closed else idx[1:, 1:])
    a, b, c, d = (x.ravel() for x in (a, b, c, d))
    tris = [np.stack([a, c, d], 1), np.stack([a, d, b], 1),          # sopra
            np.stack([a + n, d + n, c + n], 1), np.stack([a + n, b + n, d + n], 1)]
    # pareti: bordo alto (riga 0) e basso (riga ny-1)
    top0, top1 = idx[0, :-1], idx[0, 1:]
    bot0, bot1 = idx[-1, :-1], idx[-1, 1:]
    if closed:
        top0, top1 = idx[0, :], np.roll(idx[0, :], -1)
        bot0, bot1 = idx[-1, :], np.roll(idx[-1, :], -1)
    tris += [np.stack([top1 + n, top0 + n, top0], 1), np.stack([top1 + n, top0, top1], 1),
             np.stack([bot0 + n, bot1 + n, bot1], 1), np.stack([bot0 + n, bot1, bot0], 1)]
    if not closed:
        lp, lq = idx[:-1, 0], idx[1:, 0]          # bordo sinistro
        rp, rq = idx[:-1, -1], idx[1:, -1]        # bordo destro
        tris += [np.stack([lp + n, lq + n, lq], 1), np.stack([lp + n, lq, lp], 1),
                 np.stack([rq + n, rp + n, rp], 1), np.stack([rq + n, rp, rq], 1)]
    faces = np.concatenate(tris).astype(np.int64)
    if signed_volume((verts, faces)) < 0:
        faces = faces[:, ::-1].copy()
    return verts, faces


def box_mesh(x0, y0, z0, x1, y1, z1) -> Mesh:
    v = np.array([(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)], float)
    f = np.array([(0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4),
                  (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5)])
    return v, f


def signed_volume(mesh: Mesh) -> float:
    v, f = mesh
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def mesh_to_binary_stl(meshes: Sequence[Mesh]) -> bytes:
    """STL binario (leggero) per l'anteprima 3D nel browser."""
    vs = [v[f] for v, f in meshes]
    tri = np.concatenate(vs).astype(np.float32)          # (m, 3, 3)
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(nrm, axis=1, keepdims=True)
    nrm = np.where(ln > 0, nrm / np.where(ln > 0, ln, 1), 0).astype(np.float32)
    rec = np.zeros(len(tri), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = nrm, tri
    return b"FabCompass foto".ljust(80, b" ") + np.uint32(len(tri)).tobytes() + rec.tobytes()


def _bounds(meshes: Sequence[Mesh]) -> Tuple[float, float, float]:
    allv = np.concatenate([v for v, _ in meshes])
    ext = allv.max(axis=0) - allv.min(axis=0)
    return float(ext[0]), float(ext[1]), float(ext[2])


def _png(rgb: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- litofania

@dataclass
class LithoParams:
    shape: str = "piatta"       # piatta | curva | cilindro
    width: float = 100.0        # larghezza (cilindro: circonferenza) in mm
    min_t: float = 0.8          # spessore dove la foto e' bianca
    max_t: float = 3.0          # spessore dove la foto e' nera
    frame: float = 3.0          # cornice (mm) a spessore max_t, 0 = nessuna
    standing: bool = True       # solo piatta: in piedi (piu' dettaglio) o sdraiata
    arc: float = 120.0          # solo curva: ampiezza dell'arco in gradi
    negative: bool = False
    autocontrast: bool = True
    cell: float = 0.25          # passo della griglia (mm)


def _check_litho(p: LithoParams) -> None:
    if p.shape not in SHAPES:
        raise ValueError("Forma non valida: piatta, curva o cilindro.")
    if not 20 <= p.width <= 400:
        raise ValueError("Larghezza tra 20 e 400 mm.")
    if not 0.4 <= p.min_t < p.max_t <= 10:
        raise ValueError("Spessori: minimo almeno 0,4 mm e minore del massimo (al massimo 10 mm).")
    if not 0 <= p.frame <= 20:
        raise ValueError("Cornice tra 0 e 20 mm.")
    if p.shape == "curva" and not 30 <= p.arc <= 300:
        raise ValueError("Arco della curva tra 30 e 300 gradi.")


def _litho_thickness(img: Image.Image, p: LithoParams, max_points: int
                     ) -> Tuple[np.ndarray, float]:
    closed = p.shape == "cilindro"
    inner_w = p.width if closed else max(1.0, p.width - 2 * p.frame)
    img = _prepare(img, p.autocontrast, p.negative)
    lum, cell, _h = _grid(img, inner_w, p.cell, max_points, closed=closed)
    T = p.min_t + (1.0 - lum) * (p.max_t - p.min_t)
    fc = int(round(p.frame / cell)) if p.frame > 0 else 0
    if fc:
        pad = ((fc, fc), (0, 0)) if closed else ((fc, fc), (fc, fc))
        T = np.pad(T, pad, constant_values=p.max_t)
    return T, cell


def _litho_meshes(T: np.ndarray, cell: float, p: LithoParams) -> List[Mesh]:
    ny, nx = T.shape
    W = (nx if p.shape == "cilindro" else nx - 1) * cell
    if p.shape == "cilindro":
        R = W / (2 * math.pi)

        def mp(U, V, D):
            th = 2 * math.pi * U / W
            return np.stack([(R + D) * np.sin(th), -(R + D) * np.cos(th), V], -1)
        return [sheet_mesh(T, cell, mp, closed=True)]
    if p.shape == "curva":
        A = math.radians(p.arc)
        R = W / A

        def mp(U, V, D):
            th = U / R - A / 2
            return np.stack([(R + D) * np.sin(th), R - (R + D) * np.cos(th), V], -1)
        return [sheet_mesh(T, cell, mp)]
    if not p.standing:
        return [sheet_mesh(T, cell, lambda U, V, D: np.stack([U - W / 2, V, D], -1))]
    # in piedi: faccia in rilievo verso -Y (davanti), piede d'appoggio
    sheet = sheet_mesh(T, cell, lambda U, V, D: np.stack([U - W / 2, -D, V], -1))
    foot_h = min(2.0, max(p.frame, 1.0))
    foot = box_mesh(-W / 2, -p.max_t / 2 - 8, 0, W / 2, -p.max_t / 2 + 8, foot_h)
    return [sheet, foot]


def _litho_light(T: np.ndarray, p: LithoParams) -> np.ndarray:
    """Simulazione in controluce (luce calda): trasmissione ~ exp(-k t)."""
    k = 1.3
    tr = (np.exp(-k * T) - math.exp(-k * p.max_t)) / (math.exp(-k * p.min_t) - math.exp(-k * p.max_t))
    tr = np.clip(tr, 0, 1)[..., None]
    warm = np.array([255, 236, 200], float)
    return 20 + tr * (warm - 20)


def build_lithophane(data: bytes, p: LithoParams, preview: bool = False) -> dict:
    """Litofania dalla foto: meshes (full o anteprima) + misure + PNG
    simulato in controluce + grammi stimati."""
    _check_litho(p)
    img = load_image(data)
    T, cell = _litho_thickness(img, p, PREVIEW_POINTS if preview else MAX_POINTS)
    meshes = _litho_meshes(T, cell, p)
    w, d, h = _bounds(meshes)
    vol = sum(abs(signed_volume(m)) for m in meshes)
    return {"meshes": meshes, "width_mm": w, "depth_mm": d, "height_mm": h,
            "grams": round(vol / 1000.0 * PLA_DENSITY, 1),
            "light_png": _png(_litho_light(_litho_thickness(img, p, SIM_POINTS)[0], p))}


def litho_process() -> Dict[str, str]:
    """Impostazioni di stampa consigliate per le litofanie."""
    return {"layer_height": "0.12", "sparse_infill_density": "100%",
            "wall_loops": "3"}


# ----------------------------------------------------- foto a strati (grigi)

@dataclass
class LayeredParams:
    width: float = 100.0
    base: float = 0.6           # primo colore (il piu' scuro) pieno
    height: float = 2.4         # altezza massima (dove la foto e' bianca)
    colors: Sequence[str] = ("#111111", "#ffffff")   # dal piu' scuro al piu' chiaro
    layer: float = 0.12
    first_layer: float = 0.2
    td: float = 1.5             # spessore che copre il colore sotto (stima)
    negative: bool = False
    autocontrast: bool = True
    cell: float = 0.3


def _check_layered(p: LayeredParams) -> None:
    if not 20 <= p.width <= 300:
        raise ValueError("Larghezza tra 20 e 300 mm.")
    if not 2 <= len(p.colors) <= 4:
        raise ValueError("Servono da 2 a 4 colori (dal più scuro al più chiaro).")
    for c in p.colors:
        _rgb(c)
    if not p.first_layer <= p.base < p.height <= 10:
        raise ValueError("Misure: base almeno uno strato e minore dell'altezza (al massimo 10 mm).")
    if not 0.04 <= p.layer <= 0.3:
        raise ValueError("Altezza strato tra 0,04 e 0,3 mm.")


def _rgb(c: str) -> np.ndarray:
    s = c.lstrip("#") if isinstance(c, str) else ""
    if len(s) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in s):
        raise ValueError(f"Colore non valido: {c!r} (serve #rrggbb).")
    return np.array([int(s[i:i + 2], 16) for i in (0, 2, 4)], float)


def layer_tops(p: LayeredParams, upto: float) -> np.ndarray:
    n = int(math.ceil((upto - p.first_layer) / p.layer + 1e-9)) + 1
    return p.first_layer + np.arange(max(n, 1)) * p.layer


def _snap(z: float, p: LayeredParams) -> float:
    """Quota allineata alla cima di uno strato (>= z)."""
    k = max(0, math.ceil((z - p.first_layer) / p.layer - 1e-9))
    return round(p.first_layer + k * p.layer, 4)


def color_bands(p: LayeredParams) -> List[float]:
    """Quote (allineate agli strati) dove FINISCE ogni colore tranne
    l'ultimo: il colore k occupa (z[k-1], z[k]]."""
    k = len(p.colors)
    z = [_snap(p.base, p)]
    for i in range(1, k - 1):
        z.append(_snap(p.base + i * (p.height - p.base) / (k - 1), p))
    return z


def layer_changes(p: LayeredParams) -> List[Tuple[float, int]]:
    """Cambi filamento per il 3MF: (top_z del primo strato del nuovo
    colore, filamento 1-based). OrcaSlicer stampa col nuovo filamento lo
    strato la cui cima e' top_z (verificato con slice reale)."""
    return [(round(zb + p.layer, 4), i + 2) for i, zb in enumerate(color_bands(p))]


def _layered_heights(img: Image.Image, p: LayeredParams, max_points: int
                     ) -> Tuple[np.ndarray, float]:
    img = _prepare(img, p.autocontrast, p.negative)
    lum, cell, _h = _grid(img, p.width, p.cell, max_points)
    top = _snap(p.height, p)
    return p.base + lum * (top - p.base), cell


def _layered_sim(H: np.ndarray, p: LayeredParams) -> np.ndarray:
    """Simulazione approssimata di come apparira': ogni colore copre
    quello sotto in proporzione al suo spessore (td = spessore coprente)."""
    cols = [_rgb(c) for c in p.colors]
    z = [0.0] + color_bands(p) + [float("inf")]
    out = np.broadcast_to(cols[0], H.shape + (3,)).astype(float)
    for k in range(1, len(cols)):
        t = np.clip(H - z[k], 0, z[k + 1] - z[k])
        a = np.clip(t / p.td, 0, 1)[..., None]
        out = out * (1 - a) + cols[k] * a
    return out


def build_layered(data: bytes, p: LayeredParams, preview: bool = False) -> dict:
    _check_layered(p)
    img = load_image(data)
    H, cell = _layered_heights(img, p, PREVIEW_POINTS if preview else MAX_POINTS)
    ny, nx = H.shape
    W = (nx - 1) * cell
    mesh = sheet_mesh(H, cell, lambda U, V, D: np.stack([U - W / 2, V, D], -1))
    w, d, h = _bounds([mesh])
    # grammi per colore (volume delle fasce)
    z = [0.0] + color_bands(p) + [float("inf")]
    area = cell * cell
    grams = []
    for k in range(len(p.colors)):
        vol = float(np.clip(H - z[k], 0, z[k + 1] - z[k]).sum() * area)
        grams.append(round(vol / 1000.0 * PLA_DENSITY, 1))
    return {"meshes": [mesh], "width_mm": w, "depth_mm": d, "height_mm": h,
            "grams": grams, "changes": layer_changes(p),
            "bands": color_bands(p),
            "sim_png": _png(_layered_sim(_layered_heights(img, p, SIM_POINTS)[0], p))}


def layered_process(p: LayeredParams) -> Dict[str, str]:
    return {"layer_height": f"{p.layer:g}",
            "initial_layer_print_height": f"{p.first_layer:g}",
            "sparse_infill_density": "100%"}


# ----------------------------------------------------- bobine consigliate

def _lum(rgb: np.ndarray) -> float:
    c = rgb / 255.0
    c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return float(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])


def _chroma(rgb: np.ndarray) -> float:
    return float((rgb.max() - rgb.min()) / 255.0)


def _usable(spools: List[dict]) -> List[dict]:
    out = []
    for s in spools:
        if s.get("archived"):
            continue
        try:
            rgb = _rgb(s.get("color") or "")
        except ValueError:
            continue
        out.append({**s, "_rgb": rgb, "_lum": _lum(rgb), "_chroma": _chroma(rgb)})
    return out


def _public(s: dict, need_g: Optional[float]) -> dict:
    rem = s.get("remaining_g")
    return {"id": s.get("id"), "name": s.get("name"), "material": s.get("material"),
            "vendor": s.get("vendor"), "color": s.get("color"), "remaining_g": rem,
            "location": s.get("location"), "td": s.get("td"),
            "enough": None if (rem is None or need_g is None) else rem >= need_g}


def suggest_litho(spools: List[dict], need_g: Optional[float] = None) -> List[dict]:
    """Bobine per la litofania: la piu' vicina al bianco (chiara e neutra),
    preferendo il PLA e quelle che bastano."""
    cand = _usable(spools)
    cand.sort(key=lambda s: (
        "PLA" not in str(s.get("material") or "").upper(),
        need_g is not None and (s.get("remaining_g") or 0) < need_g,
        -(s["_lum"] - 0.6 * s["_chroma"])))
    return [_public(s, need_g) for s in cand[:3]]


def suggest_layered(spools: List[dict], k: int,
                    need_g: Optional[Sequence[float]] = None) -> List[dict]:
    """k bobine per la foto a strati, dalla piu' scura alla piu' chiara:
    la piu' scura e la piu' chiara disponibili e, in mezzo, quelle con
    luminosita' piu' vicina a valori equidistanti; grigi neutri preferiti.
    Stesso materiale (quello della bobina piu' scura) quando possibile."""
    cand = [s for s in _usable(spools) if s["_chroma"] < 0.35] or _usable(spools)
    if len(cand) < k:
        return []
    dark = min(cand, key=lambda s: s["_lum"])
    mat = str(dark.get("material") or "").upper()
    same = [s for s in cand if str(s.get("material") or "").upper() == mat]
    pool = same if len(same) >= k else cand
    light = max(pool, key=lambda s: s["_lum"])
    chosen = [min(pool, key=lambda s: s["_lum"]), light]
    lo, hi = chosen[0]["_lum"], light["_lum"]
    for i in range(1, k - 1):
        target = lo + (hi - lo) * i / (k - 1)
        rest = [s for s in pool if all(s is not c for c in chosen)]
        if not rest:
            return []
        chosen.insert(-1, min(rest, key=lambda s: abs(s["_lum"] - target) + 0.3 * s["_chroma"]))
    chosen.sort(key=lambda s: s["_lum"])
    return [_public(s, None if need_g is None else need_g[i]) for i, s in enumerate(chosen)]


# ------------------------------------------------- litofania a colori (CMY+W)
#
# Tecnica CMY + bianco (2026-11-15): stampata sdraiata. Sul piatto una
# zona di strati sottili dove ciano, magenta e giallo fanno da FILTRI
# (ognuno nella sua fascia di `layers` strati: per pixel, quanti strati
# del colore servono), sopra la litofania bianca che da' luci e ombre.
# Separazione: K = 1 - max(R, G, B) va nella litofania (spessore), i
# canali C/M/Y "puliti" (senza la parte grigia) nei filtri.
# Parti del 3MF: 1 = bianco (lastra piena dalla base alla cima),
# 2/3/4 = ciano/magenta/giallo come solidi a voxel DENTRO la lastra: le
# parti sovrapposte le risolve OrcaSlicer (vince la parte successiva,
# verificato con le scritte a filo). Servono 4 filamenti: stampante
# multicolore (i cambi sono a ogni strato della zona colore).

CMYW_DEFAULT = ("#FFFFFF", "#00AEEF", "#EC008C", "#FFF200")   # bianco, C, M, Y


def load_image_rgb(data: bytes) -> Image.Image:
    """Come load_image ma a colori (RGB)."""
    load_image(data)          # stessi controlli di formato/dimensione
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    if im.mode in ("RGBA", "LA", "P", "PA"):
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        im = bg
    return im.convert("RGB")


@dataclass
class ColorLithoParams:
    width: float = 100.0
    min_t: float = 0.6          # litofania bianca: spessore dove e' chiaro
    max_t: float = 2.6          # ... dove e' scuro
    layers: int = 5             # strati per ogni colore (C, M, Y)
    layer: float = 0.1          # altezza strato della zona colore
    first_layer: float = 0.2
    color_cell: float = 0.4     # pixel dei filtri colore (mm, ~ugello)
    cell: float = 0.25          # pixel della litofania bianca
    frame: float = 3.0
    colors: Sequence[str] = CMYW_DEFAULT
    autocontrast: bool = True


def _check_color_litho(p: ColorLithoParams) -> None:
    if not 20 <= p.width <= 250:
        raise ValueError("Larghezza tra 20 e 250 mm.")
    if not 0.4 <= p.min_t < p.max_t <= 8:
        raise ValueError("Spessori: minimo almeno 0,4 mm e minore del massimo (al massimo 8 mm).")
    if not 2 <= p.layers <= 10:
        raise ValueError("Strati per colore tra 2 e 10.")
    if len(p.colors) != 4:
        raise ValueError("Servono 4 colori: bianco, ciano, magenta, giallo.")
    for c in p.colors:
        _rgb(c)
    if not 0 <= p.frame <= 20:
        raise ValueError("Cornice tra 0 e 20 mm.")


def _zone_levels(p: ColorLithoParams) -> np.ndarray:
    """Quote degli strati della zona colore: 0, primo strato, poi +layer."""
    n = 3 * p.layers
    return np.concatenate([[0.0], p.first_layer + np.arange(n) * p.layer])


def _cmy(rgb: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """RGB 0..1 (ny, nx, 3) -> (K, CMY puliti 0..1 (ny, nx, 3))."""
    k = 1.0 - rgb.max(axis=-1)
    den = np.maximum(1.0 - k, 1e-6)[..., None]
    cmy = np.clip((1.0 - rgb - k[..., None]) / den, 0, 1)
    return k, cmy


def _color_grids(img: Image.Image, p: ColorLithoParams, preview: bool):
    """(K litofania sulla griglia fine, passo, CMY sulla griglia colore,
    passo x, passo y della griglia colore)."""
    inner_w = max(1.0, p.width - 2 * p.frame)
    if p.autocontrast:
        img = ImageOps.autocontrast(img, cutoff=1)
    w, h = img.size
    inner_h = inner_w * h / w
    lim = PREVIEW_POINTS if preview else MAX_POINTS
    cell = max(p.cell, math.sqrt(inner_w * inner_h / lim))
    nx, ny = int(round(inner_w / cell)) + 1, int(round(inner_h / cell)) + 1
    cell = inner_w / (nx - 1)
    rgb_f = np.asarray(img.resize((nx, ny), Image.LANCZOS), np.float32) / 255.0
    k, _ = _cmy(rgb_f)
    ccell = max(p.color_cell, math.sqrt(inner_w * inner_h / (lim / 2)))
    cnx, cny = max(2, int(round(inner_w / ccell))), max(2, int(round(inner_h / ccell)))
    rgb_c = np.asarray(img.resize((cnx, cny), Image.BOX), np.float32) / 255.0
    _k, cmy = _cmy(rgb_c)
    return k, cell, cmy, inner_w / cnx, inner_h / cny


def voxel_mesh(occ: np.ndarray, xs: np.ndarray, ys: np.ndarray, zs: np.ndarray) -> Mesh:
    """Superficie chiusa dell'unione dei voxel occupati occ[nz, ny, nx]:
    quadrati solo dove il vicino e' vuoto, vertici sui nodi della griglia
    (condivisi -> niente buchi). xs/ys/zs: quote dei nodi (nx+1, ny+1,
    nz+1). Orientamento delle facce sistemato col volume con segno."""
    nz, ny, nx = occ.shape
    pad = np.pad(occ, 1)

    def node(k, j, i):
        return (k * (ny + 1) + j) * (nx + 1) + i

    K, J, I = np.nonzero(occ)
    faces_by_dir = {
        (0, 0, -1): lambda k, j, i: [node(k, j, i), node(k, j + 1, i), node(k + 1, j + 1, i), node(k + 1, j, i)],
        (0, 0, 1): lambda k, j, i: [node(k, j, i + 1), node(k + 1, j, i + 1), node(k + 1, j + 1, i + 1), node(k, j + 1, i + 1)],
        (0, -1, 0): lambda k, j, i: [node(k, j, i), node(k + 1, j, i), node(k + 1, j, i + 1), node(k, j, i + 1)],
        (0, 1, 0): lambda k, j, i: [node(k, j + 1, i), node(k, j + 1, i + 1), node(k + 1, j + 1, i + 1), node(k + 1, j + 1, i)],
        (-1, 0, 0): lambda k, j, i: [node(k, j, i), node(k, j, i + 1), node(k, j + 1, i + 1), node(k, j + 1, i)],
        (1, 0, 0): lambda k, j, i: [node(k + 1, j, i), node(k + 1, j + 1, i), node(k + 1, j + 1, i + 1), node(k + 1, j, i + 1)],
    }
    quads = []
    for (dk, dj, di), f in faces_by_dir.items():
        empty = ~pad[K + 1 + dk, J + 1 + dj, I + 1 + di]
        k, j, i = K[empty], J[empty], I[empty]
        if k.size:
            quads.append(np.stack(f(k, j, i), axis=1))
    if not quads:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    q = np.concatenate(quads)
    tris = np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]])
    used, inv = np.unique(tris, return_inverse=True)
    kk, rem = np.divmod(used, (ny + 1) * (nx + 1))
    jj, ii = np.divmod(rem, nx + 1)
    verts = np.stack([xs[ii], ys[jj], zs[kk]], axis=1).astype(np.float64)
    faces = inv.reshape(-1, 3).astype(np.int64)
    if signed_volume((verts, faces)) < 0:
        faces = faces[:, ::-1].copy()
    return verts, faces


def build_color_litho(data: bytes, p: ColorLithoParams, preview: bool = False) -> dict:
    _check_color_litho(p)
    img = load_image_rgb(data)
    k, cell, cmy, cw, ch = _color_grids(img, p, preview)
    zl = _zone_levels(p)
    zone_h = float(zl[-1])
    # litofania bianca: lastra piena da 0 a zona colore + spessore
    T = zone_h + p.min_t + k * (p.max_t - p.min_t)
    fc = int(round(p.frame / cell)) if p.frame > 0 else 0
    if fc:
        T = np.pad(T, fc, constant_values=zone_h + p.max_t)
    ny, nx = T.shape
    W, H = (nx - 1) * cell, (ny - 1) * cell
    white = sheet_mesh(T, cell, lambda U, V, D: np.stack([U - W / 2, V - H / 2, D], -1))
    # filtri: colore c nella sua fascia, n strati = round(cmy * layers)
    cny, cnx = cmy.shape[:2]
    inner_w, inner_h = cnx * cw, cny * ch
    xs = -inner_w / 2 + np.arange(cnx + 1) * cw
    ys = inner_h / 2 - np.arange(cny + 1) * ch
    n = np.rint(cmy * p.layers).astype(int)              # (cny, cnx, 3)
    meshes = [white]
    for c in range(3):
        occ = np.zeros((3 * p.layers, cny, cnx), bool)
        for li in range(p.layers):
            occ[c * p.layers + li] = n[..., c] > li
        meshes.append(voxel_mesh(occ, xs, ys, zl))
    w, d, h = _bounds([m for m in meshes if len(m[1])])
    vol_w = abs(signed_volume(white))
    vc = [float(n[..., c].sum() * cw * ch * p.layer) for c in range(3)]
    grams = [round((vol_w - sum(vc)) / 1000 * PLA_DENSITY, 1)] + \
        [round(v / 1000 * PLA_DENSITY, 1) for v in vc]
    return {"meshes": meshes, "width_mm": w, "depth_mm": d, "height_mm": h,
            "grams": grams, "sim_png": _png(_color_sim(img, p))}


def _color_sim(img: Image.Image, p: ColorLithoParams) -> np.ndarray:
    """Simulazione in controluce: litofania bianca (luminosita') per i
    filtri dei colori scelti, ognuno pesato dal suo spessore."""
    w, h = img.size
    s = min(1.0, math.sqrt(SIM_POINTS / (w * h)))
    im = img.resize((max(2, int(w * s)), max(2, int(h * s))), Image.LANCZOS)
    if p.autocontrast:
        im = ImageOps.autocontrast(im, cutoff=1)
    k, cmy = _cmy(np.asarray(im, np.float32) / 255.0)
    t = p.min_t + k * (p.max_t - p.min_t)
    kk = 1.3
    tr = (np.exp(-kk * t) - math.exp(-kk * p.max_t)) / (math.exp(-kk * p.min_t) - math.exp(-kk * p.max_t))
    light = np.array([255, 244, 225], float) * np.clip(tr, 0, 1)[..., None]
    for c in range(3):
        col = _rgb(p.colors[c + 1]) / 255.0
        a = (np.rint(cmy[..., c] * p.layers) / p.layers)[..., None]
        light = light * ((1 - a) + a * col)
    return light


def color_litho_process(p: ColorLithoParams) -> Dict[str, str]:
    return {"layer_height": f"{p.layer:g}",
            "initial_layer_print_height": f"{p.first_layer:g}",
            "sparse_infill_density": "100%"}


def suggest_cmyw(spools: List[dict], need_g: Optional[Sequence[float]] = None) -> List[dict]:
    """Bobine piu' vicine a bianco, ciano, magenta, giallo (distinte);
    [] se una delle quattro manca (nessuna abbastanza vicina)."""
    cand = _usable(spools)
    out: List[dict] = []
    used: set = set()
    for i, target in enumerate(CMYW_DEFAULT):
        tr = _rgb(target)
        rest = [s for s in cand if id(s) not in used]
        if not rest:
            return []
        best = min(rest, key=lambda s: float(np.linalg.norm(s["_rgb"] - tr)))
        if float(np.linalg.norm(best["_rgb"] - tr)) > 160:
            return []
        used.add(id(best))
        out.append(_public(best, None if need_g is None else need_g[i]))
    return out
