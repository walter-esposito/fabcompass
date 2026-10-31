"""Walker G-code NC (import): G-code -> preview "dry run".

Contratto (additivo, speculare a cnc/pipeline._preview_paths e a
fdm/pipeline.parse_gcode): passeggiata dello G-code NC (.nc/.gcode/.tap/
.mpg) con le stesse convenzioni dei processi CNC/laser, cosi' la preview 3D
e' coerente per costruzione (ogni G0/G1 ha il suo bordo, nessun punto
inventario):
- G0 (rapid) e G1 (lavoro) sono MODALI: una riga con assi X/Y/Z ma senza G
  ripete l'ultimo G0/G1; i rapid consecutivi sono RAGGRUPPATI in un unico
  path (rapid: True); ogni run di G1 con XY (taglio) e' un path di lavoro
  (rapid: False).
- G1 a solo Z (plunge) non produce segmento: aggiorna la posizione e chiude
  il run aperto.
- T<n> -> cambio utensile (tool "T<n>"): divide i paths (ordine di
  apparizione in "tools").
- M3 / M5 -> laser on/off (solo machine laser: laser_on sul path di lavoro,
  False sul rapid); su CNC vengono ignorati (mandrino).
- G90/G91 -> modalita' coordinate assolute/relative (G91 = incrementale).
- F<val> -> feed corrente (mm/min); se assente l'estimatore usa il
  default_feed del processo (600 CNC / 1500 laser).
- commenti ';' e '(...)' ignorati; decimali con leading dot (X.5, Z.4)
  gestiti.

I moves (posizione assoluta) sono riusati dall'estimatore condiviso
cnc.pipeline._estimate_minutes (distanza 3D) per est_time_min.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

from ..cnc.pipeline import _estimate_minutes
from ..cnc.postprocessor import Move

# Word G-code: lettera comando + valore (negativo, decimale, o leading dot).
# G nel character class per poter leggere G90/G91/G17 (modalita').
_WORD = re.compile(r"([GFMSTXYZ])(-?(?:\d+\.?\d*|\.\d+))")
# Commento tra parentesi: (...)
_PAREN = re.compile(r"\([^)]*\)")

# Feed di default (mm/min) passato all'estimatore quando la riga non ha F.
_DEFAULT_FEED = {"cnc": 600.0, "laser": 1500.0}


def _strip_comment(line: str) -> str:
    """Rimuove i commenti '(...)' e ';' (e tutto cio' che segue)."""
    line = _PAREN.sub(" ", line)
    if ";" in line:
        line = line.split(";", 1)[0]
    return line


def parse_nc(path: Path, is_laser: bool) -> dict:
    """Passeggia lo G-code NC e produce la preview + dimensioni + tools.

    Ritorna un dict con le chiavi della preview dei processi CNC/laser/FDM
    (unit, machine_id, paths, est_time_min) piu' "tools" (codici utensile in
    ordine di apparizione), "layers" (z distinte) e "dimensions"
    (width_mm/depth_mm = max-min; height_mm = massimo Z, 0 se assente).
    `machine_id` resta "" qui: l'import lo imposta a valle.
    """
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {
            "unit": "mm", "machine_id": "", "layers": [], "paths": [],
            "est_time_min": 0.0, "tools": [],
            "dimensions": {"width_mm": 0.0, "depth_mm": 0.0, "height_mm": 0.0},
        }

    default_feed = _DEFAULT_FEED["laser" if is_laser else "cnc"]

    feed = default_feed             # feed corrente (mm/min)
    abs_mode = True                 # True = G90 (assolute), False = G91
    pos = [0.0, 0.0, 0.0]           # posizione corrente [x, y, z]
    tool: Optional[str] = None      # codice utensile corrente (es. "T1")
    modal_g: Optional[float] = None # ultimo G0/G1 (G0/G1 sono modali)
    laser_state = False             # stato laser (solo machine laser)

    tools: List[str] = []           # ordine di apparizione
    moves: List[Move] = []          # per l'estimatore est_time_min
    paths: List[dict] = []

    run_points: Optional[List[List[float]]] = None
    run_rapid: Optional[bool] = None
    run_tool: Optional[str] = None
    run_laser: Optional[bool] = None

    def r3(v: float) -> float:
        return round(v, 3)

    def close_run() -> None:
        nonlocal run_points, run_rapid, run_tool, run_laser
        if run_points is not None and len(run_points) >= 2:
            p: dict = {
                "type": "nc",
                "tool": run_tool or "",
                "points": run_points,
                "rapid": run_rapid,
            }
            if is_laser:
                p["laser_on"] = run_laser
            paths.append(p)
        run_points = None
        run_rapid = None
        run_tool = None
        run_laser = None

    for raw in text.splitlines():
        line = _strip_comment(raw)
        if not line.strip():
            continue
        toks = _WORD.findall(line)
        if not toks:
            continue
        vals = {l: float(v) for l, v in toks}
        g_code = vals.get("G")
        m_code = vals.get("M")
        has_xy = ("X" in vals) or ("Y" in vals)
        has_z = "Z" in vals

        # Modalita' coordinate (non sono movimenti).
        if g_code == 90.0:
            abs_mode = True
        elif g_code == 91.0:
            abs_mode = False

        # Cambio utensile (T<n>): chiude il run e aggiorna il tool corrente.
        if "T" in vals:
            new_tool = "T{:g}".format(vals["T"])
            if new_tool != tool:
                close_run()
                tool = new_tool
                if new_tool not in tools:
                    tools.append(new_tool)

        # Feed corrente (F>0).
        if "F" in vals and vals["F"] > 0:
            feed = vals["F"]

        # Laser on/off (solo machine laser): M3 on, M5 off. Chiude il run
        # aperto cosi' il segmento successivo ha lo stato corretto.
        if is_laser and m_code is not None and m_code in (3.0, 5.0):
            laser_state = (m_code == 3.0)
            close_run()

        # Determina se la riga e' un movimento (G0/G1 esplicito o modale).
        if g_code in (0.0, 1.0):
            modal_g = g_code
            gmove = g_code
        elif has_xy or has_z:
            gmove = modal_g
        else:
            gmove = None
        if gmove is None:
            continue
        rapid = (gmove == 0.0)

        # Risolvi la posizione (assoluta o incrementale: solo gli assi
        # presenti nella riga sono relativi in modalita' G91).
        if abs_mode:
            nx = vals.get("X", pos[0])
            ny = vals.get("Y", pos[1])
            nz = vals.get("Z", pos[2])
        else:
            nx = pos[0] + (vals["X"] if "X" in vals else 0.0)
            ny = pos[1] + (vals["Y"] if "Y" in vals else 0.0)
            nz = pos[2] + (vals["Z"] if "Z" in vals else 0.0)
        x, y, z = r3(nx), r3(ny), r3(nz)

        # Plunge CNC (G1 a solo Z): aggiorna la posizione, chiude il run.
        if (not rapid) and has_z and not has_xy:
            moves.append(Move(g="G1", x=x, y=y, z=z, f=feed))
            pos = [x, y, z]
            close_run()
            continue

        # Rapid (G0) o taglio (G1 con XY): gestisci il run corrente.
        moves.append(Move(g="G0" if rapid else "G1", x=x, y=y, z=z, f=feed))
        kl = False if rapid else laser_state
        if (
            run_points is None
            or run_rapid != rapid
            or run_tool != tool
            or run_laser != kl
        ):
            close_run()
            run_points = [list(pos)]
            run_rapid = rapid
            run_tool = tool
            run_laser = kl
        run_points.append([x, y, z])
        pos = [x, y, z]

    close_run()

    # Bounding box + layer da TUTTI i punti dei paths (include l'origine).
    all_pts: List[List[float]] = []
    for p in paths:
        all_pts.extend(p["points"])
    if all_pts:
        xs = [pt[0] for pt in all_pts]
        ys = [pt[1] for pt in all_pts]
        zs = [pt[2] for pt in all_pts]
        width = max(xs) - min(xs)
        depth = max(ys) - min(ys)
        height = max(zs)  # contratto: height = massimo Z (puo' essere 0)
        layers = sorted({pt[2] for pt in all_pts})
        dimensions = {
            "width_mm": r3(width),
            "depth_mm": r3(depth),
            "height_mm": r3(height),
        }
    else:
        layers = []
        dimensions = {"width_mm": 0.0, "depth_mm": 0.0, "height_mm": 0.0}

    return {
        "unit": "mm",
        "machine_id": "",
        "layers": layers,
        "paths": paths,
        "est_time_min": _estimate_minutes(moves, default_feed=default_feed,
                                          use_3d=True),
        "tools": tools,
        "dimensions": dimensions,
    }