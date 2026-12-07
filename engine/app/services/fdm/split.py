"""Dividere un modello troppo grande per il piatto (2026-11-21).

Il modello viene tagliato in una griglia di pezzi che stanno sul piatto
(con 10 mm di margine). Sulle facce di taglio si fanno fori per perni di
allineamento (cilindri da 5 mm stampati a parte): i pezzi si incastrano
nella posizione giusta e si incollano.

Booleane con manifold3d (Apache-2.0): tagli puliti e chiusi. Codice
originale.
"""

from __future__ import annotations

import io
import math
from typing import Dict, List, Optional, Tuple

import numpy as np
import trimesh

MARGIN = 10.0
PIN_R = 2.5           # perno da 5 mm
PIN_CLEAR = 0.15      # gioco sul raggio del foro
PIN_DEPTH = 6.0       # profondita' del foro per lato
PIN_EDGE = 3.0        # distanza minima del foro dal bordo del taglio
MAX_PARTS = 12


class SplitError(ValueError):
    pass


def _manifold():
    try:
        import manifold3d  # noqa: F401
        return manifold3d
    except ImportError as exc:  # pragma: no cover - dipendenza richiesta
        raise SplitError("manca la libreria manifold3d (pip install manifold3d)") from exc


def load(data: bytes, filename: str) -> trimesh.Trimesh:
    ext = (filename.rsplit(".", 1)[-1] or "stl").lower()
    if ext not in ("stl", "obj", "ply"):
        raise SplitError("Per dividere il modello serve un file STL, OBJ o PLY.")
    try:
        m = trimesh.load(io.BytesIO(data), file_type=ext, force="mesh")
    except Exception as exc:
        raise SplitError("Modello non leggibile.") from exc
    if not isinstance(m, trimesh.Trimesh) or len(m.faces) == 0:
        raise SplitError("Il file non contiene un modello 3D.")
    m.merge_vertices()
    m.remove_unreferenced_vertices()
    # facce girate al contrario (volume negativo): capita con alcuni
    # esportatori; senza questo il taglio restituiva zero pezzi
    if not m.is_winding_consistent:
        trimesh.repair.fix_winding(m)
    if m.is_watertight and m.volume < 0:
        m.invert()
    return m


def plan(size: Tuple[float, float, float], bed: Tuple[float, float, float]) -> Tuple[int, int, int]:
    """Quanti pezzi per asse servono (griglia)."""
    out = []
    for s, b in zip(size, bed):
        usable = max(10.0, b - MARGIN)
        out.append(max(1, math.ceil((s - 1e-6) / usable)))
    return tuple(out)  # type: ignore[return-value]


def check(mesh: trimesh.Trimesh, bed: Tuple[float, float, float]) -> Dict[str, object]:
    size = tuple(float(v) for v in mesh.extents)
    n = plan(size, bed)
    fits = all(s <= b for s, b in zip(size, bed))
    return {"fits": fits, "size": [round(v, 1) for v in size], "bed": list(bed),
            "grid": list(n), "parts": int(np.prod(n))}


def _to_manifold(mesh: trimesh.Trimesh):
    mf = _manifold()
    m = mf.Manifold(mf.Mesh(vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
                            tri_verts=np.asarray(mesh.faces, dtype=np.uint32)))
    if m.status() != mf.Error.NoError or m.is_empty():
        raise SplitError("Il modello ha buchi o facce rovinate: riparalo (per esempio con "
                         "«Ripara modello» di OrcaSlicer) e riprova.")
    return m


def _to_trimesh(m) -> trimesh.Trimesh:
    mesh = m.to_mesh()
    return trimesh.Trimesh(vertices=np.asarray(mesh.vert_properties)[:, :3],
                           faces=np.asarray(mesh.tri_verts), process=False)


def _pin_points(section, inset: float) -> List[Tuple[float, float]]:
    """Fino a 2 punti per ogni isola della sezione, lontani dal bordo."""
    inner = section.offset(-inset)
    pts: List[Tuple[float, float]] = []
    for comp in inner.decompose():
        if comp.area() < 1.0:
            continue
        polys = comp.to_polygons()
        if not polys:
            continue
        ring = np.asarray(max(polys, key=len), dtype=float)
        c = ring.mean(axis=0)
        if _inside(c, polys):
            cand = [c]
        else:
            cand = [ring[0]]
        # un secondo perno lontano dal primo, se l'isola e' lunga
        far = ring[np.argmax(np.hypot(*(ring - cand[0]).T))]
        if np.hypot(*(far - cand[0])) > 4 * PIN_R + 6:
            mid = (far + cand[0]) / 2
            second = mid if _inside(mid, polys) else far
            cand.append(second)
        pts.extend((float(x), float(y)) for x, y in cand)
    return pts[:4]


def _inside(p, polys) -> bool:
    x, y = p
    inside = False
    for poly in polys:
        a = np.asarray(poly)
        x0, y0 = a[:, 0], a[:, 1]
        x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
        cross = ((y0 > y) != (y1 > y)) & (x < (x1 - x0) * (y - y0) / (y1 - y0 + 1e-12) + x0)
        inside ^= bool(np.count_nonzero(cross) % 2)
    return inside


# rotazioni che portano l'asse del taglio su Z (per slice) e indietro
_TO_Z = {0: (0.0, -90.0, 0.0), 1: (90.0, 0.0, 0.0), 2: (0.0, 0.0, 0.0)}


def split(mesh: trimesh.Trimesh, bed: Tuple[float, float, float],
          pins: bool = True) -> Dict[str, object]:
    mf = _manifold()
    lo = mesh.bounds[0].astype(float)
    hi = mesh.bounds[1].astype(float)
    size = hi - lo
    grid = plan(tuple(size), bed)
    total = int(np.prod(grid))
    if total == 1:
        raise SplitError("Il modello sta già sul piatto: non serve dividerlo.")
    if total > MAX_PARTS:
        raise SplitError(f"Servirebbero {total} pezzi: troppi. Rimpicciolisci il modello o usa una stampante più grande.")
    solid = _to_manifold(mesh)
    cuts = {ax: [lo[ax] + size[ax] * k / grid[ax] for k in range(1, grid[ax])] for ax in range(3)}
    # fori dei perni su ogni piano di taglio
    holes = []
    pin_count = 0
    notes: List[str] = []
    if pins:
        for ax in range(3):
            rx, ry, rz = _TO_Z[ax]
            rot = solid.rotate((rx, ry, rz))
            others = [a for a in range(3) if a != ax]
            for c in cuts[ax]:
                # coordinata del piano dopo la rotazione
                probe = np.zeros(3)
                probe[ax] = c
                zc = _rotate_point(probe, (rx, ry, rz))[2]
                sec = rot.slice(float(zc))
                if sec.is_empty():
                    continue  # il taglio passa nel vuoto (es. due oggetti staccati)
                # perni per ogni coppia di pezzi che si toccano su questo piano:
                # la sezione va divisa dagli altri tagli, altrimenti un perno
                # al centro cade proprio sul taglio dell'altro asse (2026-12-07)
                pts = []
                for e0 in _cells(cuts[others[0]]):
                    for e1 in _cells(cuts[others[1]]):
                        cell = _cell_rect(ax, c, others, e0, e1, (rx, ry, rz))
                        part = sec ^ cell
                        if part.is_empty():
                            continue
                        pts.extend(_pin_points(part, PIN_R + PIN_CLEAR + PIN_EDGE))
                if not pts:
                    notes.append("Un taglio è troppo sottile per i perni: lì i pezzi vanno solo incollati.")
                    continue
                for (u, v) in pts:
                    cyl = mf.Manifold.cylinder(2 * PIN_DEPTH + 0.4, PIN_R + PIN_CLEAR, PIN_R + PIN_CLEAR, 32, True)
                    cyl = cyl.translate((u, v, zc))
                    if ax != 2:
                        cyl = _unrotate(cyl, (rx, ry, rz))
                    holes.append(cyl)
                    pin_count += 1
    if holes:
        solid = solid - mf.Manifold.batch_boolean(holes, mf.OpType.Add)
    parts = []
    names_ax = [("sinistra", "destra"), ("davanti", "dietro"), ("sotto", "sopra")]
    big = 1e4
    idx = 0
    for i in range(grid[0]):
        for j in range(grid[1]):
            for k in range(grid[2]):
                box_lo = []
                box_hi = []
                for ax, n in zip(range(3), (i, j, k)):
                    edges = [-big] + cuts[ax] + [big]
                    box_lo.append(edges[n])
                    box_hi.append(edges[n + 1])
                ext = np.array(box_hi) - np.array(box_lo)
                cube = mf.Manifold.cube(tuple(float(v) for v in ext)).translate(tuple(float(v) for v in box_lo))
                piece = solid ^ cube
                if piece.is_empty() or piece.volume() < 1.0:
                    continue
                idx += 1
                tm = _to_trimesh(piece)
                where = []
                for ax, n in zip(range(3), (i, j, k)):
                    if grid[ax] > 1:
                        where.append(names_ax[ax][0] if n == 0 else names_ax[ax][1] if n == grid[ax] - 1 else "centro")
                buf = io.BytesIO()
                tm.export(buf, file_type="stl")
                parts.append({"name": f"pezzo {idx}" + (f" ({', '.join(where)})" if where else ""),
                              "size": [round(float(v), 1) for v in tm.extents],
                              "stl": buf.getvalue()})
    pin_stl = None
    if pin_count:
        pin = trimesh.creation.cylinder(radius=PIN_R, height=2 * PIN_DEPTH - 1.0, sections=32)
        pin.apply_translation((0, 0, (2 * PIN_DEPTH - 1.0) / 2))
        row = []
        for n in range(pin_count + 1):  # uno di scorta
            p = pin.copy()
            p.apply_translation(((n % 6) * 9.0, (n // 6) * 9.0, 0))
            row.append(p)
        buf = io.BytesIO()
        trimesh.util.concatenate(row).export(buf, file_type="stl")
        pin_stl = buf.getvalue()
    return {"grid": list(grid), "parts": parts, "pins": pin_count,
            "pins_stl": pin_stl, "notes": sorted(set(notes))}


def _cells(cuts: List[float]) -> List[Tuple[float, float]]:
    edges = [-1e4] + list(cuts) + [1e4]
    return list(zip(edges[:-1], edges[1:]))


def _cell_rect(ax: int, c: float, others: List[int], e0, e1, deg):
    """Il rettangolo di una cella del piano di taglio, nelle coordinate
    della sezione ruotata (u, v)."""
    mf = _manifold()
    corners = []
    for a in e0:
        for b in e1:
            p = np.zeros(3)
            p[ax] = c
            p[others[0]] = a
            p[others[1]] = b
            corners.append(_rotate_point(p, deg)[:2])
    corners = np.array(corners)
    lo = corners.min(axis=0)
    hi = corners.max(axis=0)
    return mf.CrossSection.square((float(hi[0] - lo[0]), float(hi[1] - lo[1]))).translate(
        (float(lo[0]), float(lo[1])))


def _rot_matrix(deg: Tuple[float, float, float]) -> np.ndarray:
    # stesso ordine di manifold3d.rotate: prima X, poi Y, poi Z
    rx, ry, rz = (math.radians(v) for v in deg)
    X = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Y = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Z = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
    return Z @ Y @ X


def _rotate_point(p: np.ndarray, deg) -> np.ndarray:
    return _rot_matrix(deg) @ p


def _unrotate(m, deg):
    """Inversa di Manifold.rotate(deg) applicata con una matrice 3x4."""
    R = _rot_matrix(deg).T
    mat = [[float(R[r][c]) for c in range(3)] + [0.0] for r in range(3)]
    return m.transform(mat)
