"""Bounding box di un file STL (ascii o binary), in pure python.

Usata dall'import progetto per le dimensioni di un modello 3D FDM: calcola
(width_mm, depth_mm, height_mm) come (max-min) per asse, leggendo i soli
vertici. Nessuna dipendenza:
- ASCII: scan riga per riga (in streaming) con una regex sui "vertex x y z".
- BINARY: 80-byte header + uint32 n_facets + 50 byte/facet; i vertici stanno
  agli offset 12/24/36 di ogni facet (3 float32 ciascuno). La validazione
  della dimensione (total == 84 + 50*n_facets) segue is_binary_stl.

Ritorna (width, depth, height) in mm, o None se il file e' malformato
(nessun vertice, dimensione incoerente): non solleva mai eccezioni.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Optional, Tuple

# Vertice STL ascii: "vertex <x> <y> <z>" (decimale o notazione scientifica).
_VERTEX = re.compile(
    r"vertex\s+(-?[\d.]+(?:[eE][+-]?\d+)?)\s+"
    r"(-?[\d.]+(?:[eE][+-]?\d+)?)\s+"
    r"(-?[\d.]+(?:[eE][+-]?\d+)?)"
)

# STL binary: header (80 byte) + uint32 n_facets (4) + 50 byte per facet.
_BIN_HEADER = 80
_BIN_FACET = 50
# Offset (byte) dei 3 vertici dentro una facet binary (dopo la normal da 12B).
_VERT_OFFSETS = (12, 24, 36)


def _bbox_from_stream_ascii(f) -> Optional[Tuple[float, float, float]]:
    """Bounding box da uno stream di STL ascii (riga per riga)."""
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    found = False
    for raw in f:
        for mx, my, mz in _VERTEX.findall(raw):
            x, y, z = float(mx), float(my), float(mz)
            found = True
            if x < min_x: min_x = x
            if y < min_y: min_y = y
            if z < min_z: min_z = z
            if x > max_x: max_x = x
            if y > max_y: max_y = y
            if z > max_z: max_z = z
    if not found:
        return None
    return (max_x - min_x, max_y - min_y, max_z - min_z)


def _bbox_binary(p: Path, n_facets: int) -> Optional[Tuple[float, float, float]]:
    """Bounding box da STL binary (lettura a blocchi di 50 byte)."""
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    with open(p, "rb") as f:
        f.seek(_BIN_HEADER + 4)  # salta header (80) + uint32 n_facets (4)
        for _ in range(n_facets):
            block = f.read(_BIN_FACET)
            if len(block) < _BIN_FACET:
                return None
            for off in _VERT_OFFSETS:
                x, y, z = struct.unpack_from("<3f", block, off)
                if x < min_x: min_x = x
                if y < min_y: min_y = y
                if z < min_z: min_z = z
                if x > max_x: max_x = x
                if y > max_y: max_y = y
                if z > max_z: max_z = z
    if min_x == float("inf"):
        return None
    return (max_x - min_x, max_y - min_y, max_z - min_z)


def stl_bbox(path) -> Optional[Tuple[float, float, float]]:
    """Bounding box (width, depth, height) in mm di un file STL.

    Rileva il formato (binary se la dimensione coincide con 84 + 50*n_facets,
    come is_binary_stl) e legge i vertici in streaming. Ritorna None se il
    file e' malformato o non contiene vertici (mai eccezione).
    """
    p = Path(path)
    try:
        size = p.stat().st_size
        with open(p, "rb") as f:
            head = f.read(4)
        if len(head) == 4:
            n_facets = struct.unpack("<I", head)[0]
            if size == _BIN_HEADER + 4 + _BIN_FACET * n_facets:
                return _bbox_binary(p, n_facets)
    except (OSError, struct.error):
        return None
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            return _bbox_from_stream_ascii(f)
    except OSError:
        return None