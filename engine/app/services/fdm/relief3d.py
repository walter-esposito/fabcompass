"""Rilievo da foto per la stampa 3D (2026-11-23): un quadretto in
bassorilievo, sdraiato sul piatto. Le altezze vengono da
services/depth.py (profondità stimata dal modello, o luminosità)."""

from __future__ import annotations

import math
from typing import List

import numpy as np
from PIL import Image

from .. import depth
from . import cutout
from . import signs3d as S
from .photo3d import sheet_mesh
from .signs3d import Part, _Ctx, _choice, _f

SOURCE = _choice("source", "Come nasce il rilievo", "profondita",
                 [("profondita", "Forme vere in 3D (consigliato)"),
                  ("luce", "Chiaro in alto, scuro in basso")])
SUBJECT = _choice("subject", "Cosa va in rilievo", "tutto",
                  [("tutto", "Tutta la foto"), ("soggetto", "Solo il soggetto, sfondo piatto")])
DETAIL = _f("detail", "Dettagli fini della foto (0 = solo le forme)", "number", 0.3,
            min=0, max=1, step=0.1, advanced=True, show_if={"source": ["profondita"]})
SMOOTH = _f("smooth", "Ammorbidisci", "number", 1.0, min=0, max=4, step=0.5, advanced=True)

DESC = ("Una foto diventa un quadretto in rilievo da stampare: il modello capisce cosa è vicino e cosa "
        "è lontano (il naso sporge, lo sfondo resta giù). Anche a 2-4 colori presi dalla foto. Gira "
        "sul tuo PC: la prima volta scarica 27 MB.")


def build_rilievo(p: dict, colors: List[str], preview: bool) -> S.Model:
    from .ideas3d import _img, _model
    ctx = _Ctx(0)
    photo = cutout.load_image(_img(p)).convert("RGB")
    W = float(p["width"])
    H = W * photo.height / photo.width
    if max(W, H) > S.MAX_SIDE:
        raise ValueError(f"Il quadretto verrebbe {W:.0f} x {H:.0f} mm: scegli una larghezza minore.")
    base, relief = float(p["base"]), float(p["relief"])
    frame = 4.0 if p["frame"] == "si" else 0.0
    pts = 25_000 if preview else 250_000
    cell = max(0.15, math.sqrt(W * H / pts))
    nx, ny = max(2, int(round(W / cell)) + 1), max(2, int(round(H / cell)) + 1)
    fr = int(round(frame / cell))
    iw, ih = nx - 2 * fr, ny - 2 * fr
    if iw < 10 or ih < 10:
        raise ValueError("Quadretto troppo piccolo per la cornice: aumenta la larghezza.")
    hgt, how, notes = depth.heights(photo, iw, ih, source=p["source"],
                                    subject=p["subject"] == "soggetto",
                                    detail=float(p["detail"]), smooth=float(p["smooth"]))
    ctx.notes += notes
    full = np.ones((ny, nx), np.float32)        # la cornice sta in alto
    full[fr:fr + ih, fr:fr + iw] = hgt
    T = base + relief * full
    mesh = sheet_mesh(T, cell, lambda u, v, d: np.stack([u, v, d], -1))
    ncol = 1 if p.get("_one_color") else int(p.get("ncolors", "1"))
    parts = [Part("Rilievo", 0, mesh)]
    cols, auto = list(colors), False
    if ncol > 1:
        parts, cols, auto = _color_parts(photo, mesh, T.shape, cell, fr, base, ncol, p, colors, ctx)
    if how == "profondita":
        ctx.notes.append("Profondità stimata dal modello sul tuo PC: ritratti, animali e oggetti con "
                         "uno sfondo semplice vengono meglio.")
    ctx.notes.append("Stampalo sdraiato, ugello 0,4 e strati da 0,12 mm per vedere i dettagli; "
                     "un filamento chiaro (bianco, avorio, grigio) fa vedere meglio le ombre.")
    if relief > 0.12 * min(W, H):
        ctx.notes.append("Rilievo molto alto per questa misura: le pendenze ripide escono a gradini.")
    if ncol > 1:
        ctx.notes.append("A colori: ogni zona colorata della foto è un pezzo che parte poco sotto la "
                         "superficie del fondo; righe sottili ingrossate a 0,7 mm per poterle stampare.")
    model = _model(parts, cols, [l for l, _c in COLORS], ctx.notes,
                   image_png=depth.shaded_png(full, relief, cell), auto_colors=auto)
    return model


COLORS = [("Colore 1", "#e8e2d6"), ("Colore 2", "#222222"), ("Colore 3", "#c69c84"),
          ("Colore 4", "#2f5d8a")]
COLOR_SIDE = 1024        # lato lungo della foto su cui si dividono i colori
COLOR_DEPTH = 0.6        # i colori scendono fin qui sotto la superficie del fondo (mm)


class _Grid:
    """Tela per signs3d.extrude con le stesse coordinate di sheet_mesh:
    colonna c -> x = c * cell, riga r -> y = (ny - 1 - r) * cell."""

    def __init__(self, cell: float, ny: int):
        self.cell, self.w, self.h = cell, 0.0, 2.0 * (ny - 1) * cell


def _color_parts(photo, mesh, shape, cell, fr, base, ncol, p, colors, ctx):
    """Il rilievo diviso in zone di colore prese dalla foto (2026-11-24).
    I colori si dividono sulla FOTO come in "Oggetto 3D da foto" (tavolozza
    di colori distinti, filtro moda, righe sottili ingrossate, macchioline
    tolte), poi ogni zona diventa una colonna che taglia il rilievo: dal
    fondo (COLOR_DEPTH sotto la sua superficie, così si vede anche dove il
    rilievo è a zero) fino in cima. Il colore più esteso prende il resto."""
    import manifold3d as m3
    from PIL import ImageFilter
    from . import photo_object as PO
    ny, nx = shape
    im = photo
    if max(im.size) > COLOR_SIDE:
        s = COLOR_SIDE / max(im.size)
        im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
    a = np.asarray(im, np.float32)
    px = a.reshape(-1, 3)
    if len(px) > 200000:
        px = px[np.random.default_rng(3).choice(len(px), 200000, replace=False)]
    auto = p.get("palette", "foto") == "foto"
    pal = PO.distinct_palette(px, ncol) if auto else cutout.parse_hex(colors[:ncol]).astype(np.float32)
    lab = PO.nearest(a.reshape(-1, 3), pal).reshape(a.shape[:2]).astype(np.uint8)
    lab = np.asarray(Image.fromarray(lab, "L").filter(ImageFilter.ModeFilter(3))).astype(np.int16)
    raw = lab.copy()
    mm_px = (cell * (shape[1] - 1 - 2 * fr)) / im.width
    lab = PO._clean_features(lab, np.ones(lab.shape, bool), mm_px, PO.LINE_MM, pal)
    cols = list(colors)
    if auto:
        lum = a @ np.array([0.299, 0.587, 0.114], np.float32)
        show = pal.copy()
        for j in range(len(pal)):
            sel = raw == j
            if sel.sum() >= 20:
                show[j] = a[sel & (lum >= np.median(lum[sel]))].mean(0)
        cols = cutout.hex_colors(PO.snap_filaments(show)) + list(colors[ncol:])
    # etichetta di ogni quadretto della griglia (fra 4 nodi): il centro
    # cade nella foto (la cornice resta del colore principale)
    iw, ih = nx - 2 * fr, ny - 2 * fr
    cx = (np.arange(nx - 1) + 0.5 - fr) / max(1, iw - 1)
    cy = (np.arange(ny - 1) + 0.5 - fr) / max(1, ih - 1)
    inside = ((cy >= 0) & (cy <= 1))[:, None] & ((cx >= 0) & (cx <= 1))[None, :]
    pxi = np.clip((cx * lab.shape[1]).astype(int), 0, lab.shape[1] - 1)
    pyi = np.clip((cy * lab.shape[0]).astype(int), 0, lab.shape[0] - 1)
    cells = lab[pyi][:, pxi]
    counts = np.bincount(cells[inside & (cells >= 0)].ravel(), minlength=ncol)[:ncol]
    main = int(np.argmax(counts))
    cells = np.where(inside & (cells >= 0), cells, main)
    v, f = mesh
    solid = m3.Manifold(m3.Mesh(vert_properties=np.asarray(v, np.float32),
                                tri_verts=np.asarray(f, np.uint32)))
    if solid.status() != m3.Error.NoError or solid.is_empty():
        ctx.notes.append("Non sono riuscito a dividere i colori: rilievo a un colore.")
        return [Part("Rilievo", 0, mesh)], cols, auto
    z0 = base - min(COLOR_DEPTH, base / 2)
    z1 = float(np.asarray(v)[:, 2].max()) + 1.0
    g = _Grid(cell, ny)
    pieces, taken = [], None
    for j in sorted(range(ncol), key=lambda j: -counts[j]):
        if j == main or not (cells == j).any():
            continue
        cv, cf = S.extrude(cells == j, z0, z1, g)
        col = m3.Manifold(m3.Mesh(vert_properties=np.asarray(cv, np.float32),
                                  tri_verts=np.asarray(cf, np.uint32)))
        reg = solid ^ col
        if taken is not None:
            reg = reg - taken
        keep = [q for q in reg.decompose() if q.volume() >= PO.MIN_PIECE_MM3]
        if not keep:
            continue
        reg = m3.Manifold.batch_boolean(keep, m3.OpType.Add) if len(keep) > 1 else keep[0]
        pieces.append((j, reg))
        taken = reg if taken is None else taken + reg
    rest = solid - taken if taken is not None else solid
    out = [Part(f"Colore {main + 1}", main, PO._mesh(rest))]
    out += [Part(f"Colore {j + 1}", j, PO._mesh(m)) for j, m in pieces if not m.is_empty()]
    if len(out) < ncol:
        ctx.notes.append("Alcuni colori della foto coprivano zone troppo piccole per stamparle: "
                         "le ho lasciate del colore principale.")
    return out, cols, auto


S.KINDS["rilievo"] = {
    "label": "Rilievo da foto", "group": "Dalle foto", "desc": DESC,
    "colors": COLORS,
    "colors_field": "ncolors",
    "fields": [
        _f("image", "Foto (volti, animali, oggetti)", "image", "", required=True),
        SOURCE,
        SUBJECT,
        _choice("ncolors", "Colori", "1",
                [("1", "Uno: il disegno lo fanno le ombre"), ("2", "2"), ("3", "3"), ("4", "4")]),
        _choice("palette", "Quali colori", "foto",
                [("foto", "Presi dalla foto (consigliato)"), ("miei", "Scelti da me")],
                show_if={"ncolors": ["2", "3", "4"]}),
        _f("width", "Larghezza (mm)", "number", 100, min=30, max=250, step=5),
        _f("relief", "Altezza del rilievo (mm)", "number", 4, min=1, max=15, step=0.5),
        _f("base", "Spessore del fondo (mm)", "number", 2, min=1, max=8, step=0.5),
        _choice("frame", "Cornice", "no", [("no", "No"), ("si", "Sì")]),
        DETAIL,
        SMOOTH,
    ],
}
S.BUILDERS["rilievo"] = build_rilievo
