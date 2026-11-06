"""Business card 3D stampabile: piastra base + testo a matrice 5x7 + QR -> STL ASCII.

Generatore nativo di business card 3D (codice 100% originale): la carta e'
una piastra base rettangolare (formato ID-1: 85.6 x 54 mm) su cui nome e
ruolo sono resi come matrice di punti 5x7 (font originale incorporato) in
box estrusi di altezza p.emboss, e un QR code (segno) sul lato destro,
verticalmente centrato, con quiet zone di 4 moduli.

Ogni box (piatta, celle di testo, moduli QR) e' 12 triangoli, scritti
riusando lo scrittore STL originale di qr3d (box_lines). Il layout e'
deterministico e senza sovrapposizioni: il testo e' centrato nell'area
libera (a sinistra del QR se presente); se una riga non sta nell'area o
fuori dai bordi della carta, si alza ValueError("testo troppo lungo").
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import segno

from app.services.fdm.qr3d import box_lines

# --- font 5x7 a matrice di punti (originale) ---
# Ogni carattere: 7 righe di 5 bit; il bit i (valore 2**i) e' la colonna i
# da sinistra (bit 0 = colonna piu' a sinistra). Copre: A-Z, 0-9, spazio,
# . , - ( ) / @ & + ; : ! ? ' ; nessun altro carattere e' supportato
# (build_card_stl alza ValueError con il carattere in causa).
FONT: Dict[str, Tuple[int, ...]] = {
    "A": (14, 17, 17, 31, 17, 17, 17),
    "B": (15, 17, 17, 15, 17, 17, 15),
    "C": (14, 17, 1, 1, 1, 17, 14),
    "D": (15, 17, 17, 17, 17, 17, 15),
    "E": (31, 1, 1, 15, 1, 1, 31),
    "F": (31, 1, 1, 15, 1, 1, 1),
    "G": (14, 17, 1, 29, 17, 17, 14),
    "H": (17, 17, 17, 31, 17, 17, 17),
    "I": (14, 4, 4, 4, 4, 4, 14),
    "J": (28, 8, 8, 8, 8, 9, 6),
    "K": (17, 9, 5, 3, 5, 9, 17),
    "L": (1, 1, 1, 1, 1, 1, 31),
    "M": (17, 27, 27, 21, 17, 17, 17),
    "N": (17, 19, 19, 21, 25, 25, 17),
    "O": (14, 17, 17, 17, 17, 17, 14),
    "P": (15, 17, 17, 15, 1, 1, 1),
    "Q": (14, 17, 17, 17, 21, 9, 22),
    "R": (15, 17, 17, 15, 5, 9, 17),
    "S": (30, 1, 1, 14, 16, 16, 15),
    "T": (31, 4, 4, 4, 4, 4, 4),
    "U": (17, 17, 17, 17, 17, 17, 14),
    "V": (17, 17, 17, 17, 17, 10, 4),
    "W": (17, 17, 17, 21, 21, 27, 10),
    "X": (17, 17, 10, 4, 10, 17, 17),
    "Y": (17, 17, 10, 4, 4, 4, 4),
    "Z": (31, 16, 8, 4, 2, 1, 31),
    "0": (14, 17, 25, 21, 19, 17, 14),
    "1": (4, 6, 4, 4, 4, 4, 14),
    "2": (14, 17, 16, 8, 4, 2, 31),
    "3": (14, 17, 16, 12, 16, 17, 14),
    "4": (8, 12, 10, 9, 31, 8, 8),
    "5": (31, 1, 15, 16, 16, 17, 14),
    "6": (14, 1, 1, 15, 17, 17, 14),
    "7": (31, 16, 16, 4, 2, 2, 2),
    "8": (14, 17, 17, 14, 17, 17, 14),
    "9": (14, 17, 17, 14, 8, 8, 6),
    " ": (0, 0, 0, 0, 0, 0, 0),
    ".": (0, 0, 0, 0, 0, 12, 12),
    ",": (0, 0, 0, 0, 12, 4, 2),
    "-": (0, 0, 0, 14, 0, 0, 0),
    "(": (8, 4, 2, 2, 2, 4, 8),
    ")": (2, 4, 8, 8, 8, 4, 2),
    "/": (16, 8, 8, 4, 2, 2, 1),
    "@": (14, 17, 29, 21, 13, 1, 14),
    "&": (6, 9, 5, 10, 21, 9, 22),
    "+": (0, 4, 4, 31, 4, 4, 0),
    ";": (0, 12, 12, 0, 0, 12, 2),
    ":": (0, 12, 12, 0, 12, 12, 0),
    "!": (4, 4, 4, 4, 4, 0, 4),
    "?": (14, 17, 16, 12, 0, 0, 4),
    "'": (4, 4, 4, 2, 0, 0, 0),
}

_CHARSET = frozenset(FONT)
_QUIET = 4      # quiet zone del QR, in moduli
_EPS = 1e-6     # tolleranza geometrica (mm)


def _rects_overlap(a: Tuple[float, float, float, float],
                   b: Tuple[float, float, float, float]) -> bool:
    """True se due rettangoli (x0, y0, x1, y1) si intersecano."""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return ax0 < bx1 - _EPS and bx0 < ax1 - _EPS and \
           ay0 < by1 - _EPS and by0 < ay1 - _EPS


@dataclass
class CardParams:
    """Parametri della business card 3D (misure in mm)."""

    name: str = ""                    # nome (uppercased, vuota ok)
    role: str = ""                    # ruolo (uppercased, vuoto ok)
    qr: str = ""                      # contenuto QR (vuoto = nessun QR)
    width: float = 85.6               # ID-1
    height: float = 54.0              # ID-1
    base: float = 2.0                 # spessore piastra base
    emboss: float = 1.0               # altezza testo/QR estruso sopra base
    font: float = 6.0                 # larghezza cella carattere (h = 7/5*font)
    qr_cell: float = 1.5              # lato modulo QR (solo se qr non vuoto)


def _check_measures(p: CardParams) -> None:
    """Misure positive o ValueError."""
    for label, v in (("width", p.width), ("height", p.height),
                     ("base", p.base), ("emboss", p.emboss),
                     ("font", p.font), ("qr_cell", p.qr_cell)):
        if v <= 0:
            raise ValueError(f"{label} deve essere > 0")


def _check_charset(s: str, campo: str) -> str:
    """Uppercase e verifica charset: ValueError col carattere in causa."""
    up = s.upper()
    for ch in up:
        if ch not in _CHARSET:
            raise ValueError(f"carattere non supportato in {campo}: {ch!r}")
    return up


def build_card_stl(p: CardParams) -> str:
    """Costruisce l'STL ASCII della business card dai parametri.

    Layout: piastra base width x height (spessore base); nome centrato nel
    terzo alto e ruolo sulla riga sottostante, entrambi nell'area libera a
    sinistra del QR (o su tutta la carta se senza QR); QR a destra,
    centrato verticalmente, con quiet zone di 4 moduli.
    """
    _check_measures(p)
    name = _check_charset(p.name, "name")
    role = _check_charset(p.role, "role")

    # --- matrice QR via segno (solo se qr non vuoto) ---
    matrix: Optional[List[bytearray]] = None
    if p.qr:
        try:
            matrix = segno.make(p.qr).matrix
        except Exception as e:
            # segno.DataOverflowError se il testo supera la capacita' max
            raise ValueError(f"testo QR troppo lungo: {e}") from e

    n = len(matrix) if matrix is not None else 0
    qr_size = (n + 2 * _QUIET) * p.qr_cell if n else 0.0
    if n and (qr_size > p.width + _EPS or qr_size > p.height + _EPS):
        raise ValueError("QR troppo grande per la carta")

    # --- metriche del layout ---
    dot = p.font / 5.0               # lato di una cella della matrice
    line_h = 7.0 * dot               # altezza riga (7/5*font)
    pitch = 1.5 * line_h             # passo verticale tra le due righe
    area_w = p.width - qr_size       # area libera per il testo
    name_cy = p.height * 5.0 / 6.0   # centro riga nome: terzo alto
    role_cy = name_cy - pitch        # riga ruolo: sotto quella del nome
    top = p.base + p.emboss          # quota massima del pezzo

    def line_box(cy: float, text: str):
        """Box (x0, y0, x1, y1) della riga; ValueError se non sta in area."""
        if not text:
            return None
        lw = len(text) * p.font
        if lw > area_w + _EPS:
            raise ValueError("testo troppo lungo")
        x0 = (area_w - lw) / 2.0
        y0 = cy - line_h / 2.0
        y1 = cy + line_h / 2.0
        if x0 < -_EPS or y0 < -_EPS or y1 > p.height + _EPS:
            raise ValueError("testo troppo lungo")
        return (x0, y0, x0 + lw, y1)

    # --- controllo collisioni: bordi carta + zona QR (incl. quiet zone) ---
    boxes = (line_box(name_cy, name), line_box(role_cy, role))
    if n:
        qr_box = (p.width - qr_size, (p.height - qr_size) / 2.0,
                  p.width, (p.height + qr_size) / 2.0)
        for box in boxes:
            if box is not None and _rects_overlap(box, qr_box):
                raise ValueError("testo troppo lungo")

    out: List[str] = ["solid orcaforge_card"]

    # piastra base rettangolare: width x height, spessore = base
    out.extend(box_lines(0.0, 0.0, 0.0, p.width, p.height, p.base))

    def emit_line(text: str, cy: float) -> None:
        """Celle ON della riga come box estrusi sopra la piastra."""
        if not text:
            return
        x0 = (area_w - len(text) * p.font) / 2.0
        y_top = cy + line_h / 2.0
        for i, ch in enumerate(text):
            glyph = FONT[ch]
            gx = x0 + i * p.font
            for r in range(7):
                bits = glyph[r]
                for c in range(5):
                    if bits & (1 << c):
                        bx = gx + c * dot
                        by1 = y_top - r * dot
                        out.extend(box_lines(bx, by1 - dot, p.base,
                                             bx + dot, by1, top))

    emit_line(name, name_cy)
    emit_line(role, role_cy)

    # moduli scuri del QR come box estrusi, ordine riga per riga
    if matrix is not None:
        qr_x0 = p.width - qr_size
        qr_top = (p.height + qr_size) / 2.0
        for row in range(n):
            mrow = matrix[row]
            for col in range(n):
                if not mrow[col]:
                    continue
                mx = qr_x0 + (_QUIET + col) * p.qr_cell
                my1 = qr_top - (_QUIET + row) * p.qr_cell
                out.extend(box_lines(mx, my1 - p.qr_cell, p.base,
                                     mx + p.qr_cell, my1, top))

    out.append("endsolid orcaforge_card")
    return "\n".join(out) + "\n"
