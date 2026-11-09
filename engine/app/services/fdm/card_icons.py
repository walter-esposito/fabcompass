"""Icone di riga per il biglietto FDM: forme Material Symbols raster.

Il generatore di biglietto (card3d) accetta, per ogni riga aggiuntiva,
un'icona piccola opzionale (componenti icon_name/align della tupla
(text, size_mm[, icona, align])); questo modulo fornisce 7 icone
derivate da Material Symbols di Google (path SVG reali in viewbox
24x24, rasterizzati con fill even-odd in griglia bool 48x48, riga 0 =
lato alto): telefono (phone), email, casa (home), palazzo (business),
globo (public), stella (star) e posizione (place). rasterize_icon porta
la griglia interna alla dimensione n richiesta (default 28, come
decode_icon_b64): maggioranza per n < 48, copia esatta per n = 48,
nearest-neighbor per n > 48. svg_icon_grid converte un SVG caricato in
griglia 28x28 per l'import di icone custom. Nessuna dipendenza esterna
(solo stdlib), output deterministico.
"""

from __future__ import annotations

import bisect
import math
import re
from typing import Dict, List, Optional, Tuple

# Convenzione: spazio icona 24x24, riga 0 della griglia = ALTO (y = 0).
_BOX = 24.0              # lato del quadrato di spazio icona
_R = 48                  # risoluzione del raster interno (griglia 48x48)
_ICON_GRID_DEFAULT = 28  # lato della griglia raster (come decode_icon_b64)

# Campionamento dei comandi curvi del parser (punti per segmento,
# escluso sempre il punto di partenza, incluso il punto finale).
_CUBIC_SAMPLES = 16   # C/S: Bezier cubica
_QUAD_SAMPLES = 12    # Q/T: Bezier quadratica
_ARC_SAMPLES = 24     # A: arco (parametrizzazione standard SVG)

# Icone Material Symbols (fonte Google, fetch 2026-11-09): nome
# italiano -> (path d SVG in viewbox 24x24, URL della sorgente).
# Si usa SOLO il path reale: il bounding-box "M0 0h24v24H0z" presente
# nel sorgente Material (in stella ce ne sono due) non e' copiato e
# non va rasterizzato.
_MATERIAL: Dict[str, Tuple[str, str]] = {
    "telefono": (
        "M6.62 10.79c1.44 2.83 3.76 5.14 6.59 6.59l2.2-2.2c.27-.27.67-.36 1.02-.24 1.12.37 2.33.57 3.57.57.55 0 1 .45 1 1V20c0 .55-.45 1-1 1-9.39 0-17-7.61-17-17 0-.55.45-1 1-1h3.5c.55 0 1 .45 1 1 0 1.25.2 2.45.57 3.57.11.35.03.74-.25 1.02l-2.2 2.2z",
        "https://raw.githubusercontent.com/google/material-design-icons/master/src/communication/phone/materialicons/24px.svg",
    ),
    "email": (
        "M20 4H4c-1.1 0-1.99.9-1.99 2L2 18c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 4l-8 5-8-5V6l8 5 8-5v2z",
        "https://raw.githubusercontent.com/google/material-design-icons/master/src/communication/email/materialicons/24px.svg",
    ),
    "casa": (
        "M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z",
        "https://raw.githubusercontent.com/google/material-design-icons/master/src/action/home/materialicons/24px.svg",
    ),
    "palazzo": (
        "M12 7V3H2v18h20V7H12zM6 19H4v-2h2v2zm0-4H4v-2h2v2zm0-4H4V9h2v2zm0-4H4V5h2v2zm4 12H8v-2h2v2zm0-4H8v-2h2v2zm0-4H8V9h2v2zm0-4H8V5h2v2zm10 12h-8v-2h2v-2h-2v-2h2v-2h-2V9h8v10zm-2-8h-2v2h2v-2zm0 4h-2v2h2v-2z",
        "https://raw.githubusercontent.com/google/material-design-icons/master/src/communication/business/materialicons/24px.svg",
    ),
    "globo": (
        "M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-1 17.93c-3.95-.49-7-3.85-7-7.93 0-.62.08-1.21.21-1.79L9 15v1c0 1.1.9 2 2 2v1.93zm6.9-2.54c-.26-.81-1-1.39-1.9-1.39h-1v-3c0-.55-.45-1-1-1H8v-2h2c.55 0 1-.45 1-1V7h2c1.1 0 2-.9 2-2v-.41c2.93 1.19 5 4.06 5 7.41 0 2.08-.8 3.97-2.1 5.39z",
        "https://raw.githubusercontent.com/google/material-design-icons/master/src/social/public/materialicons/24px.svg",
    ),
    "stella": (
        "M12 17.27 18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z",
        "https://raw.githubusercontent.com/google/material-design-icons/master/src/toggle/star/materialicons/24px.svg",
    ),
    "posizione": (
        "M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5c-1.38 0-2.5-1.12-2.5-2.5s1.12-2.5 2.5-2.5 2.5 1.12 2.5 2.5-1.12 2.5-2.5 2.5z",
        "https://raw.githubusercontent.com/google/material-design-icons/master/src/maps/place/materialicons/24px.svg",
    ),
}

# --- Parser path SVG ------------------------------------------------------

# Lettere dei comandi path supportati (maiuscole assolute, minuscole
# relative) e numero di argomenti di ciascun comando (Z: 0).
_CMD_KEYS = "MmLlHhVvCcSsQqTtAaZz"
_CMD_ARITY = {
    "M": 2, "L": 2, "H": 1, "V": 1,
    "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0,
}

# Numero SVG: segno opzionale, cifre con punto eventuale, punto
# iniziale (".5"), notazione scientifica eventuale.
_NUM_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


def _tokenize(d: str) -> List[Tuple[str, object]]:
    """Tokenizza la stringa d: numeri e comandi M..Z.

    Un meno seguito da cifra o punto apre un numero nuovo; i separatori
    sono spazi, tab, a capo e virgola. Restituisce la lista di
    ("cmd", letter) e ("num", float). ValueError con la posizione se
    c'e' un carattere non valido.
    """
    toks: List[Tuple[str, object]] = []
    i = 0
    n = len(d)
    while i < n:
        ch = d[i]
        if ch in " \t\r\n,":
            i += 1
            continue
        if ch in _CMD_KEYS:
            toks.append(("cmd", ch))
            i += 1
            continue
        m = _NUM_RE.match(d, i)
        if m is None:
            raise ValueError(
                f"path SVG: carattere non valido {ch!r} a posizione {i}")
        toks.append(("num", float(m.group(0))))
        i = m.end()
    return toks


def _groups(toks: List[Tuple[str, object]]) -> List[Tuple[str, List[float]]]:
    """Accoppia ogni comando con gli argomenti che lo seguono.

    La ripetizione implicita degli argomenti (es. "L12 3 2 12" = L
    ripetuto) resta in un unico gruppo; un comando subito seguito da un
    altro comando ha la lista vuota.
    """
    groups: List[Tuple[str, List[float]]] = []
    cur_cmd: Optional[str] = None
    args: List[float] = []
    for kind, val in toks:
        if kind == "cmd":
            if cur_cmd is not None:
                groups.append((cur_cmd, args))
            cur_cmd = val
            args = []
        else:
            args.append(val)
    if cur_cmd is not None:
        groups.append((cur_cmd, args))
    return groups


def _parse_path(d: str) -> List[List[Tuple[float, float]]]:
    """Converte un path d SVG in sottopercorsi chiusi di punti.

    I punti sono (x, y) assoluti nello spazio 24x24 del path. Gestiti:
    comandi relativi, ripetizioni implicite degli argomenti, controlli
    riflessi di S/T; C con 16 campioni, S con il controllo implicito
    riflesso, Q con 12 campioni, T con il controllo riflesso, A con la
    conversione al centro e 24 campioni per arco. Ogni sottopercorso e'
    trattato come chiuso (ultimo punto -> primo).
    """
    cur: Tuple[float, float] = (0.0, 0.0)
    start: Tuple[float, float] = (0.0, 0.0)
    subs: List[List[Tuple[float, float]]] = []
    open_sub: List[Tuple[float, float]] = []
    last_cubic: Tuple[float, float] = (0.0, 0.0)  # ultimo controllo C/S
    last_quad: Tuple[float, float] = (0.0, 0.0)   # ultimo controllo Q/T
    last_kind = ""                                 # "c", "q" o ""

    def _ensure_open() -> None:
        nonlocal open_sub
        if not open_sub:
            open_sub = [cur]
            subs.append(open_sub)

    for cmd, args in _groups(_tokenize(d)):
        c = cmd.upper()
        rel = cmd != c
        if c == "Z":
            open_sub = []
            cur = start
            last_kind = ""
            continue
        if c == "M":
            for p in range(0, len(args) - 1, 2):
                if rel:
                    x = args[p] + cur[0]
                    y = args[p + 1] + cur[1]
                else:
                    x = args[p]
                    y = args[p + 1]
                cur = (x, y)
                if p == 0:
                    start = cur
                    open_sub = [cur]
                    subs.append(open_sub)
                else:
                    _ensure_open()
                    open_sub.append(cur)
            last_kind = ""
            continue
        if c in ("L", "H", "V"):
            step = 2 if c == "L" else 1
            for p in range(0, len(args) - (len(args) % step), step):
                if c == "L":
                    if rel:
                        x = args[p] + cur[0]
                        y = args[p + 1] + cur[1]
                    else:
                        x = args[p]
                        y = args[p + 1]
                elif c == "H":
                    x = args[p] + cur[0] if rel else args[p]
                    y = cur[1]
                else:
                    x = cur[0]
                    y = args[p] + cur[1] if rel else args[p]
                cur = (x, y)
                _ensure_open()
                open_sub.append(cur)
            last_kind = ""
            continue
        if c == "C":
            for p in range(0, len(args) - 5, 6):
                if rel:
                    c1 = (args[p] + cur[0], args[p + 1] + cur[1])
                    c2 = (args[p + 2] + cur[0], args[p + 3] + cur[1])
                    end = (args[p + 4] + cur[0], args[p + 5] + cur[1])
                else:
                    c1 = (args[p], args[p + 1])
                    c2 = (args[p + 2], args[p + 3])
                    end = (args[p + 4], args[p + 5])
                _ensure_open()
                open_sub.extend(_cubic_pts(cur, c1, c2, end))
                cur = end
                last_cubic = c2
                last_kind = "c"
            continue
        if c == "S":
            for p in range(0, len(args) - 3, 4):
                if rel:
                    c2 = (args[p] + cur[0], args[p + 1] + cur[1])
                    end = (args[p + 2] + cur[0], args[p + 3] + cur[1])
                else:
                    c2 = (args[p], args[p + 1])
                    end = (args[p + 2], args[p + 3])
                if last_kind == "c":
                    c1 = (2.0 * cur[0] - last_cubic[0],
                          2.0 * cur[1] - last_cubic[1])
                else:
                    c1 = cur
                _ensure_open()
                open_sub.extend(_cubic_pts(cur, c1, c2, end))
                cur = end
                last_cubic = c2
                last_kind = "c"
            continue
        if c == "Q":
            for p in range(0, len(args) - 3, 4):
                if rel:
                    ctr = (args[p] + cur[0], args[p + 1] + cur[1])
                    end = (args[p + 2] + cur[0], args[p + 3] + cur[1])
                else:
                    ctr = (args[p], args[p + 1])
                    end = (args[p + 2], args[p + 3])
                _ensure_open()
                open_sub.extend(_quad_pts(cur, ctr, end))
                cur = end
                last_quad = ctr
                last_kind = "q"
            continue
        if c == "T":
            for p in range(0, len(args) - 1, 2):
                if rel:
                    end = (args[p] + cur[0], args[p + 1] + cur[1])
                else:
                    end = (args[p], args[p + 1])
                if last_kind == "q":
                    ctr = (2.0 * cur[0] - last_quad[0],
                           2.0 * cur[1] - last_quad[1])
                else:
                    ctr = cur
                _ensure_open()
                open_sub.extend(_quad_pts(cur, ctr, end))
                cur = end
                last_quad = ctr
                last_kind = "q"
            continue
        if c == "A":
            for p in range(0, len(args) - 6, 7):
                rx = args[p]
                ry = args[p + 1]
                phi = args[p + 2]
                large = args[p + 3] != 0.0
                sweep = args[p + 4] != 0.0
                if rel:
                    end = (args[p + 5] + cur[0], args[p + 6] + cur[1])
                else:
                    end = (args[p + 5], args[p + 6])
                _ensure_open()
                open_sub.extend(
                    _arc_pts(cur, end, rx, ry, phi, large, sweep))
                cur = end
                last_kind = ""
            continue
        raise ValueError(f"path SVG: comando non supportato {cmd!r}")
    return subs


def _cubic_pts(p0: Tuple[float, float], p1: Tuple[float, float],
               p2: Tuple[float, float], p3: Tuple[float, float],
               samples: int = _CUBIC_SAMPLES) -> List[Tuple[float, float]]:
    """Campioni di una Bezier cubica (de Casteljau in forma chiusa)."""
    out: List[Tuple[float, float]] = []
    for i in range(1, samples + 1):
        t = i / samples
        a = 1.0 - t
        x = (a * a * a * p0[0] + 3.0 * a * a * t * p1[0]
             + 3.0 * a * t * t * p2[0] + t * t * t * p3[0])
        y = (a * a * a * p0[1] + 3.0 * a * a * t * p1[1]
             + 3.0 * a * t * t * p2[1] + t * t * t * p3[1])
        out.append((x, y))
    return out


def _quad_pts(p0: Tuple[float, float], p1: Tuple[float, float],
              p2: Tuple[float, float],
              samples: int = _QUAD_SAMPLES) -> List[Tuple[float, float]]:
    """Campioni di una Bezier quadratica (de Casteljau in forma
    chiusa)."""
    out: List[Tuple[float, float]] = []
    for i in range(1, samples + 1):
        t = i / samples
        a = 1.0 - t
        x = a * a * p0[0] + 2.0 * a * t * p1[0] + t * t * p2[0]
        y = a * a * p0[1] + 2.0 * a * t * p1[1] + t * t * p2[1]
        out.append((x, y))
    return out


def _arc_pts(p0: Tuple[float, float], p1: Tuple[float, float],
             rx: float, ry: float, phi_deg: float, large: bool,
             sweep: bool,
             samples: int = _ARC_SAMPLES) -> List[Tuple[float, float]]:
    """Campioni di un arco SVG: conversione al centro (F.6.5/F.6.6) e
    parametrizzazione standard con large-arc, sweep e phi. Se rx o ry
    e' zero l'arco degrada nel segmento fino al punto finale."""
    x0, y0 = p0
    x1, y1 = p1
    rx = abs(float(rx))
    ry = abs(float(ry))
    if rx == 0.0 or ry == 0.0:
        return [(x1, y1)]
    phi = math.radians(phi_deg)
    cp = math.cos(phi)
    sp = math.sin(phi)
    # Punto medio ruotato nel sistema degli assi dell'ellisse.
    dx = (x0 - x1) / 2.0
    dy = (y0 - y1) / 2.0
    x1p = cp * dx + sp * dy
    y1p = -sp * dx + cp * dy
    # Correzione dei raggi se il punto medio e' fuori dall'ellisse.
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1.0:
        s = math.sqrt(lam)
        rx *= s
        ry *= s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    if den == 0.0:
        return [(x1, y1)]
    co = math.sqrt(max(0.0, num / den))
    if large != sweep:
        co = -co
    cxp = co * rx * y1p / ry
    cyp = -co * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x0 + x1) / 2.0
    cy = sp * cxp + cp * cyp + (y0 + y1) / 2.0

    def _ang(ax: float, ay: float, bx: float, by: float) -> float:
        # Angolo (radiani, [0, 2*PI)) dal vettore a al vettore b.
        return math.atan2(ax * by - ay * bx,
                           ax * bx + ay * by) % (2.0 * math.pi)

    vx = (x1p - cxp) / rx
    vy = (y1p - cyp) / ry
    wx = (-x1p - cxp) / rx
    wy = (-y1p - cyp) / ry
    theta1 = _ang(1.0, 0.0, vx, vy)
    delta = _ang(vx, vy, wx, wy)
    if not large:
        delta = -delta
    if sweep and delta < 0.0:
        delta += 2.0 * math.pi
    elif not sweep and delta > 0.0:
        delta -= 2.0 * math.pi
    out: List[Tuple[float, float]] = []
    for i in range(1, samples + 1):
        th = theta1 + delta * (i / samples)
        ct = math.cos(th)
        st = math.sin(th)
        out.append((cx + rx * ct * cp - ry * st * sp,
                    cy + rx * ct * sp + ry * st * cp))
    return out


# --- Raster even-odd -------------------------------------------------------


def _evenodd_grid(polys: List[List[Tuple[float, float]]],
                  n: int) -> List[List[bool]]:
    """Griglia bool n x n con fill even-odd (scanline, campione al
    centro della cella).

    Ogni sottopercorso e' chiuso (ultimo punto -> primo). Per la riga r
    (0..n-1) la scanline e' y = (r + 0.5) * 24 / n; per ogni bordo
    (p0, p1) con (y0 < y) != (y1 < y) si calcola
    x = x0 + (y - y0) * (x1 - x0) / (y1 - y0); ordinate le x, la cella
    (r, c) e' ON se (c + 0.5) * 24 / n ricade in un intervallo
    [x pari, x dispari) (chiuso a sinistra, aperto a destra).
    """
    edges: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
    for pts in polys:
        m = len(pts)
        if m < 2:
            continue
        for k in range(m):
            edges.append((pts[k], pts[(k + 1) % m]))
    grid: List[List[bool]] = []
    for r in range(n):
        y = (r + 0.5) * _BOX / n
        xs: List[float] = []
        for (x0, y0), (x1, y1) in edges:
            if (y0 < y) != (y1 < y):
                xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
        xs.sort()
        row: List[bool] = []
        for c in range(n):
            xc = (c + 0.5) * _BOX / n
            row.append(bisect.bisect_right(xs, xc) % 2 == 1)
        grid.append(row)
    return grid


# Raster 48x48 di ogni icona, costruito a import-time dai path Material
# (parser + fill even-odd); riga 0 = lato alto, True = materiale.
_GRID_SRC: Dict[str, List[List[bool]]] = {
    name: _evenodd_grid(_parse_path(path), _R)
    for name, (path, _src) in _MATERIAL.items()
}

# API pubblica (stesse convenzioni della versione precedente).
ICON_GRID: Dict[str, List[List[bool]]] = _GRID_SRC
ICON_NAMES: Tuple[str, ...] = tuple(sorted(ICON_GRID))


def _majority(src: List[List[bool]], n: int) -> List[List[bool]]:
    """Griglia n x n per maggioranza da una sorgente 48x48 (n < 48).

    Per la cella target (r, c) la regione sorgente e' i in
    [floor(r*48/n), floor((r+1)*48/n)) e j analogo; la cella e' ON se
    on*2 >= tot.
    """
    out: List[List[bool]] = []
    for r in range(n):
        i0 = (r * _R) // n
        i1 = ((r + 1) * _R) // n
        row: List[bool] = []
        for c in range(n):
            j0 = (c * _R) // n
            j1 = ((c + 1) * _R) // n
            tot = 0
            on = 0
            for i in range(i0, i1):
                srow = src[i]
                for j in range(j0, j1):
                    tot += 1
                    if srow[j]:
                        on += 1
            row.append(on * 2 >= tot)
        out.append(row)
    return out


def _nearest(src: List[List[bool]], n: int) -> List[List[bool]]:
    """Griglia n x n nearest-neighbor da una sorgente 48x48 (n > 48).

    La cella target (r, c) copia la sorgente (i, j) con
    i = min(47, (48*r)//n) e j analogo.
    """
    return [
        [src[min(_R - 1, (_R * r) // n)][min(_R - 1, (_R * c) // n)]
        for c in range(n)]
        for r in range(n)
    ]


def rasterize_icon(name: str, n: int = _ICON_GRID_DEFAULT) -> List[List[bool]]:
    """L'icona alla griglia n x n (default 28, come decode_icon_b64).

    n == 48: copia esatta del raster interno. n < 48: maggioranza
    sulla regione sorgente (ON se on*2 >= tot). n > 48:
    nearest-neighbor. ValueError se name non e' str o e' sconosciuto
    (messaggio con i nomi validi) o se n non e' un int nel range 8..96.
    """
    if not isinstance(name, str):
        raise ValueError("icona: nome deve essere str")
    src = ICON_GRID.get(name)
    if src is None:
        raise ValueError(
            f"icona sconosciuta: {name!r} (validi: {', '.join(ICON_NAMES)})")
    if not isinstance(n, int) or isinstance(n, bool) or not (8 <= n <= 96):
        raise ValueError("n deve essere int nel range 8..96")
    if n == _R:
        return [row[:] for row in src]
    if n < _R:
        return _majority(src, n)
    return _nearest(src, n)


# --- Import icone custom in SVG (griglia 28x28) ---------------------------

_TAG_SVG_RE = re.compile(r"<svg\b[^>]*>", re.IGNORECASE)
_VIEWBOX_RE = re.compile(
    r"""(?<![A-Za-z0-9_-])viewbox\s*=\s*(?:"([^"]*)"|'([^']*)')""",
    re.IGNORECASE)
_PATH_TAG_RE = re.compile(r"<path\b[^>]*>", re.IGNORECASE)
_D_ATTR_RE = re.compile(
    r"""(?<![A-Za-z0-9_-])d\s*=\s*(?:"([^"]*)"|'([^']*)')""",
    re.IGNORECASE)
_FILL_ATTR_RE = re.compile(
    r"""(?<![A-Za-z0-9_-])fill\s*=\s*(?:"([^"]*)"|'([^']*)')""",
    re.IGNORECASE)
_FLOATS_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


def svg_icon_grid(svg_text: str) -> List[List[bool]]:
    """Griglia 28x28 da un SVG caricato (import di icone custom).

    Si usano i tag path con attributo d (anche multilinea, virgolette
    singola o doppia): sono scartati i tag con fill="none" (attributo
    nel tag, case-insensitive). Le coordinate sono portate dal viewBox
    a 24x24 (x24 = (x - vx) / vsw * 24, y24 = (y - vy) / vsh * 24);
    senza viewBox valido si usa il bbox dei path. L'immagine e'
    adattata con margine 5% preservando l'aspetto e centrata nel
    quadrato 24x24, poi rasterizzata 48x48 con fill even-odd e ridotta
    a 28x28 con la stessa regola di maggioranza di rasterize_icon.
    ValueError("svg non valido: manca il tag svg") se il testo non
    contiene <svg>; ValueError("svg non valido: nessun path trovato")
    se nessun path d resta dopo lo scarto di fill="none";
    ValueError("icona SVG degenerata (area zero)") se il bbox ha
    larghezza o altezza <= 0.01.
    """
    if not isinstance(svg_text, str):
        raise ValueError("svg non valido: testo deve essere str")
    if "<svg" not in svg_text.lower():
        raise ValueError("svg non valido: manca il tag svg")
    mtag = _TAG_SVG_RE.search(svg_text)
    if mtag is None:
        raise ValueError("svg non valido: manca il tag svg")
    viewbox: Optional[Tuple[float, float, float, float]] = None
    mv = _VIEWBOX_RE.search(mtag.group(0))
    if mv is not None:
        raw = mv.group(1) if mv.group(1) is not None else mv.group(2)
        nums = _FLOATS_RE.findall(raw)
        if len(nums) == 4:
            vx0, vy0, vw, vh = (float(v) for v in nums)
            if vw > 0.0 and vh > 0.0:
                viewbox = (vx0, vy0, vw, vh)
    ds: List[str] = []
    for tag in _PATH_TAG_RE.findall(svg_text):
        mf = _FILL_ATTR_RE.search(tag)
        if mf is not None:
            fval = mf.group(1) if mf.group(1) is not None else mf.group(2)
            if fval.strip().lower() == "none":
                continue
        md = _D_ATTR_RE.search(tag)
        if md is not None:
            dval = md.group(1) if md.group(1) is not None else md.group(2)
            if dval.strip():
                ds.append(dval)
    if not ds:
        raise ValueError("svg non valido: nessun path trovato")
    polys: List[List[Tuple[float, float]]] = []
    for dval in ds:
        polys.extend(_parse_path(dval))
    raw_pts = [pt for pts in polys for pt in pts]
    if not raw_pts:
        raise ValueError("svg non valido: nessun path trovato")
    if viewbox is None:
        vx = min(pt[0] for pt in raw_pts)
        vy = min(pt[1] for pt in raw_pts)
        vw = max(pt[0] for pt in raw_pts) - vx
        vh = max(pt[1] for pt in raw_pts) - vy
        if vw <= 0.01 or vh <= 0.01:
            raise ValueError("icona SVG degenerata (area zero)")
        viewbox = (vx, vy, vw, vh)
    vx, vy, vw, vh = viewbox
    polys24 = [[((x - vx) / vw * _BOX, (y - vy) / vh * _BOX)
                for (x, y) in poly]
               for poly in polys]
    flat24 = [pt for poly in polys24 for pt in poly]
    minx = min(pt[0] for pt in flat24)
    maxx = max(pt[0] for pt in flat24)
    miny = min(pt[1] for pt in flat24)
    maxy = max(pt[1] for pt in flat24)
    bw = maxx - minx
    bh = maxy - miny
    if bw <= 0.01 or bh <= 0.01:
        raise ValueError("icona SVG degenerata (area zero)")
    # Fit con margine 5% (quadrato utile 24*0.9), aspetto preservato,
    # centrato nel quadrato 24x24.
    scale = (_BOX * 0.9) / max(bw, bh)
    ox = (_BOX - bw * scale) / 2.0 - minx * scale
    oy = (_BOX - bh * scale) / 2.0 - miny * scale
    fit = [[(x * scale + ox, y * scale + oy) for (x, y) in poly]
           for poly in polys24]
    return _majority(_evenodd_grid(fit, _R), _ICON_GRID_DEFAULT)