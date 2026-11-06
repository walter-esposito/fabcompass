"""Reader PNG 8-bit in puro Python (solo struct + zlib, codice 100% originale).

Uso: decodifica delle immagini caricate per l'icona laterale della card FDM
(card3d.decode_icon_b64). Supporta SOLO: 8 bit, non interlacciato, color
type 0 (grigio), 2 (RGB), 4 (grigio+alpha), 6 (RGBA), compressione deflate,
filtri riga 0-4 (il writer color_export.write_png usa sempre filtro 0).

Output: luminanza 0..255 in riga-major (alto->basso) con alpha gia'
applicato: alpha < 128 -> 0 (sfondo), altrimenti luminanza scalata per
alpha (alpha = 255 -> luminanza invariata).

Alza ValueError per: non-PNG (magia errata), immagine interlacciata, bit
depth diverso da 8, color type non supportato (es. 3 palette), CRC chunk
errato, dimensioni IDAT incoerenti con IHDR.
"""

from __future__ import annotations

import math
import struct
import zlib
from typing import List, Tuple

# --- costanti PNG (originali, dalla spec PNG) ---
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
# color type -> canali per pixel
_CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}


def _chunk(data: bytes, pos: int) -> Tuple[bytes, bytes, int]:
    """Chunk PNG alla posizione pos: ritorna (tag, payload, pos_finale).

    Alza ValueError se il chunk e' tronco o il CRC32 non combacia.
    """
    if len(data) - pos < 4:
        raise ValueError("PNG tronco: lunghezza chunk mancante")
    (clen,) = struct.unpack(">I", data[pos:pos + 4])
    end = pos + 8 + clen + 4
    if len(data) < end:
        raise ValueError("PNG tronco: chunk incompleto")
    tag = data[pos + 4:pos + 8]
    payload = data[pos + 8:pos + 8 + clen]
    crc = struct.unpack(">I", data[end - 4:end])[0]
    if crc != (zlib.crc32(tag + payload) & 0xFFFFFFFF):
        raise ValueError(f"CRC errato nel chunk {tag!r}")
    return tag, payload, end


def _unfilter(raw: bytes, w: int, h: int, nch: int) -> List[bytearray]:
    """Rimuove i filtri per riga: ritorna h righe di w*nch byte."""
    stride = w * nch
    if len(raw) != h * (stride + 1):
        raise ValueError("IDAT: dimensioni incoerenti con IHDR")
    rows: List[bytearray] = []
    prev = bytearray(stride)
    off = 0
    for _ in range(h):
        ft = raw[off]
        line = bytearray(raw[off + 1:off + 1 + stride])
        off += stride + 1
        if ft == 0:      # None
            pass
        elif ft == 1:    # Sub: + sinistra
            for i in range(nch, stride):
                line[i] = (line[i] + line[i - nch]) & 0xFF
        elif ft == 2:    # Up: + sopra
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:    # Average: + (sx + sopra) / 2
            for i in range(stride):
                left = line[i - nch] if i >= nch else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ft == 4:    # Paeth: + paeth(sx, sopra, sx-sopra)
            for i in range(stride):
                a = line[i - nch] if i >= nch else 0
                b = prev[i]
                c = prev[i - nch] if i >= nch else 0
                p = a + b - c
                pa = abs(p - a)
                pb = abs(p - b)
                pc = abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else \
                     (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        else:
            raise ValueError(f"filtro PNG non valido: {ft}")
        rows.append(line)
        prev = line
    return rows


def read_png(data: bytes) -> Tuple[List[List[int]], int, int]:
    """Decodifica un PNG 8-bit (color type 0/2/4/6): (luminanza, w, h).

    luminanza: h righe di w int (0..255) in riga-major (alto->basso) con
    alpha gia' applicato (alpha < 128 -> 0, altrimenti lum*alpha/255
    arrotondato). Chunk ignoti (gAMA, tEXt, ...) sono ignorati; palette
    (type 3) non supportata.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("PNG: dati non binari")
    data = bytes(data)
    if len(data) < len(_PNG_MAGIC) or data[:len(_PNG_MAGIC)] != _PNG_MAGIC:
        raise ValueError("non e' un PNG (magia non valida)")

    pos = len(_PNG_MAGIC)
    ihdr: bytes = b""
    idat = bytearray()
    iend = False
    while not iend:
        tag, payload, pos = _chunk(data, pos)
        if tag == b"IHDR":
            if ihdr:
                raise ValueError("IHDR duplicato")
            ihdr = payload
        elif tag == b"IDAT":
            idat += payload
        elif tag == b"IEND":
            iend = True
        # altri chunk (PLTE, tRNS, gAMA, tEXt...): ignorati

    if not ihdr:
        raise ValueError("PNG senza chunk IHDR")
    if len(ihdr) != 13:
        raise ValueError("IHDR: lunghezza non valida (13 byte attesi)")
    w, h, depth, ctype, comp, _filt, interlace = \
        struct.unpack(">IIBBBBB", ihdr)
    if w < 1 or h < 1:
        raise ValueError("IHDR: dimensioni non valide")
    if interlace != 0:
        raise ValueError("PNG interlacciato non supportato")
    if depth != 8:
        raise ValueError("bit depth != 8 non supportato")
    if ctype not in _CHANNELS:
        raise ValueError(
            f"colortype non supportato: {ctype} (solo 0, 2, 4, 6)")
    if comp != 0:
        raise ValueError("compressione non deflate non supportata")

    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as e:
        raise ValueError(f"IDAT non valido: {e}") from e

    nch = _CHANNELS[ctype]
    rows = _unfilter(raw, w, h, nch)

    lum_out: List[List[int]] = []
    for line in rows:
        out_row = [0] * w
        for x in range(w):
            i = x * nch
            if ctype == 0:
                lum, a = line[i], 255
            elif ctype == 2:
                lum = (line[i] * 77 + line[i + 1] * 150
                       + line[i + 2] * 29) >> 8
                a = 255
            elif ctype == 4:
                lum, a = line[i], line[i + 1]
            else:  # ctype == 6
                lum = (line[i] * 77 + line[i + 1] * 150
                       + line[i + 2] * 29) >> 8
                a = line[i + 3]
            if a < 128:
                out_row[x] = 0
            else:
                out_row[x] = (lum * a + 127) // 255
        lum_out.append(out_row)
    return lum_out, w, h


def downsample_lum(pixels: List[List[int]], w: int, h: int,
                   n: int) -> List[List[bool]]:
    """Riduce la griglia di luminanza a una griglia bool n x n (on/off).

    La cella (gy, gx) della griglia copre l'area frazionaria
    [gx*w/n, (gx+1)*w/n) x [gy*h/n, (gy+1)*h/n) in coordinate sorgente: e'
    on se la media delle luminanze pesata per l'area di sovrapposizione di
    ogni pixel e' >= 128 (media d'area, valida anche se la sorgente e'
    piu' piccola della griglia: ogni pixel si estende sulle celle che
    copre). n deve essere int >= 1.
    """
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise ValueError("n deve essere int >= 1")
    if not isinstance(w, int) or isinstance(w, bool) or w < 1:
        raise ValueError("w deve essere int >= 1")
    if not isinstance(h, int) or isinstance(h, bool) or h < 1:
        raise ValueError("h deve essere int >= 1")
    if len(pixels) != h:
        raise ValueError("dimensioni incoerenti tra pixels e h")
    for row in pixels:
        if len(row) != w:
            raise ValueError("dimensioni incoerenti tra pixels e w")

    grid: List[List[bool]] = []
    for gy in range(n):
        y0 = gy * h / n
        y1 = (gy + 1) * h / n
        y_lo = int(y0)
        y_hi = int(math.ceil(y1)) - 1
        row_out: List[bool] = []
        for gx in range(n):
            x0 = gx * w / n
            x1 = (gx + 1) * w / n
            x_lo = int(x0)
            x_hi = int(math.ceil(x1)) - 1
            s = 0.0
            a = 0.0
            for sy in range(max(0, y_lo), min(y_hi, h - 1) + 1):
                oy = min(y1, sy + 1.0) - max(y0, float(sy))
                if oy <= 0.0:
                    continue
                row = pixels[sy]
                for sx in range(max(0, x_lo), min(x_hi, w - 1) + 1):
                    ox = min(x1, sx + 1.0) - max(x0, float(sx))
                    if ox <= 0.0:
                        continue
                    s += row[sx] * ox * oy
                    a += ox * oy
            row_out.append(s / a >= 128.0 if a > 0.0 else False)
        grid.append(row_out)
    return grid