"""Generatore di basette PCB per CNC: disegno 2D (SVG in mm) da parametri.

Modulo additivo (layer engine, nessuna API): da `PcbParams` (misure,
raggio angoli, fori, tracce) genera l'SVG della basetta pronto per il
pipeline CNC esistente (engine/app/services/cnc/pipeline.py).

Convenzioni (stesse del pipeline, che legge l'SVG in lettura sola):
- unita' mm, viewBox 1:1 (width/height in mm => scale 1.0, senza DPI).
- l'asse Y dell'SVG e' verso il basso: contorno, fori e tracce sono
  serializzati con Y ribaltata (y_svg = height_mm - y_mm), cosi' il
  pipeline li rilegge coerenti in coordinate basetta (Y verso l'alto).
- colori/ruoli: contorno e fori in rosso #ff0000 (ruolo "cut":
  operazione profile sul contorno, drill automatico sui cerchi),
  tracce in blu #0000ff (ruolo "engrave": operazione engrave_2d).
- i fori sono <circle> rossi: il pipeline li rileva con _circle_of e,
  se il diametro e' <= punta drill + 0.5 mm, il profilo li salta
  (li fa l'operazione drill).

trace_svg: markup SVG utente delle tracce (elementi vettoriale
supportati da svgpathtools: path, line, polyline, polygon, circle,
ellipse, rect). La markup NON viene incorporata nel file prodotto:
viene letta (svgpathtools), convertita in mm con la stessa mappatura
del pipeline (_svg_transform: width/height in mm + viewBox, altrimenti
96 DPI) e RI-SERIALIZZATA come <path d="..."> blu. Le curve restano
approssimate a segmenti, come la lettura SVG del pipeline (11 punti
per segmento). Ogni punto deve restare dentro i limiti della basetta.

test_pattern: se True e senza trace_svg, emette 3 elementi blu di
prova per la basetta 60x40 (linea di 15 mm, L di due gambe da 8 mm,
cerchio raggio 4 mm); se la basetta e' troppo piccola l'errore e'
segnalato dalla verifica dei limiti (traccia fuori dai limiti).

Deterministico: stesso input -> output byte-identico (nessun
timestamp, ordine elementi fisso, misure formattate a 3 decimali).
"""

from __future__ import annotations

import math
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from .pipeline import CLOSE_TOL, _svg_role, _svg_scale_note, _svg_transform

Point = Tuple[float, float]

# Colori/ruoli (stessa convenzione dei software laser usata dal pipeline).
CUT = "#ff0000"        # contorno + fori -> operazione profile / drill
ENGRAVE = "#0000ff"    # tracce -> operazione engrave_2d

def _fmt(v: float) -> str:
    """Formatta una misura a 3 decimali fissi (5.5 -> 5.500)."""
    return f"{float(v):.3f}"


@dataclass
class PcbParams:
    """Misure e contenuto della basetta (mm).

    width_mm / height_mm: dimensioni della basetta (20..300 mm).
    corner_radius_mm: raggio degli angoli arrotondati (0..min(w,h)/2).
    holes: centri dei fori come tuple (x_mm, y_mm), Y verso l'alto.
    hole_diameter_mm: diametro dei fori (1.5..8.0; default 3.0, uguale
        a tool_drill_3 del profilo trapani di default).
    trace_svg: markup SVG delle tracce in incisione (vedi docstring
        del modulo); None = nessuna traccia.
    test_pattern: 3 elementi di prova blu (solo se trace_svg e' None).
    """

    width_mm: float = 60.0
    height_mm: float = 40.0
    corner_radius_mm: float = 2.0
    holes: tuple = ()
    hole_diameter_mm: float = 3.0
    trace_svg: str | None = None
    test_pattern: bool = False


def build_pcb(params: PcbParams) -> dict:
    """Genera il disegno SVG (mm) della basetta dai parametri.

    Ritorna un dict con:
    - "svg": documento SVG autonomo (unita' mm, viewBox 1:1): contorno
      (rettangolo arrotondato) + fori in rosso #ff0000 (ruolo cut) e
      tracce in blu #0000ff (ruolo engrave) come <path d> puliti.
    - "width_mm" / "height_mm": dimensioni della basetta.
    - "filename": nome file suggerito, es. "pcb_60x40mm.svg".
    - "holes": lista di (x, y, diametro_mm), come in params.
    - "traces": lista (ordine di parse / del test pattern) di dict
      {"d": path d esatto come scritto nell'SVG (mm, Y svg verso il
      basso), "points": [[x, y], ...] punti disegnati in mm (Y verso
      l'alto, coordinate basetta), "closed": bool}.
    - "warnings": avvisi leggibili (lista vuota se nessuno).

    Solleva ValueError (messaggi ASCII) sui vincoli violati:
    dimensioni 20..300 mm, raggio angoli 0..min(w,h)/2, diametro fori
    1.5..8.0 mm, foro che esce dal contorno (bordo dritto o angolo
    arrotondato), fori sovrapposti, trace_svg troppo grande (max 1 MB) o
    non leggibile, foro malformato, traccia fuori dai limiti.
    """
    _validate(params)
    w, h = params.width_mm, params.height_mm
    warnings: List[str] = []

    if abs(params.hole_diameter_mm - 3.0) > 1e-9:
        warnings.append(
            f"fori: hole_diameter_mm ({params.hole_diameter_mm:g} mm) diverso "
            "dal trapano di riferimento (3.0 mm)"
        )

    if params.trace_svg is not None:
        if params.test_pattern:
            warnings.append(
                "test_pattern: ignorato (e' presente una trace_svg personalizzata)"
            )
        traces, trace_warnings = _parse_traces(params.trace_svg)
        warnings.extend(trace_warnings)
        if not traces:
            warnings.append("trace_svg: nessun elemento di traccia riconosciuto")
    elif params.test_pattern:
        traces = _test_pattern_traces()
    else:
        traces = []

    for i, (pts, _closed) in enumerate(traces):
        for (x, y) in pts:
            if (x < -CLOSE_TOL or x > w + CLOSE_TOL
                    or y < -CLOSE_TOL or y > h + CLOSE_TOL):
                raise ValueError(f"traccia {i + 1} fuori dai limiti della basetta")

    if traces:
        # Nota fisica: un'incisione da 0.1 mm con una fresa da 3 mm non e'
        # un circuito vero, e' il massimo che questo piano CNC puo' fare.
        warnings.append(
            "engrave 0.1 mm con fresa 3 mm: non adatto a tracce reali "
            "(tipicamente 0.1-0.2 mm); per tracce fini usa un utensile "
            "sottile o il laser"
        )

    elems = [(_trace_d(pts, h, closed), pts, closed) for (pts, closed) in traces]
    svg = _render_svg(params, elems)

    return {
        "svg": svg,
        "width_mm": w,
        "height_mm": h,
        "filename": f"pcb_{w:g}x{h:g}mm.svg",
        "holes": [(x, y, params.hole_diameter_mm) for (x, y) in params.holes],
        "traces": [
            {
                "d": d,
                "points": [[round(x, 3), round(y, 3)] for (x, y) in pts],
                "closed": closed,
            }
            for (d, pts, closed) in elems
        ],
        "warnings": warnings,
    }


# --------------------------------------------------------------------------
# Validazione
# --------------------------------------------------------------------------

def _validate(p: PcbParams) -> None:
    """Verifica limiti geometrici e consistenza dei fori (ValueError ASCII)."""
    if not (20.0 <= p.width_mm <= 300.0):
        raise ValueError("width_mm fuori dall'intervallo 20..300 mm")
    if not (20.0 <= p.height_mm <= 300.0):
        raise ValueError("height_mm fuori dall'intervallo 20..300 mm")
    max_r = min(p.width_mm, p.height_mm) / 2.0
    if not (0.0 <= p.corner_radius_mm <= max_r):
        raise ValueError(
            f"corner_radius_mm fuori dall'intervallo 0..{max_r:g} mm"
        )
    if not (1.5 <= p.hole_diameter_mm <= 8.0):
        raise ValueError("hole_diameter_mm fuori dall'intervallo 1.5..8.0 mm")

    w, h = p.width_mm, p.height_mm
    r_c = p.corner_radius_mm
    r_h = p.hole_diameter_mm / 2.0
    # Angoli arrotondati: il materiale nell'angolo e' un quarto di disco di
    # raggio r_c centrato in (r_c, r_c) (e simmetrici).
    corners = ((r_c, r_c), (w - r_c, r_c), (r_c, h - r_c), (w - r_c, h - r_c))
    holes = list(p.holes)
    for i, hole in enumerate(holes):
        if not isinstance(hole, (tuple, list)) or len(hole) != 2:
            raise ValueError("foro malformato: attese le coordinate (x_mm, y_mm)")
        x, y = float(hole[0]), float(hole[1])
        # Bordo dritto: il disco del foro (raggio r_h) non deve uscire.
        if min(x, w - x, y, h - y) - r_h < -1e-9:
            raise ValueError(f"foro {i + 1} esce oltre il bordo della basetta")
        # Angolo arrotondato: nel quadrante dell'angolo il foro e' dentro al
        # materiale solo se dist(centro foro, centro arco) <= r_c - r_h.
        if r_c > 0:
            in_quadrant = (
                x <= r_c and y <= r_c,               # in basso a sinistra
                x >= w - r_c and y <= r_c,           # in basso a destra
                x <= r_c and y >= h - r_c,           # in alto a sinistra
                x >= w - r_c and y >= h - r_c,       # in alto a destra
            )
            for (cx, cy), near in zip(corners, in_quadrant):
                if near and math.hypot(x - cx, y - cy) > r_c - r_h + 1e-9:
                    raise ValueError(
                        f"foro {i + 1} esce dal contorno (angolo arrotondato)"
                    )
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            ax, ay = (float(v) for v in holes[i])
            bx, by = (float(v) for v in holes[j])
            if math.hypot(ax - bx, ay - by) < p.hole_diameter_mm - 1e-9:
                raise ValueError(f"fori {i + 1} e {j + 1} sovrapposti")
    if p.trace_svg is not None and len(p.trace_svg) > 1_000_000:
        raise ValueError("trace_svg troppo grande (max 1 MB)")


# --------------------------------------------------------------------------
# Lettura e ri-serializzazione delle tracce (trace_svg)
# --------------------------------------------------------------------------

def _parse_traces(trace_svg: str) -> Tuple[List[Tuple[List[Point], bool]],
                                           List[str]]:
    """Legge trace_svg e ritorna (tracce, avvisi).

    tracce: lista di (punti_mm, chiuso) in mm (Y verso l'alto) nell'ordine
    in cui svgpathtools ritrova gli elementi (deterministico per lo stesso
    input). avvisi: scala SVG non 1:1 in mm e tracce col colore non blu.
    Solleva ValueError (ASCII) se il markup non e' leggibile o non ha un
    elemento <svg> radice.
    """
    import svgpathtools

    try:
        root = ET.fromstring(trace_svg)
    except ET.ParseError as e:
        raise ValueError("trace_svg non puo' essere letta (SVG non valido)") from e
    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        raise ValueError("trace_svg deve contenere un elemento <svg> radice")

    with tempfile.TemporaryDirectory(prefix="pcbgen_") as td:
        tmp = Path(td) / "traces.svg"
        tmp.write_text(trace_svg, encoding="utf-8")
        try:
            paths, attrs = svgpathtools.svg2paths(str(tmp))
            sx, sy, ox, top = _svg_transform(tmp)
        except Exception as e:  # XML ok per ET ma non per minidom, viewBox ecc.
            raise ValueError(
                "trace_svg non puo' essere letta (SVG non valido)"
            ) from e

    # Scala non 1:1 in mm (unita' non leggibili -> 96 DPI): avviso.
    warnings: List[str] = []
    note = _svg_scale_note(sx, sy)
    if note:
        warnings.append(note)

    out: List[Tuple[List[Point], bool]] = []
    for idx, cp in enumerate(paths):
        # Colore atteso per le tracce: blu (ruolo engrave). Un colore
        # diverso (es. rosso = cut) viene comunque inciso: solo avviso.
        role = _svg_role((attrs or [{}] * len(paths))[idx] or {})
        if role is not None and role != "engrave":
            warnings.append(
                f"traccia {idx + 1}: colore non blu (solo il blu #0000ff e' "
                "previsto per le tracce): verra' comunque incisa"
            )
        subpaths = cp.continuous_subpaths()
        for sub in subpaths:
            segs = list(sub)
            if not segs:
                continue
            raw: List[Point] = []
            first = segs[0].point(0.0)
            raw.append((first.real, first.imag))
            for seg in segs:
                raw.extend(
                    (seg.point(i / 10.0).real, seg.point(i / 10.0).imag)
                    for i in range(1, 11)
                )
            # mm con Y verso l'alto (stessa mappatura di pipeline._from_svg)
            mm = [((x - ox) * sx, (top - y) * sy) for (x, y) in raw]
            closed = bool(sub.isclosed())
            if closed and mm and _same(mm[0], mm[-1]):
                mm = mm[:-1]
            mm = _drop_collinear(mm)
            if len(mm) >= 2:
                out.append((mm, closed))
    return out, warnings


def _same(a: Point, b: Point) -> bool:
    return math.hypot(a[0] - b[0], a[1] - b[1]) <= CLOSE_TOL


def _drop_collinear(pts: List[Point]) -> List[Point]:
    """Rimuove i punti intermedi collineari (rumore del campionamento)."""
    if len(pts) < 3:
        return list(pts)
    out: List[Point] = [pts[0]]
    for p in pts[1:]:
        while len(out) >= 2:
            ax, ay = out[-2]
            bx, by = out[-1]
            cx, cy = p
            cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
            dot = (bx - ax) * (cx - bx) + (by - ay) * (cy - by)
            if abs(cross) <= 1e-9 and dot > 0:
                out.pop()
            else:
                break
        out.append(p)
    return out


# --------------------------------------------------------------------------
# Test pattern (solo se trace_svg e' assente)
# --------------------------------------------------------------------------

def _test_pattern_traces() -> List[Tuple[List[Point], bool]]:
    """3 elementi di prova (mm, Y verso l'alto, per la basetta 60x40):
    linea retta lunga 15 mm, L di due gambe da 8 mm, cerchio raggio 4 mm
    (approssimato a 20 punti).
    """
    line: List[Point] = [(10.0, 10.0), (25.0, 10.0)]
    elbow: List[Point] = [(10.0, 20.0), (18.0, 20.0), (18.0, 28.0)]
    cx, cy, r = 38.0, 12.0, 4.0
    circle: List[Point] = [
        (cx + r * math.cos(2.0 * math.pi * k / 20.0),
         cy + r * math.sin(2.0 * math.pi * k / 20.0))
        for k in range(20)
    ]
    return [(line, False), (elbow, False), (circle, True)]


# --------------------------------------------------------------------------
# Render SVG (deterministico)
# --------------------------------------------------------------------------

def _outline_d(w: float, h: float, r: float) -> str:
    """Contorno (rettangolo arrotondato) in coordinate SVG (Y verso il basso)."""
    if r <= 0:
        return (f"M 0.000 0.000 L {_fmt(w)} 0.000 L {_fmt(w)} {_fmt(h)} "
                f"L 0.000 {_fmt(h)} Z")
    rf = _fmt(r)
    return (
        f"M {rf} 0.000 "
        f"L {_fmt(w - r)} 0.000 "
        f"A {rf} {rf} 0 0 1 {_fmt(w)} {rf} "
        f"L {_fmt(w)} {_fmt(h - r)} "
        f"A {rf} {rf} 0 0 1 {_fmt(w - r)} {_fmt(h)} "
        f"L {rf} {_fmt(h)} "
        f"A {rf} {rf} 0 0 1 0.000 {_fmt(h - r)} "
        f"L 0.000 {rf} "
        f"A {rf} {rf} 0 0 1 {rf} 0.000 Z"
    )


def _trace_d(pts: List[Point], h: float, closed: bool) -> str:
    """Path d di una traccia (mm Y verso l'alto -> Y svg ribaltata)."""
    screen = [(x, h - y) for (x, y) in pts]
    d = "M " + " L ".join(f"{_fmt(x)} {_fmt(y)}" for x, y in screen)
    if closed:
        d += " Z"
    return d


def _render_svg(p: PcbParams,
                elems: List[Tuple[str, List[Point], bool]]) -> str:
    """Assembla l'SVG: contorno rosso, fori rossi, tracce blu (ordine fisso)."""
    w, h = p.width_mm, p.height_mm
    r = p.hole_diameter_mm / 2.0
    body = [
        f'  <path d="{_outline_d(w, h, p.corner_radius_mm)}" fill="none" '
        f'stroke="{CUT}" stroke-width="0.1"/>'
    ]
    for (x, y) in p.holes:
        body.append(
            f'  <circle cx="{_fmt(x)}" cy="{_fmt(h - y)}" r="{_fmt(r)}" '
            f'fill="none" stroke="{CUT}" stroke-width="0.1"/>'
        )
    for (d, _pts, _closed) in elems:
        body.append(
            f'  <path d="{d}" fill="none" stroke="{ENGRAVE}" stroke-width="0.1"/>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_fmt(w)}mm" '
        f'height="{_fmt(h)}mm" viewBox="0 0 {_fmt(w)} {_fmt(h)}">\n'
        + "\n".join(body)
        + "\n</svg>\n"
    )
