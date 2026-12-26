"""Superficie con buchi -> solido chiuso, con la base piatta sul piano.

Ricostruzione di Poisson su una griglia regolare, risolta con la trasformata
di Fourier: dalle normali della superficie si ricava un campo «dentro/fuori»
che esiste ovunque, quindi il risultato è sempre chiuso (i buchi si chiudono
con una pelle liscia). La superficie finale la estrae manifold3d.
"""

from __future__ import annotations

from typing import Tuple

import numpy as np

GRID = 300             # celle sul lato lungo (margini compresi)


def _splat(shape, ijk: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Somma i valori sulle 8 celle vicine (trilineare)."""
    base = np.floor(ijk).astype(np.int64)
    f = ijk - base
    out = np.zeros(int(np.prod(shape)), np.float64)
    for c in range(8):
        o = np.array([(c >> 2) & 1, (c >> 1) & 1, c & 1])
        k = np.prod(np.where(o, f, 1 - f), axis=1) * w
        idx = np.ravel_multi_index((base + o).T, shape)
        out += np.bincount(idx, weights=k, minlength=out.size)
    return out.reshape(shape).astype(np.float32)


def _samples(v: np.ndarray, f: np.ndarray, step: float):
    """Punti fitti sulla superficie, con normale e area."""
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    n = np.cross(b - a, c - a)
    area = np.linalg.norm(n, axis=1) / 2
    ok = area > 1e-9
    a, b, c, n, area = a[ok], b[ok], c[ok], n[ok], area[ok]
    n /= 2 * area[:, None]
    k = np.clip(np.ceil(area / (step * step)), 1, 400).astype(int)
    i = np.repeat(np.arange(len(a)), k)
    rng = np.random.default_rng(0)
    r1, r2 = np.sqrt(rng.random(len(i))), rng.random(len(i))
    p = (1 - r1)[:, None] * a[i] + (r1 * (1 - r2))[:, None] * b[i] + (r1 * r2)[:, None] * c[i]
    return p, n[i], (area / k)[i]


def _footprint(p: np.ndarray, lo, hi, step: float, z0: float, z1: float) -> np.ndarray:
    """Impronta sul piano (centri delle celle): le parti basse, riempite."""
    from scipy.ndimage import binary_closing, binary_fill_holes
    q = p[(p[:, 2] > z0) & (p[:, 2] < z1)]
    n = np.ceil((hi[:2] - lo[:2]) / step).astype(int) + 9
    g = np.zeros(n, bool)
    if len(q):
        ij = ((q[:, :2] - lo[:2]) / step).astype(int) + 4
        g[tuple(np.clip(ij, 0, n - 1).T)] = True
    g = binary_fill_holes(binary_closing(g, iterations=3))
    ij = np.argwhere(g)
    return (ij - 3.5) * step + lo[:2]


def close(v: np.ndarray, f: np.ndarray, lo: np.ndarray, hi: np.ndarray, floor: float,
          smooth: float = 1.0, grid: int = GRID):
    """(vertici, triangoli) del solido fra z=0 e hi, base piatta in z=0.

    `floor`: sotto questa quota la superficie è il piano d'appoggio e si butta."""
    from scipy import fft
    from scipy.ndimage import gaussian_filter, map_coordinates

    cen = v[f].mean(1)
    keep = np.all((cen > lo) & (cen < hi), axis=1) & (cen[:, 2] > floor)
    f = f[keep]
    if len(f) < 200:
        return None
    size = float((hi - lo).max())
    h = size * 1.25 / grid
    p, n, w = _samples(v, f, h * 0.7)
    # base: l'oggetto poggia, quindi sotto l'impronta il solido finisce in z=0
    foot = _footprint(p, lo, hi, h, floor, floor + max(4 * h, 0.03 * size))
    if len(foot):
        # dal bordo della parte vista giù fino al piano
        p = np.vstack([p, np.column_stack([foot, np.full(len(foot), -h)])])
        n = np.vstack([n, np.tile([0.0, 0.0, -1.0], (len(foot), 1))])
        w = np.append(w, np.full(len(foot), h * h))
        low = p[:, 2] < floor + 1.5 * h
        wall = np.flatnonzero(low & (np.abs(n[:, 2]) < 0.8))
        for z in np.arange(-h, floor + 0.5 * h, h * 0.7):
            q = p[wall].copy()
            q[:, 2] = z
            p, n, w = np.vstack([p, q]), np.vstack([n, n[wall]]), np.append(w, w[wall] * 0.5)
    pad = 0.125 * size
    org = lo - pad
    shape = tuple(int(fft.next_fast_len(int(np.ceil(s)), real=True)) for s in (hi - lo + 2 * pad) / h + 1)
    ijk = (p - org) / h
    ok = np.all((ijk > 1) & (ijk < np.array(shape) - 2), axis=1)
    p, n, w, ijk = p[ok], n[ok], w[ok], ijk[ok]

    # ∇²χ = ∇·V nello spazio delle frequenze, con le stesse differenze centrate
    kx = [np.sin(2 * np.pi * fft.fftfreq(s)) for s in shape[:2]] + [np.sin(2 * np.pi * fft.rfftfreq(shape[2]))]
    k2 = [2 - 2 * np.cos(2 * np.pi * fft.fftfreq(s)) for s in shape[:2]] + [2 - 2 * np.cos(2 * np.pi * fft.rfftfreq(shape[2]))]
    num = 0
    for ax in range(3):
        g = gaussian_filter(_splat(shape, ijk, -n[:, ax] * w / h ** 2), smooth)
        r = [1, 1, 1]
        r[ax] = -1
        num = num + fft.rfftn(g, workers=-1).astype(np.complex64) * (1j * kx[ax]).reshape(r).astype(np.complex64)
        del g
    den = -(k2[0][:, None, None] + k2[1][None, :, None] + k2[2][None, None, :]).astype(np.float32)
    den[0, 0, 0] = 1
    num /= den
    num[0, 0, 0] = 0
    chi = fft.irfftn(num, s=shape, workers=-1).astype(np.float32)
    del num, den
    at = map_coordinates(chi, ijk.T, order=1)
    iso = float(np.average(at, weights=w))
    out = float(np.mean([chi[0, 0, 0], chi[-1, 0, 0], chi[0, -1, 0], chi[-1, -1, -1]]))
    chi -= iso
    if out - iso > 0:           # fuori deve essere negativo
        chi = -chi
    edge = min(-1e-3, -abs(out - iso))
    for s in (np.s_[0], np.s_[-1], np.s_[:, 0], np.s_[:, -1], np.s_[:, :, 0], np.s_[:, :, -1]):
        chi[s] = edge

    m = _marching(chi, org, h)
    if m.is_empty():
        return None
    m = m.trim_by_plane((0, 0, 1), 0.0)
    parts = m.decompose()
    m = max(parts, key=lambda x: x.volume())
    m = m.simplify(0.03 * h)
    me = m.to_mesh()
    return np.asarray(me.vert_properties)[:, :3].astype(np.float64), np.asarray(me.tri_verts).astype(np.int64)


def _marching(field: np.ndarray, org: np.ndarray, h: float):
    from ..fdm.photo_object import _level_set
    return _level_set(field, out=float(field.min()), box=(org, h, field.shape))


def square(v: np.ndarray) -> np.ndarray:
    """Gira il pezzo attorno a Z finché sta dritto (rettangolo più piccolo che
    lo contiene, lato lungo su X) e lo centra: così larghezza e profondità sono
    quelle che si misurano col calibro."""
    from scipy.spatial import ConvexHull
    p = v[:, :2]
    h = p[ConvexHull(p).vertices]
    e = np.roll(h, -1, 0) - h
    best = None
    for a in np.unique(np.round(np.arctan2(e[:, 1], e[:, 0]) % (np.pi / 2), 4)):
        r = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
        d = np.ptp(h @ r.T, axis=0)
        if best is None or d[0] * d[1] < best[0]:
            best = (d[0] * d[1], r if d[0] >= d[1] else np.array([[0, 1], [-1, 0]]) @ r)
    out = v.copy()
    out[:, :2] = p @ best[1].T
    out[:, :2] -= (out[:, :2].max(0) + out[:, :2].min(0)) / 2
    return out


def stl(v: np.ndarray, f: np.ndarray) -> bytes:
    tri = v[f].astype("<f4")
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    rec = np.zeros(len(f), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["n"], rec["v"] = n, tri
    return b"FabCompass - Copia un oggetto".ljust(80, b"\0") + np.uint32(len(f)).tobytes() + rec.tobytes()


def bounds(v: np.ndarray) -> Tuple[float, float, float]:
    d = v.max(0) - v.min(0)
    return float(d[0]), float(d[1]), float(d[2])
