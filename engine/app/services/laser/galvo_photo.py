"""Foto incisa con un laser galvo a fibra (MOPA o fibra normale), 2026-12-16.

Richiesta dell'utente: nella fotoincisione non c'era il ComMarker B4 30 W
MOPA. I galvo non leggono il G-code, quindi la foto diventa righe marcate
come per i colori sul metallo (metal_color.hatch) e va al laser con
l'invio diretto della scheda JCZ (galvo/session.run_hatch_job), dopo la
verifica della lente e le conferme.

Come i programmi dei galvo (EZCAD, LightBurn): la foto si riduce a puntini
(Floyd-Steinberg o retino) con un pixel per riga, e ogni riga di pixel
accesi diventa un tratto marcato. Valori dei materiali: PUNTI DI PARTENZA
da forum e manuali per sorgenti da 20-30 W con lente 110, mai provati su un
B4 vero: la prima volta si incide una foto piccola su un ritaglio.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from ..fdm.signs3d import Canvas
from . import metal_color as MC
from . import raster as R

# righe per mm: «fine» per foto piccole e ritratti, «veloce» per le grandi
DETAILS = {"fine": 0.04, "normale": 0.05, "veloce": 0.08}
DITHERS = ("puntini", "retino", "soglia")

# invert: il segno del laser e' CHIARO sul materiale (anodizzato, ardesia):
# si incide dove la foto e' chiara, cosi' la foto non esce in negativo
MATERIALS: Dict[str, Dict[str, Any]] = {
    "inox": {
        "label": "Acciaio inox (foto scura)",
        "bg": "#B9BCC0", "ink": "#2A2C30", "invert": False,
        "mopa": {"power": 45, "speed": 600, "freq": 350, "pulse": 10},
        "fiber": {"power": 60, "speed": 500, "freq": 40},
    },
    "anodizzato": {
        "label": "Alluminio anodizzato nero o colorato (foto chiara)",
        "bg": "#1E1F22", "ink": "#E4E6E8", "invert": True,
        "mopa": {"power": 25, "speed": 1500, "freq": 200, "pulse": 8},
        "fiber": {"power": 35, "speed": 1500, "freq": 50},
    },
    "ardesia": {
        "label": "Ardesia (foto chiara)",
        "bg": "#2E3236", "ink": "#C9CDD1", "invert": True,
        "mopa": {"power": 40, "speed": 800, "freq": 60, "pulse": 200},
        "fiber": {"power": 50, "speed": 800, "freq": 30},
    },
    "ottone": {
        "label": "Ottone o rame (foto scura)",
        "bg": "#C8A24A", "ink": "#5A4418", "invert": False,
        "mopa": {"power": 60, "speed": 500, "freq": 60, "pulse": 200},
        "fiber": {"power": 80, "speed": 400, "freq": 30},
    },
}

JUMP_MM_S = 3000.0          # come mark_hatch
DELAYS_S = 300e-6           # accensione + spegnimento + angolo, per tratto


def source_of(machine: dict) -> Optional[str]:
    """"mopa" | "fiber" | None (il laser non va bene per queste foto)."""
    src = str((machine.get("laser") or {}).get("source") or "").lower()
    if src == "mopa":
        return "mopa"
    if src in ("fiber", "fibra"):
        return "fiber"
    return None


def materials(source: str) -> List[Dict[str, Any]]:
    return [{"id": k, "label": v["label"], "invert": v["invert"], **v[source]} for k, v in MATERIALS.items()]


def _params(material: str, source: str, interval: float, over: Optional[Dict[str, Any]]) -> Dict[str, float]:
    if material not in MATERIALS:
        raise ValueError("Materiale sconosciuto.")
    p: Dict[str, Any] = {"pulse": 0, **MATERIALS[material][source], "interval": interval, "passes": 1}
    for k, v in (over or {}).items():
        if k in ("power", "speed", "freq", "pulse", "passes") and v not in (None, ""):
            p[k] = v
    out = {"power": MC._num(p["power"], "power"), "speed": MC._num(p["speed"], "speed"),
           "freq": MC._num(p["freq"], "freq"), "pulse": 0.0, "interval": MC._num(interval, "interval"),
           "passes": int(MC._num(p["passes"], "passes"))}
    if source == "mopa":
        out["pulse"] = MC._num(p["pulse"], "pulse")
    return out


def photo_layers(data: bytes, width: float, material: str, source: str, dither: str = "puntini",
                 detail: str = "normale", brightness: float = 0.0, contrast: float = 10.0,
                 negative: bool = False, background: str = "tieni",
                 over: Optional[Dict[str, Any]] = None) -> Tuple[Canvas, list, np.ndarray, List[str]]:
    """(tela, [livello], anteprima RGB, note). Un solo livello: i puntini."""
    from ..fdm import cutout

    if source not in ("mopa", "fiber"):
        raise ValueError("La foto con l'invio diretto si fa con i laser galvo a fibra (MOPA o fibra normale).")
    if dither not in DITHERS:
        raise ValueError("Come rendere i grigi: puntini, retino o bianco e nero.")
    if detail not in DETAILS:
        raise ValueError("Dettaglio: fine, normale o veloce.")
    if not 5 <= width <= 300:
        raise ValueError("Larghezza: da 5 a 300 mm.")
    notes: List[str] = []
    im = cutout.load_image(data)
    mask = None
    if background == "ritaglia":
        m, rgb, how = cutout.subject_mask(data, "auto")
        m, rgb = cutout.crop_to(m, rgb)
        im, mask = rgb, m
        if how == "sfondo":
            notes.append("Ritaglio automatico non disponibile: ho stimato lo sfondo dai bordi.")
    step = DETAILS[detail]
    H = width * im.height / im.width
    if H > 300:
        raise ValueError("La foto verrebbe più alta di 300 mm: riduci la larghezza.")
    nx, ny = max(1, int(round(width / step))), max(1, int(round(H / step)))
    mat = MATERIALS.get(material)
    if mat is None:
        raise ValueError("Materiale sconosciuto.")
    burn = R.prepare_gray(im, nx, ny, brightness, contrast, invert=bool(negative) != mat["invert"], mask=mask)
    on = R.dither(burn, dither) > 0.5
    cv = Canvas(width, H, step, margin=0.0)
    full = np.zeros((cv.ny, cv.nx), bool)
    full[:ny, :nx] = on[:cv.ny, :cv.nx]
    if not full.any():
        raise ValueError("La foto è tutta chiara: non resta niente da incidere (prova più contrasto).")
    p = _params(material, source, step, over)
    preview = np.where(full[..., None], np.array(MC._hex_rgb(mat["ink"]), np.uint8),
                       np.array(MC._hex_rgb(mat["bg"]), np.uint8)).astype(np.uint8)
    if mat["invert"]:
        notes.append("Su questo materiale il laser fa un segno chiaro: incido le parti chiare della foto, "
                     "così non esce in negativo.")
    return cv, [("foto", mat["ink"], p, full)], preview, notes


def seconds(cv: Canvas, layers: list) -> float:
    """Stima: tratti marcati + salti fra i tratti + ritardi di ogni tratto."""
    t = 0.0
    for _n, _c, p, m in layers:
        segs = MC.hatch(m, cv.cell, p["interval"], -cv.w / 2, cv.h / 2)
        mark = sum(abs(x1 - x0) for x0, _y, x1, _y2 in segs)
        rows = len({round(s[1], 4) for s in segs})
        t += (mark / p["speed"] + (rows * cv.w * 0.5) / JUMP_MM_S + len(segs) * DELAYS_S) * p["passes"]
    return t


def preview_png(rgb: np.ndarray) -> str:
    """Anteprima un po' rimpicciolita ma con i puntini che si vedono."""
    im = Image.fromarray(rgb)
    if max(im.size) > 900:
        k = 900 / max(im.size)
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.BOX)
    return MC.png_b64(np.asarray(im))
