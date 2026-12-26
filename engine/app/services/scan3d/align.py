"""Dalla nuvola di punti «senza misura» ai millimetri, con Z verso l'alto.

Con il foglio: si cercano i suoi punti nei fotogrammi e si ricava la
trasformazione completa (misura, piano, verso). Senza foglio: si trova il
piano d'appoggio e l'oggetto al centro; la misura la dà l'utente.
"""

from __future__ import annotations

from typing import Optional, Tuple

import numpy as np


def umeyama(a: np.ndarray, b: np.ndarray) -> Tuple[float, np.ndarray, np.ndarray]:
    """b ≈ s·R·a + t (minimi quadrati)."""
    ma, mb = a.mean(0), b.mean(0)
    x, y = a - ma, b - mb
    u, d, vt = np.linalg.svd(y.T @ x / len(a))
    s = np.eye(3)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        s[2, 2] = -1
    r = u @ s @ vt
    k = float((d * np.diag(s)).sum() / max(1e-12, (x ** 2).sum() / len(a)))
    return k, r, mb - k * r @ ma


def ransac(a: np.ndarray, b: np.ndarray, tol: float, tries: int = 4000, seed: int = 0):
    """Similitudine robusta: (s, R, t, buoni) o None. `tol` nelle unità di b."""
    rng = np.random.default_rng(seed)
    best: Optional[np.ndarray] = None
    n = len(a)
    if n < 6:
        return None
    for _ in range(tries):
        i = rng.choice(n, 3, replace=False)
        ab, ac = b[i[1]] - b[i[0]], b[i[2]] - b[i[0]]
        if np.linalg.norm(np.cross(ab, ac)) < 400:        # triangolo troppo piccolo (mm²)
            continue
        s, r, t = umeyama(a[i], b[i])
        if not np.isfinite(s) or s <= 0:
            continue
        ok = np.linalg.norm(s * a @ r.T + t - b, axis=1) < tol
        if best is None or ok.sum() > best.sum():
            best = ok
            if ok.mean() > 0.8:
                break
    if best is None or best.sum() < 6:
        return None
    for _ in range(3):
        s, r, t = umeyama(a[best], b[best])
        best = np.linalg.norm(s * a @ r.T + t - b, axis=1) < tol
        if best.sum() < 6:
            return None
    return s, r, t, best


def unit(d: np.ndarray) -> np.ndarray:
    d = d.astype(np.float32)
    return d / (np.linalg.norm(d, axis=1, keepdims=True) + 1e-9)


def match(a: np.ndarray, b: np.ndarray, ratio: float = 0.8) -> np.ndarray:
    """Coppie (i1, i2) di descrittori SIFT normalizzati: il migliore, unico e
    reciproco (angolo fra i descrittori, come COLMAP)."""
    if len(a) < 2 or len(b) < 2:
        return np.zeros((0, 2), np.int64)
    sim = a @ b.T
    rows = np.arange(len(a))
    j = sim.argmax(1)
    top = sim[rows, j]
    ok = np.flatnonzero(top > 0.76)
    sub = sim[ok]
    sub[np.arange(len(ok)), j[ok]] = -1
    second = np.clip(sub.max(1, initial=-1), -1, 1)
    good = np.arccos(np.clip(top[ok], -1, 1)) < ratio * np.arccos(second)
    ok = ok[good]
    ok = ok[top[ok] >= sim.max(0)[j[ok]] - 1e-7]           # reciproco
    return np.stack([ok, j[ok]], 1)


def plane(points: np.ndarray, cams: np.ndarray, seed: int = 0):
    """Piano d'appoggio (n, d) con n verso le camere: n·p + d = 0. O None."""
    rng = np.random.default_rng(seed)
    c = np.median(points, 0)
    size = float(np.median(np.linalg.norm(cams - c, axis=1)))
    tol = 0.006 * size
    p = points[np.linalg.norm(points - c, axis=1) < 1.5 * size]
    if len(p) < 50:
        return None
    best, best_n = None, 0
    for _ in range(3000):
        i = p[rng.choice(len(p), 3, replace=False)]
        n = np.cross(i[1] - i[0], i[2] - i[0])
        ln = np.linalg.norm(n)
        if ln < 1e-3 * size * size:
            continue
        n /= ln
        d = -n @ i[0]
        side = cams @ n + d
        if (side < 0).mean() > 0.5:
            n, d, side = -n, -d, -side
        if (side > 0.1 * size).mean() < 0.95:
            continue
        h = p @ n + d
        below = (h < -3 * tol).mean()
        score = int((np.abs(h) < tol).sum() - 2 * below * len(p))
        if score > best_n:
            best, best_n = (n, d), score
    if best is None or best_n < 0.08 * len(p):
        return None
    n, d = best
    for _ in range(3):
        q = p[np.abs(p @ n + d) < tol]
        m = q.mean(0)
        v = np.linalg.svd(q - m, full_matrices=False)[2][2]
        n = v if v @ n > 0 else -v
        d = -float(n @ m)
    return n, d


def upright(n: np.ndarray) -> np.ndarray:
    """Rotazione che porta n su +Z."""
    x = np.cross([0, 1, 0] if abs(n[1]) < 0.9 else [1, 0, 0], n)
    x /= np.linalg.norm(x)
    return np.stack([x, np.cross(n, x), n])


def aim(centers: np.ndarray, dirs: np.ndarray) -> np.ndarray:
    """Punto più vicino a tutti gli assi delle camere: lì c'è l'oggetto."""
    a, b = np.zeros((3, 3)), np.zeros(3)
    for c, d in zip(centers, dirs):
        m = np.eye(3) - np.outer(d, d)
        a += m
        b += m @ c
    return np.linalg.solve(a, b)


def object_box(points: np.ndarray, at: np.ndarray, reach: float, floor: float):
    """Scatola dell'oggetto (min, max) dai punti sopra il piano, vicini
    all'asse `at` (x, y) e collegati fra loro. `reach` = raggio massimo."""
    from scipy.ndimage import binary_dilation, label
    q = points[(points[:, 2] > floor) & (np.hypot(points[:, 0] - at[0], points[:, 1] - at[1]) < reach)
               & (points[:, 2] < 2.5 * reach)]
    if len(q) < 30:
        return None
    n = 48
    lo = np.array([at[0] - reach, at[1] - reach, 0.0])
    step = 2 * reach / n
    ijk = np.clip(((q - lo) / step).astype(int), 0, [n - 1, n - 1, int(2.5 * reach / step)])
    grid = np.zeros((n, n, int(2.5 * reach / step) + 1), np.int32)
    np.add.at(grid, tuple(ijk.T), 1)
    lab, k = label(binary_dilation(grid > 0, iterations=2))
    if not k:
        return None
    mine = lab[tuple(ijk.T)]
    # il gruppo con più punti, pesando la vicinanza al centro inquadrato
    dist = np.hypot(q[:, 0] - at[0], q[:, 1] - at[1]) / reach
    votes = np.bincount(mine, weights=1.2 - dist, minlength=k + 1)
    sel = q[mine == votes[1:].argmax() + 1]
    if len(sel) < 30:
        return None
    lo, hi = np.percentile(sel, 0.5, axis=0), np.percentile(sel, 99.5, axis=0)
    pad = 0.06 * float((hi - lo).max())
    lo, hi = lo - pad, hi + pad
    lo[2] = 0.0
    return lo, hi


def gap(angles: np.ndarray) -> Tuple[float, float]:
    """Il pezzo di giro senza riprese: (ampiezza, centro) in gradi."""
    a = np.sort(np.degrees(angles) % 360)
    if len(a) < 2:
        return 360.0, 0.0
    d = np.diff(np.append(a, a[0] + 360))
    i = int(d.argmax())
    return float(d[i]), float((a[i] + d[i] / 2) % 360)
