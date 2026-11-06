"""Coaster 3D stampabile: disco base (opz. con foro) + testo 5x7 + QR.

Generatore nativo di coaster 3D (codice 100% originale): il pezzo e' un disco
di diametro p.diameter, spessore p.thickness, centrato nell'origine,
opzionalmente con foro di diametro p.hole (0 = nessun foro) il cui centro e'
a (p.hole_x_mm, p.hole_y_mm) dal centro del disco (default (0,0): foro
concentrico, output byte-identico alla versione precedente). Sopra
la base (z da thickness a thickness+emboss) il testo e' reso con la matrice
di punti 5x7 di card3d (uppercased) e, se qr non e' vuoto, una matrice QR
(segno, quiet zone di 4 moduli) alla destra del testo; ogni cella ON / modulo
scuro e' un box estruso, scritto riusando box_lines di qr3d. La
triangolazione della base e' valida anche col foro: senza foro e' un
ventaglio dal centro, con foro una quad-strip tra i due anelli (esterno e
foro), entrambi ordinati in senso anti-orario attorno ai propri centri con
lo stesso passo angolare (valida per il foro concentrico a 72 spigoli e per
il foro spostato a 64: 128 triangoli per le due facce d'anello + 256 per le
pareti). Il foro non puo' scendere sotto 1.5 mm di parete dal bordo ne'
toccare il contenuto (box della riga di testo e blocco QR): ValueError
espliciti. Deterministico: stesso input -> stesso testo byte per byte.
Aggiunte: build_coaster_split (base e rilievi come due STL separati, per
l'export multi-colore 3MF) e raster_coaster (canvas 2D a colori per la
modalita' piatta senza rilievo).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple

import segno

from app.services.fdm.card3d import FONT
from app.services.fdm.qr3d import box_lines

_QUIET = 4      # quiet zone del QR, in moduli (come card3d)
_EPS = 1e-6     # tolleranza geometrica (mm)
_CHARSET = frozenset(FONT)
_WALL_MIN = 1.5  # parete minima tra foro e bordo del disco (mm)


def circle_points(cx: float, cy: float, r: float, n: int = 72
                  ) -> List[Tuple[float, float]]:
    """n punti sul cerchio (cx, cy, r), in senso anti-orario (CCW).

    Il punto 0 sta sull'asse +x (angolo 0); i successivi seguono l'angolo
    crescente (y verso l'alto).
    """
    pts: List[Tuple[float, float]] = []
    for i in range(n):
        a = 2.0 * math.pi * i / n
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def boolean_circle_minus_circle(outer: Tuple[float, float, float],
                                hole: Tuple[float, float, float],
                                n: int = 72) -> List[Tuple[float, float]]:
    """Confini della regione "cerchio outer meno cerchio hole".

    outer = (cx, cy, r), hole = (hx, hy, rh); i punti restituiti sono
    ordinati in senso anti-orario (CCW):
    - foro dentro con margine (anche tangente): la regione ha un buco e la
      lista contiene i due anelli confini, prima l'anello esterno (n punti,
      CCW attorno al centro esterno), poi l'anello del foro (n punti, CCW
      attorno al centro del foro);
    - cerchi intersecati: un unico poligono chiuso (punti di intersezione +
      frammenti di arco), CCW;
    - foro fuori (anche tangente): solo l'anello esterno;
    - cerchio esterno dentro il foro: regione vuota (lista vuota).
    """
    ox, oy, r = outer
    hx, hy, rh = hole
    d = math.hypot(hx - ox, hy - oy)
    if d + r <= rh + _EPS:
        return []
    if d + rh <= r + _EPS:
        return (circle_points(ox, oy, r, n)
                + circle_points(hx, hy, rh, n))
    if d - rh >= r - _EPS:
        return circle_points(ox, oy, r, n)
    return _circle_diff_arc(outer, hole, n)


def _circle_diff_arc(outer: Tuple[float, float, float],
                     hole: Tuple[float, float, float],
                     n: int) -> List[Tuple[float, float]]:
    """Caso intersezione: poligono unico CCW (archi + punti di intersezione).

    Il poligono percorre in senso CCW l'arco del cerchio esterno lontano dal
    foro (da P1 a P2) e poi l'arco del cerchio del foro interno al disco
    esterno (da P2 a P1, in senso orario attorno al centro del foro), cosi'
    la regione resta sempre a sinistra.
    """
    ox, oy, R = outer
    hx, hy, r = hole
    d = math.hypot(hx - ox, hy - oy)
    ux, uy = (hx - ox) / d, (hy - oy) / d
    a = (R * R - r * r + d * d) / (2.0 * d)
    h = math.sqrt(max(0.0, R * R - a * a))
    px, py = ox + a * ux, oy + a * uy
    qx, qy = -uy, ux  # perpendicolare alla linea dei centri
    p1 = (px + h * qx, py + h * qy)
    p2 = (px - h * qx, py - h * qy)
    t = 2.0 * math.pi
    a1 = math.atan2(p1[1] - oy, p1[0] - ox)
    a2 = math.atan2(p2[1] - oy, p2[0] - ox)
    s12 = (a2 - a1) % t  # sweep CCW da P1 a P2
    if s12 < _EPS:
        s12 = t
    mid = a1 + s12 / 2.0
    if ((ox + R * math.cos(mid) - hx) ** 2
            + (oy + R * math.sin(mid) - hy) ** 2) < r * r:
        # l'arco CCW P1->P2 e' dentro il foro: uso il complemento
        start_o, sweep_o = a2, t - s12
    else:
        start_o, sweep_o = a1, s12
    b1 = math.atan2(p1[1] - hy, p1[0] - hx)
    b2 = math.atan2(p2[1] - hy, p2[0] - hx)
    s21 = (b2 - b1) % t  # sweep orario da P2 (b2) a P1 (b1)
    if s21 < _EPS:
        s21 = t
    midb = b2 - s21 / 2.0
    if ((hx + r * math.cos(midb) - ox) ** 2
            + (hy + r * math.sin(midb) - oy) ** 2) < R * R:
        # l'arco orario da P2 a P1 e' dentro il disco esterno
        start_h, sweep_h, dir_h = b2, s21, -1.0
    else:
        start_h, sweep_h, dir_h = b2, t - s21, 1.0
    # punti ripartiti in proporzione alla lunghezza degli archi
    m_o = max(2, int(round(n * sweep_o / t)))
    m_h = max(2, n - m_o)
    pts: List[Tuple[float, float]] = []
    for i in range(m_o):
        a = start_o + sweep_o * i / m_o
        pts.append((ox + R * math.cos(a), oy + R * math.sin(a)))
    for i in range(m_h):
        a = start_h + dir_h * sweep_h * i / m_h
        pts.append((hx + r * math.cos(a), hy + r * math.sin(a)))
    return pts


def _fmt(v: float) -> str:
    """Formattazione STL: 3 decimali, deterministica."""
    return f"{v:.3f}"


def _tri(a: Tuple[float, float, float], b: Tuple[float, float, float],
         c: Tuple[float, float, float]) -> List[str]:
    """Un triangolo (3 vertici 3D) come blocco facet STL.

    La normale unitaria e' calcolata dai vertici, stesso formato riga del
    writer di qr3d.
    """
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = (uy * vz - uz * vy, uz * vx - ux * vz,
                  ux * vy - uy * vx)
    m = math.sqrt(nx * nx + ny * ny + nz * nz)
    if m < _EPS:
        nx, ny, nz = 0.0, 0.0, 1.0
    else:
        nx, ny, nz = nx / m, ny / m, nz / m
    return [
        f"  facet normal {_fmt(nx)} {_fmt(ny)} {_fmt(nz)}",
        "    outer loop",
        f"      vertex {_fmt(a[0])} {_fmt(a[1])} {_fmt(a[2])}",
        f"      vertex {_fmt(b[0])} {_fmt(b[1])} {_fmt(b[2])}",
        f"      vertex {_fmt(c[0])} {_fmt(c[1])} {_fmt(c[2])}",
        "    endloop",
        "  endfacet",
    ]


def _slab_lines(outer: List[Tuple[float, float]],
                inner: Optional[List[Tuple[float, float]]],
                z0: float, z1: float,
                center: Tuple[float, float]) -> List[str]:
    """Piastra base da z0 a z1: triangolazione valida anche con il foro.

    Senza foro la faccia superiore e' un ventaglio dal centro; con foro e'
    una quad-strip tra anello esterno e anello del foro (stesso numero di
    punti e stesso passo angolare, entrambi CCW attorno ai propri centri;
    corrispondenza per indice: valida per il foro concentrico a 72 spigoli
    e per il foro spostato a 64, anelli costruiti in _layout). Pareti:
    parete esterna con normale radiale verso l'esterno, parete del foro con
    normale verso il centro del foro (ordine invertito).
    """
    lines: List[str] = []
    n = len(outer)

    def pt(p, z):
        return (p[0], p[1], z)

    if inner is None:
        # superiore (+z): ventaglio dal centro; inferiore (-z): stessa
        # triangolazione con l'ordine invertito
        for i in range(n):
            j = (i + 1) % n
            lines += _tri(pt(center, z1), pt(outer[i], z1), pt(outer[j], z1))
            lines += _tri(pt(center, z0), pt(outer[j], z0), pt(outer[i], z0))
    else:
        m = len(inner)
        for i in range(n):
            j = (i + 1) % n
            k = (i + 1) % m
            o_i, o_j = outer[i], outer[j]
            i_i, i_k = inner[i], inner[k]
            # faccia superiore (+z)
            lines += _tri(pt(o_i, z1), pt(o_j, z1), pt(i_k, z1))
            lines += _tri(pt(o_i, z1), pt(i_k, z1), pt(i_i, z1))
            # faccia inferiore (-z): ordine invertito
            lines += _tri(pt(o_i, z0), pt(i_k, z0), pt(o_j, z0))
            lines += _tri(pt(o_i, z0), pt(i_i, z0), pt(i_k, z0))
    # parete esterna: normale radiale verso l'esterno
    for i in range(n):
        j = (i + 1) % n
        p0, p1 = pt(outer[i], z0), pt(outer[j], z0)
        p01, p11 = pt(outer[i], z1), pt(outer[j], z1)
        lines += _tri(p0, p1, p11)
        lines += _tri(p0, p11, p01)
    # parete del foro: normale verso il centro del foro (ordine invertito)
    if inner is not None:
        m = len(inner)
        for i in range(m):
            j = (i + 1) % m
            q0, q1 = pt(inner[i], z0), pt(inner[j], z0)
            q01, q11 = pt(inner[i], z1), pt(inner[j], z1)
            lines += _tri(q1, q0, q01)
            lines += _tri(q1, q01, q11)
    return lines


@dataclass
class CoasterParams:
    """Parametri del coaster 3D (misure in mm; foro di diametro hole,
    0 = assente, con centro a (hole_x_mm, hole_y_mm) dal centro del disco)."""

    text: str = ""          # testo (uppercased, font 5x7 di card3d)
    qr: str = ""            # contenuto QR (vuoto = nessun QR)
    diameter: float = 50.0  # diametro del disco
    thickness: float = 3.0  # spessore della base
    hole: float = 6.0       # diametro foro (0 = nessun foro)
    emboss: float = 1.0     # altezza del rilievo testo/QR sopra la base
    font: float = 5.0       # larghezza cella carattere (h = 7/5*font)
    qr_cell: float = 1.5    # lato modulo QR (solo se qr non vuoto)
    hole_x_mm: float = 0.0  # offset X del centro foro dal centro disco (mm)
    hole_y_mm: float = 0.0  # offset Y del centro foro dal centro disco (mm)


def _check_charset(s: str, campo: str) -> str:
    """Uppercase e verifica charset: ValueError col carattere in causa."""
    up = s.upper()
    for ch in up:
        if ch not in _CHARSET:
            raise ValueError(f"carattere non supportato in {campo}: {ch!r}")
    return up


@dataclass(frozen=True)
class _Layout:
    """Geometria del coaster condivisa dai builder (calcolata una volta sola).

    Stesso calcolo del builder combinato: r_out/r_hole/r_free in mm, dot lato
    cella del font 5x7, line_h altezza riga, text_w/qr_size/block_w/block_h
    dimensioni del blocco testo+QR, outer/inner i punti dei due anelli del
    disco (inner None se senza foro; anelli a 64 spigoli col foro spostato,
    concentrici a 72; inner CCW attorno a (hole_x, hole_y)).
    """

    text: str
    matrix: Optional[List[bytearray]]
    r_out: float
    r_hole: float
    r_free: float
    dot: float
    line_h: float
    text_w: float
    n: int
    qr_size: float
    block_w: float
    block_h: float
    outer: List[Tuple[float, float]]
    inner: Optional[List[Tuple[float, float]]]
    hole_x: float
    hole_y: float


def _check_hole_rect(hx: float, hy: float, r: float,
                     x0: float, y0: float, x1: float, y1: float) -> None:
    """ValueError se il cerchio del foro tocca o entra nel rettangolo del
    contenuto (distanza centro foro -> rettangolo <= raggio foro)."""
    px = max(x0, min(hx, x1))
    py = max(y0, min(hy, y1))
    if math.hypot(hx - px, hy - py) <= r + _EPS:
        raise ValueError(
            "foro sovrapposto al contenuto: sposta il foro con foro_x/foro_y")


def _layout(p: CoasterParams) -> _Layout:
    """Validazione parametri + layout, stesso calcolo di build_coaster_stl.

    Alza ValueError sugli stessi errori del builder combinato (parametri
    non validi, charset non supportato, QR troppo lungo, testo troppo lungo)
    e sul foro (anche il concentrico di default): ValueError("foro troppo
    vicino al bordo") se la parete tra foro e bordo scende sotto 1.5 mm,
    ValueError("foro sovrapposto al contenuto: sposta il foro con
    foro_x/foro_y") se il cerchio del foro tocca il box della riga di testo
    o il blocco QR (stessi rettangoli del layout dei rilievi).
    """
    for label, v in (("diameter", p.diameter), ("thickness", p.thickness),
                     ("emboss", p.emboss), ("font", p.font),
                     ("qr_cell", p.qr_cell)):
        if v <= 0:
            raise ValueError(f"{label} deve essere > 0")
    if p.hole < 0:
        raise ValueError("hole non puo' essere negativo")
    if p.hole >= p.diameter / 2.0:
        raise ValueError("hole deve essere < diameter/2 (o 0 per nessun foro)")
    text = _check_charset(p.text, "text")

    # --- matrice QR via segno (solo se qr non vuoto) ---
    matrix: Optional[List[bytearray]] = None
    if p.qr:
        try:
            matrix = segno.make(p.qr).matrix
        except Exception as e:
            # segno.DataOverflowError se il testo supera la capacita' max
            raise ValueError(f"testo QR troppo lungo: {e}") from e

    r_out = p.diameter / 2.0
    r_hole = p.hole / 2.0 if p.hole > 0 else 0.0
    r_free = r_out - 2.0

    # --- dimensioni del blocco testo+QR ---
    dot = p.font / 5.0               # lato di una cella della matrice
    line_h = 7.0 * dot               # altezza riga (7/5*font)
    text_w = len(text) * p.font if text else 0.0
    n = len(matrix) if matrix is not None else 0
    qr_size = (n + 2 * _QUIET) * p.qr_cell if n else 0.0
    block_w = text_w + qr_size
    block_h = max(line_h if text else 0.0, qr_size)
    if block_w > 0.0 or block_h > 0.0:
        # il blocco centrato sta nel cerchio di raggio r_free solo se
        # l'angolo piu' esterno (punto piu' lontano del blocco) e' dentro
        if math.hypot(block_w / 2.0, block_h / 2.0) > r_free + _EPS:
            raise ValueError("testo troppo lungo")

    # --- foro: centro a (hole_x_mm, hole_y_mm) dal centro del disco ---
    hx, hy = p.hole_x_mm, p.hole_y_mm
    if r_hole > 0.0:
        # parete minima tra foro e bordo del disco
        if math.hypot(hx, hy) + r_hole > r_out - _WALL_MIN + _EPS:
            raise ValueError("foro troppo vicino al bordo")
        # il foro non deve toccare i rilievi: box della riga di testo e
        # blocco QR (stessi rettangoli di _feature_boxes)
        bx0 = -block_w / 2.0
        if text:
            _check_hole_rect(hx, hy, r_hole, bx0, -line_h / 2.0,
                             bx0 + text_w, line_h / 2.0)
        if matrix is not None:
            _check_hole_rect(hx, hy, r_hole, bx0 + text_w, -qr_size / 2.0,
                             bx0 + text_w + qr_size, qr_size / 2.0)

    if r_hole > 0.0 and math.hypot(hx, hy) > _EPS:
        # foro spostato: disco e foro come 64-goni con lo stesso passo
        # angolare (stesso indice = stesso angolo attorno al proprio centro)
        outer = circle_points(0.0, 0.0, r_out, 64)
        inner = circle_points(hx, hy, r_hole, 64)
    else:
        # concentrico (o senza foro): 72-goni, output byte-identico
        outer = circle_points(0.0, 0.0, r_out)
        inner = circle_points(0.0, 0.0, r_hole) if r_hole > 0 else None
    return _Layout(text=text, matrix=matrix, r_out=r_out, r_hole=r_hole,
                   r_free=r_free, dot=dot, line_h=line_h, text_w=text_w,
                   n=n, qr_size=qr_size, block_w=block_w, block_h=block_h,
                   outer=outer, inner=inner, hole_x=hx, hole_y=hy)

def _feature_boxes(L: _Layout,
                   p: CoasterParams) -> List[Tuple[float, float, float, float]]:
    """Rettangoli (x0, y0, x1, y1) in mm dei rilievi, stesso layout di
    build_coaster_stl: prima i box del testo 5x7 (riga centrata nell'origine),
    poi i box dei moduli QR ON (quiet zone inclusa) alla destra del testo.
    Vuoto se non c'e' ne' testo ne' QR.
    """
    if not (L.block_w > 0.0 or L.block_h > 0.0):
        return []
    boxes: List[Tuple[float, float, float, float]] = []
    x0 = -L.block_w / 2.0
    if L.text:
        # riga di testo centrata verticalmente nell'origine
        ty1 = L.line_h / 2.0
        for i, ch in enumerate(L.text):
            glyph = FONT[ch]
            gx = x0 + i * p.font
            for r in range(7):
                bits = glyph[r]
                for c in range(5):
                    if bits & (1 << c):
                        bx = gx + c * L.dot
                        by1 = ty1 - r * L.dot
                        boxes.append((bx, by1 - L.dot, bx + L.dot, by1))
    if L.matrix is not None:
        # QR centrato verticalmente, alla destra del testo
        qx0 = x0 + L.text_w
        qy1 = L.qr_size / 2.0
        for row in range(L.n):
            mrow = L.matrix[row]
            for col in range(L.n):
                if not mrow[col]:
                    continue
                mx = qx0 + (_QUIET + col) * p.qr_cell
                my1 = qy1 - (_QUIET + row) * p.qr_cell
                boxes.append((mx, my1 - p.qr_cell, mx + p.qr_cell, my1))
    return boxes


def _feature_lines(L: _Layout, p: CoasterParams) -> List[str]:
    """Facet STL dei rilievi, stessa sequenza (riga per riga) di
    build_coaster_stl: ogni rettangolo di _feature_boxes e' un box estruso da
    z=thickness a z=thickness+emboss, scritto con box_lines di qr3d.
    """
    top = p.thickness + p.emboss
    lines: List[str] = []
    for bx0, by0, bx1, by1 in _feature_boxes(L, p):
        lines.extend(box_lines(bx0, by0, p.thickness, bx1, by1, top))
    return lines


def build_coaster_stl(p: CoasterParams) -> str:
    """Costruisce l'STL ASCII del coaster 3D dai parametri.

    Layout: disco centrato nell'origine con opz. foro il cui centro e' a
    (hole_x_mm, hole_y_mm) dal centro del disco (0,0 = concentrico); testo
    centrato e QR (quiet zone di 4 moduli) alla sua destra; il blocco
    testo+QR e' centrato nell'area libera di raggio diameter/2 - 2 mm,
    altrimenti ValueError("testo troppo lungo"); il foro sotto 1.5 mm di
    parete dal bordo o che tocca il contenuto e' un ValueError.
    """
    L = _layout(p)

    out: List[str] = ["solid orcaforge_coaster"]

    # --- base: disco (opz. anellato) da z=0 a z=thickness ---
    out.extend(_slab_lines(L.outer, L.inner, 0.0, p.thickness, (0.0, 0.0)))

    # --- rilievi sopra la base: testo (5x7) + QR alla destra ---
    out.extend(_feature_lines(L, p))

    out.append("endsolid orcaforge_coaster")
    return "\n".join(out) + "\n"

def build_coaster_split(p: CoasterParams) -> Tuple[str, str]:
    """Coaster in 2 STL ASCII separati per l'export multi-colore (3MF):
    (base_stl, features_stl). base = solo il disco (opz. anellato), z da 0 a
    thickness; features = solo i rilievi testo+QR, z da thickness a
    thickness+emboss. Stessa geometria di build_coaster_stl: la somma delle
    facet dei due file e' uguale al numero di facet dell'output combinato
    (features a 0 facet se non c'e' ne' testo ne' QR).
    """
    L = _layout(p)

    base: List[str] = ["solid orcaforge_coaster_base"]
    base.extend(_slab_lines(L.outer, L.inner, 0.0, p.thickness, (0.0, 0.0)))
    base.append("endsolid orcaforge_coaster_base")

    feats: List[str] = ["solid orcaforge_coaster_features"]
    feats.extend(_feature_lines(L, p))
    feats.append("endsolid orcaforge_coaster_features")

    return "\n".join(base) + "\n", "\n".join(feats) + "\n"


def _fill_rect(canvas: List[List[Tuple[int, int, int]]], size: int, ppm: int,
               x0: float, y0: float, x1: float, y1: float,
               color: Tuple[int, int, int]) -> None:
    """Colora i pixel il cui centro (in mm) sta nel rettangolo [x0,x1]x[y0,y1].

    Stessa mappa (px,py) -> mm di raster_coaster: x=(px-c)/ppm e y=(c-py)/ppm
    con c=(size-1)/2 (y verso l'alto, come il layout 3D).
    """
    cm = (size - 1) / 2.0
    px_lo = max(0, math.ceil(cm + x0 * ppm - _EPS))
    px_hi = min(size - 1, math.floor(cm + x1 * ppm + _EPS))
    py_lo = max(0, math.ceil(cm - y1 * ppm - _EPS))
    py_hi = min(size - 1, math.floor(cm - y0 * ppm + _EPS))
    if px_lo > px_hi or py_lo > py_hi:
        return
    for py in range(py_lo, py_hi + 1):
        row = canvas[py]
        for px in range(px_lo, px_hi + 1):
            row[px] = color


def _valid_color(name: str, col: Tuple[int, int, int]) -> None:
    """Colore del raster: tupla di 3 int 0..255 (bool esclusi), altrimenti
    ValueError."""
    if (not isinstance(col, tuple) or len(col) != 3 or
            not all(isinstance(v, int) and not isinstance(v, bool)
                    and 0 <= v <= 255 for v in col)):
        raise ValueError(f"{name} deve essere una tupla di 3 int 0..255")


def raster_coaster(p: CoasterParams,
                   base_color: Tuple[int, int, int],
                   feature_color: Tuple[int, int, int],
                   px_per_mm: int = 4
                   ) -> Tuple[List[List[Tuple[int, int, int]]], int, int]:
    """Canvas 2D a colori del coaster (modalita' piatta, senza rilievo).

    Quadrato di lato int(diameter * px_per_mm) pixel centrato sull'origine:
    fuori dal disco (255,255,255), dentro il disco base_color, testo e QR
    (stesso layout di build_coaster_stl) in feature_color; il foro (se
    presente, con centro a (hole_x_mm, hole_y_mm)) e' reso in (255,255,255):
    i rilievi si disegnano dopo il foro e non lo ricoprono perche' _layout
    vieta' ogni sovrapposizione. Testo e QR vuoti = solo il disco.
    Restituisce (canvas, w, h): canvas e' una lista di righe (indice y
    decrescente verso il basso) di tuple (r,g,b).
    """
    L = _layout(p)
    _valid_color("base_color", base_color)
    _valid_color("feature_color", feature_color)
    if px_per_mm <= 0:
        raise ValueError("px_per_mm deve essere > 0")

    white = (255, 255, 255)
    size = max(1, int(p.diameter * px_per_mm))
    cm = (size - 1) / 2.0
    r_out2 = L.r_out * L.r_out
    r_hole2 = L.r_hole * L.r_hole
    hx, hy = L.hole_x, L.hole_y
    canvas: List[List[Tuple[int, int, int]]] = []
    for py in range(size):
        ym = (cm - py) / px_per_mm
        row = [white] * size
        for px in range(size):
            xm = (px - cm) / px_per_mm
            d2 = xm * xm + ym * ym
            if d2 <= r_out2 + _EPS:
                if (r_hole2 > 0.0 and
                        (xm - hx) * (xm - hx) + (ym - hy) * (ym - hy)
                        <= r_hole2 + _EPS):
                    continue  # foro (centro hx, hy) -> bianco
                row[px] = base_color
        canvas.append(row)

    # rilievi: stessi rettangoli del layout 3D, colorati in feature_color
    for bx0, by0, bx1, by1 in _feature_boxes(L, p):
        _fill_rect(canvas, size, px_per_mm, bx0, by0, bx1, by1, feature_color)

    return canvas, size, size