"""File di prova dell'Accademia (percorsi per imparare CNC, laser, stampa 3D).

Piccoli progetti generati da FabCompass stesso (nessuna licenza di terzi):
- SVG in millimetri (width/height in mm + viewBox 1:1) per CNC e laser:
  ogni forma e' un <path> chiuso, i cerchi sono due archi;
- STL ASCII per la stampa 3D: unione di parallelepipedi che si toccano
  solo sulle facce (nessuna compenetrazione).
Dimensioni piccole, per lavori brevi e materiale di scarto.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Tuple

Box = Tuple[float, float, float, float, float, float]  # x, y, z, larghezza, profondita', altezza


# ------------------------------------------------------------------ SVG


def _rect(x: float, y: float, w: float, h: float) -> str:
    return f"M {x:g} {y:g} L {x + w:g} {y:g} L {x + w:g} {y + h:g} L {x:g} {y + h:g} Z"


def _circle(cx: float, cy: float, r: float) -> str:
    return (f"M {cx - r:g} {cy:g} A {r:g} {r:g} 0 1 0 {cx + r:g} {cy:g} "
            f"A {r:g} {r:g} 0 1 0 {cx - r:g} {cy:g} Z")


def _star(cx: float, cy: float, r_out: float, r_in: float, points: int = 5) -> str:
    pts = []
    for k in range(points * 2):
        r = r_out if k % 2 == 0 else r_in
        a = math.pi / 2 + k * math.pi / points
        pts.append((cx + r * math.cos(a), cy - r * math.sin(a)))
    head = " L ".join(f"{x:.2f} {y:.2f}" for x, y in pts)
    return f"M {head} Z"


def _rounded_rect(x: float, y: float, w: float, h: float, r: float) -> str:
    return (f"M {x + r:g} {y:g} L {x + w - r:g} {y:g} A {r:g} {r:g} 0 0 1 {x + w:g} {y + r:g} "
            f"L {x + w:g} {y + h - r:g} A {r:g} {r:g} 0 0 1 {x + w - r:g} {y + h:g} "
            f"L {x + r:g} {y + h:g} A {r:g} {r:g} 0 0 1 {x:g} {y + h - r:g} "
            f"L {x:g} {y + r:g} A {r:g} {r:g} 0 0 1 {x + r:g} {y:g} Z")


CUT = "#ff0000"       # rosso = ritaglio/taglio (convenzione LightBurn)
ENGRAVE = "#0000ff"   # blu = incisione


def _svg(width: float, height: float, paths: List) -> str:
    """paths: stringhe d (linea nera = tutte le operazioni) oppure coppie
    (d, colore) per separare taglio (rosso) e incisione (blu)."""
    def one(item):
        d, color = item if isinstance(item, tuple) else (item, "black")
        return f'  <path d="{d}" fill="none" stroke="{color}" stroke-width="0.2"/>'

    body = "\n".join(one(p) for p in paths)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}mm" '
            f'height="{height:g}mm" viewBox="0 0 {width:g} {height:g}">\n{body}\n</svg>\n')


# ------------------------------------------------------------------ STL


def _box_facets(b: Box) -> List[Tuple[Tuple[float, float, float], List[Tuple[float, float, float]]]]:
    x, y, z, w, d, h = b
    X, Y, Z = x + w, y + d, z + h
    v = [(x, y, z), (X, y, z), (X, Y, z), (x, Y, z), (x, y, Z), (X, y, Z), (X, Y, Z), (x, Y, Z)]
    quads = [  # (normale, indici in senso antiorario visti da fuori)
        ((0, 0, -1), (0, 3, 2, 1)), ((0, 0, 1), (4, 5, 6, 7)),
        ((0, -1, 0), (0, 1, 5, 4)), ((0, 1, 0), (2, 3, 7, 6)),
        ((-1, 0, 0), (0, 4, 7, 3)), ((1, 0, 0), (1, 2, 6, 5)),
    ]
    out = []
    for n, (a, b1, c, e) in quads:
        out.append((n, [v[a], v[b1], v[c]]))
        out.append((n, [v[a], v[c], v[e]]))
    return out


def _stl(name: str, boxes: List[Box]) -> str:
    lines = [f"solid {name}"]
    for b in boxes:
        for n, tri in _box_facets(b):
            lines.append(f"  facet normal {n[0]} {n[1]} {n[2]}")
            lines.append("    outer loop")
            lines.extend(f"      vertex {p[0]:g} {p[1]:g} {p[2]:g}" for p in tri)
            lines.append("    endloop")
            lines.append("  endfacet")
    lines.append(f"endsolid {name}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ catalogo

# id -> (nome file, generatore). Coordinate SVG con Y verso il basso
# (convenzione SVG): la pipeline le ribalta in Y verso l'alto.
SAMPLES: Dict[str, Tuple[str, Callable[[], str]]] = {
    # --- CNC
    "cnc_quadrato": ("quadrato_40mm.svg", lambda: _svg(40, 40, [_rect(0, 0, 40, 40)])),
    "cnc_piastra_foro": ("piastra_con_foro.svg", lambda: _svg(50, 30, [
        _rect(0, 0, 50, 30), _circle(25, 15, 5)])),
    "cnc_stella": ("stella_da_incidere.svg", lambda: _svg(40, 40, [_star(20, 20, 18, 7)])),
    "cnc_fori": ("piastra_4_fori.svg", lambda: _svg(50, 50, [
        _rect(0, 0, 50, 50), _circle(8, 8, 1.5), _circle(42, 8, 1.5),
        _circle(42, 42, 1.5), _circle(8, 42, 1.5)])),
    "cnc_portachiavi": ("portachiavi.svg", lambda: _svg(60, 30, [
        (_rounded_rect(0, 0, 60, 30, 6), CUT), (_circle(9, 15, 3), CUT),
        (_star(37, 15, 11, 4.5), ENGRAVE)])),
    "cnc_taglio_materiale": ("taglio_materiale_40mm.svg", lambda: _svg(40, 28, [
        (_rounded_rect(0, 0, 40, 28, 4), CUT), (_circle(29, 14, 5), CUT),
        (_rect(6, 11, 16, 6), ENGRAVE)])),
    "cnc_test_corrivo": ("test_corrivo.svg", lambda: _svg(40, 30, [
        (_rect(2, 4, 0.5, 12), CUT), (_rect(3, 4, 0.5, 12), CUT),
        (_rect(4, 4, 0.5, 12), CUT), (_rect(5, 4, 0.5, 12), CUT),
        (_rect(6, 4, 0.5, 12), CUT), (_rect(14, 4, 10, 10), CUT),
        (_circle(21, 23, 3), CUT),
        ("M 28 14 L 38 14 L 38 18 L 33 18 L 33 26 L 28 26 Z", CUT)])),
    # tasca (2026-11-21): piastra con un incavo rettangolare e uno tondo da
    # svuotare, poi il ritaglio del contorno
    "cnc_tasca": ("piastra_con_tasche.svg", lambda: _svg(60, 40, [
        _rounded_rect(0, 0, 60, 40, 4), _rounded_rect(8, 8, 28, 24, 3), _circle(47, 20, 6)])),
    # ponticelli + tacche negli angoli: piastra con un foro quadrato da 20 mm
    # in cui deve entrare un quadratino da 20 mm
    "cnc_incastro": ("piastra_incastro.svg", lambda: _svg(50, 50, [
        _rect(0, 0, 50, 50), _rect(15, 15, 20, 20)])),
    # --- Laser
    "laser_cerchio": ("cerchio_30mm.svg", lambda: _svg(30, 30, [_circle(15, 15, 15)])),
    "laser_quadrato": ("quadrato_30mm.svg", lambda: _svg(30, 30, [_rect(0, 0, 30, 30)])),
    "laser_kerf": ("test_kerf.svg", lambda: _svg(30, 30, [_rect(0, 0, 30, 30), _circle(15, 15, 5)])),
    "laser_sottobicchiere": ("sottobicchiere.svg", lambda: _svg(90, 90, [
        (_circle(45, 45, 45), CUT), (_circle(45, 45, 38), ENGRAVE),
        (_star(45, 45, 25, 10), ENGRAVE)])),
    "laser_centraggio": ("centraggio_30mm.svg", lambda: _svg(30, 30, [
        (_rect(0, 0, 30, 30), CUT),
        (_rect(10, 14.75, 10, 0.5), ENGRAVE), (_rect(14.75, 10, 0.5, 10), ENGRAVE),
        (_rect(3, 3, 3, 0.5), ENGRAVE), (_rect(24, 3, 3, 0.5), ENGRAVE),
        (_rect(3, 26.5, 3, 0.5), ENGRAVE), (_rect(24, 26.5, 3, 0.5), ENGRAVE)])),
    "laser_matrice": ("matrice_test_36mm.svg", lambda: _svg(36, 24, [
        (_rect(1, 1, 10, 10), ENGRAVE), (_rect(13, 1, 10, 10), ENGRAVE),
        (_rect(25, 1, 10, 10), ENGRAVE), (_rect(1, 13, 10, 10), ENGRAVE),
        (_rect(13, 13, 10, 10), ENGRAVE), (_rect(25, 13, 10, 10), ENGRAVE)])),
    # --- Stampa 3D
    "fdm_cubo": ("cubo_calibrazione_20mm.stl", lambda: _stl("cubo", [(0, 0, 0, 20, 20, 20)])),
    "fdm_primo_strato": ("test_primo_strato.stl", lambda: _stl("primo_strato", [
        (0, 0, 0, 40, 40, 0.6)])),
    "fdm_sbalzo": ("test_sbalzo_T.stl", lambda: _stl("sbalzo", [
        (15, 0, 0, 10, 10, 20), (0, 0, 20, 40, 10, 3)])),
    "fdm_gancio": ("gancio_L.stl", lambda: _stl("gancio", [
        (0, 0, 0, 40, 10, 4), (0, 0, 4, 4, 10, 30)])),
    "fdm_torre_temperatura": ("torre_temperatura.stl", lambda: _stl("torre", [
        (0, 0, 0, 30, 30, 12), (5, 5, 12, 20, 20, 12), (10, 10, 24, 10, 10, 12)])),
    "fdm_test_ritiro": ("test_ritiro_ponte.stl", lambda: _stl("ritiro", [
        (0, 0, 0, 8, 8, 20), (32, 0, 0, 8, 8, 20), (0, 0, 20, 40, 8, 4)])),
}


def sample(sample_id: str) -> Tuple[str, str]:
    """(nome file, contenuto testuale) del file di prova; KeyError se ignoto."""
    name, make = SAMPLES[sample_id]
    return name, make()
