"""I/O macchina laser (protocollo Grbl).

Stesso pattern del CNC (engine/app/services/cnc/machine.py):
`send_gcode(..., dry_run=True)` e' il default sicuro (conta le righe e non
tocca l'hardware); l'invio reale usa pyserial (USB) ed e' best-effort (fase 1:
gestione robusta di ack, feed hold, pause e stato live via WebSocket).

Il protocollo e' identico (Grbl, ack ok/error), quindi si riusa il modulo CNC
invece di duplicarlo (fase 1: eventuale spostamento in un modulo hardware
condiviso).
"""

from __future__ import annotations

from ..cnc.machine import send_gcode  # riuso: pattern identico al CNC (dry_run + pyserial)

__all__ = ["send_gcode"]
