"""Business card 3D stampabile: piastra base + testo a matrice 5x7 + QR -> STL ASCII.

Generatore nativo di business card 3D (codice 100% originale): la carta e'
una piastra base rettangolare (formato ID-1: 85.6 x 54 mm) su cui nome e
ruolo sono resi come matrice di punti 5x7 (font originale incorporato) in
box estrusi di altezza p.emboss, e un QR code (segno) sul lato destro,
verticalmente centrato, con quiet zone di 4 moduli.

Nuovi campi opzionali (default = comportamento originale invariato, output
byte-identico): lines (fino a 4 righe aggiuntive sotto il ruolo,
ognuna (text, size_mm[, icona, align]): size per riga, icona di riga
opzionale da card_icons stampata a sinistra (quadrato size*1.5 clamp
2..15 mm, 2mm di spazio, centrata verticalmente) e allineamento del
testo sinistra/centro/destra nell'area rimanente; default = senza icona
e centro, layout invariato) e icon (icona laterale, griglia bool
n x n, resa come rilievo in una zona riservata di icon_size_mm al margine
sinistro, verticalmente centrata; il blocco testo parte 3mm alla sua
destra). decode_icon_b64 converte un'immagine caricata (PNG 8-bit in
base64, reader stdlib-only in png_read) in una griglia bool 28x28.

Ogni box (piatta, celle di testo, moduli QR, celle icona) e' 12 triangoli,
scritti riusando lo scrittore STL originale di qr3d (box_lines). Il layout
e' deterministico e senza sovrapposizioni: il testo e' centrato nell'area
libera (a sinistra del QR se presente, e a destra dell'icona se presente;
senza icona laterale l'area parte da un margine sinistro di 2 mm,
_CONTENT_MARGIN, e non dal bordo); se una riga non sta nell'area o fuori
dai bordi della carta, o collide con il QR, si alza ValueError.
"""

from __future__ import annotations

import base64
import functools
import io
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple



from app.services.fdm.card_icons import ICON_GRID, rasterize_icon
import numpy as np
from PIL import Image, ImageOps

from app.services.fdm.png_read import downsample_lum, read_png
from app.services.fdm import fonts3d
from app.services.fdm.qr3d import (box_lines, make_qr, check_inlay, relief_z,
                                   union_boxes_lines)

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
# --- righe aggiuntive e icona laterale (nuovi, opzionali) ---
_MAX_LINES = 4          # massimo righe aggiuntive (lines)
_LINE_SIZE_MIN = 1.5    # size_mm minimo di una riga aggiuntiva
_LINE_SIZE_MAX = 10.0   # size_mm massimo di una riga aggiuntiva
_LINE_GAP = 2.0         # spazio verticale tra le righe aggiuntive (mm)
_LMARGIN = 3.0          # margine sinistro della zona icona (mm)
_CONTENT_MARGIN = 2.0   # margine sinistro del contenuto, senza icona (mm)
_ICON_GAP = 3.0         # spazio tra zona icona e blocco testo (mm)
_ICON_GRID_DEFAULT = 28  # lato della griglia di decode_icon_b64
_LINE_ICON_GAP = 2.0      # spazio tra icona di riga e testo (mm)
_LINE_ICON_SIDE_MIN = 2.0  # lato minimo icona di riga (mm)
_LINE_ICON_SIDE_MAX = 15.0 # lato massimo icona di riga (mm)
_ALIGNS = frozenset({"sinistra", "centro", "destra"})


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
    # --- nuovi campi opzionali (default = comportamento originale) ---
    lines: Optional[List[Tuple[str, float]]] = None
    # fino a 4 righe aggiuntive sotto il ruolo (size in 1.5..10; text
    # vuoto = riga saltata); ogni riga e' una tupla di 2, 3 o 4 elementi:
    # (text, size_mm), (text, size_mm, icon_name) o
    # (text, size_mm, icon_name, align) con icon_name in ICON_GRID
    # (None/'' = senza icona) e align in {sinistra, centro, destra}
    # (default centro = testo centrato, comportamento originale)
    icon: Optional[List[List[bool]]] = None
    # icona laterale: griglia bool n x n (n >= 1), resa come rilievo
    # quadrato di lato icon_size_mm nella zona sinistra
    icon_size_mm: float = 14.0        # lato della zona icona (mm)
    char_spacing: float = 0.0         # spaziatura orizzontale tra
    # caratteri (mm); 0.0 = comportamento originale (glifi a contatto)
    # scritte "a filo" dentro la base (superficie liscia, solo a 2 colori)
    # e mm di rilievo annegati nella base a 2 colori (vedi qr3d.relief_z)
    inlay: bool = False
    anchor: float = 0.0
    # font delle scritte (fonts3d.FACES): "classico" = puntini 5x7 (solo
    # maiuscole), gli altri TrueType (minuscole e accenti ammessi)
    font_face: str = "classico"


def _check_measures(p: CardParams) -> None:
    """Misure positive o ValueError."""
    for label, v in (("width", p.width), ("height", p.height),
                     ("base", p.base), ("emboss", p.emboss),
                     ("font", p.font), ("qr_cell", p.qr_cell),
                     ("icon_size_mm", p.icon_size_mm)):
        if v <= 0:
            raise ValueError(f"{label} deve essere > 0")
    if not (0.0 <= p.char_spacing <= 5.0):
        raise ValueError("char_spacing deve essere nel range 0..5 mm")
    fonts3d.check_face(p.font_face)
    check_inlay(p.base, p.inlay, p.anchor)


def _check_charset(s: str, campo: str) -> str:
    """Uppercase e verifica charset: ValueError col carattere in causa."""
    up = s.upper()
    for ch in up:
        if ch not in _CHARSET:
            raise ValueError(f"carattere non supportato in {campo}: {ch!r}")
    return up


def _check_lines(p: CardParams) -> List[Tuple[str, float, Optional[str],
                                              str]]:
    """Valida lines: al massimo 4 righe (text, size_mm[, icona, align]).

    Ritorna la lista pulita [(text_upper, size, icon_name, align)] (text
    vuoto conservato: la riga viene saltata nel layout). ValueError se
    non e' una lista, se supera 4 righe, se una riga e' malformata, il
    size e' fuori range, il nome icona e' sconosciuto o l'allineamento
    non e' in {sinistra, centro, destra}.
    """
    if p.lines is None:
        return []
    if not isinstance(p.lines, (list, tuple)):
        raise ValueError("lines: lista di (text, size_mm) attesa")
    if len(p.lines) > _MAX_LINES:
        raise ValueError(f"lines: massimo {_MAX_LINES} righe aggiuntive")
    out: List[Tuple[str, float, Optional[str], str]] = []
    for i, item in enumerate(p.lines):
        if not isinstance(item, (list, tuple)) or not (2 <= len(item) <= 4):
            raise ValueError(
                f"lines[{i}]: riga (text, size_mm[, icona, align]) attesa")
        text, size = item[0], item[1]
        icon_name: Optional[str] = item[2] if len(item) >= 3 else None
        align = item[3] if len(item) == 4 else "centro"
        if not isinstance(text, str):
            raise ValueError(f"lines[{i}]: text deve essere str")
        if not isinstance(size, (int, float)) or isinstance(size, bool):
            raise ValueError(f"lines[{i}]: size_mm deve essere un numero")
        if size < _LINE_SIZE_MIN or size > _LINE_SIZE_MAX:
            raise ValueError(
                f"lines[{i}]: size_mm fuori range "
                f"({_LINE_SIZE_MIN}..{_LINE_SIZE_MAX})"
            )
        if icon_name in (None, ""):
            icon_name = None
        elif not isinstance(icon_name, str) or icon_name not in ICON_GRID:
            raise ValueError(
                f"lines[{i}]: icona non supportata: {icon_name!r}")
        if not isinstance(align, str) or align not in _ALIGNS:
            raise ValueError(
                f"lines[{i}]: align non supportato: {align!r}")
        out.append((_chk(text, f"line {i + 1}", p.font_face), float(size),
                    icon_name, align))
    return out


def _check_icon(p: CardParams) -> Tuple[int, Optional[List[List[bool]]]]:
    """Valida icon: griglia bool quadrata n x n (n >= 1).

    Ritorna (0, None) se icon e' None, altrimenti (n, grid). ValueError se
    la griglia e' vuota, non quadrata o con valori non bool.
    """
    if p.icon is None:
        return 0, None
    grid = p.icon
    if not isinstance(grid, (list, tuple)) or len(grid) == 0:
        raise ValueError("icona: griglia bool n x n non vuota attesa")
    n = len(grid)
    for row in grid:
        if not isinstance(row, (list, tuple)) or len(row) != n:
            raise ValueError("icona: griglia non quadrata")
        for v in row:
            if not isinstance(v, bool):
                raise ValueError(
                    "icona: i valori della griglia devono essere bool")
    return n, grid


_Rect = Tuple[float, float, float, float]


def _card_layout(p: CardParams) -> \
        Tuple[List[_Rect], List[_Rect], List[List[_Rect]],
              List[_Rect], List[_Rect]]:
    """Validazione + layout completo della carta (condiviso da STL/raster).

    Ritorna (name_rects, role_rects, lines_rects, icon_rects, qr_rects):
    celle ON di nome/ruolo, celle delle righe aggiuntive (per riga due
    liste: celle del testo e celle dell'icona di riga, quest'ultima vuota
    se assente), celle ON dell'icona laterale e moduli scuri del QR come
    rettangoli 2D
    (x0, y0, x1, y1) in mm, con y verso l'alto (stesso piano dell'STL).
    Stesse regole e stessa validazione di build_card_stl: area libera a
    sinistra del QR (e a destra dell'icona se presente); ValueError se una
    riga non ci sta, collide con il QR o esce dai bordi.
    """
    _check_measures(p)
    name = _chk(p.name, "name", p.font_face)
    role = _chk(p.role, "role", p.font_face)
    lines = _check_lines(p)
    icon_n, icon_grid = _check_icon(p)
    # messaggio esteso se in uso i nuovi campi (lines/icon)
    long_msg = ("testo troppo lungo per la card"
                if (p.lines is not None or p.icon is not None)
                else "testo troppo lungo")

    # --- matrice QR via segno (solo se qr non vuoto) ---
    matrix: Optional[List[bytearray]] = None
    if p.qr:
        try:
            matrix = make_qr(p.qr).matrix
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
    gap = p.char_spacing             # spaziatura orizzontale tra caratteri
    pitch = 1.5 * line_h             # passo verticale tra le due righe
    area_w = p.width - qr_size       # area libera per il testo
    name_cy = p.height * 5.0 / 6.0   # centro riga nome: terzo alto
    role_cy = name_cy - pitch        # riga ruolo: sotto quella del nome
    # box del QR (quiet zone inclusa); None se senza QR
    qr_box = ((p.width - qr_size, (p.height - qr_size) / 2.0,
               p.width, (p.height + qr_size) / 2.0) if n else None)

    # --- icona laterale opzionale: quadrato di icon_size_mm al margine
    #     sinistro (_LMARGIN), verticalmente centrato; il blocco testo
    #     (nome, ruolo, righe) parte _ICON_GAP alla sua destra; senza
    #     icona laterale il blocco contenuto (nome, ruolo, righe e icone
    #     di riga) parte dal margine sinistro _CONTENT_MARGIN, non a filo
    #     del bordo della carta ---
    x_start = _CONTENT_MARGIN
    icon_rects: List[_Rect] = []
    if icon_grid is not None:
        x_start = _LMARGIN + p.icon_size_mm + _ICON_GAP
        ix0 = _LMARGIN
        iy0 = (p.height - p.icon_size_mm) / 2.0
        ix1 = ix0 + p.icon_size_mm
        iy1 = iy0 + p.icon_size_mm
        if ix1 > p.width + _EPS or iy0 < -_EPS or iy1 > p.height + _EPS:
            raise ValueError("icona troppo grande per la card")
        if qr_box is not None and _rects_overlap(
                (ix0, iy0, ix1, iy1), qr_box):
            raise ValueError("icona troppo grande per la card")
        # celle accese unite in rettangoli (loghi ad alta risoluzione)
        icon_rects.extend(fonts3d.grid_rects(icon_grid, ix0, iy1,
                                             p.icon_size_mm / icon_n))

    def line_x0(text: str, font: float, x0_start: float,
                icon_side: float, align: str) -> float:
        """Bordo sinistro del testo nella zona [x0_start, area_w].

        Con icon_side > 0 il testo parte _LINE_ICON_GAP a destra del
        quadrato icona (lato icon_side, allineato a x0_start); align
        posiziona il testo nell'area rimanente: sinistra = a x0,
        centro = centrato, destra = allineato a area_w. Senza icona e
        con align centro riproduce il centrato originale (stessa
        espressione in virgola mobile). Larghezza testo =
        len(text)*font + (len(text)-1)*gap (niente gap dopo l'ultimo
        carattere).
        """
        lw = _tw(text, font, gap, p.font_face)
        tx0 = x0_start if not icon_side else \
            x0_start + icon_side + _LINE_ICON_GAP
        avail = area_w - tx0
        if align == "sinistra":
            return tx0
        if align == "destra":
            return area_w - lw
        if icon_side:
            return tx0 + (avail - lw) / 2.0
        return x0_start + (avail - lw) / 2.0

    def line_box(cy: float, text: str, font: float, x0_start: float,
                 icon_side: float = 0.0,
                 align: str = "centro") -> Optional[_Rect]:
        """Box (x0, y0, x1, y1) della riga; ValueError se non sta in area."""
        if not text:
            return None
        lw = _tw(text, font, gap, p.font_face)
        tx0 = x0_start if not icon_side else \
            x0_start + icon_side + _LINE_ICON_GAP
        avail = area_w - tx0
        if lw > avail + _EPS:
            raise ValueError(long_msg)
        x0 = line_x0(text, font, x0_start, icon_side, align)
        lh = 7.0 * (font / 5.0)
        y0 = cy - lh / 2.0
        y1 = cy + lh / 2.0
        if x0 < -_EPS or y0 < -_EPS or y1 > p.height + _EPS:
            raise ValueError(long_msg)
        return (x0, y0, x0 + lw, y1)

    # --- controllo collisioni: bordi carta + zona QR (incl. quiet zone) ---
    boxes = (line_box(name_cy, name, p.font, x_start),
             line_box(role_cy, role, p.font, x_start))

    # --- righe aggiuntive: impilate sotto il ruolo con spazio _LINE_GAP,
    #     ognuna col proprio size_mm (text vuoto = riga saltata) ---
    lines_geo: List[Tuple[str, float, float, Optional[str], str,
                          float]] = []
    anchor_bottom = role_cy - line_h / 2.0
    for (lt, ls, li, la) in lines:
        if not lt:
            continue
        ldot = ls / 5.0
        lline_h = 7.0 * ldot
        cy = anchor_bottom - _LINE_GAP - lline_h / 2.0
        icon_side = 0.0
        if li is not None:
            icon_side = min(_LINE_ICON_SIDE_MAX,
                            max(_LINE_ICON_SIDE_MIN, ls * 1.5))
        boxes = boxes + (line_box(cy, lt, ls, x_start, icon_side, la),)
        lines_geo.append((lt, ls, cy, li, la, icon_side))
        anchor_bottom = cy - lline_h / 2.0
    if qr_box is not None:
        for box in boxes:
            if box is not None and _rects_overlap(box, qr_box):
                raise ValueError(long_msg)

    # righe aggiuntive: per ogni riga le celle del testo (bordo sinistro
    # risolto da line_x0) e, se presente, le celle dell'icona di riga
    # (quadrato icon_side a x_start, verticalmente centrato sulla riga)
    lines_rects: List[List[_Rect]] = []
    for (lt, ls, cy, li, la, icon_side) in lines_geo:
        lines_rects.append(_trects(
            lt, cy, line_x0(lt, ls, x_start, icon_side, la),
            ls, ls / 5.0, 7.0 * (ls / 5.0), gap, p.font_face))
        lic: List[_Rect] = []
        if li is not None:
            grid = rasterize_icon(li)
            gn = len(grid)
            ix0 = x_start
            iy0 = cy - icon_side / 2.0
            iy1 = iy0 + icon_side
            if ix0 + icon_side > p.width + _EPS or iy0 < -_EPS \
                    or iy1 > p.height + _EPS:
                raise ValueError("icona troppo grande per la card")
            if qr_box is not None and _rects_overlap(
                    (ix0, iy0, ix0 + icon_side, iy1), qr_box):
                raise ValueError(long_msg)
            cell = icon_side / gn
            for r in range(gn):
                for c in range(gn):
                    if grid[r][c]:
                        bx = ix0 + c * cell
                        by1 = iy1 - r * cell
                        lic.append((bx, by1 - cell, bx + cell, by1))
        lines_rects.append(lic)

    name_lw = _tw(name, p.font, gap, p.font_face)
    role_lw = _tw(role, p.font, gap, p.font_face)
    return (_trects(name, name_cy,
                    x_start + (area_w - x_start - name_lw) / 2.0,
                    p.font, dot, line_h, gap, p.font_face),
            _trects(role, role_cy,
                    x_start + (area_w - x_start - role_lw) / 2.0,
                    p.font, dot, line_h, gap, p.font_face),
            lines_rects,
            icon_rects,
            _qr_module_rects(matrix, n, p, qr_size))


def _chk(s: str, campo: str, face: str) -> str:
    """Testo valido per il font: classico -> maiuscole del charset 5x7."""
    if fonts3d.is_classic(face):
        return _check_charset(s, campo)
    return fonts3d.check_text(s, campo)


def _tw(text: str, font: float, gap: float, face: str) -> float:
    """Larghezza della riga (mm) nel font scelto."""
    if fonts3d.is_classic(face):
        return len(text) * font + max(0, len(text) - 1) * gap
    return fonts3d.text_width(text, font, face, gap)


def _trects(text: str, cy: float, x0_left: float, font: float, dot: float,
            line_h: float, gap: float, face: str) -> List[_Rect]:
    """Rettangoli della riga nel font scelto (classico: puntini 5x7)."""
    if fonts3d.is_classic(face):
        return _line_rects(text, cy, x0_left, font, dot, line_h, gap)
    return fonts3d.text_rects(text, x0_left, cy + line_h / 2.0, font, face, gap)


def _line_rects(text: str, cy: float, x0_left: float, font: float,
                dot: float, line_h: float, gap: float = 0.0) -> List[_Rect]:
    """Celle ON di una riga come rettangoli 2D (x0, y0, x1, y1), y in alto.

    Stessa geometria e stesso ordine delle celle estruse di build_card_stl
    (carattere per carattere, riga r = 0..6 dall'alto, colonna c = 0..4).
    x0_left: bordo sinistro della riga (gia' risolto dall'allineamento;
    per nome/ruolo e' il centro dell'area libera, come da sempre).
    gap: spaziatura orizzontale tra caratteri (mm); 0.0 = glifi a
    contatto (avanzamento font).
    """
    rects: List[_Rect] = []
    if not text:
        return rects
    x0 = x0_left
    y_top = cy + line_h / 2.0
    for i, ch in enumerate(text):
        glyph = FONT[ch]
        gx = x0 + i * (font + gap)
        for r in range(7):
            bits = glyph[r]
            for c in range(5):
                if bits & (1 << c):
                    bx = gx + c * dot
                    by1 = y_top - r * dot
                    rects.append((bx, by1 - dot, bx + dot, by1))
    return rects


def _qr_module_rects(matrix: Optional[List[bytearray]], n: int,
                     p: CardParams, qr_size: float) -> List[_Rect]:
    """Moduli scuri del QR come rettangoli 2D (x0, y0, x1, y1), y in alto.

    Stessa geometria e stesso ordine riga per riga dei moduli estrusi di
    build_card_stl.
    """
    rects: List[_Rect] = []
    if matrix is None:
        return rects
    qr_x0 = p.width - qr_size
    qr_top = (p.height + qr_size) / 2.0
    for row in range(n):
        mrow = matrix[row]
        for col in range(n):
            if not mrow[col]:
                continue
            mx = qr_x0 + (_QUIET + col) * p.qr_cell
            my1 = qr_top - (_QUIET + row) * p.qr_cell
            rects.append((mx, my1 - p.qr_cell, mx + p.qr_cell, my1))
    return rects


def image_ink_grid(raw: bytes, n: int = _ICON_GRID_DEFAULT) -> List[List[bool]]:
    """Immagine PNG o JPEG -> griglia bool n x n delle parti da mettere in
    rilievo ("inchiostro"), con Pillow (2026-11-15):

    - PNG con trasparenza: in rilievo le parti piene (alpha >= 128);
    - senza trasparenza (JPEG, PNG pieni): in rilievo cio' che si
      distingue dallo sfondo, letto sul bordo dell'immagine (logo scuro su
      bianco -> il logo; scritta chiara su nero -> la scritta);
    - margini vuoti tolti e proporzioni mantenute (centrata nel quadrato).
    Prima (read_png) andava in rilievo il CHIARO: un logo scuro su sfondo
    bianco usciva al contrario. ValueError col motivo se il file non va."""
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
    except Exception as e:
        raise ValueError("immagine non valida: carica un PNG o un JPEG") from e
    if im.format not in ("PNG", "JPEG", "MPO"):
        raise ValueError("formato non supportato: carica un PNG o un JPEG")
    im = ImageOps.exif_transpose(im)
    rgba = np.asarray(im.convert("RGBA"), dtype=np.float32)
    alpha = rgba[..., 3]
    lum = np.asarray(im.convert("L"), dtype=np.float32)
    border = np.concatenate([lum[0], lum[-1], lum[:, 0], lum[:, -1]])
    bg = float(np.median(border))
    clear_bg = True
    if alpha.min() < 128:
        ink = alpha >= 128
    elif np.mean(np.abs(border - bg) <= 64) >= 0.8:
        ink = np.abs(lum - bg) > 64
    else:
        # sfondo non riconoscibile (bordo misto): regola di prima, in
        # rilievo il chiaro, immagine intera
        ink = lum >= 128
        clear_bg = False
    ys, xs = np.nonzero(ink)
    if ys.size == 0:
        return [[False] * n for _ in range(n)]
    if clear_bg:
        ink = ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = ink.shape
    side = max(h, w)
    sq = np.zeros((side, side), np.uint8)
    sq[(side - h) // 2:(side - h) // 2 + h, (side - w) // 2:(side - w) // 2 + w] = ink * 255
    small = Image.fromarray(sq, "L").resize((n, n), Image.BOX)
    return (np.asarray(small) >= 128).tolist()


LOGO_CELL_MM = 0.25   # lato del quadratino dei loghi caricati (mm)


def ink_cells(size_mm: float) -> int:
    """Quadratini per lato di un logo largo size_mm: ~0,25 mm l'uno
    (dettaglio vicino all'ugello), fra 28 e 240. Prima erano sempre 28:
    un logo dettagliato diventava una macchia."""
    return int(min(240, max(28, round(size_mm / LOGO_CELL_MM))))


def decode_icon_b64(b64: str, n: int = _ICON_GRID_DEFAULT) -> Tuple[List[List[bool]], int]:
    """Da stringa base64 di un'immagine PNG o JPEG a griglia bool 28x28
    (image_ink_grid). Ritorna (grid, 28). ValueError (in italiano) se la
    base64 e' malformata o l'immagine non e' supportata."""
    if not isinstance(b64, str):
        raise ValueError("icona: base64 deve essere str")
    return [list(r) for r in _decode_cached(b64, n)], n


@functools.lru_cache(maxsize=16)
def _decode_cached(b64: str, n: int) -> Tuple[Tuple[bool, ...], ...]:
    # il riempimento del portachiavi prova molte misure con lo stesso logo
    try:
        raw = base64.b64decode(b64.encode("ascii"), validate=True)
    except Exception as e:
        raise ValueError("icona: base64 non valido") from e
    return tuple(tuple(r) for r in image_ink_grid(raw, n))


def build_card_stl(p: CardParams) -> str:
    """Costruisce l'STL ASCII della business card dai parametri.

    Layout: piastra base width x height (spessore base); nome centrato nel
    terzo alto e ruolo sulla riga sottostante, entrambi nell'area libera a
    sinistra del QR (o su tutta la carta se senza QR, col margine
    sinistro _CONTENT_MARGIN); fino a 4 righe
    aggiuntive (p.lines) sotto il ruolo con spazio di 2mm, ognuna col
    proprio size_mm, con icona di riga opzionale (a sinistra della
    riga, 2mm di spazio) e allineamento testo sinistra/centro/destra;
    icona laterale opzionale (p.icon) come rilievo
    quadrato di lato p.icon_size_mm nella zona sinistra, verticalmente
    centrata, col blocco testo a 3mm alla sua destra; QR a destra,
    centrato verticalmente, con quiet zone di 4 moduli.
    """
    name_rects, role_rects, lines_rects, icon_rects, qr_rects = \
        _card_layout(p)
    z0, top = relief_z(p.base, p.emboss, p.inlay, p.anchor, split=False)

    out: List[str] = ["solid orcaforge_card"]

    # piastra base rettangolare: width x height, spessore = base
    out.extend(box_lines(0.0, 0.0, 0.0, p.width, p.height, p.base))

    # celle ON del testo, righe aggiuntive (testo e icona di riga),
    # celle icona e moduli scuri del QR come box estrusi, nell'ordine
    # nome, ruolo, righe 1-4, icona, QR
    # (deterministico)
    for rects in (name_rects, role_rects, *lines_rects, icon_rects,
                  qr_rects):
        for (x0, y0, x1, y1) in rects:
            out.extend(box_lines(x0, y0, z0, x1, y1, top))

    out.append("endsolid orcaforge_card")
    return "\n".join(out) + "\n"


def build_card_split(p: CardParams) -> Tuple[str, str]:
    """Stesso pezzo di build_card_stl, diviso in due soli per l'export 3MF.

    Ritorna (base_stl, features_stl): base = solo la piastra base (z da 0 a
    p.base), features = solo le celle del testo, le righe aggiuntive, le
    celle dell'icona e i box dei moduli QR (z da p.base a p.base +
    p.emboss). Stessa geometria e stesso ordine del pezzo unico: la somma
    delle facet delle due stringhe e' uguale alle facet di build_card_stl.
    """
    name_rects, role_rects, lines_rects, icon_rects, qr_rects = \
        _card_layout(p)
    top = p.base + p.emboss

    base: List[str] = ["solid orcaforge_card_base"]
    base.extend(box_lines(0.0, 0.0, 0.0, p.width, p.height, p.base))
    base.append("endsolid orcaforge_card_base")

    feats: List[str] = ["solid orcaforge_card_features"]
    # solido unico chiuso: parte "rilievi" del 3MF a 2 colori (box che si
    # toccano come parte di un 3MF venivano scartati da OrcaSlicer)
    z0, z1 = relief_z(p.base, p.emboss, p.inlay, p.anchor, split=True)
    feats.extend(union_boxes_lines(
        [r for rects in (name_rects, role_rects, *lines_rects, icon_rects,
                         qr_rects) for r in rects], z0, z1))
    feats.append("endsolid orcaforge_card_features")

    return "\n".join(base) + "\n", "\n".join(feats) + "\n"


def raster_card(p: CardParams, base_color: Tuple[int, int, int],
                feature_color: Tuple[int, int, int],
                px_per_mm: int = 4) -> Tuple[List[List[Tuple[int, int, int]]],
                                             int, int]:
    """Canvas 2D a colori della carta intera (modalita' flat, per PNG).

    La carta width x height mm a px_per_mm pixel/mm: ovunque base_color;
    testo (font 5x7, stesso layout e stessa regola dell'area libera di
    build_card_stl), righe aggiuntive col proprio size per riga, con
    icona di riga e allineamento testo, icona laterale e matrice QR in
    feature_color. Ritorna (pixels, width_px,
    height_px) con pixels in riga-major (alto->basso), pronti da passare a
    color_export.write_png. Senza testo, righe, icona e QR: solo il colore
    base uniforme.
    """
    if (not isinstance(px_per_mm, int) or isinstance(px_per_mm, bool)
            or px_per_mm < 1):
        raise ValueError("px_per_mm deve essere int >= 1")

    name_rects, role_rects, lines_rects, icon_rects, qr_rects = \
        _card_layout(p)
    w_px = int(round(p.width * px_per_mm))
    h_px = int(round(p.height * px_per_mm))
    pixels: List[List[Tuple[int, int, int]]] = [
        [base_color] * w_px for _ in range(h_px)
    ]

    def paint(rect: _Rect) -> None:
        # y verso l'alto in mm -> riga-major alto->basso: y' = height - y
        xa = int(round(rect[0] * px_per_mm))
        xb = int(round(rect[2] * px_per_mm))
        ya = int(round((p.height - rect[3]) * px_per_mm))
        yb = int(round((p.height - rect[1]) * px_per_mm))
        xa = max(0, min(xa, w_px - 1))
        xb = max(0, min(xb, w_px))
        ya = max(0, min(ya, h_px - 1))
        yb = max(0, min(yb, h_px))
        if xa >= xb or ya >= yb:
            return
        for row in range(ya, yb):
            pixels[row][xa:xb] = [feature_color] * (xb - xa)

    for rects in (name_rects, role_rects, *lines_rects, icon_rects,
                  qr_rects):
        for rect in rects:
            paint(rect)

    return pixels, w_px, h_px