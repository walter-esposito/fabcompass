"""Da foto o disegno a linee (2026-11-21): vettorizzazione per laser e CNC.

Un'immagine (foto di un disegno a matita, logo, scritta) diventa un SVG in
millimetri che le pagine guidate usano come un disegno qualsiasi.

Due modi:
- **contorno**: il bordo delle zone scure (forme piene da tagliare o
  riempire); riusa `laser.raster.mask_contours` (lati dei pixel -> punti
  medi -> semplificazione);
- **linea centrale**: una sola linea nel mezzo dei tratti (scritte a mano,
  schizzi: il laser o la fresa a V passano una volta sola invece di girare
  attorno al tratto). Assottigliamento Zhang-Suen in numpy, poi il
  "filo" viene seguito da un'estremita' o un incrocio all'altro.

Codice originale (idee: Potrace e "Center Line Trace" di LightBurn, solo
come riferimento; niente codice copiato). Solo numpy, scipy e Pillow.
"""

from __future__ import annotations

import base64
import io
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from scipy import ndimage

from .laser import raster as R

MAX_PX = 1400          # lato massimo dell'immagine lavorata
MODES = ("contorno", "centro")


class TraceError(ValueError):
    pass


def _decode(image_b64: str) -> Image.Image:
    raw = image_b64.split(",", 1)[1] if image_b64.startswith("data:") else image_b64
    try:
        data = base64.b64decode(raw, validate=False)
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as exc:  # immagine illeggibile
        raise TraceError("Immagine non leggibile: usa una foto JPG o PNG.") from exc
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        bg.alpha_composite(img.convert("RGBA"))
        img = bg
    return img.convert("L")


def otsu(gray: np.ndarray) -> int:
    hist = np.bincount(gray.ravel(), minlength=256).astype(float)
    p = hist / max(1.0, hist.sum())
    w = np.cumsum(p)
    mu = np.cumsum(p * np.arange(256))
    with np.errstate(divide="ignore", invalid="ignore"):
        var = (mu[-1] * w - mu) ** 2 / (w * (1 - w))
    var[~np.isfinite(var)] = -1
    return int(np.argmax(var))


SOURCES = ("auto", "logo", "carta")


def _edges(mask: np.ndarray) -> int:
    """Pixel di bordo: tanti = contorni sfrangiati e puntini."""
    return int((mask[1:, :] != mask[:-1, :]).sum() + (mask[:, 1:] != mask[:, :-1]).sum())


def make_mask(img: Image.Image, threshold: int = -1, invert: bool = False,
              min_area_px: int | None = None, source: str = "auto",
              detail: float = 0.5) -> Tuple[np.ndarray, int, str]:
    """Zone "inchiostro" (True) e quale lettura e' stata usata.

    - "carta": foto di un disegno a matita/penna su un foglio con luce non
      uniforme: si sottrae lo sfondo stimato con una sfocatura grande prima
      della soglia (i tratti sottili restano, le ombre spariscono);
    - "logo": forme piene (loghi, sagome, scritte stampate): soglia diretta
      sull'immagine. Con la sottrazione dello sfondo l'interno di una forma
      grande diventava "carta" e restavano solo bordi sfrangiati (logo
      fotografato, feedback 2026-11-23);
    - "auto": si provano tutte e due e si tiene quella con i bordi piu'
      puliti (molto meno pixel di bordo = niente frange e puntini).
    """
    if source not in SOURCES:
        raise TraceError(f"tipo di immagine sconosciuto: {source}")
    scale = min(1.0, MAX_PX / max(img.size))
    if scale < 1.0:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
    g = np.asarray(img, dtype=np.float64)
    bg = np.asarray(img.filter(ImageFilter.GaussianBlur(radius=max(8, max(img.size) // 25))), dtype=np.float64)
    flat = np.clip(255 - (bg - g), 0, 255)          # carta = 255, tratti scuri
    flat = np.asarray(Image.fromarray(flat.astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8)))
    plain = np.asarray(img.filter(ImageFilter.GaussianBlur(0.8)))
    if source == "auto":
        m_flat = flat < otsu(flat)
        m_plain = plain < otsu(plain)
        # la lettura diretta vince solo se e' nettamente piu' pulita: per i
        # disegni su carta resta la sottrazione dello sfondo (come prima)
        source = "logo" if _edges(m_plain) < 0.6 * _edges(m_flat) else "carta"
    src = plain if source == "logo" else flat
    t = otsu(src) if threshold < 0 else int(threshold)
    mask = src < t
    if invert:
        mask = ~mask
    if min_area_px is None:
        # puntini (grana della carta, polvere): sotto questa area si tolgono;
        # piu' dettaglio = si tengono anche le macchioline piu' piccole
        d = max(0.0, min(1.0, detail))
        min_area_px = max(12, int(mask.size * (0.00002 + 0.0002 * (1 - d))))
    # via i puntini isolati e i buchetti piccoli
    lab, n = ndimage.label(mask)
    if n:
        sizes = ndimage.sum(mask, lab, range(1, n + 1))
        keep = np.zeros(n + 1, bool)
        keep[1:] = sizes >= min_area_px
        mask = keep[lab]
    holes = ndimage.binary_fill_holes(mask) & ~mask
    lab, n = ndimage.label(holes)
    if n:
        sizes = ndimage.sum(holes, lab, range(1, n + 1))
        small = np.zeros(n + 1, bool)
        small[1:] = sizes < min_area_px
        mask = mask | small[lab]
    return mask, t, source


# ---------------------------------------------------------------- linea centrale

def thin(mask: np.ndarray) -> np.ndarray:
    """Assottigliamento Zhang-Suen (vettoriale): tratti larghi 1 pixel."""
    img = np.pad(mask.astype(np.uint8), 1)
    changed = True
    while changed:
        changed = False
        for step in (0, 1):
            P = img
            p2 = np.roll(P, 1, 0); p3 = np.roll(np.roll(P, 1, 0), -1, 1)
            p4 = np.roll(P, -1, 1); p5 = np.roll(np.roll(P, -1, 0), -1, 1)
            p6 = np.roll(P, -1, 0); p7 = np.roll(np.roll(P, -1, 0), 1, 1)
            p8 = np.roll(P, 1, 1); p9 = np.roll(np.roll(P, 1, 0), 1, 1)
            nb = [p2, p3, p4, p5, p6, p7, p8, p9]
            B = sum(nb)
            seq = nb + [p2]
            A = sum(((seq[i] == 0) & (seq[i + 1] == 1)).astype(np.uint8) for i in range(8))
            if step == 0:
                c1 = p2 * p4 * p6 == 0
                c2 = p4 * p6 * p8 == 0
            else:
                c1 = p2 * p4 * p8 == 0
                c2 = p2 * p6 * p8 == 0
            rm = (P == 1) & (B >= 2) & (B <= 6) & (A == 1) & c1 & c2
            if rm.any():
                img = img.copy()
                img[rm] = 0
                changed = True
    return img[1:-1, 1:-1].astype(bool)


_NB = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]


def skeleton_paths(sk: np.ndarray, min_len: int = 4) -> List[List[Tuple[int, int]]]:
    """Fili dello scheletro come liste di pixel (riga, colonna)."""
    pts = set(zip(*np.nonzero(sk)))

    def neigh(p):
        # vicini diagonali solo se non c'e' gia' un passaggio ortogonale:
        # nelle scalette ogni pixel sembrerebbe un incrocio
        r, c = p
        out = []
        for dr, dc in _NB:
            q = (r + dr, c + dc)
            if q not in pts:
                continue
            if dr and dc and ((r + dr, c) in pts or (r, c + dc) in pts):
                continue
            out.append(q)
        return out

    deg = {p: len(neigh(p)) for p in pts}
    nodes = {p for p, d in deg.items() if d != 2}
    used = set()                       # lati (a, b) gia' percorsi
    paths: List[List[Tuple[int, int]]] = []

    def walk(a, b):
        path = [a, b]
        used.add((a, b)); used.add((b, a))
        prev, cur = a, b
        while cur not in nodes:
            nxt = [q for q in neigh(cur) if q != prev and (cur, q) not in used]
            if not nxt:
                break
            q = nxt[0]
            used.add((cur, q)); used.add((q, cur))
            prev, cur = cur, q
            path.append(cur)
        return path

    for n in nodes:
        for q in neigh(n):
            if (n, q) not in used:
                paths.append(walk(n, q))
    # anelli chiusi senza estremita' (una "o")
    for p in pts:
        for q in neigh(p):
            if (p, q) not in used:
                path = walk(p, q)
                if path[-1] != p and p in neigh(path[-1]):
                    path.append(p)
                paths.append(path)
    # via i rametti corti attaccati a un incrocio (barbe dello scheletro)
    out = []
    for path in paths:
        ends_free = deg.get(path[0], 0) == 1 or deg.get(path[-1], 0) == 1
        if ends_free and len(path) < min_len and any(deg.get(e, 0) > 2 for e in (path[0], path[-1])):
            continue
        if len(path) >= 2:
            out.append(path)
    return out


# ---------------------------------------------------------------- SVG


def _svg(paths: List[List[Tuple[float, float]]], w: float, h: float, closed: bool) -> str:
    ds = []
    for p in paths:
        if len(p) < 2:
            continue
        d = "M" + " L".join(f"{x:.3f},{h - y:.3f}" for x, y in p)
        if closed:
            d += " Z"
        ds.append(f'<path d="{d}"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" '
            f'viewBox="0 0 {w:.3f} {h:.3f}"><g fill="none" stroke="#000" stroke-width="0.2">'
            + "".join(ds) + "</g></svg>")


def _preview(mask: np.ndarray, paths_px: List[np.ndarray], scale: float) -> str:
    """PNG: immagine schiarita + linee arancioni."""
    from PIL import ImageDraw
    h, w = mask.shape
    k = min(1.0, 700 / max(w, h))
    W, H = max(1, int(w * k)), max(1, int(h * k))
    base = Image.fromarray(np.where(mask, 210, 250).astype(np.uint8)).resize((W, H)).convert("RGB")
    d = ImageDraw.Draw(base)
    for p in paths_px:
        if len(p) >= 2:
            d.line([(float(c) * k, float(r) * k) for r, c in p], fill=(255, 106, 0), width=2)
    buf = io.BytesIO()
    base.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def trace(image_b64: str, mode: str = "contorno", width_mm: float = 100.0,
          threshold: int = -1, invert: bool = False, detail: float = 0.5,
          source: str = "auto") -> Dict[str, object]:
    """Immagine -> SVG in mm. detail 0..1: piu' alto = linee piu' fedeli
    (meno semplificate), piu' basso = linee piu' morbide."""
    if mode not in MODES:
        raise TraceError(f"modo sconosciuto: {mode}")
    if not 5 <= width_mm <= 2000:
        raise TraceError("Larghezza fuori misura: da 5 a 2000 mm.")
    img = _decode(image_b64)
    mask, t, used = make_mask(img, threshold, invert, source=source, detail=detail)
    if mask.sum() < 20:
        raise TraceError("Non trovo linee scure nell'immagine: prova a cambiare la soglia o a invertire.")
    # tutto il disegno occupa la larghezza scelta
    rows = np.nonzero(mask.any(axis=1))[0]
    cols = np.nonzero(mask.any(axis=0))[0]
    r0, r1, c0, c1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    mask = mask[r0:r1, c0:c1]
    h_px, w_px = mask.shape
    cell = width_mm / w_px
    height_mm = h_px * cell
    tol = cell * (0.4 + 1.6 * (1 - max(0.0, min(1.0, detail))))
    if mode == "contorno":
        loops = R.mask_contours(mask, cell, 0.0, height_mm, tol=tol)
        paths_mm = [list(p) for p in loops]
        closed = True
        # per l'anteprima, i contorni in pixel
        prev = [np.array([((height_mm - y) / cell, x / cell) for x, y in p]) for p in paths_mm]
    else:
        sk = thin(mask)
        px_paths = skeleton_paths(sk, min_len=max(3, int(1.0 / cell)))
        paths_mm = []
        prev = []
        for p in px_paths:
            a = np.array([(c + 0.5) * cell for _r, c in p])
            b = np.array([height_mm - (r + 0.5) * cell for r, _c in p])
            pts = R._rdp(np.stack([a, b], axis=1), tol)
            paths_mm.append([(float(x), float(y)) for x, y in pts])
            prev.append(np.array(p, dtype=float) + 0.5)
        closed = False
        paths_mm = _join(paths_mm, cell * 1.5)
    if not paths_mm:
        raise TraceError("Nessuna linea trovata: prova a cambiare la soglia.")
    length = sum(float(np.hypot(*np.diff(np.array(p), axis=0).T).sum()) for p in paths_mm if len(p) > 1)
    return {
        "svg": _svg(paths_mm, width_mm, height_mm, closed),
        "width_mm": round(width_mm, 2),
        "height_mm": round(height_mm, 2),
        "paths": len(paths_mm),
        "length_mm": round(length, 1),
        "threshold": t,
        "source": used,
        "preview_png": _preview(mask, prev, cell),
    }


def _join(paths: List[List[Tuple[float, float]]], gap: float) -> List[List[Tuple[float, float]]]:
    """Unisce i fili che si toccano in punta (meno accensioni e salti)."""
    paths = [p for p in paths if len(p) >= 2]
    if len(paths) > 300:      # disegni molto fitti: si lasciano come sono
        return paths
    merged = True
    while merged:
        merged = False
        for i in range(len(paths)):
            for j in range(i + 1, len(paths)):
                a, b = paths[i], paths[j]
                for fa, fb in ((a[-1], b[0]), (a[-1], b[-1]), (a[0], b[0]), (a[0], b[-1])):
                    if abs(fa[0] - fb[0]) <= gap and abs(fa[1] - fb[1]) <= gap:
                        if fa is a[-1] and fb is b[0]:
                            new = a + b[1:]
                        elif fa is a[-1]:
                            new = a + b[::-1][1:]
                        elif fb is b[0]:
                            new = a[::-1] + b[1:]
                        else:
                            new = b + a[1:]
                        paths[i] = new
                        del paths[j]
                        merged = True
                        break
                if merged:
                    break
            if merged:
                break
    return paths
