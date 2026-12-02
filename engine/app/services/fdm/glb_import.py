"""Modello GLB a colori (es. vinish.dev) -> 3MF a colori pronto da stampare.

I modelli per i giochi e i render sono fatti di tanti pezzi aperti, un
colore per materiale, in metri con l'asse Y in alto. Qui:
1. Y in alto -> Z in alto, metri -> mm, grandezza stampabile (MAX_MM);
2. colori dei materiali riuniti in al massimo `colors` filamenti (i più
   vicini e più piccoli insieme, per superficie);
3. superficie -> solido pieno su una griglia (i pezzi aperti si chiudono);
4. ogni punto del solido prende il colore della superficie più vicina e il
   pezzo si divide nei colori (stesso taglio del pupazzetto a sezioni).
"""

from __future__ import annotations

import io
from typing import List, Tuple

import numpy as np

MAX_MM = 120.0          # lato più lungo di serie
MIN_MM = 40.0
MAX_VOX = 3_500_000      # celle della griglia (memoria e tempo): ~0,8 mm su 120 mm, basta per stampare


def _rgb(g) -> np.ndarray:
    vis = getattr(g, "visual", None)
    mat = getattr(vis, "material", None)
    for attr in ("baseColorFactor", "main_color", "diffuse"):
        c = getattr(mat, attr, None)
        if c is not None:
            c = np.asarray(c, np.float32).ravel()[:3]
            return c * 255.0 if c.max() <= 1.0 else c
    try:
        return np.asarray(vis.main_color, np.float32)[:3]
    except Exception:
        return np.array([200, 200, 200], np.float32)


def _merge(colors: List[np.ndarray], weights: List[float], k: int) -> Tuple[np.ndarray, List[int]]:
    """Colori -> k (Ward in Lab, resta il colore della parte più grande)."""
    from .photo_object import _lab
    groups = [([i], c, w) for i, (c, w) in enumerate(zip(colors, weights))]
    while len(groups) > max(1, k):
        best = None
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                d = float(((_lab(groups[i][1]) - _lab(groups[j][1])) ** 2).sum())
                cost = d * groups[i][2] * groups[j][2] / (groups[i][2] + groups[j][2])
                if best is None or cost < best[0]:
                    best = (cost, i, j)
        _c, i, j = best
        gi, gj = groups[i], groups[j]
        groups[i] = (gi[0] + gj[0], gi[1] if gi[2] >= gj[2] else gj[1], gi[2] + gj[2])
        groups.pop(j)
    pal = np.array([g[1] for g in groups], np.float32)
    lab = [0] * len(colors)
    for gi_, g in enumerate(groups):
        for i in g[0]:
            lab[i] = gi_
    return pal, lab


def glb_to_3mf(data: bytes, colors: int = 4, max_mm: float = MAX_MM) -> bytes:
    from .color_export import write_3mf
    objs, hexes = glb_parts(data, colors, max_mm)
    return write_3mf(objs, {i: h for i, h in enumerate(hexes)}, assembly_name="vinish.dev")


def glb_parts(data: bytes, colors: int = 4, max_mm: float = MAX_MM):
    """[(nome, colore, vertici, triangoli)] in mm e i colori "#rrggbb"."""
    import trimesh
    from scipy import ndimage
    from scipy.ndimage import gaussian_filter
    from . import photo_object as P
    from . import figure_sections as FS
    from .cutout import hex_colors

    sc = trimesh.load(io.BytesIO(data), file_type="glb")
    meshes = sc.dump() if hasattr(sc, "dump") else [sc]
    meshes = [m for m in meshes if hasattr(m, "faces") and len(m.faces)]
    if not meshes:
        raise ValueError("il modello non contiene superfici")
    # Y in alto -> Z in alto
    for m in meshes:
        v = np.asarray(m.vertices, np.float64)
        m.vertices = np.column_stack([v[:, 0], -v[:, 2], v[:, 1]])
    allv = np.vstack([m.vertices for m in meshes])
    lo, hi = allv.min(0), allv.max(0)
    size = float((hi - lo).max())
    target = float(np.clip(size * 1000.0, MIN_MM, max_mm))
    k_s = target / max(size, 1e-9)
    for m in meshes:
        m.vertices = (np.asarray(m.vertices) - [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]]) * k_s
    dims = (hi - lo) * k_s
    vol = float(np.prod(np.maximum(dims, 1.0)))
    step = max(0.25, (vol / MAX_VOX) ** (1 / 3))

    cols = [_rgb(m) for m in meshes]
    areas = [float(m.area) for m in meshes]
    pal, grp = _merge(cols, areas, colors)
    k = len(pal)

    pad = 4 * step
    lo_g = np.array([-dims[0] / 2 - pad, -dims[1] / 2 - pad, -pad])
    shape = tuple(int(np.ceil((d + 2 * pad) / step)) + 1 for d in dims)
    lab = np.full(shape, -1, np.int8)
    occ = np.zeros(shape, bool)
    # prima le parti grandi, poi le piccole (i dettagli piccoli non spariscono)
    for i in sorted(range(len(meshes)), key=lambda i: -areas[i]):
        m = meshes[i]
        n = int(min(300_000, max(2000, m.area / (step * 0.6) ** 2)))
        pts, _ = trimesh.sample.sample_surface(m, n, seed=1)
        ix = np.clip(np.round((pts - lo_g) / step).astype(int), 0, np.array(shape) - 1)
        occ[ix[:, 0], ix[:, 1], ix[:, 2]] = True
        lab[ix[:, 0], ix[:, 1], ix[:, 2]] = grp[i]
    occ = ndimage.binary_dilation(occ, iterations=1)
    occ = ndimage.binary_fill_holes(occ)
    inside = ndimage.distance_transform_edt(occ)
    outside = ndimage.distance_transform_edt(~occ)
    f = gaussian_filter(((inside - outside) * step).astype(np.float32), 0.7)
    del inside, outside
    ii = ndimage.distance_transform_edt(lab < 0, return_distances=False, return_indices=True)
    lab3 = lab[tuple(ii)].astype(np.int16)
    del ii
    box = (lo_g, step, shape)
    solid = P._level_set(f, out=-2.0, box=box)
    if solid.is_empty():
        raise ValueError("non riesco a rendere solido il modello")
    pieces, _base = FS.color_pieces(solid, f, lab3, box, k, line=-1, step=step)
    objs = []
    for c, q in pieces:
        if q.is_empty():
            continue
        try:
            q = q.simplify(step * 0.25)          # meno triangoli: file molto più leggero
        except Exception:
            pass
        v, tri = P._mesh(q)
        objs.append((f"Colore {c + 1}", int(c), np.asarray(v).tolist(), np.asarray(tri).tolist()))
    return objs, hex_colors(P.snap_filaments(pal))
