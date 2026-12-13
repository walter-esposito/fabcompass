"""Oggetti parametrici con filetti e raccordi (2026-11-21), fra le «Idee da
stampare»: barattolo con tappo a vite, vite e dado, staffa a L.

Filetti veri generati come superficie elicoidale (profilo trapezio con
fianchi a 45 gradi: si stampano senza supporti) e booleane con manifold3d
(Apache-2.0). I giochi sono pensati per la stampa FDM (0,3-0,4 mm sul
raggio). Codice originale.
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import numpy as np

from . import signs3d as S
from .ideas3d import _model, _view_from
from .signs3d import Canvas, Model, Part, _choice, _Ctx, _f

Mesh = Tuple[np.ndarray, np.ndarray]


def _mf():
    import manifold3d
    return manifold3d


def _to_mf(mesh: Mesh):
    mf = _mf()
    v, f = mesh
    return mf.Manifold(mf.Mesh(vert_properties=np.asarray(v, np.float32), tri_verts=np.asarray(f, np.uint32)))


def _from_mf(m) -> Mesh:
    me = m.to_mesh()
    return np.asarray(me.vert_properties)[:, :3].astype(np.float64), np.asarray(me.tri_verts).astype(np.int64)


def thread_rod(r_major: float, depth: float, pitch: float, length: float, seg: int = 96,
               dz: float = 0.25) -> Mesh:
    """Cilindro filettato (asse Z, da 0 a length): r(theta, z) = minore +
    profondita' x profilo trapezio della fase lungo l'elica."""
    r_minor = r_major - depth
    nth = seg
    nz = max(4, int(math.ceil(length / dz)))
    th = np.linspace(0, 2 * math.pi, nth, endpoint=False)
    zs = np.linspace(0, length, nz + 1)
    T, Z = np.meshgrid(th, zs)
    phase = ((Z - pitch * T / (2 * math.pi)) / pitch) % 1.0
    # trapezio: cresta piatta 25%, fianchi 25% ciascuno, fondo 25%
    prof = np.clip(np.minimum((phase - 0.125) / 0.25, (0.875 - phase) / 0.25), 0, 1)
    Rr = r_minor + depth * prof
    X, Y = Rr * np.cos(T), Rr * np.sin(T)
    v = np.stack([X, Y, Z], -1).reshape(-1, 3)
    idx = lambda k, j: k * nth + (j % nth)  # noqa: E731
    tris = []
    for k in range(nz):
        for j in range(nth):
            a, b, c, d = idx(k, j), idx(k, j + 1), idx(k + 1, j + 1), idx(k + 1, j)
            tris += [(a, b, c), (a, c, d)]
    nv = len(v)
    v = np.vstack([v, [[0, 0, 0], [0, 0, length]]])
    for j in range(nth):
        tris.append((nv, idx(0, j + 1), idx(0, j)))
        tris.append((nv + 1, idx(nz, j), idx(nz, j + 1)))
    return v, np.asarray(tris, np.int64)


def _cyl(r: float, h: float, z0: float = 0.0, seg: int = 96):
    return _mf().Manifold.cylinder(h, r, r, seg).translate((0, 0, z0))


def _hex(s: float, h: float, z0: float = 0.0):
    """Esagono con distanza fra le facce s."""
    r = s / math.sqrt(3)
    return _mf().Manifold.cylinder(h, r, r, 6).translate((0, 0, z0))


def _view(parts: List[Tuple[int, Mesh]], size: float) -> np.ndarray:
    allv = np.concatenate([v for _c, (v, _f) in parts])
    ctr = (allv[:, :2].min(0) + allv[:, :2].max(0)) / 2
    span = float((allv[:, :2].max(0) - allv[:, :2].min(0)).max()) + 10
    size = max(size, span)
    cv = Canvas(size, size, max(0.2, size / 500))
    layers = []
    for c, (v0, f) in parts:
        v = v0.copy()
        v[:, :2] -= ctr

        step = max(1, len(f) // 60000)

        def fn(d, v=v, f=f, step=step):
            for tri in f[::step]:
                d.polygon([cv.px(float(v[i, 0]), float(v[i, 1])) for i in tri], fill=255)
        m = cv.draw(fn)
        if step > 1:
            # saltando triangoli restano buchi a righe (2026-12-13, mappa in
            # rilievo): si richiudono, la sagoma vista dall'alto non cambia
            from scipy import ndimage
            m = ndimage.binary_closing(m, iterations=3) | m
        layers.append((c, m))
    return _view_from(cv, layers)


# ---------------------------------------------------------------- barattolo

def build_barattolo(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    D, H = float(p["diameter"]), float(p["height"])
    R = D / 2
    pitch, depth, wall, floor = 3.0, 1.2, 2.0, 2.0
    neck_h = 12.0
    seg = 64 if preview else 128
    r_neck = R - 2.5                         # filetto maschio sul collo
    clear = 0.4
    body = _cyl(R, H - neck_h, 0, seg)
    neck = _to_mf(thread_rod(r_neck, depth, pitch, neck_h, seg)).translate((0, 0, H - neck_h))
    cavity = _cyl(r_neck - depth - wall, H, floor, seg)
    jar = (body + neck) - cavity
    # tappo: filetto femmina col gioco, stampato capovolto (cielo sul piatto)
    lid_h = neck_h + 2.0
    lid_outer = _cyl(R, lid_h, 0, seg)
    female = _to_mf(thread_rod(r_neck + clear, depth, pitch, neck_h + 1.0, seg)).translate((0, 0, 2.0))
    lid = lid_outer - female
    lid = lid.translate((D + 10, 0, 0))
    if r_neck - depth - wall < 8:
        raise ValueError("Diametro troppo piccolo per un barattolo con il tappo a vite: almeno 40 mm.")
    parts = [Part("Barattolo", 0, _from_mf(jar)), Part("Tappo", 1, _from_mf(lid))]
    ctx.notes.append("Il tappo si stampa capovolto (la parte piatta sul piatto): niente supporti.")
    ctx.notes.append(f"Filetto passo {pitch:g} mm con {clear:g} mm di gioco: se il tappo è duro, "
                     "passa un po' di carta vetro sul filetto del barattolo.")
    view = _view([(0, parts[0].mesh), (1, parts[1].mesh)], 2.4 * D + 20)
    return _model(parts, colors, ["Barattolo", "Tappo"], ctx.notes, view)


# ---------------------------------------------------------------- vite e dado

THREADS = {"M8": (8, 1.25, 13), "M10": (10, 1.5, 17), "M12": (12, 1.75, 19),
           "M16": (16, 2.0, 24), "M20": (20, 2.5, 30)}


def build_vite(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    d, pitch, s = THREADS[p["size"]]
    if p["coarse"] == "si":
        pitch = max(pitch, 2.5)          # filetto grosso: si stampa meglio
    L = float(p["length"])
    depth = pitch * 0.45
    seg = 64 if preview else 96
    head_h = 0.65 * d
    head = _hex(s, head_h)
    shank = _to_mf(thread_rod(d / 2, depth, pitch, L, seg)).translate((0, 0, head_h - 0.01))
    bolt = head + shank
    parts = [Part("Vite", 0, _from_mf(bolt))]
    labels = ["Vite"]
    if p["nut"] == "si":
        clear = 0.3
        nut = _hex(s, 0.8 * d) - _to_mf(thread_rod(d / 2 + clear, depth, pitch, 0.8 * d + 2, seg)).translate((0, 0, -1))
        nut = nut.translate((s + 8, 0, 0))
        parts.append(Part("Dado", 1, _from_mf(nut)))
        labels.append("Dado")
    ctx.notes.append("La vite si stampa in piedi con la testa sul piatto. Per viti robuste: 4 pareti "
                     "e 40% di riempimento.")
    if d <= 10 and p["coarse"] != "si":
        ctx.notes.append("Sotto M12 il filetto standard è fine per un ugello da 0,4: prova il «filetto grosso».")
    view = _view([(i, pt.mesh) for i, pt in enumerate(parts)], 2.2 * s + 30)
    return _model(parts, colors, labels, ctx.notes, view)


# ---------------------------------------------------------------- staffa

def build_staffa(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    mf = _mf()
    W, A, B, T = float(p["width"]), float(p["arm_a"]), float(p["arm_b"]), float(p["thickness"])
    hole = float(p["hole"])
    seg = 48 if preview else 96
    base = mf.Manifold.cube((A, W, T))                      # braccio sul piatto
    up = mf.Manifold.cube((T, W, B))                        # braccio in piedi
    solid = base + up
    # raccordo interno (resiste meglio allo sforzo)
    rf = min(float(p["fillet"]), A - T - 1, B - T - 1)
    if rf > 0.5:
        block = mf.Manifold.cube((rf, W, rf)).translate((T, 0, T))
        cut = mf.Manifold.cylinder(W + 2, rf, rf, seg).rotate((-90, 0, 0)).translate((T + rf, -1, T + rf))
        solid = solid + (block - cut)
    if p["gusset"] == "si":
        g = min(A, B) * 0.6
        tri = mf.CrossSection([[(0.0, 0.0), (g, 0.0), (0.0, g)]]).extrude(min(4.0, W / 4))
        tri = tri.rotate((90, 0, 0)).translate((T, W / 2 + min(4.0, W / 4) / 2, T))
        solid = solid + tri
    # fori per le viti (con svasatura sul lato di appoggio della vite)
    holes = []
    n = 2 if W >= 4 * hole + 10 else 1
    ys = [W / 2] if n == 1 else [W / 4, 3 * W / 4]
    for y in ys:
        holes.append(mf.Manifold.cylinder(T + 2, hole / 2, hole / 2, 32).translate(((A + T) / 2 + T / 2, y, -1)))
        holes.append(mf.Manifold.cylinder(T + 2, hole / 2, hole / 2, 32).rotate((0, 90, 0))
                     .translate((-1, y, (B + T) / 2 + T / 2)))
    solid = solid - mf.Manifold.batch_boolean(holes, mf.OpType.Add)
    v, f = _from_mf(solid)
    v = v - np.array([A / 2, W / 2, 0.0])
    parts = [Part("Staffa", 0, (v, f))]
    ctx.notes.append("Si stampa così com'è (braccio lungo sul piatto). Per carichi pesanti: 4 pareti, "
                     "riempimento 50% e PETG.")
    view = _view([(0, parts[0].mesh)], max(A, W) * 1.3 + 10)
    return _model(parts, colors, ["Staffa"], ctx.notes, view)


NEW_KINDS: Dict[str, dict] = {
    "barattolo": {
        "label": "Barattolo con tappo a vite", "group": "Casa e ufficio",
        "desc": "Barattolo con il tappo che si avvita davvero (filetto stampabile senza supporti).",
        "colors": [("Barattolo", "#4f86c6"), ("Tappo", "#f2a541")],
        "fields": [
            _f("diameter", "Diametro (mm)", "number", 60, min=40, max=140, step=5),
            _f("height", "Altezza (mm)", "number", 60, min=30, max=160, step=5),
        ],
    },
    "vite": {
        "label": "Vite e dado", "group": "Officina",
        "desc": "Vite esagonale con dado, misure metriche (M8-M20) o filetto grosso facile da stampare.",
        "colors": [("Vite", "#9aa5b1"), ("Dado", "#e07a5f")],
        "fields": [
            _choice("size", "Misura", "M12", [(k, k) for k in THREADS]),
            _f("length", "Lunghezza (mm)", "number", 30, min=10, max=120, step=5),
            _choice("nut", "Dado", "si", [("si", "Sì"), ("no", "No")]),
            _choice("coarse", "Filetto grosso (più facile da stampare)", "si", [("si", "Sì"), ("no", "No, standard")]),
        ],
    },
    "staffa": {
        "label": "Staffa a L", "group": "Officina",
        "desc": "Staffa ad angolo con raccordo interno, rinforzo e fori per le viti, su misura.",
        "colors": [("Staffa", "#2a9d8f")],
        "fields": [
            _f("width", "Larghezza (mm)", "number", 30, min=10, max=120, step=1),
            _f("arm_a", "Braccio sul piatto (mm)", "number", 40, min=15, max=150, step=1),
            _f("arm_b", "Braccio in piedi (mm)", "number", 40, min=15, max=150, step=1),
            _f("thickness", "Spessore (mm)", "number", 5, min=2, max=15, step=0.5),
            _f("hole", "Foro per la vite (mm)", "number", 4.5, min=2, max=10, step=0.5),
            _f("fillet", "Raccordo interno (mm)", "number", 6, min=0, max=30, step=1),
            _choice("gusset", "Rinforzo triangolare", "si", [("si", "Sì"), ("no", "No")]),
        ],
    },
}

S.KINDS.update(NEW_KINDS)
S.BUILDERS.update({"barattolo": build_barattolo, "vite": build_vite, "staffa": build_staffa})
