"""Ritaglio del soggetto da una foto (2026-11-20), per sagome e formine.

Tre strade, dalla più semplice:
1. PNG con trasparenza: si usa l'alfa (l'utente ha già ritagliato);
2. modello U²-Net (onnxruntime, licenza MIT; pesi U²-Net Apache-2.0
   pubblicati dal progetto rembg, MIT): `u2net_human_seg` per le persone,
   `u2netp` (4,6 MB) per tutto il resto. I file si scaricano UNA volta in
   ~/.orcaforge/models (la foto non esce mai dal PC: il modello gira qui);
3. ripiego senza modello: colore dello sfondo stimato dai bordi.
Sempre: si tiene il pezzo più grande (più quelli grandi almeno un decimo),
buchi piccoli chiusi, bordo ammorbidito.
"""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
from PIL import Image, ImageFilter, ImageOps

MODELS_DIR = Path(os.environ.get("ORCAFORGE_MODELS_DIR", Path.home() / ".orcaforge" / "models"))
MODEL_URLS = {
    "u2netp": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx",
    "u2net_human_seg": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx",
}
MODEL_MB = {"u2netp": 5, "u2net_human_seg": 168}
MAX_BYTES = 15 * 1024 * 1024
_SESSIONS: dict = {}


def load_image(data: bytes) -> Image.Image:
    if len(data) > MAX_BYTES:
        raise ValueError("Foto troppo grande (massimo 15 MB).")
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise ValueError("Non riesco a leggere l'immagine: usa un PNG o un JPEG.") from None
    im = ImageOps.exif_transpose(im)
    if max(im.size) > 2000:
        k = 2000 / max(im.size)
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
    return im


def has_alpha(im: Image.Image) -> bool:
    if im.mode not in ("RGBA", "LA", "PA") and not (im.mode == "P" and "transparency" in im.info):
        return False
    a = np.asarray(im.convert("RGBA"))[..., 3]
    return bool((a < 128).mean() > 0.02)


def rgb_on_white(im: Image.Image) -> Image.Image:
    rgba = im.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    bg.alpha_composite(rgba)
    return bg.convert("RGB")


def model_ready(name: str) -> bool:
    return (MODELS_DIR / f"{name}.onnx").exists()


def _download(name: str) -> Path:
    path = MODELS_DIR / f"{name}.onnx"
    if path.exists():
        return path
    import httpx
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    with httpx.stream("GET", MODEL_URLS[name], follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    tmp.replace(path)
    return path


def _session(name: str):
    if name not in _SESSIONS:
        import onnxruntime as ort
        _SESSIONS[name] = ort.InferenceSession(str(_download(name)),
                                               providers=["CPUExecutionProvider"])
    return _SESSIONS[name]


def _u2net(im: Image.Image, name: str) -> np.ndarray:
    """Probabilità di "soggetto" per pixel (0..1), stessa misura della foto."""
    sess = _session(name)
    x = np.asarray(im.convert("RGB").resize((320, 320), Image.LANCZOS), np.float32)
    x = x / max(1.0, float(x.max()))
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    out = sess.run(None, {sess.get_inputs()[0].name: x})[0][0, 0]
    out = (out - out.min()) / max(1e-6, float(out.max() - out.min()))
    m = Image.fromarray((out * 255).astype(np.uint8)).resize(im.size, Image.BILINEAR)
    return np.asarray(m, np.float32) / 255.0


def _border_bg(im: Image.Image) -> np.ndarray:
    """Ripiego: colore dello sfondo = mediana dei bordi; soggetto = ciò che
    se ne discosta."""
    a = np.asarray(im.convert("RGB"), np.float32)
    edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(edge, axis=0)
    d = np.sqrt(((a - bg) ** 2).sum(-1))
    return np.clip((d - 25) / 40, 0, 1)


def _largest(mask: np.ndarray) -> np.ndarray:
    from scipy.ndimage import binary_fill_holes, label
    lab, n = label(mask)
    if n == 0:
        return mask
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    keep = sizes >= max(sizes.max() * 0.1, 1)
    out = keep[lab]
    # buchi piccoli chiusi (riflessi, occhi), quelli grandi (fra braccio e
    # fianco) restano
    filled = binary_fill_holes(out)
    holes, nh = label(filled & ~out)
    if nh:
        hs = np.bincount(holes.ravel())
        hs[0] = 0
        small = hs < out.sum() * 0.01
        small[0] = False          # etichetta 0 = fuori dai buchi
        out = out | small[holes]
    return out


def looks_like_drawing(rgb: Image.Image) -> bool:
    """Disegno su fondo bianco: bordi chiari e uniformi, pochi grigi."""
    a = np.asarray(rgb.convert("L"), np.float32)
    edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    mid = ((a > 60) & (a < 195)).mean()
    return bool(np.median(edge) > 225 and edge.std() < 20 and mid < 0.15)


def ink_mask(data: bytes) -> np.ndarray:
    """Loghi e disegni per timbri: trasparenza se c'è, altrimenti il
    "nero" (più scuro della metà). I buchi restano (la "o" di un logo)."""
    im = load_image(data)
    if has_alpha(im):
        return np.asarray(im.convert("RGBA"))[..., 3] > 127
    return np.asarray(im.convert("L")) < 128


def subject_mask(data: bytes, kind: str = "persona") -> Tuple[np.ndarray, Image.Image, str]:
    """(maschera bool, immagine RGB su bianco, come è stata ottenuta).
    kind: "persona" | "oggetto" | "disegno" (nero su bianco) | "auto"
    (disegno se sembra un disegno, altrimenti oggetto)."""
    im = load_image(data)
    if has_alpha(im):
        a = np.asarray(im.convert("RGBA"))[..., 3] > 127
        return _largest(a), rgb_on_white(im), "trasparenza"
    rgb = im.convert("RGB")
    if kind == "auto":
        kind = "disegno" if looks_like_drawing(rgb) else "oggetto"
    if kind == "disegno":
        g = np.asarray(rgb.convert("L"), np.float32)
        from scipy.ndimage import binary_fill_holes
        return _largest(binary_fill_holes(g < 128)), rgb, "disegno"
    how = "modello"
    try:
        prob = _u2net(rgb, "u2net_human_seg" if kind == "persona" else "u2netp")
    except Exception:
        prob, how = _border_bg(rgb), "sfondo"
    m = Image.fromarray((prob * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.5))
    return _largest(np.asarray(m) > 127), rgb, how


def crop_to(mask: np.ndarray, rgb: Image.Image, pad: int = 2) -> Tuple[np.ndarray, Image.Image]:
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    if rows.size == 0:
        raise ValueError("Non trovo il soggetto nella foto: prova una foto con lo sfondo "
                         "più uniforme, o un PNG già ritagliato.")
    r0, r1 = max(0, rows[0] - pad), min(mask.shape[0], rows[-1] + 1 + pad)
    c0, c1 = max(0, cols[0] - pad), min(mask.shape[1], cols[-1] + 1 + pad)
    return mask[r0:r1, c0:c1], rgb.crop((c0, r0, c1, r1))


def palette(rgb: Image.Image, mask: np.ndarray, k: int, seed: int = 3) -> np.ndarray:
    """k colori rappresentativi (k-means) dei pixel del soggetto, dal più
    chiaro al più scuro."""
    return palette_of(np.asarray(rgb.convert("RGB"), np.float32)[mask], k, seed)


def palette_of(a: np.ndarray, k: int, seed: int = 3) -> np.ndarray:
    """k colori rappresentativi (k-means) di un elenco di colori RGB
    0..255 (N x 3), dal più chiaro al più scuro."""
    a = np.asarray(a, np.float32)
    if len(a) == 0:
        return np.full((k, 3), 255.0)
    rng = np.random.default_rng(seed)
    if len(a) > 20000:
        a = a[rng.choice(len(a), 20000, replace=False)]
    # partenza: quantili della luminosità (deterministica)
    lum = a @ np.array([0.299, 0.587, 0.114])
    order = np.argsort(lum)
    c = np.array([a[order[int((i + 0.5) / k * (len(a) - 1))]] for i in range(k)])
    for _ in range(20):
        d = ((a[:, None, :] - c[None]) ** 2).sum(-1)
        lab = d.argmin(1)
        for j in range(k):
            if (lab == j).any():
                c[j] = a[lab == j].mean(0)
    lum_c = c @ np.array([0.299, 0.587, 0.114])
    return c[np.argsort(-lum_c)]


def quantize(rgb: Image.Image, colors: np.ndarray) -> np.ndarray:
    """Indice del colore più vicino per pixel, con un filtro "moda" che
    toglie i puntini isolati (non stampabili)."""
    a = np.asarray(rgb.convert("RGB"), np.float32)
    d = ((a[:, :, None, :] - colors[None, None]) ** 2).sum(-1)
    lab = d.argmin(-1).astype(np.uint8)
    im = Image.fromarray(lab, "L").filter(ImageFilter.ModeFilter(5))
    return np.asarray(im)


def hex_colors(c: np.ndarray) -> list:
    return ["#%02x%02x%02x" % tuple(int(round(v)) for v in row) for row in c]


def parse_hex(colors) -> np.ndarray:
    return np.array([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in colors], np.float32)


def model_note(kind: str) -> Optional[str]:
    name = "u2net_human_seg" if kind == "persona" else "u2netp"
    if model_ready(name):
        return None
    return (f"La prima volta scarico il programma che ritaglia lo sfondo "
            f"({MODEL_MB[name]} MB): ci vuole qualche secondo in più.")
