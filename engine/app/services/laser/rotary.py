"""Rullo rotativo per il laser (2026-11-21): bicchieri, bottiglie, thermos.

Il motore della Y fa girare l'oggetto invece di muovere la testa. Il
disegno (in mm sulla superficie dell'oggetto) si adatta cosi':

  Y_macchina = Y_disegno x mm_per_giro / (pi x diametro)

- rullo (l'oggetto appoggia su due rulli): conta il diametro dei RULLI;
  la superficie dell'oggetto si muove come quella dei rulli, qualsiasi
  sia il diametro dell'oggetto;
- mandrino (l'oggetto e' stretto e gira sul suo asse): conta il diametro
  dell'OGGETTO nel punto da incidere.

mm_per_giro = di quanto si sposta la Y (nelle unita' della macchina) per
un giro completo del rullo/mandrino: si misura con la "prova di un giro".
Gli archi vengono spezzati in segmenti (la scala diversa su Y li
deformerebbe). Codice originale (idea: LaserGRBL/LightBurn, solo idea).
"""

from __future__ import annotations

import math
import re
from typing import Dict, List, Tuple

_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")


class RotaryError(ValueError):
    pass


def scale_for(mode: str, mm_per_rotation: float, diameter: float) -> float:
    if mode not in ("rullo", "mandrino"):
        raise RotaryError("tipo di rotativo: rullo o mandrino")
    if not 1 <= mm_per_rotation <= 2000:
        raise RotaryError("mm per giro fuori misura (1..2000)")
    if not 2 <= diameter <= 400:
        raise RotaryError("diametro fuori misura (2..400 mm)")
    return mm_per_rotation / (math.pi * diameter)


def _fmt(v: float) -> str:
    return f"{v:.4f}".rstrip("0").rstrip(".") or "0"


def apply(gcode: str, k: float) -> Tuple[str, Dict[str, float]]:
    """Scala le Y (assolute o relative) e spezza gli archi."""
    from ..cnc.autolevel import _arc_points

    out: List[str] = ["; FabCompass: lavoro per il rullo rotativo (Y = giro dell'oggetto)"]
    x = y = 0.0
    absolute = True
    motion = "G0"
    ys: List[float] = []
    for raw in gcode.splitlines():
        code = raw.split(";")[0].strip()
        up = code.upper()
        words = _WORD.findall(up)
        for kk, v in words:
            if kk == "G":
                g = float(v)
                if g in (0, 1, 2, 3):
                    motion = f"G{int(g)}"
                elif g == 90:
                    absolute = True
                elif g == 91:
                    absolute = False
        w = {kk: float(v) for kk, v in words if kk in "XYIJ"}
        if not ("X" in w or "Y" in w):
            out.append(raw)
            continue
        if motion in ("G2", "G3") and ("I" in w or "J" in w) and absolute:
            nx, ny = w.get("X", x), w.get("Y", y)
            rest = " ".join(f"{kk}{v}" for kk, v in _WORD.findall(up) if kk in "SF")
            for i, (px, py) in enumerate(_arc_points(x, y, nx, ny, w.get("I", 0.0), w.get("J", 0.0), motion == "G2")):
                out.append(f"G1 X{_fmt(px)} Y{_fmt(py * k)}" + (f" {rest}" if rest and i == 0 else ""))
                ys.append(py)
            x, y = nx, ny
            continue
        if "Y" in w:
            new_y = w["Y"] * k
            raw_code = re.sub(r"Y[-+]?\d*\.?\d+", "Y" + _fmt(new_y), code, flags=re.I)
            comment = (" ;" + raw.split(";", 1)[1]) if ";" in raw else ""
            out.append(raw_code + comment)
        else:
            out.append(raw)
        if absolute:
            x, y = w.get("X", x), w.get("Y", y)
        else:
            x, y = x + w.get("X", 0.0), y + w.get("Y", 0.0)
        ys.append(y)
    span = (max(ys) - min(ys)) if ys else 0.0
    return "\n".join(out) + "\n", {"design_height": round(span, 2)}


def turn_test(mm_per_rotation: float, feed: float = 1500.0) -> str:
    """Un giro completo, laser spento: segna l'oggetto con un pennarello e
    controlla che il segno torni allo stesso punto."""
    return "\n".join([
        "; FabCompass: prova di un giro del rotativo (laser spento)",
        "G21", "G91",
        f"G1 Y{_fmt(mm_per_rotation)} F{feed:.0f} S0",
        "G90", "M5", "",
    ])


def offset(gcode: str, dx: float, dy: float) -> str:
    """Sposta il lavoro di (dx, dy) mm: solo le X/Y assolute (G90)."""
    out: List[str] = [f"; FabCompass: lavoro spostato di X{dx:+.2f} Y{dy:+.2f} mm"]
    absolute = True
    for raw in gcode.splitlines():
        code = raw.split(";")[0]
        up = code.upper()
        for kk, v in _WORD.findall(up):
            if kk == "G":
                g = float(v)
                if g == 90:
                    absolute = True
                elif g == 91:
                    absolute = False
        if absolute and re.match(r"\s*G0?[0-3](\D|$)", up) and ("X" in up or "Y" in up) and "G53" not in up:
            def sh(m):
                ax, val = m.group(1).upper(), float(m.group(2))
                return ax + _fmt(val + (dx if ax == "X" else dy))
            code = re.sub(r"([XYxy])([-+]?\d*\.?\d+)", sh, code)
            comment = (" ;" + raw.split(";", 1)[1]) if ";" in raw else ""
            out.append(code.rstrip() + comment)
        else:
            out.append(raw)
    return chr(10).join(out) + chr(10)
