"""Font per le scritte di Biglietto e Portachiavi (2026-11-15).

"classico" e' il font a puntini 5x7 di sempre (card_font: solo
maiuscole); gli altri sono font TrueType liberi (SIL Open Font License,
file e licenze in fonts/, da Google Fonts) resi con Pillow:

- il testo si disegna su una griglia di CELL mm per pixel e diventa una
  lista di rettangoli (corse orizzontali unite in verticale), gli stessi
  che il font classico produce per i suoi puntini: layout, rilievo, a filo,
  2 colori e anteprima piatta restano identici;
- la riga occupa la stessa altezza del font classico (7/5 della
  dimensione): la scala fa stare dentro la riga anche accenti e
  discendenti (riferimento "Hdbgjpqyè"), la larghezza e' quella
  dell'inchiostro (bordi vuoti tolti).
"""

from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_DIR = Path(__file__).parent / "fonts"
CELL = 0.1          # mm per pixel della griglia del testo
_REF = "Hdbgjpqyè"   # estremi verticali (maiuscole accentate escluse: tagliate)

# id -> (nome per l'interfaccia, file TTF; None = font a puntini 5x7)
FACES: Dict[str, Tuple[str, str | None]] = {
    "classico": ("Classico (a puntini)", None),
    "arrotondato": ("Arrotondato", "LilitaOne-Regular.ttf"),
    "pieno": ("Pieno", "ArchivoBlack-Regular.ttf"),
    "alto": ("Alto e stretto", "BebasNeue-Regular.ttf"),
    "corsivo": ("Corsivo", "Pacifico-Regular.ttf"),
    "militare": ("Militare", "BlackOpsOne-Regular.ttf"),
    # vecchio West (2026-11-25, manifesti «Ricercato»): caratteri da tipografia in legno
    "west": ("Vecchio West", "Rye-Regular.ttf"),
    "legno": ("Caratteri di legno", "HoltwoodOneSC-Regular.ttf"),
    "saloon": ("Saloon", "Sancreek-Regular.ttf"),
}

Rect = Tuple[float, float, float, float]


def is_classic(face: str) -> bool:
    return FACES.get(face, ("", None))[1] is None


def check_face(face: str) -> str:
    if face not in FACES:
        raise ValueError("font non valido: " + ", ".join(FACES))
    return face


def check_text(s: str, campo: str) -> str:
    """Testo per un font TrueType: caratteri stampabili (minuscole e
    accenti ammessi), niente a capo."""
    for ch in s:
        if not ch.isprintable():
            raise ValueError(f"carattere non supportato in {campo}: {ch!r}")
    return s


@lru_cache(maxsize=64)
def _font(face: str, px: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / FACES[face][1]), px)


@lru_cache(maxsize=256)
def _render(text: str, size: float, face: str, gap: float) -> np.ndarray:
    """Griglia bool (righe dall'alto) del testo, altezza = riga 7/5*size,
    larghezza = inchiostro."""
    h_px = max(4, int(round(1.4 * size / CELL)))
    ref = _font(face, 200)
    top, bot = ref.getbbox(_REF, anchor="ls")[1::2]
    scale = h_px / float(bot - top)
    f = _font(face, max(4, int(round(200 * scale))))
    t2, b2 = f.getbbox(_REF, anchor="ls")[1::2]
    base_y = -t2 + (h_px - (b2 - t2)) / 2.0
    gap_px = gap / CELL
    adv = sum(f.getlength(ch) for ch in text) + gap_px * max(0, len(text) - 1) \
        if gap_px else f.getlength(text)
    pad = h_px
    img = Image.new("L", (int(adv) + 2 * pad + 2, h_px), 0)
    d = ImageDraw.Draw(img)
    if gap_px:
        x = float(pad)
        for ch in text:
            d.text((x, base_y), ch, font=f, fill=255, anchor="ls")
            x += f.getlength(ch) + gap_px
    else:
        d.text((pad, base_y), text, font=f, fill=255, anchor="ls")
    g = np.asarray(img) > 127
    cols = np.flatnonzero(g.any(axis=0))
    if cols.size == 0:
        return np.zeros((h_px, 0), bool)
    return g[:, cols[0]:cols[-1] + 1]


def text_width(text: str, size: float, face: str, gap: float = 0.0) -> float:
    """Larghezza in mm del testo (inchiostro) alla dimensione size."""
    if not text:
        return 0.0
    return _render(text, float(size), face, float(gap)).shape[1] * CELL


def text_rects(text: str, x0: float, y_top: float, size: float, face: str,
               gap: float = 0.0) -> List[Rect]:
    """Rettangoli (x0, y0, x1, y1) in mm del testo con bordo sinistro x0 e
    bordo alto della riga y_top (y verso l'alto). Corse orizzontali di
    pixel accesi, unite fra righe consecutive identiche."""
    if not text:
        return []
    return grid_rects(_render(text, float(size), face, float(gap)), x0, y_top, CELL)


def grid_rects(g, x0: float, y_top: float, cell: float) -> List[Rect]:
    """Griglia bool (righe dall'alto) -> rettangoli (x0, y0, x1, y1) in mm:
    corse orizzontali di celle accese, unite fra righe consecutive
    identiche (molti meno box delle singole celle: loghi ad alta
    risoluzione restano leggeri). Bordo sinistro x0, bordo alto y_top."""
    g = np.asarray(g, dtype=bool)
    CELL = cell
    rects: List[Rect] = []
    open_: Dict[Tuple[int, int], int] = {}   # (c0, c1) -> riga d'inizio
    for r in range(g.shape[0] + 1):
        runs = set()
        if r < g.shape[0]:
            row = np.concatenate([[False], g[r], [False]])
            d = np.flatnonzero(row[1:] != row[:-1])
            runs = {(int(d[i]), int(d[i + 1])) for i in range(0, len(d), 2)}
        for key in list(open_):
            if key not in runs:
                r0 = open_.pop(key)
                rects.append((x0 + key[0] * CELL, y_top - r * CELL,
                              x0 + key[1] * CELL, y_top - r0 * CELL))
        for key in runs:
            open_.setdefault(key, r)
    rects.sort(key=lambda b: (-b[3], b[0]))
    return rects


def sample_png(face: str, text: str = "Abc 123") -> bytes:
    """Anteprima del font per l'interfaccia (PNG bianco su trasparente)."""
    if is_classic(face):
        raise ValueError("il font classico non ha un TTF")
    g = _render(text, 6.0, face, 0.0)
    img = Image.fromarray(np.where(g, 255, 0).astype(np.uint8), "L")
    rgba = Image.new("RGBA", img.size, (255, 255, 255, 0))
    rgba.putalpha(img)
    buf = io.BytesIO()
    rgba.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def faces() -> List[dict]:
    return [{"id": k, "label": v[0]} for k, v in FACES.items()]
