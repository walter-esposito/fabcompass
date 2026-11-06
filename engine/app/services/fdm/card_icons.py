"""Icone di riga per il biglietto FDM: glifi 12x12 a matrice originali.

Il generatore di biglietto (card3d) accetta, per ogni riga aggiuntiva,
un'icona piccola opzionale (componenti icon_name/align della tupla
(text, size_mm[, icona, align])); questo modulo fornisce 7 glifi
originali disegnati a mano su griglia bool 12x12 (1 = materiale, riga 0
= lato alto): telefono (cornetto), email (busta), casa, palazzo
(edificio con finestre), globo (cerchio con meridiani), stella (a 5
punte) e posizione (pin). rasterize_icon upscaala il glifo 12x12 alla
griglia n x n richiesta (default 28, come decode_icon_b64) col
nearest-neighbor: la cella target (r, c) copia la sorgente
(12*r // n, 12*c // n). Nessuna dipendenza esterna, output
deterministico.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

# Ogni glifo: 12 righe da 12 caratteri ('1' = materiale, '.' = vuoto),
# riga 0 = lato alto. Glifi originali disegnati a mano (nessuna
# sorgente esterna).
_GRID_SRC: Dict[str, Tuple[str, ...]] = {
    "telefono": (
        "111......111",
        "11111...1111",
        "1111111.1111",
        ".11111.1111.",
        "..1111111...",
        "...11111....",
        "....111.....",
        "....1111....",
        ".....11111..",
        "......111111",
        ".......11111",
        "........1111",
    ),
    "email": (
        "111111111111",
        "1..........1",
        "11........11",
        "111......111",
        "1111....1111",
        "11111..11111",
        "111111111111",
        "1..........1",
        "1..........1",
        "1..........1",
        "1..........1",
        "111111111111",
    ),
    "casa": (
        ".....11.....",
        "....1111....",
        "...111111...",
        "..11111111..",
        ".1111111111.",
        "111111111111",
        "1..........1",
        "1..........1",
        "1..........1",
        "1.....11....",
        "1.....11....",
        "111111111111",
    ),
    "palazzo": (
        "111111111111",
        "1..........1",
        "1.11....11.1",
        "1.11....11.1",
        "1..........1",
        "1.11....11.1",
        "1.11....11.1",
        "1..........1",
        "1.11....11.1",
        "1.11....11.1",
        "1..........1",
        "111111111111",
    ),
    "globo": (
        "....1111....",
        "..11111111..",
        ".11..11..11.",
        "11...11...11",
        "11...11...11",
        "111111111111",
        "111111111111",
        "11...11...11",
        "11...11...11",
        ".11..11..11.",
        "..11111111..",
        "....1111....",
    ),
    "stella": (
        ".....1......",
        "....11......",
        "...111......",
        ".111111.....",
        ".111111111..",
        "...111111...",
        "...11111....",
        "...11111....",
        "...1...1....",
        "..1.....1...",
        "............",
        "............",
    ),
    "posizione": (
        "...111111...",
        "..11111111..",
        ".1111111111.",
        "111.....111.",
        "11........11",
        "11........11",
        ".1........1.",
        ".1........1.",
        "..1......1..",
        "...1....1...",
        "....1111....",
        ".....11.....",
    ),
}


def _from_rows(rows: Tuple[str, ...]) -> List[List[bool]]:
    """Da righe di '1'/'.' a griglia bool 12x12 (larga esattamente 12)."""
    out: List[List[bool]] = []
    for i, row in enumerate(rows):
        if len(row) != 12:
            raise ValueError(f"icona: riga {i} non larga 12")
        out.append([ch == "1" for ch in row])
    return out


# nome -> griglia bool 12x12 (riga 0 = lato alto, True = materiale)
ICON_GRID: Dict[str, List[List[bool]]] = {
    name: _from_rows(rows) for name, rows in _GRID_SRC.items()
}

# nomi validi (ordinati; per i messaggi di errore)
ICON_NAMES: Tuple[str, ...] = tuple(sorted(ICON_GRID))

_ICON_N = 12           # lato della griglia sorgente
_ICON_GRID_DEFAULT = 28  # lato della griglia raster (come decode_icon_b64)


def rasterize_icon(name: str, n: int = _ICON_GRID_DEFAULT) -> List[List[bool]]:
    """Il glifo 12x12 upscaalato nearest-neighbor alla griglia n x n.

    La cella target (r, c) copia la sorgente (_ICON_N*r // n,
    _ICON_N*c // n): deterministico e senza dipendenze esterne; per
    n = 12 ritorna una copia identica del glifo. ValueError se name non
    e' str, se e' sconosciuto, se la griglia sorgente e' vuota o se n
    non e' un int >= 1.
    """
    if not isinstance(name, str):
        raise ValueError("icona: nome deve essere str")
    src = ICON_GRID.get(name)
    if src is None:
        raise ValueError(
            f"icona sconosciuta: {name!r} (validi: {', '.join(ICON_NAMES)})")
    if not src or not src[0]:
        raise ValueError("icona: griglia vuota")
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise ValueError("n deve essere int >= 1")
    s = len(src)
    return [[src[s * r // n][s * c // n] for c in range(n)]
            for r in range(n)]