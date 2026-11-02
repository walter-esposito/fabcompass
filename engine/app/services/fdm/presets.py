"""Profili ufficiali di OrcaSlicer (stampante, processo, filamento).

OrcaSlicer installa in resources/profiles/<Vendor>/{machine,process,
filament}/*.json i preset di sistema dei produttori: per una Bambu Lab A1
mini contengono la procedura di avvio ufficiale (pulizia ugello,
livellamento, linea di spurgo), i limiti della macchina e le temperature
dei filamenti. Senza, lo slicing usa valori generici non adatti.

I preset sono a catena ("inherits": nome del genitore): qui vengono
risolti e appiattiti in un unico dict, da passare alla CLI con
--load-settings / --load-filaments. La macchina usa questa modalita' se il
suo profilo OrcaForge ha:

    "slicer": {"system": {"vendor": "BBL",
                          "machine": "Bambu Lab A1 mini 0.4 nozzle",
                          "process": "0.20mm Standard @BBL A1M",
                          "filament": "Generic PLA @BBL A1M"}}

process/filament sono i default; l'utente puo' sceglierne altri tra quelli
compatibili (list_presets).
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Libreria filamenti generici di OrcaSlicer: alcuni preset dei vendor
# ereditano da qui (es. "Generic PLA @base").
_SHARED_VENDORS = ("OrcaFilamentLibrary",)
_KINDS = ("machine", "process", "filament")


class PresetError(Exception):
    pass


def resources_dir(exe: Optional[str]) -> Optional[Path]:
    """resources/profiles accanto all'eseguibile di OrcaSlicer."""
    if not exe:
        return None
    d = Path(exe).resolve().parent / "resources" / "profiles"
    return d if d.is_dir() else None


@lru_cache(maxsize=8)
def _index(root: str, vendor: str) -> Dict[Tuple[str, str], Dict[str, Any]]:
    idx: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for v in (*_SHARED_VENDORS, vendor):  # il vendor vince sui nomi uguali
        for kind in _KINDS:
            base = Path(root) / v / kind
            if not base.is_dir():
                continue
            for f in base.rglob("*.json"):
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(d, dict) and d.get("name"):
                    idx[(kind, str(d["name"]))] = d
    return idx


def flatten(root: Path, vendor: str, kind: str, name: str) -> Dict[str, Any]:
    """Preset appiattito (genitori risolti; il figlio vince)."""
    idx = _index(str(root), vendor)
    chain: List[Dict[str, Any]] = []
    seen = set()
    cur: Optional[str] = name
    while cur:
        if cur in seen:
            raise PresetError(f"profilo {kind} con eredità circolare: {cur}")
        seen.add(cur)
        d = idx.get((kind, cur))
        if d is None:
            raise PresetError(f"profilo {kind} non trovato in OrcaSlicer: {cur}")
        chain.append(d)
        cur = d.get("inherits") or None
    out: Dict[str, Any] = {}
    for d in reversed(chain):
        out.update(d)
    out.pop("inherits", None)
    return out


def list_presets(root: Path, vendor: str, machine_name: str) -> Dict[str, List[str]]:
    """Processi e filamenti selezionabili e compatibili con la macchina."""
    idx = _index(str(root), vendor)
    out: Dict[str, List[str]] = {"process": [], "filament": []}
    for (kind, name), d in idx.items():
        if kind not in out or str(d.get("instantiation", "true")).lower() != "true":
            continue
        try:
            compat = flatten(root, vendor, kind, name).get("compatible_printers") or []
        except PresetError:
            continue
        if machine_name in compat:
            out[kind].append(name)
    for k in out:
        out[k].sort()
    return out


DEFAULT_BED_TYPE = "Textured PEI Plate"


def build_system_presets(
    root: Path,
    system: Dict[str, Any],
    process_name: Optional[str] = None,
    filament_name: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """(machine, process, filament) pronti per la CLI.

    La CLI controlla che process e filamento siano compatibili con
    l'"inherits" della macchina: dopo l'appiattimento li si allinea
    esplicitamente al nome della macchina. layer_change_gcode riceve
    "G92 E0" se manca: la validazione della CLI lo richiede con
    l'estrusione relativa (la GUI la salta per le Bambu)."""
    vendor = str(system["vendor"])
    mname = str(system["machine"])
    m = flatten(root, vendor, "machine", mname)
    p = flatten(root, vendor, "process", process_name or str(system["process"]))
    f = flatten(root, vendor, "filament", filament_name or str(system["filament"]))
    for d in (m, p, f):
        d["from"] = "User"
    m["inherits"] = mname
    p["compatible_printers"] = [mname]
    f["compatible_printers"] = [mname]
    layer = str(m.get("layer_change_gcode") or "")
    if "G92 E0" not in layer:
        m["layer_change_gcode"] = (layer + "\n" if layer and not layer.endswith("\n") else layer) + "G92 E0\n"
    # Piatto montato di serie: senza indicazione la CLI usa "Cool Plate"
    # (35 C, o 0 C se il vendor non lo definisce: U1 con un STL usciva con
    # M140 S0). Le stampanti supportate montano PEI texturizzato; il
    # profilo OrcaForge puo' indicarne un altro con slicer.system.bed_type.
    p["curr_bed_type"] = str(system.get("bed_type") or DEFAULT_BED_TYPE)
    _fill_textured_plate(f)
    _drop_border_exclusion(m)
    return m, p, f


def _points(values) -> list:
    out = []
    for v in values or []:
        try:
            x, y = str(v).lower().split("x")
            out.append((float(x), float(y)))
        except ValueError:
            return []
    return out


def _drop_border_exclusion(m: Dict[str, Any]) -> None:
    """Esclusione "a cornice" -> nessuna esclusione.

    Alcuni profili ufficiali (Anycubic Kobra 3) descrivono un bordo di
    2 mm come UN poligono (quadrato esterno + quadrato interno). La CLI lo
    tratta come un'area che copre tutto il piatto: "too close to exclusion
    area" / "Nothing to be sliced" anche per un cubo al centro (verificato
    su OrcaSlicer 2.3.1). Se l'esclusione racchiude l'intero piatto non e'
    una zona vera ma una cornice: la si toglie (il pezzo resta comunque
    dentro l'area stampabile)."""
    excl = _points(m.get("bed_exclude_area"))
    bed = _points(m.get("printable_area"))
    if len(excl) < 3 or len(bed) < 3:
        return
    ex0, ex1 = min(p[0] for p in excl), max(p[0] for p in excl)
    ey0, ey1 = min(p[1] for p in excl), max(p[1] for p in excl)
    bx0, bx1 = min(p[0] for p in bed), max(p[0] for p in bed)
    by0, by1 = min(p[1] for p in bed), max(p[1] for p in bed)
    if ex0 <= bx0 and ey0 <= by0 and ex1 >= bx1 and ey1 >= by1:
        m["bed_exclude_area"] = []


def _fill_textured_plate(f: Dict[str, Any]) -> None:
    """Piatto texturizzato a 0 gradi -> temperatura del piatto liscio.

    Alcuni vendor (Snapmaker U1 in OrcaSlicer 2.x) definiscono solo
    hot_plate_temp: textured_plate_temp resta lo 0 della base generica,
    ma i progetti e la CLI usano "Textured PEI Plate" e il G-code esce
    con M140 S0 / M190 S0 (piatto freddo, pezzo che si stacca; visto su
    U1 reale). Lo slicer di Snapmaker usa lo stesso valore per i due."""
    for key, hot_key in (
        ("textured_plate_temp", "hot_plate_temp"),
        ("textured_plate_temp_initial_layer", "hot_plate_temp_initial_layer"),
    ):
        cur, hot = f.get(key), f.get(hot_key)
        if not isinstance(cur, list) or not isinstance(hot, list) or len(cur) != len(hot):
            continue
        f[key] = [h if str(c).strip() in ("", "0") else c for c, h in zip(cur, hot)]
