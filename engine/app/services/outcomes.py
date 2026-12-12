"""«Com'è andata?» dopo un lavoro (2026-12-12).

Diario locale delle prove: macchina, processo, voto (bene / così così /
male) e una nota. Serve all'utente per ricordare cosa ha funzionato, e a
FabCompass per dire nella pagina «su questa macchina hai già fatto 3 lavori
riusciti». Niente esce dal PC: la segnalazione su GitHub la apre la pagina
solo se l'utente la vuole, già compilata, nel browser.

File: config.OUTCOMES_PATH = [{"t", "process", "machine_id", "machine",
"rating", "note", "job_id", "what"}, ...] (al massimo MAX voci).
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List

from .. import config

RATINGS = ("bene", "cosi_cosi", "male")
PROCESSES = ("fdm", "cnc", "laser")
MAX = 500


def _path():
    return config.OUTCOMES_PATH


def load() -> List[Dict[str, Any]]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def add(entry: Dict[str, Any], machine_name: str) -> Dict[str, Any]:
    if entry.get("rating") not in RATINGS:
        raise ValueError("Scegli com'è andata: bene, così così o male.")
    if entry.get("process") not in PROCESSES:
        raise ValueError("processo sconosciuto")
    item = {
        "t": int(time.time()),
        "process": entry["process"],
        "machine_id": str(entry.get("machine_id") or "")[:80],
        "machine": machine_name[:120],
        "rating": entry["rating"],
        "note": str(entry.get("note") or "").strip()[:2000],
        "job_id": str(entry.get("job_id") or "")[:80],
        "what": str(entry.get("what") or "").strip()[:200],
    }
    items = (load() + [item])[-MAX:]
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    return item


def summary(items: List[Dict[str, Any]]) -> Dict[str, int]:
    out = {r: 0 for r in RATINGS}
    for it in items:
        if it.get("rating") in out:
            out[it["rating"]] += 1
    return out
