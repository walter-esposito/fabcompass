"""Post-processor Makera (firmware basato su Smoothieware).

Il firmware Makera (Z1 / Z1 Pro / famiglia Carvera) NON e' Grbl: e' basato su
Smoothieware. Fonte: Makera Wiki -> "Supported Codes" e "Speeds & Feeds"
(https://wiki.makera.com/en/supported-codes, /en/speeds-and-feeds).

Differenze chiave rispetto a Grbl (già applicate qui):
- G4 dwell in SECONDI (P1 = 1s), non millisecondi.
- Fine programma: M30 (Grbl usa M2).
- No G94: il feed e' sempre in mm/min.
- Soffio d'aria sul pezzo: sulla Z1 Pro M7/M9 sono DISATTIVATI nel firmware
  (switch.air commentato in configZ1Pro.default). Si usa il soffio automatico
  "M331.1 S<0-100>": a ogni M3 si accende la ventola del mandrino, a M5 si
  spegne; "M332.1" toglie il modo (MakeraZ1Firmware SimpleShell.cpp).
- G28 NON e' homing: su Makera e' "vai alla posizione di sgombero" (non lo usiamo).
- Mandrino: M3 S<rpm> / M5 (uguale a Grbl).
- Override feed/mandrino: M220 S<%> / M223 S<%> (specifici Makera, non emessi in MVP).
- Modulo laser (fase 2): M321..M325. Luci: M821 (on) / M822 (off).

Cambio utensile sulla Z1 Pro: manuale (leva) -> si emette un commento di conferma.

Famiglia Carvera (2026-12-06, MakeraInc/CarveraFirmware v1.0.9): niente
M331.1 (solo modi 0 e 3 di M331 esistono), l'aria compressa sul pezzo e'
M7/M9 sulla Carvera (switch.air in config.default); la Carvera Air non ha
l'aria (switch.air commentato in config2.default). Il profilo dice il modello
in "makera_model" ("Z1P", "C1", "CA1").
"""

from __future__ import annotations

from typing import List

from .postprocessor import Move, _fmt

# Riproducendo un file, il firmware Z1 legge le righe in slot da 64 byte:
# sopravvivono 63 caratteri (MakeraZ1Firmware Player.h, StaticQueue;
# z1-macros firmware-reference, MIT). Ogni riga emessa resta entro il
# limite; i commenti si accorciano.
MAX_LINE = 63

# potenza del soffio d'aria del mandrino in % (default firmware della
# ventola mandrino: 50)
AIR_PCT = 50


def comment(text: str) -> str:
    """Riga di commento "; testo" lunga al massimo MAX_LINE caratteri."""
    line = "; " + " ".join(str(text).split())
    return line if len(line) <= MAX_LINE else line[:MAX_LINE - 1] + "~"


class MakeraPost:
    def __init__(self, machine: dict):
        self.machine = machine or {}
        self.air_assist = bool(self.machine.get("air_assist"))
        self.model = str(self.machine.get("makera_model") or "Z1P")
        if self.model == "CA1":
            self.air_assist = False        # la Carvera Air non ha l'aria
        if self.model in ("C1", "CA1"):
            self.air_on, self.air_off = "M7", "M9"     # aria compressa (C1)
        else:
            self.air_on, self.air_off = f"M331.1 S{AIR_PCT}", "M332.1"  # soffio col mandrino

    def to_gcode(self, moves: List[Move]) -> str:
        lines: List[str] = []
        lines.append("G21")            # mm (default)
        lines.append("G90")            # coordinate assolute (default)
        lines.append("G17")            # piano XY
        lines.append(comment("FabCompass - Makera (Smoothieware)"))
        if self.air_assist:
            lines.append(self.air_on)
        for mv in moves:
            if mv.comment:
                lines.append(comment(mv.comment))
            if mv.tool:
                lines.append(comment(f"{mv.tool} - CAMBIO UTENSILE" if self.model == "C1"
                                     else f"{mv.tool} - CAMBIO UTENSILE MANUALE (leva)"))
            if mv.m:
                extra = f" S{_fmt(mv.s)}" if (mv.s and mv.m in ("M3", "M4")) else ""
                lines.append(f"{mv.m}{extra}")
                continue
            if mv.dwell_ms is not None:
                lines.append(f"G4 P{_fmt(mv.dwell_ms / 1000.0)}")   # secondi!
                continue
            if mv.g:
                parts = [mv.g]
                for axis, val in (("X", mv.x), ("Y", mv.y), ("Z", mv.z)):
                    if val is not None:
                        parts.append(f"{axis}{_fmt(val)}")
                if mv.i is not None and mv.j is not None:
                    parts.append(f"I{_fmt(mv.i)} J{_fmt(mv.j)}")
                if mv.f is not None:
                    parts.append(f"F{_fmt(mv.f)}")
                if len(parts) > 1:
                    lines.append(" ".join(parts))
        lines.append("M5")             # mandrino off
        if self.air_assist:
            lines.append(self.air_off)
        lines.append("M30")            # fine programma (Makera)
        return "\n".join(lines) + "\n"
