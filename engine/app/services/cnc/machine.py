"""I/O macchina CNC (protocollo Grbl).

`send_gcode(..., dry_run=True)` e' il default sicuro: conta le righe e non tocca
l'hardware. L'invio reale usa pyserial (USB) e e' best-effort (fase 1: gestione
robusta di ack, feed hold, pause e stato live via WebSocket).
"""

from __future__ import annotations

import time
from typing import List


def send_gcode(machine, gcode: str, dry_run: bool = True) -> dict:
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
    return _send_real(machine, lines, mid)


def _send_real(machine, lines: List[str], mid) -> dict:
    import serial  # pyserial

    conn = machine.connection if hasattr(machine, "connection") else (machine or {}).get("connection", {})
    port = conn.get("port")
    if not port:
        raise RuntimeError("porta USB non configurata nel profilo macchina (connection.port)")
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
