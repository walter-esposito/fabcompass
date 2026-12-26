"""Dal pezzo copiato alla CNC e al laser (2026-12-26).

- `views` / `heights`: l'oggetto visto da un lato come mappa di altezze (per
  il rilievo e per le due metà da incollare);
- `slices`: le sezioni a metà di ogni strato (per le fette del laser).
"""

from __future__ import annotations

from typing import List, Tuple

import numpy as np

from . import store as ST

# lato: (asse verso destra, asse verso l'alto, asse verso chi guarda)
SIDES = {
    "davanti": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
    "destra": ((0, 1, 0), (0, 0, 1), (1, 0, 0)),
    "dietro": ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
    "sinistra": ((0, -1, 0), (0, 0, 1), (-1, 0, 0)),
    "alto": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "sotto": ((-1, 0, 0), (0, 1, 0), (0, 0, -1)),
}
OPPOSITE = {"davanti": "dietro", "destra": "sinistra", "dietro": "davanti", "sinistra": "destra", "alto": "sotto"}


def stamp(sid: object) -> float:
    """Cambia quando si corregge la misura: serve alle anteprime in memoria."""
    try:
        return (ST._dir(str(sid)) / "pezzo.stl").stat().st_mtime
    except (ST.Missing, OSError):
        return 0.0


def load(sid: str) -> Tuple[np.ndarray, np.ndarray, str]:
    """Vertici (mm veri), triangoli e nome di un oggetto copiato."""
    if not sid:
        raise ValueError("Scegli l'oggetto copiato.")
    try:
        d, info = ST._dir(sid), ST.get(sid)
    except ST.Missing:
        raise ValueError("Questo oggetto copiato non c'è più: scegline un altro.") from None
    if info["state"] != "done" or not (d / "superficie.npz").is_file():
        raise ValueError("Questo oggetto non è ancora pronto.")
    if not info["real"]:
        raise ValueError("Manca l'altezza vera dell'oggetto: aprilo in «Copia un oggetto» e scrivila.")
    with np.load(d / "superficie.npz") as z:
        v, f = z["v"].astype(np.float64), z["f"].astype(np.int64)
    v -= [*(v[:, :2].max(0) + v[:, :2].min(0)) / 2, v[:, 2].min()]
    # superficie.npz tiene la misura della ricostruzione, l'STL quella corretta
    raw = np.fromfile(d / "pezzo.stl", np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), offset=84)
    return v * (np.ptp(raw["v"][..., 2]) / np.ptp(v[:, 2])), f, info["name"]


def turn(v: np.ndarray, side: str) -> np.ndarray:
    """Coordinate viste da un lato: x a destra, y in alto, z verso chi guarda."""
    return v @ np.array(SIDES[side], np.float64).T


def heights(q: np.ndarray, f: np.ndarray, cell: float) -> Tuple[np.ndarray, float, float]:
    """Punto più vicino a chi guarda in ogni cella (-inf = niente oggetto).
    Riga 0 in alto; ritorna anche x del bordo sinistro e y di quello alto."""
    x0, y1 = q[:, 0].min() - cell, q[:, 1].max() + cell
    w = int(np.ceil((q[:, 0].max() - x0) / cell)) + 2
    h = int(np.ceil((y1 - q[:, 1].min()) / cell)) + 2
    t = np.stack([(q[:, 0] - x0) / cell - 0.5, (y1 - q[:, 1]) / cell - 0.5, q[:, 2]], 1)[f]
    # triangoli grandi (la base piatta) divisi finché stanno in pochi pixel
    small = []
    while len(t):
        big = np.ptp(t[..., :2], axis=1).max(1) > 6
        small.append(t[~big])
        t = t[big]
        m = (t + np.roll(t, -1, 1)) / 2
        t = np.concatenate([np.stack([t[:, 0], m[:, 0], m[:, 2]], 1), np.stack([t[:, 1], m[:, 1], m[:, 0]], 1),
                            np.stack([t[:, 2], m[:, 2], m[:, 1]], 1), m])
    t = np.concatenate(small)
    out = np.full(w * h, -np.inf)
    lo = np.ceil(t[..., :2].min(1) - 1e-6).astype(np.int64)
    n = np.floor(t[..., :2].max(1) + 1e-6).astype(np.int64) - lo + 1
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    det = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    det = np.where(np.abs(det) < 1e-9, np.nan, det)
    for i in range(int(n[:, 0].max(initial=0))):
        for j in range(int(n[:, 1].max(initial=0))):
            k = np.flatnonzero((n[:, 0] > i) & (n[:, 1] > j))
            px, py = lo[k, 0] + i, lo[k, 1] + j
            dx, dy = px - a[k, 0], py - a[k, 1]
            u = (dx * (c[k, 1] - a[k, 1]) - dy * (c[k, 0] - a[k, 0])) / det[k]
            s = (dy * (b[k, 0] - a[k, 0]) - dx * (b[k, 1] - a[k, 1])) / det[k]
            ok = (u >= -1e-6) & (s >= -1e-6) & (u + s <= 1 + 1e-6)
            k = k[ok]
            z = a[k, 2] + u[ok] * (b[k, 2] - a[k, 2]) + s[ok] * (c[k, 2] - a[k, 2])
            np.maximum.at(out, py[ok] * w + px[ok], z)
    return out.reshape(h, w), float(x0), float(y1)


def slices(v: np.ndarray, f: np.ndarray, n: int) -> List[object]:
    """n sezioni (CrossSection) di un pezzo che poggia in z = 0, dal basso."""
    import manifold3d as mf
    m = mf.Manifold(mf.Mesh(v.astype(np.float32), f.astype(np.uint32)))
    if m.is_empty():
        raise ValueError("Questo pezzo non si riesce ad affettare: rifai la copia.")
    t = float(np.ptp(v[:, 2])) / n
    return [m.slice((i + 0.5) * t).simplify(0.04) for i in range(n)]
