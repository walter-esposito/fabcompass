"""Controlli prima di usare una macchina (2026-12-13, richiesta dell'utente:
«icone che dicono subito se sono state fatte le calibrazioni base», per chi
non conosce queste cose e per i più distratti).

Per ogni macchina un elenco di controlli, con lo stato:
- «fatto» si capisce da solo quando FabCompass ha il dato (calibrazioni
  della stampa 3D per quel filamento, collegamento salvato, impostazioni
  Grbl lette dalla macchina);
- gli altri (occhiali, fuoco, prova del materiale, prime mosse...) si
  segnano dalla prova o dall'elenco e restano in readiness.json.

Le etichette sono in italiano: il frontend le traduce (sono chiavi di en.json).
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Dict, List, Optional

from .. import config

# Collegamenti senza invio diretto: si lavora col programma del produttore.
_HANDOFF = ("handoff",)


def _store_path():
    return config.READINESS_PATH


def load() -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads(_store_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data: Dict[str, Any]) -> None:
    p = _store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def mark(machine_id: str, item: str, done: bool = True) -> Dict[str, Any]:
    """Segna (o toglie) un controllo come fatto per la macchina."""
    data = load()
    m = data.setdefault(str(machine_id), {})
    if done:
        m[str(item)] = time.strftime("%Y-%m-%d")
    else:
        m.pop(str(item), None)
    _write(data)
    return m


def marks(machine_id: str) -> Dict[str, str]:
    return dict(load().get(str(machine_id)) or {})


# ------------------------------------------------------------------ voci

def _item(id_: str, label: str, why: str, to: str, *, manual: bool, optional: bool = False,
          per_filament: bool = False) -> Dict[str, Any]:
    return {"id": id_, "label": label, "why": why, "to": to, "manual": manual,
            "optional": optional, "per_filament": per_filament}


FDM_CALIB = [
    ("temperatura", "temperature", "Temperatura del filamento",
     "La base di tutto: le altre prove dipendono da lei.", False),
    ("flusso", "flow_ratio", "Flusso",
     "Quanta plastica esce: superfici piene e misure giuste.", False),
    ("pa", "pressure_advance", "Pressure advance",
     "Angoli netti, né gonfi né mangiati.", True),
    ("retrazione", "retraction_length", "Retrazione",
     "Niente fili fra un pezzo e l'altro.", True),
    ("supporti", "support_top_z", "Prova dei supporti",
     "Supporti che si staccano con le dita e sotto del pezzo liscio.", False),
]

SAFETY_LESSON = "/accademia?lesson=base-1"


def _laser_items(machine: Dict[str, Any]) -> List[Dict[str, Any]]:
    dialect = machine.get("gcode_dialect")
    items = [
        _item("occhiali", "Occhiali giusti per il tuo laser",
              "Occhiali certificati per i nanometri del tuo laser, con la densità ottica giusta: gli altri non proteggono.",
              "/accademia?lesson=laser-10", manual=True),
    ]
    if dialect == "grbl_laser":
        items.append(_item("impostazioni", "Impostazioni della macchina controllate",
                           "$32 (modalità laser), $30 (potenza massima), area e velocità lette dalla macchina.",
                           "/laser?tab=collega", manual=False))
    items += [
        _item("fuoco", "Fuoco del laser",
              "Fuori fuoco l'incisione viene debole e i tagli non passano: va rifatto quando cambi testa o spessore.",
              "/laser?tab=fuoco", manual=True),
        _item("prova", "Prova del materiale",
              "Una griglia di potenze e velocità sul tuo materiale: i valori consigliati sono solo un punto di partenza.",
              "/laser?tab=prova", manual=True),
    ]
    return items


def _cnc_items(machine: Dict[str, Any]) -> List[Dict[str, Any]]:
    items = [
        _item("sicurezza", "Sicurezza: occhiali, aspirazione, pezzo bloccato",
              "Occhiali, niente guanti vicino alla fresa, aspirazione accesa e pezzo fissato bene.",
              SAFETY_LESSON, manual=True),
    ]
    if machine.get("gcode_dialect") == "grbl":
        items.append(_item("impostazioni", "Impostazioni della macchina controllate",
                           "Area e velocità lette dalla macchina, al posto di quelle del sito del produttore.",
                           "/cnc?tab=macchina", manual=False))
    items += [
        _item("prime_mosse", "Prime mosse e prova in aria",
              "Muovi gli assi, fai lo zero e una prova sopra il pezzo senza toccarlo, prima del primo taglio vero.",
              "/cnc?tab=macchina", manual=True),
        _item("taglio_prova", "Taglio di prova su uno scarto",
              "Un taglio sullo stesso materiale, per controllare bordo e misure prima del pezzo vero.",
              "/accademia?lesson=cnc-8", manual=True),
        _item("spianatura", "Piano sacrificale spianato",
              "Se il piano non è dritto le incisioni vengono di profondità diverse: si spiana una volta.",
              "/cnc?tab=spianatura", manual=True, optional=True),
    ]
    return items


def _connection_state(machine: Dict[str, Any], effective: Dict[str, Any],
                      network_ok: Callable[[Dict[str, Any]], bool]) -> Optional[bool]:
    """True collegata, False da collegare, None = non serve (si usa il
    programma del produttore o la chiavetta)."""
    t = effective.get("type")
    if t in _HANDOFF or machine.get("gcode_dialect") == "file_only":
        return None
    if t == "usb_galvo":
        return None          # driver e cavo: non c'è niente da salvare
    if t == "usb":
        return bool(effective.get("port"))
    if t in ("tcp", "xtool"):
        return bool(effective.get("host"))
    return network_ok(effective) or bool(effective.get("host"))


def build(machine: Dict[str, Any], effective_conn: Dict[str, Any],
          network_ok: Callable[[Dict[str, Any]], bool],
          calib_saved: Optional[Dict[str, Any]] = None,
          joints: Optional[Dict[str, float]] = None,
          calibratable: bool = False,
          filament: str = "") -> Dict[str, Any]:
    """Elenco dei controlli con lo stato (done / todo / na)."""
    mid = machine.get("id")
    process = str(machine.get("process") or "")
    if hasattr(machine.get("process"), "value"):
        process = machine["process"].value
    done_marks = marks(mid)
    items: List[Dict[str, Any]] = []

    conn = _connection_state(machine, effective_conn, network_ok)
    collega_to = "/laser?tab=collega" if (process == "laser" and machine.get("gcode_dialect") == "grbl_laser") else "/profiles"
    if process == "cnc" and effective_conn.get("type") == "usb":
        collega_to = "/cnc?tab=macchina"
    c = _item("collega", "Collegata a FabCompass",
              "Così FabCompass manda i lavori, legge lo stato e si ferma se serve.", collega_to, manual=False)
    c["status"] = "na" if conn is None else ("done" if conn else "todo")
    items.append(c)

    if process == "fdm":
        if calibratable:
            saved = calib_saved or {}
            for test, key, label, why, optional in FDM_CALIB:
                it = _item(test, label, why, f"/fdm?tab=calibra&idea={test}", manual=False,
                           optional=optional, per_filament=True)
                it["status"] = "done" if saved.get(key) is not None else "todo"
                if it["status"] == "done":
                    it["value"] = saved.get(key)
                items.append(it)
            it = _item("incastri", "Prova degli incastri",
                       "Serve per i modelli divisi in più pezzi: una volta per stampante.",
                       "/fdm?tab=calibra&idea=incastri", manual=False, optional=True)
            it["status"] = "done" if any(v for v in (joints or {}).values()) or "incastri" in done_marks else "todo"
            items.append(it)
    elif process == "laser":
        items += _laser_items(machine)
    elif process == "cnc":
        items += _cnc_items(machine)

    for it in items:
        if "status" not in it:
            it["status"] = "done" if it["id"] in done_marks else "todo"
        if it["id"] in done_marks:
            it["done_on"] = done_marks[it["id"]]

    need = [i for i in items if i["status"] != "na" and not i["optional"]]
    return {
        "machine_id": mid,
        "process": process,
        "filament": filament if process == "fdm" else None,
        "items": items,
        "done": sum(1 for i in need if i["status"] == "done"),
        "total": len(need),
    }


MANUAL_IDS = {"occhiali", "fuoco", "prova", "sicurezza", "prime_mosse", "taglio_prova", "spianatura"}
