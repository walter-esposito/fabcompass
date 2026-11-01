"""Pipeline CNC: import design -> toolpath (Move) -> G-code + preview.

MVP: operazione `profile` (contorno) completamente implementata con offset
parallelo del raggio utensile. `pocket`/`drill`/`engrave` sono stub (emettono
un commento e non producono movimenti non validati) da completare in fase 1.

Preview "dry run" (contratto additivo, backward compatible): ogni path della
preview ha `rapid` (True = a vuoto/G0). I paths rapid sono derivati dalla
STESSA sequenza di moves del G-code (single source of truth, _preview_paths),
non costruiti a parte: cosi' ogni G0 emesso ha il suo bordo nella preview
(consistenza G-code <-> preview). I paths di lavoro restano con gli stessi
punti di prima, con `rapid: False` esplicito; per i job CNC `laser_on` non
viene emesso (campo riservato al laser).

Limitazioni scaffold da documentare:
- DXF: bulge/archi delle polilinee approssimati a segmenti (il bulge viene
  ignorato: i vertici sono uniti a corde); solo modelspace.
- DXF: POLYLINE classici (pre-R2000) normalizzati come LWPOLYLINE (punti dai
  VERTEX, stesso ordine/chiusura; POLYLINE 3D/mesh ignorati).
- DXF: entita' LINE separate NON vengono fuse in anelli chiusi; per profili
  chiusi usa LWPOLYLINE (fusore di segmenti -> fase 1).
- SVG: la mappatura di coordinate (y-down, DPI->mm) e' un TODO; usa DXF (mm).
- Offset del contorno: approssimazione a vertice (spigoli miter); per offset
  robusti su geometrie complesse usare pymill (fase 1).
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


def load_contours(path: Path) -> List[List[Point]]:
    """Estrae contorni 2D (liste di punti (x,y)) da un file DXF o SVG."""
    name = path.name.lower()
    if name.endswith(".dxf"):
        return _from_dxf(path)
    if name.endswith(".svg"):
        return _from_svg(path)
    raise ValueError(f"formato non supportato: {name} (usa .dxf o .svg)")


def _from_dxf(path: Path) -> List[List[Point]]:
    import ezdxf

    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    contours: List[List[Point]] = []
    for e in msp:
        pts = _entity_points(e)
        if pts:
            contours.append(pts)
    return contours


def _entity_points(e) -> List[Point]:
    t = e.dxftype()
    if t == "LINE":
        return [(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)]
    if t == "LWPOLYLINE":
        return [(p[0], p[1]) for p in e.get_points(format="xy")]
    if t == "POLYLINE":
        # POLYLINE classici (pre-R2000, es. AC1009): i punti stanno nei
        # sub-entita' VERTEX; `get_points` esiste solo su LWPOLYLINE.
        # Stessa semantica del path LWP: 2D (x,y) per vertice, stesso
        # ordine; la chiusura e' gestita a valle da _profile_moves (chiude
        # il loop se primo != ultimo) e il bulge viene IGNORATO esattamente
        # come su LWPOLYLINE (limitazione nota). POLYLINE 3D/mesh/face non
        # sono contorni 2D: scartati.
        if not e.is_2d_polyline:
            return []
        return [(p.x, p.y) for p in e.points()]
    if t == "ARC":
        return _arc_points(e.dxf.center.x, e.dxf.center.y, e.dxf.radius,
                           e.dxf.start_angle, e.dxf.end_angle)
    if t == "CIRCLE":
        return _arc_points(e.dxf.center.x, e.dxf.center.y, e.dxf.radius, 0.0, 360.0)
    return []


def _arc_points(cx: float, cy: float, r: float, a0: float, a1: float, n: int = 24) -> List[Point]:
    pts = []
    span = a1 - a0
    if span <= 0:
        span += 360.0
    for k in range(n + 1):
        a = math.radians(a0 + span * k / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _from_svg(path: Path) -> List[List[Point]]:
    import svgpathtools

    paths, _ = svgpathtools.svg2paths(str(path))
    contours: List[List[Point]] = []
    for cp in paths:
        pts: List[Point] = []
        segs = cp.segments() if hasattr(cp, "segments") else list(cp)
        for seg in segs:
            vals = [seg.point(i / 10.0) for i in range(1, 11)]
            pts.extend((v.real, v.imag) for v in vals)
        if len(pts) >= 2:
            contours.append(pts)
    return contours


def _signed_area(points: List[Point]) -> float:
    s = 0.0
    n = len(points)
    for i in range(n):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return s / 2.0


def offset_contour(points: List[Point], radius: float, direction: Optional[float] = None) -> List[Point]:
    """Offset parallelo del contorno (approssimazione a vertice).

    `direction=None` -> offset esterno rispetto al winding del contorno
    (corretto per un taglio profilo). Per offset robusti su geometrie complesse
    usare pymill (fase 1).
    """
    n = len(points)
    if n < 3:
        return list(points)
    if direction is None:
        direction = 1.0 if _signed_area(points) >= 0 else -1.0
    out: List[Point] = []
    for idx, (x, y) in enumerate(points):
        px, py = points[(idx - 1) % n]
        nx, ny = points[(idx + 1) % n]
        tx, ty = nx - px, ny - py
        ln = math.hypot(tx, ty) or 1.0
        # normale "destra" rispetto al tangente (outward per winding CCW)
        ux, uy = ty / ln, -tx / ln
        out.append((x + direction * radius * ux, y + direction * radius * uy))
    return out


def _profile_moves(contour: List[Point], tool: Tool, op: Operation, rpm: int, depth: float) -> List[Move]:
    """Sequenza di moves per un contorno di taglio (single source of truth).

    G-code e preview nascono dalla STESSA lista di moves: qui si costruisce
    solo la sequenza (G0 = a vuoto, G1 = lavoro); la preview la deriva
    _preview_paths (vedi sotto), non dai contorni.
    """
    radius = tool.diameter / 2.0
    center = offset_contour(contour, radius)
    if len(center) < 2:
        return []
    cut_z = -abs(depth)
    clear_z = op.clear_z
    feed = op.feed if op.feed else float(tool.feeds.get("profile", 1000.0))
    plunge_feed = min(feed, 500.0)
    pts = list(center)
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    mvs: List[Move] = [
        Move(comment="op: profile"),
        Move(m="M3", s=rpm),
        Move(g="G0", x=pts[0][0], y=pts[0][1], z=clear_z),
        Move(g="G1", z=cut_z, f=plunge_feed),
    ]
    for (x, y) in pts[1:]:
        mvs.append(Move(g="G1", x=x, y=y, f=feed))
    mvs.append(Move(g="G0", z=clear_z))
    # NOTA: il mandrino off finale (M5) e' emesso dal post-processor (tail); tra
    # operazioni generate() lo aggiunge per il cambio utensile manuale.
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


def generate(design_path: Path, machine: MachineProfile, operations: List[Operation],
             tools: Dict[str, Tool]) -> dict:
    """Genera G-code + preview per le operazioni CNC su un design 2D.

    G-code e preview derivano dalla STESSA sequenza di moves (single source
    of truth): la preview e' additiva rispetto al contratto precedente, i
    work paths restano con gli stessi indici/punti di prima e i rapid paths
    (a vuoto, rapid: True) vengono dopo.
    """
    m = machine.model_dump()
    contours = load_contours(design_path)
    if not contours:
        raise ValueError("nessun contorno 2D trovato nel file (usa DXF/SVG con contorni chiusi)")

    max_rpm = int(m.get("spindle", {}).get("max_rpm", 10000) or 10000)
    moves: List[Move] = []
    work_paths: List[dict] = []
    rapid_paths: List[dict] = []
    pos: Optional[List[float]] = None   # None = prima op: partenza da home (origine)

    for idx, op in enumerate(operations):
        tool = tools.get(op.tool_id) or Tool(id=op.tool_id, name=op.tool_id, diameter=3.0)
        rpm = min(int(tool.max_rpm), max_rpm)
        if op.type == OperationType.PROFILE:
            depth = op.depth if (op.depth and op.depth > 0) else 3.0
            # Single source of truth: la preview la deriva dalla stessa
            # sequenza di moves del G-code (rapid G0 -> rapid paths).
            op_moves: List[Move] = []
            for contour in contours:
                op_moves.extend(_profile_moves(contour, tool, op, rpm, depth))
            moves.extend(op_moves)
            wp, rp, pos = _preview_paths(op_moves, op.type.value, tool.id, pos0=pos)
            work_paths.extend(wp)
            rapid_paths.extend(rp)
        else:
            moves.append(Move(comment=f"{op.type}: non implementato nello scaffold (fase 1)"))
            work_paths.append({"type": op.type.value, "tool": tool.id, "points": [],
                               "note": "not implemented in scaffold"})
        if idx < len(operations) - 1:
            moves.append(Move(m="M5"))   # mandrino off tra operazioni (cambio utensile manuale)

    gcode = _select_postprocessor(m).to_gcode(moves)
    # Contratto additivo: i work paths restano agli stessi indici di prima;
    # i rapid paths (a vuoto, nuovi) vengono dopo.
    preview = {
        "unit": "mm",
        "machine_id": machine.id,
        "paths": work_paths + rapid_paths,
        "est_time_min": _estimate_minutes(moves),
    }
    return {"gcode": gcode, "preview": preview}