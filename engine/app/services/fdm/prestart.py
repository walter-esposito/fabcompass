"""Cose che la stampante fa prima di stampare, scelte per stampante
(2026-12-14, richiesta utente): livellamento del piatto, calibrazione del
flusso, controllo delle vibrazioni. Tutte facoltative.

Ogni stampante accetta le sue, nel comando di avvio:
- Bambu Lab (A1 mini, P1, X1): comando MQTT project_file, campi
  bed_leveling / flow_cali / vibration_cali, gli stessi di Bambu Studio.
  Lo start G-code ufficiale li legge con «M1002 judge_flag».
- Snapmaker U1: SDCARD_PRINT_FILE_WITH_PARAMETERS BED_LEVEL= FLOW_CALIBRATE=
  (u1-klipper, print_task_config.py). Il firmware azzera le due scelte a
  fine stampa (reset_print_info) e la riga SET_PRINT_AUTO_BED_LEVELING
  dello start G-code non la conosce: senza BED_LEVEL=1 la U1 salta
  BED_MESH_CALIBRATE e riusa il livellamento vecchio.
Le altre stampanti (OctoPrint, PrusaLink, Klipper generico) fanno quello
che c'è nel loro G-code di avvio: niente scelte.

Le scelte restano salvate in fdm_prefs.json accanto allo spurgo
(purge.py): {machine_id: {"prestart": {"livellamento": true, ...}}}.
"""

import json
from pathlib import Path
from typing import Dict, List, Optional

from ... import config

# id -> testo, spiegazione, valore di serie, per famiglia di stampante.
# Valori di serie = quello che FabCompass faceva già sulla A1 mini
# (livellamento sì, il resto no); sulla U1 il livellamento passa a sì,
# come propone di serie lo schermo della stampante.
_OPTIONS: Dict[str, List[dict]] = {
    "bambu": [
        {"id": "livellamento", "label": "Livellamento del piatto", "default": True,
         "hint": "La stampante tocca il piatto in tanti punti e corregge l'altezza "
                 "del primo strato dove il piatto non è perfettamente dritto. "
                 "Circa 2–3 minuti in più: lascialo acceso se il primo strato non "
                 "attacca bene o se hai cambiato piatto."},
        {"id": "flusso", "label": "Calibrazione del flusso", "default": False,
         "hint": "Prima di partire la stampante prova il filamento e regola da sola "
                 "quanto spingere nelle curve e negli angoli (pressure advance). "
                 "Circa 1–2 minuti in più: utile con un filamento nuovo o diverso."},
        {"id": "vibrazioni", "label": "Controllo delle vibrazioni", "default": False,
         "hint": "La stampante si scuote a varie velocità per imparare come vibra e "
                 "compensarlo (pareti senza onde). Fa rumore e dura qualche minuto: "
                 "basta ogni tanto, o dopo averla spostata."},
    ],
    "u1": [
        {"id": "livellamento", "label": "Livellamento del piatto", "default": True,
         "hint": "La stampante tocca il piatto in tanti punti e corregge l'altezza "
                 "del primo strato dove il piatto non è perfettamente dritto. "
                 "Qualche minuto in più. Spento, riusa il livellamento dell'ultima volta."},
        {"id": "flusso", "label": "Calibrazione del flusso", "default": False,
         "hint": "Prima di partire ogni testina usata prova il suo filamento e regola "
                 "quanto spingere nelle curve e negli angoli. Circa 1–2 minuti per "
                 "testina: utile con un filamento nuovo o diverso."},
    ],
}


async def family(client) -> Optional[str]:
    """Famiglia di stampante dal client di rete: "bambu", "u1" o None
    (client.prestart_family; la U1 si riconosce solo chiedendo a Moonraker)."""
    fn = getattr(client, "prestart_family", None)
    if fn is None:
        return None
    try:
        return await fn()
    except Exception:
        return None


def options(fam: Optional[str]) -> List[dict]:
    return [dict(o) for o in _OPTIONS.get(fam or "", [])]


def _path() -> Path:
    return config.FDM_PREFS_PATH


def _load() -> Dict[str, dict]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(machine_id: str, fam: Optional[str]) -> Dict[str, bool]:
    """Scelte valide per la famiglia (quelle mai toccate = di serie)."""
    saved = (_load().get(machine_id or "") or {}).get("prestart") or {}
    out = {}
    for o in _OPTIONS.get(fam or "", []):
        v = saved.get(o["id"]) if isinstance(saved, dict) else None
        out[o["id"]] = v if isinstance(v, bool) else o["default"]
    return out


def set_values(machine_id: str, fam: Optional[str], values: Dict[str, bool]) -> Dict[str, bool]:
    valid = {o["id"] for o in _OPTIONS.get(fam or "", [])}
    if not valid:
        raise ValueError("questa stampante non ha scelte prima della stampa")
    bad = [k for k in values if k not in valid]
    if bad:
        raise ValueError(f"scelta non valida per questa stampante: {', '.join(bad)}")
    data = _load()
    cur = data.setdefault(machine_id, {}).get("prestart")
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update({k: bool(v) for k, v in values.items()})
    data[machine_id]["prestart"] = cur
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return get(machine_id, fam)
