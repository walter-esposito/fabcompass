"""Magazzino dell'utente: scorte di materiali e utensili, con quantità.

Diverso dai profili di lavorazione (models.Material/Tool, che descrivono
COME si lavora un materiale o un utensile): qui c'è QUANTO ne hai in casa,
dove, e quando sta per finire. Dati locali, in config.INVENTORY_PATH:

    {"materials": [ {id, ...campi liberi..., quantity, low_at} ],
     "tools":     [ {id, ...campi liberi..., quantity, low_at} ]}

Gli item hanno campi liberi (li definisce l'interfaccia): il servizio
garantisce solo id univoco, categoria valida, e i numeri `quantity`/`low_at`
per l'avviso "scorta bassa". Il filamento conviene gestirlo in Bobine
(Spoolman); qui stanno soprattutto le lastre/barre per CNC e laser e gli
utensili (frese, punte, moduli laser).
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List

from .. import config

CATEGORIES = ("materials", "tools")


class InventoryError(Exception):
    """Errore leggibile (categoria sconosciuta, item inesistente)."""


def _check_category(category: str) -> str:
    if category not in CATEGORIES:
        raise InventoryError(f"categoria sconosciuta: {category}")
    return category


def _load() -> Dict[str, List[dict]]:
    try:
        data = json.loads(config.INVENTORY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {c: [i for i in (data.get(c) or []) if isinstance(i, dict)] for c in CATEGORIES}


def _save(data: Dict[str, List[dict]]) -> None:
    config.INVENTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.INVENTORY_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _clean(fields: Dict[str, Any]) -> Dict[str, Any]:
    """Tiene i campi dell'item (dict), scartando id/categoria dal volo e i
    valori non JSON-safe; normalizza quantity/low_at a numeri o None."""
    out: Dict[str, Any] = {}
    for key, value in (fields or {}).items():
        if key in ("id", "category"):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            out[key] = value
    for num in ("quantity", "low_at"):
        if num in out and out[num] is not None:
            try:
                out[num] = float(out[num])
            except (TypeError, ValueError):
                out[num] = None
    return out


def all_items() -> Dict[str, List[dict]]:
    return _load()


def add(category: str, fields: Dict[str, Any]) -> dict:
    _check_category(category)
    data = _load()
    item = {"id": uuid.uuid4().hex[:8], **_clean(fields)}
    if not str(item.get("name") or "").strip():
        raise InventoryError("il nome è obbligatorio")
    data[category].append(item)
    _save(data)
    return item


def update(category: str, item_id: str, fields: Dict[str, Any]) -> dict:
    _check_category(category)
    data = _load()
    for i, item in enumerate(data[category]):
        if item.get("id") == item_id:
            merged = {**item, **_clean(fields), "id": item_id}
            data[category][i] = merged
            _save(data)
            return merged
    raise InventoryError(f"item {item_id} non trovato in {category}")


def remove(category: str, item_id: str) -> None:
    _check_category(category)
    data = _load()
    kept = [i for i in data[category] if i.get("id") != item_id]
    if len(kept) == len(data[category]):
        raise InventoryError(f"item {item_id} non trovato in {category}")
    data[category] = kept
    _save(data)
