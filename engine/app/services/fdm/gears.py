"""Ingranaggi a denti dritti con profilo a evolvente (2026-12-10). Codice originale.

Geometria in mm, comune a stampa 3D, laser e CNC: contorno della ruota
(poligono) e della cremagliera. Modulo m: il passo fra i denti e' pi*m;
due ruote ingranano se hanno lo stesso modulo, e stanno a una distanza
fra i centri di m*(z1+z2)/2. Angolo di pressione 20 gradi.
Il gioco (backlash) toglie un po' di spessore a ogni dente: le ruote
stampate o tagliate girano senza impuntarsi.
"""

from __future__ import annotations

import math
from typing import List, Tuple

Pt = Tuple[float, float]

PRESSURE = 20.0


def _inv(a: float) -> float:
    return math.tan(a) - a


def radii(z: int, m: float) -> Tuple[float, float, float, float]:
    """(primitivo, base, testa, piede)."""
    r = m * z / 2
    rb = r * math.cos(math.radians(PRESSURE))
    return r, rb, r + m, r - 1.25 * m


def gear_outline(z: int, m: float, backlash: float = 0.15, steps: int = 10) -> List[Pt]:
    """Contorno della ruota (antiorario, centro nell'origine)."""
    if z < 6:
        raise ValueError("Servono almeno 6 denti.")
    if m <= 0:
        raise ValueError("Modulo non valido.")
    alpha = math.radians(PRESSURE)
    r, rb, ra, rf = radii(z, m)
    # meta' spessore del dente sul primitivo, come angolo
    half = (math.pi * m / 2 - backlash) / 2 / r
    t_max = math.sqrt(max(0.0, (ra / rb) ** 2 - 1))
    r_start = max(rb, rf)
    t_min = math.sqrt(max(0.0, (r_start / rb) ** 2 - 1))
    flank = []          # (raggio, angolo dal centro del dente) dal basso verso la testa
    for i in range(steps + 1):
        t = t_min + (t_max - t_min) * i / steps
        rr = rb * math.sqrt(1 + t * t)
        th = t - math.atan(t)
        flank.append((rr, half + _inv(alpha) - th))
    tip_half = flank[-1][1]
    if tip_half <= 0.01 / ra:
        raise ValueError("Denti troppo appuntiti: aumenta il modulo o i denti.")
    pitch_ang = 2 * math.pi / z
    pts: List[Pt] = []
    for k in range(z):
        c = k * pitch_ang
        root_half = flank[0][1]
        # piede (radiale sotto il cerchio di base)
        pts.append(_pol(rf, c - root_half))
        if rf < rb:
            pts.append(_pol(flank[0][0], c - root_half))
        for rr, a in flank[1:]:
            pts.append(_pol(rr, c - a))
        # testa
        for i in range(1, 3):
            a = -tip_half + 2 * tip_half * i / 3
            pts.append(_pol(ra, c + a))
        for rr, a in reversed(flank[1:]):
            pts.append(_pol(rr, c + a))
        if rf < rb:
            pts.append(_pol(flank[0][0], c + root_half))
        pts.append(_pol(rf, c + root_half))
        # fondo fra un dente e l'altro
        gap0, gap1 = c + root_half, c + pitch_ang - root_half
        for i in range(1, 3):
            pts.append(_pol(rf, gap0 + (gap1 - gap0) * i / 3))
    return pts


def _pol(r: float, a: float) -> Pt:
    return (r * math.cos(a), r * math.sin(a))


def rack_outline(m: float, teeth: int, height: float, backlash: float = 0.15) -> List[Pt]:
    """Cremagliera lungo x da 0, primitiva a y = height, denti verso l'alto."""
    p = math.pi * m
    tan_a = math.tan(math.radians(PRESSURE))
    add, ded = m, 1.25 * m
    half_pitch_w = (p / 2 - backlash) / 2      # meta' dente sulla primitiva
    pts: List[Pt] = [(0.0, 0.0), (teeth * p, 0.0), (teeth * p, height - ded)]
    for k in reversed(range(teeth)):
        cx = k * p + p / 2
        top = half_pitch_w - add * tan_a
        bot = half_pitch_w + ded * tan_a
        pts += [(cx + bot, height - ded), (cx + top, height + add), (cx - top, height + add),
                (cx - bot, height - ded)]
    pts.append((0.0, height - ded))
    return pts


def center_distance(z1: int, z2: int, m: float) -> float:
    return m * (z1 + z2) / 2


def check_pair(z1: int, z2: int, m: float) -> List[str]:
    notes = []
    if min(z1, z2) < 12:
        notes.append("Con meno di 12 denti il dente si assottiglia alla base: per un pezzo robusto "
                     "usa almeno 12-14 denti.")
    if m < 1.0:
        notes.append("Modulo sotto 1 mm: i denti sono molto piccoli per un ugello da 0,4 o una fresa "
                     "normale. Per iniziare usa 1,5-2 mm.")
    return notes
