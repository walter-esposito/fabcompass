"""Coda di stampa (2026-11-21): stampe gia' preparate messe in fila per
ogni stampante. Nessuna stampa parte da sola: quando la stampante e'
libera l'utente conferma che il piatto e' vuoto e avvia la prossima
(un pezzo dimenticato sul piatto rovina stampa e stampante).

File: config.QUEUE_PATH = {machine_id: [{job_id, added}]}. Codice originale.
"""

from __future__ import annotations

import json
import time
from typing import Dict, List

from .. import config


def _load() -> Dict[str, List[dict]]:
    try:
        data = json.loads(config.QUEUE_PATH.read_text(encoding="utf-8"))
        return {k: [i for i in v if isinstance(i, dict) and i.get("job_id")] for k, v in data.items()
                if isinstance(v, list)}
    except (OSError, ValueError, AttributeError):
        return {}


def _save(data: Dict[str, List[dict]]) -> None:
    config.QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.QUEUE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def all_queues() -> Dict[str, List[dict]]:
    return _load()


def job_ids() -> set:
    return {i["job_id"] for q in _load().values() for i in q}


def add(machine_id: str, job_id: str) -> List[dict]:
    data = _load()
    q = data.setdefault(machine_id, [])
    if not any(i["job_id"] == job_id for i in q):
        q.append({"job_id": job_id, "added": time.strftime("%Y-%m-%d %H:%M")})
    _save(data)
    return q


def remove(job_id: str) -> bool:
    data = _load()
    found = False
    for k in list(data):
        n = len(data[k])
        data[k] = [i for i in data[k] if i["job_id"] != job_id]
        found |= len(data[k]) != n
        if not data[k]:
            del data[k]
    _save(data)
    return found


def move(machine_id: str, job_id: str, delta: int) -> List[dict]:
    data = _load()
    q = data.get(machine_id, [])
    idx = next((i for i, it in enumerate(q) if it["job_id"] == job_id), None)
    if idx is not None:
        j = max(0, min(len(q) - 1, idx + delta))
        q.insert(j, q.pop(idx))
        _save(data)
    return q


def prune(valid_ids) -> None:
    """Toglie le stampe che non esistono piu'."""
    data = _load()
    changed = False
    for k in list(data):
        keep = [i for i in data[k] if i["job_id"] in valid_ids]
        if len(keep) != len(data[k]):
            changed = True
            data[k] = keep
        if not data[k]:
            del data[k]
    if changed:
        _save(data)
