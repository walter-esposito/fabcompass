"""Pipeline FDM (fase 3): design -> OrcaSlicer CLI -> G-code + preview.

`generate(design_path, machine)` esegue OrcaSlicer su .3mf/.stl/.obj/.ply e
ritorna {"gcode_path": str, "preview": dict}: il G-code resta sul disco
(GCODE_DIR/fdm_<id>/: la cartella-job contiene machine.json, process.json,
datadir/, out/) e non ne duplica il testo in memoria.

`parse_gcode` deriva la preview dallo G-code prodotto da OrcaSlicer,
leggendo il file in streaming (riga per riga, senza stringa interma), con
le stesse convenzioni dei processi CNC/laser (paths[{type,tool,points}]):
- G0 / G1 senza E      -> travel  (rapid=True);
- G1 con E>0           -> estrusione (rapid=False);
- estrusione a z nuova -> nuovo layer (il layer e' la z di deposizione:
  gli z_hop e gli M-code non contano, mai il semplice cambio Z);
- T0/T1                -> tool (solo righe "pure" senza
  token G/M: l'header OrcaSlicer "M204 P1500 R1500 T1500"
  contiene un token T ma NON e' un cambio utensile);
- M82/M83              -> E assoluto/relativo (retract = travel);
- G90/G91              -> coordinate assolute/relative;
- G92 E0               -> reset dell'estrusore (layer_change_gcode di
  OrcaSlicer): aggiorna l'E corrente senza essere un movimento (G92 su
  X/Y/Z e' fuori scope: OrcaSlicer usa G92 solo per E);
- unita' mm, feed F in mm/min (default 6000 se assente);
- est_time_min = stima dell'estimatore condiviso cnc.pipeline
  (_estimate_minutes, distanza 3D, default_feed=6000).

I movimenti sono raggruppati per (tool, tipo, layer, ausiliario): massimo
un path per layer per tipo, per tenere la preview 3D leggibile anche con
G-code lunghi. Le deposizioni ausiliarie (torre di spurgo, skirt/brim,
linee di avvio "Custom", dai commenti ;TYPE: dello slicer) hanno aux=True
e restano fuori da bounds e layers (che descrivono il PEZZO).
"""

from __future__ import annotations

import math
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from ...config import GCODE_DIR
from ..cnc.pipeline import _estimate_minutes
from ..cnc.postprocessor import Move
from .color_export import upgrade_legacy_3mf
from .slicer import run_slicer

DEFAULT_FEED = 6000.0  # mm/min, se la riga non specifica F (valore passato
                       # all'estimatore condiviso _estimate_minutes)

# G incluso nella character class: le righe G90/G91 (modalita' coordinate)
# e G92 (reset E) devono essere parseate, altrimenti restano dead code.
# Il valore accetta anche il decimale senza cifra intera (leading dot,
# es. "Z.4"/"E.8"): OrcaSlicer lo scrive cosi' per i valori < 1.0.
_WORD = re.compile(r"([XYZEFGSTM])(-?(?:\d+\.?\d*|\.\d+))")

# Marcatore di feature dello slicer: ";TYPE:Prime tower" (OrcaSlicer /
# PrusaSlicer) o "; FEATURE: Prime tower" (Bambu Studio).
_FEATURE = re.compile(r"^\s*;\s*(?:TYPE|FEATURE)\s*:\s*(.+?)\s*$")
# Feature che non sono il pezzo: torre di spurgo, skirt/brim, linee di
# avvio/pulizia del G-code macchina ("Custom"), spurgo del cambio colore.
_AUX_FEATURES = frozenset({
    "custom", "prime tower", "wipe tower", "skirt", "brim", "skirt/brim",
    "purge", "flush", "wipe",
})


def _add_layer(layers: List[float], z: float) -> None:
    """Registra z come layer se diversa dall'ultima registrata."""
    if not layers or not math.isclose(z, layers[-1], abs_tol=1e-6):
        layers.append(round(z, 3))


def _machine_id(machine) -> str:
    m = machine.id if hasattr(machine, "id") else (machine or {}).get("id")
    return str(m) if m else ""


def generate(design_path: Union[str, Path], machine,
             process_overrides: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Any]:
    """Esegue OrcaSlicer sul design e produce G-code + preview.

    Il G-code resta sul disco (gcode_path); la preview e' derivata in
    streaming dallo stesso file.

    `process_overrides` (Job.process_overrides, None se il job e' nato
    senza parametri supporti): override supporti on/off/auto applicati al
    process preset dal driver OrcaSlicer (slicer._process_preset: stringhe
    "1"/"0", "normal"/"tree"; auto/None non toccano il preset).

    Raise FdmSlicerError (slicer assente/fallito, timeout, .gcode mancante
    o multi-plate: il job gestisce un'unica plate).
    """
    job_dir = GCODE_DIR / f"fdm_{uuid.uuid4().hex[:8]}"
    if Path(design_path).suffix.lower() == ".3mf":
        # un lavoro = un piatto: prima OrcaSlicer li preparava tutti e poi
        # l'errore parlava di copie da ridurre
        from .project_plates import count
        from .slicer import FdmSlicerError
        n = count(design_path)
        if n > 1:
            raise FdmSlicerError(
                f"Questo progetto ha {n} piatti. Aprilo in «Stampa un modello»: lì scegli la stampante di ogni "
                "piatto, anche diversa.")
    design_path = _upgrade_legacy_design(Path(design_path), job_dir)
    res = run_slicer(machine, design_path, job_dir,
                     process_overrides=process_overrides)
    calib = (process_overrides or {}).get("calib")
    if calib:
        # prova di calibrazione: valori diversi a ogni segmento/blocco
        from .calibration import postprocess
        dialect = getattr(machine, "gcode_dialect", None) or             (machine.get("gcode_dialect") if isinstance(machine, dict) else "") or ""
        postprocess(res["gcode_path"], calib, str(dialect))
    swaps = (process_overrides or {}).get("swaps")
    if swaps:
        # più colori che testine: pausa per cambiare il filamento (color_swaps.py)
        from .color_swaps import insert_pauses
        from .slicer import gcode_config
        pause = gcode_config(res["gcode_path"]).get("machine_pause_gcode") or "M600"
        insert_pauses(res["gcode_path"], swaps, pause, [s["message"] for s in swaps])
    preview = parse_gcode(res["gcode_path"], machine_id=_machine_id(machine))
    return {"gcode_path": res["gcode_path"], "preview": preview}


def _upgrade_legacy_design(design: Path, job_dir: Path) -> Path:
    """3MF a colori di FabCompass di vecchio formato (oggetti separati) ->
    copia convertita in un oggetto con parti nella cartella del job;
    ogni altro file resta com'e'."""
    if design.suffix.lower() != ".3mf":
        return design
    try:
        new = upgrade_legacy_3mf(design.read_bytes())
    except OSError:
        return design
    if new is None:
        return design
    job_dir.mkdir(parents=True, exist_ok=True)
    out = job_dir / design.name
    out.write_bytes(new)
    return out


def parse_gcode(gcode_path: Union[str, Path], machine_id: str = "") -> Dict[str, Any]:
    """Parsa G-code FDM in una preview (paths travel/estrusione + layer).

    `gcode_path` e' il PERCORSO del file G-code: e' letto in streaming
    (riga per riga), senza caricare il testo intero in memoria.

    Ritorna {"unit":"mm","machine_id":str,"layers":[z...],
             "paths":[{type,tool,points,rapid}],"est_time_min":float,
             "bounds":{min_x,min_y,max_x,max_y,width,height}|None}:
    bounds e' l'ingombro XY (footprint) della PARTE: min/max dei soli
    punti di lavoro/deposizione (paths rapid=False), cioe' il contorno
    + infill e la skirt che lo slicer aggiunge (mm, come cnc/laser):
    esclude i travel/rapid e l'home pre-primo-move (il pezzo e' centrato
    sul bed, per cui la span 0..max sarebbe una sovrastima). None se non
    ci sono punti di lavoro (mai NaN).
    """
    paths: List[Dict[str, Any]] = []
    layers: List[float] = []
    moves: List[Move] = []   # moves sintetici per l'estimatore condiviso

    x = y = z = 0.0
    e_abs = 0.0
    e_mode_abs = True    # M82 assoluto / M83 relativo
    pos_mode_abs = True  # G90  / G91
    tool = "T0"
    feed = DEFAULT_FEED

    min_x = min_y = max_x = max_y = None   # footprint XY della parte (punti di lavoro) per i bounds

    active: Dict[Tuple, Dict[str, Any]] = {}
    cur_key: Optional[Tuple] = None

    def flush(key: Optional[Tuple]) -> None:
        nonlocal cur_key
        if key is None:
            return
        p = active.pop(key, None)
        if p is not None and p["points"]:
            paths.append(p)
        if key == cur_key:
            cur_key = None

    def note(pt: List[float]) -> None:
        nonlocal min_x, min_y, max_x, max_y
        if min_x is None or pt[0] < min_x:
            min_x = pt[0]
        if max_x is None or pt[0] > max_x:
            max_x = pt[0]
        if min_y is None or pt[1] < min_y:
            min_y = pt[1]
        if max_y is None or pt[1] > max_y:
            max_y = pt[1]

    def note_aux(pt: List[float]) -> None:
        a = aux_min
        a[0] = pt[0] if a[0] is None else min(a[0], pt[0])
        a[1] = pt[1] if a[1] is None else min(a[1], pt[1])
        a[2] = pt[0] if a[2] is None else max(a[2], pt[0])
        a[3] = pt[1] if a[3] is None else max(a[3], pt[1])

    # Feature corrente dai commenti dello slicer (";TYPE:Outer wall" in
    # OrcaSlicer/PrusaSlicer, "; FEATURE: ..." in Bambu): le deposizioni
    # ausiliarie (torre di spurgo, skirt/brim, linee di avvio "Custom")
    # NON fanno parte del pezzo: path marcati aux=True, esclusi da bounds
    # e layers (fallback a tutti i punti se il G-code ha solo quelli).
    aux = False
    aux_min: List[Optional[float]] = [None, None, None, None]
    aux_layers: List[float] = []
    filament_g: Optional[List[float]] = None
    slicer_min: Optional[float] = None

    with Path(gcode_path).open("r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            if raw.startswith(";"):
                # riepilogo dello slicer: grammi per filamento e tempo stimato
                if raw.startswith("; filament used [g]"):
                    filament_g = _floats(raw.split("=", 1)[1])
                elif "total estimated time:" in raw or raw.startswith("; estimated printing time (normal mode)"):
                    if "total estimated time:" in raw:
                        tail = raw.split("total estimated time:", 1)[1]
                    else:
                        tail = raw.split("=", 1)[1]
                    slicer_min = _duration_min(tail)
            if ";" in raw:
                cm = _FEATURE.match(raw)
                if cm:
                    aux = cm.group(1).strip().lower() in _AUX_FEATURES
            line = raw.split(";", 1)[0].strip()
            if not line:
                continue
            tokens = _WORD.findall(line)
            if not tokens:
                continue
            vals: Dict[str, float] = {}
            for k, v in tokens:
                vals[k] = float(v)
            letters = {k for k, _ in tokens}

            g = vals.get("G")
            m = vals.get("M")
            if g in (90.0, 91.0):
                pos_mode_abs = g == 90.0
            if m in (82.0, 83.0):
                e_mode_abs = m == 82.0
            # Cambio utensile vero = riga tipo "T0" da sola (senza
            # token G o M): gli header OrcaSlicer (es. "M204 P1500
            # R1500 T1500") contengono un token T (tempi di
            # movimento) che NON deve sovrascrivere il tool corrente.
            if "T" in letters and g is None and m is None:
                tool = f"T{vals['T']:g}"
            # F modale: aggiornato solo dalle righe di movimento G0/G1:
            # le righe M con F (es. i suoni M1006 "F10" della start-gcode
            # reale A1 Mini) NON lo sovrascrivono: non sono movimenti.
            if g in (0.0, 1.0) and "F" in letters and vals["F"] > 0:
                feed = vals["F"]

            # G92 e' un set di assi, non un movimento: OrcaSlicer lo usa
            # solo per E (layer_change_gcode "G92 E0"), cosi' aggiorna
            # e_abs senza produrre un punto. G92 su X/Y/Z e' fuori scope.
            if g == 92.0 and "E" in letters:
                e = vals["E"]
                e_abs = e if e_mode_abs else e_abs + e
                continue

            # Estrusione della riga (calcolata PRIMA del filtro movimento:
            # anche le prime "G1 E.8 F1800" senza X/Y/Z sono eventi di
            # deposizione e servono alla rilevazione dei layer).
            e_delta: Optional[float] = None
            if "E" in letters:
                e = vals["E"]
                e_delta = (e - e_abs) if e_mode_abs else e
                if e_mode_abs:
                    e_abs = e
                else:
                    e_abs += e
            extruding = e_delta is not None and e_delta > 1e-9

            # Gli M-code con assi (header OrcaSlicer "M201 X1000 Y1000
            # Z500 E5000", "M203 ... Z12", "M205 ... Z0.20") NON sono
            # movimenti: saltati, altrimenti i loro valori Z (500, 12)
            # entrano in layers e corrompono la posizione corrente.
            if m is not None or not ({"X", "Y", "Z"} & letters):
                # Una prime "G1 E.8" (G0/G1 senza assi) non e' un
                # movimento ma, se estrude su una z nuova, registra la z
                # corrente come layer (deposizione).
                if g in (0.0, 1.0) and extruding:
                    _add_layer(aux_layers if aux else layers, z)
                continue

            ox, oy, oz = x, y, z
            # Assolute: asse mancante = posizione corrente. Relative:
            # asse mancante = offset 0, NON la posizione corrente (prima
            # del fix partiva da cur e vi aggiungeva cur di nuovo:
            # new = cur + cur, raddoppiato a ogni move - start-gcode
            # Bambu A1 Mini: Y ~ 97M mm, Z ~ -1.059.061).
            if pos_mode_abs:
                nx = vals.get("X", x)
                ny = vals.get("Y", y)
                nz = vals.get("Z", z)
            else:
                nx = x + vals.get("X", 0.0)
                ny = y + vals.get("Y", 0.0)
                nz = z + vals.get("Z", 0.0)

            x, y, z = nx, ny, nz

            # Layer = z di DEPOSIZIONE: append solo su estrusione (riga
            # G0/G1 con E>0) a z nuova, mai sul semplice cambio Z: cosi'
            # gli z_hop sopra il top layer ("Z10.2"/"Z10.4") restano
            # fuori da layers e ogni layer compare alla prima estrusione.
            if g in (0.0, 1.0) and extruding:
                _add_layer(aux_layers if aux else layers, z)

            # Move sintetico (posizione assoluta + feed della riga) per
            # l'estimatore condiviso dei tempi: distanza 3D, feed default
            # FDM (DEFAULT_FEED).
            moves.append(Move(g="G0" if g == 0.0 else "G1", x=nx, y=ny, z=nz, f=feed))

            is_aux = extruding and aux
            key = (tool, 1 if extruding else 0, round(z, 3), is_aux)
            if key != cur_key:
                flush(cur_key)
                cur_key = key
                p = active.get(key)
                if p is None:
                    p = {"type": "fdm", "tool": tool, "points": [],
                         "rapid": not extruding}
                    if is_aux:
                        p["aux"] = True
                    active[key] = p
                # Punto di partenza del path: rende visibili i travel.
                pt0 = [round(ox, 3), round(oy, 3), round(oz, 3)]
                p["points"].append(pt0)
                # Bounds solo da punti di lavoro (deposizione) del pezzo.
                if extruding:
                    note_aux(pt0) if is_aux else note(pt0)
            else:
                p = active[key]
            pt = [round(x, 3), round(y, 3), round(z, 3)]
            p["points"].append(pt)
            # Bounds = footprint della parte: soli punti di lavoro
            # (deposizione) non ausiliari, esclusi travel/rapid e l'home.
            if extruding:
                note_aux(pt) if is_aux else note(pt)

    for k in sorted(active, key=lambda t: (t[2], t[0], t[1], t[3])):
        flush(k)

    # G-code con sole deposizioni ausiliarie (o marcatori anomali):
    # fallback ai punti/layer ausiliari, mai bounds/layers vuoti a torto.
    if min_x is None and aux_min[0] is not None:
        min_x, min_y, max_x, max_y = aux_min
    if not layers:
        layers = aux_layers

    # Footprint XY (bounds) della PARTE: min/max dei soli punti di lavoro
    # (deposizione), esclusi travel/rapid e l'home pre-primo-move; stessa
    # forma e semantica di cnc/laser (_bbox), None se nessun punto di
    # lavoro (mai NaN); i punti sono gia' a 3 decimali.
    bounds = None
    if min_x is not None:
        bounds = {
            "min_x": min_x, "min_y": min_y,
            "max_x": max_x, "max_y": max_y,
            "width": round(max_x - min_x, 3), "height": round(max_y - min_y, 3),
        }

    return {
        "unit": "mm",
        "machine_id": machine_id,
        "layers": sorted(set(layers)),
        "paths": paths,
        "est_time_min": slicer_min if slicer_min else _estimate_minutes(moves, default_feed=DEFAULT_FEED, use_3d=True),
        "bounds": bounds,
        # grammi di filamento per colore (dallo slicer), None se assenti
        "filament_g": filament_g,
    }


def _floats(text: str) -> Optional[List[float]]:
    out = []
    for part in text.split(","):
        try:
            out.append(round(float(part.strip()), 2))
        except ValueError:
            return None
    return out or None


_DUR = re.compile(r"(\d+)\s*([dhms])")


def _duration_min(text: str) -> Optional[float]:
    """"1d 2h 3m 4s" -> minuti (None se non si legge)."""
    mult = {"d": 1440.0, "h": 60.0, "m": 1.0, "s": 1 / 60.0}
    parts = _DUR.findall(text)
    if not parts:
        return None
    return round(sum(int(n) * mult[u] for n, u in parts), 2)
