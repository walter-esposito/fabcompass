"""Oggetto 3D da una foto (2026-11-23), SPERIMENTALE e FACOLTATIVO.

TripoSR (licenza MIT) in due pezzi ONNX (services/optional_models.py):
encoder: foto 512x512 del soggetto su grigio 0,5 -> triplano 3x40x64x64;
decoder: densità nei punti dello spazio [-0,87, 0,87]³. La superficie è
dove la densità vale 25 (come TripoSR); la estrae manifold3d.level_set,
che dà sempre un solido chiuso (stampabile). Il retro dell'oggetto il
modello lo "immagina": per questo è sperimentale.

Preparazione come TripoSR: soggetto ritagliato (U²-Net), messo al centro
di un quadrato largo 1/0,85 del soggetto, sfondo grigio 0,5.
L'encoder è la parte lenta: il triplano si tiene in memoria per foto,
così cambiare altezza o base non lo ricalcola.
"""

from __future__ import annotations

import hashlib
import io
import math
from collections import OrderedDict
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image

from .. import optional_models as OM
from . import cutout
from . import signs3d as S
from .signs3d import Part, _Ctx, _choice, _f

MODEL = "triposr"
RADIUS = 0.87
THRESHOLD = 25.0
FG_RATIO = 0.85
# foto -> (triplano, png ingresso, foto quadrata a piena risoluzione, sua maschera)
_TRI: "OrderedDict[str, tuple]" = OrderedDict()
PHOTO_MAX = 2048   # lato massimo della foto tenuta per proiettare i colori
_GRID: "OrderedDict[tuple, np.ndarray]" = OrderedDict()


def _sess(part: str):
    key = f"{MODEL}:{part}"
    if key not in cutout._SESSIONS:
        if not OM.ready(MODEL):
            raise ValueError("Questa funzione è facoltativa: prima scarica il modello (pulsante "
                             "«Scarica il modello» al passo 2).")
        import onnxruntime as ort
        name = OM.files(MODEL)[0 if part == "enc" else 1][0]
        cutout._SESSIONS[key] = ort.InferenceSession(str(OM.path(MODEL, name)),
                                                     providers=["CPUExecutionProvider"])
    return cutout._SESSIONS[key]


def prepare(data: bytes) -> Tuple[np.ndarray, Image.Image, str]:
    """Foto -> ingresso del modello (1, 3, 512, 512) 0..1 + l'immagine
    preparata (da mostrare) + come è stato ritagliato il soggetto."""
    return _prepare(data)[:3]


def _prepare(data: bytes):
    """Come prepare, più la stessa inquadratura a piena risoluzione
    (RGB uint8, lato <= PHOTO_MAX) e la maschera del soggetto: servono a
    proiettare i colori veri della foto sul davanti."""
    mask, rgb, how = cutout.subject_mask(data, "oggetto")
    rows, cols = np.flatnonzero(mask.any(1)), np.flatnonzero(mask.any(0))
    if rows.size == 0:
        raise ValueError("Non trovo l'oggetto nella foto: usa uno sfondo semplice e uniforme.")
    r0, r1, c0, c1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    a = mask[r0:r1, c0:c1].astype(np.float32)
    im = np.asarray(rgb.convert("RGB"), np.float32)[r0:r1, c0:c1] / 255.0
    side = int(math.ceil(max(a.shape) / FG_RATIO))
    canvas = np.full((side, side, 3), 0.5, np.float32)
    oy, ox = (side - a.shape[0]) // 2, (side - a.shape[1]) // 2
    canvas[oy:oy + a.shape[0], ox:ox + a.shape[1]] = im * a[..., None] + 0.5 * (1 - a[..., None])
    shown = Image.fromarray((canvas * 255).astype(np.uint8)).resize((512, 512), Image.LANCZOS)
    x = (np.asarray(shown, np.float32) / 255.0).transpose(2, 0, 1)[None]
    full = Image.fromarray((canvas * 255).astype(np.uint8))
    mfull = np.zeros((side, side), np.uint8)
    mfull[oy:oy + a.shape[0], ox:ox + a.shape[1]] = (a > 0.5) * 255
    mfull = Image.fromarray(mfull)
    if side > PHOTO_MAX:
        full = full.resize((PHOTO_MAX, PHOTO_MAX), Image.LANCZOS)
        mfull = mfull.resize((PHOTO_MAX, PHOTO_MAX), Image.NEAREST)
    return x.astype(np.float32), shown, how, np.asarray(full), np.asarray(mfull) > 127


def triplane(data: bytes) -> Tuple[np.ndarray, bytes, str]:
    key = hashlib.sha1(data).hexdigest()
    if key in _TRI:
        _TRI.move_to_end(key)
        return _TRI[key][0], _TRI[key][1], "cache"
    x, shown, how, full, mfull = _prepare(data)
    enc = _sess("enc")
    tri = enc.run(None, {enc.get_inputs()[0].name: x})[0].astype(np.float32)
    buf = io.BytesIO()
    shown.save(buf, "PNG")
    _TRI[key] = (tri, buf.getvalue(), full, mfull)
    while len(_TRI) > 3:
        _TRI.popitem(last=False)
    return tri, buf.getvalue(), how


def photo_of(data: bytes):
    """(foto quadrata a piena risoluzione, maschera) della foto già passata
    da triplane(); None se non c'è più in memoria."""
    t = _TRI.get(hashlib.sha1(data).hexdigest())
    return (t[2], t[3]) if t and len(t) > 3 else None


def cube(n: int):
    """La griglia n³ su tutto lo spazio del modello: (origine, passo, forma)."""
    return (np.full(3, -RADIUS, np.float64), 2 * RADIUS / (n - 1), (n, n, n))


def _axes(box):
    o, h, shp = box
    return [(o[i] + h * np.arange(shp[i])).astype(np.float32) for i in range(3)]


def fields_box(tri: np.ndarray, box) -> Tuple[np.ndarray, np.ndarray]:
    """Densità e colore (0..1) su una griglia qualsiasi (origine, passo,
    forma): i colori si calcolano solo nel riquadro dell'oggetto, col
    passo in millimetri che serve."""
    o, h, shp = box
    key = (hashlib.sha1(tri.tobytes()).hexdigest(), tuple(np.round(o, 6)), round(h, 8), tuple(shp))
    if key in _GRID:
        _GRID.move_to_end(key)
        return _GRID[key]
    dec = _sess("dec")
    xs, ys, zs = _axes(box)
    names = [i.name for i in dec.get_inputs()]
    nx, ny, nz = shp
    dens = np.empty(nx * ny * nz, np.float32)
    col = np.empty((nx * ny * nz, 3), np.float32)
    yz = np.stack(np.meshgrid(ys, zs, indexing="ij"), -1).reshape(-1, 2)
    per = max(1, 262144 // (ny * nz))
    for x0 in range(0, nx, per):
        pts = np.concatenate([np.column_stack([np.full(len(yz), x, np.float32), yz])
                              for x in xs[x0:x0 + per]])
        out = dec.run(None, {names[0]: tri, names[1]: pts})
        a = x0 * ny * nz
        dens[a:a + len(pts)] = out[0].reshape(-1)
        col[a:a + len(pts)] = out[1].reshape(-1, 3) if len(out) > 1 else 0.5
    res = (dens.reshape(nx, ny, nz), col.reshape(nx, ny, nz, 3))
    _GRID[key] = res
    while len(_GRID) > 3:
        _GRID.popitem(last=False)
    return res


def fields_grid(tri: np.ndarray, n: int) -> Tuple[np.ndarray, np.ndarray]:
    """Densità (n³) e colore RGB 0..1 (n³ x 3) su una griglia in
    [-RADIUS, RADIUS] (indici x, y, z). Il decoder dà tutti e due insieme."""
    key = (hashlib.sha1(tri.tobytes()).hexdigest(), n)
    if key in _GRID:
        _GRID.move_to_end(key)
        return _GRID[key]
    dec = _sess("dec")
    lin = np.linspace(-RADIUS, RADIUS, n, dtype=np.float32)
    names = [i.name for i in dec.get_inputs()]
    with_col = n <= COLOR_GRID
    dens = np.empty(n ** 3, np.float32)
    col = np.empty((n ** 3 if with_col else 1, 3), np.float32)
    # i punti si creano a gruppi di fette x (a 512 tutti insieme sarebbero 4 GB)
    yz = np.stack(np.meshgrid(lin, lin, indexing="ij"), -1).reshape(-1, 2)
    per = max(1, 262144 // (n * n))
    for x0 in range(0, n, per):
        xs = lin[x0:x0 + per]
        pts = np.concatenate([np.column_stack([np.full(len(yz), x, np.float32), yz]) for x in xs])
        out = dec.run(None, {names[0]: tri, names[1]: pts})
        a, b = x0 * n * n, x0 * n * n + len(pts)
        dens[a:b] = out[0].reshape(-1)
        if with_col:
            col[a:b] = out[1].reshape(-1, 3) if len(out) > 1 else 0.5
    res = (dens.reshape(n, n, n), col.reshape(n, n, n, 3) if with_col else None)
    _GRID[key] = res
    while len(_GRID) > 3:
        _GRID.popitem(last=False)
    return res


def density_grid(tri: np.ndarray, n: int) -> np.ndarray:
    return fields_grid(tri, n)[0]


def log_field(grid: np.ndarray, smooth: float = 0.8) -> np.ndarray:
    """Logaritmo della densità meno quello della soglia: > 0 dentro.
    (La densità va da 1e-7 a 1e5: interpolata così la superficie viene
    liscia, non a gradini.) Un filo sfocato."""
    from scipy.ndimage import gaussian_filter
    lg = np.log(np.maximum(grid, 1e-6)) - math.log(THRESHOLD)
    return gaussian_filter(lg, smooth) if smooth > 0 else lg


def _level_set(field: np.ndarray, out: float = -8.0, box=None):
    """Solido chiuso (manifold3d) dove il campo sulla griglia, interpolato
    in modo trilineare, è > 0. box = (origine, passo, forma); di serie il
    cubo intero."""
    import manifold3d as m3
    if box is None:
        box = cube(field.shape[0])
    origin, h = np.asarray(box[0], np.float64), float(box[1])
    n = np.array(field.shape)
    # solo il riquadro dove c'è qualcosa (+2 passi): con le griglie fini
    # (256, 512) è molto più veloce e la griglia in memoria è più piccola
    pos = np.argwhere(field > 0)
    if len(pos) == 0:
        return m3.Manifold()
    i0 = np.maximum(pos.min(0) - 2, 0)
    i1 = np.minimum(pos.max(0) + 3, n)
    sub = field[i0[0]:i1[0], i0[1]:i1[1], i0[2]:i1[2]]
    # chiuso anche ai bordi, con DUE celle vuote: se la superficie cade sul
    # limite del calcolo manifold3d.level_set va in crash nativo (access
    # violation, provato: succede con le zone di colore che arrivano al bordo
    # della scatola) e porterebbe giù tutto il motore
    g = np.pad(sub, 2, constant_values=out)
    los = origin + (i0 - 2) * h                # coordinata del primo punto di g
    lx, ly, lz = (float(v) for v in los)
    tx, ty, tz = (int(v) - 1 for v in g.shape)
    gl = g.tolist()
    del g

    def f(x: float, y: float, z: float) -> float:
        fx, fy, fz = (x - lx) / h, (y - ly) / h, (z - lz) / h
        if fx < 0 or fy < 0 or fz < 0:
            return out
        i, j, k = int(fx), int(fy), int(fz)
        if i >= tx or j >= ty or k >= tz:
            return out
        dx, dy, dz = fx - i, fy - j, fz - k
        a, b = gl[i], gl[i + 1]
        c00 = a[j][k] * (1 - dx) + b[j][k] * dx
        c01 = a[j][k + 1] * (1 - dx) + b[j][k + 1] * dx
        c10 = a[j + 1][k] * (1 - dx) + b[j + 1][k] * dx
        c11 = a[j + 1][k + 1] * (1 - dx) + b[j + 1][k + 1] * dx
        return (c00 * (1 - dy) + c10 * dy) * (1 - dz) + (c01 * (1 - dy) + c11 * dy) * dz

    hi = los + (np.array([tx, ty, tz]) * h)
    return m3.Manifold.level_set(f, [lx, ly, lz, float(hi[0]), float(hi[1]), float(hi[2])], h)


def surface(grid: np.ndarray, smooth: float = 0.8):
    """Solido chiuso dove la densità supera la soglia (il pezzo più grande)."""
    parts = _level_set(log_field(grid, smooth)).decompose()
    if not parts:
        raise ValueError("Il modello non ha riconosciuto un oggetto: prova una foto con il soggetto "
                         "intero, ben illuminato, su uno sfondo semplice.")
    # via i pezzetti staccati: resta il pezzo più grande
    return max(parts, key=lambda p: p.volume())


FOVY = 40.0   # angolo della camera di TripoSR; la distanza si cerca per ogni foto


def _project(x, y, z, d: float, fov: float = FOVY):
    """Punti -> coordinate 0..1 nella foto quadrata (camera su +x che guarda
    verso -x, su = +z, a destra nella foto = +y: verificato) + profondità."""
    f = 1.0 / math.tan(math.radians(fov / 2))
    dep = d - x
    return (y / dep * f + 1) / 2, (-z / dep * f + 1) / 2, dep


def fit_camera(lg: np.ndarray, mask: np.ndarray):
    """La camera con cui la sagoma del modello combacia meglio con quella
    della foto. La camera "ufficiale" di TripoSR (distanza 1,9) sul panda
    dava 66% di sovrapposizione, la migliore 97%: senza questo passo i
    colori proiettati cadono fuori posto (occhi storti).
    Torna (distanza, spostamento u, spostamento v, sovrapposizione 0..1)."""
    n = lg.shape[0]
    R = 128
    m = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).resize((R, R), Image.BILINEAR)) > 127
    lin = np.linspace(-RADIUS, RADIUS, n, dtype=np.float32)
    idx = np.argwhere((lg > 0) & (lg < 3.0))          # guscio: basta per la sagoma
    if len(idx) == 0:
        return 1.9, 0.0, 0.0, 0.0
    x, y, z = lin[idx[:, 0]], lin[idx[:, 1]], lin[idx[:, 2]]

    def sil(d):
        u, v, _dep = _project(x, y, z, d)
        ui = np.clip(np.round(u * (R - 1)).astype(int), 0, R - 1)
        vi = np.clip(np.round(v * (R - 1)).astype(int), 0, R - 1)
        im = np.zeros((R + 2, R + 2), bool)
        for a in (0, 1, 2):          # ogni punto copre un pixel attorno
            for b in (0, 1, 2):
                im[vi + a, ui + b] = True
        return im[1:-1, 1:-1]

    def iou(a, b):
        return float((a & b).sum()) / max(1, int((a | b).sum()))

    best = (-1.0, 1.9, 0, 0)
    for d in np.arange(1.2, 2.45, 0.05):
        sc = sil(float(d))
        for du in range(-3, 4):
            for dv in range(-3, 4):
                s = iou(np.roll(np.roll(sc, dv, 0), du, 1), m)
                if s > best[0]:
                    best = (s, float(d), du, dv)
    s, d, du, dv = best
    return d, du / (R - 1), dv / (R - 1), s


def _front(lg: np.ndarray, cam, box=None, depth_tol: "float | None" = None):
    """Per i punti della fascia vicino alla superficie (|lg| < 1,5): dove
    cadono nella foto (u, v 0..1) e quanto si vedono dalla camera (0..1:
    nascosti o di fianco = 0, di fronte = 1)."""
    d, du, dv, _s = cam
    if box is None:
        box = cube(lg.shape[0])
    ax = _axes(box)
    h = float(box[1])
    n = max(lg.shape)
    band = np.abs(lg) < 1.5
    idx = np.argwhere(band)
    x, y, z = ax[0][idx[:, 0]], ax[1][idx[:, 1]], ax[2][idx[:, 2]]
    u, v, dep = _project(x, y, z, d)
    u, v = u + du, v + dv
    inside = (u >= 0) & (u <= 1) & (v >= 0) & (v <= 1)
    # visibile = vicino al primo punto della fascia nella sua "colonna"
    cu = np.clip((u * n).astype(int), 0, n - 1)
    cv = np.clip((v * n).astype(int), 0, n - 1)
    # profondità della SUPERFICIE (primo punto pieno, lg > 0) in ogni colonna:
    # col bordo esterno della fascia, a 120 mm la fascia sporge di qualche mm
    # e la pelle vera del pezzo restava "non vista" (ciglia rosa)
    zbuf = np.full(n * n, np.inf, np.float32)
    full = lg[band] > 0
    np.minimum.at(zbuf, (cu * n + cv)[full], dep[full])
    # tolleranza: tutto lo spessore della fascia sotto la superficie vista
    # (con passi fini la fascia è spessa molti punti: con 2,5 passi soltanto
    # quelli più esterni contavano come "visti" e gli occhi diventavano rosa)
    tol = 2.5 * h if depth_tol is None else max(2.5 * h, depth_tol)
    visible = inside & (dep <= zbuf[cu * n + cv] + tol)
    # quanto la superficie guarda verso la camera (normale = -gradiente)
    gx, gy, gz = np.gradient(lg)
    nrm = -np.stack([gx[band], gy[band], gz[band]], 1)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-9
    view = np.stack([dep, -y, -z], 1)
    view /= np.linalg.norm(view, axis=1, keepdims=True)
    w = np.clip(((nrm * view).sum(1) - 0.2) / 0.3, 0, 1) * visible
    return band, u, v, w


PHOTO_LABEL_SIDE = 1024   # risoluzione a cui si dividono i colori sulla foto
FRONT_MIN_W = 0.2         # da quanto "di fronte" un punto prende il colore della foto


LINE_MM = 0.7        # righe più sottili di così (contorni, ciglia) si ingrossano fino a qui
LINE_SHARE = 0.25    # colore "a righe" se le parti sottili sono almeno un quarto
LINE_STEPS = 1.8     # ... e comunque almeno 1,8 punti della griglia dei colori
DOT_MM2 = 0.2        # macchioline più piccole di così spariscono (una narice a 120 mm è ~0,6)
AREA_MIN_MM2 = 6.0   # isole di un colore "a zone" più piccole di così = riflessi (occhi del Barbapapa' ~200 mm²)
EDGE_SPOT = 0.02     # zone che toccano il bordo e coprono meno del 2% = riflessi


def _clean_features(out: np.ndarray, mk: np.ndarray, mm_px: float, line_mm: float = LINE_MM,
                    pal: "np.ndarray | None" = None) -> np.ndarray:
    """Rende stampabili i colori divisi sulla foto (mm_px = mm per pixel):
    - via le macchioline più piccole di DOT_MM2 e i riflessi (zone piccole
      che toccano il bordo del soggetto, es. il pelo rosa chiaro di lato);
    - nei colori "a righe" le righe più sottili di LINE_MM ingrossate fino a
      LINE_MM: a 6 cm il contorno degli occhi è 0,25 mm, un po' spariva e un
      po' diventava una macchia; così resta una riga continua e stampabile;
    - nei colori "a zone" le parti più sottili di LINE_MM tolte (cornici e
      riflessi attorno alle righe).
    Le zone si dipingono dalla più grande alla più piccola (le righe sopra)."""
    from scipy.ndimage import binary_dilation, binary_opening, label as cc_label
    k = int(out[mk].max()) + 1 if mk.any() else 0
    if k < 2:
        return out
    area = np.bincount(out[mk], minlength=k)
    main = int(area.argmax())
    total = int(mk.sum())
    ring = mk & binary_dilation(~mk, iterations=2)     # bordo del soggetto
    dot_px = DOT_MM2 / (mm_px ** 2)
    r = max(1, int(round(line_mm / mm_px / 2)))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disk = xx ** 2 + yy ** 2 <= r * r
    res = np.where(mk, main, -1).astype(np.int16)
    # colore "a righe" = il più diverso dal principale (il nero sul rosa).
    # Decidere dalle percentuali di parti sottili era fragile: a 120 mm il
    # nero passava "a zone" e narici e ciglia venivano tolte. Ingrossare è
    # sicuro anche per le zone grandi (già spesse: non cresce niente)
    if pal is not None:
        dl = ((_lab(pal) - _lab(pal[main:main + 1])) ** 2).sum(-1)
        dl[main] = -1
        line_c = int(np.argmax(dl[:k]))
    else:
        line_c = None
    todo = []
    for j in sorted((j for j in range(k) if j != main), key=lambda j: -area[j]):
        m = out == j
        comps, nc = cc_label(m)
        if nc == 0:
            continue
        sizes = np.bincount(comps.ravel(), minlength=nc + 1)
        touch = np.zeros(nc + 1, bool)
        touch[np.unique(comps[ring])] = True
        bad = (sizes < dot_px) | (touch & (sizes < EDGE_SPOT * total))
        bad[0] = True
        m = ~bad[comps] & m
        if not m.any():
            continue
        thick = binary_opening(m, structure=disk)
        thin = m & ~thick
        # "a righe": il colore più diverso dal principale (il nero sul rosa:
        # a 120 mm le percentuali da sole lo davano "a zone" e narici e ciglia
        # venivano TOLTE) e ogni colore fatto soprattutto di tratti sottili (la
        # ragnatela nera sul rosso, dove il più diverso è il bianco degli occhi)
        is_line = j == line_c or thin.sum() >= LINE_SHARE * m.sum()
        todo.append((j, m, thick, is_line))
    # prima le zone, poi le righe sopra (il blu copriva la ragnatela nera)
    for j, m, thick, is_line in sorted(todo, key=lambda t: t[3]):
        if is_line:
            # colore "a righe" (contorni, ciglia, bocca): si ingrossa TUTTO in
            # modo uniforme fino allo spessore minimo (ingrossando solo i tratti
            # sottili le righe venivano bitorzolute). Spessore tipico = mediana
            # della distanza dal bordo sulla "cresta" delle righe
            from scipy.ndimage import distance_transform_edt, maximum_filter
            dt = distance_transform_edt(m)
            ridge = m & (dt >= maximum_filter(dt, 3))
            w0 = float(np.median(dt[ridge])) if ridge.any() else 1.0
            g = int(round(r - w0))
            if g > 0:
                gy, gx = np.mgrid[-g:g + 1, -g:g + 1]
                m = binary_dilation(m, structure=gx ** 2 + gy ** 2 <= g * g) & mk
        else:
            # colore "a zone" (il bianco degli occhi): le parti sottili sono
            # cornici e riflessi (il feltro chiaro attorno al contorno nero
            # diventava una sbavatura bianca): si tolgono, e con loro le isole
            # troppo piccole per essere una zona vera (riflessi vicino alle ciglia)
            m = thick
            comps, nc = cc_label(m)
            if nc:
                sizes = np.bincount(comps.ravel(), minlength=nc + 1)
                small = sizes < AREA_MIN_MM2 / (mm_px ** 2)
                small[0] = True
                m = m & ~small[comps]
        res[m] = j
    return res


LINE_DARK_L = 35.0   # pupazzetto: il colore "a righe" è il più scuro, se è quasi nero
LINE_MAX_CHROMA = 25.0  # ... e quasi senza colore (nero, grigio scurissimo, marrone scurissimo)


def _line_color(out: np.ndarray, pal: np.ndarray) -> int:
    """Il colore "a righe" del pupazzetto: il più scuro, se è quasi nero
    (occhi, occhiali, bocca, sopracciglia); -1 se non c'è. "Il più diverso
    dal principale" sceglieva la pelle quando il principale era la maglia
    blu, e le righe chiare del tartan restavano."""
    lab = np.array([_lab(c) for c in np.asarray(pal, np.float32)])
    L = lab[:, 0] / _t("L_WEIGHT")
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    j = int(np.argmin(L))
    # quasi nero E quasi senza colore: il blu notte dei pantaloni (scuro ma
    # saturo) passava per "riga" e spariva dal corpo
    return j if L[j] < LINE_DARK_L and chroma[j] < LINE_MAX_CHROMA else -1


def _uniform_zones(out: np.ndarray, pal: np.ndarray, r_px: float) -> np.ndarray:
    """Colori "a zone" uniformi: ogni pixel prende il colore prevalente nel
    raggio r_px (sfocatura delle quote di ogni colore, poi il più forte); il
    colore "a righe" resta dov'era, sopra (occhiali, sopracciglia, bocca)."""
    from scipy.ndimage import gaussian_filter
    k = len(pal)
    mk = out >= 0
    line = _line_color(out, pal)
    sig = max(1.0, r_px / 2.0)
    q = np.stack([gaussian_filter(((out == j) & mk).astype(np.float32), sig) for j in range(k)])
    if line >= 0:
        q[line] = -1.0
    zones = q.argmax(0).astype(np.int16)
    res = np.where(mk, zones, -1).astype(np.int16)
    if line >= 0:
        res[out == line] = line
    return res


def photo_labels(photo: np.ndarray, mask: np.ndarray, pal: np.ndarray,
                 mm_px: "float | None" = None, raw: "list | None" = None,
                 line_mm: float = LINE_MM) -> np.ndarray:
    """Colori divisi sulla FOTO (non nel 3D): ogni pixel del soggetto prende
    il colore della tavolozza più vicino, poi un filtro "moda" toglie i
    puntini e i bordi sfumati (come la sagoma). Così gli occhi bianchi di
    un peluche rosa restano ovali netti invece di chiazze.
    Torna un'immagine di indici (-1 = fuori dal soggetto)."""
    from PIL import ImageFilter
    side = photo.shape[0]
    im, m = Image.fromarray(photo), Image.fromarray(mask.astype(np.uint8) * 255)
    if side > PHOTO_LABEL_SIDE:
        im = im.resize((PHOTO_LABEL_SIDE, PHOTO_LABEL_SIDE), Image.LANCZOS)
        m = m.resize((PHOTO_LABEL_SIDE, PHOTO_LABEL_SIDE), Image.NEAREST)
    a = np.asarray(im, np.float32)
    mk = np.asarray(m) > 127
    # il bordo della sagoma (luce radente, sfumature col fondo) dà colori
    # falsi, per esempio una riga bianca tutt'intorno: lì decide il modello
    from scipy.ndimage import binary_erosion
    mk = binary_erosion(mk, iterations=max(2, mk.shape[0] // 170))
    lab = np.full(mk.shape, 255, np.uint8)
    lab[mk] = assign(a[mk], pal).astype(np.uint8)
    # filtro "moda" piccolo (3): il 5 cancellava una narice a 120 mm; i
    # puntini veri li toglie _clean_features
    lab = np.asarray(Image.fromarray(lab, "L").filter(ImageFilter.ModeFilter(3)))
    out = lab.astype(np.int16)
    out[(~mk) | (lab == 255)] = -1
    if raw is not None:
        raw.append(out.copy())          # prima della pulizia (per i colori da proporre)
    zone_mm = _t("ZONE_MM")
    if zone_mm > 0 and mm_px is not None and (out >= 0).any():
        out = _uniform_zones(out, pal, zone_mm / (mm_px * side / out.shape[0]))
    if mm_px is not None:
        # mm per pixel alla risoluzione di lavoro
        out = _clean_features(out, out >= 0, mm_px * side / out.shape[0], line_mm, pal)
    return out


def labels_on_front(lg: np.ndarray, cam, plab: np.ndarray, box=None,
                    depth_tol: "float | None" = None) -> np.ndarray:
    """Etichetta di colore presa dalla foto per i punti della fascia che si
    vedono bene dalla camera (-1 per gli altri: li decide il modello)."""
    return front_labels(lg, cam, plab, box, depth_tol)[0]


def front_labels(lg: np.ndarray, cam, plab: np.ndarray, box=None,
                 depth_tol: "float | None" = None):
    """Come labels_on_front, più le QUOTE di ogni colore (n_fascia x k):
    quanta parte del pezzetto di foto che cade su un punto è nera, bianca,
    rosa... Il confine fra due colori passa così dove dice la foto anche in
    mezzo a un punto della griglia (come l'antialiasing dei caratteri): righe
    lisce e di spessore costante invece di scalette e grumi."""
    from scipy.ndimage import gaussian_filter
    band, u, v, w = _front(lg, cam, box, depth_tol)
    side = plab.shape[0]
    px = np.clip(np.round(u * (side - 1)).astype(int), 0, side - 1)
    py = np.clip(np.round(v * (side - 1)).astype(int), 0, side - 1)
    lab = plab[py, px].astype(np.int16)
    # la foto conta fino a ~75 gradi dalla camera (w >= FRONT_MIN_W): con 0,5
    # (~60 gradi) le ciglia in alto, dove la testa curva, finivano al retro
    lab[w < FRONT_MIN_W] = -1
    k = int(plab.max()) + 1 if (plab >= 0).any() else 1
    # grandezza di un punto della griglia nella foto (pixel)
    h = float(box[1]) if box is not None else 2 * RADIUS / (lg.shape[0] - 1)
    f = 1.0 / math.tan(math.radians(FOVY / 2))
    d = float(cam[0])
    sigma = max(0.5, 0.5 * h * side * f / (2 * d))
    fx = np.clip(u * (side - 1), 0, side - 1)
    fy = np.clip(v * (side - 1), 0, side - 1)
    x0 = np.minimum(fx.astype(int), side - 2)
    y0 = np.minimum(fy.astype(int), side - 2)
    ax, ay = fx - x0, fy - y0
    cov = np.zeros((len(u), k), np.float32)
    for j in range(k):
        c = gaussian_filter((plab == j).astype(np.float32), sigma)
        cov[:, j] = (c[y0, x0] * (1 - ax) * (1 - ay) + c[y0, x0 + 1] * ax * (1 - ay)
                     + c[y0 + 1, x0] * (1 - ax) * ay + c[y0 + 1, x0 + 1] * ax * ay)
    tot = cov.sum(1, keepdims=True)
    soft = np.where(tot > 1e-3, cov / np.maximum(tot, 1e-6), 0.0).astype(np.float32)
    return lab, soft


# colori dei filamenti più comuni: i colori proposti si agganciano a questi
# se sono vicini (il bianco degli occhi in foto esce rosato, il rosa spento)
FILAMENTS = ["#ffffff", "#000000", "#8e9089", "#d1d3d5", "#c12e1f", "#ff6a13", "#f4ee2a",
             "#00ae42", "#164b35", "#0a2989", "#0086d6", "#5e43b7", "#f55a74", "#e8afcf",
             "#ec008c", "#f7e6de", "#9d432c", "#e4bd68", "#a6a9aa", "#7c4b00",
             "#f2c4a0",   # pelle (2026-12-01, pupazzetto: prima la pelle finiva sull'oro, giallo)
             "#d9a07a", "#a5694a",   # pelle più scura (sulle foto vere la pelle chiara usciva oro)
             "#4a2e1f",   # marrone scuro (capelli castani: uscivano grigi)
             "#0056b8"]   # blu cobalto (2026-12-02: la maglia blu viva del pupazzetto usciva viola)
SNAP_DE = 30.0


def snap_filaments(cols: np.ndarray) -> np.ndarray:
    """Ogni colore al filamento comune più vicino (distanza Lab < SNAP_DE),
    senza che due colori finiscano sullo stesso filamento."""
    fil = cutout.parse_hex(FILAMENTS)
    tok = _TUNE.set({**(_TUNE.get() or {}), "L_WEIGHT": 1.0})
    try:
        a, b = _lab(cols), _lab(fil)
    finally:
        _TUNE.reset(tok)
    d = np.sqrt(((a[:, None, :] - b[None]) ** 2).sum(-1))
    # quasi senza tinta: chiaro = bianco, scuro = nero (in foto il bianco
    # esce grigio chiaro e un ricamo nero sottile grigio scuro)
    chroma = np.hypot(a[:, 1], a[:, 2])
    neutral = chroma < 12
    d[neutral & (a[:, 0] > 70), FILAMENTS.index("#ffffff")] = 0.0
    d[neutral & (a[:, 0] < 50), FILAMENTS.index("#000000")] = 0.0
    out, used = np.asarray(cols, np.float32).copy(), set()
    for i in np.argsort(d.min(1)):
        for j in np.argsort(d[i]):
            if d[i, j] > SNAP_DE:
                break
            if j not in used:
                out[i] = fil[j]
                used.add(int(j))
                break
            # il filamento più vicino è già preso: un altro solo se è quasi
            # uguale, altrimenti resta il colore della foto (la pelle
            # finiva sull'oro e il rosso delle scarpe sul rosa, 2026-12-02)
            if d[i, j] > 12.0:
                break
    return out


L_WEIGHT = 0.35   # quanto conta la luminosità nella distanza fra colori
# Pupazzetto: con 5 colori veri (pelle, capelli, maglia, pantaloni, scarpe)
# e 4 filamenti si unisce per primo il colore piccolo e simile (Ward: costo
# = distanza² x n1·n2/(n1+n2)), non la coppia più vicina a ogni costo: le
# scarpe (5%) restavano e la pelle (26%) spariva nell'azzurro.
PALETTE_WARD = False
# Pupazzetto: confini fra i colori ammorbiditi di tanti mm (0 = come prima,
# mezzo punto di griglia): i colori sono pochi e pieni, le isole piccole
# (puntini blu sulla camicia, pelle sui pantaloni) sono errori e prendono
# il colore attorno.
REGION_MM = 0.0
# Pupazzetto: colore proposto = il colore medio della zona (l'immagine non
# ha ombre); con la "metà più chiara" la camicia a quadretti bianchi e
# azzurri usciva grigio chiaro.
SHOWN_MEAN = False
# Pupazzetto (2026-12-01, feedback utente su una foto vera: camicia a
# quadri a chiazze, occhiali persi, superficie a fossette):
# ZONE_MM: sull'immagine i colori "a zone" (pelle, maglia, pantaloni) si
# uniformano prendendo il colore prevalente nel raggio di tanti mm (il
# tartan diventa una maglia blu); il colore "a righe" (il nero: occhiali,
# sopracciglia, bocca) resta com'è, sopra.
ZONE_MM = 0.0
# MESH_SMOOTH: passate di levigatura di Taubin sulla superficie del pezzo
# (prima di dividerla nei colori): toglie le fossette della griglia senza
# rimpicciolire il pezzo come una sfocatura.
MESH_SMOOTH = 0
# PROVATO E SCARTATO (2026-12-01): sul retro il colore del punto visto più
# vicino invece di quello del modello: dietro la testa e sulla coda di
# cavallo il punto più vicino è il viso (usciva color pelle).

# Regolazioni diverse per un tipo di idea (2026-12-01, pupazzetto): valgono
# solo dentro quella costruzione (contextvar: due richieste insieme non si
# disturbano). _t("NOME") = la regolazione attiva o la costante del modulo.
import contextvars as _cv
_TUNE: "_cv.ContextVar[dict | None]" = _cv.ContextVar("photo_object_tune", default=None)


def _t(name: str):
    d = _TUNE.get()
    return d[name] if d and name in d else globals()[name]


def _lab(rgb: np.ndarray) -> np.ndarray:
    """RGB 0..255 -> Lab con la luminosità pesata L_WEIGHT: le ombre della
    foto cambiano soprattutto la luminosità, non la tinta, quindi due rosa
    (in luce e in ombra) restano vicini e il bianco degli occhi no."""
    c = np.asarray(rgb, np.float32) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]],
                 np.float32)
    xyz = c @ m.T / np.array([0.9505, 1.0, 1.089], np.float32)
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    L = 116 * f[..., 1] - 16
    A = 500 * (f[..., 0] - f[..., 1])
    B = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L * _t("L_WEIGHT"), A, B], -1)


def line_colors(lab: np.ndarray, mm_px: float, line_mm: float = 2 * LINE_MM) -> Tuple[int, ...]:
    """Colori fatti soprattutto di righe sottili (almeno metà della loro area
    sparisce con un'apertura larga line_mm): contorni, ragnatele, ciglia."""
    from scipy.ndimage import binary_opening
    r = max(1, int(round(line_mm / mm_px / 2)))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disk = xx ** 2 + yy ** 2 <= r * r
    out = []
    for j in range(int(lab.max()) + 1):
        m = lab == j
        n = int(m.sum())
        if n and binary_opening(m, structure=disk).sum() < 0.5 * n:
            out.append(j)
    return tuple(out)


SHADE_FACTOR = 0.2   # un pixel "in ombra" di un colore conta così vicino a lui


def assign(colors: np.ndarray, pal: np.ndarray) -> np.ndarray:
    """Come nearest, ma un pixel con la stessa tinta di un colore della
    tavolozza e più scuro di lui (il rosso del costume in ombra) va a quel
    colore e non al nero: prima metà del rosso in ombra diventava nera."""
    a, b = _lab(colors), _lab(pal)
    d = ((a[:, None, :] - b[None]) ** 2).sum(-1)
    ca = np.hypot(a[:, 1], a[:, 2])
    ha = np.arctan2(a[:, 2], a[:, 1])
    for j in range(len(pal)):
        cb = math.hypot(b[j, 1], b[j, 2])
        if cb < 10:
            continue
        dh = np.abs(np.angle(np.exp(1j * (ha - math.atan2(b[j, 2], b[j, 1])))))
        shade = (ca >= 10) & (dh <= math.radians(SHADE_HUE_DEG)) & (a[:, 0] < b[j, 0])
        d[shade, j] *= SHADE_FACTOR
    return d.argmin(1)


def nearest(colors: np.ndarray, pal: np.ndarray) -> np.ndarray:
    """Indice del colore della tavolozza più vicino (distanza _lab)."""
    a, b = _lab(colors), _lab(pal)
    return ((a[:, None, :] - b[None]) ** 2).sum(-1).argmin(1)


MUD_DE = 25.0        # unendo due colori più lontani di così non si fa la media
DARK_L = 25.0        # luminosità (Lab vera) sotto cui un colore è "quasi nero"


def shown_colors(img: np.ndarray, raw: np.ndarray, pal: np.ndarray) -> np.ndarray:
    """Colori da proporre per le zone della foto (img RGB float, raw =
    etichette prima della pulizia, della stessa misura): di ogni zona la
    metà più chiara dei pixel (le ombre non sono il colore dell'oggetto);
    per i colori quasi neri la mediana (la metà chiara del nero sono i bordi
    sfumati col rosso: usciva un bordeaux invece del nero)."""
    lum = img @ np.array([0.299, 0.587, 0.114], np.float32)
    show = np.asarray(pal, np.float32).copy()
    if _t("SHOWN_MEAN"):
        return show
    for j in range(len(pal)):
        sel = raw == j
        if sel.sum() < 20:
            continue
        if _lab(pal[j])[0] / _t("L_WEIGHT") < DARK_L:
            show[j] = np.median(img[sel], axis=0)
        else:
            show[j] = img[sel & (lum >= np.median(lum[sel]))].mean(0)
    return show
SHADE_HUE_DEG = 20.0  # stessa tinta entro questo angolo


def _shade_of(m, lit, dark) -> bool:
    """m è lit in ombra (verso dark, quasi nero)? Stessa tinta di lit, più
    scuro di lit, e con colore abbastanza da avere una tinta."""
    lm, ll, ld = _lab(m), _lab(lit), _lab(dark)
    if ld[0] / _t("L_WEIGHT") >= DARK_L or lm[0] >= ll[0]:
        return False
    cm, cl = math.hypot(lm[1], lm[2]), math.hypot(ll[1], ll[2])
    if cm < 10 or cl < 10:
        return False
    d = abs(math.degrees(math.atan2(lm[2], lm[1]) - math.atan2(ll[2], ll[1]))) % 360
    return min(d, 360 - d) <= SHADE_HUE_DEG


def distinct_palette(a: np.ndarray, k: int) -> np.ndarray:
    """k colori DIVERSI fra loro (RGB 0..255, dal più chiaro al più scuro).

    Il k-means semplice dà i gruppi più grandi: su un peluche rosa sceglie
    rosa chiaro e rosa in ombra e perde il bianco degli occhi e il nero
    dei contorni. Qui: 10 gruppi, poi si uniscono le coppie di colori più
    vicine (senza guardare quanto sono grandi) finché ne restano k; i
    gruppi minuscoli (< 0,3%, bordi sfumati) si uniscono per primi."""
    a = np.asarray(a, np.float32)
    if len(a) == 0:
        return np.full((k, 3), 255.0, np.float32)
    k0 = max(k, 10)
    c = cutout.palette_of(a, k0).astype(np.float64)
    lab = nearest(a, c)
    cnt = np.bincount(lab, minlength=len(c)).astype(np.float64)
    groups = [(c[j], cnt[j]) for j in range(len(c)) if cnt[j] > 0]
    tiny = 0.003 * len(a)

    def mixture():
        """Un gruppo che sta a metà strada fra altri due (non più grande di tutti e due) è il
        bordo sfumato fra due colori (es. righe nere sottili sul rosa):
        torna (gruppo, colore a cui unirlo) o None."""
        L = [_lab(g[0]) for g in groups]
        best = None
        for m in range(len(groups)):
            for x in range(len(groups)):
                for y in range(x + 1, len(groups)):
                    if m in (x, y) or groups[m][1] > max(groups[x][1], groups[y][1]):
                        continue
                    seg = L[y] - L[x]
                    ll = float((seg ** 2).sum())
                    if ll < 1e-6:
                        continue
                    t = float(((L[m] - L[x]) * seg).sum()) / ll
                    if not 0.15 <= t <= 0.85:
                        continue
                    off = float(np.sqrt(((L[x] + t * seg - L[m]) ** 2).sum())) / math.sqrt(ll)
                    if off < 0.2 and (best is None or off < best[0]):
                        to = x if t < 0.5 else y
                        # OMBRA, non bordo: fra un colore e il quasi nero, con la
                        # stessa tinta del colore -> va col colore (il rosso in
                        # ombra di un costume finiva nel nero, che poi si mangiava
                        # anche il blu: restavano due rossi, uno agganciato all'arancione)
                        for lit, dark in ((x, y), (y, x)):
                            if _shade_of(groups[m][0], groups[lit][0], groups[dark][0]):
                                to = lit
                        best = (off, m, to)
        return None if best is None else best[1:]

    while len(groups) > k:
        small = [i for i, g in enumerate(groups) if g[1] < tiny]
        ward = _t("PALETTE_WARD")
        mix = None if small or ward else mixture()
        if small:
            i = small[0]
            j = min((q for q in range(len(groups)) if q != i),
                    key=lambda q: ((_lab(groups[q][0]) - _lab(groups[i][0])) ** 2).sum())
        elif mix is not None:
            i, j = mix
        else:
            best = None
            for x in range(len(groups)):
                for y in range(x + 1, len(groups)):
                    d = ((_lab(groups[x][0]) - _lab(groups[y][0])) ** 2).sum()
                    if ward:
                        d *= groups[x][1] * groups[y][1] / (groups[x][1] + groups[y][1])
                    if best is None or d < best[0]:
                        best = (d, x, y)
            _d, i, j = best
        (ci, ni), (cj, nj) = groups[i], groups[j]
        if ((_lab(ci) - _lab(cj)) ** 2).sum() > MUD_DE ** 2:
            # colori lontani (bianco degli occhi e nero, con 3 colori sul
            # costume rosso e blu): la media sarebbe un grigio-malva che non
            # c'è nella foto; resta il colore del gruppo più grande
            groups[j] = ((ci if ni > nj else cj), ni + nj)
        else:
            groups[j] = ((ci * ni + cj * nj) / (ni + nj), ni + nj)
        groups.pop(i)
    out = np.array([g[0] for g in groups], np.float32)
    while len(out) < k:
        out = np.vstack([out, out[-1:]])
    lum = out @ np.array([0.299, 0.587, 0.114], np.float32)
    return out[np.argsort(-lum)]


def color_regions(lg: np.ndarray, col: np.ndarray, k: int,
                  fixed: "np.ndarray | None" = None,
                  front: "np.ndarray | None" = None,
                  shell: "float | None" = None,
                  soft: "np.ndarray | None" = None,
                  no_back: "Tuple[int, ...]" = (),
                  sigma: float = 0.5) -> Tuple[np.ndarray, np.ndarray, List[int]]:
    """Divide lo spazio in k zone di colore.

    Il colore conta solo vicino alla superficie (fascia |lg| < 1,5): lì
    ogni punto prende il colore della tavolozza più vicino (k-means sui
    colori del modello, oppure i colori scelti dall'utente in `fixed`,
    RGB 0..255). Dentro e fuori il colore è quello del punto della fascia
    più vicino; poi una sfocatura toglie i puntini.
    Torna: campi (k, n, n, n) "la zona j vince" (> 0 dove vince j), la
    tavolozza (k x 3, 0..255) e quanti punti della fascia ha ogni colore."""
    from scipy.ndimage import distance_transform_edt, gaussian_filter
    band = np.abs(lg) < 1.5
    if not band.any():
        band = lg > 0
    c = col[band] * 255.0
    pal = np.asarray(fixed, np.float32) if fixed is not None else distinct_palette(c, k)
    lab_b = nearest(c, pal)
    if front is not None and (front >= 0).any():
        # davanti: le etichette della foto. Retro: il colore del modello,
        # confrontato con come il modello stesso rende ogni colore sul
        # davanti (i suoi colori sono spenti: il rosa esce grigio-rosa)
        seen = front >= 0
        cal = np.array([c[seen & (front == j)].mean(0) if (seen & (front == j)).sum() >= 20 else pal[j]
                        for j in range(len(pal))], np.float32)
        # il retro non si vede nella foto e TripoSR tende a ricopiarci il
        # davanti (una "faccia fantasma"): lì vince il colore principale,
        # gli altri solo se il modello li indica con decisione
        fcount = np.bincount(front[seen], minlength=len(pal))
        main = int(fcount.argmax())
        dl = ((_lab(c)[:, None, :] - _lab(cal)[None]) ** 2).sum(-1)
        dl[:, main] *= _t("BACK_MAIN_BIAS")
        # sul retro solo i colori che sul davanti coprono una parte vera: i
        # dettagli piccoli (righe, pupille) il modello non li vede, la sua
        # "versione" del nero è un rosa scuro e le ombre del retro ci finirebbero
        dl[:, fcount < _t("BACK_MIN_SHARE") * seen.sum()] = np.inf
        # né i colori fatti di righe (la ragnatela nera: il 20% del davanti,
        # ma sul retro diventava una macchia nera dove il rosso è in ombra)
        for j in no_back:
            dl[:, j] = np.inf
        dl[:, main] = np.minimum(dl[:, main], 1e30)
        lab_b = np.where(seen, front, dl.argmin(1))
    lab = np.zeros(lg.shape, np.int16)
    lab[band] = lab_b
    dist, idx = distance_transform_edt(~band, return_distances=True, return_indices=True)
    lab = lab[tuple(idx)]
    counts = [int((lab_b == j).sum()) for j in range(len(pal))]
    if shell is not None:
        # i colori della superficie sono un guscio: dentro tutto del colore
        # principale (senza, dietro gli occhi bianchi c'era un blocco bianco
        # nascosto: 18 g di filamento e centinaia di cambi in più)
        lab[(lg > 0) & (dist > shell)] = int(np.argmax(counts))
    if soft is not None and front is not None:
        # quote dei colori (dalla foto) sui punti visti, 0/1 sugli altri;
        # dentro e fuori quelle del punto della fascia più vicino
        K = len(pal)
        oh = np.eye(K, dtype=np.float32)[np.clip(lab_b, 0, K - 1)]
        seen = (front >= 0) & (soft.sum(1) > 0.5)
        oh[seen] = soft[seen][:, :K]
        bidx = np.full(lg.shape, -1, np.int32)
        bidx[band] = np.arange(int(band.sum()), dtype=np.int32)
        near = bidx[tuple(idx)]
        if shell is not None:
            deep = (lg > 0) & (dist > shell)
        ind = []
        for j in range(K):
            q = oh[:, j][near]
            if shell is not None:
                q[deep] = 1.0 if j == int(np.argmax(counts)) else 0.0
            # le righe (il nero di occhiali e bocca) restano sottili e nette
            ind.append(gaussian_filter(q, 0.5 if j in no_back else sigma))
        ind = np.stack(ind)
    else:
        ind = np.stack([gaussian_filter((lab == j).astype(np.float32), 0.6) for j in range(len(pal))])
    wins = np.empty_like(ind)
    for j in range(len(pal)):
        others = np.delete(ind, j, axis=0)
        wins[j] = ind[j] - (others.max(0) if len(others) else 0.0)
    return wins, pal, counts


# ------------------------------------------------------------ ritocchi 3D
# (2026-11-26, richiesta dell'utente: modificare il 3D generato come nei
# programmi che aggiustano le scansioni.) Tutto si fa sul CAMPO della forma
# (lg, > 0 dentro), prima di estrarre la superficie: il pezzo resta sempre
# chiuso e stampabile e le zone di colore seguono la forma ritoccata.
# Ritocchi cliccati sull'anteprima: lista [op, x, y, z, r] in coordinate del
# modello (cubo [-0,87, 0,87]^3, le stesse a ogni dettaglio e misura), op
# 0 = togli, 1 = aggiungi, 2 = liscia.
EDIT_OPS = ("togli", "aggiungi", "liscia")
MAX_EDITS = 300
# per sfocare il campo lo si taglia uguale dentro e fuori: fuori vale fino a
# -10, dentro +4, e sfocato così com'è il pezzo dimagriva invece di lisciarsi
CLIP = 3.0


def parse_edits(raw) -> List[Tuple[int, float, float, float, float]]:
    import json
    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        raise ValueError("Ritocchi non validi: premi «Togli tutti» nei ritocchi a mano e riprova.") from None
    out = []
    for e in data if isinstance(data, list) else []:
        try:
            op, x, y, z, r = int(e[0]), float(e[1]), float(e[2]), float(e[3]), float(e[4])
        except (TypeError, ValueError, IndexError):
            continue
        if op not in (0, 1, 2) or not all(math.isfinite(v) for v in (x, y, z, r)):
            continue
        if max(abs(x), abs(y), abs(z)) > RADIUS + 0.2 or not 0.003 <= r <= 0.5:
            continue
        out.append((op, x, y, z, r))
    if len(out) > MAX_EDITS:
        raise ValueError(f"Al massimo {MAX_EDITS} ritocchi: togli i più vecchi.")
    return out


def _grad_scale(lg: np.ndarray) -> float:
    """Quanto cambia il campo per passo della griglia vicino alla superficie:
    serve per spostare la superficie di "tot passi" senza cambiare la scala
    del campo (le fasce dei colori la usano)."""
    g = np.sqrt(sum(a * a for a in np.gradient(lg)))
    near = g[np.abs(lg) < 1.0]
    return float(np.median(near)) if near.size else 1.0


def touch_up(lg: np.ndarray, p: dict, edits, mm_per_unit: float) -> np.ndarray:
    """I ritocchi sul campo (n^3 sul cubo intero). mm_per_unit: mm del pezzo
    per unità del modello (stima), per gli spessori in mm."""
    from scipy.ndimage import gaussian_filter, map_coordinates
    n = lg.shape[0]
    h = 2 * RADIUS / (n - 1)
    lg = lg.astype(np.float32, copy=True)
    if p.get("sym") == "si":
        # uguale a destra e a sinistra: y è la destra nella foto; specchio
        # attorno al centro della sagoma
        cols = np.flatnonzero((lg > 0).any(axis=(0, 2)))
        if cols.size:
            cj = (cols[0] + cols[-1]) / 2.0
            ii, jj, kk = np.meshgrid(np.arange(n), 2 * cj - np.arange(n), np.arange(n), indexing="ij")
            mir = map_coordinates(lg, [ii, jj, kk], order=1, mode="nearest").astype(np.float32)
            lg = 0.5 * (lg + mir)
    sm = float(p.get("smooth") or 0)
    if sm > 0:
        lg = gaussian_filter(np.clip(lg, -CLIP, CLIP),
                             max(0.3, sm / max(1e-6, mm_per_unit * h)) * 0.9).astype(np.float32)
    g0 = _grad_scale(lg)
    th = float(p.get("thick") or 0)
    if th:
        # distanza vera dalla superficie (in passi): spostare il campo di
        # TripoSR così com'è faceva venire fuori i suoi anelli (pancia del
        # Barbapapa'). Vicino alla superficie la distanza fine la dà il campo.
        from scipy.ndimage import distance_transform_edt
        inside = lg > 0
        sd = (distance_transform_edt(inside) - distance_transform_edt(~inside)).astype(np.float32)
        near = np.abs(lg) < g0
        sd[near] = lg[near] / g0
        off = th / max(1e-6, mm_per_unit * h)
        lg = (gaussian_filter(sd + np.float32(off), 0.7) * g0).astype(np.float32)
    for op, x, y, z, r in edits:
        rs = r / h
        c = (np.array([x, y, z]) + RADIUS) / h
        pad = rs + 3 + (2 * rs if op == 2 else 0)
        i0 = np.maximum(np.floor(c - pad).astype(int), 0)
        i1 = np.minimum(np.ceil(c + pad).astype(int) + 1, n)
        if np.any(i1 <= i0):
            continue
        sl = tuple(slice(a, b) for a, b in zip(i0, i1))
        ax = [np.arange(a, b, dtype=np.float32) - cc for a, b, cc in zip(i0, i1, c)]
        d = np.sqrt(ax[0][:, None, None] ** 2 + ax[1][None, :, None] ** 2 + ax[2][None, None, :] ** 2)
        s = (d - rs) * g0          # > 0 fuori dalla sfera, nella scala del campo
        loc = lg[sl]
        if op == 0:
            lg[sl] = np.minimum(loc, s)
        elif op == 1:
            lg[sl] = np.maximum(loc, -s)
        else:
            w = np.clip(1.0 - d / max(rs, 1e-6), 0.0, 1.0) ** 0.7
            blur = gaussian_filter(np.clip(loc, -CLIP, CLIP), max(1.0, rs / 2.5))
            lg[sl] = loc * (1 - w) + blur * w
    return lg


def _rot(p: dict) -> np.ndarray:
    """Raddrizza: inclina avanti/indietro (attorno a y, il davanti è +x),
    di lato (attorno a x, + = verso destra) e gira attorno alla verticale."""
    a = math.radians(float(p.get("tilt_f") or 0))
    b = math.radians(-float(p.get("tilt_s") or 0))
    c = math.radians(float(p.get("turn") or 0))
    ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    return rz @ rx @ ry


def _mesh(solid) -> S.Mesh:
    mm = solid.to_mesh()
    v = np.asarray(mm.vert_properties, np.float64)[:, :3]
    f = np.asarray(mm.tri_verts, np.int64)
    return v, f


DEFAULT_COLORS = [("Colore 1", "#f2efe9"), ("Colore 2", "#222222"), ("Colore 3", "#c69c84"),
                  ("Colore 4", "#2f5d8a")]
MIN_PIECE_MM3 = 0.3   # zone di colore più piccole di così restano del colore principale (con 1,0 sparivano i tratti delle ciglia a 120 mm)
# griglia delle zone di colore, indipendente da quella della forma: l'oggetto
# occupa solo una parte del cubo, a 128 un occhio del Barbapapa' è largo 6
# punti e si sfrangia; a 256 occhi, pupille, ciglia e bocca si vedono
COLOR_GRID = 256          # cubo più fine su cui si tiene il colore (anteprima vecchia, prove)
COLOR_MM = 0.4            # passo minimo dei colori nell'anteprima
MIN_COLOR_MM = 0.3        # passo minimo dei colori nel pezzo finale
PREVIEW_COLOR_POINTS = 6_000_000   # punti della griglia dei colori: anteprima
FINAL_COLOR_POINTS = 20_000_000    # e pezzo finale (il passo si adatta alla misura)
MAX_COLOR_POINTS = 30_000_000
def _taubin(m, iters: int, lam: float = 0.5, mu: float = -0.53):
    """Levigatura di Taubin (passo che liscia + passo che rigonfia): toglie
    le fossette senza rimpicciolire. Se il pezzo non resta valido, quello di prima."""
    import manifold3d as m3
    from scipy.sparse import coo_matrix, diags
    mesh = m.to_mesh()
    v = np.asarray(mesh.vert_properties, np.float64)[:, :3].copy()
    f = np.asarray(mesh.tri_verts, np.int64)
    n = len(v)
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    e = np.vstack([e, e[:, ::-1]])
    a = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n)).tocsr()
    a.data[:] = 1.0
    deg = np.asarray(a.sum(1)).ravel()
    deg[deg == 0] = 1.0
    w = diags(1.0 / deg) @ a
    for _ in range(iters):
        v = v + lam * (w @ v - v)
        v = v + mu * (w @ v - v)
    try:
        out = m3.Manifold(m3.Mesh(vert_properties=v.astype(np.float32), tri_verts=f.astype(np.uint32)))
    except Exception:
        return m
    if out.status() != m3.Error.NoError or out.is_empty() or out.volume() < 0.9 * m.volume():
        return m
    return out


BACK_MAIN_BIAS = 0.4    # sul retro la distanza dal colore principale conta meno
BACK_MIN_SHARE = 0.08   # sul retro solo i colori che coprono almeno l'8% del davanti (occhi del Barbapapa' ~4%, nero del panda ~40%)
SHELL_MM = 1.2   # spessore dei colori sulla superficie; dentro, il colore principale


def build_oggetto(p: dict, colors: List[str], preview: bool) -> S.Model:
    import manifold3d as m3
    from .ideas3d import _img, _model
    ctx = _Ctx(0)
    tri, shown_png, how = triplane(_img(p))
    if how == "sfondo":
        ctx.notes.append("Ritaglio automatico non disponibile: ho stimato lo sfondo dai bordi. "
                         "Se l'oggetto esce strano, usa una foto con lo sfondo uniforme.")
    # anteprima a 96: a 72 il naso e i dettagli piccoli spariscono (6 s contro 3)
    n = min(96, int(p["quality"])) if preview else int(p["quality"])
    grid, _col = fields_grid(tri, n)
    lg = log_field(grid)
    H = float(p["height"])
    frac = float(p["flat"]) / 100.0
    edits = parse_edits(p.get("edits"))
    rmat = _rot(p)
    turned = not np.allclose(rmat, np.eye(3))
    if edits or p.get("sym") == "si" or float(p.get("smooth") or 0) or float(p.get("thick") or 0):
        rows = np.flatnonzero((lg > 0).any(axis=(0, 1)))
        hz = (rows[-1] - rows[0] + 1) * 2 * RADIUS / (n - 1) if rows.size else 1.0
        lg = touch_up(lg, p, edits, H / max(1e-6, hz * (1 - frac)))
    parts = _level_set(lg).decompose()
    if not parts:
        raise ValueError("Il modello non ha riconosciuto un oggetto: prova una foto con il soggetto "
                         "intero, ben illuminato, su uno sfondo semplice." if not edits else
                         "Con questi ritocchi non resta niente: annulla l'ultimo ritocco.")
    solid = max(parts, key=lambda q: q.volume())
    if p.get("pieces") == "tutti" and len(parts) > 1:
        # anche i pezzi staccati (non le briciole): si stampano insieme
        keep = [q for q in parts if q.volume() >= 0.02 * solid.volume()]
        solid = m3.Manifold.batch_boolean(keep, m3.OpType.Add) if len(keep) > 1 else solid
        if len(keep) > 1:
            ctx.notes.append("Il pezzo è fatto di più parti staccate: si stampano insieme ma restano "
                             "separate (incollale, o uniscile con «Aggiungi» nei ritocchi a mano).")
    elif len(parts) > 1 and edits:
        small = [q for q in parts if q is not solid and q.volume() >= 0.02 * solid.volume()]
        if small:
            ctx.notes.append("Dopo i ritocchi ci sono parti staccate dal pezzo principale: le ho tolte. "
                             "Per tenerle scegli «Pezzi staccati: tienili».")

    def turn(m):
        if not turned:
            return m
        return m.transform(np.hstack([rmat, np.zeros((3, 1))]))

    if int(_t("MESH_SMOOTH")) > 0:
        solid = _taubin(solid, int(_t("MESH_SMOOTH")))

    # TripoSR: z in alto. Misure in mm e piedi sul piatto
    bb = turn(solid).bounding_box()
    lo, hi = bb[:3], bb[3:]
    # riquadro nelle coordinate del modello (prima di raddrizzare): lì si
    # calcolano i colori. Col riquadro del pezzo girato l'oggetto usciva dalla
    # griglia dei colori e manifold3d.level_set andava in crash
    fbb = solid.bounding_box()
    flo, fhi = fbb[:3], fbb[3:]
    # dopo il taglio sotto il pezzo resta alto esattamente H
    k = H / max(1e-6, (hi[2] - lo[2]) * (1 - frac))
    cut = (hi[2] - lo[2]) * k * frac
    lift = 2.0 - 0.3 if p["base"] == "basetta" else 0.0
    ctr = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2])
    # mm del pezzo = (R * punto - ctr) * k + (0, 0, lift - cut)
    frame = {"rot": [[round(float(v), 6) for v in r] for r in rmat],
             "c": [round(float(v), 6) for v in ctr], "k": round(float(k), 6),
             "dz": round(float(lift - cut), 6)}

    def place(m):
        m = turn(m).translate((-ctr[0], -ctr[1], -ctr[2])).scale((k, k, k))
        if cut > 0:
            # taglio piano sotto: appoggia bene e non serve la colla
            m = m.trim_by_plane((0, 0, 1), cut).translate((0, 0, -cut))
        return m.translate((0, 0, lift)) if lift else m

    # zone di colore (stesse coordinate del solido, poi spostate come lui)
    ncol = 1 if p.get("_one_color") else int(p["ncolors"])
    auto = p["palette"] == "foto"
    pieces: List[Tuple[int, object]] = []
    base_c = 0
    cols = list(colors)
    if ncol > 1:
        fixed = None if auto else cutout.parse_hex(colors[:ncol])
        # griglia dei colori in MILLIMETRI, solo nel riquadro dell'oggetto:
        # a 120 mm un cubo 256 dava punti da 0,9 mm (bordi sfrangiati)
        # passo: fine per gli oggetti piccoli, più largo per i grandi, a parità
        # di punti (tempo): a 60 mm l'anteprima è fine quasi come il finale
        size_mm = (np.asarray(fhi) - np.asarray(flo)) * k
        vol = float(np.prod(size_mm + 1.0))
        if preview:
            step = max(COLOR_MM, float(np.cbrt(vol / PREVIEW_COLOR_POINTS)))
        else:
            step = max(MIN_COLOR_MM, float(np.cbrt(vol / FINAL_COLOR_POINTS)))
        hc = step / k
        lo_b = np.maximum(np.asarray(flo) - 3 * hc, -RADIUS)
        hi_b = np.minimum(np.asarray(fhi) + 3 * hc, RADIUS)
        shp = np.ceil((hi_b - lo_b) / hc).astype(int) + 1
        if shp.prod() > MAX_COLOR_POINTS:
            hc *= float(np.cbrt(shp.prod() / MAX_COLOR_POINTS))
            shp = np.ceil((hi_b - lo_b) / hc).astype(int) + 1
        box = (lo_b, hc, tuple(int(v) for v in shp))
        shell_mm = SHELL_MM
        shell = shell_mm / (k * hc)          # spessore del guscio colorato, in passi
        g_c, col = fields_box(tri, box)
        # la superficie su cui si mettono i colori è quella VERA del pezzo:
        # il campo della forma (griglia scelta) letto sui punti fini. Col campo
        # fine ricalcolato le due superfici a 120 mm/128 distavano fino a 2 mm
        # e le ciglia restavano sepolte sotto la pelle rosa
        from scipy.ndimage import map_coordinates
        o0, h0, _shp0 = cube(n)
        ax = _axes(box)
        lg_c = np.empty(box[2], np.float32)
        gy, gz = np.meshgrid((ax[1] - o0[1]) / h0, (ax[2] - o0[2]) / h0, indexing="ij")
        for i, xv in enumerate(ax[0]):
            pts = np.stack([np.full(gy.shape, (xv - o0[0]) / h0), gy, gz])
            lg_c[i] = map_coordinates(lg, pts, order=1, mode="nearest")
        ph = photo_of(_img(p))
        cam = fit_camera(log_field(fields_grid(tri, 128)[0]), ph[1]) if ph is not None else None
        if cam is not None and cam[3] >= 0.85:
            photo, pmask = ph
            px = photo[pmask].astype(np.float32)
            if len(px) > 200000:
                px = px[np.random.default_rng(3).choice(len(px), 200000, replace=False)]
            pal = np.asarray(fixed, np.float32) if fixed is not None else distinct_palette(px, ncol)
            rows = np.flatnonzero(pmask.any(1))
            mm_px = float((fhi[2] - flo[2]) * k) / max(1, rows[-1] - rows[0] + 1)
            raw: list = []
            # righe e puntini larghi almeno ~2 punti della griglia dei colori:
            # più sottili, dopo la sfocatura dei bordi il colore intorno vince
            # e spariscono (narici e ciglia nell'anteprima a 120 mm)
            plab = photo_labels(photo, pmask, pal, mm_px, raw, max(LINE_MM, LINE_STEPS * step))
            flab, fsoft = front_labels(lg_c, cam, plab, box, (shell_mm + 1.0) / k)
            wins, pal, counts = color_regions(lg_c, col, ncol, pal, flab,
                                              shell, fsoft, line_colors(raw[0], mm_px * photo.shape[0] / raw[0].shape[0]),
                                              sigma=max(0.5, _t("REGION_MM") / step))
            if auto:
                # colori da proporre: di ogni zona della foto la metà più
                # chiara dei pixel (le ombre non sono il colore dell'oggetto)
                side = plab.shape[0]
                small = np.asarray(Image.fromarray(photo).resize((side, side), Image.LANCZOS), np.float32)
                # sulle zone originali: le righe ingrossate comprendono anche
                # pixel rosa e bianchi (il nero usciva grigio chiaro)
                show = shown_colors(small, raw[0], pal)
                cols = cutout.hex_colors(snap_filaments(show)) + list(colors[ncol:])
        else:
            if ph is not None:
                ctx.notes.append("La forma ricostruita non combacia abbastanza con la foto: i colori "
                                 "li prendo dal modello (meno dettagliati).")
            wins, pal, counts = color_regions(lg_c, col, ncol, fixed, shell=shell)
            if auto:
                cols = cutout.hex_colors(pal) + list(colors[ncol:])
        base_c = int(np.argmax(counts))
        taken = None
        for j in range(len(pal)):
            if j == base_c or counts[j] == 0:
                continue
            # la zona solo attorno al pezzo (lg > -1): dentro non cambia niente,
            # ma non arriva ai bordi della griglia, dove manifold3d.level_set
            # va in crash nativo (sfera di prova con i ritocchi, 2026-11-26)
            reg = solid ^ _level_set(np.where(lg_c > -1.0, wins[j], -1.0).astype(np.float32),
                                     out=-1.0, box=box)
            if taken is not None:
                reg = reg - taken
            keep = [q for q in reg.decompose() if q.volume() * k ** 3 >= MIN_PIECE_MM3]
            if not keep:
                continue
            reg = m3.Manifold.batch_boolean(keep, m3.OpType.Add) if len(keep) > 1 else keep[0]
            pieces.append((j, reg))
            taken = reg if taken is None else taken + reg
        rest = solid - taken if taken is not None else solid
        pieces.insert(0, (base_c, rest))
        if len(pieces) < ncol:
            ctx.notes.append("Alcuni colori della foto coprivano zone troppo piccole per stamparle: "
                             "le ho lasciate del colore principale.")
    else:
        pieces = [(0, solid)]

    out: List[Part] = []
    for c, m in pieces:
        m = place(m)
        if not m.is_empty():
            out.append(Part(f"Colore {c + 1}", c, _mesh(m)))
    if not out:
        raise ValueError("Dopo il taglio sotto non resta niente: riduci «Taglio piano sotto».")
    if p["base"] == "basetta":
        b = place(solid).bounding_box()
        rad = max(b[3] - b[0], b[4] - b[1]) / 2 + 3
        disc = m3.Manifold.cylinder(2.0, rad, rad, 96)
        # la basetta non entra nell'oggetto: il pezzo sopra la tocca e basta
        disc = disc - m3.Manifold.batch_boolean([place(m) for _c, m in pieces], m3.OpType.Add)
        out.append(Part("Basetta", base_c, _mesh(disc)))
    ctx.notes.append("SPERIMENTALE: il retro dell'oggetto (forma e colori) lo immagina il modello. "
                     "Va bene per soprammobili e figurine, non per pezzi con misure precise.")
    if ncol > 1:
        ctx.notes.append("Sul davanti i colori vengono dalla foto, sul retro li immagina il modello. "
                         "I dettagli più piccoli di mezzo millimetro (una bocca disegnata) si perdono.")
    ctx.notes.append("Si stampa con i supporti attivi (li accendo io) e strati da 0,12-0,16 mm.")
    process_set = {"enable_support": "1"}
    if ncol > 1:
        # supporti col colore principale (di serie usano il filamento 1, che
        # può essere il bianco degli occhi: 11 g di bianco buttati)
        process_set["support_filament"] = str(base_c + 1)
        process_set["support_interface_filament"] = str(base_c + 1)
    if edits:
        ctx.notes.append("Ci sono ritocchi a mano: restano anche se cambi misura, colori o dettaglio.")
    return _model(out, cols, [l for l, _c in (FIGURE_COLORS if len(cols) > len(DEFAULT_COLORS) else DEFAULT_COLORS)], ctx.notes,
                  image_png=shown_png, process_set=process_set, auto_colors=auto and ncol > 1,
                  edit_frame=frame)


DESC = ("SPERIMENTALE e facoltativo: da una foto di un oggetto, un modello 3D intero da stampare, "
        "anche a più colori (il retro lo immagina il modello). Serve scaricare una volta 434 MB; "
        "gira sul tuo PC.")

S.KINDS["oggetto3d"] = {
    "label": "Oggetto 3D da foto (sperimentale)", "group": "Dalle foto", "desc": DESC,
    "colors": DEFAULT_COLORS,
    "colors_field": "ncolors",
    "model": MODEL,
    "fields": [
        _f("image", "Foto dell'oggetto (di fronte, intero, sfondo semplice)", "image", "", required=True,
           help="Fotografalo di fronte, alla sua altezza, intero e su uno sfondo semplice. Se è girato di lato, il lato che non si vede lo inventa il modello: per esempio un occhio può uscire diverso dall'altro.",
           # sotto il campo: "Mettila di fronte" e "Creala da una descrizione"
           # (FLUX.2 klein, modello facoltativo, services/imagegen.py)
           assist="oggetto"),
        _f("height", "Altezza (mm)", "number", 60, min=20, max=200, step=5),
        _choice("ncolors", "Quanti colori", "2", [("2", "2"), ("3", "3"), ("4", "4")]),
        _choice("palette", "Quali colori", "foto",
                [("foto", "Presi dalla foto (consigliato)"), ("miei", "Scelti da me")]),
        _choice("base", "Sotto", "piatto", [("piatto", "Solo il taglio piano"),
                                            ("basetta", "Con una basetta tonda")]),
        _f("flat", "Taglio piano sotto (% dell'altezza)", "number", 3, min=0, max=20, step=1,
           advanced=True),
        _choice("quality", "Dettaglio", "128",
                [("96", "Veloce"), ("128", "Normale (consigliato)"), ("256", "Fine (circa 1 minuto)"),
                 ("512", "Massimo (circa 5 minuti)")]),
        # ---- passo «Ritocca il modello 3D» (section "ritocchi")
        _choice("sym", "Uguale a destra e a sinistra", "no", [("no", "Com'è"), ("si", "Sì, rendilo simmetrico")],
                section="ritocchi",
                help="Per figure e animali visti di fronte: corregge un occhio, un orecchio o una zampa venuti diversi dall'altro."),
        _choice("thick", "Più grosso o più sottile", "0",
                [("-0.6", "Più sottile"), ("0", "Com'è"), ("0.6", "Più grosso"), ("1.2", "Molto più grosso")],
                section="ritocchi",
                help="«Più grosso» rinforza le parti sottili (orecchie, code, zampe) che si romperebbero."),
        _choice("smooth", "Superficie", "0",
                [("0", "Com'è"), ("0.6", "Più liscia"), ("1.2", "Molto liscia")], section="ritocchi",
                help="Toglie bozzi e righine. Assottiglia anche braccia e dettagli piccoli: guarda l'anteprima."),
        _choice("pieces", "Pezzi staccati", "uno",
                [("uno", "Toglili (consigliato)"), ("tutti", "Tienili")], section="ritocchi",
                help="A volte il modello crea pezzetti che non toccano il resto: di solito sono errori."),
        _f("tilt_f", "Inclina avanti (+) o indietro (−), gradi", "number", 0, min=-45, max=45, step=5,
           section="ritocchi"),
        _f("tilt_s", "Inclina a destra (+) o a sinistra (−), gradi", "number", 0, min=-45, max=45, step=5,
           section="ritocchi"),
        _f("turn", "Gira su se stesso, gradi", "number", 0, min=-180, max=180, step=15, section="ritocchi"),
        _f("edits", "Ritocchi a mano", "text", "", max=20000, section="ritocchi_mano"),
    ],
}
S.BUILDERS["oggetto3d"] = build_oggetto


# Pupazzetto da foto (2026-12-01): la foto di una persona diventa una
# figurina con la testa grande (FLUX.2 klein, services/imagegen.figurine),
# poi lo stesso modello 3D di "oggetto3d" (TripoSR) con i suoi colori e
# ritocchi. Di serie: 80 mm, 4 colori (pelle, capelli, vestiti, scarpe),
# basetta (in piedi su due gambe sottili cade).
# campi che valgono solo con la forma ricostruita dall'IA (TripoSR)
_IA_ONLY = {"quality", "sym", "thick", "smooth", "pieces", "tilt_f", "tilt_s", "turn", "edits"}


# pupazzetto: fino a 8 colori (dal 5° con il cambio del filamento a metà stampa)
FIGURE_COLORS = DEFAULT_COLORS + [("Colore 5", "#c12e1f"), ("Colore 6", "#f4ee2a"), ("Colore 7", "#00ae42"),
                                  ("Colore 8", "#ec008c")]


def _figurine_fields():
    import copy
    out = []
    for f in S.KINDS["oggetto3d"]["fields"]:
        f = copy.deepcopy(f)
        if f["key"] in _IA_ONLY:
            f["show_if"] = {"forma": ["ia"]}
        if f["key"] == "height":
            # forma a sezioni (2026-12-01, idea dell'utente): senza IA per il 3D
            out.append(_choice("forma", "Forma", "kit",
                               [("kit", "A kit: parti pronte scelte dalla foto (consigliata)"),
                                ("sezioni", "A sezioni: la sagoma dell'immagine, colori come l'immagine"),
                                ("ia", "Ricostruita dall'IA (TripoSR): più dettagli, più imperfezioni")],
                               help="«A kit» monta testa, capelli, barba, occhiali, maglia, pantaloni e scarpe "
                                    "già pronti, scelti e colorati in base all'immagine: ogni parte si cambia qui sotto."))
            kit = {"forma": ["kit"]}
            out.append(_choice("chi", "Chi è", "auto",
                               [("auto", "Dalla foto"), ("donna", "Donna"), ("uomo", "Uomo"), ("ragazza", "Ragazza"),
                                ("ragazzo", "Ragazzo"), ("bambina", "Bambina"), ("bambino", "Bambino")], show_if=kit))
            # scelte con le miniature (2026-12-02, richiesta dell'utente: come
            # un editor di avatar). "gallery": scheda in cui compaiono; "auto" =
            # quella più vicina alla foto, mostrata col segno «dalla foto»
            def g(key, label, default, opts, tab):
                out.append(_choice(key, label, default, opts, show_if=kit, gallery=tab))
            g("forma_testa", "Forma della testa", "normale",
              [("tonda", "Tonda"), ("normale", "Un po' squadrata"), ("squadrata", "Squadrata")], "Viso")
            g("occhi", "Occhi", "tondi", [("tondi", "Tondi"), ("grandi", "Grandi"), ("sorridenti", "Sorridenti")], "Viso")
            g("sopracciglia", "Sopracciglia", "arco",
              [("arco", "Ad arco"), ("dritte", "Dritte"), ("sottili", "Sottili"), ("folte", "Folte")], "Viso")
            g("naso", "Naso", "normale",
              [("normale", "Normale"), ("piccolo", "Piccolo"), ("grande", "Grande"), ("dritto", "Dritto"),
               ("patata", "A patata"), ("insu", "All'insù"), ("punta", "A punta")], "Viso")
            g("bocca", "Bocca", "sorriso", [("sorriso", "Sorriso"), ("neutra", "Seria"), ("aperta", "Sorriso aperto")],
              "Viso")
            g("orecchie", "Orecchie", "normali",
              [("normali", "Normali"), ("piccole", "Piccole"), ("grandi", "Grandi"), ("sventola", "A sventola"),
               ("punta", "A punta (elfo)"), ("attaccate", "Attaccate alla testa")], "Viso")
            g("capelli", "Capelli", "auto",
              [("auto", "Dalla foto"), ("rasati", "Rasati"), ("corti", "Corti"), ("ciuffo", "Ciuffo"),
               ("medi", "Medi"), ("spettinati", "Mossi spettinati"), ("caschetto", "Caschetto"), ("mossi", "Mossi"), ("lunghi", "Lunghi"),
               ("asimmetrico", "Asimmetrico"), ("coda", "Coda"), ("raccolti", "Raccolti (chignon)"),
               ("ricci", "Ricci"), ("calvo", "Senza capelli"),
               # modelli di vinish.dev (CC BY 4.0), adattati alla testa del pupazzetto
               ("v_side-part", "Riga di lato"), ("v_short-crop", "Corti sfumati"),
               ("v_buzz-cut", "A spazzola"), ("v_spiky", "A punte"), ("v_mohawk", "Cresta"),
               ("v_bob-cut", "Caschetto liscio"), ("v_wavy-shoulder", "Mossi alle spalle"),
               ("v_long-straight", "Lunghi lisci"), ("v_ponytail", "Coda alta"), ("v_top-bun", "Chignon in alto"),
               ("v_double-braids", "Due trecce"), ("v_curly-afro", "Afro riccio")], "Capelli")
            g("barba", "Barba", "auto",
              [("auto", "Dalla foto"), ("no", "No"), ("corta", "Corta"), ("lunga", "Lunga"),
               ("pizzetto", "Pizzetto"), ("baffi", "Solo baffi")], "Barba")
            g("guance", "Barba sulle guance", "media",
              [("media", "Media"), ("alta", "Alta"), ("bassa", "Bassa (lungo la mascella)")], "Barba")
            g("occhiali", "Occhiali", "auto",
              [("auto", "Come al passo della foto"), ("no", "No"), ("si", "Rettangolari"), ("tondi", "Tondi"),
               ("ovali", "Ovali"), ("grandi", "Grandi"), ("gatto", "A gatto"), ("aviatore", "Aviatore"),
               ("clubmaster", "Bordo spesso sopra"),
               # modelli di vinish.dev (CC BY 4.0)
               ("m_round-wire-glasses", "Tondi in filo"), ("m_browline-glasses", "Browline"),
               ("m_half-moon-reading-glasses", "Mezzaluna da lettura"), ("m_square-sunglasses", "Da sole squadrati"),
               ("m_aviator-sunglasses", "Da sole aviatore"), ("m_cat-eye-sunglasses", "Da sole a gatto"),
               ("m_heart-sunglasses", "Da sole a cuore"), ("m_sport-wrap-sunglasses", "Da sole sportivi")],
              "Occhiali")
            # vestiti e scarpe dei modelli di vinish.dev (CC BY 4.0)
            g("maglia_m", "Maglia, vestito o divisa (modello)", "no",
              [("no", "Quella disegnata"), ("t-shirt", "T-shirt"), ("polo-shirt", "Polo"),
               ("striped-long-sleeve-tee", "Maglia a righe"), ("dress-shirt", "Camicia"),
               ("flannel-shirt", "Camicia di flanella"), ("rugby-shirt", "Maglia da rugby"),
               ("sports-jersey", "Maglia sportiva"), ("hoodie", "Felpa col cappuccio"), ("sweater", "Maglione"),
               ("cardigan", "Cardigan"), ("turtleneck", "Dolcevita"), ("blouse", "Camicetta"),
               ("little-black-dress", "Tubino"), ("wrap-dress", "Abito a portafoglio"),
               ("shirt-dress", "Abito chemisier"), ("knit-sweater-dress", "Abito in maglia"),
               ("satin-slip-dress", "Sottoveste di raso"), ("floral-sundress", "Prendisole a fiori"),
               ("polka-dot-swing-dress", "Abito a pois"), ("two-piece-business-suit", "Completo da ufficio"),
               ("double-breasted-pinstripe-suit", "Gessato doppiopetto"), ("waiter-uniform", "Cameriere"),
               ("security-guard-uniform", "Guardia"), ("mechanic-coveralls", "Tuta da meccanico"),
               ("firefighter-turnout-gear", "Pompiere"), ("marching-band-uniform", "Banda musicale")], "Vestiti")
            g("sotto_m", "Pantaloni o gonna (modello)", "no",
              [("no", "Quelli disegnati"), ("blue-jeans", "Jeans"), ("chino-trousers", "Chino"),
               ("cargo-pants", "Cargo"), ("dress-trousers", "Pantaloni eleganti"),
               ("wide-leg-trousers", "Pantaloni larghi"), ("jogger-sweatpants", "Tuta"),
               ("denim-shorts", "Shorts di jeans"), ("athletic-shorts", "Pantaloncini sportivi"),
               ("pencil-skirt", "Gonna a tubino"), ("a-line-denim-skirt", "Gonna di jeans"),
               ("pleated-plaid-skirt", "Gonna scozzese"), ("pleated-midi-skirt", "Gonna plissé")], "Vestiti")
            g("scarpe_m", "Scarpe (modello)", "no",
              [("no", "Quelle disegnate"), ("running-shoe", "Da corsa"), ("court-sneaker", "Sneaker"),
               ("canvas-high-top", "Alte di tela"), ("basketball-shoe", "Da basket"), ("trail-shoe", "Da trekking"),
               ("slip-on-shoe", "Slip-on"), ("oxford-shoe", "Oxford"), ("penny-loafer", "Mocassino"),
               ("monk-strap-shoe", "Con fibbia"), ("ballet-flat", "Ballerina"), ("leather-sandal", "Sandalo"),
               ("flip-flops", "Infradito")], "Vestiti")
            g("cappello", "Cappello", "no",
              [("no", "Nessuno"), ("baseball-cap", "Berretto da baseball"), ("beanie", "Cuffia"), ("beret", "Basco"),
               ("bucket-hat", "Pescatora"), ("flat-cap", "Coppola"), ("fedora", "Fedora"), ("bowler-hat", "Bombetta"),
               ("cowboy-hat", "Da cowboy"), ("straw-sun-hat", "Di paglia"), ("top-hat", "Cilindro"),
               ("chef-hat", "Da cuoco"), ("witch-hat", "Da strega")], "Cappelli")
            g("collo", "Collo della maglia", "auto",
              [("auto", "Dalla foto"), ("girocollo", "Girocollo"), ("alto", "Collo alto"), ("v", "Scollo a V"),
               ("camicia", "Camicia")], "Vestiti")
            g("maniche", "Maniche", "auto", [("auto", "Dalla foto"), ("lunghe", "Lunghe"), ("corte", "Corte")],
              "Vestiti")
            g("sotto", "Sotto", "auto",
              [("auto", "Dalla foto"), ("pantaloni", "Pantaloni"), ("pantaloncini", "Pantaloncini"),
               ("gonna", "Gonna"), ("vestito", "Vestito")], "Vestiti")
            # colore di ogni parte (passo «Colori»): "chiave:filamento,...";
            # vuoto = deciso dalla foto. Si sceglie dai quadratini, non a mano
            out.append(_f("parti", "Colore di ogni parte", "text", "", max=300, show_if=kit, hidden=True))
            out.append(_choice("testa", "Profondità della testa", "normale",
                               [("tonda", "Piena"), ("normale", "Normale"), ("schiacciata", "Schiacciata")],
                               show_if={"forma": ["kit", "sezioni"]}))
            out.append(_choice("corpo", "Corpo", "normale",
                               [("snello", "Snello"), ("normale", "Normale"), ("robusto", "Robusto")],
                               show_if={"forma": ["kit", "sezioni"]}))
        if f["key"] == "image":
            f["label"] = "Foto della persona"
            f["help"] = ("Va bene anche un selfie: viso ben illuminato e visto di fronte. Poi dì com'è la persona "
                         "e premi «Crea il pupazzetto»: il pupazzetto prende il posto della foto.")
            f["assist"] = "pupazzetto"
        elif f["key"] == "height":
            f["default"] = 80
        elif f["key"] == "ncolors":
            f["default"] = "4"
            # oltre le testine della stampante: colori ad altezze diverse sulla
            # stessa testina, con il cambio del filamento a metà (color_swaps.py)
            f["options"] = [[str(n), str(n)] for n in range(2, 9)]
            f["help"] = ("Più colori delle testine della stampante (4 sulla U1): la stampa si ferma e cambi a "
                         "mano il filamento di un colore già finito (per esempio le scarpe) con il successivo.")
        elif f["key"] == "base":
            f["default"] = "basetta"
        elif f["key"] == "smooth":
            f["default"] = "0.6"      # pelle liscia da giocattolo: senza, piena di bozzi
        elif f["key"] == "quality":
            f["default"] = "256"      # superficie più regolare (circa 1 minuto)
        out.append(f)
    return out


S.KINDS["pupazzetto"] = {
    "label": "Pupazzetto da foto (sperimentale)", "group": "Dalle foto",
    "desc": ("SPERIMENTALE e facoltativo: dalla foto di una persona, un pupazzetto con la testa grande da "
             "stampare a colori. L'IA disegna il pupazzetto, poi il PC ne fa il modello 3D. Servono i due "
             "modelli facoltativi (immagini ~5 GB, 3D 434 MB); la foto non esce dal PC."),
    "colors": FIGURE_COLORS,
    "colors_field": "ncolors",
    "model": MODEL,
    # TripoSR serve solo con la forma ricostruita dall'IA
    "model_if": {"forma": ["ia"]},
    "fields": _figurine_fields(),
}
# Colori del pupazzetto (provato il 2026-12-01 su due figure generate):
# immagine a luce uniforme e colori pieni. Con le regole delle foto vere
# (luminosità che conta poco, retro col colore principale) i capelli
# castani diventavano color pelle e la camicia prendeva due azzurri al posto
# del grigio di capelli e barba.
FIGURINE_TUNE = {"L_WEIGHT": 0.6, "BACK_MAIN_BIAS": 0.7, "BACK_MIN_SHARE": 0.04, "PALETTE_WARD": True,
                 "REGION_MM": 1.5, "SHOWN_MEAN": True, "ZONE_MM": 3.0, "MESH_SMOOTH": 20}


def build_pupazzetto(p: dict, colors: List[str], preview: bool) -> S.Model:
    tok = _TUNE.set(dict(FIGURINE_TUNE))
    try:
        forma = p.get("forma", "kit")
        if forma == "kit":
            from . import figure_kit
            return figure_kit.build(p, colors, preview)
        if forma == "sezioni":
            from . import figure_sections
            return figure_sections.build(p, colors, preview)
        return build_oggetto(p, colors, preview)
    finally:
        _TUNE.reset(tok)


S.BUILDERS["pupazzetto"] = build_pupazzetto


def pupazzetto_auto(params: dict) -> Dict[str, str]:
    """Le scelte del kit «Dalla foto» già risolte (senza costruire il
    modello): l'interfaccia segna nelle miniature quella presa dalla foto."""
    from . import figure_kit
    from .ideas3d import _img
    p = S.parse_params("pupazzetto", params)
    tok = _TUNE.set(dict(FIGURINE_TUNE))
    try:
        _img_, _m, _part, _r, meas, zc = figure_kit.measure(_img(p))
        # "auto" vuol dire «dalla foto»: le altre scelte non contano qui
        q = {k: v for k, v in p.items() if v != "auto"}
        return figure_kit.auto_choices({k: "auto" for k in ("capelli", "barba", "sotto", "maniche", "collo")}
                                       | {k: v for k, v in q.items() if k in ("chi", "occhiali")},
                                       meas, zc)
    finally:
        _TUNE.reset(tok)
