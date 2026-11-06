"""Test png_read FDM: reader PNG 8-bit in puro Python (struct + zlib).

Verifica l'API pubblica di app.services.fdm.png_read (read_png +
downsample_lum): round-trip col writer color_export.write_png (RGB 8-bit),
decodifica RGBA/gray+alpha con alpha applicato (alpha < 128 -> 0, altrimenti
luminanza scalata), downsampling n x n a media d'area (on = media >= 128) e
ValueError per PNG non supportati (magia errata, interlacciato, 16 bit,
palette, CRC errato, IDAT incoerente con IHDR).

Si esegue da engine/ con:  python -m pytest tests/test_fdm_png_read.py -q
(Offline e veloce; stile e convenzioni come tests/test_fdm_card3d.py.)
"""

import os
import struct
import sys
import zlib

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.fdm.color_export import write_png
from app.services.fdm.png_read import downsample_lum, read_png

_MAGIC = b"\x89PNG\r\n\x1a\n"


def _chunk(tag: bytes, data: bytes) -> bytes:
    """Un chunk PNG: len + tag + dati + CRC32(tag+dati)."""
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def _png(w: int, h: int, depth: int, ctype: int, interlace: int,
         raw_rows: bytes, magic: bytes = _MAGIC) -> bytes:
    """PNG artesiano: IHDR + IDAT (righe raw gia' filtrate) + IEND."""
    ihdr = struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, interlace)
    return (magic + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(raw_rows, 9))
            + _chunk(b"IEND", b""))


def _raw_rgb(rows) -> bytes:
    """Righe RGB 8-bit con filtro 0 (1 byte filtro per riga)."""
    raw = bytearray()
    for row in rows:
        raw.append(0)
        for px in row:
            raw += bytes(px)
    return bytes(raw)


# --- round-trip col writer color_export.write_png (RGB, colortype 2) ---

def test_roundtrip_grigio_2x2():
    # "grigio" come RGB (r=g=b): la luminanza deve restare invariata
    px = [[(10, 10, 10), (200, 200, 200)],
          [(255, 255, 255), (0, 0, 0)]]
    lum, w, h = read_png(write_png(px, 2, 2))
    assert (w, h) == (2, 2)
    assert lum == [[10, 200], [255, 0]]


def test_roundtrip_rgb_3x4():
    px = [[(255, 0, 0), (0, 255, 0), (0, 0, 255)],
          [(255, 255, 255), (128, 128, 128), (0, 0, 0)],
          [(255, 255, 0), (0, 255, 255), (255, 0, 255)],
          [(1, 2, 3), (4, 5, 6), (7, 8, 9)]]
    lum, w, h = read_png(write_png(px, 3, 4))
    assert (w, h) == (3, 4)
    # luminanza = (77*r + 150*g + 29*b) >> 8
    assert lum[0][0] == (255 * 77) >> 8          # rosso puro -> 76
    assert lum[0][0] == 76
    assert lum[0][1] == (255 * 150) >> 8         # verde puro -> 149
    assert lum[0][2] == (255 * 29) >> 8          # blu puro -> 28
    assert lum[1][0] == 255                      # bianco
    assert lum[1][1] == 128                      # grigio medio
    assert lum[1][2] == 0                        # nero


# --- alpha: gray+alpha (type 4) e RGBA (type 6), artesani ---

def test_gray_alpha_2x2():
    # righe raw: filtro 0 + (luminanza, alpha) per pixel
    rows = [
        [(100, 255), (100, 127)],
        [(100, 128), (100, 0)],
    ]
    raw = bytearray()
    for row in rows:
        raw.append(0)
        for (l, a) in row:
            raw += bytes((l, a))
    lum, w, h = read_png(_png(2, 2, 8, 4, 0, bytes(raw)))
    assert (w, h) == (2, 2)
    assert lum == [[100, 0], [(100 * 128 + 127) // 255, 0]]


def test_rgba_3x4_alpha():
    w, h = 3, 4
    rows = [
        [(200, 10, 10, 255), (200, 10, 10, 127), (200, 10, 10, 0)],
        [(0, 255, 0, 200), (0, 255, 0, 128), (0, 255, 0, 100)],
        [(255, 255, 255, 255)] * 3,
        [(0, 0, 0, 255)] * 3,
    ]
    raw = bytearray()
    for row in rows:
        raw.append(0)
        for (r, g, b, a) in row:
            raw += bytes((r, g, b, a))
    lum, pw, ph = read_png(_png(w, h, 8, 6, 0, bytes(raw)))
    assert (pw, ph) == (w, h)
    # alpha < 128 -> 0 (sfondo)
    assert lum[0][1] == 0
    assert lum[0][2] == 0
    assert lum[1][2] == 0
    # alpha >= 128: luminanza scalata per alpha
    red = (200 * 77 + 10 * 150 + 10 * 29) >> 8
    assert lum[0][0] == red                       # alpha 255 -> invariata
    green = (255 * 150) >> 8
    assert lum[1][0] == (green * 200 + 127) // 255
    assert lum[1][1] == (green * 128 + 127) // 255
    assert lum[2][0] == 255
    assert lum[3][0] == 0

# --- ValueError: PNG non validi (artesian i) ---

def test_valueerror_non_png():
    # magia errata: rilevata subito (prima di ogni parse dei chunk)
    with pytest.raises(ValueError, match="magia"):
        read_png(b"NON-UN-PNG-MADE-UP-BYTES-012345")
    # solo la magia e nulla dopo: PNG tronco
    with pytest.raises(ValueError):
        read_png(b"\x89PNG\r\n\x1a\n")


def test_valueerror_interlacciato():
    # flag interlace=1 in IHDR: il controllo precede l'analisi dei dati
    data = _png(2, 1, 8, 2, 1, zlib.compress(b"\x00" * 7))
    with pytest.raises(ValueError, match="interlacciato"):
        read_png(data)


def test_valueerror_16bit():
    data = _png(1, 1, 16, 0, 0, zlib.compress(b"\x00\x00\x00"))
    with pytest.raises(ValueError, match="bit depth"):
        read_png(data)


def test_valueerror_palette():
    # color type 3 (palette): non supportato
    data = _png(1, 1, 8, 3, 0, zlib.compress(b"\x00\x00"))
    with pytest.raises(ValueError, match="colortype"):
        read_png(data)


def test_valueerror_crc_erro():
    good = write_png([[(1, 2, 3)]], 1, 1)
    bad = bytearray(good)
    bad[-1] ^= 0xFF  # corrompi il CRC dell'ultimo chunk (IEND)
    with pytest.raises(ValueError, match="CRC"):
        read_png(bytes(bad))


def test_valueerror_idat_ingrandimento():
    # IHDR 2x2 ma IDAT con i dati di una sola riga
    raw = bytes([0, 1, 2, 3, 0, 4, 5, 6])
    data = _png(2, 2, 8, 2, 0, raw)
    with pytest.raises(ValueError, match="dimensioni"):
        read_png(data)

# --- downsample_lum: griglia n x n a media d'area ---

def test_downsample_soglia():
    # media d'area >= 128 -> on
    pixels = [[0, 255], [255, 0]]       # media 127.5 -> off
    assert downsample_lum(pixels, 2, 2, 1) == [[False]]
    pixels = [[2, 255], [255, 0]]       # media 128 -> on
    assert downsample_lum(pixels, 2, 2, 1) == [[True]]


def test_downsample_quadranti():
    pixels = [[200, 0], [0, 0]]
    assert downsample_lum(pixels, 2, 2, 2) == [[True, False],
                                               [False, False]]


def test_downsample_griglia_28x28():
    pixels = [[100] * 8 for _ in range(8)]
    g = downsample_lum(pixels, 8, 8, 28)
    assert len(g) == 28 and all(len(r) == 28 for r in g)
    assert all(v is False for r in g for v in r)  # 100 < 128
    pixels = [[200] * 8 for _ in range(8)]
    g = downsample_lum(pixels, 8, 8, 28)
    assert all(v is True for r in g for v in r)   # 200 >= 128


def test_downsample_sorgente_piu_piccola():
    # 4x4 -> 28x28: ogni pixel si estende sulle 7x7 celle che copre
    pixels = [[255] * 4 for _ in range(4)]
    g = downsample_lum(pixels, 4, 4, 28)
    assert all(v is True for r in g for v in r)
    pixels = [[0] * 4 for _ in range(4)]
    g = downsample_lum(pixels, 4, 4, 28)
    assert all(v is False for r in g for v in r)


def test_downsample_n_non_valido():
    with pytest.raises(ValueError):
        downsample_lum([[1]], 1, 1, 0)
    with pytest.raises(ValueError):
        downsample_lum([[1]], 1, 1, True)  # bool escluso