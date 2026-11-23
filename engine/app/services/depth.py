"""Profondità stimata da una sola foto (2026-11-23), per i rilievi.

Modello: Depth Anything V2 Small (licenza Apache-2.0; le versioni Base e
Large sono non commerciali e NON si usano), esportato in ONNX da
onnx-community su Hugging Face, versione int8 da 27 MB: stessa resa della
versione piena (correlazione 0,996 sulle prove) e ~2 s sul processore.
Si scarica UNA volta in ~/.orcaforge/models come i modelli del ritaglio;
la foto non esce mai dal PC.

Il modello dà la "vicinanza" relativa di ogni punto (1 = più vicino):
è quello che serve a un bassorilievo (il naso più in alto delle guance),
mentre la vecchia regola "chiaro in alto" scava le maglie scure e le
ombre anche quando sono in primo piano. Senza modello (offline) si torna
alla luminosità e lo si dice.
"""

from __future__ import annotations

from typing import List, Tuple

import numpy as np
from PIL import Image, ImageOps
from scipy.ndimage import gaussian_filter

from .fdm import cutout

MODEL = "depth_anything_v2_small_int8"
_REV = "4472b7362082ad9968fee890ca0f1e5aca36b93d"   # revisione fissata del repository
cutout.MODEL_URLS[MODEL] = ("https://huggingface.co/onnx-community/depth-anything-v2-small/"
                            f"resolve/{_REV}/onnx/model_int8.onnx")
cutout.MODEL_MB[MODEL] = 27
SIDE = 518            # lato lungo dell'immagine data al modello (multiplo di 14)
SOURCES = ("profondita", "luce")


def model_ready() -> bool:
    return cutout.model_ready(MODEL)


def estimate(img: Image.Image) -> np.ndarray:
    """Vicinanza 0..1 (1 = più vicino) alla risoluzione del modello."""
    sess = cutout._session(MODEL)
    im = img.convert("RGB")
    k = SIDE / max(im.size)
    w = max(14, int(round(im.width * k / 14)) * 14)
    h = max(14, int(round(im.height * k / 14)) * 14)
    x = np.asarray(im.resize((w, h), Image.BICUBIC), np.float32) / 255.0
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    d = np.squeeze(sess.run(None, {sess.get_inputs()[0].name: x})[0]).astype(np.float32)
    lo, hi = float(d.min()), float(d.max())
    return (d - lo) / max(1e-6, hi - lo)


def _resize(a: np.ndarray, w: int, h: int) -> np.ndarray:
    return np.asarray(Image.fromarray(a.astype(np.float32)).resize((w, h), Image.BICUBIC), np.float32)


def _stretch(a: np.ndarray, where: np.ndarray) -> np.ndarray:
    """Porta 0..1 i valori fra il 2° e il 98° percentile (dentro `where`)."""
    vals = a[where] if where.any() else a.ravel()
    lo, hi = np.percentile(vals, [2, 98])
    return np.clip((a - lo) / max(1e-6, float(hi - lo)), 0, 1)


def heights(img: Image.Image, w: int, h: int, source: str = "profondita", subject: bool = False,
            detail: float = 0.3, smooth: float = 1.0, light_high: bool = True
            ) -> Tuple[np.ndarray, str, List[str]]:
    """Foto -> altezze 0..1 (1 = in alto) su una griglia w x h.

    source "profondita": forme stimate dal modello, più un po' (detail) dei
    dettagli fini della foto (capelli, tessuti) che il modello ammorbidisce;
    "luce": chiaro in alto (o in basso con light_high=False).
    subject: solo il soggetto in rilievo, sfondo piatto a 0 (ritaglio U²-Net).
    Ritorna (altezze, come è stato fatto, note per l'utente)."""
    notes: List[str] = []
    rgb = img.convert("RGB")
    g = ImageOps.autocontrast(rgb.convert("L"), cutoff=1).resize((w, h), Image.LANCZOS)
    lum = np.asarray(g, np.float32) / 255.0
    how = source if source in SOURCES else "profondita"
    near = None
    if how == "profondita":
        try:
            near = _resize(estimate(rgb), w, h)
        except Exception:
            how = "luce"
            notes.append("Non ho potuto usare la stima della profondità (serve internet la prima volta "
                         "per scaricare il modello da 27 MB): ho usato la luminosità, chiaro in alto.")
    mask = np.ones((h, w), bool)
    if subject:
        try:
            prob = cutout._u2net(rgb, "u2netp")
        except Exception:
            prob = cutout._border_bg(rgb)
            notes.append("Ritaglio automatico non disponibile: ho stimato lo sfondo dai bordi della foto.")
        m = cutout._largest(np.asarray(Image.fromarray((prob * 255).astype(np.uint8)).resize(
            (w, h), Image.BILINEAR)) > 127)
        if m.mean() < 0.02:
            notes.append("Non trovo il soggetto: ho messo in rilievo tutta la foto.")
        else:
            mask = m
    if near is not None:
        out = _stretch(near, mask)
        if detail > 0:
            # dettagli fini = luminosità meno la sua versione sfocata
            sig = max(1.0, 0.02 * max(w, h))
            blur = gaussian_filter(lum, sig)
            out = np.clip(out + detail * 0.6 * (lum - blur), 0, 1)
    else:
        out = lum if light_high else 1.0 - lum
        out = _stretch(out, mask)
    if smooth > 0:
        out = gaussian_filter(out.astype(np.float32), smooth)
    if subject and not mask.all():
        # bordo del soggetto morbido (niente pareti verticali a gradino)
        soft = gaussian_filter(mask.astype(np.float32), max(1.0, 0.006 * max(w, h)))
        # il soggetto parte un po' sopra il fondo, così si stacca anche dove è "lontano"
        out = (0.2 + 0.8 * out) * np.clip(soft * 1.2, 0, 1)
    return np.clip(out, 0, 1).astype(np.float32), how, notes


def shaded_png(hgt: np.ndarray, relief_mm: float, cell: float, max_px: int = 900) -> bytes:
    """Anteprima: il rilievo illuminato di lato (come lo vedrai dal vero)."""
    import io
    z = hgt.astype(np.float64) * relief_mm * 2.5      # un po' esagerato: si legge meglio
    gy, gx = np.gradient(z, cell)
    # luce radente da in alto a sinistra
    lx, ly, lz = -0.65, 0.65, 0.4
    n = np.sqrt(gx * gx + gy * gy + 1)
    shade = (-gx * lx + gy * ly + lz) / (n * np.sqrt(lx * lx + ly * ly + lz * lz))
    v = np.clip(0.18 + 0.82 * shade, 0, 1)
    tone = np.stack([v * 236, v * 228, v * 214], -1).astype(np.uint8)
    im = Image.fromarray(tone, "RGB")
    k = max(im.size) / max_px
    if k > 1:
        im = im.resize((max(1, int(im.width / k)), max(1, int(im.height / k))), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()
