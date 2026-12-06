"""Collegamento USB alle schede JCZ (2026-12-06).

pyusb (BSD) con libusb portata da libusb-package (Apache-2.0, contiene la
DLL per Windows). Su Windows la scheda ha il driver di EZCAD, che libusb
non puo' usare: va messo il driver WinUSB (con Zadig) e, per tornare a
EZCAD, rimesso il suo. driver_state() dice quale driver c'e', cosi'
l'interfaccia guida l'utente al passo giusto.
"""

from __future__ import annotations

import json
import platform
import subprocess
from typing import List, Optional

from . import jcz as J

# driver con cui libusb parla alla scheda
LIBUSB_OK = {"winusb", "libusbk", "libusb0"}


def _backend():
    try:
        import libusb_package  # type: ignore
        return libusb_package.get_libusb1_backend()
    except Exception:
        return None


def driver_state() -> dict:
    """Scheda presente? con quale driver? (solo Windows; altrove si prova USB)."""
    if platform.system() != "Windows":
        return {"present": None, "driver": None, "ok": True, "name": None}
    ps = ("Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match 'VID_9588&PID_9899' } | "
          "Select-Object FriendlyName,Service,Status,InstanceId | ConvertTo-Json -Compress")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                             capture_output=True, text=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    except Exception:
        return {"present": None, "driver": None, "ok": None, "name": None}
    if not out:
        return {"present": False, "driver": None, "ok": None, "name": None}
    d = json.loads(out)
    d = d[0] if isinstance(d, list) else d
    service = (d.get("Service") or "").strip()
    return {"present": True, "driver": service or None, "name": d.get("FriendlyName"),
            "ok": service.lower() in LIBUSB_OK, "status": d.get("Status")}


def find() -> List[dict]:
    import usb.core  # type: ignore

    be = _backend()
    devs = list(usb.core.find(find_all=True, idVendor=J.VID, idProduct=J.PID, backend=be))
    return [{"index": i, "bus": d.bus, "address": d.address} for i, d in enumerate(devs)]


class UsbLink:
    """write(12 o 0xC00 byte) / read() -> 8 byte, come la SimBoard."""

    def __init__(self, index: int = 0, timeout_ms: int = 300):
        import usb.core  # type: ignore
        import usb.util  # type: ignore

        devs = list(usb.core.find(find_all=True, idVendor=J.VID, idProduct=J.PID, backend=_backend()))
        if not devs:
            raise ConnectionError("scheda galvo non trovata sulla USB (o con il driver di EZCAD)")
        self.dev = devs[index]
        self.timeout = timeout_ms
        try:
            self.dev.set_configuration()
        except usb.core.USBError:
            pass   # gia' configurata
        usb.util.claim_interface(self.dev, 0)

    def write(self, data: bytes) -> None:
        if len(data) not in (J.SINGLE_LEN, J.LIST_LEN):
            raise ValueError("pacchetto JCZ di lunghezza non valida")
        self.dev.write(J.EP_OUT, data, self.timeout)

    def read(self) -> bytes:
        return bytes(self.dev.read(J.EP_IN, 8, self.timeout))

    def close(self) -> None:
        import usb.util  # type: ignore

        try:
            usb.util.release_interface(self.dev, 0)
        finally:
            usb.util.dispose_resources(self.dev)
