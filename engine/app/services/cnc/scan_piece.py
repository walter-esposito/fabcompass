"""«Oggetto copiato» con la CNC (2026-12-26): un lato in rilievo, oppure
l'oggetto intero in due metà da incollare schiena contro schiena.

Una fresa che scende dall'alto non arriva sotto le sporgenze: quelle parti
restano piene. Le due metà si dividono a metà profondità.
"""

from __future__ import annotations

from typing import List

import numpy as np
from scipy import ndimage as ndi

from ..fdm.signs3d import _choice, _f
from ..scan3d import shape as SP
from . import cam as C

FINISH = {"fine": 0.3, "normale": 0.5, "veloce": 0.9}
WEB = 1.2              # velo lasciato nel solco: lo taglia il ritaglio, con i ponticelli
MIN_PART = 25.0        # mm²: sotto, il pezzetto staccato si perde


def _on_canvas(q: np.ndarray, f: np.ndarray, cv) -> np.ndarray:
    """Altezze dell'oggetto sulla tela (-inf fuori): calcolate su una griglia
    adatta alla copia (~1/600 del pezzo) e poi infittite."""
    cell = max(cv.cell, float(np.ptp(q[:, :2], axis=0).max()) / 600)
    hgt, x0, y1 = SP.heights(q, f, cell)
    inside = np.isfinite(hgt)
    near = ndi.distance_transform_edt(~inside, return_distances=False, return_indices=True)
    full = hgt[tuple(near)]
    # centro di ogni pixel della tela, in celle della mappa
    r = (y1 - (cv.h / 2 - (np.arange(cv.ny) + 0.5) * cv.cell)) / cell - 0.5
    c = ((np.arange(cv.nx) + 0.5) * cv.cell - cv.w / 2 - x0) / cell - 0.5
    at = np.meshgrid(r, c, indexing="ij")
    z = ndi.map_coordinates(full, at, order=1, mode="nearest").astype(np.float32)
    z[ndi.map_coordinates(inside.astype(np.float32), at, order=1, mode="constant") < 0.5] = -np.inf
    return z


def _scale(want: float, real_h: float, limits: List[tuple], notes: List[str]) -> float:
    """Scala del pezzo: quella chiesta, o la più grande che ci sta (<= 1)."""
    top, why = min(limits)
    if want > 0:
        s = want / real_h
        if s > top + 1e-6:
            raise ValueError(f"Così grande non ci sta: {why}. Altezza massima {real_h * top:.0f} mm "
                             "(scrivi 0 e la scelgo io).")
        return s
    if top < 1:
        notes.append(f"Rimpicciolito al {100 * top:.0f}% dell'originale (alto {real_h * top:.0f} mm invece di "
                     f"{real_h:.0f}): {why}.")
        return top
    return 1.0


def build(p: dict, ctx) -> list:
    from .ideas import Design, Op, _cut
    v, f, name = SP.load(p["scan"])
    th, whole = float(p["thickness"]), p["mode"] == "intero"
    real_h = float(np.ptp(v[:, 2]))
    a = np.radians(float(p["turn"]))
    v = v @ np.array([[np.cos(a), np.sin(a), 0], [-np.sin(a), np.cos(a), 0], [0, 0, 1]])
    q = SP.turn(v, p["side"])
    q -= (q.max(0) + q.min(0)) / 2
    w, h, d = (float(x) for x in np.ptp(q, axis=0))
    bed = ctx.machine.get("bed") or {}
    margin = 0.0 if whole else 8.0
    room = 2 * (ctx.tool_d + 0.5 + margin) + 7
    if p["border"] == "ovale" and not whole:
        room += 0.45 * max(w, h)
    limits = [((float(bed.get(k) or 1e4) - room) / size, "l'area di lavoro della macchina è più piccola")
              for k, size in (("x", w), ("y", h))]
    if min(limits)[0] <= 0.02:
        raise ValueError("L'area di lavoro di questa macchina è troppo piccola.")
    if whole:
        limits.append((th / (d / 2), f"ogni metà è spessa metà oggetto e la tavola è da {th:g} mm"))
    D = th if whole else float(p["depth"])
    if not whole and D > th - 1:
        raise ValueError(f"Rilievo di {D:g} mm su un materiale da {th:g} mm: lascia almeno 1 mm di fondo.")
    s = _scale(float(p["height"]), real_h, limits, ctx.notes)
    w, h, d = w * s, h * s, d * s
    finish = FINISH[p["detail"]]

    out, lost = [], 0
    for i, side in enumerate([p["side"], SP.OPPOSITE[p["side"]]] if whole else [p["side"]]):
        q = SP.turn(v, side) * s
        q -= (q.max(0) + q.min(0)) / 2
        grow = 2 * margin + (0 if whole or p["border"] != "ovale" else 0.45 * max(w, h))
        cv = ctx.canvas(w + grow + 4, h + grow + 4)
        z = _on_canvas(q, f, cv)
        # solo la metà verso chi guarda; sotto 0,3 mm il bordo si sbriciola
        sil = ndi.binary_opening(z > 0.3 if whole else np.isfinite(z), iterations=2)
        lab, n = ndi.label(sil)
        if n > 1:
            area = np.bincount(lab.ravel())[1:] * cv.cell ** 2
            keep = np.flatnonzero(area >= MIN_PART) + 1
            lost += n - len(keep)
            sil = np.isin(lab, keep)
        if not sil.any():
            raise ValueError("Da questo lato non resta niente da scolpire: scegline un altro.")
        z = np.where(sil, np.maximum(z, 0), 0.0)
        if whole:
            band = C.grow(sil, 2 * ctx.tool_d, cv.cell)
            dep = np.where(sil, th - z, np.where(band, th - WEB, 0.0))
            ops = [Op("relief", "flat", mask=band, height=dep.astype(np.float32), depth=D, finish=finish,
                      label="forma dell'oggetto"), _cut(sil, th, label="ritaglio della metà")]
            out.append(Design(cv, th, ops, part=sil,
                              title="1 · prima metà" if i == 0 else "2 · seconda metà"))
            continue
        # rilievo: la profondità si schiaccia; un gradino stacca il bordo dallo sfondo
        dep = np.where(sil, (1 - z / z.max()) * D * 0.8, D)
        if p["border"] == "ovale":
            yy, xx = np.nonzero(sil)
            X, Y = (xx + 0.5) * cv.cell - cv.w / 2, cv.h / 2 - (yy + 0.5) * cv.cell
            k = float(np.sqrt(((X / (w / 2)) ** 2 + (Y / (h / 2)) ** 2).max()))
            rx, ry = w / 2 * k + 3, h / 2 * k + 3
            region, frame = cv.ellipse(0, 0, rx, ry), cv.ellipse(0, 0, rx + 4, ry + 4)
        else:
            a, b = w / 2 + 4, h / 2 + 4
            region, frame = cv.rect(-a, -b, a, b, 0), cv.rect(-a - 4, -b - 4, a + 4, b + 4, 3)
        ops = [Op("relief", "flat", mask=region, height=np.where(region, dep, 0).astype(np.float32), depth=D,
                  finish=finish, label="rilievo dell'oggetto")]
        if p["border"] != "no":
            ops.append(_cut(frame, th, label="ritaglio del quadro"))
        out.append(Design(cv, th, ops, part=frame if p["border"] != "no" else region))

    if lost:
        ctx.notes.append("Qualche pezzetto staccato era troppo piccolo: l'ho tolto.")
    if whole:
        ctx.notes += [
            f"Copia di «{name}»: {w:.0f} × {h:.0f} × {d:.0f} mm. Due lavori, uno per metà: alla fine incollale "
            "schiena contro schiena, con i bordi allineati, e carteggia la giunta.",
            "La fresa scende solo dall'alto: sotto le sporgenze il legno resta pieno.",
        ]
    else:
        ctx.notes.append(f"Copia di «{name}» in rilievo: {w:.0f} × {h:.0f} mm, profonda {D:g} mm (schiacciata).")
    if D > 3 * ctx.tool_d:
        ctx.notes.append(f"Si scende fino a {D:g} mm: la fresa deve sporgere dalla pinza almeno {D + 3:g} mm e "
                         "avere il tagliente lungo quasi altrettanto. Se è più corta, usa una tavola più sottile "
                         "(l'oggetto si rimpicciolisce da solo) o scegli il rilievo.")
    ctx.notes.append("La fresa piatta lascia piccoli gradini: alla fine carta vetro fine.")
    return out


KIND = {
    "label": "Oggetto copiato", "group": "Foto",
    "desc": "L'oggetto ripreso con «Copia un oggetto», scolpito nel legno: un lato in rilievo oppure "
            "intero, in due metà da incollare.",
    "fields": [
        _f("scan", "Oggetto", "scan", "", required=True),
        _choice("mode", "Come lo vuoi", "rilievo", [("rilievo", "Rilievo (più facile)"),
                                                    ("intero", "Intero, in due metà")]),
        _choice("side", "Lato da scolpire", "davanti",
                [("davanti", "Davanti"), ("destra", "Destra"), ("dietro", "Dietro"), ("sinistra", "Sinistra"),
                 ("alto", "Dall'alto")]),
        _f("turn", "Giralo ancora un po' (gradi)", "number", 0, min=-90, max=90, step=5),
        _f("depth", "Profondità del rilievo (mm)", "number", 6, min=1, max=30, step=0.5,
           show_if={"mode": ["rilievo"]}),
        _f("thickness", "Spessore del materiale (mm)", "number", 20, min=3, max=60, step=0.5),
        _choice("border", "Ritaglia il quadro", "rettangolo", [("rettangolo", "Rettangolo"), ("ovale", "Ovale"),
                                                              ("no", "No")], show_if={"mode": ["rilievo"]}),
        _choice("detail", "Finitura", "normale", [("fine", "Fine (lenta)"), ("normale", "Normale"),
                                                  ("veloce", "Veloce (righe visibili)")]),
        _f("height", "Altezza dell'oggetto (mm, 0 = come l'originale)", "number", 0, min=0, max=600, step=1,
           advanced=True),
    ],
}
