"""Rilievo da foto per la stampa 3D (2026-11-23): un quadretto in
bassorilievo, sdraiato sul piatto. Le altezze vengono da
services/depth.py (profondità stimata dal modello, o luminosità)."""

from __future__ import annotations

import math
from typing import List

import numpy as np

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
        "è lontano (il naso sporge, lo sfondo resta giù). Gira sul tuo PC: la prima volta scarica "
        "27 MB.")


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
    if how == "profondita":
        ctx.notes.append("Profondità stimata dal modello sul tuo PC: ritratti, animali e oggetti con "
                         "uno sfondo semplice vengono meglio.")
    ctx.notes.append("Stampalo sdraiato, ugello 0,4 e strati da 0,12 mm per vedere i dettagli; "
                     "un filamento chiaro (bianco, avorio, grigio) fa vedere meglio le ombre.")
    if relief > 0.12 * min(W, H):
        ctx.notes.append("Rilievo molto alto per questa misura: le pendenze ripide escono a gradini.")
    model = _model([Part("Rilievo", 0, mesh)], colors, ["Rilievo"], ctx.notes,
                   image_png=depth.shaded_png(full, relief, cell))
    return model


S.KINDS["rilievo"] = {
    "label": "Rilievo da foto", "group": "Dalle foto", "desc": DESC,
    "colors": [("Rilievo", "#e8e2d6")],
    "fields": [
        _f("image", "Foto (volti, animali, oggetti)", "image", "", required=True),
        SOURCE,
        SUBJECT,
        _f("width", "Larghezza (mm)", "number", 100, min=30, max=250, step=5),
        _f("relief", "Altezza del rilievo (mm)", "number", 4, min=1, max=15, step=0.5),
        _f("base", "Spessore del fondo (mm)", "number", 2, min=1, max=8, step=0.5),
        _choice("frame", "Cornice", "no", [("no", "No"), ("si", "Sì")]),
        DETAIL,
        SMOOTH,
    ],
}
S.BUILDERS["rilievo"] = build_rilievo
