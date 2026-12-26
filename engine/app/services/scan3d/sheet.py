"""Il foglio per «Copia un oggetto».

Un disegno irregolare che non si ripete mai: nei fotogrammi si riconosce ogni
suo punto, e siccome si sa dove sta sul foglio (in mm) la scansione prende la
misura vera, il piano d'appoggio e il verso l'alto. Niente marcatori da
decodificare: si usano gli stessi punti (SIFT) che servono alla ricostruzione.

Il disegno è deterministico (random.Random con seme fisso): il motore lo
ridisegna identico quando deve riconoscerlo. NON cambiare forme, seme o
misure: i fogli già stampati non si riconoscerebbero più (nuovo VERSION).
"""

from __future__ import annotations

import functools
import io
import math
import random

from PIL import Image, ImageDraw, ImageFont

VERSION = 1
SIZES = {"a4": (210.0, 297.0), "a3": (297.0, 420.0)}
MARGIN = 12.0          # bordo bianco: ci sta qualsiasi stampante
FOOT = 16.0            # striscia in basso con la riga da 100 mm
RULER = 100.0
REF_PX_MM = 5.0        # risoluzione del disegno usato per riconoscerlo


def area(size: str):
    """Rettangolo del disegno in mm (x0, y0, x1, y1), y verso il basso."""
    w, h = SIZES[size]
    return MARGIN, MARGIN, w - MARGIN, h - MARGIN - FOOT


def _shapes(size: str):
    x0, y0, x1, y1 = area(size)
    rnd = random.Random(20261226 + (0 if size == "a4" else 1))
    r = rnd.random
    # dalle macchie grandi (si vedono da lontano) ai dettagli (da vicino)
    for count, lo, hi in ((60, 9, 17), (380, 3.5, 7), (1700, 1.2, 2.8)):
        k = (x1 - x0) * (y1 - y0) / (186.0 * 257.0)
        for _ in range(int(count * k)):
            cx, cy = x0 + r() * (x1 - x0), y0 + r() * (y1 - y0)
            rad, n = lo + r() * (hi - lo), 3 + int(r() * 5)
            a0, tone = r() * math.tau, r()
            pts = []
            for i in range(n):
                a = a0 + math.tau * (i + 0.7 * r()) / n
                q = rad * (0.55 + 0.45 * r())
                pts.append((min(max(cx + q * math.cos(a), x0), x1), min(max(cy + q * math.sin(a), y0), y1)))
            yield pts, 255 if tone < 0.42 else (20 if tone < 0.75 else 120)


@functools.lru_cache(maxsize=4)
def pattern(size: str = "a4", px_mm: float = REF_PX_MM) -> Image.Image:
    """Il disegno a grigi su tutto il foglio (senza scritte)."""
    w, h = SIZES[size]
    ss = 2
    im = Image.new("L", (round(w * px_mm * ss), round(h * px_mm * ss)), 255)
    d = ImageDraw.Draw(im)
    for pts, g in _shapes(size):
        d.polygon([(x * px_mm * ss, y * px_mm * ss) for x, y in pts], fill=g)
    return im.resize((round(w * px_mm), round(h * px_mm)), Image.LANCZOS)


TEXT = {
    "it": ("Copia un oggetto · FabCompass", "Stampa al 100% (dimensioni reali). Questa riga deve misurare 100 mm.",
           "Appoggia qui l'oggetto, al centro. Il disegno deve vedersi tutto intorno."),
    "en": ("Copy an object · FabCompass", "Print at 100% (actual size). This line must measure 100 mm.",
           "Put the object here, in the middle. The pattern must be visible all around it."),
}


def pdf(size: str = "a4", lang: str = "it") -> bytes:
    return _page(size, lang, "PDF")


def image(size: str = "a4", lang: str = "it") -> bytes:
    """Lo stesso foglio come immagine, da salvare nella galleria del telefono."""
    return _page(size, lang, "PNG")


def _page(size: str, lang: str, kind: str) -> bytes:
    dpi = 300
    k = dpi / 25.4
    w, h = SIZES[size]
    im = pattern(size, k).convert("L")
    d = ImageDraw.Draw(im)
    f1, f2 = _font(int(4.2 * k)), _font(int(3.0 * k))
    title, ruler, hint = TEXT.get(lang, TEXT["it"])
    y = h - MARGIN - FOOT + 5
    d.text((MARGIN * k, (y - 3.5) * k), title, font=f1, fill=0)
    d.text((MARGIN * k, (y + 2.2) * k), hint, font=f2, fill=60)
    y += 10.5
    d.line([(MARGIN * k, y * k), ((MARGIN + RULER) * k, y * k)], fill=0, width=int(0.4 * k))
    for i in range(0, 11):
        t = 2.6 if i in (0, 5, 10) else 1.4
        x = (MARGIN + i * 10) * k
        d.line([(x, (y - t) * k), (x, (y + t) * k)], fill=0, width=int(0.3 * k))
    d.text(((MARGIN + RULER + 4) * k, (y - 1.7) * k), ruler, font=_font(int(2.4 * k)), fill=0)
    out = io.BytesIO()
    if kind == "PDF":
        im.save(out, "PDF", resolution=dpi, title=title)
    else:
        im.save(out, "PNG", dpi=(dpi, dpi))
    return out.getvalue()


def _font(px: int):
    return ImageFont.load_default(px)      # carattere incluso in Pillow
