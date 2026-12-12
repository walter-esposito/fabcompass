"""Correzioni dell'utente ai profili macchina (2026-12-12).

I profili di serie (engine/profiles/machines) vengono dai siti dei
produttori, che spesso non vanno d'accordo fra loro. Quando FabCompass legge
le impostazioni vere della macchina ($130/$131 area, $110/$111 velocità,
$30 potenza massima di Grbl) l'utente può dire «usa quelle»: la correzione
si salva qui e vale per tutto il programma (anteprime, G-code, controlli).

File: config.MACHINE_TWEAKS_PATH = {machine_id: {"bed": {"x": 410}, ...}}.
Solo i campi in ALLOWED; si tolgono con clear().
"""

from __future__ import annotations

import copy
import json
from typing import Any, Dict

from .. import config

# campo -> (minimo, massimo)
ALLOWED: Dict[str, Dict[str, tuple]] = {
    "bed": {"x": (10, 5000), "y": (10, 5000), "z": (0, 1000)},
    "laser": {"s_max": (1, 100000), "max_speed": (60, 200000)},
    "spindle": {"max_rpm": (100, 100000)},
}


def _path():
    return config.MACHINE_TWEAKS_PATH


def load() -> Dict[str, Dict[str, Dict[str, float]]]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def clean(patch: Dict[str, Any]) -> Dict[str, Dict[str, float]]:
    """Solo i campi permessi, numeri nei limiti; altrimenti ValueError."""
    out: Dict[str, Dict[str, float]] = {}
    if not isinstance(patch, dict):
        raise ValueError("correzione non valida")
    for group, fields in patch.items():
        if group not in ALLOWED or not isinstance(fields, dict):
            raise ValueError(f"campo non modificabile: {group}")
        for k, v in fields.items():
            if k not in ALLOWED[group]:
                raise ValueError(f"campo non modificabile: {group}.{k}")
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{group}.{k}: serve un numero") from None
            lo, hi = ALLOWED[group][k]
            if not lo <= f <= hi:
                raise ValueError(f"{group}.{k}: {f:g} fuori dai limiti ({lo}–{hi})")
            out.setdefault(group, {})[k] = round(f, 3)
    return out


def get(machine_id: str) -> Dict[str, Dict[str, float]]:
    return load().get(machine_id) or {}


def update(machine_id: str, patch: Dict[str, Any]) -> Dict[str, Dict[str, float]]:
    good = clean(patch)
    data = load()
    cur = data.get(machine_id) or {}
    for group, fields in good.items():
        cur.setdefault(group, {}).update(fields)
    data[machine_id] = cur
    _write(data)
    return cur


def clear(machine_id: str) -> None:
    data = load()
    if data.pop(machine_id, None) is not None:
        _write(data)


def apply(profile: Dict[str, Any], tweak: Dict[str, Any]) -> Dict[str, Any]:
    """Copia del profilo con la correzione sopra (solo i campi permessi)."""
    out = copy.deepcopy(profile)
    try:
        good = clean(tweak or {})
    except ValueError:
        return out  # file modificato a mano e rotto: si ignora
    for group, fields in good.items():
        base = out.get(group)
        out[group] = {**(base if isinstance(base, dict) else {}), **fields}
    if "laser" in good and "max_speed" in good["laser"] and isinstance(out.get("limits"), dict):
        out["limits"] = {**out["limits"], "max_feed": good["laser"]["max_speed"]}
    return out
