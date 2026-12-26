"""Forma dalle sagome, per gli oggetti lisci o lucidi.

Su una superficie tutta uguale non ci sono particolari da misurare, ma il
foglio stampato lo conosciamo punto per punto: dove la foto mostra il disegno
che ci si aspetta c'è lo sfondo, dove non torna c'è l'oggetto. Ogni sagoma
«scava» il volume e resta la forma che sta dentro a tutte. Le conche non si
vedono dai contorni: è una forma approssimata, e lo si dice.
"""

from __future__ import annotations

import warnings
from typing import Callable, List, Tuple

import numpy as np

# (immagine RGB, proiezione 3x4 dai mm ai pixel)
View = Tuple[np.ndarray, np.ndarray]
GRID = 170
MISS = 0.1             # quota di foto che possono sbagliare su un punto


def _project(p: np.ndarray, m: np.ndarray):
    q = p @ m[:, :3].T + m[:, 3]
    z = np.where(np.abs(q[:, 2]) < 1e-9, 1e-9, q[:, 2])
    return q[:, 0] / z, q[:, 1] / z, q[:, 2]


def _pick(im: np.ndarray, u, v, ok) -> np.ndarray:
    from scipy.ndimage import map_coordinates
    c = np.full((len(u), im.shape[2]), np.nan, np.float32)
    for k in range(im.shape[2]):
        c[ok, k] = map_coordinates(im[..., k].astype(np.float32), [v[ok], u[ok]], order=1)
    return c


def floor_map(views: List[View], half: float, step: float, sheet: str, scale: float = 1.0) -> np.ndarray:
    """Il piano visto dall'alto senza l'oggetto (quadrato ±half): tre colori e
    un quarto canale che vale 1 sul disegno del foglio.

    Sul foglio è il disegno stampato, con la luce vera delle foto; attorno è
    la mediana delle foto."""
    from . import sheet as SH
    ref = np.asarray(SH.pattern(sheet), np.float32)
    n = int(np.ceil(2 * half / step)) + 1
    ax = np.arange(n) * step - half
    gx, gy = np.meshgrid(ax, ax, indexing="ij")
    p = np.column_stack([gx.ravel(), gy.ravel(), np.zeros(gx.size)])
    stack = []
    for im, m in views[::max(1, len(views) // 24)]:
        u, v, z = _project(p, m)
        stack.append(_pick(im, u, v, (z > 0) & (u >= 0) & (v >= 0) & (u < im.shape[1] - 1) & (v < im.shape[0] - 1)))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        med = np.nanmedian(np.stack(stack), axis=0)
    h, w = ref.shape
    k = SH.REF_PX_MM / scale
    i, j = h / 2 - p[:, 1] * k, w / 2 + p[:, 0] * k
    x0, y0, x1, y1 = np.array(SH.area(sheet)) * SH.REF_PX_MM
    on = np.flatnonzero((i > y0) & (j > x0) & (i < y1) & (j < x1))
    r = _pick(np.repeat(ref[..., None], 3, 2), j, i, np.isin(np.arange(len(p)), on))[on, 0]
    for k in range(3):
        y = med[on, k]
        ok = ~np.isnan(y)
        for _ in range(4):                              # retta robusta: l'oggetto copre una parte
            if ok.sum() < 50:
                break
            a, b = np.polyfit(r[ok], y[ok], 1)
            e = np.abs(a * r + b - y)
            ok = e < max(12.0, 1.5 * np.nanmedian(e))
        med[on, k] = a * r + b
    known = np.zeros(len(p), np.float32)
    known[on] = 1
    return np.dstack([med.reshape(n, n, 3), known.reshape(n, n)])


def expected(im: np.ndarray, m: np.ndarray, floor: np.ndarray, half: float, step: float):
    """Quello che la foto mostrerebbe senza l'oggetto (NaN dove non si sa) e
    dove quello che si vedrebbe è il disegno del foglio."""
    h, w = im.shape[:2]
    inv = np.linalg.inv(m[:, [0, 1, 3]])                # dal pixel al piano z=0
    vv, uu = np.mgrid[0:h, 0:w]
    q = np.stack([uu, vv, np.ones_like(uu)], -1).reshape(-1, 3) @ inv.T
    x, y = q[:, 0] / q[:, 2], q[:, 1] / q[:, 2]
    front = (np.column_stack([x, y]) @ m[2, :2] + m[2, 3]) > 0
    i, j = (x + half) / step, (y + half) / step
    n = floor.shape[0] - 1
    ok = front & (i >= 0) & (j >= 0) & (i < n) & (j < n)
    e = _pick(floor, j, i, ok).reshape(h, w, 4)
    sheet, e = np.nan_to_num(e[..., 3]) > 0.5, e[..., :3]
    # luce della singola foto
    seen = sheet & ~np.isnan(e[..., 0])
    if seen.sum() > 500:
        for k in range(3):
            g = np.median(im[..., k][seen] / np.maximum(e[..., k][seen], 8))
            e[..., k] *= np.clip(g, 0.6, 1.6)
    return e, sheet


def residual(im: np.ndarray, e: np.ndarray, dark: float) -> np.ndarray:
    """Quanto la foto si scosta dallo sfondo atteso, ammettendo un'ombra fino
    a `dark` volte la luce. NaN dove lo sfondo non si conosce."""
    a = im.astype(np.float32)
    g = np.clip((a * e).sum(-1) / np.maximum((e * e).sum(-1), 1), dark, 1.08)
    return np.sqrt(((a - g[..., None] * e) ** 2).mean(-1))


def _background(im: np.ndarray, e: np.ndarray, on: np.ndarray) -> np.ndarray:
    """Dove si vede sicuramente lo sfondo, zona per zona.

    Sul foglio: il disegno torna a meno di una luce uguale per tutta la zona
    (un oggetto grigio può avere il colore del bianco in ombra, ma non le
    macchie nere al posto giusto). Dove il foglio è tutto bianco non si sa.
    Attorno al foglio: il colore è quello del tavolo."""
    from scipy.ndimage import gaussian_filter
    g = max(3.5, 5 * max(im.shape[:2]) / 960)

    def mean(x):
        return gaussian_filter(x.astype(np.float32), g)
    known = ~np.isnan(e[..., 0])
    a, b = im.astype(np.float32).mean(-1), np.nan_to_num(e).mean(-1)
    w = np.maximum(mean(known), 1e-3)
    a, b = np.where(known, a, 0), np.where(known, b, 0)
    ab, bb, aa, mb = mean(a * b) / w, mean(b * b) / w, mean(a * a) / w, mean(b) / w
    light = np.clip(ab / np.maximum(bb, 1), 0.35, 1.15)
    miss = np.sqrt(np.maximum(aa - 2 * light * ab + light ** 2 * bb, 0))
    spots = np.sqrt(np.maximum(bb - mb ** 2, 0))
    same = (spots > 14) & (miss < 0.5 * light * spots)
    r = np.nan_to_num(np.minimum(residual(im, e, 0.65), 60))
    return (w > 0.5) & np.where(on, same, mean(r) / w < 14)


def carve(masks: List[np.ndarray], mats: List[np.ndarray], lo, hi, grid: int = GRID, miss: float = MISS):
    """Campo in mm (positivo = dentro): un punto resta se è dentro la sagoma
    in quasi tutte le foto. Ritorna (campo, origine, passo)."""
    from scipy.ndimage import distance_transform_edt, map_coordinates
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    h = float((hi - lo).max()) / grid
    n = np.ceil((hi - lo) / h).astype(int) + 1
    ax = [lo[k] + np.arange(n[k]) * h for k in range(3)]
    p = np.stack(np.meshgrid(*ax, indexing="ij"), -1).reshape(-1, 3)
    keep = int(miss * len(masks)) + 1
    low = np.full((keep, len(p)), np.inf, np.float32)      # solo i valori più bassi: poca memoria
    seen = np.zeros(len(p), np.int16)
    for mk, m in zip(masks, mats):
        sd = (distance_transform_edt(mk) - distance_transform_edt(~mk)).astype(np.float32)
        sd -= np.sign(sd) * 0.5
        u, v, z = _project(p, m)
        s = map_coordinates(sd, [v, u], order=1, mode="nearest")
        # fuori dall'inquadratura non si sa: non scava
        out = (u < 0) | (v < 0) | (u > mk.shape[1] - 1) | (v > mk.shape[0] - 1) | (z <= 0)
        s[out] = np.inf
        seen += ~out
        s = s * (z / np.linalg.norm(m[0, :3])).astype(np.float32)
        top = low.argmax(0)
        at = np.arange(len(p))
        less = s < low[top, at]
        low[top[less], at[less]] = s[less]
    f = low.max(0)
    # l'oggetto è quasi sempre tutto inquadrato: quello che non lo è, non è lui
    f[seen < 0.6 * len(masks)] = -h
    return np.where(np.isfinite(f), f, -h).reshape(n), lo, h


def _colours(ims, inside) -> np.ndarray:
    """Quanto è frequente ogni colore dentro l'oggetto (istogramma 16³)."""
    from scipy.ndimage import gaussian_filter
    hist = np.zeros((16, 16, 16), np.float64)
    for im, mk in zip(ims, inside):
        np.add.at(hist, tuple((im[mk] >> 4).T), 1)
    hist = gaussian_filter(hist, 0.7)
    return hist / max(1.0, hist.sum())


def _window(shape, m: np.ndarray, lo, hi, pad: int = 14):
    """Ritaglio della foto che contiene la scatola."""
    p = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    u, v, _ = _project(p, m)
    x0, x1 = (int(np.clip(q, 0, shape[1])) for q in (u.min() - pad, u.max() + pad))
    y0, y1 = (int(np.clip(q, 0, shape[0])) for q in (v.min() - pad, v.max() + pad))
    if x1 - x0 < 8 or y1 - y0 < 8:                       # fuori: la foto resta com'è
        x0, y0, x1, y1 = 0, 0, shape[1], shape[0]
    return np.s_[y0:y1, x0:x1]


def _seen(p: np.ndarray, shape, m: np.ndarray, close: int) -> np.ndarray:
    """Pixel coperti dai punti `p`."""
    from scipy.ndimage import binary_closing, binary_fill_holes
    mk = np.zeros(shape[:2], bool)
    u, v, _ = _project(p, m)
    ok = (u >= 0) & (v >= 0) & (u < mk.shape[1] - 1) & (v < mk.shape[0] - 1)
    mk[v[ok].astype(int), u[ok].astype(int)] = True
    return binary_fill_holes(binary_closing(mk, iterations=close)) if close else mk


def _clean(back: np.ndarray, small: int) -> np.ndarray:
    """Sagoma = non sfondo, senza macchioline né forellini."""
    from scipy.ndimage import label
    for flip in (False, True):
        lab, k = label(back ^ flip)
        if k:
            n = np.bincount(lab.ravel())
            tiny = n < small
            tiny[0] = False
            back = back ^ tiny[lab]
    return ~back


def shape(views: List[View], at, reach: float, sheet: str, scale: float = 1.0,
          tick: Callable[[float], None] = lambda x: None):
    """(vertici, triangoli) del solido dalle sagome, o None.

    `at`: centro inquadrato; `reach`: mezzo lato della zona dove cercare."""
    from scipy.ndimage import binary_opening, distance_transform_edt, gaussian_filter
    from .solid import _marching
    lo = np.array([at[0] - reach, at[1] - reach, 0.0])
    hi = np.array([at[0] + reach, at[1] + reach, 1.6 * reach])
    from . import sheet as SH
    w, d = np.array(SH.SIZES[sheet]) * scale / 2             # l'oggetto sta sul foglio
    lo[:2], hi[:2] = np.maximum(lo[:2], [-w, -d]), np.minimum(hi[:2], [w, d])
    half = 2.2 * reach + float(np.hypot(*at[:2]))
    step = half / 450
    flo = floor_map(views, half, step, sheet, scale)
    ims = [v[0] for v in views]
    mats = [v[1] for v in views]
    info, first = [], []
    for k, (im, m) in enumerate(views):
        e, on = expected(im, m, flo, half, step)
        info.append((residual(im, e, 0.85), residual(im, e, 0.4), on))
        first.append(~_background(im, e, on))
        tick(0.4 * k / len(views))
    # l'oggetto è il pezzo più grande scavato dalle foto vicino al centro
    f, org, h = carve(first, mats, lo, hi, grid=90)
    box = _box(f, org, h, at)
    # senza riprese dall'alto il volume resta aperto: tocca i bordi della zona
    if box is None or box[1][2] > hi[2] - h or ((box[1] - box[0])[:2] > 0.92 * (hi - lo)[:2]).any():
        return None
    # la cima può essere stata scambiata per il tavolo: si cerca anche più su
    box[1][2] = min(hi[2], 1.6 * box[1][2] + 0.1 * reach)
    # da qui basta il ritaglio attorno all'oggetto: molto più veloce
    cut = [_window(im.shape, m, *box) for im, m in views]
    ims = [im[c] for im, c in zip(ims, cut)]
    first = [q[c] for q, c in zip(first, cut)]
    info = [tuple(q[c] for q in row) for row, c in zip(info, cut)]
    mats = [np.array([[1, 0, -c[1].start], [0, 1, -c[0].start], [0, 0, 1]]) @ m for c, m in zip(cut, mats)]
    # secondo giro: i colori dell'oggetto si conoscono, il bordo diventa netto
    f, org, h = carve(first, mats, *box, grid=110)
    core = np.argwhere(f > min(4 * h, 0.4 * f.max())) * h + org
    hist = _colours(ims, [_seen(core, im.shape, m, 0) for im, m in zip(ims, mats)])
    rare = np.log(1.0 / 4096)
    odds = []
    for k, (im, (light, shade, on)) in enumerate(zip(ims, info)):
        obj = np.log(hist[tuple((im >> 4).transpose(2, 0, 1))] + 1e-5)
        # sul disegno: torna, oppure torna ma in ombra; altrove basta un colore
        # che l'oggetto non ha (un tavolo può somigliargli)
        bg = np.maximum(-0.5 * (np.nan_to_num(light, nan=99) / 9.0) ** 2,
                        -0.5 * (np.nan_to_num(shade, nan=99) / 7.0) ** 2 - 1.5) - 1.0
        bg = np.where(on, np.maximum(bg, rare - 1.5), rare + 1.5)
        odds.append(np.clip(bg - obj, -4, 4))
        # fuori dal foglio un oggetto color tavolo si confonde: lì non si scava
        first[k] = first[k] | (~on & (gaussian_filter(obj, 2.0) > rare + 1.5))
    # la guida è larga (servono più foto d'accordo per scavare): si stringe dopo
    f, org, h = carve(first, mats, *box, grid=110, miss=0.25)
    for turn in (0, 1):
        rough = np.argwhere(f > 0) * h + org
        if len(rough) < 30:
            return None
        masks = []
        for k, (o, m) in enumerate(zip(odds, mats)):
            # dove i colori non decidono (bianco in ombra o grigio?) vale il giro
            # prima: più si è lontani dal suo bordo, più è sicuro
            mk = _seen(rough, o.shape, m, 3)
            near = np.where(mk, 4 - distance_transform_edt(mk), distance_transform_edt(~mk))
            masks.append(_clean(gaussian_filter(o + np.clip(0.8 * near, -5, 5), 1.0) > 0.8, 25))
            tick(0.4 + 0.25 * (turn + k / len(views)))
        f, org, h = carve(masks, mats, *box, **({} if turn else {"grid": 110, "miss": 0.2}))
    tick(0.95)
    out = float(min(f.min(), -h))
    # via gli aghi: resti di foto in cui l'oggetto somigliava allo sfondo
    f[(f > 0) & ~binary_opening(f > 0, iterations=2)] = -0.2 * h
    f = gaussian_filter(f, 1.0)
    f = np.pad(f, 1, constant_values=out)
    f[:, :, 0] = f[:, :, 1]                    # si taglia dritto sul piano
    f = np.pad(f, ((0, 0), (0, 0), (1, 0)), constant_values=out)
    m = _marching(f, org - np.array([h, h, 2 * h]), h)
    if m.is_empty():
        return None
    m = m.trim_by_plane((0, 0, 1), 0.0)
    if m.is_empty():
        return None
    m = max(m.decompose(), key=lambda x: x.volume()).simplify(0.05 * h)
    b = np.array(m.bounding_box())
    # una briciola, oppure la cima si perde nel tavolo dello stesso colore
    if (b[3:] - b[:3]).min() < 0.04 * reach or b[5] > 0.93 * box[1][2]:
        return None
    me = m.to_mesh()
    return np.asarray(me.vert_properties)[:, :3].astype(np.float64), np.asarray(me.tri_verts).astype(np.int64)


def _box(f: np.ndarray, org: np.ndarray, h: float, at):
    from scipy.ndimage import label
    lab, k = label(f > 0)
    if not k:
        return None
    p = np.argwhere(lab > 0)
    q = p * h + org
    d = np.hypot(q[:, 0] - at[0], q[:, 1] - at[1]) / (np.ptp(q[:, 0]) + h)
    votes = np.bincount(lab[lab > 0], weights=np.maximum(0.05, 1 - d), minlength=k + 1)
    p = p[lab[lab > 0] == votes.argmax()]
    if len(p) < 30:
        return None
    lo, hi = org + (p.min(0) - 4) * h, org + (p.max(0) + 4) * h
    lo[2] = 0.0
    return lo, hi
