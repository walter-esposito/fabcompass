"""Creazione del client di connessione a partire dal profilo macchina.

Il blocco "connection" del profilo macchina (engine/profiles/machines/*.json)
ha la forma:
    {"type": "moonraker" | "bambu_lan" | "usb", "host": ..., "port"?: ...,
     "uuid"?: ..., "access_code"?: ...}

- type assente, "usb" o non gestita -> None: la macchina e' locale
  (OrcaSlicer/seriale) e non parla col engine via rete.
- type noto ma campi obbligatori mancanti -> NotConfiguredError.
"""

from __future__ import annotations

from typing import Optional

from .bambu_lan import BambuLanClient
from .base import NotConfiguredError, PrinterConnection
from .moonraker import MoonrakerClient


def connection_from_profile(machine: dict) -> Optional[PrinterConnection]:
    """Restituisce il client per la macchina, o None se non in rete."""
    if not isinstance(machine, dict):
        return None
    conn = machine.get("connection")
    if not isinstance(conn, dict):
        return None
    conn_type = conn.get("type")
    host = conn.get("host")
    if conn_type == "moonraker":
        if not host:
            raise NotConfiguredError(
                f"moonraker: manca 'host' (macchina "
                f"{machine.get('id') or machine.get('name') or '?'})"
            )
        return MoonrakerClient(host, int(conn.get("port") or MoonrakerClient.DEFAULT_PORT))
    if conn_type == "bambu_lan":
        uuid = conn.get("uuid")
        access_code = conn.get("access_code")
        if not host or not uuid or not access_code:
            raise NotConfiguredError(
                "bambu_lan: connection richiede host, uuid e access_code"
            )
        return BambuLanClient(host, uuid, access_code)
    # type assente, "usb", "network" o altro -> gestione locale, no rete
    return None