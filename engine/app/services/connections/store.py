"""Overlay di configurazione connessioni stampanti (connections.json).

Il file (path da config.CONNECTIONS_CONFIG_PATH, default
Path.home()/".orcaforge"/"connections.json") contiene:

    {machine_id: {type, host, port?, uuid?, access_code?}}

Overlay sul profilo: le chiavi presenti nello store vincono sul blocco
"connection" del profilo macchina; machine_id assente dallo store => il
profilo resta invariato (placeholder). I dati reali (IP/uuid/access_code)
arrivano sul PC con le macchine, quindi tutto e' config-driven.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from ... import config


def load_configs() -> Dict[str, Dict[str, Any]]:
    """Legge connections.json; {} se file assente, non leggibile o corrotto."""
    try:
        data = json.loads(
            config.CONNECTIONS_CONFIG_PATH.read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for key, val in data.items():
        if isinstance(val, dict):
            out[str(key)] = val
    return out


def save_config(machine_id: str, cfg: dict) -> dict:
    """Salva la config di `machine_id` nello store (creando le cartelle) e
    restituisce il dict salvato."""
    configs = load_configs()
    configs[str(machine_id)] = dict(cfg)
    config.CONNECTIONS_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.CONNECTIONS_CONFIG_PATH.write_text(
        json.dumps(configs, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return configs[str(machine_id)]


def get_stored(machine_id: str) -> Optional[Dict[str, Any]]:
    """Config salvata per machine_id (grezza, senza merge col profilo);
    None se assente."""
    stored = load_configs().get(str(machine_id))
    if not isinstance(stored, dict):
        return None
    return dict(stored)


def effective_connection(machine: dict) -> dict:
    """Blocco connection effettivo: merge store su machine["connection"].

    Le chiavi presenti nello store (per machine["id"]) vincono sulle chiavi
    del profilo; le chiavi del profilo non presenti nello store restano
    invariate.
    """
    if not isinstance(machine, dict):
        return {}
    profile = machine.get("connection")
    base = dict(profile) if isinstance(profile, dict) else {}
    stored = load_configs().get(machine.get("id"))
    if isinstance(stored, dict):
        base.update(stored)
    return base


def is_network_configured(conn: dict) -> bool:
    """True se la connessione e' di rete e completa:
    moonraker -> host; bambu_lan -> host + uuid + access_code."""
    if not isinstance(conn, dict):
        return False
    conn_type = conn.get("type")
    if conn_type in ("moonraker", "anycubic_lan"):
        return bool(conn.get("host"))
    if conn_type == "bambu_lan":
        return (
            bool(conn.get("host"))
            and bool(conn.get("uuid"))
            and bool(conn.get("access_code"))
        )
    if conn_type in ("prusalink", "octoprint"):
        return bool(conn.get("host")) and bool(conn.get("access_code"))
    return False
