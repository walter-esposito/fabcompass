"""I/O macchina CNC (Makera Z1 Pro + Grbl).

`send_gcode(..., dry_run=True)` e' il default sicuro: conta le righe e non
tocca l'hardware.

Fase 1 (2026-11-09) completata per le macchine Makera (dialetto
`smoothieware`): invio e comandi via protocollo framed TCP (magic
8668/55AA + CRC-16/XMODEM, reference OpenSpindle, licenza MIT), porta 2222.
Fuori scope dichiarati: file upload/read-back ESP32 (fase 1b) e stato live
via WebSocket (fase 2). I dialetti Grbl usano il percorso seriale attuale
(pyserial).
"""

from __future__ import annotations

import time
from typing import List

MAKERA_DEFAULT_PORT = 2222


def send_gcode(machine, gcode: str, dry_run: bool = True) -> dict:
    """Invio G-code alla macchina (dry_run=True: nessun I/O, conta righe)."""
    lines = [l for l in gcode.splitlines() if l.strip() and not l.strip().startswith(";")]
    mid = machine.id if hasattr(machine, "id") else (machine or {}).get("id")
    if dry_run:
        return {
            "dry_run": True,
            "machine": mid,
            "gcode_lines": len(lines),
            "message": "Dry-run: nessun comando inviato alla macchina.",
            "hint": "Per l'invio reale: configura la porta USB nel profilo macchina e usa dry_run=false.",
        }
    dialect = _dialect(machine)
    if dialect == "smoothieware":
        return _send_makera(machine, lines, mid)
    return _send_real(machine, lines, mid)


def _dialect(machine) -> str:
    if hasattr(machine, "gcode_dialect"):
        return machine.gcode_dialect or ""
    return (machine or {}).get("gcode_dialect") or ""


def _send_real(machine, lines: List[str], mid) -> dict:
    conn = machine.connection if hasattr(machine, "connection") else (machine or {}).get("connection", {})
    port = conn.get("port")
    if not port:
        raise RuntimeError("porta USB non configurata nel profilo macchina (connection.port)")
    import serial  # pyserial

    baud = int(conn.get("baud", 115200))
    sent = 0
    with serial.Serial(port, baud, timeout=1) as s:
        s.reset_input_buffer()
        for line in lines:
            s.write((line + "\n").encode())
            _read_ack(s)
            sent += 1
    return {"dry_run": False, "machine": mid, "sent_lines": sent}


def _read_ack(s) -> None:
    """Best-effort lettura dell'ack Grbl (ok / ok:N / ALARM)."""
    deadline = time.time() + 1.0
    while time.time() < deadline:
        if s.in_waiting:
            raw = s.readline().decode(errors="ignore").strip()
            if raw.startswith("ALARM"):
                raise RuntimeError(f"ALARM macchina: {raw}")
            if raw.startswith("ok") or raw.startswith("error:"):
                if raw.startswith("error:"):
                    raise RuntimeError(f"errore Grbl: {raw}")
                return
    # timeout: si prosegue (best-effort)
    return None


def _send_makera(machine, lines: List[str], mid) -> dict:
    """Invio reale a macchina Makera (framed TCP, reference OpenSpindle MIT)."""
    from . import makera_link

    host, port = _link_target(machine)
    link = makera_link.MakeraLink(host, port)
    try:
        link.send_lines(lines)
        st = link.status()
        return {
            "dry_run": False,
            "machine": mid,
            "sent_lines": len(lines),
            "protocol": "makera-z1",
            "state": st.get("state"),
            "message": "Invio completato: %d righe ackkate." % len(lines),
        }
    finally:
        link.close()


def _link_for(machine):
    """Nuova connessione a una macchina Makera (dialetto smoothieware)."""
    from . import makera_link

    host, port = _link_target(machine)
    return makera_link.MakeraLink(host, port)


def _link_target(machine):
    conn = machine.connection if hasattr(machine, "connection") else (machine or {}).get("connection", {})
    host = conn.get("host")
    if not host:
        raise RuntimeError("host non configurato nel profilo macchina (connection.host)")
    port = int(conn.get("port") or MAKERA_DEFAULT_PORT)
    return host, port


def _open_makera(machine):
    """Verifica dialetto Makera e apre la connessione (comandi pubblici)."""
    if _dialect(machine) != "smoothieware":
        raise RuntimeError("funzione riservata alle macchine Makera (dialetto smoothieware)")
    return _link_for(machine)


def machine_status(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.status()
    finally:
        link.close()


def machine_feed_override(machine, pct) -> dict:
    link = _open_makera(machine)
    try:
        return link.feed_override(pct)
    finally:
        link.close()


def machine_spindle_override(machine, pct) -> dict:
    link = _open_makera(machine)
    try:
        return link.spindle_override(pct)
    finally:
        link.close()


def machine_pause(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.pause()
    finally:
        link.close()


def machine_resume(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.resume()
    finally:
        link.close()


def machine_stop(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.stop()
    finally:
        link.close()


def machine_clear_alarm(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.clear_alarm()
    finally:
        link.close()


def machine_home(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.home()
    finally:
        link.close()
