"""Calibrazioni guidate della stampa 3D (2026-11-21).

Quattro prove, nell'ordine consigliato da OrcaSlicer (temperatura, flusso,
pressure advance, retrazione). La CLI di OrcaSlicer non genera le stampe
di prova (si fanno dal menu dell'app), quindi:

1. FabCompass crea il modello di prova (STL di soli parallelepipedi che si
   toccano, niente booleane: torre a segmenti, blocchi, torre cava,
   colonnine);
2. lo affetta con il profilo normale della stampante;
3. riscrive il G-code: a ogni segmento cambia la temperatura (M104), il
   pressure advance (SET_PRESSURE_ADVANCE su Klipper, M900 K altrove) o la
   lunghezza della retrazione; nella prova del flusso scala
   l'estrusione di ogni blocco.

L'utente sceglie il segmento/blocco migliore e il valore viene salvato per
quella stampante e quel filamento (calibrations.json), poi applicato a
tutte le stampe successive (slicer.run_slicer).

Codice originale; procedure e intervalli ispirati alla guida calibrazioni
di OrcaSlicer (AGPL-3.0, solo idee).
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import trimesh

from ... import config

TESTS = ("temperatura", "flusso", "pa", "retrazione", "incastri")

# Prova degli incastri (2026-12-08): tre blocchetti divisi in pezzi con lo
# stesso codice della divisione (split.py), su un piatto solo. Per ogni
# incastro l'utente dice se e' troppo stretto, giusto o troppo largo e la
# correzione (mm) resta salvata per la stampante: la usano le divisioni dopo.
# (passo in mm per ogni risposta, limiti della correzione)
JOINT_STEP = {"pins": 0.05, "dovetail": 0.1, "inserts": 0.1}
JOINT_LIMITS = {"pins": (-0.1, 0.35), "dovetail": (-0.15, 0.5), "inserts": (-0.3, 0.3)}
_JOINTS_KEY = "_incastri"

# intervalli per materiale (temperatura): (inizio, fine) in gradi, passo 5
TEMP_RANGES = {
    "PLA": (230, 190),
    "PETG": (260, 220),
    "ABS": (270, 230),
    "ASA": (270, 230),
    "TPU": (240, 200),
}
TEMP_STEP = 5
SEG_H = 8.0          # altezza di un segmento della torre delle temperature
BASE_H = 1.0         # piastra di base
FLOW_FACTORS = (0.90, 0.95, 1.00, 1.05, 1.10)
PA_HEIGHT = 40.0
RETR_SEG_H = 4.0
FLOW_BASE_H = 0.6
FLOW_BLOCK_H = 3.0


class CalibrationError(ValueError):
    pass


# ---------------------------------------------------------------- modelli


def _box(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> trimesh.Trimesh:
    b = trimesh.creation.box(extents=(x1 - x0, y1 - y0, z1 - z0))
    b.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return b


def _concat(parts: List[trimesh.Trimesh]) -> trimesh.Trimesh:
    return trimesh.util.concatenate(parts)


def spec(test: str, material: str = "PLA", bowden: bool = False,
         variant: Optional[str] = None) -> Dict[str, Any]:
    """Valori della prova: elenco dei segmenti (dal basso) o dei blocchi
    (da sinistra), con le altezze dove cambia il valore. variant: solo
    per i supporti (normale, fine, altro)."""
    material = (material or "PLA").upper()
    if test == "temperatura":
        a, b = TEMP_RANGES.get(material, TEMP_RANGES["PLA"])
        step = -TEMP_STEP if b < a else TEMP_STEP
        values = list(range(a, b + step, step))
        return {"test": test, "material": material, "values": values, "unit": "°C",
                "seg_h": SEG_H, "base_h": BASE_H}
    if test == "flusso":
        return {"test": test, "material": material, "values": list(FLOW_FACTORS), "unit": "×"}
    if test == "pa":
        end = 1.0 if bowden else 0.1
        return {"test": test, "material": material, "bowden": bool(bowden),
                "start": 0.0, "end": end, "height": PA_HEIGHT, "base_h": BASE_H,
                "unit": "", "per_mm": end / PA_HEIGHT}
    if test == "retrazione":
        values = ([round(1.0 + 0.5 * i, 2) for i in range(11)] if bowden
                  else [round(0.2 + 0.2 * i, 2) for i in range(10)])
        return {"test": test, "material": material, "bowden": bool(bowden), "values": values,
                "unit": "mm", "seg_h": RETR_SEG_H, "base_h": BASE_H}
    if test == "incastri":
        return {"test": test, "material": material, "joints": list(JOINT_STEP), "unit": "mm"}
    if test == "supporti":
        variant = variant or "normale"
        if variant not in SUPPORT_VARIANTS:
            raise CalibrationError(f"serie di distanze sconosciuta: {variant}")
        return {"test": test, "material": material, "variant": variant,
                "values": list(SUPPORT_VARIANTS[variant]), "unit": "mm"}
    if test == "interfaccia":
        return {"test": test, "material": material, "values": list(INTERFACE_SPACINGS), "unit": "mm"}
    if test == "rapida":
        retr = spec("retrazione", material, bowden)
        return {"test": test, "material": material, "bowden": bool(bowden),
                "flow": list(FLOW_FACTORS), "support": list(SUPPORT_GAPS),
                "retr": retr["values"], "seg_h": RETR_SEG_H, "base_h": BASE_H, "unit": ""}
    raise CalibrationError(f"prova sconosciuta: {test}")


def build_model(sp: Dict[str, Any]) -> trimesh.Trimesh:
    """Modello di prova (mm, base sul piano z=0)."""
    test = sp["test"]
    parts: List[trimesh.Trimesh] = []
    if test == "temperatura":
        n = len(sp["values"])
        parts.append(_box(0, 0, 0, 40, 14, BASE_H))
        for i in range(n):
            z0 = BASE_H + i * SEG_H
            z1 = z0 + SEG_H
            # due colonne con un ponte in cima + un blocco con spigoli vivi
            parts.append(_box(5, 2, z0, 10, 12, z1 - 2))
            parts.append(_box(20, 2, z0, 25, 12, z1 - 2))
            parts.append(_box(5, 2, z1 - 2, 25, 12, z1))
            parts.append(_box(25, 2, z0, 35, 12, z1))
    elif test == "flusso":
        # base sottile comune: i blocchi restano in fila (da soli lo slicer
        # li sparpaglia sul piatto) e si leggono da sinistra a destra
        n = len(sp["values"])
        parts.append(_box(0, 0, 0, n * 25.0 - 5, 20, FLOW_BASE_H))
        for i in range(n):
            x0 = i * 25.0
            parts.append(_box(x0, 0, FLOW_BASE_H, x0 + 20, 20, FLOW_BASE_H + FLOW_BLOCK_H))
        # dentino sul blocco 1: lo riconosce chi guarda e anche il G-code
        # (alcune stampanti girano la fila: lato lungo lungo Y)
        top = FLOW_BASE_H + FLOW_BLOCK_H
        parts.append(_box(2, 2, top, 6, 6, top + 1.2))
    elif test == "pa":
        w, s, h = 1.6, 40.0, BASE_H + PA_HEIGHT
        parts.append(_box(-2, -2, 0, s + 2, s + 2, BASE_H))
        parts.append(_box(0, 0, BASE_H, s, w, h))
        parts.append(_box(0, s - w, BASE_H, s, s, h))
        parts.append(_box(0, w, BASE_H, w, s - w, h))
        parts.append(_box(s - w, w, BASE_H, s, s - w, h))
    elif test == "retrazione":
        h = BASE_H + len(sp["values"]) * RETR_SEG_H
        parts.append(_box(0, 0, 0, 56, 10, BASE_H))
        parts.append(_box(1, 1, BASE_H, 9, 9, h))
        parts.append(_box(47, 1, BASE_H, 55, 9, h))
    elif test == "incastri":
        return joint_plate(sp.get("fit"))
    else:
        raise CalibrationError(f"prova sconosciuta: {test}")
    return _concat(parts)


def _rounded_block(w: float, d: float, h: float, r: float = 3.0) -> trimesh.Trimesh:
    """Blocchetto con gli spigoli verticali arrotondati."""
    from .split import _manifold
    mf = _manifold()
    cs = (mf.CrossSection.square((w - 2 * r, d - 2 * r)).translate((r, r))
          .offset(r, mf.JoinType.Round, circular_segments=32))
    g = cs.extrude(h).to_mesh()
    return trimesh.Trimesh(np.asarray(g.vert_properties)[:, :3], np.asarray(g.tri_verts))


# (incastro, blocchetto l x p x h, piatto finto che obbliga il taglio)
# Altezze diverse per riconoscerli: perni 16 mm, coda 2 file da 22, viti 24.
JOINT_TESTS = (
    ("pins", (60.0, 24.0, 16.0), (50.0, 200.0, 200.0)),
    ("dovetail", (60.0, 30.0, 44.0), (45.0, 200.0, 35.0)),
    ("inserts", (70.0, 24.0, 24.0), (50.0, 200.0, 200.0)),
)
PLATE_W = 150.0   # sta anche sul piatto da 180 mm dell'A1 mini
PLATE_GAP = 6.0


def joint_pieces(fit: Optional[Dict[str, float]] = None) -> List[Tuple[str, trimesh.Trimesh]]:
    """I pezzi delle tre prove: (incastro, pezzo). I perni delle prove sono
    in fondo (uno di scorta in tutto)."""
    import io
    from . import split as S
    out: List[Tuple[str, trimesh.Trimesh]] = []
    pins = 0
    for joint, size, bed in JOINT_TESTS:
        r = S.split(_rounded_block(*size), bed, pins=True, joint=joint, fit=fit)
        for p in r["parts"]:
            out.append((joint, trimesh.load(io.BytesIO(p["stl"]), file_type="stl")))
        pins += int(r["pins"])
    pin = trimesh.creation.cylinder(radius=S.PIN_R, height=2 * S.PIN_DEPTH - 1.0, sections=32)
    for _ in range(pins + 1):
        out.append(("perno", pin.copy()))
    return out


def joint_plate(fit: Optional[Dict[str, float]] = None) -> trimesh.Trimesh:
    """Le tre prove su un piatto solo, in file da sinistra a destra."""
    meshes = []
    x = y = row_d = 0.0
    for _, m in joint_pieces(fit):
        m = m.copy()
        m.apply_translation(-m.bounds[0])
        w, d = m.extents[0], m.extents[1]
        if x > 0 and x + w > PLATE_W:
            x, y, row_d = 0.0, y + row_d + PLATE_GAP, 0.0
        m.apply_translation((x, y, 0.0))
        meshes.append(m)
        x += w + PLATE_GAP
        row_d = max(row_d, d)
    return trimesh.util.concatenate(meshes)


def model_stl(sp: Dict[str, Any]) -> bytes:
    return build_model(sp).export(file_type="stl")


# ------------------------------------------------- prova dei supporti
# (2026-12-10, richiesta dell'utente: «i supporti non si staccano, o
# staccati il sotto viene brutto») Cinque mensoline uguali, ognuna con una
# distanza diversa fra il supporto e il pezzo (support_top_z_distance,
# impostazione del singolo oggetto nel 3MF: verificato nel G-code che la
# CLI la rispetta). I puntini sulla colonna dicono il numero: lo slicer
# dispone gli oggetti come vuole.

# Misurate nel G-code di A1 mini e U1 (2026-12-10): il supporto finisce
# proprio a queste distanze sotto il ripiano, a passi di 0,04 mm.
SUPPORT_GAPS = (0.10, 0.14, 0.18, 0.22, 0.26)
# (2026-12-13, richiesta dell'utente) Misurato nel G-code della U1 con
# strati da 0,2: in una stampa a un filamento OrcaSlicer rispetta anche
# 0,04, 0,06, 0,08 e 0 (adatta l'altezza degli strati del supporto). Serie
# «fine» per i filamenti che si staccano bene anche più vicini.
# Con due filamenti (torre di spurgo, strati allineati) invece la distanza
# diventa 0 o uno strato intero: 0,04-0,16 escono tutte a 0,20. Per questo
# la serie «altro» (l'interfaccia, solo gli strati che toccano il pezzo, in
# un secondo filamento che non si salda al primo) tiene la distanza a 0 e
# prova quanto è fitta l'interfaccia.
SUPPORT_GAPS_FINE = (0.00, 0.04, 0.08, 0.12, 0.16)
OTHER_SPACINGS = (0.0, 0.2, 0.3, 0.5)
SUPPORT_VARIANTS = {"normale": SUPPORT_GAPS, "fine": SUPPORT_GAPS_FINE,
                    "altro": OTHER_SPACINGS}
# Interfaccia in un altro filamento: solo l'interfaccia nel filamento 2, il
# resto del supporto nel filamento del pezzo (il filamento speciale costa
# di più). Distanza 0; la spaziatura la decide la prova «altro» (o piena).
SUPPORT_OTHER_SET = {
    "support_interface_filament": "2",
    "support_filament": "0",
    "support_top_z_distance": "0",
    "support_bottom_z_distance": "0",
    "support_interface_spacing": "0",
    "support_interface_top_layers": "3",
    "support_interface_not_for_body": "1",
}
# Prova della spaziatura dell'interfaccia (support_interface_spacing):
# distanza fra le righe dell'ultimo strato del supporto, 0 = piena.
INTERFACE_SPACINGS = (0.5, 0.3, 0.2, 0.0)


def support_ledge(n: int) -> trimesh.Trimesh:
    """Mensolina: colonna 10x12x16 con un ripiano che sporge di 20 mm
    (fondo piatto a 12 mm, da sostenere) e n puntini in cima alla colonna."""
    parts = [_box(0, 0, 0, 10, 12, 16), _box(10, 0, 12, 30, 12, 16)]
    for i in range(n):
        y0 = 0.9 + i * 2.1
        parts.append(_box(3.5, y0, 16, 6.5, y0 + 1.5, 17.0))
    return _concat(parts)


def support_3mf(sp: Dict[str, Any]) -> bytes:
    """Piatto della prova: una mensolina per valore, ognuna con il suo
    (distanza dal pezzo o, nella prova dell'interfaccia, spaziatura delle
    righe). Con l'interfaccia in un altro filamento il progetto ha due
    filamenti: il pezzo sul primo, l'interfaccia sul secondo."""
    from .color_export import write_3mf_plate

    spacing = sp["test"] == "interfaccia" or sp.get("variant") == "altro"
    key = "support_interface_spacing" if spacing else "support_top_z_distance"
    groups, settings = [], []
    for i, val in enumerate(sp["values"]):
        m = support_ledge(i + 1)
        c = m.bounds[0][:2] + m.extents[:2] / 2
        v = (m.vertices - [c[0], c[1], 0]).tolist()
        name = f"mensola {i + 1} ({val:.2f} mm)"
        groups.append((name, [(name, 0, v, m.faces.tolist())], (0.0, i * 20.0)))
        settings.append({key: f"{val:.2f}"})
    colors = {0: "#FFFFFF", 1: "#5B8DEF"} if sp.get("variant") == "altro" else {0: "#FFFFFF"}
    return write_3mf_plate(groups, colors, object_settings=settings)


def is_plate_test(sp: Dict[str, Any]) -> bool:
    """Prove fatte di mensoline (3MF con un'impostazione per oggetto)."""
    return sp["test"] in ("supporti", "interfaccia", "rapida")


# ------------------------------------------- calibrazione rapida (2026-12-13)
# (richiesta dell'utente: «una stampa con poco materiale per tutte le
# calibrazioni di un filamento nuovo») La temperatura cambia per tutto il
# piatto (l'ugello è uno) e le altre prove dipendono da lei: quindi prima la
# torre delle temperature, poi UN piatto con
# - 5 blocchetti del flusso, ognuno con il suo print_flow_ratio (impostazione
#   dell'oggetto: misurato nel G-code di U1 e A1 mini, l'estrusione esce
#   esattamente 0,90/0,95/1,00/1,05/1,10);
# - 5 mensoline dei supporti (support_top_z_distance per oggetto);
# - la torre della retrazione (valore che cambia salendo, come la prova sola).
# Il pressure advance resta a parte: cambia per tutta la testina.

def flow_block(n: int) -> trimesh.Trimesh:
    """Blocchetto del flusso 20x20x3,6 con n puntini su un bordo in cima."""
    h = FLOW_BASE_H + FLOW_BLOCK_H
    parts = [_box(0, 0, 0, 20, 20, h)]
    for i in range(n):
        x0 = 1.5 + i * 2.6
        parts.append(_box(x0, 1.0, h, x0 + 1.6, 3.0, h + 1.0))
    return _concat(parts)


def retraction_tower(sp: Dict[str, Any]) -> trimesh.Trimesh:
    h = BASE_H + len(sp["retr"]) * RETR_SEG_H
    return _concat([_box(0, 0, 0, 56, 10, BASE_H), _box(1, 1, BASE_H, 9, 9, h),
                    _box(47, 1, BASE_H, 55, 9, h)])


def rapid_3mf(sp: Dict[str, Any]) -> bytes:
    from .color_export import write_3mf_plate

    groups, settings = [], []

    def add(name: str, m: trimesh.Trimesh, at: Tuple[float, float], st: Dict[str, str]) -> None:
        c = m.bounds[0][:2] + m.extents[:2] / 2
        v = (m.vertices - [c[0], c[1], 0]).tolist()
        groups.append((name, [(name, 0, v, m.faces.tolist())], at))
        settings.append(st)

    for i, f in enumerate(sp["flow"]):
        add(f"flusso {i + 1} ({f:.2f})", flow_block(i + 1), (i * 25.0, 0.0), {"print_flow_ratio": f"{f:.2f}"})
    for i, g in enumerate(sp["support"]):
        add(f"mensola {i + 1} ({g:.2f} mm)", support_ledge(i + 1), (i * 35.0, 30.0),
            {"support_top_z_distance": f"{g:.2f}"})
    add("retrazione", retraction_tower(sp), (0.0, 50.0), {})
    return write_3mf_plate(groups, {0: "#FFFFFF"}, object_settings=settings)


def plate_3mf(sp: Dict[str, Any]) -> bytes:
    return rapid_3mf(sp) if sp["test"] == "rapida" else support_3mf(sp)


def _retr_sub(sp: Dict[str, Any]) -> Dict[str, Any]:
    return {"test": "retrazione", "values": sp["retr"], "seg_h": sp["seg_h"], "base_h": sp["base_h"]}


def result_rapid(sp: Dict[str, Any], choices: Dict[str, Optional[int]],
                 current: Dict[str, float]) -> Dict[str, float]:
    """Le tre scelte della calibrazione rapida (indice da 0, None = salta)."""
    out: Dict[str, float] = {}
    subs = {"flusso": {"test": "flusso", "values": sp["flow"]},
            "supporti": {"test": "supporti", "values": sp["support"], "variant": "normale"},
            "retrazione": _retr_sub(sp)}
    for k, sub in subs.items():
        c = choices.get(k)
        if c is not None:
            out.update(result_value(sub, c, current))
    if not out:
        raise CalibrationError("Scegli almeno un valore.")
    return out


def process_set(sp: Dict[str, Any]) -> Dict[str, str]:
    """Impostazioni di processo per la prova: niente skirt/brim (i blocchi
    del flusso si riconoscono dalla posizione), torre cava del PA a pareti
    sottili senza riempimento."""
    out = {"skirt_loops": "0", "brim_type": "no_brim"}
    if sp["test"] == "pa":
        out.update({"wall_loops": "2", "sparse_infill_density": "0%",
                    "top_shell_layers": "0", "bottom_shell_layers": "3"})
    if sp["test"] in ("flusso", "rapida"):
        out.update({"top_shell_layers": "5", "sparse_infill_density": "20%"})
    if is_plate_test(sp):
        # supporti normali solo sotto i ripiani; l'interfaccia come di serie
        out.update({"enable_support": "1", "support_type": "normal(auto)",
                    "support_threshold_angle": "30"})
    if sp.get("variant") == "altro":
        # interfaccia nel secondo filamento a distanza 0; la spaziatura la
        # mette ogni mensolina (impostazione dell'oggetto, vince sul piatto)
        out.update(SUPPORT_OTHER_SET)
    return out


def filament_set(sp: Dict[str, Any]) -> Dict[str, Any]:
    """Impostazioni del filamento per la prova."""
    if sp["test"] == "temperatura":
        t = str(sp["values"][0])
        return {"nozzle_temperature": [t], "nozzle_temperature_initial_layer": [t]}
    if sp["test"] == "pa":
        return {"adaptive_pressure_advance": ["0"], "enable_pressure_advance": ["1"]}
    return {}


# ---------------------------------------------------------------- G-code

_NUM = r"[-+]?\d*\.?\d+"
# altezza dello strato: ";Z:0.4" (OrcaSlicer) o "; Z_HEIGHT: 0.4" (Bambu)
_Z_TAG = re.compile(r"^;\s*(?:Z|Z_HEIGHT):\s*(" + _NUM + ")")
_LAYER = ("; CHANGE_LAYER", ";LAYER_CHANGE")


_SKIP_TYPES = ("custom", "prime tower", "wipe tower", "skirt", "brim")


def _is_layer(line: str) -> bool:
    return line.startswith(_LAYER)


def _feature(line: str) -> Optional[str]:
    """Tipo di linea: ";TYPE:Outer wall" o "; FEATURE: Outer wall"."""
    if line.startswith(";TYPE:"):
        return line[6:].strip().lower()
    if line.startswith("; FEATURE:"):
        return line[10:].strip().lower()
    return None
_WORD = re.compile(r"([A-Z])(" + _NUM + ")")


def _fmt(v: float) -> str:
    s = f"{v:.5f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def _pa_cmd(dialect: str, value: float) -> str:
    if dialect == "klipper":
        return f"SET_PRESSURE_ADVANCE ADVANCE={value:.4f} ; FabCompass prova PA"
    return f"M900 K{value:.4f} ; FabCompass prova PA"


def _retr_cmd(dialect: str, length: float) -> str:
    if dialect == "klipper":
        return f"SET_RETRACTION RETRACT_LENGTH={length:.2f} ; FabCompass prova retrazione"
    return f"M207 S{length:.2f} ; FabCompass prova retrazione"


def segment_index(z: float, base_h: float, seg_h: float, n: int) -> int:
    if z <= base_h:
        return 0
    return max(0, min(n - 1, int(math.floor((z - base_h - 1e-6) / seg_h))))


def _config_value(lines: List[str], key: str) -> Optional[str]:
    pat = re.compile(r"^;\s*" + re.escape(key) + r"\s*=\s*(.*)$")
    for line in reversed(lines):
        m = pat.match(line)
        if m:
            return m.group(1).strip()
    return None


def _first_float(v: Optional[str], default: float) -> float:
    if not v:
        return default
    try:
        return float(v.split(",")[0].strip().strip('"'))
    except ValueError:
        return default


def flow_clusters(xs: List[float], n: int) -> List[Tuple[float, float]]:
    """Intervalli X dei blocchi del flusso: i punti di estrusione si
    raggruppano attorno a n blocchi separati da spazi vuoti."""
    if not xs:
        return []
    arr = np.sort(np.asarray(xs, dtype=float))
    gaps = np.diff(arr)
    if len(gaps) < n - 1:
        return []
    cut = np.sort(np.argsort(gaps)[-(n - 1):]) if n > 1 else np.array([], dtype=int)
    out = []
    start = 0
    for c in list(cut) + [len(arr) - 1]:
        out.append((float(arr[start]), float(arr[c])))
        start = c + 1
    return out


def postprocess(gcode_path: str, sp: Dict[str, Any], dialect: str) -> Dict[str, Any]:
    """Riscrive il G-code della prova (in place). Ritorna un riassunto."""
    test = sp["test"]
    if test == "incastri":
        return {}  # stampa normale: cambiano le misure, non il G-code
    path = Path(gcode_path)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if test == "flusso":
        new, info = _rewrite_flow(lines, sp)
    elif test == "rapida":
        # il flusso e i supporti li fa lo slicer (impostazioni degli oggetti)
        new, info = _insert_per_height(lines, _retr_sub(sp), dialect)
    else:
        new, info = _insert_per_height(lines, sp, dialect)
    path.write_text("\n".join(new) + "\n", encoding="utf-8")
    return info


def _insert_per_height(lines: List[str], sp: Dict[str, Any], dialect: str) -> Tuple[List[str], Dict[str, Any]]:
    test = sp["test"]
    out: List[str] = []
    current = None
    changes = 0
    firmware_retract = any(ln.startswith("G10") for ln in lines)
    fil = _config_value(lines, "filament_retraction_length")
    retr_profile = _first_float(fil if fil and "nil" not in fil else _config_value(lines, "retraction_length"), 0.8)
    retr_now = retr_profile
    rel_e = True
    for raw in lines:
        line = raw.rstrip()
        m = _Z_TAG.match(line)
        if m:
            out.append(line)
            z = float(m.group(1))
            if test == "temperatura":
                i = segment_index(z, sp["base_h"], sp["seg_h"], len(sp["values"]))
                val = sp["values"][i]
                if val != current:
                    out.append(f"M104 S{val} ; FabCompass prova temperatura")
                    current = val
                    changes += 1
            elif test == "pa":
                h = max(0.0, z - sp["base_h"])
                val = round(min(sp["end"], sp["start"] + sp["per_mm"] * h), 4)
                if val != current:
                    out.append(_pa_cmd(dialect, val))
                    current = val
                    changes += 1
            elif test == "retrazione":
                i = segment_index(z, sp["base_h"], sp["seg_h"], len(sp["values"]))
                val = sp["values"][i]
                if val != current:
                    current = val
                    retr_now = val
                    changes += 1
                    if firmware_retract:
                        out.append(_retr_cmd(dialect, val))
                    else:
                        out.append(f"; FabCompass prova retrazione {val:.2f} mm")
            continue
        if test == "retrazione" and not firmware_retract:
            up = line.upper()
            if up.startswith("M83"):
                rel_e = True
            elif up.startswith("M82"):
                rel_e = False
            if rel_e and (up.startswith("G1 ") or up.startswith("G0 ")) and current is not None:
                words = dict(_WORD.findall(line.split(";")[0].upper()))
                if "E" in words:
                    e = float(words["E"])
                    has_xy = "X" in words or "Y" in words
                    # retrazione (anche durante il wipe) e ritorno del filo
                    if e < 0 or (e > 0 and not has_xy):
                        f = retr_now / retr_profile if retr_profile > 0 else 1.0
                        line = re.sub(r"E" + _NUM, "E" + _fmt(e * f), line.split(";")[0]).rstrip() + \
                            (" ;" + line.split(";", 1)[1] if ";" in line else "")
        out.append(line)
    if test == "retrazione" and not firmware_retract and not rel_e:
        raise CalibrationError("la prova della retrazione richiede l'estrusione relativa (M83)")
    return out, {"changes": changes}


def _rewrite_flow(lines: List[str], sp: Dict[str, Any]) -> Tuple[List[str], Dict[str, Any]]:
    n = len(sp["values"])
    top = FLOW_BASE_H + FLOW_BLOCK_H
    # 1) dove sono i blocchi: punti di estrusione sopra la base
    pts: List[Tuple[float, float, float]] = []
    in_layers = False
    typ = ""
    x = y = z = 0.0
    for line in lines:
        if _is_layer(line):
            in_layers = True
        mz = _Z_TAG.match(line)
        if mz:
            z = float(mz.group(1))
        ft = _feature(line)
        if ft is not None:
            typ = ft
        if line.startswith("G1 ") or line.startswith("G0 "):
            w = dict(_WORD.findall(line.split(";")[0].upper()))
            x = float(w.get("X", x))
            y = float(w.get("Y", y))
            if (in_layers and z > FLOW_BASE_H + 0.05 and typ not in _SKIP_TYPES
                    and "E" in w and float(w["E"]) > 0 and ("X" in w or "Y" in w)):
                pts.append((x, y, z))
    if not pts:
        raise CalibrationError("non trovo i blocchi della prova del flusso nel G-code")
    arr = np.asarray(pts)
    axis = 0 if np.ptp(arr[:, 0]) >= np.ptp(arr[:, 1]) else 1
    ranges = flow_clusters(list(arr[:, axis]), n)
    if len(ranges) != n:
        raise CalibrationError("non trovo i blocchi della prova del flusso nel G-code")
    nub = arr[arr[:, 2] > top + 0.05]
    if len(nub):
        c = float(np.median(nub[:, axis]))
        first = min(range(n), key=lambda i: 0 if ranges[i][0] - 0.5 <= c <= ranges[i][1] + 0.5
                    else min(abs(c - ranges[i][0]), abs(c - ranges[i][1])))
        if first == n - 1:
            ranges = ranges[::-1]
    # 2) scala l'estrusione dentro ciascun blocco (E relativo o assoluto)
    out: List[str] = []
    rel_e = True
    e_old = e_new = 0.0
    x = y = z = 0.0
    in_layers = False
    for raw in lines:
        line = raw.rstrip()
        up = line.upper()
        if _is_layer(line):
            in_layers = True
        mz = _Z_TAG.match(line)
        if mz:
            z = float(mz.group(1))
        if up.startswith("M83"):
            rel_e = True
        elif up.startswith("M82"):
            rel_e = False
        elif up.startswith("G92") and "E" in up:
            w = dict(_WORD.findall(up.split(";")[0]))
            e_old = e_new = float(w.get("E", 0.0))
        if up.startswith("G1 ") or up.startswith("G0 "):
            code = line.split(";")[0]
            w = dict(_WORD.findall(code.upper()))
            x = float(w.get("X", x))
            y = float(w.get("Y", y))
            if "E" in w:
                e = float(w["E"])
                delta = e if rel_e else e - e_old
                f = 1.0
                if (in_layers and z > FLOW_BASE_H + 0.05 and delta > 0
                        and ("X" in w or "Y" in w)):
                    pos = x if axis == 0 else y
                    for (a, b), fac in zip(ranges, sp["values"]):
                        if a - 0.5 <= pos <= b + 0.5:
                            f = fac
                            break
                nd = delta * f
                if rel_e:
                    newe = nd
                else:
                    e_old = e
                    e_new += nd
                    newe = e_new
                comment = (" ;" + line.split(";", 1)[1]) if ";" in line else ""
                line = re.sub(r"E" + _NUM, "E" + _fmt(newe), code).rstrip() + comment
        out.append(line)
    return out, {"axis": "XY"[axis], "blocks": [[round(a, 2), round(b, 2)] for a, b in ranges]}


# ---------------------------------------------------------------- risultato


def result_value(sp: Dict[str, Any], choice: float, current: Dict[str, float]) -> Dict[str, float]:
    """Valore da salvare dalla scelta dell'utente:
    temperatura/retrazione/flusso -> indice del segmento o blocco (0 = primo);
    pa -> altezza misurata in mm dalla base."""
    test = sp["test"]
    if test == "pa":
        h = max(0.0, min(float(sp["height"]), float(choice)))
        return {"pressure_advance": round(sp["start"] + sp["per_mm"] * h, 4)}
    i = int(choice)
    if not 0 <= i < len(sp["values"]):
        raise CalibrationError("scelta fuori dall'intervallo della prova")
    v = sp["values"][i]
    if test == "supporti":
        # con l'interfaccia in un altro filamento si prova la spaziatura (la
        # distanza è 0) e il valore va a parte: vale solo per quelle stampe
        if sp.get("variant") == "altro":
            return {"support_interface_spacing_other": float(v)}
        return {"support_top_z": float(v)}
    if test == "interfaccia":
        return {"support_interface_spacing": float(v)}
    if test == "temperatura":
        return {"temperature": float(v)}
    if test == "retrazione":
        return {"retraction_length": float(v)}
    base = float(current.get("flow_ratio") or 1.0)
    return {"flow_ratio": round(base * float(v), 4)}


# ---------------------------------------------------------------- archivio


def _store_path() -> Path:
    return config.CALIBRATIONS_PATH


def load_all() -> Dict[str, Any]:
    try:
        data = json.loads(_store_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get_saved(machine_id: str, filament: str) -> Dict[str, Any]:
    return dict(((load_all().get(machine_id) or {}).get(filament or "") or {}))


def save(machine_id: str, filament: str, values: Dict[str, float]) -> Dict[str, Any]:
    data = load_all()
    m = data.setdefault(machine_id, {})
    cur = m.setdefault(filament or "", {})
    cur.update(values)
    cur["updated"] = time.strftime("%Y-%m-%d")
    p = _store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return dict(cur)


def reset(machine_id: str, filament: str) -> None:
    data = load_all()
    if machine_id in data and (filament or "") in data[machine_id]:
        del data[machine_id][filament or ""]
        p = _store_path()
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def joint_fit(machine_id: str) -> Dict[str, float]:
    """Correzioni degli incastri salvate per la stampante (mm, 0 = di serie)."""
    saved = (load_all().get(_JOINTS_KEY) or {}).get(machine_id) or {}
    return {k: float(saved.get(k) or 0.0) for k in JOINT_STEP}


def joint_result(current: Dict[str, float], answers: Dict[str, int]) -> Dict[str, float]:
    """answers: per incastro +1 = troppo stretto (piu' gioco), 0 = giusto,
    -1 = troppo largo (meno gioco)."""
    out = dict(current)
    for k, a in answers.items():
        if k not in JOINT_STEP:
            raise CalibrationError(f"incastro sconosciuto: {k}")
        a = int(a)
        if a not in (-1, 0, 1):
            raise CalibrationError("risposta: -1, 0 o 1")
        lo, hi = JOINT_LIMITS[k]
        out[k] = round(min(hi, max(lo, out.get(k, 0.0) + a * JOINT_STEP[k])), 3)
    return out


def save_joint_fit(machine_id: str, values: Dict[str, float]) -> Dict[str, Any]:
    data = load_all()
    cur = data.setdefault(_JOINTS_KEY, {}).setdefault(machine_id, {})
    cur.update({k: float(values[k]) for k in JOINT_STEP if k in values})
    cur["updated"] = time.strftime("%Y-%m-%d")
    p = _store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return dict(cur)


def reset_joint_fit(machine_id: str) -> None:
    data = load_all()
    if machine_id in (data.get(_JOINTS_KEY) or {}):
        del data[_JOINTS_KEY][machine_id]
        _store_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def filament_overrides(saved: Dict[str, Any]) -> Dict[str, Any]:
    """Valori salvati -> chiavi del profilo filamento di OrcaSlicer."""
    out: Dict[str, Any] = {}
    if saved.get("temperature"):
        t = _fmt(float(saved["temperature"]))
        out["nozzle_temperature"] = [t]
        out["nozzle_temperature_initial_layer"] = [t]
    if saved.get("flow_ratio"):
        out["filament_flow_ratio"] = [_fmt(float(saved["flow_ratio"]))]
    if saved.get("pressure_advance") is not None and "pressure_advance" in saved:
        out["enable_pressure_advance"] = ["1"]
        out["pressure_advance"] = [_fmt(float(saved["pressure_advance"]))]
    if saved.get("retraction_length"):
        out["filament_retraction_length"] = [_fmt(float(saved["retraction_length"]))]
    return out


def process_overrides_saved(saved: Dict[str, Any]) -> Dict[str, str]:
    """Valori salvati che vanno nel profilo di processo (non del filamento):
    distanza dei supporti e spaziatura dell'interfaccia trovate con le
    prove (0 è un valore valido: si controlla None, non la verità)."""
    out: Dict[str, str] = {}
    if saved.get("support_top_z") is not None:
        out["support_top_z_distance"] = _fmt(float(saved["support_top_z"]))
    if saved.get("support_interface_spacing") is not None:
        out["support_interface_spacing"] = _fmt(float(saved["support_interface_spacing"]))
    return out


def support_other_set(saved: Dict[str, Any]) -> Dict[str, str]:
    """Impostazioni dell'interfaccia in un altro filamento, con la
    spaziatura trovata dalla prova «altro» (se c'è; altrimenti piena)."""
    out = dict(SUPPORT_OTHER_SET)
    if saved.get("support_interface_spacing_other") is not None:
        out["support_interface_spacing"] = _fmt(float(saved["support_interface_spacing_other"]))
    return out


def current_values(f_preset: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """Valori del profilo filamento (prima colonna) per mostrarli."""
    def first(key):
        v = f_preset.get(key)
        if isinstance(v, list):
            v = v[0] if v else None
        try:
            return float(v) if v not in (None, "", "nil") else None
        except (TypeError, ValueError):
            return None
    return {"temperature": first("nozzle_temperature"),
            "flow_ratio": first("filament_flow_ratio"),
            "pressure_advance": first("pressure_advance"),
            "retraction_length": first("filament_retraction_length")}

# ------------------------------------------------- filamenti veri (2026-12-13)
# Alla fine di una prova l'utente dice di che filamento si tratta (marca, tipo,
# colore). I valori si salvano anche per «marca + tipo» (il colore non cambia
# la calibrazione, ma si ricorda su quali colori è stata fatta), così il
# Magazzino sa quali bobine sono calibrate e due marche sullo stesso profilo
# di OrcaSlicer non si sovrascrivono: «Usa queste calibrazioni» le rimette.

_FILAMENTS_KEY = "_filamenti"
CALIB_VALUE_KEYS = ("temperature", "flow_ratio", "pressure_advance", "retraction_length",
                    "support_top_z", "support_interface_spacing",
                    "support_interface_spacing_other")


def filament_key(vendor: str, material: str) -> str:
    """'Sunlu ', 'pla+' -> 'sunlu|pla+' (maiuscole e spazi non contano)."""
    norm = lambda x: " ".join(str(x or "").split()).lower()
    v, m = norm(vendor), norm(material)
    if not v or not m:
        raise CalibrationError("Scrivi marca e tipo del filamento.")
    return f"{v}|{m}"


def _write(data: Dict[str, Any]) -> None:
    p = _store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def filament_links(machine_id: Optional[str] = None) -> Dict[str, Any]:
    """{machine_id: {chiave: {vendor, material, preset, colors, tests, values}}}."""
    allf = load_all().get(_FILAMENTS_KEY) or {}
    if machine_id is not None:
        return dict(allf.get(machine_id) or {})
    return dict(allf)


def link_filament(machine_id: str, preset: str, test: str, vendor: str, material: str,
                  color: Optional[str] = None, color_name: Optional[str] = None) -> Dict[str, Any]:
    """Lega i valori appena salvati per (stampante, profilo) al filamento vero.
    Se il profilo era calibrato per un altro filamento, il profilo prende i
    valori di questo (quelli dell'altro restano salvati sotto il suo nome)."""
    key = filament_key(vendor, material)
    data = load_all()
    m = data.setdefault(machine_id, {})
    cur = m.setdefault(preset or "", {})
    fil = data.setdefault(_FILAMENTS_KEY, {}).setdefault(machine_id, {}).setdefault(key, {})
    fil["vendor"] = " ".join(str(vendor).split())
    fil["material"] = " ".join(str(material).split())
    fil["preset"] = preset or ""
    vals = fil.setdefault("values", {})
    keys = [k for k in CALIB_VALUE_KEYS if k in cur]
    if cur.get("filamento") not in (None, key):
        # il profilo era di un altro filamento: tengo solo i valori di questa prova
        keys = [k for k in result_keys(test) if k in cur]
    for k in keys:
        vals[k] = cur[k]
    today = time.strftime("%Y-%m-%d")
    for t in (("flusso", "supporti", "retrazione") if test == "rapida" else (test,)):
        fil.setdefault("tests", {})[t] = today
    if color:
        c = str(color).strip().lower()
        if not c.startswith("#"):
            c = "#" + c
        fil.setdefault("colors", {})[c[:7]] = (color_name or "").strip()
    fil["updated"] = today
    # il profilo ora è di questo filamento, con i suoi valori
    m[preset or ""] = {**vals, "filamento": key, "updated": today}
    _write(data)
    return {"key": key, **fil}


def result_keys(test: str) -> tuple:
    return {
        "temperatura": ("temperature",),
        "flusso": ("flow_ratio",),
        "pa": ("pressure_advance",),
        "retrazione": ("retraction_length",),
        "supporti": ("support_top_z", "support_interface_spacing_other"),
        "interfaccia": ("support_interface_spacing",),
        "rapida": ("flow_ratio", "support_top_z", "retraction_length"),
    }.get(test, ())


def apply_filament(machine_id: str, key: str) -> Dict[str, Any]:
    """«Usa queste calibrazioni»: il profilo del filamento prende i valori
    salvati per questa marca e tipo."""
    data = load_all()
    fil = ((data.get(_FILAMENTS_KEY) or {}).get(machine_id) or {}).get(key)
    if not fil:
        raise CalibrationError("Questo filamento non ha calibrazioni su questa stampante.")
    preset = fil.get("preset") or ""
    data.setdefault(machine_id, {})[preset] = {**(fil.get("values") or {}), "filamento": key,
                                                 "updated": time.strftime("%Y-%m-%d")}
    _write(data)
    return {"preset": preset, "saved": data[machine_id][preset]}
