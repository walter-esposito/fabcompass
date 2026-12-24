"""Client di connessione alle stampanti reali (Moonraker, Bambu Lab LAN,
PrusaLink, OctoPrint).

Contract: PrinterStatus (dict, vedi base.py) + eccezioni NotConfiguredError
e PrinterOfflineError. Factory: connection_from_profile(machine) -> client
o None per macchine locali (usb / senza connessione di rete).
"""

from .anycubic_lan import AnycubicLanClient
from .bambu_lan import BambuLanClient, normalize_report
from .base import (
    NotConfiguredError,
    PrinterConnection,
    PrinterOfflineError,
    PrinterStatus,
    make_status,
)
from .moonraker import MoonrakerClient
from .octoprint import OctoPrintClient
from .prusalink import PrusaLinkClient
from .registry import connection_from_profile
from .store import (
    effective_connection,
    get_stored,
    is_network_configured,
    load_configs,
    save_config,
)

__all__ = [
    "AnycubicLanClient",
    "BambuLanClient",
    "MoonrakerClient",
    "OctoPrintClient",
    "PrusaLinkClient",
    "NotConfiguredError",
    "PrinterConnection",
    "PrinterOfflineError",
    "PrinterStatus",
    "connection_from_profile",
    "effective_connection",
    "get_stored",
    "is_network_configured",
    "load_configs",
    "make_status",
    "normalize_report",
    "save_config",
]
