"""Profili ufficiali di OrcaSlicer (stampante, processo, filamento).

OrcaSlicer installa in resources/profiles/<Vendor>/{machine,process,
filament}/*.json i preset di sistema dei produttori: per una Bambu Lab A1
mini contengono la procedura di avvio ufficiale (pulizia ugello,
livellamento, linea di spurgo), i limiti della macchina e le temperature
dei filamenti. Senza, lo slicing usa valori generici non adatti.

I preset sono a catena ("inherits": nome del genitore): qui vengono
risolti e appiattiti in un unico dict, da passare alla CLI con
--load-settings / --load-filaments. La macchina usa questa modalita' se il
suo profilo FabCompass ha:

    "slicer": {"system": {"vendor": "BBL",
                          "machine": "Bambu Lab A1 mini 0.4 nozzle",
                          "process": "0.20mm Standard @BBL A1M",
                          "filament": "Generic PLA @BBL A1M"}}

process/filament sono i default; l'utente puo' sceglierne altri tra quelli
compatibili (list_presets).
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from ... import config

# Libreria filamenti generici di OrcaSlicer: alcuni preset dei vendor
# ereditano da qui (es. "Generic PLA @base").
_SHARED_VENDORS = ("OrcaFilamentLibrary",)
_KINDS = ("machine", "process", "filament")
# chiavi di un modello "include" che non passano al preset che lo include
_META_KEYS = frozenset(("type", "name", "from", "instantiation", "inherits",
                        "include", "setting_id"))


class PresetError(Exception):
    pass


def _own_dir(exe: Optional[str]) -> Optional[Path]:
    """resources/profiles accanto all'eseguibile di OrcaSlicer."""
    if not exe:
        return None
    here = Path(exe).resolve().parent
    # sul Mac: OrcaSlicer.app/Contents/MacOS/OrcaSlicer e Contents/Resources
    for d in (here / "resources" / "profiles", here.parent / "Resources" / "profiles"):
        if d.is_dir():
            return d
    return None


def resources_dir(exe: Optional[str]) -> Optional[Path]:
    """Cartella da cui leggere i preset. OrcaSlicer 2.5+ ha solo i .opc,
    che non sappiamo leggere: allora valgono i profili ufficiali messi
    nell'installatore (scripts/orca_profiles_bundle.py)."""
    d = _own_dir(exe)
    if d and any(d.glob("*.opc")) and not any(d.glob("*/machine")) and (config.ORCA_PROFILES_DIR / "VERSIONE").is_file():
        return config.ORCA_PROFILES_DIR
    return d


def read_presets(folder: Path) -> Iterator[Dict[str, Any]]:
    """I preset di <vendor>/<tipo>: un file ciascuno (OrcaSlicer) oppure
    tutti insieme in <vendor>/<tipo>.tutti.json (quelli inclusi)."""
    whole = folder.with_name(folder.name + ".tutti.json")
    try:
        if whole.is_file():
            items = json.loads(whole.read_text(encoding="utf-8"))
            yield from (d for d in items if isinstance(d, dict) and d.get("name"))
            return
    except (OSError, ValueError):
        return
    if not folder.is_dir():
        return
    for f in folder.rglob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("name"):
            yield d


def packaged_profiles(exe: Optional[str]) -> bool:
    """OrcaSlicer 2.5+: i profili di sistema sono impacchettati in
    <vendor>.opc (formato binario, PR 14217) e la CLI si comporta in modo
    diverso (vedi slicer._adapt_for_cli_25)."""
    root = _own_dir(exe)
    return bool(root) and any(root.glob("*.opc"))


@lru_cache(maxsize=8)
def _index(root: str, vendor: str) -> Dict[Tuple[str, str], Dict[str, Any]]:
    idx: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for v in (*_SHARED_VENDORS, vendor):  # il vendor vince sui nomi uguali
        for kind in _KINDS:
            for d in read_presets(Path(root) / v / kind):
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
            if not idx and any(Path(root).glob("*.opc")):
                raise PresetError(
                    "Mancano i profili delle stampanti: reinstalla FabCompass. (Se lo avvii dal codice: "
                    "python scripts/orca_profiles_bundle.py nella cartella engine.)")
            raise PresetError(f"profilo {kind} non trovato in OrcaSlicer: {cur}")
        chain.append(d)
        cur = d.get("inherits") or None
    out: Dict[str, Any] = {}
    for d in reversed(chain):
        # OrcaSlicer 2.5: parte delle impostazioni sta in modelli a parte
        # ("include"; es. lo start G-code ufficiale dell'A1 mini in
        # "... template machine_start_gcode"). Valgono sopra i genitori
        # e sotto le chiavi del preset stesso. Senza, l'A1 mini usciva
        # con lo start G-code generico (linea a Y200 su un piatto da 180)
        # e i colori dipinti dei progetti sparivano.
        for inc in d.get("include") or []:
            t = idx.get((kind, str(inc)))
            if t is None:
                raise PresetError(f"modello {kind} non trovato in OrcaSlicer: {inc}")
            out.update({k: v for k, v in t.items() if k not in _META_KEYS})
        out.update(d)
    out.pop("inherits", None)
    out.pop("include", None)
    return out


def list_presets(root: Path, vendor: str, machine_name: str) -> Dict[str, List[str]]:
    """Processi e filamenti selezionabili e compatibili con la macchina."""
    return {k: list(v) for k, v in _list_presets(str(root), vendor, machine_name).items()}


@lru_cache(maxsize=64)
def _list_presets(root: str, vendor: str, machine_name: str) -> Dict[str, Tuple[str, ...]]:
    """Come in OrcaSlicer: compatibile se la stampante e' fra i
    compatible_printers, oppure se l'elenco e' vuoto e non c'e' una
    condizione (i filamenti "Generic ... @System" della libreria comune
    valgono per tutte: senza, ~230 stampanti del catalogo restavano senza
    filamento). Con elenco vuoto vale compatible_printers_condition
    (condition_ok: Prusa MK4S / CORE One hanno solo quella)."""
    idx = _index(root, vendor)
    try:
        mflat = flatten(Path(root), vendor, "machine", machine_name)
    except PresetError:
        mflat = {}
    out: Dict[str, List[str]] = {"process": [], "filament": []}
    for (kind, name), d in idx.items():
        if kind not in out or str(d.get("instantiation", "true")).lower() != "true":
            continue
        try:
            flat = flatten(Path(root), vendor, kind, name)
        except PresetError:
            continue
        compat = flat.get("compatible_printers") or []
        cond = str(flat.get("compatible_printers_condition") or "").strip()
        if machine_name in compat or (not compat and (not cond or condition_ok(cond, mflat))):
            out[kind].append(name)
    # prima i preset del produttore, poi quelli comuni (@System)
    return {k: tuple(sorted(v, key=lambda n: ("@System" in n, n.lower()))) for k, v in out.items()}


_CLAUSE = re.compile(
    r"^(?P<key>[a-z_]+)(?:\[(?P<i>\d+)\])?\s*(?:(?P<op>==|!=|=~|!~)\s*(?P<val>/.*/|\"[^\"]*\"|[-\d.]+))?$")


def condition_ok(cond: str, machine: Dict[str, Any]) -> bool:
    """compatible_printers_condition di OrcaSlicer, nella forma usata dai
    profili inclusi: clausole unite da "and" del tipo
    printer_notes=~/.*X.*/, printer_notes!~/.../, nozzle_diameter[0]==0.4,
    chiave nuda (vera se "1"/non vuota). Forme non riconosciute -> False
    (meglio non proporre un preset che proporne uno sbagliato)."""
    for part in re.split(r"\s+and\s+", cond.strip()):
        m = _CLAUSE.match(part.strip())
        if not m:
            return False
        v: Any = machine.get(m["key"])
        if m["i"] is not None:
            v = v[int(m["i"])] if isinstance(v, list) and len(v) > int(m["i"]) else None
        elif isinstance(v, list):
            v = v[0] if len(v) == 1 else ";".join(str(x) for x in v)
        op, val = m["op"], m["val"]
        if op is None:
            if str(v or "").strip() in ("", "0", "false"):
                return False
            continue
        if op in ("=~", "!~"):
            if not val.startswith("/"):
                return False
            try:
                hit = re.search(val[1:-1], str(v or ""), re.S) is not None
            except re.error:
                return False
            if hit != (op == "=~"):
                return False
            continue
        if val.startswith('"'):
            eq = str(v or "") == val[1:-1]
        else:
            try:
                eq = abs(float(v) - float(val)) < 1e-9
            except (TypeError, ValueError):
                return False
        if eq != (op == "=="):
            return False
    return True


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
        # Alcuni vendor (Prusa MK4S / CORE One) scrivono i G-code personali
        # come lista di una stringa: la GUI li accetta, la CLI li legge come
        # testo "['...']" ed esce con -100 ("invalid custom G-code").
        for k, v in list(d.items()):
            if k.endswith("_gcode") and isinstance(v, list) and len(v) == 1 and isinstance(v[0], str):
                d[k] = v[0]
    m["inherits"] = mname
    p["compatible_printers"] = [mname]
    f["compatible_printers"] = [mname]
    layer = str(m.get("layer_change_gcode") or "")
    if "G92 E0" not in layer:
        m["layer_change_gcode"] = (layer + "\n" if layer and not layer.endswith("\n") else layer) + "G92 E0\n"
    # Piatto montato di serie: senza indicazione la CLI usa "Cool Plate"
    # (35 C, o 0 C se il vendor non lo definisce: U1 con un STL usciva con
    # M140 S0). Le stampanti supportate montano PEI texturizzato; il
    # profilo FabCompass puo' indicarne un altro con slicer.system.bed_type.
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
        if cur is None and isinstance(hot, list):
            # Prusa / Anker / Artillery non lo definiscono affatto: la CLI
            # usava il suo default (45 C invece dei 60 del PLA).
            f[key] = list(hot)
            continue
        if not isinstance(cur, list) or not isinstance(hot, list) or len(cur) != len(hot):
            continue
        f[key] = [h if str(c).strip() in ("", "0") else c for c, h in zip(cur, hot)]
