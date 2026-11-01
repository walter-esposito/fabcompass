"""Pipeline laser: import design -> toolpath (Move) -> G-code + preview.

Fase 2: operazione `engrave_2d` (contorno TALE E QUALE: raggio laser
trascurabile, nessun offset) e `profile` (taglio laser con offset ESTERNO del
contorno di kerf/2; il "diameter" del tool laser = kerf in mm, es. 0.15).
`pocket`/`drill`/`engrave_3d`: non implementati (fase 2+) -> emettono un
commento nel G-code e nessun movimento non validato.

Preview "dry run" (contratto additivo, backward compatible): i paths di
lavoro hanno `rapid: False, laser_on: True` (stessi punti di prima); i G0
(iniziale, tra paths) diventano rapid paths `rapid: True, laser_on: False`
derivati dalla STESSA sequenza di moves del G-code (single source of truth,
cnc.pipeline._preview_paths riusato come per load_contours/offset_contour).

Dialetto G-code: selezionato da make_post() sul profilo macchina (campo
postprocessor) - Grbl laser (LightBurn-compatible, S = potenza %, vedi
laser_post.GrblLaserPost) o Makera laser (Smoothieware, code M321..M325,
dialetto Makera implementato, vedi laser_post.MakeraLaserPost).

Limitazioni:
- Solo import vettoriale (DXF/SVG): il raster (PNG/JPG) e' fase 2+.
- Nessun asse Z gestito (il laser lavora a z=0; la preview e' a z=0): non
  esiste G0 "finale" (nessuna retraction) -> i rapid paths sono solo gli
  entry (iniziale e tra paths).
- Tra operazioni multiple: nessun M5 intermedio (il laser e' unico); ogni op
  chiude con laser off e la successiva riapre con on (comportamento esplicito,
  senza duplicati: il tail del post-processor deduplica l'ultimo M5).
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ...models import MachineProfile, Operation, OperationType, Tool
# TODO fase 1 cleanup -> modulo geometry condiviso: caricamento contorni,
# offset ed estimazione tempi sono riusati dalla pipeline CNC (stesso contratto
# 2D; _estimate_minutes e' importato invece che ricopiato per non duplicare la
# logica distanza/feed). Stessa logica per _preview_paths: la preview (work +
# rapid paths) deriva dalla stessa sequenza di moves del G-code (single
# source of truth) sia in CNC che nel laser.
from ..cnc.pipeline import (
    _estimate_minutes,
    _hole_flags,
    _preview_paths,
    _signed_area,
    role_of,
    align_bottom_left,
    load_shapes,
    material_warnings,
    path_bounds_warnings,
    offset_contour,
)
from ..cnc.postprocessor import Move
from .laser_post import GrblLaserPost, MakeraLaserPost

Point = Tuple[float, float]

# Potenza laser % di default (se assente in op e nel profilo).
DEFAULT_POWER = 60


def make_post(machine: dict) -> "GrblLaserPost | MakeraLaserPost":
    """Factory del post-processor laser: selezione del dialetto dal profilo.

    Se postprocessor (o gcode_dialect) contiene "makera_laser"
    (case-insensitive) -> MakeraLaserPost (dialetto Makera Smoothieware,
    code M321..M325, implementato in fase 2b); altrimenti GrblLaserPost
    (dialetto Grbl laser, LightBurn). Stesso pattern di
    cnc.pipeline._select_postprocessor.
    """
    pp = str(machine.get("postprocessor") or machine.get("gcode_dialect") or "").lower()
    if "makera_laser" in pp:
        return MakeraLaserPost(machine)
    return GrblLaserPost(machine)


def _resolve_power(op: Operation, default_power) -> int:
    """Potenza laser %: op.power -> default_power del profilo -> DEFAULT_POWER."""
    val = op.power if op.power is not None else default_power
    try:
        p = float(val)
    except (TypeError, ValueError):
        p = float(DEFAULT_POWER)
    return max(0, min(100, int(round(p))))


def _close(pts: List[Point]) -> List[Point]:
    """Chiude il path (ripete il primo punto) se e' aperto."""
    out = list(pts)
    if out and out[0] != out[-1]:
        out.append(out[0])
    return out


def _laser_path(label: str, pts: List[Point], power: int, feed: float,
                laser_on: str, laser_off: str) -> List[Move]:
    """Movimenti per un path laser: on (potenza %) -> rapid iniziale -> feed -> off.

    Il path e' TALE E QUALE come costruito dal chiamante: per `profile`
    l'offset esterno del kerf e' gia' applicato, per `engrave_2d` e' il
    contorno senza offset. La preview la deriva la pipeline dalla stessa
    lista di moves (_preview_paths, single source of truth).
    """
    mvs: List[Move] = [
        Move(comment=label),
        Move(m=laser_on, s=power),              # laser on a potenza %
        Move(g="G0", x=pts[0][0], y=pts[0][1]),  # rapid a inizio path
    ]
    for (x, y) in pts[1:]:
        mvs.append(Move(g="G1", x=x, y=y, f=feed))
    mvs.append(Move(m=laser_off))               # laser off a fine op
    return mvs


def generate(design_path: Path, machine: MachineProfile, operations: List[Operation],
             tools: Dict[str, Tool], *, material: Optional[dict] = None,
             origin: str = "design") -> dict:
    """Genera G-code + preview per le operazioni laser su un design 2D.

    Stesso contratto di cnc.pipeline.generate(): {"gcode", "preview"};
    i paths di lavoro hanno laser_on: True e i rapid paths (G0) laser_on:
    False (contratto additivo: i work paths restano agli stessi indici di
    prima, i rapid vengono dopo).
    """
    m = machine.model_dump()
    # Forme con chiuso/aperto (linee aperte NON vengono richiuse: prima il
    # laser incideva un tratto in piu' dall'ultimo al primo punto) e fori
    # riconosciuti (kerf compensato verso l'interno).
    shapes = load_shapes(design_path)
    if origin == "bottom_left":
        shapes = align_bottom_left(shapes, 1.0)   # X0 Y0 = angolo del materiale
    # rosso = solo taglio, blu = solo incisione, altri colori = entrambe
    cut_shapes = [s for s in shapes if role_of(s) != "engrave"]
    engrave_shapes = [s for s in shapes if role_of(s) != "cut"]
    holes = _hole_flags(cut_shapes)
    warnings: List[str] = []
    material_warnings(material, warnings)
    if not shapes:
        raise ValueError("nessun contorno 2D trovato nel file (usa DXF/SVG con contorni chiusi)")

    laser = m.get("laser") or {}
    laser_on = str(laser.get("laser_on", "M3"))
    laser_off = str(laser.get("laser_off", "M5"))
    default_power = laser.get("default_power", DEFAULT_POWER)

    moves: List[Move] = []
    work_paths: List[dict] = []
    rapid_paths: List[dict] = []
    pos: Optional[List[float]] = None   # None = prima op: partenza da home (origine)

    for op in operations:
        tool = tools.get(op.tool_id) or Tool(id=op.tool_id, name=op.tool_id, type="laser", diameter=0.15)
        power = _resolve_power(op, default_power)
        if op.type == OperationType.ENGRAVE_2D:
            # Incisione: contorno TALE E QUALE (nessun offset; raggio laser
            # trascurabile).
            op_moves: List[Move] = []
            for contour, closed in engrave_shapes:
                pts = _close(contour) if closed else list(contour)
                if len(pts) < 2:
                    continue
                feed = op.feed if op.feed else float(tool.feeds.get("engrave", 1500.0))
                op_moves.extend(_laser_path("op: engrave_2d", pts, power, feed, laser_on, laser_off))
            moves.extend(op_moves)
            # Single source of truth: work paths (laser_on: True) + rapid
            # paths (G0, laser_on: False) dalla stessa sequenza di moves.
            wp, rp, pos = _preview_paths(op_moves, op.type.value, tool.id,
                                         pos0=pos, laser_on_value=True)
            work_paths.extend(wp)
            rapid_paths.extend(rp)
        elif op.type == OperationType.PROFILE:
            # Taglio laser: offset ESTERNO del contorno di kerf/2 (il "diameter"
            # del tool laser e' il kerf in mm, es. 0.15).
            kerf = tool.diameter / 2.0
            op_moves: List[Move] = []
            for (contour, closed), hole in zip(cut_shapes, holes):
                if not closed:
                    pts = list(contour)          # linea aperta: sulla linea
                else:
                    outward = 1.0 if _signed_area(contour) >= 0 else -1.0
                    offset_pts = (offset_contour(contour, kerf, direction=-outward if hole else outward)
                                  if kerf > 0 else list(contour))
                    pts = _close(offset_pts)
                if len(pts) < 2:
                    continue
                feed = op.feed if op.feed else float(tool.feeds.get("profile", 200.0))
                op_moves.extend(_laser_path("op: profile", pts, power, feed, laser_on, laser_off))
            moves.extend(op_moves)
            wp, rp, pos = _preview_paths(op_moves, op.type.value, tool.id,
                                         pos0=pos, laser_on_value=True)
            work_paths.extend(wp)
            rapid_paths.extend(rp)
        else:
            moves.append(Move(comment=f"{op.type}: non implementato (fase 2+)"))
            work_paths.append({"type": op.type.value, "tool": tool.id, "points": [],
                               "note": "not implemented (fase 2+)"})
        # Nessun M5 intermedio: il laser e' unico; ogni op chiude con laser off
        # e la successiva riapre con on (vedi docstring e tail del post).

    bounds = path_bounds_warnings(moves, m.get("bed") or {}, warnings)
    gcode = make_post(m).to_gcode(moves)
    # est_time_min: stessa logica del CNC (distanza/feed dei movimenti G0/G1).
    # Contratto additivo: i work paths restano agli stessi indici di prima;
    # i rapid paths (a vuoto, nuovi) vengono dopo.
    preview = {
        "unit": "mm",
        "machine_id": machine.id,
        "paths": work_paths + rapid_paths,
        "est_time_min": _estimate_minutes(moves),
        "bounds": bounds,
        "warnings": warnings,
    }
    return {"gcode": gcode, "preview": preview}