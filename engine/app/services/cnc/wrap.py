"""Quarto asse CNC (2026-11-21): un disegno piatto avvolto su un cilindro.

Il pezzo cilindrico gira sull'asse A (parallelo a X); la fresa resta
sopra l'asse. La Y del disegno diventa una rotazione:

  A (gradi) = Y x 360 / (pi x diametro)

Lo zero Z e' la cima del cilindro, lo zero Y l'asse di rotazione (la Y
resta ferma). Gli archi G2/G3 vengono spezzati (sul cilindro non sono piu'
archi del piano XY). Serve un controller con il quarto asse (grblHAL,
FluidNC, Mach3...): il Grbl standard ha 3 assi. Codice originale.
"""

from __future__ import annotations

import math
import re
from typing import Dict, List, Tuple

_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")


class WrapError(ValueError):
    pass


def _fmt(v: float) -> str:
    return f"{v:.4f}".rstrip("0").rstrip(".") or "0"


def wrap(gcode: str, diameter: float) -> Tuple[str, Dict[str, float]]:
    from .autolevel import _arc_points

    if not 3 <= diameter <= 300:
        raise WrapError("diametro fuori misura (3..300 mm)")
    k = 360.0 / (math.pi * diameter)
    out: List[str] = ["; FabCompass: lavoro per il quarto asse (Y del disegno -> A in gradi)",
                      "G0 Y0 ; la fresa resta sopra l'asse di rotazione"]
    x = y = 0.0
    motion = "G0"
    ys: List[float] = []
    for raw in gcode.splitlines():
        code = raw.split(";")[0].split("(")[0].strip()
        up = code.upper()
        words = _WORD.findall(up)
        for kk, v in words:
            if kk == "G":
                g = float(v)
                if g in (0, 1, 2, 3):
                    motion = f"G{int(g)}"
                elif g == 91:
                    raise WrapError("Il lavoro usa coordinate relative (G91): non posso avvolgerlo.")
        w = {kk: float(v) for kk, v in words if kk in "XYZIJFS"}
        if not any(a in w for a in "XY"):
            out.append(raw)
            continue
        nx, ny = w.get("X", x), w.get("Y", y)
        rest = " ".join(f"{kk}{_fmt(w[kk])}" for kk in "ZFS" if kk in w)
        if motion in ("G2", "G3") and ("I" in w or "J" in w):
            pts = _arc_points(x, y, nx, ny, w.get("I", 0.0), w.get("J", 0.0), motion == "G2")
            for i, (px, py) in enumerate(pts):
                out.append(f"G1 X{_fmt(px)} A{_fmt(py * k)}" + (f" {rest}" if rest and i == 0 else ""))
                ys.append(py)
        else:
            g = "G0" if motion == "G0" else "G1"
            out.append(f"{g} X{_fmt(nx)} A{_fmt(ny * k)}" + (f" {rest}" if rest else ""))
            ys.append(ny)
        x, y = nx, ny
    span = max(ys) - min(ys) if ys else 0.0
    return "\n".join(out) + "\n", {"design_height": round(span, 2),
                                   "circumference": round(math.pi * diameter, 2),
                                   "degrees": round(span * k, 1)}
