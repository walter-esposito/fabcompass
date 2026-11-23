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
from typing import List, Tuple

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
_TRI: "OrderedDict[str, Tuple[np.ndarray, bytes]]" = OrderedDict()   # foto -> (triplano, png ingresso)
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
    return x.astype(np.float32), shown, how


def triplane(data: bytes) -> Tuple[np.ndarray, bytes, str]:
    key = hashlib.sha1(data).hexdigest()
    if key in _TRI:
        _TRI.move_to_end(key)
        tri, png = _TRI[key]
        return tri, png, "cache"
    x, shown, how = prepare(data)
    enc = _sess("enc")
    tri = enc.run(None, {enc.get_inputs()[0].name: x})[0].astype(np.float32)
    buf = io.BytesIO()
    shown.save(buf, "PNG")
    _TRI[key] = (tri, buf.getvalue())
    while len(_TRI) > 3:
        _TRI.popitem(last=False)
    return tri, buf.getvalue(), how


def density_grid(tri: np.ndarray, n: int) -> np.ndarray:
    """Densità su una griglia n³ (indici x, y, z) in [-RADIUS, RADIUS]."""
    key = (hashlib.sha1(tri.tobytes()).hexdigest(), n)
    if key in _GRID:
        return _GRID[key]
    dec = _sess("dec")
    lin = np.linspace(-RADIUS, RADIUS, n, dtype=np.float32)
    pts = np.stack(np.meshgrid(lin, lin, lin, indexing="ij"), -1).reshape(-1, 3)
    names = [i.name for i in dec.get_inputs()]
    out = np.empty(len(pts), np.float32)
    step = 262144
    for i in range(0, len(pts), step):
        out[i:i + step] = dec.run(None, {names[0]: tri, names[1]: pts[i:i + step]})[0].reshape(-1)
    g = out.reshape(n, n, n)
    _GRID[key] = g
    while len(_GRID) > 4:
        _GRID.popitem(last=False)
    return g


def surface(grid: np.ndarray, smooth: float = 0.8):
    """Solido chiuso (manifold3d) dove la densità supera la soglia.
    Si lavora sul logaritmo della densità (va da 1e-7 a 1e5: interpolata
    così la superficie viene liscia, non a gradini), un filo sfocato."""
    import manifold3d as m3
    from scipy.ndimage import gaussian_filter
    n = grid.shape[0]
    lg = np.log(np.maximum(grid, 1e-6)) - math.log(THRESHOLD)
    if smooth > 0:
        lg = gaussian_filter(lg, smooth)
    out = -8.0
    g = np.pad(lg, 1, constant_values=out)   # chiuso anche ai bordi
    h = 2 * RADIUS / (n - 1)
    lo = -RADIUS - h
    gl = g.tolist()
    top = n + 1

    def f(x: float, y: float, z: float) -> float:
        fx, fy, fz = (x - lo) / h, (y - lo) / h, (z - lo) / h
        i, j, k = int(fx), int(fy), int(fz)
        if i < 0 or j < 0 or k < 0 or i >= top or j >= top or k >= top:
            return out
        dx, dy, dz = fx - i, fy - j, fz - k
        a, b = gl[i], gl[i + 1]
        c00 = a[j][k] * (1 - dx) + b[j][k] * dx
        c01 = a[j][k + 1] * (1 - dx) + b[j][k + 1] * dx
        c10 = a[j + 1][k] * (1 - dx) + b[j + 1][k] * dx
        c11 = a[j + 1][k + 1] * (1 - dx) + b[j + 1][k + 1] * dx
        return (c00 * (1 - dy) + c10 * dy) * (1 - dz) + (c01 * (1 - dy) + c11 * dy) * dz

    r = RADIUS + h
    solid = m3.Manifold.level_set(f, [-r, -r, -r, r, r, r], h)
    parts = solid.decompose()
    if not parts:
        raise ValueError("Il modello non ha riconosciuto un oggetto: prova una foto con il soggetto "
                         "intero, ben illuminato, su uno sfondo semplice.")
    # via i pezzetti staccati: resta il pezzo più grande
    return max(parts, key=lambda p: p.volume())


def _mesh(solid) -> S.Mesh:
    mm = solid.to_mesh()
    v = np.asarray(mm.vert_properties, np.float64)[:, :3]
    f = np.asarray(mm.tri_verts, np.int64)
    return v, f


def build_oggetto(p: dict, colors: List[str], preview: bool) -> S.Model:
    import manifold3d as m3
    from .ideas3d import _img, _model
    ctx = _Ctx(0)
    tri, shown_png, how = triplane(_img(p))
    if how == "sfondo":
        ctx.notes.append("Ritaglio automatico non disponibile: ho stimato lo sfondo dai bordi. "
                         "Se l'oggetto esce strano, usa una foto con lo sfondo uniforme.")
    solid = surface(density_grid(tri, 72 if preview else int(p["quality"])))
    # TripoSR: z in alto. Misure in mm e piedi sul piatto
    lo, hi = solid.bounding_box()[:3], solid.bounding_box()[3:]
    H = float(p["height"])
    frac = float(p["flat"]) / 100.0
    # dopo il taglio sotto il pezzo resta alto esattamente H
    k = H / max(1e-6, (hi[2] - lo[2]) * (1 - frac))
    solid = solid.translate((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])).scale((k, k, k))
    cut = (hi[2] - lo[2]) * k * frac
    if cut > 0:
        # taglio piano sotto: appoggia bene e non serve la colla
        solid = solid.trim_by_plane((0, 0, 1), cut).translate((0, 0, -cut))
    if p["base"] == "basetta":
        b = solid.bounding_box()
        rad = max(b[3] - b[0], b[4] - b[1]) / 2 + 3
        disc = m3.Manifold.cylinder(2.0, rad, rad, 96)
        solid = solid.translate((0, 0, 2.0 - 0.3)) + disc
    if solid.is_empty():
        raise ValueError("Dopo il taglio sotto non resta niente: riduci «Taglio piano sotto».")
    v, f = _mesh(solid)
    ctx.notes.append("SPERIMENTALE: il retro dell'oggetto lo immagina il modello. Va bene per "
                     "soprammobili e figurine, non per pezzi con misure precise.")
    ctx.notes.append("Si stampa con i supporti attivi (li accendo io) e strati da 0,12-0,16 mm.")
    return _model([Part("Oggetto", 0, (v, f))], colors, ["Oggetto"], ctx.notes,
                  image_png=shown_png, process_set={"enable_support": "1"})


DESC = ("SPERIMENTALE e facoltativo: da una foto di un oggetto, un modello 3D intero da stampare "
        "(il retro lo immagina il modello). Serve scaricare una volta 434 MB; gira sul tuo PC.")

S.KINDS["oggetto3d"] = {
    "label": "Oggetto 3D da foto (sperimentale)", "group": "Dalle foto", "desc": DESC,
    "colors": [("Oggetto", "#d9d4cc")],
    "model": MODEL,
    "fields": [
        _f("image", "Foto dell'oggetto (intero, sfondo semplice)", "image", "", required=True),
        _f("height", "Altezza (mm)", "number", 60, min=20, max=200, step=5),
        _choice("base", "Sotto", "piatto", [("piatto", "Solo il taglio piano"),
                                            ("basetta", "Con una basetta tonda")]),
        _f("flat", "Taglio piano sotto (% dell'altezza)", "number", 3, min=0, max=20, step=1,
           advanced=True),
        _choice("quality", "Dettaglio", "128", [("96", "Normale"), ("128", "Alto"), ("160", "Massimo (lento)")],
                advanced=True),
    ],
}
S.BUILDERS["oggetto3d"] = build_oggetto
