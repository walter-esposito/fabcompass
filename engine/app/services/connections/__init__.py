"""Client di connessione alle stampanti reali (Moonraker, Bambu Lab LAN).

Contract: PrinterStatus (dict, vedi base.py) + eccezioni NotConfiguredError
e PrinterOfflineError. Factory: connection_from_profile(machine) -> client
o None per macchine locali (usb / senza connessione di rete).
"""

from .bambu_lan import BambuLanClient, normalize_report
from .base import (
    NotConfiguredError,
    PrinterConnection,
    PrinterOfflineError,
    PrinterStatus,
    make_status,
)
from .moonraker import MoonrakerClient
from .registry import connection_from_profile

__all__ = [
    "BambuLanClient",
    "MoonrakerClient",
    "NotConfiguredError",
    "PrinterConnection",
    "PrinterOfflineError",
    "PrinterStatus",
    "connection_from_profile",
    "make_status",
    "normalize_report",
]