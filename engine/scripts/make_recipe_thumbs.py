"""Miniature delle schede "Cosa vuoi realizzare?" della Guida (2026-11-21).

Le immagini sono fatte dai generatori di FabCompass stessi (niente foto di
terzi): stampa 3D = render 3D dei pezzi a colori, laser e CNC = anteprima
del lavoro sul legno. Le "foto" di partenza (gatto, paesaggio, attrezzi)
sono disegni fatti qui.

Uso (da engine/):  .venv/Scripts/python.exe scripts/make_recipe_thumbs.py
Scrive frontend/public/recipes/<id>.webp (480 x 300).
"""

from __future__ import annotations

import base64
import io
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services.laser import boxgen  # noqa: E402

OUT = ROOT.parent / "frontend" / "public" / "recipes"
W, H = 480, 300
SS = 2                                   # supersampling del render 3D
client = TestClient(app)

BG = {"fdm": ((44, 36, 72), (24, 22, 38)), "laser": ((70, 34, 22), (30, 20, 18)),
      "cnc": ((18, 58, 66), (14, 26, 32)), "all": ((40, 46, 60), (20, 24, 32))}


# ============================================================ sfondi e posa

def background(process: str) -> Image.Image:
    a, b = BG[process]
    y = np.linspace(0, 1, H)[:, None]
    x = np.linspace(0, 1, W)[None, :]
    t = np.clip(0.65 * y + 0.35 * x, 0, 1)[..., None]
    rgb = np.array(a) * (1 - t) + np.array(b) * t
    # alone chiaro dietro al pezzo
    r = np.hypot((x - 0.5) * 1.6, (y - 0.48) * 1.0)[..., None]
    rgb = rgb + 38 * np.clip(1 - r, 0, 1) ** 2
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")


def place(img: Image.Image, process: str, pad: int = 22, shadow: bool = True) -> Image.Image:
    bg = background(process)
    img = img.convert("RGBA")
    k = min((W - 2 * pad) / img.width, (H - 2 * pad) / img.height)
    img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    x, y = (W - img.width) // 2, (H - img.height) // 2
    if shadow:
        sh = Image.new("RGBA", bg.size, (0, 0, 0, 0))
        a = img.split()[3].point(lambda v: int(v * 0.55))
        sh.paste((0, 0, 0, 255), (x + 8, y + 10), a)
        sh = sh.filter(ImageFilter.GaussianBlur(9))
        bg = Image.alpha_composite(bg.convert("RGBA"), sh)
    bg = bg.convert("RGBA")
    bg.alpha_composite(img, (x, y))
    return bg.convert("RGB")


def rounded(img: Image.Image, r: int = 14) -> Image.Image:
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, img.width - 1, img.height - 1], r, fill=255)
    out = img.convert("RGBA")
    out.putalpha(m)
    return out


# ============================================================ render 3D

def load_stl(b64: str) -> np.ndarray:
    import trimesh
    m = trimesh.load(io.BytesIO(base64.b64decode(b64)), file_type="stl", force="mesh")
    return np.asarray(m.triangles, np.float64)


def hexrgb(h: str) -> tuple:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def render3d(parts: list, az: float = -32, el: float = 34, glow: bool = False,
             out_size: tuple = (W, H)) -> Image.Image:
    """parts: [(triangoli (n,3,3), (r,g,b))] -> immagine RGBA (sfondo
    trasparente). Proiezione ortografica, luce di Lambert, z-buffer per
    pixel. glow: lampada accesa (parete sottile = chiara, come la
    litofania vista con la luce dentro)."""
    tris_all, cols = [], []
    for pi, (tris, col) in enumerate(parts):
        tris_all.append(tris)
        c = np.repeat(np.array(col, np.float64)[None, :], len(tris), 0)
        if glow and pi == 0:
            # litofania accesa: conta lo SPESSORE della parete (il rilievo
            # puo' stare dentro o fuori): sottile = luce calda, spessa = scura
            cx, cy = tris[..., 0].mean(), tris[..., 1].mean()
            r = np.hypot(tris[..., 0] - cx, tris[..., 1] - cy).mean(1)
            th = np.arctan2(tris[..., 1].mean(1) - cy, tris[..., 0].mean(1) - cx)
            zz = tris[..., 2].mean(1)
            nt, nz = 240, 120
            it = np.clip(((th + np.pi) / (2 * np.pi) * nt).astype(int), 0, nt - 1)
            iz = np.clip(((zz - zz.min()) / max(np.ptp(zz), 1e-6) * nz).astype(int), 0, nz - 1)
            rmax = np.full((nt, nz), -np.inf)
            rmin = np.full((nt, nz), np.inf)
            np.maximum.at(rmax, (it, iz), r)
            np.minimum.at(rmin, (it, iz), r)
            thick = (rmax - rmin)[it, iz]
            good = np.isfinite(thick)
            lo, hi = np.percentile(thick[good], 3), np.percentile(thick[good], 97)
            tt = np.clip((thick - lo) / max(hi - lo, 1e-6), 0, 1)
            tt = np.where(good, tt, 1.0)[:, None] ** 0.9
            c = np.array([255, 222, 150]) * (1 - tt) + np.array([92, 52, 30]) * tt
        cols.append(c)
    T = np.concatenate(tris_all)
    Ccol = np.concatenate(cols)
    T = T - T.reshape(-1, 3).mean(0)
    a, e = math.radians(az), math.radians(el)
    Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    P = T @ Rz.T
    x, y, z = P[..., 0], P[..., 1], P[..., 2]
    sx = x
    sy = z * math.cos(e) + y * math.sin(e)
    depth = y * math.cos(e) - z * math.sin(e)
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    nl = np.linalg.norm(n, axis=1)
    ok = nl > 1e-12
    n[ok] /= nl[ok, None]
    light = np.array([-0.45, -0.55, 0.75])
    light /= np.linalg.norm(light)
    lam = np.abs(n @ light)
    shade = 0.4 + 0.6 * lam
    if glow:                     # la luce viene da dentro: niente ombre sulla parete
        nglow = len(parts[0][0])
        shade[:nglow] = np.where(np.abs(n[:nglow, 2]) > 0.7, shade[:nglow], 1.0)
    size = (out_size[0] * SS, out_size[1] * SS)
    k = min((size[0] * 0.9) / max(np.ptp(sx), 1e-6), (size[1] * 0.9) / max(np.ptp(sy), 1e-6))
    X = (sx - (sx.min() + sx.max()) / 2) * k + size[0] / 2
    Y = size[1] / 2 - (sy - (sy.min() + sy.max()) / 2) * k
    Z = depth
    zbuf = np.full((size[1], size[0]), np.inf)
    img = np.zeros((size[1], size[0], 4), np.uint8)
    col = np.clip(Ccol * shade[:, None], 0, 255).astype(np.uint8)
    for i in np.flatnonzero(ok):
        x0, x1 = int(max(0, math.floor(X[i].min()))), int(min(size[0] - 1, math.ceil(X[i].max())))
        y0, y1 = int(max(0, math.floor(Y[i].min()))), int(min(size[1] - 1, math.ceil(Y[i].max())))
        if x1 < x0 or y1 < y0:
            continue
        (ax, bx, cx), (ay, by, cy) = X[i], Y[i]
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        w0 = ((by - cy) * (gx - cx) + (cx - bx) * (gy - cy)) / den
        w1 = ((cy - ay) * (gx - cx) + (ax - cx) * (gy - cy)) / den
        w2 = 1 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not inside.any():
            continue
        zz = w0 * Z[i, 0] + w1 * Z[i, 1] + w2 * Z[i, 2]
        sub = zbuf[y0:y1 + 1, x0:x1 + 1]
        win = inside & (zz < sub)
        sub[win] = zz[win]
        img[y0:y1 + 1, x0:x1 + 1][win] = (*col[i], 255)
    out = Image.fromarray(img, "RGBA").resize(out_size, Image.LANCZOS)
    bb = out.getbbox()
    return out.crop(bb) if bb else out


# ======================================================= immagini di base

def cat_png() -> str:
    """Gatto disegnato, sfondo trasparente (come un PNG gia' ritagliato)."""
    im = Image.new("RGBA", (600, 700), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    body = (235, 150, 60, 255)
    d.ellipse([150, 330, 450, 690], fill=body)                        # corpo
    d.polygon([(140, 120), (210, 280), (120, 300)], fill=body)          # orecchio sx
    d.polygon([(460, 120), (390, 280), (480, 300)], fill=body)          # orecchio dx
    d.ellipse([110, 160, 490, 480], fill=body)                         # testa
    d.polygon([(155, 160), (195, 255), (145, 265)], fill=(250, 190, 170, 255))
    d.polygon([(445, 160), (405, 255), (455, 265)], fill=(250, 190, 170, 255))
    for cx in (230, 370):
        d.ellipse([cx - 38, 270, cx + 38, 350], fill=(255, 255, 255, 255))
        d.ellipse([cx - 18, 285, cx + 18, 345], fill=(40, 60, 40, 255))
    d.polygon([(285, 370), (315, 370), (300, 390)], fill=(220, 90, 110, 255))
    d.ellipse([200, 520, 400, 690], fill=(255, 235, 210, 255))         # pancia
    for y in (215, 240):
        d.line([(300, y - 30), (300, y)], fill=(190, 110, 40, 255), width=10)
    d.line([(300, 395), (270, 420)], fill=(90, 50, 30, 255), width=6)
    d.line([(300, 395), (330, 420)], fill=(90, 50, 30, 255), width=6)
    for s in (-1, 1):
        for dy in (-12, 8):
            d.line([(300 + s * 60, 395 + dy), (300 + s * 170, 380 + dy * 2)], fill=(90, 50, 30, 255), width=4)
    return png_b64(im)


def landscape_png() -> str:
    """Paesaggio al tramonto: sole, montagne, lago."""
    w, h = 900, 600
    y = np.linspace(0, 1, h)[:, None, None]
    sky = np.array([255, 170, 90]) * (1 - y) + np.array([90, 60, 140]) * y
    im = Image.fromarray(np.broadcast_to(sky, (h, w, 3)).astype(np.uint8))
    d = ImageDraw.Draw(im)
    d.ellipse([360, 140, 560, 340], fill=(255, 236, 160))
    d.polygon([(0, 420), (160, 230), (320, 400), (480, 200), (700, 410), (900, 260), (900, 600), (0, 600)],
              fill=(60, 50, 90))
    d.polygon([(0, 470), (250, 330), (520, 470), (760, 340), (900, 450), (900, 600), (0, 600)], fill=(35, 40, 70))
    d.rectangle([0, 480, 900, 600], fill=(40, 70, 120))
    for i in range(8):
        d.line([(330 + i * 12, 500 + i * 12), (590 - i * 12, 500 + i * 12)], fill=(255, 220, 150), width=4)
    return png_b64(im)


def tools_png() -> str:
    im = Image.new("RGB", (1200, 850), (246, 246, 240))
    d = ImageDraw.Draw(im)
    dark = (45, 45, 50)
    d.rounded_rectangle([120, 180, 760, 250], 30, fill=dark)        # chiave
    d.ellipse([720, 120, 900, 310], fill=dark)
    d.ellipse([780, 180, 840, 250], fill=(246, 246, 240))
    d.rectangle([150, 470, 640, 520], fill=(60, 60, 70))            # cacciavite
    d.rounded_rectangle([640, 440, 900, 550], 40, fill=(180, 40, 40))
    d.ellipse([960, 420, 1080, 720], fill=(40, 40, 45))             # metro
    return png_b64(im)


def flat_png(b64: str) -> str:
    """Il gatto su sfondo chiaro (per le foto in 3D, che non usano la trasparenza)."""
    im = b64img(b64).convert("RGBA")
    bg = Image.new("RGBA", (im.width + 120, im.height + 80), (200, 225, 240, 255))
    bg.alpha_composite(im, (60, 40))
    return png_b64(bg.convert("RGB"))


def png_b64(im: Image.Image) -> str:
    b = io.BytesIO()
    im.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


def b64img(s: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(s)))


# ============================================================ le schede

def fdm_retro(kind: str, params: dict, az=-32, el=34, glow=False) -> Image.Image:
    r = client.post("/api/fdm/retro/preview", json={"kind": kind, "params": params})
    r.raise_for_status()
    j = r.json()
    parts = [(load_stl(p["stl_b64"]), hexrgb(p["color"])) for p in j["parts"]]
    return render3d(parts, az, el, glow)


def fdm_bag(params: dict, az=-32, el=34) -> Image.Image:
    """Borsa montata (non i pannelli stesi sul piatto)."""
    from app.services.fdm import bag3d, signs3d
    from app.services.fdm.parametric3d import _from_mf
    p = signs3d.parse_params("borsa", params)
    cols = [c for _l, c in signs3d.KINDS["borsa"]["colors"]]
    parts = []
    for _n, c, m in bag3d.assembled(p):
        v, f = _from_mf(m)
        parts.append((v[f], hexrgb(cols[c])))
    return render3d(parts, az, el)


def fdm_belt(az=-32, el=34) -> Image.Image:
    """Fibbia e prime maglie montate in fila, a due colori."""
    from app.services.fdm import belt3d, signs3d
    from app.services.fdm.parametric3d import _from_mf
    p = signs3d.parse_params("cintura", {"colors": "due", "waist": 60})
    cols = [c for _l, c in signs3d.KINDS["cintura"]["colors"]]
    items, _n, _l = belt3d.pieces(p)
    parts, x = [], 0.0
    for i, (_nm, c, m) in enumerate(items[:6] + items[-2:]):
        v, f = _from_mf(m.translate((x, 0, 0)))
        x += belt3d.BUCKLE_LEN if i == 0 else belt3d.LINK_LEN
        parts.append((v[f], hexrgb(cols[c])))
    return render3d(parts, az, el)


def fdm_shoe_closed(az=-40, el=28) -> Image.Image:
    """Sneaker traforata con suola chiara (si legge sul fondo scuro) e tomaia arancione."""
    from app.services.fdm import shoe3d as Z
    from app.services.fdm.parametric3d import _from_mf
    sole, poly = Z.sole_solid(40, False, False, "chiusa", "rombi")
    up = Z.sneaker_upper(poly, 40, True, True)
    parts = []
    for m, c in ((sole, "#e9e4da"), (up, "#d9734e")):
        v, f = _from_mf(m)
        parts.append((v[f], hexrgb(c)))
    return render3d(parts, az, el)


def fdm_curtain(az=-20, el=55) -> Image.Image:
    """Tre file di piastrine piegate e agganciate una dentro l'altra, colori alternati."""
    from app.services.fdm import signs3d, tenda3d as T
    from app.services.fdm.parametric3d import _from_mf, _mf
    mf = _mf()
    cols = [c for _l, c in signs3d.KINDS["tenda"]["colors"]]
    k = T.MATERIALS["petg"]
    m = T.strip("rombi", k)
    big = mf.Manifold.cube((100, 100, 20)).translate((-50, 0, -5))
    a = m ^ big.translate((0, T.HL / 2, 0))
    b = m ^ big.translate((0, -100 - T.HL / 2, 0))
    af = a.mirror((0, 1, 0)).mirror((0, 0, 1)).translate((0, 0, 2 * k["T"]))
    r = T.HL / 3.14159
    arc = (mf.Manifold.cylinder(T.HWID, r + k["H"] / 2, r + k["H"] / 2, 48, True)
           - mf.Manifold.cylinder(T.HWID + 1, r - k["H"] / 2, r - k["H"] / 2, 48, True))
    arc = arc.rotate((0, 90, 0)) ^ mf.Manifold.cube((20, 20, 20)).translate((-10, 0, -10))
    arc = arc.translate((0, -T.HL / 2, k["T"]))
    link = b + af + arc
    parts = []
    for s in range(3):
        for i in range(4):
            v, f = _from_mf(link.translate((s * T.STRAND, -i * T.PITCH, (i % 2) * 2.6 * k["T"])))
            parts.append((v[f], hexrgb(cols[(i + s) % 2])))
    return render3d(parts, az, el)


def fdm_shoe(az=-32, el=34) -> Image.Image:
    """Ciabatta destra con la fascia piegata ad arco sopra la suola."""
    import numpy as np
    from app.services.fdm import shoe3d as Z, signs3d
    from app.services.fdm.parametric3d import _from_mf
    cols = [c for _l, c in signs3d.KINDS["scarpa"]["colors"]]
    sole, poly = Z.sole_solid(40, False, False, "ciabatta", "rombi")
    ans, straps = Z.anchors("ciabatta", poly, 40, False)
    st = straps[0]
    a, b = ans[0], ans[1]
    v, f = _from_mf(sole)
    parts = [(v[f], hexrgb(cols[0]))]
    strap = Z.strap_solid(st).refine_to_length(2.0)
    sv, sf = _from_mf(strap)
    L = Z.strap_length(st)
    tail = Z.SOLE_T + Z.RECESS
    cx, ra, rb = (a.x + b.x) / 2, (b.x - a.x) / 2, st["h"]
    out = np.zeros_like(sv)
    for i, (x, y, z) in enumerate(sv):
        s = min(max((x - tail) / (L - 2 * tail), 0.0), 1.0)
        th = np.pi * (1 - s)
        r = 1.0 + z / max(ra, rb)
        out[i] = (cx + ra * r * np.cos(th), a.y - st["w"] / 2 + y, Z.SOLE_T + rb * r * np.sin(th))
    parts.append((out[sf], hexrgb(cols[1])))
    return render3d(parts, az, el)


def fdm_two(ep: str, body: dict, base: str, feat: str, az=-25, el=40) -> Image.Image:
    r = client.post(f"/api/fdm/{ep}/preview", json=body)
    r.raise_for_status()
    j = r.json()
    return render3d([(load_stl(j["base_stl_b64"]), hexrgb(base)), (load_stl(j["features_stl_b64"]), hexrgb(feat))],
                    az, el)


def laser(kind: str, params: dict, **kw) -> Image.Image:
    body = {"kind": kind, "params": params, "machine_id": "mecpow_x5pro", "material": "compensato_3", **kw}
    r = client.post("/api/laser/ideas/preview", json=body)
    r.raise_for_status()
    im = b64img(r.json()["png_b64"]).convert("RGB")
    # sfondo legno chiaro -> trasparente per appoggiarlo sullo sfondo
    a = np.asarray(im).astype(int)
    bgc = np.array([245, 238, 225])
    mask = (np.abs(a - bgc).sum(2) > 18).astype(np.uint8) * 255
    out = im.convert("RGBA")
    out.putalpha(Image.fromarray(mask).filter(ImageFilter.MaxFilter(3)))
    return wood_under(out)


def wood_under(img: Image.Image) -> Image.Image:
    """Pezzo su un ritaglio di compensato (per laser)."""
    w, h = img.size
    pad = int(0.08 * max(w, h))
    yy, xx = np.mgrid[0:h + 2 * pad, 0:w + 2 * pad]
    grain = 8 * np.sin(yy / 6.0 + 3 * np.sin(xx / 90.0)) + 4 * np.sin(yy / 2.3)
    rgb = np.stack([226 + grain, 196 + grain * 0.9, 150 + grain * 0.7], -1)
    board = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).convert("RGBA")
    board.alpha_composite(img, (pad, pad))
    return rounded(board, 10)


def cnc(kind: str, params: dict, tool_d: float = 3.175, sheet: int = 0) -> Image.Image:
    body = {"kind": kind, "params": params, "machine_id": "makera_z1pro", "material": "legno_duro",
            "tool_d": tool_d, "v_angle": 60}
    r = client.post("/api/cnc/ideas/preview", json=body)
    r.raise_for_status()
    return rounded(b64img(r.json()["pngs"][sheet]).convert("RGB"), 10)


def laser_box() -> Image.Image:
    p = boxgen.BoxParams(width=90, depth=60, height=45, thickness=3, kerf=0.1, lid=True)
    sh = boxgen.layout_sheets(p, 260, 260)[0]
    import re
    w, h = sh["width_mm"], sh["height_mm"]
    k = 4
    board = wood_under(Image.new("RGBA", (int(w * k), int(h * k)), (0, 0, 0, 0)))
    d = ImageDraw.Draw(board)
    pad = int(0.08 * max(w * k, h * k))
    for dd in re.findall(r' d="([^"]+)"', sh["svg"]):
        n = [float(v) for v in dd.replace("M", " ").replace("L", " ").replace("Z", " ").split()]
        pts = [(pad + x * k, pad + y * k) for x, y in zip(n[0::2], n[1::2])]
        d.polygon(pts, fill=(214, 180, 132), outline=(200, 40, 40))
        d.line(pts + [pts[0]], fill=(200, 40, 40), width=3)
    return board


def endmill() -> Image.Image:
    """Illustrazione: fresa con trucioli (scheda Velocita')."""
    im = Image.new("RGBA", (520, 360), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([210, 10, 310, 150], 10, fill=(170, 176, 186))           # gambo
    d.rectangle([215, 150, 305, 290], fill=(120, 128, 140))                       # taglienti
    for i in range(6):
        y = 150 + i * 24
        d.polygon([(215, y), (305, y + 14), (305, y + 26), (215, y + 12)], fill=(200, 206, 216))
    d.polygon([(215, 290), (305, 290), (285, 312), (235, 312)], fill=(120, 128, 140))
    d.rectangle([40, 300, 480, 350], fill=(214, 178, 128))                         # legno
    d.rectangle([215, 300, 305, 330], fill=(120, 92, 60))
    import random
    rnd = random.Random(3)
    for _ in range(26):
        x, y = rnd.uniform(90, 430), rnd.uniform(200, 300)
        if 200 < x < 320:
            continue
        r = rnd.uniform(5, 11)
        d.arc([x - r, y - r, x + r, y + r], rnd.uniform(0, 180), rnd.uniform(200, 340),
              fill=(230, 196, 140), width=4)
    for i, a in enumerate((-30, 0, 30)):                                      # frecce di rotazione
        d.arc([150, 60 + i * 0, 370, 120], 200 + a, 340 + a, fill=(255, 150, 80), width=5)
    return im


def photo_card(mode: str, image: str, base: str = "#f2efe8") -> Image.Image:
    """Foto in 3D: il pannello stampato (render) e, accanto, come appare
    (controluce o a colori)."""
    body = {"image_b64": image, "mode": mode, "width": 100}
    if mode == "mosaico":
        body["colors"] = client.post("/api/fdm/photo/palette",
                                     json={"image_b64": image, "colors": 5}).json()["colors"]
        body["face_down"] = False          # nella miniatura la foto si vede da sopra
    r = client.post("/api/fdm/photo/preview", json=body)
    r.raise_for_status()
    j = r.json()
    if mode in ("colori", "cmy", "mosaico") and j.get("parts_stl_b64"):
        cols = body.get("colors") or ["#f4f4f0", "#18b4d8", "#d8248c", "#f0d020"]
        parts = []
        for i, b in enumerate(j["parts_stl_b64"]):
            if not b:
                continue
            tris = load_stl(b)
            if mode == "mosaico" and i:
                tris = tris.copy()
                tris[..., 2] += 0.03          # facce alla stessa quota della lastra
            parts.append((tris, hexrgb(cols[i % len(cols)])))
    else:
        parts = [(load_stl(j["stl_b64"]), hexrgb(base))]
    model = render3d(parts, az=-28, el=38, out_size=(620, 560))
    sim = b64img(j["sim_png_b64"]).convert("RGB")
    canvas = Image.new("RGBA", (1000, 620), (0, 0, 0, 0))
    m = model.copy()
    m.thumbnail((620, 560), Image.LANCZOS)
    canvas.alpha_composite(m, (0, (620 - m.height) // 2))
    sim.thumbnail((430, 430), Image.LANCZOS)
    glow = Image.new("RGBA", (sim.width + 60, sim.height + 60), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle([0, 0, glow.width - 1, glow.height - 1], 30,
                                           fill=(255, 210, 140, 150) if mode == "litofania" else (255, 255, 255, 90))
    glow = glow.filter(ImageFilter.GaussianBlur(14))
    x, y = 1000 - sim.width - 40, (620 - sim.height) // 2
    canvas.alpha_composite(glow, (x - 30, y - 30))
    canvas.alpha_composite(rounded(sim, 12), (x, y))
    return canvas


# ===================================== strumenti della ricerca "Cosa vuoi fare?"

def bands(tris: np.ndarray, c0: str, c1: str, n: int = 14) -> list:
    """Mesh divisa in fasce di quota con il colore che sfuma da c0 a c1."""
    z = tris[:, :, 2].mean(1)
    lo, hi = z.min(), z.max() + 1e-9
    a, b = np.array(hexrgb(c0), float), np.array(hexrgb(c1), float)
    out = []
    for i in range(n):
        sel = (z >= lo + (hi - lo) * i / n) & (z < lo + (hi - lo) * (i + 1) / n)
        if sel.any():
            c = a + (b - a) * (i / (n - 1))
            out.append((tris[sel], tuple(int(v) for v in c)))
    return out


def misto_vase() -> Image.Image:
    r = client.post("/api/fdm/retro/preview", json={"kind": "vaso", "params": {}})
    r.raise_for_status()
    tris = np.concatenate([load_stl(p["stl_b64"]) for p in r.json()["parts"]])
    return render3d(bands(tris, "#e53935", "#1e88e5"), -25, 22)


def bracket() -> Image.Image:
    import trimesh
    tf = trimesh.transformations
    parts = [trimesh.creation.box((60, 14, 6), tf.translation_matrix((0, 0, 3))),
             trimesh.creation.box((6, 14, 40), tf.translation_matrix((-27, 0, 20))),
             trimesh.creation.box((10, 14, 18), tf.translation_matrix((10, 0, 9))),
             trimesh.creation.cylinder(7, 16, sections=48,
                                       transform=tf.translation_matrix((10, 0, 18)) @ tf.rotation_matrix(math.pi / 2, (1, 0, 0)))]
    tris = np.concatenate([np.asarray(m.triangles) for m in parts])
    return render3d([(tris, hexrgb("#f28c28"))], -35, 28)


def calib_tower() -> Image.Image:
    """Torre delle temperature vera (calibration.build_model), un colore per piano."""
    from app.services.fdm import calibration as cal
    sp = cal.spec("temperatura")
    m = cal.build_model(sp)
    tris = np.asarray(m.triangles)
    zc = tris[:, :, 2].mean(axis=1)
    cols = ["#e53935", "#fb8c00", "#fdd835", "#7cb342", "#26a69a", "#1e88e5", "#5e35b1", "#8e24aa", "#d81b60"]
    parts = []
    for i in range(len(sp["values"])):
        z0 = cal.BASE_H + i * cal.SEG_H
        sel = (zc >= z0 - 1e-6) & (zc < z0 + cal.SEG_H)
        if sel.any():
            parts.append((tris[sel], hexrgb(cols[i % len(cols)])))
    parts.append((tris[zc < cal.BASE_H], hexrgb("#9e9e9e")))
    return render3d(parts, -35, 22)


def textured() -> Image.Image:
    import trimesh
    buf = io.BytesIO()
    trimesh.creation.box((30, 30, 30)).export(buf, file_type="stl")
    r = client.post("/api/fdm/bump/preview", files={"file": ("cubo.stl", buf.getvalue())},
                    data={"texture": "punti", "height": "0.8", "scale": "4"})
    r.raise_for_status()
    return render3d([(load_stl(r.json()["stl_b64"]), hexrgb("#7cb342"))], -35, 30)


def canvas(w: int = 520, h: int = 340) -> tuple:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def spiral_lines() -> Image.Image:
    im, d = canvas()
    cx, cy = 260, 160
    pts = [(cx + (6 + 1.15 * t) * math.cos(t / 6), cy + (6 + 1.15 * t) * math.sin(t / 6) * 0.62) for t in range(140)]
    d.line(pts, fill=(190, 160, 255), width=5)
    for k in range(4):
        y = 290 - k * 12
        d.line([(x, y + 6 * math.sin(x / 14 + k)) for x in range(60, 460, 4)], fill=(120, 100, 200), width=3)
    return im


def spools() -> Image.Image:
    im, d = canvas()
    for i, c in enumerate(["#e53935", "#fdd835", "#43a047", "#1e88e5", "#8e24aa"]):
        x = 30 + i * 96
        d.ellipse([x, 90, x + 90, 250], fill=hexrgb(c))
        d.ellipse([x + 8, 98, x + 82, 242], outline=(255, 255, 255), width=2)
        d.ellipse([x + 33, 152, x + 57, 188], fill=(40, 40, 48))
    return im


def wood_card(draw_fn, w: int = 300, h: int = 200) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(im), w, h)
    return wood_under(im)


def star(cx, cy, r1, r2, n=5):
    return [(cx + (r1 if i % 2 == 0 else r2) * math.sin(i * math.pi / n),
             cy - (r1 if i % 2 == 0 else r2) * math.cos(i * math.pi / n)) for i in range(2 * n)]


def laser_svg() -> Image.Image:
    def f(d, w, h):
        d.polygon(star(w / 2, h / 2 + 6, 70, 30), fill=(110, 62, 30, 255))
        outer = star(w / 2, h / 2 + 6, 88, 40)
        d.line(outer + [outer[0]], fill=(200, 40, 40, 255), width=3)
    return wood_card(f)


def cnc_outline() -> Image.Image:
    def f(d, w, h):
        d.rounded_rectangle([20, 20, w - 20, h - 20], 26, outline=(60, 40, 20, 255), width=7)
        d.ellipse([60, 60, 130, 130], fill=(120, 80, 40, 255))
        d.rounded_rectangle([160, 60, 260, 140], 10, fill=(140, 96, 50, 255))
    return wood_card(f)


def pcb() -> Image.Image:
    im, d = canvas(440, 290)
    d.rounded_rectangle([10, 10, 430, 280], 14, fill=(36, 110, 64))
    copper = (214, 150, 74)
    for y in (70, 140, 210):
        d.line([(60, y), (200, y), (250, y - 40), (380, y - 40)], fill=copper, width=9)
    for x, y in [(60, 70), (60, 140), (60, 210), (380, 30), (380, 100), (380, 170)]:
        d.ellipse([x - 15, y - 15, x + 15, y + 15], fill=copper)
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(20, 30, 24))
    return im


def facing() -> Image.Image:
    im, d = canvas()
    d.polygon([(60, 210), (300, 270), (470, 200), (230, 150)], fill=(196, 160, 112))
    d.polygon([(60, 210), (300, 270), (300, 300), (60, 240)], fill=(150, 118, 80))
    d.polygon([(300, 270), (470, 200), (470, 230), (300, 300)], fill=(170, 136, 92))
    for i in range(7):
        t = i / 6
        d.line([(60 + 170 * t, 210 - 60 * t), (300 + 170 * t, 270 - 70 * t)], fill=(34, 211, 238), width=3)
    d.rectangle([250, 30, 290, 150], fill=(170, 176, 186))
    return im


def magnifier() -> Image.Image:
    im, d = canvas()
    for i in range(3):
        for j in range(2):
            x, y = 40 + i * 120, 40 + j * 130
            d.rounded_rectangle([x, y, x + 100, y + 110], 10, fill=(58, 66, 84), outline=(90, 100, 120), width=2)
            d.rectangle([x + 14, y + 14, x + 86, y + 70], fill=(96, 110, 140))
    d.ellipse([300, 120, 450, 270], outline=(255, 122, 41), width=16)
    d.line([(430, 250), (500, 320)], fill=(255, 122, 41), width=22)
    return im


def folder() -> Image.Image:
    im, d = canvas()
    d.rounded_rectangle([80, 90, 440, 300], 16, fill=(70, 80, 100))
    d.rounded_rectangle([80, 70, 220, 110], 12, fill=(70, 80, 100))
    for k, c in enumerate([(240, 240, 240), (220, 220, 230), (200, 210, 225)]):
        d.rounded_rectangle([130 + k * 70, 40 + k * 10, 210 + k * 70, 150 + k * 10], 6, fill=c)
    d.polygon([(260, 180), (330, 180), (330, 150), (390, 210), (330, 270), (330, 240), (260, 240)], fill=(255, 122, 41))
    return im


def tool_jobs() -> dict:
    def retro(k, p=None, **kw):
        return lambda: place(fdm_retro(k, p or {}, **kw), "fdm")
    return {
        "tool-stampa": lambda: place(bracket(), "fdm"),
        "tool-misto": lambda: place(misto_vase(), "fdm"),
        "tool-qr": lambda: place(fdm_two("qr", {"text": "https://example.com", "color": True},
                                         "#ffffff", "#22252b", az=0, el=89), "fdm"),
        "tool-videogioco": retro("videogioco", {"text": "Luca"}, el=40),
        "tool-targa": retro("targa", {"text": "CIAO"}, el=40),
        "tool-ricercato": retro("ricercato", {"name": "Luca"}, el=40),
        "tool-synthwave": retro("synthwave", {}, el=40),
        "tool-spiaggia": retro("spiaggia", {}, el=40),
        "tool-controller": retro("controller", {"tag": "Luca"}, az=-30, el=25),
        "tool-timbro": retro("timbro", {"text": "Ciao"}, az=-30, el=28),
        "tool-portafoto": retro("portafoto", {"text": "Ricordi"}, el=30),
        "tool-scatola": retro("scatola", {"text": "Viti"}, az=-30, el=30),
        "tool-medaglietta": retro("medaglietta", {"name": "Fido"}, el=45),
        "tool-texture": lambda: place(textured(), "fdm"),
        "tool-calibra": lambda: place(calib_tower(), "fdm"),
        "tool-barattolo": retro("barattolo", {}, az=-30, el=25),
        "tool-vite": retro("vite", {}, az=-30, el=20),
        "tool-staffa": retro("staffa", {}, az=-40, el=25),
        "tool-mattoncino": retro("mattoncino", {"studs_x": 2, "studs_y": 4}, az=-35, el=35),
        "tool-pezzo-catalogo": retro("pezzo_catalogo", {"famiglia": "pendenze", "pezzo_pendenze": "3039"},
                                     az=-35, el=30),
        "tool-gcodegen": lambda: place(spiral_lines(), "fdm", shadow=False),
        "tool-colori": lambda: place(spools(), "fdm"),
        "tool-laser-scritta": lambda: place(laser("scritta", {"text": "Ciao"}), "laser"),
        "tool-laser-disegno": lambda: place(laser_svg(), "laser"),
        "tool-cnc-disegno": lambda: place(cnc_outline(), "cnc"),
        "tool-pcb": lambda: place(pcb(), "cnc"),
        "tool-spianatura": lambda: place(facing(), "cnc", shadow=False),
        "tool-cerca": lambda: place(magnifier(), "all", shadow=False),
        "tool-importa": lambda: place(folder(), "all", shadow=False),
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cat, land, tools = cat_png(), landscape_png(), tools_png()
    cat_flat = flat_png(cat)
    jobs = {
        "fdm-portachiavi": lambda: place(fdm_two("coaster", {"text": "LUCA", "color": True, "fill": True,
                                                              "hole_auto": True, "text_pos": "sopra"},
                                                  "#2f6fd6", "#ffffff"), "fdm"),
        "fdm-biglietto": lambda: place(fdm_two("card", {"name": "Mario Rossi", "role": "Maker",
                                                         "qr": "https://example.com", "color": True,
                                                         "auto_fit": True}, "#22252b", "#f2c14e"), "fdm"),
        "fdm-neon": lambda: place(fdm_retro("neon", {"text": "Ciao"}, el=40), "fdm"),
        "fdm-sagoma": lambda: place(fdm_retro("sagoma", {"image": cat}, az=-22, el=18), "fdm"),
        "fdm-lampada": lambda: place(fdm_retro("lampada", {"image": land}, az=-165, el=12, glow=True), "fdm"),
        "fdm-foto-litofania": lambda: place(photo_card("litofania", cat_flat), "fdm", shadow=False),
        "fdm-foto-colori": lambda: place(photo_card("colori", land), "fdm", shadow=False),
        "fdm-foto-strati": lambda: place(photo_card("strati", cat_flat), "fdm", shadow=False),
        "fdm-foto-mosaico": lambda: place(photo_card("mosaico", land), "fdm", shadow=False),
        "fdm-foto-cmy": lambda: place(photo_card("cmy", land), "fdm", shadow=False),
        "fdm-formine": lambda: place(fdm_retro("formina", {}, el=45), "fdm"),
        "fdm-vaso": lambda: place(fdm_retro("vaso", {}, az=-25, el=22), "fdm"),
        "laser-prova": lambda: place(laser("prova", {}), "laser"),
        "laser-foto": lambda: place(laser("foto", {"image": cat, "frame": "contorno", "ring": "sopra",
                                                    "width": 70}), "laser"),
        "laser-portachiavi": lambda: place(laser("portachiavi", {"text": "Luca"}, copies=6, nesting=True,
                                                 sheet_w=150, sheet_h=95), "laser"),
        "laser-targhetta": lambda: place(laser("targhetta", {"text": "Studio Rossi"}), "laser"),
        "laser-sottobicchiere": lambda: place(laser("sottobicchiere", {}, copies=4, nesting=True,
                                                    sheet_w=210, sheet_h=210), "laser"),
        "laser-segnalibro": lambda: place(laser("segnalibro", {"text": "Giulia"}, copies=3,
                                                sheet_w=150, sheet_h=200), "laser"),
        "laser-scatola": lambda: place(laser_box(), "laser"),
        "cnc-velocita": lambda: place(endmill(), "cnc", shadow=False),
        "cnc-insegna": lambda: place(cnc("scritta", {"text": "Casa"}), "cnc"),
        "cnc-portachiavi": lambda: place(cnc("portachiavi", {"text": "Luca", "shape": "scudo"}), "cnc"),
        "cnc-sottobicchiere": lambda: place(cnc("sottobicchiere", {"shape": "esagono", "chamfer": "si"}), "cnc"),
        "cnc-tagliere": lambda: place(cnc("tagliere", {}), "cnc"),
        "cnc-vassoio": lambda: place(cnc("vassoio", {"cols": 3, "rows": 2, "width": 170, "height": 110}), "cnc"),
        "cnc-scatola": lambda: place(cnc("scatola", {}), "cnc"),
        "cnc-puzzle": lambda: place(cnc("puzzle", {"image": land, "width": 150}, tool_d=1.0), "cnc"),
        "cnc-attrezzi": lambda: place(cnc("attrezzi", {"image": tools, "photo_w": 180, "depth": 10,
                                                       "thickness": 18}), "cnc"),
    }
    jobs["tool-rilievo"] = lambda: place(cnc("rilievo", {"image": cat_flat, "width": 120, "depth": 4}), "cnc")
    # generatori del 2026-12-10 (le mappe scaricano i dati: serve internet)
    F = lambda kind, params, **kw: (lambda: place(fdm_retro(kind, params, **kw), "fdm"))  # noqa: E731
    Lz = lambda kind, params, **kw: (lambda: place(laser(kind, params, **kw), "laser"))  # noqa: E731
    Cn = lambda kind, params, **kw: (lambda: place(cnc(kind, params, **kw), "cnc"))  # noqa: E731
    jobs.update({
        "fdm-ingranaggi": F("ingranaggi", {"what": "base"}, az=-30, el=40),
        "fdm-orologio": F("orologio", {"size": 160}, el=55),
        "fdm-polso": F("polso", {"style": "quattro", "top": "MAKER", "date": "3", "decor": "raggi"}, el=55),
        "fdm-dado": F("dado", {}, az=-35, el=30),
        "fdm-campionario": F("campionario", {}, az=-25, el=40),
        "fdm-decorazione": F("decorazione", {"shape": "stella"}, el=45),
        "fdm-gridfinity": F("gridfinity", {"nx": 2, "ny": 1, "units": 4, "cols": 3}, az=-30, el=35),
        "fdm-elettronica": F("elettronica", {}, az=-30, el=35),
        "fdm-paralume": F("paralume", {"height": 120, "diameter": 120}, az=-30, el=25),
        "fdm-snodato": F("snodato", {"source": "drago"}, el=50),
        "fdm-mappa": F("mappa", {"width": 100}, az=-30, el=35),
        "fdm-tessuto": F("tessuto", {"width": 70, "height": 70, "colors": "due"}, az=-30, el=40),
        "fdm-cintura": lambda: place(fdm_belt(az=-15, el=50), "fdm"),
        "fdm-scarpa": lambda: place(fdm_shoe_closed(az=140, el=28), "fdm"),
        "fdm-tenda": lambda: place(fdm_curtain(az=-10, el=70), "fdm"),
        "fdm-tulle": F("tulle", {"pattern": "squame", "width": 70, "height": 60}, az=-25, el=55),
        "fdm-vestito": F("vestito", {"garment": "top", "bust": 60, "length": 30, "bed": "35", "mesh": "grande"}, az=-20, el=55),
        "fdm-borsa": lambda: place(fdm_bag({"width": 170, "height": 120, "depth": 60, "handles": "manici"},
                                           az=-35, el=25), "fdm"),
        "laser-ingranaggi": Lz("ingranaggi", {}),
        "laser-orologio": Lz("orologio", {"size": 160, "style": "romani"}),
        "laser-polso": Lz("polso", {"decor": "raggi", "decor_step": "largo", "style": "romani"}, material="alluminio_anod"),
        "laser-decorazione": Lz("decorazione", {"shape": "fiocco"}),
        "laser-puzzle-nome": Lz("puzzle_nome", {"backing": "no"}),
        "laser-scatola-cerniera": Lz("scatola_cerniera", {"width": 90, "depth": 70, "height": 50}),
        "laser-mappa": Lz("mappa_citta", {"size_km": 1.5, "size": 140}),
        "cnc-ingranaggi": Cn("ingranaggi", {}),
        "cnc-orologio": Cn("orologio", {"size": 170}),
        "cnc-polso": Cn("polso", {"decor": "onde", "top": "MAKER"}, tool_d=1.0),
        "cnc-decorazione": Cn("decorazione", {"shape": "stella", "text": "Ada", "border": "si"}),
        "cnc-intarsio": Cn("intarsio", {"shape": "stella"}),
        "cnc-mappa": Cn("mappa", {"width": 140}),
    })
    jobs.update(tool_jobs())
    only = set(sys.argv[1:])
    for rid, fn in jobs.items():
        if only and rid not in only:
            continue
        img = fn()
        img.save(OUT / f"{rid}.webp", "WEBP", quality=82, method=6)
        print(rid, (OUT / f"{rid}.webp").stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
