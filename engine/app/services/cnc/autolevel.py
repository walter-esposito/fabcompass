"""Mappa del piano (autolevel) per PCB e incisioni (2026-11-21).

Sulle basette ramate il rame e' spesso 0,035 mm: un piano storto di pochi
decimi fa saltare le piste o taglia troppo. La sonda (coccodrillo sulla
fresa, piastrina sulla basetta) tocca il pezzo su una griglia di punti; le
altezze misurate correggono la Z di ogni movimento del G-code
(interpolazione bilineare), spezzando i tratti lunghi.

Funziona con Grbl (USB) e Makera (Smoothieware, TCP): G38.2 e la risposta
"[PRB:x,y,z:1]". Codice originale (idea da AutoLevel di bCNC, GPL-2.0:
solo l'idea).
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from ... import config

_PRB = re.compile(r"\[PRB:\s*([-\d.]+),\s*([-\d.]+),\s*([-\d.]+)(?::(\d))?\]")
_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")
SEG_MM = 3.0          # lunghezza massima dei tratti dopo la correzione


class AutolevelError(ValueError):
    pass


# ---------------------------------------------------------------- griglia

def grid_points(width: float, height: float, nx: int, ny: int, margin: float = 2.0
                ) -> Tuple[List[float], List[float]]:
    if not (2 <= nx <= 15 and 2 <= ny <= 15):
        raise AutolevelError("La griglia va da 2×2 a 15×15 punti.")
    if width <= 2 * margin or height <= 2 * margin:
        raise AutolevelError("Area troppo piccola per la mappa.")
    xs = list(np.linspace(margin, width - margin, nx))
    ys = list(np.linspace(margin, height - margin, ny))
    return [round(float(v), 3) for v in xs], [round(float(v), 3) for v in ys]


def probe_lines(x: float, y: float, safe_z: float, depth: float, feed: float) -> List[str]:
    """Comandi per un punto: su, sopra il punto, scendi finche' tocca."""
    return [f"G90 G0 Z{safe_z:.3f}", f"G0 X{x:.3f} Y{y:.3f}", f"G38.2 Z{-abs(depth):.3f} F{feed:.0f}"]


def parse_prb(line: str) -> Optional[Tuple[float, float, float, bool]]:
    m = _PRB.search(line)
    if not m:
        return None
    ok = m.group(4) != "0"
    return float(m.group(1)), float(m.group(2)), float(m.group(3)), ok


def run_probe(send: Callable[[str], List[str]], xs: List[float], ys: List[float],
              safe_z: float = 2.0, depth: float = 3.0, feed: float = 60.0,
              to_work: Optional[Callable[[float, float, float], float]] = None) -> Dict[str, object]:
    """Esegue la griglia con `send(riga) -> righe di risposta` (macchina vera
    o simulata). Le quote [PRB] sono in coordinate macchina: si tiene la
    differenza rispetto al primo punto (lo zero Z del lavoro e' li')."""
    z = np.full((len(ys), len(xs)), np.nan)
    order = []
    for j, y in enumerate(ys):
        cols = range(len(xs)) if j % 2 == 0 else range(len(xs) - 1, -1, -1)   # a serpentina
        order += [(i, j) for i in cols]
    for i, j in order:
        found = None
        for ln in probe_lines(xs[i], ys[j], safe_z, depth, feed):
            for resp in send(ln):
                p = parse_prb(resp)
                if p:
                    found = p
        if not found or not found[3]:
            raise AutolevelError(
                f"La sonda non ha toccato nel punto X{xs[i]:.1f} Y{ys[j]:.1f}: controlla il "
                "coccodrillo sulla fresa e la piastrina sulla basetta, e che la fresa sia "
                f"entro {depth:.1f} mm dalla superficie.")
        z[j, i] = found[2]
    send(f"G90 G0 Z{safe_z:.3f}")
    z = z - z[0, 0]
    return {"xs": xs, "ys": ys, "z": [[round(float(v), 4) for v in row] for row in z]}


# ---------------------------------------------------------------- mappa

class HeightMap:
    def __init__(self, xs: List[float], ys: List[float], z: List[List[float]]):
        self.xs = np.asarray(xs, float)
        self.ys = np.asarray(ys, float)
        self.z = np.asarray(z, float)
        if self.z.shape != (len(self.ys), len(self.xs)):
            raise AutolevelError("mappa non valida")

    def at(self, x: float, y: float) -> float:
        """Interpolazione bilineare (fuori dalla griglia: valore del bordo)."""
        x = min(max(x, self.xs[0]), self.xs[-1])
        y = min(max(y, self.ys[0]), self.ys[-1])
        i = int(min(len(self.xs) - 2, max(0, np.searchsorted(self.xs, x) - 1)))
        j = int(min(len(self.ys) - 2, max(0, np.searchsorted(self.ys, y) - 1)))
        tx = (x - self.xs[i]) / (self.xs[i + 1] - self.xs[i])
        ty = (y - self.ys[j]) / (self.ys[j + 1] - self.ys[j])
        z00, z10 = self.z[j, i], self.z[j, i + 1]
        z01, z11 = self.z[j + 1, i], self.z[j + 1, i + 1]
        return float((1 - ty) * ((1 - tx) * z00 + tx * z10) + ty * ((1 - tx) * z01 + tx * z11))

    def stats(self) -> Dict[str, float]:
        return {"min": round(float(self.z.min()), 3), "max": round(float(self.z.max()), 3),
                "range": round(float(self.z.max() - self.z.min()), 3)}


def _arc_points(x0, y0, x1, y1, i, j, cw: bool) -> List[Tuple[float, float]]:
    cx, cy = x0 + i, y0 + j
    r = math.hypot(x0 - cx, y0 - cy)
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    if cw:
        if a1 >= a0:
            a1 -= 2 * math.pi
    else:
        if a1 <= a0:
            a1 += 2 * math.pi
    n = max(2, int(abs(a1 - a0) * r / 1.0) + 1)
    return [(cx + r * math.cos(a0 + (a1 - a0) * k / n), cy + r * math.sin(a0 + (a1 - a0) * k / n))
            for k in range(1, n + 1)]


def _fmt(v: float) -> str:
    return f"{v:.4f}".rstrip("0").rstrip(".")


def apply(gcode: str, hmap: HeightMap, seg: float = SEG_MM) -> Tuple[str, int]:
    """G-code corretto: ogni G0/G1/G2/G3 in coordinate assolute riceve
    z + altezza(x, y); i tratti lunghi e gli archi vengono spezzati."""
    out: List[str] = ["; FabCompass: G-code corretto con la mappa del piano"]
    x = y = z = 0.0
    absolute = True
    motion = "G0"
    changed = 0
    for raw in gcode.splitlines():
        code = raw.split(";")[0].split("(")[0].strip().upper()
        if not code:
            out.append(raw)
            continue
        words = _WORD.findall(code)
        gs = [f"G{int(float(v))}" if float(v).is_integer() else f"G{v}" for k, v in words if k == "G"]
        if "G91" in gs:
            absolute = False
        if "G90" in gs:
            absolute = True
        if any(g in ("G38.2", "G28", "G30", "G53", "G92", "G10") for g in gs) or \
                any(k == "G" and v in ("38.2", "53") for k, v in words):
            out.append(raw)
            continue
        for g in gs:
            if g in ("G0", "G1", "G2", "G3"):
                motion = g
        w = {k: float(v) for k, v in words if k in "XYZIJF"}
        if not any(k in w for k in "XYZ"):
            out.append(raw)
            continue
        if not absolute:
            raise AutolevelError("Il G-code usa coordinate relative (G91): la mappa vale solo con G90.")
        nx, ny, nz = w.get("X", x), w.get("Y", y), w.get("Z", z)
        f = f" F{_fmt(w['F'])}" if "F" in w else ""
        if motion in ("G2", "G3") and ("I" in w or "J" in w):
            pts = _arc_points(x, y, nx, ny, w.get("I", 0.0), w.get("J", 0.0), motion == "G2")
            zs = np.linspace(z, nz, len(pts) + 1)[1:]
            for k, ((px, py), pz) in enumerate(zip(pts, zs)):
                out.append(f"G1 X{_fmt(px)} Y{_fmt(py)} Z{_fmt(pz + hmap.at(px, py))}" + (f if k == 0 else ""))
            changed += 1
        else:
            L = math.hypot(nx - x, ny - y)
            n = max(1, int(math.ceil(L / seg))) if motion != "G0" else 1
            for k in range(1, n + 1):
                t = k / n
                px, py, pz = x + (nx - x) * t, y + (ny - y) * t, z + (nz - z) * t
                out.append(f"{motion} X{_fmt(px)} Y{_fmt(py)} Z{_fmt(pz + hmap.at(px, py))}" + (f if k == 1 else ""))
            changed += 1
        x, y, z = nx, ny, nz
    return "\n".join(out) + "\n", changed


# ---------------------------------------------------------------- archivio

def _path(machine_id: str) -> Path:
    return config.HEIGHTMAPS_DIR / f"{machine_id}.json"


def save(machine_id: str, data: Dict[str, object]) -> Dict[str, object]:
    data = {**data, "measured": time.strftime("%Y-%m-%d %H:%M")}
    p = _path(machine_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data), encoding="utf-8")
    return data


def load(machine_id: str) -> Optional[Dict[str, object]]:
    try:
        return json.loads(_path(machine_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
