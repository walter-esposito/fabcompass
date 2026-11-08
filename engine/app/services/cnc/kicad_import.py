"""Import di KiCad .kicad_pcb in PcbParams (2026-11-08).

Legge una basetta .kicad_pcb (KiCad 7-10, versioni S-expr 20221017 e
20250907) e la converte nel contratto PcbParams del generatore basette
pcbgen: contorno (gr_line/gr_arc su Edge.Cuts), fori (pad su Edge.Cuts
con drill) e tracce di rame (segment/arc/via sul layer scelto F.Cu o
B.Cu). Unità sempre mm, origine in basso a sinistra, Y verso l'alto:
stessa convenzione di PcbParams (nessun flip Y). La basetta viene
traslata affinche' il bounding box del contorno parta da (0,0): lo
shift e' applicato a tracce, vias e fori.

Contorno accettato: solo un rettangolo con angoli arrotondati
opzionali: esattamente 4 gr_line (2 orizzontali + 2 verticali,
tolleranza 0.05 mm) e 0 o 4 gr_arc (uno per angolo: ogni arco collega
due lati adiacenti, circa 90 gradi con tolleranza 5 gradi, raggi
uniformi entro 0.05 mm). I vincoli fisici (larghezza/altezza 20..300
mm, raggio 0..min/2, diametro fori 1.5..8.0 mm, un solo trapano) sono
verificati da pcbgen.build_pcb (ValueError -> 422 in main.py).

I pad sul layer di rame scelto e le zone (copper pour) sono esclusi
con avvisi in italiano (ordine della lista restituita: foro obround,
pad esclusi, zone); per i pad usa l'export SVG manuale di KiCad. La
trace_svg generata e' un SVG autonomo in mm (Y verso l'alto, scala
1:1) con elementi blu #0000ff senza riempimento (stessa convenzione
di pcbgen). Deterministico (stesso input -> stesso output) e solo
stdlib: parser S-expression privato, tokenizer O(n) senza regex.
"""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

from . import pcbgen
from .pcbgen import _fmt

__all__ = ["KicadImportError", "parse_kicad_pcb"]

Point = Tuple[float, float]

_SUPPORTED_VERSIONS = ("20221017", "20250907")  # KiCad 7-9 / KiCad 10
_VALID_LAYERS = ("F.Cu", "B.Cu")
_EDGE_LAYER = "Edge.Cuts"

_TOL_MM = 0.05          # linee e distanza punto-tratto
_TOL_ARC_DEG = 5.0      # angolo degli archi d'angolo (90 gradi +/- 5)
_TOL_RADIUS_MM = 0.05   # uniformita' dei raggi degli angoli
_HOLE_MIN_MM = 1.5      # stessi limiti di pcbgen (un solo trapano)
_HOLE_MAX_MM = 8.0
_ARC_MAX_ERR_MM = 0.02  # errore del campionamento poligonale degli archi
_ARC_MIN_SEGS = 12
_TRACE_COLOR = "#0000ff"  # uguale a pcbgen.ENGRAVE (incisione)
_S_EXPR_ERR = "file non valido (S-expression corrotta)"
_CORNER_ERR = (
    "contorno non supportato: è necessario un rettangolo con angoli "
    "arrotondati opzionali (esporta da KiCad una basetta rettangolare)"
)


class KicadImportError(ValueError):
    """Errore di import di un file KiCad .kicad_pcb (messaggi italiani)."""


# --------------------------------------------------------------------------
# Parser S-expression (privato, O(n), senza regex)
# --------------------------------------------------------------------------

def _tokenize(text: str) -> List[str]:
    """Tokenizza l'S-expression: atomi (senza virgolette), stringhe "..."
    con escape backslash-quote e backslash-backslash, parentesi. Il
    whitespace e' ignorato. Errore (stringa aperta) -> KicadImportError.
    """
    tokens: List[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif c in "()":
            tokens.append(c)
            i += 1
        elif c == '"':
            j = i + 1
            out: List[str] = []
            closed = False
            while j < n:
                ch = text[j]
                if ch == "\\" and j + 1 < n and text[j + 1] in '\\"':
                    out.append(text[j + 1])
                    j += 2
                elif ch == '"':
                    closed = True
                    break
                else:
                    out.append(ch)
                    j += 1
            if not closed:
                raise KicadImportError(_S_EXPR_ERR)
            tokens.append("".join(out))
            i = j + 1
        else:
            j = i
            while j < n and text[j] not in ' \t\r\n()"':
                j += 1
            tokens.append(text[i:j])
            i = j
    return tokens


def _parse_sexpr(text: str) -> list:
    """Analizza l'S-expression in un albero di liste e stringhe (tutti i
    token sono stringhe). Errore di parsing -> KicadImportError."""
    tokens = _tokenize(text)
    n = len(tokens)
    pos = 0

    def parse_value() -> object:
        nonlocal pos
        if pos >= n:
            raise KicadImportError(_S_EXPR_ERR)
        tok = tokens[pos]
        pos += 1
        if tok != "(":
            return tok
        items: list = []
        while pos < n and tokens[pos] != ")":
            items.append(parse_value())
        if pos >= n:
            raise KicadImportError(_S_EXPR_ERR)
        pos += 1  # ')'
        return items

    root = parse_value()
    if pos != n:
        raise KicadImportError(_S_EXPR_ERR)
    return root


# --------------------------------------------------------------------------
# Estrazione elementi S-expr
# --------------------------------------------------------------------------

def _sub(node: list, name: str) -> Optional[list]:
    """Primo figlio diretto (name ...) o None."""
    for child in node:
        if isinstance(child, list) and child and child[0] == name:
            return child
    return None


def _coord(node: list, which: str) -> Point:
    """Coordinate (X Y) del sotto-elemento (start|end|mid|middle|at X Y)."""
    sub = _sub(node, which)
    if sub is None or len(sub) < 3:
        raise KicadImportError(_S_EXPR_ERR)
    try:
        return (float(sub[1]), float(sub[2]))
    except (TypeError, ValueError) as exc:
        raise KicadImportError(_S_EXPR_ERR) from exc


def _layers(node: list) -> set:
    """Set dei layer di un elemento ((layers F.Cu B.Cu) dei pad/vias)."""
    sub = _sub(node, "layers")
    if sub is None:
        return set()
    return {child for child in sub[1:] if isinstance(child, str)}


def _layer_of(node: list) -> str:
    """Layer singolo dell'elemento ((layer X) di gr_line/gr_arc/segment/
    arc/zone) o stringa vuota se assente."""
    sub = _sub(node, "layer")
    if sub is not None and len(sub) >= 2:
        return str(sub[1])
    return ""


def _drill(pad: list) -> Optional[Tuple[float, float, bool]]:
    """Drill di un pad: (dx, dy, False) per (drill D) e (dx, dy, True)
    per (drill oval DX DY); None se assente o non leggibile."""
    sub = _sub(pad, "drill")
    if sub is None or len(sub) < 2:
        return None
    try:
        if len(sub) == 2:
            return (float(sub[1]), 0.0, False)
        if sub[1] == "oval" and len(sub) >= 4:
            return (float(sub[2]), float(sub[3]), True)
    except (TypeError, ValueError):
        return None
    return None


# --------------------------------------------------------------------------
# Geometria (circonferenza per 3 punti, campionamento archi, distanze)
# --------------------------------------------------------------------------

def _circumcenter(a: Point, b: Point, c: Point) -> Optional[Point]:
    """Centro della circonferenza per 3 punti non allineati (None se i
    punti sono allineati)."""
    ax, ay, bx, by, cx, cy = a[0], a[1], b[0], b[1], c[0], c[1]
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay)
          + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx)
          + (cx * cx + cy * cy) * (bx - ax)) / d
    return (ux, uy)


def _arc_sweep(a: Point, m: Point, b: Point, center: Point) -> float:
    """Angolo spazzato (radianti, segnato) dall'arco che va da a a b
    passando per m attorno a center."""
    a0 = math.atan2(a[1] - center[1], a[0] - center[0])
    a1 = math.atan2(m[1] - center[1], m[0] - center[0])
    a2 = math.atan2(b[1] - center[1], b[0] - center[0])
    d1 = math.atan2(math.sin(a1 - a0), math.cos(a1 - a0))
    d2 = math.atan2(math.sin(a2 - a0), math.cos(a2 - a0))
    if d1 > 0.0:
        return d2 if d2 > 0.0 else d2 + 2.0 * math.pi
    if d1 < 0.0:
        return d2 if d2 < 0.0 else d2 - 2.0 * math.pi
    return 0.0


def _pt_seg_dist(p: Point, a: Point, b: Point) -> float:
    """Distanza di un punto da un segmento (proiezione clampata)."""
    abx, aby = b[0] - a[0], b[1] - a[1]
    apx, apy = p[0] - a[0], p[1] - a[1]
    denom = abx * abx + aby * aby
    if denom < 1e-12:
        return math.hypot(apx, apy)
    t = max(0.0, min(1.0, (apx * abx + apy * aby) / denom))
    return math.hypot(apx - t * abx, apy - t * aby)


def _arc_points(start: Point, mid: Point, end: Point) -> List[Point]:
    """Poligonale che approssima l'arco per i 3 punti (start, mid, end):
    almeno 12 segmenti con errore di campionamento < 0.02 mm (centro e
    raggio calcolati dai 3 punti); arco degenere (punti allineati) ->
    i soli 2 estremi."""
    center = _circumcenter(start, mid, end)
    if center is None:
        return [start, end]
    r = math.hypot(start[0] - center[0], start[1] - center[1])
    if r < 1e-9:
        return [start, end]
    sweep = _arc_sweep(start, mid, end, center)
    if abs(sweep) < 1e-9:
        return [start, end]
    # Angolo max per segmento: sagitta r * (1 - cos(ang/2)) < 0.02 mm.
    sag = min(1.0, _ARC_MAX_ERR_MM / r)
    max_ang = 2.0 * math.acos(1.0 - sag)
    segs = max(_ARC_MIN_SEGS, int(math.ceil(abs(sweep) / max_ang)), 2)
    a0 = math.atan2(start[1] - center[1], start[0] - center[0])
    pts: List[Point] = []
    for k in range(segs + 1):
        a = a0 + sweep * k / segs
        pts.append((center[0] + r * math.cos(a),
                    center[1] + r * math.sin(a)))
    pts[0], pts[-1] = start, end  # estremi esatti
    return pts


def _path_d(pts: List[Point]) -> str:
    """Path d di una poligonale in mm (Y verso l'alto): M x0 y0 L ... ."""
    parts = ["M", _fmt(pts[0][0]), _fmt(pts[0][1])]
    for x, y in pts[1:]:
        parts.extend(("L", _fmt(x), _fmt(y)))
    return " ".join(parts)


# --------------------------------------------------------------------------
# Parse .kicad_pcb -> PcbParams + warning
# --------------------------------------------------------------------------

def parse_kicad_pcb(text: str,
                    layer: str = "F.Cu") -> Tuple[pcbgen.PcbParams, List[str]]:
    """Converte il testo di un file .kicad_pcb in (PcbParams, avvisi).

    Mappa, nell'ordine: versione (20221017/20250907) e layer
    (F.Cu/B.Cu); contorno su Edge.Cuts (solo rettangolo con angoli
    arrotondati opzionali: width_mm/height_mm dalla bounding box dei 4
    lati, corner_radius_mm dai raggi degli archi, 0 se nessuno);
    traslazione sulla origine (0,0) applicata a tutto; fori (pad su
    Edge.Cuts con drill, diametro 1.5..8.0 mm, un solo diametro
    distinti); tracce del layer (segment/arc/via -> trace_svg blu 1:1
    in mm, Y verso l'alto). I pad sul layer scelto e le zone sono
    esclusi con avvisi (ordine: foro obround, pad esclusi, zone).
    Solleva KicadImportError (messaggi italiani) su ogni fallimento; i
    vincoli fisici di pcbgen restano a carico di build_pcb
    (ValueError -> 422 in main.py).
    """
    text = text.lstrip("\ufeff")  # BOM UTF-8 tollerato (tooling Windows); KiCad non ne scrive
    # 1. Versione e layer.
    root = _parse_sexpr(text)
    if not isinstance(root, list) or not root or root[0] != "kicad_pcb":
        raise KicadImportError(_S_EXPR_ERR)
    version = None
    if (len(root) > 1 and isinstance(root[1], list)
            and len(root[1]) >= 2 and root[1][0] == "version"):
        version = str(root[1][1])
    if version not in _SUPPORTED_VERSIONS:
        shown = version if version is not None else "assente"
        raise KicadImportError(
            f"versione del file KiCad non supportata ({shown}): "
            "esegui kicad-cli pcb upgrade")
    if layer not in _VALID_LAYERS:
        raise KicadImportError("layer non valido: usa F.Cu o B.Cu")

    warnings: List[str] = []

    # 2. Contorno (Edge.Cuts): solo rettangolo con angoli arrotondati
    #    opzionali.
    edge = [child for child in root
            if isinstance(child, list) and child
            and child[0] in ("gr_line", "gr_arc")
            and _layer_of(child) == _EDGE_LAYER]
    if not edge:
        raise KicadImportError("niente contorno su Edge.Cuts")
    lines = [c for c in edge if c[0] == "gr_line"]
    arcs = [c for c in edge if c[0] == "gr_arc"]
    if len(lines) != 4 or len(arcs) not in (0, 4):
        raise KicadImportError(_CORNER_ERR)
    segs: List[Tuple[Point, Point, str]] = []
    for ln in lines:
        a, b = _coord(ln, "start"), _coord(ln, "end")
        horizontal = abs(a[1] - b[1]) <= _TOL_MM
        vertical = abs(a[0] - b[0]) <= _TOL_MM
        if horizontal == vertical:  # diagonale o degenere
            raise KicadImportError(_CORNER_ERR)
        segs.append((a, b, "H" if horizontal else "V"))
    if sum(1 for s in segs if s[2] == "H") != 2:
        raise KicadImportError(_CORNER_ERR)

    # Bounding box dei 4 lati -> dimensioni (l'arco non allarga la bbox).
    xs = [p[0] for s in segs for p in s[:2]]
    ys = [p[1] for s in segs for p in s[:2]]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    width_mm = max_x - min_x
    height_mm = max_y - min_y

    radii: List[float] = []
    for arc in arcs:
        a = _coord(arc, "start")
        m = _coord(arc, "mid")
        b = _coord(arc, "end")
        center = _circumcenter(a, m, b)
        if center is None:
            raise KicadImportError(_CORNER_ERR)
        r = math.hypot(a[0] - center[0], a[1] - center[1])
        sweep_deg = math.degrees(abs(_arc_sweep(a, m, b, center)))
        if abs(sweep_deg - 90.0) > _TOL_ARC_DEG:
            raise KicadImportError(_CORNER_ERR)
        # L'arco collega due lati adiacenti: start su un lato, end su un
        # lato diverso e perpendicolare (oriente H/V diverso).
        i_on = [i for i, s in enumerate(segs)
                if _pt_seg_dist(a, s[0], s[1]) <= _TOL_MM]
        f_on = [i for i, s in enumerate(segs)
                if _pt_seg_dist(b, s[0], s[1]) <= _TOL_MM]
        if not (len(i_on) == 1 and len(f_on) == 1 and i_on[0] != f_on[0]
                and segs[i_on[0]][2] != segs[f_on[0]][2]):
            raise KicadImportError(_CORNER_ERR)
        radii.append(r)
    if radii and max(radii) - min(radii) > _TOL_RADIUS_MM:
        raise KicadImportError("raggi degli angoli non uniformi")
    corner_radius_mm = sum(radii) / len(radii) if radii else 0.0

    # 3. Traslazione: la basetta parte da (0,0) (applicata a tracce,
    #    vias e fori).
    def shift(p: Point) -> Point:
        return (p[0] - min_x, p[1] - min_y)

    # 4. Fori: pad su Edge.Cuts con drill (un solo diametro).
    holes: List[Point] = []
    diameters: List[float] = []
    excluded_pads = 0
    for pad in (c for c in root
                if isinstance(c, list) and c and c[0] == "pad"):
        pad_layers = _layers(pad)
        pad_id = (str(pad[1]) if len(pad) > 1
                  and isinstance(pad[1], str) else "?")
        if _EDGE_LAYER in pad_layers:
            drill = _drill(pad)
            if drill is None:
                # Pad sul contorno senza drill: non e' un foro, ignorato.
                continue
            dx, dy, is_obround = drill
            if is_obround:
                warnings.append(
                    f"foro {pad_id}: drill obround {dx:g}x{dy:g} "
                    "approssimato al diametro max")
                d = max(dx, dy)
            else:
                d = dx
            if not (_HOLE_MIN_MM <= d <= _HOLE_MAX_MM):
                raise KicadImportError(
                    f"foro {pad_id} con diametro {d:g} mm fuori "
                    "dall'intervallo 1.5..8.0")
            holes.append(shift(_coord(pad, "at")))
            diameters.append(d)
        elif layer in pad_layers:
            excluded_pads += 1
    if len(set(diameters)) > 1:
        raise KicadImportError(
            f"i fori hanno {len(set(diameters))} diametri "
            "distinti: il piano CNC usa un solo trapano — "
            "usa un solo diametro")
    if holes:
        hole_diameter_mm = diameters[0]
    else:
        # 0 fori: pcbgen._validate valida hole_diameter_mm anche con
        # holes vuoto (1.5..8.0 incondizionatamente), quindi serve un
        # valore in intervallo: default del dataclass 3.0 (trapano di
        # riferimento tool_drill_3, senza avviso aggiuntivo).
        hole_diameter_mm = 3.0

    if excluded_pads:
        warnings.append(
            f"{excluded_pads} pad su {layer} non inclusi (importa "
            "segmenti, archi e vias; per i pad usa l'export SVG manuale)")

    # 5. Tracce del layer scelto, nell'ordine del documento (segment e
    #    arc hanno (layer X) singolare; i via (layers ...) plurali).
    elems: List[str] = []
    for child in root:
        if not (isinstance(child, list) and child):
            continue
        tag = child[0]
        if tag in ("segment", "arc"):
            if _layer_of(child) != layer:
                continue
            if tag == "segment":
                pts: List[Point] = [shift(_coord(child, "start")),
                                    shift(_coord(child, "end"))]
            else:
                pts = _arc_points(shift(_coord(child, "start")),
                                  shift(_coord(child, "middle")),
                                  shift(_coord(child, "end")))
            elems.append(
                f'<path d="{_path_d(pts)}" stroke="{_TRACE_COLOR}" '
                'fill="none"/>')
        elif tag == "via":
            if layer not in _layers(child):
                continue
            pos = shift(_coord(child, "at"))
            size = _sub(child, "size")
            if size is None or len(size) < 2:
                raise KicadImportError(_S_EXPR_ERR)
            try:
                r = float(size[1]) / 2.0
            except (TypeError, ValueError) as exc:
                raise KicadImportError(_S_EXPR_ERR) from exc
            if r <= 0.0:
                continue
            elems.append(
                f'<circle cx="{_fmt(pos[0])}" cy="{_fmt(pos[1])}" '
                f'r="{_fmt(r)}" stroke="{_TRACE_COLOR}" fill="none"/>')
    zones = [c for c in root
             if isinstance(c, list) and c and c[0] == "zone"]
    if zones:
        warnings.append("zone (copper pour) non incluse nell'import")

    # 6. trace_svg generato (mm, Y verso l'alto, scala 1:1).
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width_mm:g}mm" height="{height_mm:g}mm" '
        f'viewBox="0 0 {width_mm:g} {height_mm:g}">'
    )
    if elems:
        svg += "\n" + "\n".join(elems) + "\n"
    svg += "</svg>"

    params = pcbgen.PcbParams(
        width_mm=width_mm,
        height_mm=height_mm,
        corner_radius_mm=corner_radius_mm,
        holes=tuple(holes),
        hole_diameter_mm=hole_diameter_mm,
        trace_svg=svg,
        test_pattern=False,
    )
    return params, warnings
