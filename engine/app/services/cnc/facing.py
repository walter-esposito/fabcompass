"""Spianatura (facing) CNC: porta un pezzo grezzo o il piano di sacrificio
a uno spessore preciso, senza CAM.

Codice originale FabCompass. Idee (non codice) da face-to-thickness di
blackveilprecision/z1-macros (MIT) e da nilsan/cnc-facing (MPL-2.0):
- passate di profondita' UGUALI, nessuna piu' profonda di pass_depth (una
  passata finale sottilissima "sfrega" invece di tagliare);
- zig-zag lungo X con passo laterale in Y; la fresa scende e risale FUORI
  dal pezzo (ingresso/uscita oltre i bordi X), mai dentro al materiale;
- il centro fresa passa su entrambi i bordi Y: tutta la faccia e' spianata;
- passo laterale minore del diametro, altrimenti restano creste.

Sistema di riferimento (come gli altri lavori FabCompass "dal basso a
sinistra"): X0 Y0 = angolo anteriore sinistro del pezzo, Z0 = faccia
SUPERIORE del pezzo (si azzera Z toccando la superficie). La fresa scende
fino a Z = -(spessore attuale - spessore finale).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Tuple

from .postprocessor import Move

LEAD_MM = 1.0        # distanza minima fresa-pezzo a inizio/fine riga


@dataclass
class FacingParams:
    width: float                 # X del pezzo (mm)
    length: float                # Y del pezzo (mm)
    stock_height: float          # spessore attuale, misurato (mm)
    final_height: float          # spessore da ottenere (mm)
    tool_dia: float = 3.175      # diametro fresa (mm)
    stepover_pct: float = 60.0   # passo laterale in % del diametro
    pass_depth: float = 0.5      # profondita' massima per passata (mm)
    feed: float = 800.0          # avanzamento di taglio (mm/min)
    plunge_feed: float = 200.0   # discesa in Z (mm/min), fuori dal pezzo
    rpm: int = 10000             # giri mandrino
    safe_z: float = 5.0          # quota di sicurezza sopra il pezzo (mm)


def validate(p: FacingParams) -> None:
    """ValueError in italiano, con la correzione da fare."""
    for name, v in (("larghezza", p.width), ("profondita' (Y)", p.length),
                    ("spessore attuale", p.stock_height),
                    ("diametro fresa", p.tool_dia),
                    ("profondita' per passata", p.pass_depth),
                    ("avanzamento", p.feed), ("velocita' di discesa", p.plunge_feed),
                    ("quota di sicurezza", p.safe_z)):
        if not (isinstance(v, (int, float)) and v > 0):
            raise ValueError(f"{name}: serve un valore maggiore di 0")
    if p.final_height < 0:
        raise ValueError("lo spessore finale non puo' essere negativo")
    if round(p.stock_height - p.final_height, 3) <= 0:
        raise ValueError("lo spessore finale deve essere minore dello spessore attuale")
    if p.stock_height - p.final_height > 30:
        raise ValueError("piu' di 30 mm da togliere: e' un lavoro da sgrossatura, non da spianatura")
    if not 10 <= p.stepover_pct <= 90:
        raise ValueError("passo laterale tra 10% e 90% del diametro (consigliato 40-60%)")
    if p.pass_depth > p.tool_dia:
        raise ValueError("profondita' per passata maggiore del diametro della fresa: riducila "
                         f"(al massimo {p.tool_dia:g} mm, meglio molto meno)")
    if p.rpm <= 0:
        raise ValueError("giri mandrino: serve un valore maggiore di 0")


def levels(depth: float, pass_depth: float) -> List[float]:
    """Quote Z delle passate (negative), tutte della stessa profondita'."""
    depth = round(depth, 3)
    n = max(1, math.ceil(depth / pass_depth - 1e-9))
    return [round(-depth * k / n, 4) for k in range(1, n + 1)]


def rows(length: float, stepover: float) -> List[float]:
    """Y delle righe: dal bordo anteriore (0) a quello posteriore (length),
    a passo uguale non superiore a stepover."""
    n = max(1, math.ceil(length / stepover - 1e-9))
    return [round(length * i / n, 4) for i in range(n + 1)]


def build_moves(p: FacingParams) -> Tuple[List[Move], Dict]:
    """Moves della spianatura + riepilogo per l'interfaccia."""
    validate(p)
    r = p.tool_dia / 2.0
    x_lo, x_hi = -(r + LEAD_MM), p.width + r + LEAD_MM
    step = p.tool_dia * p.stepover_pct / 100.0
    ys = rows(p.length, step)
    zs = levels(p.stock_height - p.final_height, p.pass_depth)

    mv: List[Move] = [
        Move(comment=f"Spianatura {p.width:g}x{p.length:g} mm"),
        # la fresa da montare (la legge il lavoro guidato, come per le Idee)
        Move(comment=f"FabCompass - fresa piatta da {p.tool_dia:g} mm"),
        Move(comment=f"{p.stock_height:g} -> {p.final_height:g} mm, {len(zs)} passate"),
        Move(comment="Z0 = superficie del pezzo, X0Y0 = angolo ant. sx"),
        Move(g="G0", z=p.safe_z),
        Move(m="M3", s=int(p.rpm)),
        Move(dwell_ms=3000),                     # il mandrino prende i giri
    ]
    for z in zs:
        # partenza: fuori dal pezzo, a sinistra della prima riga
        mv.append(Move(g="G0", x=x_lo, y=ys[0]))
        mv.append(Move(g="G0", z=0.5))           # appena sopra la superficie
        mv.append(Move(g="G1", z=z, f=p.plunge_feed))
        left = True
        for i, y in enumerate(ys):
            if i > 0:
                # passo laterale fuori dal pezzo (alle estremita' X)
                mv.append(Move(g="G1", y=y, f=p.feed))
            mv.append(Move(g="G1", x=x_hi if left else x_lo, f=p.feed))
            left = not left
        mv.append(Move(g="G0", z=p.safe_z))

    # tempo: taglio + discese + rapidi stimati a 2000 mm/min
    row_len = x_hi - x_lo
    cut = len(zs) * (len(ys) * row_len + p.length)
    plunge = sum(0.5 - z for z in zs)
    rapid = len(zs) * (row_len + p.length + 2 * p.safe_z)
    minutes = cut / p.feed + plunge / p.plunge_feed + rapid / 2000.0 + 0.05

    depth = round(p.stock_height - p.final_height, 3)
    info = {
        "passes": len(zs),
        "pass_depth_mm": round(depth / len(zs), 3),
        "depth_mm": depth,
        "rows": len(ys),
        "stepover_mm": round(p.length / max(1, len(ys) - 1), 3),
        "est_time_min": round(minutes, 1),
        # sporgenza della fresa oltre i bordi: i morsetti devono stare
        # FUORI da questa zona o sotto lo spessore finale
        "reach_x_mm": round(p.tool_dia + LEAD_MM, 2),
        "reach_y_mm": round(r, 2),
        "area_mm": {"min_x": round(x_lo - r, 2), "max_x": round(x_hi + r, 2),
                    "min_y": round(-r, 2), "max_y": round(p.length + r, 2)},
    }
    return mv, info


def warnings_for(p: FacingParams, info: Dict, bed: Dict) -> List[str]:
    """Avvisi per principianti (in italiano)."""
    w: List[str] = [
        f"Morsetti e ganasce devono stare sotto {p.final_height:g} mm oppure fuori "
        f"dalla zona di lavoro: la fresa esce di {info['reach_x_mm']:g} mm oltre i "
        f"bordi sinistro/destro e di {info['reach_y_mm']:g} mm oltre quelli "
        "anteriore/posteriore."
    ]
    if info["est_time_min"] > 60:
        w.append(f"Lavoro lungo (circa {info['est_time_min']:.0f} min): con una fresa "
                 "piu' grande o passate piu' profonde (se il materiale lo permette) "
                 "si fa prima.")
    bx, by = float(bed.get("x") or 0), float(bed.get("y") or 0)
    a = info["area_mm"]
    if (bx and a["max_x"] - a["min_x"] > bx) or (by and a["max_y"] - a["min_y"] > by):
        w.append(f"La zona da spianare ({a['max_x'] - a['min_x']:.0f} x "
                 f"{a['max_y'] - a['min_y']:.0f} mm, fresa compresa) e' piu' grande "
                 f"dell'area di lavoro ({bx:g} x {by:g} mm): spiana in piu' parti.")
    return w
