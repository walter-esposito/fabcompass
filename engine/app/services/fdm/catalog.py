"""Catalogo stampanti di OrcaSlicer -> profili macchina FabCompass.

OrcaSlicer installa i preset ufficiali di ~60 produttori (resources/
profiles/<Vendor>/machine/*.json, ~780 stampanti con ugello): area di
stampa, ugello, firmware, procedura di avvio, qualita' e filamenti
compatibili. Qui li si elenca (catalogo) e da uno si crea un profilo
FabCompass che usa i preset di sistema (slicer.system, vedi presets.py):
l'utente sceglie marca -> modello -> ugello e la stampante e' subito
pronta, senza scrivere JSON.

I profili creati stanno in config.USER_MACHINES_DIR (~/.orcaforge/
machines), separati da quelli di engine/profiles (che vincono sugli id).
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import presets

# Nomi dei produttori come li conosce l'utente (la cartella OrcaSlicer usa
# sigle o nomi tecnici).
_VENDOR_NAMES = {"BBL": "Bambu Lab", "Custom": "Generica (Klipper / Marlin / RRF)"}

# Firmware OrcaSlicer -> dialetto FabCompass (solo informativo: il G-code
# lo scrive OrcaSlicer con la procedura del produttore).
_FLAVOR = {"klipper": "klipper", "marlin": "marlin", "marlin2": "marlin",
           "reprapfirmware": "reprap", "repetier": "repetier"}

# Collegamento consigliato dal preset (host_type / firmware) -> tipo
# configurabile nel pannello Connessioni.
_HOST = {"prusalink": "prusalink", "octoprint": "octoprint"}

_SEARCH_PATHS = ["%LOCALAPPDATA%\\Programs\\OrcaSlicer", "C:\\Program Files\\OrcaSlicer",
                 "%LOCALAPPDATA%\\orcaforge-tools\\OrcaSlicer"]

ID_PREFIX = "orca_"


class CatalogError(Exception):
    pass


def _read(f: Path) -> Optional[Dict[str, Any]]:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


@lru_cache(maxsize=4)
def _machines(root: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """{vendor: {nome preset: dict}} dei soli preset macchina."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for vdir in sorted(Path(root).iterdir()):
        mdir = vdir / "machine"
        if not mdir.is_dir():
            continue
        idx: Dict[str, Dict[str, Any]] = {}
        for f in mdir.rglob("*.json"):
            d = _read(f)
            if d and d.get("name"):
                idx[str(d["name"])] = d
        if idx:
            out[vdir.name] = idx
    return out


def _flat(idx: Dict[str, Dict[str, Any]], name: str) -> Dict[str, Any]:
    chain, seen, cur = [], set(), name
    while cur and cur not in seen and cur in idx:
        seen.add(cur)
        chain.append(idx[cur])
        cur = idx[cur].get("inherits") or None
    out: Dict[str, Any] = {}
    for d in reversed(chain):
        out.update(d)
    return out


def _bed(flat: Dict[str, Any]) -> Optional[Dict[str, float]]:
    pts = presets._points(flat.get("printable_area"))
    try:
        z = float(flat.get("printable_height") or 0)
    except (TypeError, ValueError):
        z = 0.0
    if len(pts) < 3 or z <= 0:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return {"x": round(max(xs) - min(xs), 1), "y": round(max(ys) - min(ys), 1), "z": round(z, 1)}


def _nozzle(flat: Dict[str, Any]) -> Optional[float]:
    v = flat.get("nozzle_diameter")
    if isinstance(v, list):
        v = v[0] if v else None
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _vendor_name(root: Path, vendor: str) -> str:
    if vendor in _VENDOR_NAMES:
        return _VENDOR_NAMES[vendor]
    d = _read(root / f"{vendor}.json") or {}
    return str(d.get("name") or vendor)


def _entry(vendor: str, name: str, flat: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    bed, nozzle = _bed(flat), _nozzle(flat)
    if bed is None or nozzle is None:
        return None
    flavor = str(flat.get("gcode_flavor") or "marlin")
    return {
        "preset": name,
        "model": str(flat.get("printer_model") or name),
        "nozzle": nozzle,
        "bed": bed,
        "firmware": flavor,
        "multi_extruder": isinstance(flat.get("nozzle_diameter"), list) and len(flat["nozzle_diameter"]) > 1,
        "id": machine_id(vendor, name),
    }


def list_catalog(root: Path) -> List[Dict[str, Any]]:
    """[{vendor, name, models: [{model, variants: [entry...]}]}] ordinati."""
    vendors = []
    for vendor, idx in _machines(str(root)).items():
        models: Dict[str, List[Dict[str, Any]]] = {}
        for name, d in idx.items():
            if d.get("type") != "machine" or str(d.get("instantiation", "true")).lower() != "true":
                continue
            e = _entry(vendor, name, _flat(idx, name))
            if e:
                models.setdefault(e["model"], []).append(e)
        if not models:
            continue
        vendors.append({
            "vendor": vendor,
            "name": _vendor_name(root, vendor),
            "models": [{"model": m, "variants": sorted(v, key=lambda e: e["nozzle"])}
                       for m, v in sorted(models.items(), key=lambda kv: kv[0].lower())],
        })
    vendors.sort(key=lambda v: (v["vendor"] == "Custom", v["name"].lower()))
    return vendors


def machine_id(vendor: str, preset: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", f"{vendor} {preset}".lower()).strip("_")
    return ID_PREFIX + slug[:80]


def _pick(options: List[str], wanted: Any, prefer: List[str]) -> Optional[str]:
    """Il preset indicato dal produttore se compatibile, poi il primo che
    contiene una delle parole preferite, poi il primo."""
    wanted_list = wanted if isinstance(wanted, list) else [wanted]
    for w in wanted_list:
        for part in str(w or "").split(";"):
            if part.strip() in options:
                return part.strip()
    for p in prefer:
        for o in options:
            if p.lower() in o.lower():
                return o
    return options[0] if options else None


def make_profile(root: Path, vendor: str, preset: str) -> Dict[str, Any]:
    """Profilo FabCompass (dict di MachineProfile) per il preset scelto."""
    idx = _machines(str(root)).get(vendor)
    if not idx or preset not in idx or idx[preset].get("type") != "machine":
        raise CatalogError(f"stampante non trovata nel catalogo di OrcaSlicer: {vendor} / {preset}")
    flat = _flat(idx, preset)
    e = _entry(vendor, preset, flat)
    if e is None:
        raise CatalogError("il profilo di OrcaSlicer non indica area di stampa o ugello")
    lists = presets.list_presets(root, vendor, preset)
    process = _pick(lists["process"], flat.get("default_print_profile"),
                    ["0.20mm Standard", "0.20", "Standard", "0.2"])
    filament = _pick(lists["filament"], flat.get("default_filament_profile"),
                     ["Generic PLA @", "Generic PLA", "PLA"])
    if not process or not filament:
        raise CatalogError("OrcaSlicer non ha profili di qualità o filamento compatibili con questa stampante")
    brand = _vendor_name(root, vendor)
    name = e["model"] if abs(e["nozzle"] - 0.4) < 1e-6 else f"{e['model']} (ugello {e['nozzle']:g} mm)"
    firmware = e["firmware"]
    suggested = _HOST.get(str(flat.get("host_type") or "")) or ("moonraker" if firmware == "klipper" else None)
    if vendor == "BBL":
        suggested = "bambu_lan"
    system: Dict[str, Any] = {"vendor": vendor, "machine": preset, "process": process, "filament": filament}
    bed_type = flat.get("default_bed_type")
    if isinstance(bed_type, str) and bed_type.strip():
        system["bed_type"] = bed_type.strip()
    return {
        "id": e["id"],
        "name": name,
        "brand": brand,
        "model": e["model"],
        "process": "fdm",
        "bed": e["bed"],
        "home_origin": "min",
        "gcode_dialect": "bambu" if vendor == "BBL" else _FLAVOR.get(firmware, "marlin"),
        "postprocessor": "orca_slicer_cli",
        "spindle": {},
        "nozzle": {"diameter": e["nozzle"]},
        "slicer": {
            "executable": "OrcaSlicer",
            "env": "ORCASLICER_PATH",
            "search_paths": list(_SEARCH_PATHS),
            "timeout": 600,
            "system": system,
            "process": {},
        },
        "connection": {"type": "usb", "port": None, **({"suggested": suggested} if suggested else {})},
        "file_extension": ".gcode",
        "limits": {},
        "user_added": True,
        "catalog": {"source": "orcaslicer", "vendor": vendor, "preset": preset},
        "notes": (f"Aggiunta dal catalogo di OrcaSlicer ({brand} · {preset}): area, ugello, "
                  "procedura di avvio, qualità e filamenti sono quelli ufficiali del produttore "
                  "inclusi in OrcaSlicer. Non provata su questa macchina da FabCompass."),
    }


# ---------------------------------------------------------------- CNC / laser


def make_custom(body: Dict[str, Any]) -> Dict[str, Any]:
    """CNC o laser Grbl generici con le misure dell'utente (ValueError se
    i valori non hanno senso). Usano i post-processor gia' verificati
    (grbl_generic, grbl_laser)."""
    process = body.get("process")
    if process not in ("cnc", "laser"):
        raise ValueError("process deve essere cnc o laser")
    name = str(body.get("name") or "").strip()[:60]
    if not name:
        raise ValueError("dai un nome alla macchina")

    def num(key: str, lo: float, hi: float, default: Optional[float] = None) -> float:
        v = body.get(key, default)
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{key}: serve un numero") from None
        if not lo <= f <= hi:
            raise ValueError(f"{key}: fuori dai limiti ({lo:g}-{hi:g})")
        return f

    x, y = num("x", 50, 3000), num("y", 50, 3000)
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:50] or "macchina"
    base: Dict[str, Any] = {
        "id": f"custom_{process}_{slug}",
        "name": name,
        "brand": "Personalizzata",
        "model": "Grbl",
        "process": process,
        "home_origin": "min",
        "connection": {"type": "usb", "port": None, "baud": 115200},
        "file_extension": ".nc",
        "user_added": True,
    }
    if process == "cnc":
        z = num("z", 10, 500, 50)
        rpm = int(num("max_rpm", 1000, 60000, 10000))
        feed = int(num("max_feed", 300, 20000, 2000))
        base.update({
            "bed": {"x": x, "y": y, "z": z},
            "gcode_dialect": "grbl",
            "postprocessor": "grbl_generic",
            "spindle": {"max_rpm": rpm},
            "limits": {"max_feed": feed, "max_rapid": feed},
            "notes": "CNC Grbl aggiunta a mano: misure e velocità sono quelle inserite. "
                     "Controlla l'area con $130/$131/$132 e i giri massimi con $30 della macchina.",
        })
    else:
        w = num("max_power_w", 1, 100, 10)
        s_max = int(num("s_max", 1, 100000, 1000))
        speed = int(num("max_speed", 1000, 60000, 6000))
        base.update({
            "bed": {"x": x, "y": y, "z": 0.0},
            "gcode_dialect": "grbl_laser",
            "postprocessor": "grbl_laser",
            "spindle": {},
            "laser": {"max_power_w": w, "max_speed": speed, "power_unit": "percent",
                      "s_max": s_max, "default_power": 60, "laser_on": "M3", "laser_off": "M5"},
            "limits": {"max_feed": speed, "max_rapid": speed},
            "notes": "Laser Grbl aggiunto a mano: la potenza è quella OTTICA dichiarata (non quella "
                     "elettrica). s_max deve essere uguale a $30 della macchina (di solito 1000).",
        })
    return base
