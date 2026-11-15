"""Miniature del G-code (quelle che la stampante mostra sullo schermo).

OrcaSlicer da riga di comando NON disegna le miniature (servirebbe una
finestra OpenGL): il G-code esce con "; thumbnails = 48x48/PNG, 300x300/PNG"
nella configurazione ma senza nessun blocco "; thumbnail begin". La
Snapmaker U1 (e ogni stampante Klipper/Moonraker) mostra allora
un'immagine qualsiasi al posto del pezzo.

Qui la miniatura si disegna dal G-code stesso: i tratti di estrusione del
PEZZO (senza torre di spurgo, skirt, linee di avvio) proiettati in una
vista dall'alto inclinata, col colore vero di ogni filamento
(filament_colour), piu' chiari in alto e con i bordi scuriti, su sfondo
trasparente. Le misure e i formati sono quelli chiesti dal profilo
(riga "; thumbnails ="); il blocco va dopo "; HEADER_BLOCK_END" nello
stesso formato di OrcaSlicer, cosi' Moonraker lo estrae in .thumbs/.

Mai bloccante: se qualcosa va storto il G-code resta com'era.
"""
from __future__ import annotations

import base64
import io
import math
import os
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

_WORD = re.compile(r"([XYZEGMT])(-?(?:\d+\.?\d*|\.\d+))")
_FEATURE = re.compile(r"^\s*;\s*(?:TYPE|FEATURE)\s*:\s*(.+?)\s*$")
_AUX = frozenset({"custom", "prime tower", "wipe tower", "skirt", "brim",
                  "skirt/brim", "purge", "flush", "wipe"})
_SIZE = re.compile(r"(\d+)\s*x\s*(\d+)(?:\s*/\s*([A-Za-z]+))?")
_FORMATS = {"PNG": "PNG", "JPG": "JPEG", "JPEG": "JPEG"}
_DEFAULT_COLOR = (0xE0, 0xE0, 0xE0)
_MAX_SAMPLES = 6_000_000
_WORK = 640            # lato del disegno di lavoro (poi ridotto)


def requested_sizes(spec: str) -> List[Tuple[int, int, str]]:
    """"48x48/PNG, 300x300/PNG" -> [(48, 48, "PNG"), (300, 300, "PNG")].
    Formati non disegnabili (QOI, COLPIC...) saltati."""
    out = []
    for w, h, fmt in _SIZE.findall(spec or ""):
        fmt = (fmt or "PNG").upper()
        if fmt in _FORMATS and 0 < int(w) <= 1024 and 0 < int(h) <= 1024:
            out.append((int(w), int(h), fmt))
    return out


def _hex(c: str) -> Tuple[int, int, int]:
    c = c.strip().lstrip("#")
    if len(c) >= 6:
        try:
            return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        except ValueError:
            pass
    return _DEFAULT_COLOR


def read_gcode(path: Union[str, Path]):
    """-> (segmenti Nx7 [x0,y0,z0,x1,y1,z1,tool], colori, spec miniature,
    gia' con miniature?)."""
    segs: List[Tuple[float, ...]] = []
    colors: List[Tuple[int, int, int]] = []
    spec = ""
    has_thumb = False
    x = y = z = e_abs = 0.0
    e_rel = False
    rel = False
    tool = 0
    aux = False
    with Path(path).open("r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            if raw.startswith(";"):
                cm = _FEATURE.match(raw)
                if cm:
                    aux = cm.group(1).strip().lower() in _AUX
                elif raw.startswith("; thumbnails ="):
                    spec = raw.split("=", 1)[1]
                elif raw.startswith("; filament_colour ="):
                    colors = [_hex(c) for c in raw.split("=", 1)[1].split(";")]
                elif "thumbnail begin" in raw or "thumbnail_JPG begin" in raw:
                    has_thumb = True
                continue
            line = raw.split(";", 1)[0].strip()
            if not line:
                continue
            c0 = line[0]
            if c0 == "T":
                try:
                    tool = int(line[1:].split()[0])
                except (ValueError, IndexError):
                    pass
                continue
            if c0 not in "GM":
                continue
            v = {k: float(n) for k, n in _WORD.findall(line)}
            g, m = v.get("G"), v.get("M")
            if m is not None:
                if m in (82.0, 83.0):
                    e_rel = m == 83.0
                continue
            if g in (90.0, 91.0):
                rel = g == 91.0
                continue
            if g == 92.0:
                if "E" in v:
                    e_abs = v["E"]
                continue
            if g not in (0.0, 1.0, 2.0, 3.0):
                continue
            if rel:
                nx, ny, nz = x + v.get("X", 0.0), y + v.get("Y", 0.0), z + v.get("Z", 0.0)
            else:
                nx, ny, nz = v.get("X", x), v.get("Y", y), v.get("Z", z)
            de = 0.0
            if "E" in v:
                de = v["E"] if e_rel else v["E"] - e_abs
                e_abs = e_abs + v["E"] if e_rel else v["E"]
            if de > 1e-9 and not aux and (nx != x or ny != y):
                segs.append((x, y, z, nx, ny, nz, tool))
            x, y, z = nx, ny, nz
    arr = np.array(segs, dtype=np.float64) if segs else np.zeros((0, 7))
    return arr, colors, spec, has_thumb


def _view(elev_deg: float, azim_deg: float = -35.0):
    """Base della camera: (destra, su, verso l'osservatore) nello spazio
    pezzo (X destra, Y in fondo, Z in alto). Si guarda dal davanti
    inclinati di elev gradi sopra l'orizzonte."""
    a, e = math.radians(azim_deg), math.radians(elev_deg)
    fwd = np.array([math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), -math.sin(e)])
    right = np.cross(fwd, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    return right, up, -fwd


def render(segs: np.ndarray, colors: Sequence[Tuple[int, int, int]],
           width: int, height: int):
    """Immagine RGBA del pezzo (Pillow), sfondo trasparente."""
    from PIL import Image

    if len(segs) == 0:
        raise ValueError("nessuna estrusione da disegnare")
    p0, p1 = segs[:, 0:3], segs[:, 3:6]
    lo = np.minimum(p0.min(0), p1.min(0))
    hi = np.maximum(p0.max(0), p1.max(0))
    ext = hi - lo
    foot = max(ext[0], ext[1], 1e-3)
    # pezzi bassi (portachiavi, biglietti): quasi dall'alto, per leggere le
    # scritte; pezzi alti: vista 3/4
    flat_part = ext[2] < 0.25 * foot
    elev, azim = (60.0, 0.0) if flat_part else (35.0, -35.0)
    right, up, toward = _view(elev, azim)
    c = (lo + hi) / 2

    def proj(p):
        q = p - c
        return q @ right, q @ up, q @ toward

    # area occupata in vista (angoli del box)
    corners = np.array([[lo[0] if i & 1 else hi[0], lo[1] if i & 2 else hi[1],
                         lo[2] if i & 4 else hi[2]] for i in range(8)])
    cu, cv, _ = proj(corners)
    span_u, span_v = max(cu.max() - cu.min(), 1e-3), max(cv.max() - cv.min(), 1e-3)
    aspect = width / height
    work = min(_WORK, 2 * max(width, height))      # 2x poi ridotto
    W = work if aspect >= 1 else max(8, int(work * aspect))
    H = max(8, int(round(W / aspect)))
    scale = 0.9 * min(W / span_u, H / span_v)         # pixel per mm
    mid_u, mid_v = (cu.max() + cu.min()) / 2, (cv.max() + cv.min()) / 2

    # campioni lungo ogni tratto (passo ~0,6 pixel), con tetto
    lens = np.linalg.norm(p1[:, :2] - p0[:, :2], axis=1)
    step_mm = 0.6 / scale
    n = np.maximum(1, np.ceil(lens / step_mm)).astype(np.int64)
    if n.sum() > _MAX_SAMPLES:
        n = np.maximum(1, (n * (_MAX_SAMPLES / n.sum())).astype(np.int64))
    idx = np.repeat(np.arange(len(segs)), n)
    start = np.repeat(np.cumsum(n) - n, n)
    t = (np.arange(idx.size) - start + 0.5) / n[idx]
    pts = p0[idx] + (p1[idx] - p0[idx]) * t[:, None]
    tools = segs[idx, 6].astype(np.int64)

    u, v, d = proj(pts)
    px = np.round((u - mid_u) * scale + W / 2).astype(np.int64)
    py = np.round(H / 2 - (v - mid_v) * scale).astype(np.int64)
    # spessore del filo (~0,45 mm) in pixel: macchie quadrate
    r = max(0, int(round(0.45 * scale / 2)))
    offs = [(dx, dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1)] or [(0, 0)]

    pal = np.array(list(colors) or [_DEFAULT_COLOR], dtype=np.float64)
    base = pal[np.clip(tools, 0, len(pal) - 1)]
    zr = max(ext[2], 1e-3)
    shade = 0.62 + 0.38 * ((pts[:, 2] - lo[2]) / zr)
    rgb = np.clip(base * shade[:, None], 0, 255)

    # z-buffer: per ogni pixel vince il campione piu' vicino. Si tiene il
    # massimo di profondita' per pixel (np.maximum.at) e poi il colore del
    # campione che lo raggiunge.
    depth = np.full(H * W, -np.inf)
    flats, ds = [], []
    for dx, dy in offs:
        qx, qy = px + dx, py + dy
        ok = (qx >= 0) & (qx < W) & (qy >= 0) & (qy < H)
        flats.append(np.where(ok, qy * W + qx, -1))
        ds.append(d)
    flat = np.concatenate(flats)
    dd = np.concatenate(ds)
    src = np.tile(np.arange(len(d)), len(offs))
    ok = flat >= 0
    flat, dd, src = flat[ok], dd[ok], src[ok]
    np.maximum.at(depth, flat, dd)
    win = dd >= depth[flat]
    img = np.zeros((H * W, 3))
    img[flat[win]] = rgb[src[win]]

    filled = np.isfinite(depth)
    dimg = np.where(filled, depth, np.nan).reshape(H, W)
    # bordi: salto di profondita' verso un vicino -> piu' scuro
    edge = np.zeros((H, W), bool)
    thr = max(0.35, 1.2 / scale)
    for sh in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        nb = np.roll(dimg, sh, axis=(0, 1))
        with np.errstate(invalid="ignore"):
            edge |= (nb - dimg) > thr
    edge &= filled.reshape(H, W)
    rgb_img = img.reshape(H, W, 3)
    rgb_img[edge] *= 0.6
    alpha = np.where(filled.reshape(H, W), 255, 0)
    rgba = np.dstack([rgb_img, alpha]).astype(np.uint8)
    im = Image.fromarray(rgba, "RGBA")
    out = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    k = min(width / W, height / H)
    small = im.resize((max(1, int(W * k)), max(1, int(H * k))), Image.LANCZOS)
    out.paste(small, ((width - small.width) // 2, (height - small.height) // 2))
    return out


def encode(im, fmt: str) -> bytes:
    buf = io.BytesIO()
    if _FORMATS[fmt] == "JPEG":
        from PIL import Image
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[3])
        bg.save(buf, "JPEG", quality=90)
    else:
        im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def thumbnail_block(images: Sequence[Tuple[int, int, str, bytes]]) -> str:
    """Blocco commenti nel formato di OrcaSlicer (GCodeThumbnails)."""
    parts = ["; THUMBNAIL_BLOCK_START\n"]
    for w, h, fmt, data in images:
        b64 = base64.b64encode(data).decode("ascii")
        tag = "thumbnail" if fmt == "PNG" else "thumbnail_JPG"
        parts.append(f";\n; {tag} begin {w}x{h} {len(b64)}\n")
        for i in range(0, len(b64), 78):
            parts.append(f"; {b64[i:i + 78]}\n")
        parts.append(f"; {tag} end\n")
    parts.append(";\n; THUMBNAIL_BLOCK_END\n\n")
    return "".join(parts)


def add_thumbnails(gcode_path: Union[str, Path],
                   default_spec: str = "48x48/PNG, 300x300/PNG") -> Optional[List[Tuple[int, int]]]:
    """Disegna e inserisce le miniature nel G-code (riscritto sul posto).
    Ritorna le misure inserite, None se non c'era niente da fare."""
    path = Path(gcode_path)
    segs, colors, spec, has_thumb = read_gcode(path)
    sizes = requested_sizes(spec) if spec.strip() else requested_sizes(default_spec)
    if has_thumb or not sizes or len(segs) == 0:
        return None
    images = [(w, h, fmt, encode(render(segs, colors, w, h), fmt)) for w, h, fmt in sizes]
    block = thumbnail_block(images).encode("ascii")
    tmp = path.with_name(path.name + ".thumb.tmp")
    with path.open("rb") as src, tmp.open("wb") as dst:
        head = []
        inserted = False
        for _ in range(200):           # l'intestazione e' all'inizio
            line = src.readline()
            if not line:
                break
            head.append(line)
            if line.startswith(b"; HEADER_BLOCK_END"):
                dst.write(b"".join(head))
                nxt = src.readline()
                if nxt.strip():
                    dst.write(b"\n" + block + nxt)
                else:
                    dst.write(nxt + block)
                inserted = True
                break
        if not inserted:              # niente intestazione: in cima
            dst.write(block)
            dst.write(b"".join(head))
        shutil.copyfileobj(src, dst, 1 << 20)
    os.replace(tmp, path)
    return [(w, h) for w, h, _ in sizes]


def safe_add_thumbnails(gcode_path: Union[str, Path]) -> Optional[List[Tuple[int, int]]]:
    try:
        return add_thumbnails(gcode_path)
    except Exception:  # la miniatura non deve mai far fallire la stampa
        try:
            Path(str(gcode_path) + ".thumb.tmp").unlink(missing_ok=True)
        except OSError:
            pass
        return None
