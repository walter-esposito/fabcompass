"""Pipeline CNC: import design -> toolpath (Move) -> G-code + preview.

Operazioni implementate: `profile` (contorno, offset parallelo del raggio
utensile; con ponticelli o tacche agli angoli interni il percorso viene
dalla maschera di cam.py), `pocket` (tasca svuotata, isole comprese),
`drill` (fori a beccate solo sui cerchi INTERNI al contorno, cioe' i fori;
i contorni esterni non vengono forati), `engrave_2d` (incisione sulla
linea) e `vcarve` (fresa a V che segue la larghezza delle forme). Vedi la
sezione «Tasche, fresa a V, ponticelli e tacche» piu' sotto.

Preview "dry run" (contratto additivo, backward compatible): ogni path della
preview ha `rapid` (True = a vuoto/G0). I paths rapid sono derivati dalla
STESSA sequenza di moves del G-code (single source of truth, _preview_paths),
non costruiti a parte: cosi' ogni G0 emesso ha il suo bordo nella preview
(consistenza G-code <-> preview). I paths di lavoro restano con gli stessi
punti di prima, con `rapid: False` esplicito; per i job CNC `laser_on` non
viene emesso (campo riservato al laser).

Limitazioni note:
- DXF: solo modelspace. Gli archi dentro le polilinee (bulge) diventano
  curve vere (_bulge_points, 2026-12-14; prima erano tratti dritti), come
  ARC, CIRCLE, SPLINE ed ELLIPSE.
- DXF: POLYLINE classici (pre-R2000) normalizzati come LWPOLYLINE (punti dai
  VERTEX, stesso ordine/chiusura; POLYLINE 3D/mesh ignorati).
- DXF e SVG: i tratti aperti che si toccano (es. rettangolo fatto di 4 LINE)
  vengono uniti in forme chiuse (load_shapes/_join_open).
- SVG: mappatura coordinate (y-down) da width/height + viewBox (unita' mm,
  cm, in, pt, pc, px); senza unita' leggibili 96 DPI (1 px = 25.4/96 mm),
  con avviso in preview.warnings se la scala non e' 1.0.
- Offset del contorno semplice: approssimazione a vertice (spigoli miter,
  limitati a MITER_LIMIT); tasche, fresa a V, ponticelli e tacche lavorano
  invece su una maschera fine (cam.py), robusta anche su forme complesse.
- G-code: il post-processor e' scelto dal profilo macchina (`postprocessor`);
  dialetto Makera/Smoothieware -> MakeraPost (dwell in secondi, M30, air assist
  M7), altrimenti GrblPost (vedi engine/app/services/cnc/).
- Preview: la posizione di partenza dei rapid e' l'origine (home); la
  posizione si propaga tra contorni e operazioni, cosi' i rapid intermedi
  partono dalla posizione reale della macchina (niente punti inventati).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ...models import MachineProfile, Operation, OperationType, Tool
from .makera_post import MakeraPost
from .postprocessor import GrblPost, Move

Point = Tuple[float, float]


CLOSE_TOL = 0.01      # mm: estremi piu' vicini di cosi' = stesso punto
MITER_LIMIT = 4.0     # offset: spigoli acuti limitati a 4x il raggio

class Shape(tuple):
    """Una forma = (punti senza il punto di chiusura duplicato, chiusa?).

    Si spacchetta come una coppia (pts, closed); in piu' porta `role`, il
    ruolo indicato dal colore della linea nel disegno (convenzione dei
    software laser, es. LightBurn): "cut" = rosso (ritaglio/taglio),
    "engrave" = blu (incisione), None = altri colori -> tutte le operazioni.
    """

    role: Optional[str]

    def __new__(cls, pts, closed, role: Optional[str] = None):
        obj = super().__new__(cls, (pts, closed))
        obj.role = role
        return obj


def role_of(shape) -> Optional[str]:
    return getattr(shape, "role", None)


def _role_from_rgb(r: int, g: int, b: int) -> Optional[str]:
    if r >= 180 and g <= 90 and b <= 90:
        return "cut"
    if b >= 180 and r <= 90 and g <= 140:
        return "engrave"
    return None


def load_contours(path: Path) -> List[List[Point]]:
    """Estrae contorni 2D (liste di punti (x,y)) da un file DXF o SVG."""
    return [pts for pts, _closed in _raw_shapes(path)]


def load_shapes(path: Path) -> List[Shape]:
    """Come load_contours ma conserva l'informazione chiuso/aperto e unisce
    i segmenti aperti che si toccano (es. rettangolo esportato come 4 LINE
    separate) in forme chiuse."""
    shapes: List[Shape] = []
    for raw in _raw_shapes(path):
        pts, closed = raw
        role = role_of(raw)
        pts = _dedupe(pts)
        if closed or (len(pts) > 2 and _same(pts[0], pts[-1])):
            if len(pts) > 1 and _same(pts[0], pts[-1]):
                pts = pts[:-1]
            if len(pts) >= 3:
                shapes.append(Shape(pts, True, role))
                continue
        if len(pts) >= 2:
            shapes.append(Shape(pts, False, role))
    return _join_open(shapes)


def _raw_shapes(path: Path) -> List[Shape]:
    name = path.name.lower()
    if name.endswith(".dxf"):
        return _from_dxf(path)
    if name.endswith(".svg"):
        return _from_svg(path)
    raise ValueError(f"formato non supportato: {name} (usa .dxf o .svg)")


def _same(a: Point, b: Point) -> bool:
    return math.hypot(a[0] - b[0], a[1] - b[1]) <= CLOSE_TOL


def _dedupe(pts: List[Point]) -> List[Point]:
    """Rimuove i punti consecutivi coincidenti."""
    out: List[Point] = []
    for p in pts:
        if not out or not _same(out[-1], p):
            out.append(p)
    return out


def _join_open(shapes: List[Shape]) -> List[Shape]:
    """Concatena le forme aperte con estremi coincidenti (anche invertite)
    e dello stesso ruolo; una catena che si richiude diventa chiusa."""
    closed = [s for s in shapes if s[1]]
    joined: List[Shape] = []
    for role in dict.fromkeys(role_of(s) for s in shapes if not s[1]):
        pending = [list(s[0]) for s in shapes if not s[1] and role_of(s) == role]
        joined.extend(_join_chains(pending, role))
    return closed + joined


def _join_chains(pending: List[List[Point]], role: Optional[str]) -> List[Shape]:
    joined: List[Shape] = []
    while pending:
        chain = pending.pop(0)
        grown = True
        while grown:
            grown = False
            for i, seg in enumerate(pending):
                if _same(chain[-1], seg[0]):
                    chain.extend(seg[1:])
                elif _same(chain[-1], seg[-1]):
                    chain.extend(reversed(seg[:-1]))
                elif _same(chain[0], seg[-1]):
                    chain[:0] = seg[:-1]
                elif _same(chain[0], seg[0]):
                    chain[:0] = list(reversed(seg[1:]))
                else:
                    continue
                pending.pop(i)
                grown = True
                break
        if len(chain) > 3 and _same(chain[0], chain[-1]):
            joined.append(Shape(chain[:-1], True, role))
        else:
            joined.append(Shape(chain, False, role))
    return joined


def _from_dxf(path: Path) -> List[Shape]:
    import ezdxf

    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    shapes: List[Shape] = []
    for e in msp:
        pts = _entity_points(e)
        if pts:
            shapes.append(Shape(pts, _entity_closed(e), _dxf_role(doc, e)))
    return shapes


def _dxf_role(doc, e) -> Optional[str]:
    layer_name = str(e.dxf.get("layer", "0"))
    upper = layer_name.upper()
    if any(k in upper for k in ("TAGLIO", "CUT")):
        return "cut"
    if any(k in upper for k in ("INCISIONE", "INCIDI", "ENGRAVE")):
        return "engrave"
    color = e.dxf.get("color", 256)
    if color == 256:  # BYLAYER
        layer = doc.layers.get(layer_name) if layer_name in doc.layers else None
        color = abs(layer.color) if layer is not None else 7
    return {1: "cut", 5: "engrave"}.get(color)


def _entity_closed(e) -> bool:
    t = e.dxftype()
    if t == "CIRCLE":
        return True
    if t == "LWPOLYLINE":
        return bool(e.closed)
    if t == "POLYLINE":
        return bool(e.is_closed)
    if t == "SPLINE":
        return bool(e.closed)
    if t == "ELLIPSE":
        span = (e.dxf.end_param - e.dxf.start_param) % (2 * math.pi)
        return span < 1e-6
    return False


def _entity_points(e) -> List[Point]:
    t = e.dxftype()
    if t == "LINE":
        return [(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)]
    if t == "LWPOLYLINE":
        if any(abs(p[0]) > 1e-9 for p in e.get_points(format="b")):
            return _bulge_points(e)
        return [(p[0], p[1]) for p in e.get_points(format="xy")]
    if t == "POLYLINE":
        # POLYLINE classici (pre-R2000, es. AC1009): i punti stanno nei
        # sub-entita' VERTEX; `get_points` esiste solo su LWPOLYLINE.
        # Stessa semantica del path LWP: 2D (x,y) per vertice, stesso
        # ordine; la chiusura e' gestita a valle da _profile_moves (chiude
        # il loop se primo != ultimo). POLYLINE 3D/mesh/face non sono
        # contorni 2D: scartati.
        if not e.is_2d_polyline:
            return []
        if any(abs(v.dxf.get("bulge", 0.0)) > 1e-9 for v in e.vertices):
            return _bulge_points(e)
        return [(p.x, p.y) for p in e.points()]
    if t == "ARC":
        return _arc_points(e.dxf.center.x, e.dxf.center.y, e.dxf.radius,
                           e.dxf.start_angle, e.dxf.end_angle)
    if t == "CIRCLE":
        return _arc_points(e.dxf.center.x, e.dxf.center.y, e.dxf.radius, 0.0, 360.0)
    if t in ("SPLINE", "ELLIPSE"):
        # curve libere (comuni negli export da Inkscape/Fusion): spezzate
        # con errore massimo 0.05 mm
        return [(p.x, p.y) for p in e.flattening(0.05)]
    return []


def _bulge_points(e) -> List[Point]:
    """Polilinea con archi (bulge != 0, es. rettangolo con gli angoli
    arrotondati esportato da un CAD): gli archi diventano curve vere,
    spezzate con errore massimo 0.05 mm come SPLINE ed ELLIPSE. Chiusa ->
    il percorso torna al primo punto (il doppione si toglie a valle)."""
    from ezdxf import path as dxf_path

    return [(p.x, p.y) for p in dxf_path.make_path(e).flattening(0.05)]


def _arc_points(cx: float, cy: float, r: float, a0: float, a1: float, n: int = 24) -> List[Point]:
    pts = []
    span = a1 - a0
    if span <= 0:
        span += 360.0
    for k in range(n + 1):
        a = math.radians(a0 + span * k / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


_SVG_UNIT_MM = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72.0,
                "pc": 25.4 / 6.0, "px": 25.4 / 96.0, "": 25.4 / 96.0}


def _svg_length_mm(value: Optional[str]) -> Optional[float]:
    import re

    if not value:
        return None
    m = re.fullmatch(r"\s*([0-9.]+)\s*([a-z%]*)\s*", value)
    if not m or m.group(2) == "%" or m.group(2) not in _SVG_UNIT_MM:
        return None
    return float(m.group(1)) * _SVG_UNIT_MM[m.group(2)]


def _svg_transform(path: Path) -> Tuple[float, float, float, float]:
    """(scala_x, scala_y, origine_x, altezza_mm) per portare le unita'
    utente SVG in mm con Y verso l'alto (SVG ha Y verso il basso).
    width/height con unita' + viewBox se presenti; altrimenti 96 DPI
    (standard CSS/Inkscape: 1 px = 25.4/96 mm)."""
    import xml.etree.ElementTree as ET

    root = ET.parse(str(path)).getroot()
    w_mm = _svg_length_mm(root.get("width"))
    h_mm = _svg_length_mm(root.get("height"))
    vb = root.get("viewBox") or root.get("viewbox")
    px = 25.4 / 96.0
    if vb:
        vx, vy, vw, vh = (float(v) for v in vb.replace(",", " ").split())
        sx = (w_mm / vw) if (w_mm and vw) else px
        sy = (h_mm / vh) if (h_mm and vh) else sx
        return sx, sy, vx, vy + vh
    return px, px, 0.0, (h_mm / px) if h_mm else 0.0


def _svg_scale_note(sx: float, sy: float) -> Optional[str]:
    """Avviso se l'SVG non e' 1:1 in mm: la scala e' stata applicata senza
    unita' mm esplicite (96 DPI) e le misure reali possono differire."""
    if abs(sx - 1.0) <= 1e-6 and abs(sy - 1.0) <= 1e-6:
        return None
    return (f"SVG: scala {sx:g} x {sy:g} invece di 1:1 (misure non in mm "
            "esplicite, convertite a 96 DPI): verifica le dimensioni reali")


_NAMED_COLORS = {"red": (255, 0, 0), "blue": (0, 0, 255)}


def _svg_role(attr: dict) -> Optional[str]:
    """Ruolo dal colore della linea (attributo stroke o style "stroke:")."""
    import re

    stroke = attr.get("stroke")
    style = attr.get("style") or ""
    m = re.search(r"stroke\s*:\s*([^;]+)", style)
    if m:
        stroke = m.group(1)
    if not stroke:
        return None
    stroke = stroke.strip().lower()
    if stroke in _NAMED_COLORS:
        return _role_from_rgb(*_NAMED_COLORS[stroke])
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", stroke)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return _role_from_rgb(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    m = re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", stroke)
    if m:
        return _role_from_rgb(*(int(x) for x in m.groups()))
    return None


def _from_svg(path: Path) -> List[Shape]:
    import svgpathtools

    paths, attrs = svgpathtools.svg2paths(str(path))
    try:
        sx, sy, ox, top = _svg_transform(path)
    except Exception:   # SVG senza attributi leggibili: 96 DPI, nessuna origine
        sx = sy = 25.4 / 96.0
        ox, top = 0.0, 0.0
    shapes: List[Shape] = []
    for cp, attr in zip(paths, attrs or [{}] * len(paths)):
        role = _svg_role(attr or {})
        # sottopercorsi separati (es. lettera "o" = due anelli)
        subpaths = cp.continuous_subpaths() if hasattr(cp, "continuous_subpaths") else [cp]
        for sub in subpaths:
            segs = list(sub)
            if not segs:
                continue
            pts: List[Point] = []
            first = segs[0].point(0.0)
            pts.append(((first.real - ox) * sx, (top - first.imag) * sy))
            for seg in segs:
                vals = [seg.point(i / 10.0) for i in range(1, 11)]
                pts.extend(((v.real - ox) * sx, (top - v.imag) * sy) for v in vals)
            if len(pts) >= 2:
                closed = bool(getattr(sub, "isclosed", lambda: False)())
                shapes.append(Shape(pts, closed, role))
    return shapes


def _signed_area(points: List[Point]) -> float:
    s = 0.0
    n = len(points)
    for i in range(n):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return s / 2.0


def _edge_normal(a: Point, b: Point) -> Point:
    """Normale unitaria "destra" del lato a->b (esterna per winding CCW)."""
    tx, ty = b[0] - a[0], b[1] - a[1]
    ln = math.hypot(tx, ty) or 1.0
    return ty / ln, -tx / ln


def offset_contour(points: List[Point], radius: float, direction: Optional[float] = None) -> List[Point]:
    """Offset parallelo del contorno chiuso, con spigoli a spigolo vivo
    (miter): ogni LATO si sposta esattamente di `radius` (per un quadrato
    gli spigoli si spostano di radius*sqrt(2)). Spigoli molto acuti limitati
    a MITER_LIMIT*radius.

    `direction=None` -> offset esterno rispetto al winding del contorno
    (taglio esterno); il segno opposto offsetta verso l'interno (fori).
    """
    pts = _dedupe(list(points))
    if len(pts) > 1 and _same(pts[0], pts[-1]):
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        return list(points)
    if direction is None:
        direction = 1.0 if _signed_area(pts) >= 0 else -1.0
    out: List[Point] = []
    for idx, (x, y) in enumerate(pts):
        n1 = _edge_normal(pts[idx - 1], pts[idx])
        n2 = _edge_normal(pts[idx], pts[(idx + 1) % n])
        bx, by = n1[0] + n2[0], n1[1] + n2[1]
        bl = math.hypot(bx, by)
        if bl < 1e-9:                 # inversione di 180 gradi
            bx, by, scale = n1[0], n1[1], 1.0
        else:
            bx, by = bx / bl, by / bl
            cos_half = bx * n1[0] + by * n1[1]
            scale = 1.0 / max(cos_half, 1.0 / MITER_LIMIT)
        k = direction * radius * scale
        out.append((x + k * bx, y + k * by))
    return out


def _point_in_polygon(p: Point, poly: List[Point]) -> bool:
    x, y = p
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            if x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
    return inside


def _hole_flags(shapes: List[Shape]) -> List[bool]:
    """True per le forme chiuse contenute in un numero dispari di altre
    forme chiuse (foro in una piastra; un'isola dentro un foro torna
    "esterna")."""
    closed = [(i, pts) for i, (pts, c) in enumerate(shapes) if c]
    flags = [False] * len(shapes)
    for i, pts in closed:
        depth = sum(
            1 for j, other in closed
            if j != i and abs(_signed_area(other)) > abs(_signed_area(pts))
            and _point_in_polygon(pts[0], other)
        )
        flags[i] = depth % 2 == 1
    return flags


def _circle_of(pts: List[Point]) -> Optional[Tuple[float, float, float]]:
    """(cx, cy, diametro) se la forma chiusa e' (quasi) un cerchio."""
    if len(pts) < 8:
        return None
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    radii = [math.hypot(p[0] - cx, p[1] - cy) for p in pts]
    r = sum(radii) / len(radii)
    if r <= 0 or (max(radii) - min(radii)) > 0.03 * r + 0.01:
        return None
    return cx, cy, 2 * r


def _seg_dist(p: Point, a: Point, b: Point) -> float:
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    ll = dx * dx + dy * dy
    t = 0.0 if ll == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / ll))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _collapsed(original: List[Point], offset: List[Point], radius: float) -> bool:
    """Offset interno degenerato (fresa piu' grande del foro): un punto del
    percorso cade fuori dal foro o piu' vicino di `radius` al suo bordo.
    (Il segno dell'area non basta: un cerchio offsettato oltre il centro
    torna un cerchio piu' piccolo con lo stesso verso.)"""
    n = len(original)
    for p in offset:
        if not _point_in_polygon(p, original):
            return True
        d = min(_seg_dist(p, original[i], original[(i + 1) % n]) for i in range(n))
        if d < radius * 0.98:
            return True
    return False


def depth_levels(depth: float, stepdown: float) -> List[float]:
    """Profondita' (positive, crescenti) delle passate: passate uguali,
    ciascuna <= stepdown; stepdown 0 (o >= depth) = passata unica."""
    depth = abs(depth)
    if stepdown <= 0 or stepdown >= depth:
        return [depth]
    n = math.ceil(depth / stepdown - 1e-9)
    return [round(depth * k / n, 4) for k in range(1, n + 1)]


def _path_moves(label: str, pts: List[Point], closed: bool, levels: List[float],
                feed: float, plunge: float, clear_z: float, rpm: int) -> List[Move]:
    """Percorso a passate successive. Chiuso: si riscende nel punto di
    partenza a ogni passata. Aperto: le passate vanno avanti e indietro
    (niente risalite inutili)."""
    if len(pts) < 2:
        return []
    route = list(pts) + ([pts[0]] if closed else [])
    mvs: List[Move] = [
        Move(comment=label),
        Move(m="M3", s=rpm),
        Move(g="G0", x=route[0][0], y=route[0][1], z=clear_z),
    ]
    for k, level in enumerate(levels):
        if len(levels) > 1:
            mvs.append(Move(comment=f"passata {k + 1}/{len(levels)} a Z-{level:g}"))
        mvs.append(Move(g="G1", z=-level, f=plunge))
        for (x, y) in route[1:]:
            mvs.append(Move(g="G1", x=x, y=y, f=feed))
        if not closed:
            route.reverse()
    mvs.append(Move(g="G0", z=clear_z))
    return mvs


def _drill_moves(centers: List[Point], levels: List[float], plunge: float,
                 clear_z: float, rpm: int) -> List[Move]:
    """Foratura a beccate (peck) portabile: scende a passi e risale a
    Z+0.5 tra un passo e l'altro per scaricare il truciolo (niente G83:
    non tutti i firmware lo gestiscono allo stesso modo)."""
    mvs: List[Move] = [Move(comment="op: drill"), Move(m="M3", s=rpm)]
    for (x, y) in centers:
        mvs.append(Move(g="G0", x=x, y=y, z=clear_z))
        for level in levels:
            mvs.append(Move(g="G1", z=-level, f=plunge))
            mvs.append(Move(g="G0", z=0.5))
        mvs.append(Move(g="G0", z=clear_z))
    return mvs




def _preview_paths(moves: List[Move], op_type: str, tool_id: str,
                   pos0: Optional[List[float]] = None,
                   laser_on_value: Optional[bool] = None) -> Tuple[List[dict], List[dict], List[float]]:
    """Deriva i paths di preview dalla STESSA sequenza di moves del G-code.

    Single source of truth (stile "dry run"): la preview non viene costruita
    a parte dai contorni ma passeggiando la lista di moves, cosi' G-code e
    preview restano coerenti per costruzione:
    - ogni run di G0 diventa un path {"type": "rapid", "rapid": True} con un
      vertice per G0: ogni G0 emesso nel G-code ha il suo bordo in questi
      paths (consistenza G-code <-> preview). Scelta di design: i rapid
      consecutivi (es. retract + entry tra due contorni, anche separati da
      M/commenti, che non sono movimenti) restano RAGGRUPPATI in un solo
      path: visivamente pulito (una linea per ogni tratto a vuoto) e nessun
      G0 perduto.
    - ogni run di G1 con coordinate XY (taglio) diventa un path di lavoro
      con rapid: False e gli stessi punti della preview precedente.
    - i G1 a solo Z (plunge) non producono segmenti (il path di lavoro resta
      il contorno a z di taglio) ma aggiornano la posizione e chiudono il run
      aperto.
    - `laser_on_value` (solo job laser): work paths -> laser_on True, rapid
      -> False; se None (CNC) il campo non viene emesso.
    - la posizione si propaga tra le chiamate (pos0 -> posizione finale)
      cosi' i rapid tra contorni/operazioni partono dalla posizione reale
      della macchina; con pos0=None si parte da home (origine).

    Ritorna (work_paths, rapid_paths, posizione_finale).
    """
    work: List[dict] = []
    rapid: List[dict] = []
    pos = list(pos0) if pos0 is not None else [0.0, 0.0, 0.0]
    run_pts: Optional[List[List[float]]] = None
    run_kind: Optional[str] = None

    def r3(v: float) -> float:
        return round(v, 3)

    def apply(mv: Move) -> List[float]:
        # Posizione assoluta dopo il move (gli assi non menzionati restano).
        return [
            r3(mv.x if mv.x is not None else pos[0]),
            r3(mv.y if mv.y is not None else pos[1]),
            r3(mv.z if mv.z is not None else pos[2]),
        ]

    def close_run() -> None:
        nonlocal run_pts, run_kind
        if run_pts is not None and len(run_pts) >= 2:
            p: dict = {
                # work path: type = operazione (backward compat con la
                # preview precedente); rapid path: type "rapid".
                "type": op_type if run_kind == "work" else "rapid",
                "tool": tool_id,
                "points": run_pts,
                "rapid": run_kind == "rapid",
            }
            if laser_on_value is not None:
                # Solo job laser: lavoro -> laser_on True, rapid -> False.
                p["laser_on"] = laser_on_value if run_kind == "work" else False
            (work if run_kind == "work" else rapid).append(p)
        run_pts = None
        run_kind = None

    for mv in moves:
        if mv.g == "G0":
            if run_kind != "rapid":
                close_run()
                run_pts, run_kind = [list(pos)], "rapid"
            np = apply(mv)
            run_pts.append(np)
            pos = np
        elif mv.g == "G1" and (mv.x is not None or mv.y is not None):
            if run_kind != "work":
                close_run()
                run_pts, run_kind = [list(pos)], "work"
            np = apply(mv)
            run_pts.append(np)
            pos = np
        elif mv.g == "G1" and mv.z is not None:
            # G1 a solo Z (plunge CNC): aggiorna la posizione e chiude il run
            # aperto: il path di lavoro ripartira' dalla nuova z.
            pos = [pos[0], pos[1], r3(mv.z)]
            close_run()
        # M/dwell/commento: nessun movimento -> il run eventuale continua.
    close_run()
    return work, rapid, pos


def _estimate_minutes(moves: List[Move], default_feed: float = 3000.0,
                      use_3d: bool = False) -> float:
    """Stima il tempo macchina (contratto est_time_min) dai moves.

    Estensione retro-compatibile: con i valori di default il comportamento
    e' identico a quello precedente (CNC/laser invariati).
    - default_feed: feed (mm/min) usato quando il move non specifica F
      (default 3000; il parser FDM passa 6000);
    - use_3d: distanza 3D (X, Y e Z) invece della 2D XY, e i moves a solo
      Z contano (usato dal parser FDM: il cambio layer avviene su Z).

    Ogni move contribuisce d / f: d in mm, f in mm/min, quindi il
    quoziente e' gia' in MINUTI (nessun moltiplicatore).
    """
    total = 0.0
    last: Optional[Tuple[float, ...]] = None
    for mv in moves:
        if mv.g in ("G0", "G1") and (
            mv.x is not None or mv.y is not None
            or (use_3d and mv.z is not None)
        ):
            pt = (mv.x or 0.0, mv.y or 0.0)
            if use_3d:
                pt = pt + (mv.z or 0.0,)
            if last is not None:
                d = math.dist(pt, last)
                f = mv.f if mv.f else default_feed
                total += d / f
            last = pt
    return round(total, 2)


def _select_postprocessor(m: dict):
    """Seleziona il post-processor in base al profilo macchina (dialetto G-code)."""
    pp = str(m.get("postprocessor") or m.get("gcode_dialect") or "").lower()
    if "makera" in pp or "smoothie" in pp:
        return MakeraPost(m)
    return GrblPost(m)



# ---------------------------------------------------------------------------
# Tasche, fresa a V, ponticelli e tacche (2026-11-21): le forme del disegno
# diventano una maschera fine (pari-dispari: le forme dentro le forme sono
# isole) e si lavora con services/cnc/cam.py.


def _raster_of(shapes: List[Shape], pad: float):
    """(tela, maschera pari-dispari delle forme chiuse, cx, cy): la tela e'
    centrata sul disegno, cx/cy riportano alle coordinate del disegno."""
    from ..fdm.signs3d import Canvas
    pts = [p for s in shapes for p in s[0]]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    cell = round(min(0.12, max(0.04, max(w, h) / 2600.0)), 3)
    cv = Canvas(w, h, cell, margin=pad + 4)
    mask = cv.blank()
    for s in shapes:
        if s[1] and len(s[0]) >= 3:
            mask ^= cv.polygon([(x - cx, y - cy) for x, y in s[0]])
    return cv, mask, cx, cy


def _cam_cut(op: Operation, tool: Tool, feed: float, plunge: float, rpm: int):
    from . import cam
    return cam.Cut(feed=feed, plunge=plunge, rpm=rpm,
                   stepdown=op.stepdown or 0.0, clear_z=op.clear_z)


DEFAULT_DEPTH = {"profile": 3.0, "engrave_2d": 0.5, "drill": 3.0, "pocket": 2.0, "vcarve": 3.0}


def _translate(shapes: List[Shape], dx: float, dy: float) -> List[Shape]:
    return [Shape([(x + dx, y + dy) for (x, y) in s[0]], s[1], role_of(s)) for s in shapes]


def _bbox(points: List[Point]) -> Optional[Dict[str, float]]:
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return {
        "min_x": round(min(xs), 3), "min_y": round(min(ys), 3),
        "max_x": round(max(xs), 3), "max_y": round(max(ys), 3),
        "width": round(max(xs) - min(xs), 3), "height": round(max(ys) - min(ys), 3),
    }


def align_bottom_left(shapes: List[Shape], margin: float) -> List[Shape]:
    """Sposta il disegno con l'angolo in basso a sinistra a (margin, margin):
    X0 Y0 della macchina = angolo del materiale."""
    box = _bbox([p for pts, _c in shapes for p in pts])
    if not box:
        return shapes
    return _translate(shapes, margin - box["min_x"], margin - box["min_y"])


def material_warnings(material: Optional[dict], warnings: List[str]) -> None:
    if material and material.get("safe") is False:
        warnings.append(
            f"Materiale '{material.get('name')}' segnato come NON sicuro: "
            f"{material.get('notes') or 'verifica prima di lavorarlo'}"
        )


def path_bounds_warnings(moves: List[Move], bed: dict,
                         warnings: List[str]) -> Optional[Dict[str, float]]:
    """Ingombro XY del percorso + avvisi (coordinate negative, fuori piano)."""
    bounds = _bbox([(mv.x, mv.y) for mv in moves if mv.x is not None and mv.y is not None])
    if bounds:
        if bounds["min_x"] < -0.01 or bounds["min_y"] < -0.01:
            warnings.append(
                "Il percorso ha coordinate negative (esce a sinistra/sotto lo zero): "
                "scegli 'Origine: angolo in basso a sinistra' o sposta il disegno nel CAD"
            )
        bx, by = float(bed.get("x") or 0), float(bed.get("y") or 0)
        if (bx and bounds["max_x"] > bx) or (by and bounds["max_y"] > by):
            warnings.append(
                f"Il percorso ({bounds['max_x']:g} x {bounds['max_y']:g} mm) esce dall'area "
                f"di lavoro della macchina ({bx:g} x {by:g} mm)"
            )
    return bounds


def generate(design_path: Path, machine: MachineProfile, operations: List[Operation],
             tools: Dict[str, Tool], *, material: Optional[dict] = None,
             origin: str = "design") -> dict:
    """Genera G-code + preview per le operazioni CNC su un design 2D.

    G-code e preview derivano dalla STESSA sequenza di moves (single source
    of truth): i work paths vengono prima, i rapid paths (a vuoto,
    rapid: True) dopo.

    - profile: taglio lungo il contorno con compensazione del raggio
      fresa: forme esterne fuori dalla linea, fori dentro (il pezzo e i
      fori restano della misura del disegno). Forme aperte: seguite sulla
      linea, con avviso.
    - engrave_2d: incisione sulla linea (nessun offset), poco profonda.
    - drill: foratura a beccate al centro dei cerchi INTERNI al contorno
      (i fori): i contorni esterni non vengono forati.
    - pocket: tasca ad anelli dall'interno verso la parete (isole comprese).
    - vcarve: fresa a V che segue la larghezza delle forme.
    - profile con tabs/dogbone: percorso dalla maschera (cam.py).
    Ogni operazione rispetta depth/stepdown (passate multiple) e feed.
    origin="bottom_left": il disegno viene spostato in modo che il
    percorso parta ~1 mm dentro l'angolo in basso a sinistra del grezzo
    (X0 Y0 = angolo del materiale), invece delle coordinate del CAD.

    preview.warnings: avvisi in italiano (fuori piano, materiale non
    sicuro, fresa troppo grande per un foro, ...); preview.bounds:
    ingombro XY del percorso; preview.design_size: misure del disegno.
    """
    m = machine.model_dump()
    shapes = load_shapes(design_path)
    if not shapes:
        raise ValueError("nessun contorno 2D trovato nel file (usa DXF/SVG con contorni chiusi)")

    warnings: List[str] = []
    if design_path.suffix.lower() == ".svg":
        # La scala SVG e' gia' applicata da load_shapes; se non e' 1:1 in
        # mm (unita' non leggibili -> 96 DPI) l'avviso va in preview.
        try:
            sx, sy, _ox, _top = _svg_transform(design_path)
        except Exception:
            sx = sy = 25.4 / 96.0
        note = _svg_scale_note(sx, sy)
        if note:
            warnings.append(note)
    design_box = _bbox([p for pts, _c in shapes for p in pts])
    if origin == "bottom_left":
        max_r = max(
            ((tools[op.tool_id].diameter if op.tool_id in tools else 3.0) / 2.0
             for op in operations),
            default=1.5,
        )
        shapes = align_bottom_left(shapes, max_r + 1.0)

    # Colori delle linee: rosse = solo ritaglio/fori, blu = solo
    # incisione, altre = tutte le operazioni (vedi Shape.role).
    cut_shapes = [s for s in shapes if role_of(s) != "engrave"]
    engrave_shapes = [s for s in shapes if role_of(s) != "cut"]
    holes = _hole_flags(cut_shapes)
    open_count = sum(1 for _p, c in cut_shapes if not c)
    max_rpm = int(m.get("spindle", {}).get("max_rpm", 10000) or 10000)
    max_feed = float((m.get("limits") or {}).get("max_feed") or 0)
    bed = m.get("bed") or {}
    bed_z = float(bed.get("z") or 0)
    op_types = {op.type for op in operations}
    drill_tool = next(
        (tools.get(op.tool_id) for op in operations if op.type == OperationType.DRILL), None
    )

    material_warnings(material, warnings)

    moves: List[Move] = []
    work_paths: List[dict] = []
    rapid_paths: List[dict] = []
    pos: Optional[List[float]] = None   # None = prima op: partenza da home (origine)
    # Feed preferenziale del materiale (chiavi "profile"/"engrave"/"drill"):
    # usato quando l'operazione non specifica un feed proprio.
    material_feeds = (material or {}).get("feeds") or {}

    for idx, op in enumerate(operations):
        tool = tools.get(op.tool_id) or Tool(id=op.tool_id, name=op.tool_id, diameter=3.0)
        rpm = min(int(tool.max_rpm), max_rpm)
        kind = op.type.value
        depth = op.depth if (op.depth and op.depth > 0) else DEFAULT_DEPTH.get(kind, 3.0)
        levels = depth_levels(depth, op.stepdown or 0.0)
        feed_key = {"engrave_2d": "engrave", "vcarve": "engrave"}.get(kind, kind)
        feed = op.feed if op.feed else float(
            material_feeds.get(feed_key)
            or tool.feeds.get(feed_key) or tool.feeds.get("profile") or 1000.0
        )
        if max_feed and feed > max_feed:
            warnings.append(
                f"{kind}: avanzamento {feed:g} mm/min oltre il limite della macchina, "
                f"ridotto a {max_feed:g}"
            )
            feed = max_feed
        plunge = float(tool.feeds.get("plunge") or min(feed, 300.0))
        if bed_z and depth > bed_z:
            warnings.append(
                f"{kind}: profondità {depth:g} mm oltre la corsa Z della macchina ({bed_z:g} mm)"
            )
        max_sd = float((material or {}).get("max_stepdown") or 0)
        if max_sd and op.type in (OperationType.PROFILE, OperationType.POCKET) and                 max(levels[0], *(b - a for a, b in zip(levels, levels[1:]))) > max_sd + 1e-6:
            warnings.append(
                f"{kind}: passate più profonde di {max_sd:g} mm, il massimo consigliato per "
                f"{material.get('name')}: rischi di rompere la fresa"
            )
        if material and material.get("thickness") and depth > float(material["thickness"]) + 1.0:
            warnings.append(
                f"{kind}: profondità {depth:g} mm molto oltre lo spessore del materiale "
                f"({float(material['thickness']):g} mm): rischi di fresare il piano"
            )

        op_moves: List[Move] = []
        if op.type == OperationType.PROFILE and (op.tabs or op.dogbone):
            from . import cam
            closed = [s for s in cut_shapes if s[1]]
            # i fori piccoli li fa l'operazione drill: restano pieni
            keep = []
            for s, hole in zip(cut_shapes, holes):
                c = _circle_of(s[0]) if (s[1] and hole) else None
                if c and drill_tool is not None and c[2] <= drill_tool.diameter + 0.5:
                    continue
                keep.append(s)
            closed = [s for s in keep if s[1]]
            if closed:
                cv, part, cx, cy = _raster_of(closed, tool.diameter * 2)
                notes: List[str] = []
                lps = cam.profile_loops(part, cv, tool.diameter / 2.0, dogbone=op.dogbone, notes=notes)
                warnings.extend(notes)
                th = float((material or {}).get("thickness") or depth)
                tabs = cam.Tabs(width=3.0 if th < 8 else 4.0, height=min(1.2, max(0.6, th * 0.25))) \
                    if op.tabs else None
                pm = cam.profile_moves(lps, depth, _cam_cut(op, tool, feed, plunge, rpm), tabs,
                                       tool.diameter, "op: profile")
                op_moves.extend([Move(m="M3", s=rpm)] + cam.shift_moves(pm, cx, cy))
            for (pts, closed_) in keep:
                if not closed_:
                    op_moves.extend(_path_moves("op: profile (linea aperta)", pts, False,
                                                levels, feed, plunge, op.clear_z, rpm))
        elif op.type in (OperationType.POCKET, OperationType.VCARVE):
            from . import cam
            closed = [s for s in engrave_shapes if s[1]]
            if OperationType.PROFILE in op_types and len(closed) > 1:
                # con il ritaglio i contorni piu' esterni sono il bordo del
                # pezzo: si svuota/incide solo cio' che sta dentro
                inner = [s for s in closed
                         if any(o is not s and abs(_signed_area(o[0])) > abs(_signed_area(s[0]))
                                and _point_in_polygon(s[0][0], o[0]) for o in closed)]
                if inner:
                    closed = inner
            if not closed:
                warnings.append(f"{kind}: servono forme chiuse (contorni) nel disegno")
            else:
                cv, region, cx, cy = _raster_of(closed, tool.diameter)
                cut = _cam_cut(op, tool, feed, plunge, rpm)
                if op.type == OperationType.POCKET:
                    step = op.stepover or round(tool.diameter * 0.4, 3)
                    plan = cam.pocket_plan(region, cv, tool.diameter / 2.0, step)
                    if not plan.rings:
                        warnings.append(f"pocket: forme più strette della fresa ({tool.diameter:g} mm): "
                                        "nessuna tasca")
                    else:
                        pm = cam.pocket_moves(plan, cv, depth, cut, tool.diameter, "op: pocket")
                        op_moves.extend([Move(m="M3", s=rpm)] + cam.shift_moves(pm, cx, cy))
                        if plan.uncut_mm2 > 2:
                            warnings.append(
                                f"pocket: {plan.uncut_mm2:.0f} mm² negli angoli e nelle parti strette "
                                f"restano pieni (la fresa da {tool.diameter:g} mm non ci entra)")
                else:
                    angle = float(tool.angle or 60.0)
                    if tool.type != "vbit":
                        warnings.append("vcarve: serve una fresa a V (punta conica)")
                    segs, info = cam.vcarve_segments(region, cv, angle, depth)
                    pm = cam.vcarve_moves(segs, cut, "op: vcarve")
                    op_moves.extend([Move(m="M3", s=rpm)] + cam.shift_moves(pm, cx, cy))
                    if info["flat"]:
                        warnings.append(
                            f"vcarve: le parti larghe si fermano a {depth:g} mm e il fondo si fa a "
                            "passate fitte (più lento): con forme più sottili o una V più aperta si "
                            "fa prima")
        elif op.type == OperationType.PROFILE:
            radius = tool.diameter / 2.0
            skipped = 0
            for (pts, closed), hole in zip(cut_shapes, holes):
                if not closed:
                    op_moves.extend(_path_moves("op: profile (linea aperta)", pts, False,
                                                levels, feed, plunge, op.clear_z, rpm))
                    continue
                circle = _circle_of(pts)
                if (hole and circle and drill_tool is not None
                        and circle[2] <= drill_tool.diameter + 0.5):
                    continue    # foro piccolo: lo fa l'operazione drill
                if hole:
                    outward = 1.0 if _signed_area(pts) >= 0 else -1.0
                    center = offset_contour(pts, radius, direction=-outward)
                    if _collapsed(pts, center, radius):
                        skipped += 1
                        continue
                else:
                    center = offset_contour(pts, radius)
                op_moves.extend(_path_moves("op: profile", center, True,
                                            levels, feed, plunge, op.clear_z, rpm))
            if skipped:
                warnings.append(
                    f"profile: {skipped} foro/i più piccoli della fresa ({tool.diameter:g} mm) "
                    "saltati: usa una fresa più piccola o l'operazione 'Fori'"
                )
        elif op.type == OperationType.ENGRAVE_2D:
            for pts, closed in engrave_shapes:
                op_moves.extend(_path_moves("op: engrave_2d", pts, closed,
                                            levels, feed, plunge, op.clear_z, rpm))
        elif op.type == OperationType.DRILL:
            # Solo i cerchi INTERNI al contorno (flag foro): il contorno
            # esterno non viene forato (es. basetta rotonda senza fori).
            circles = [c for (pts, closed), hole in zip(cut_shapes, holes)
                       if closed and hole
                       for c in [_circle_of(pts)] if c]
            if not circles:
                warnings.append("drill: nessun cerchio nel disegno, nessun foro generato")
            else:
                off = [c for c in circles if abs(c[2] - tool.diameter) > 0.001]
                if off:
                    warnings.append(
                        f"drill: {len(off)} cerchio/i di diametro diverso dalla punta "
                        f"({tool.diameter:g} mm): il foro verrà del diametro della punta"
                    )
                op_moves.extend(_drill_moves([(c[0], c[1]) for c in circles],
                                             levels, plunge, op.clear_z, rpm))
        else:
            warnings.append(
                f"{kind}: operazione non ancora disponibile, nessun movimento generato"
            )
            moves.append(Move(comment=f"{kind}: non ancora disponibile"))
            work_paths.append({"type": kind, "tool": tool.id, "points": [],
                               "note": "not implemented"})

        if op_moves:
            if idx > 0:
                op_moves.insert(0, Move(tool=tool.name))   # cambio utensile manuale
            moves.extend(op_moves)
            wp, rp, pos = _preview_paths(op_moves, kind, tool.id, pos0=pos)
            work_paths.extend(wp)
            rapid_paths.extend(rp)
        if idx < len(operations) - 1:
            moves.append(Move(m="M5"))   # mandrino off tra operazioni (cambio utensile manuale)

    if open_count and OperationType.PROFILE in op_types:
        warnings.append(
            f"{open_count} linea/e aperta/e nel disegno: tagliate sulla linea senza "
            "compensare la fresa (per ritagliare una forma il contorno deve essere chiuso)"
        )

    bounds = path_bounds_warnings(moves, bed, warnings)

    gcode = _select_postprocessor(m).to_gcode(moves)
    preview = {
        "unit": "mm",
        "machine_id": machine.id,
        "paths": work_paths + rapid_paths,
        "est_time_min": _estimate_minutes(moves),
        "bounds": bounds,
        "design_size": {"width": design_box["width"], "height": design_box["height"]},
        "warnings": warnings,
    }
    return {"gcode": gcode, "preview": preview}
