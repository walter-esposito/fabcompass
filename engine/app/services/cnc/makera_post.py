"""Post-processor Makera (firmware basato su Smoothieware).

Il firmware Makera (Z1 / Z1 Pro / famiglia Carvera) NON e' Grbl: e' basato su
Smoothieware. Fonte: Makera Wiki -> "Supported Codes" e "Speeds & Feeds"
(https://wiki.makera.com/en/supported-codes, /en/speeds-and-feeds).

Differenze chiave rispetto a Grbl (già applicate qui):
- G4 dwell in SECONDI (P1 = 1s), non millisecondi.
- Fine programma: M30 (Grbl usa M2).
- No G94: il feed e' sempre in mm/min.
- Air assist (aspirazione trucioli): M7 (on) / M9 (off); Grbl usa M8/M9 per refrigerante.
- G28 NON e' homing: su Makera e' "vai alla posizione di sgombero" (non lo usiamo).
- Mandrino: M3 S<rpm> / M5 (uguale a Grbl).
- Override feed/mandrino: M220 S<%> / M223 S<%> (specifici Makera, non emessi in MVP).
- Modulo laser (fase 2): M321..M325. Luci: M821 (on) / M822 (off).

Cambio utensile sulla Z1 Pro: manuale (leva) -> si emette un commento di conferma.
"""

from __future__ import annotations

from typing import List

from .postprocessor import Move, _fmt

# Riproducendo un file, il firmware Z1 legge le righe in slot da 64 byte:
# sopravvivono 63 caratteri (MakeraZ1Firmware Player.h, StaticQueue;
# z1-macros firmware-reference, MIT). Ogni riga emessa resta entro il
# limite; i commenti si accorciano.
MAX_LINE = 63


def comment(text: str) -> str:
    """Riga di commento "; testo" lunga al massimo MAX_LINE caratteri."""
    line = "; " + " ".join(str(text).split())
    return line if len(line) <= MAX_LINE else line[:MAX_LINE - 1] + "~"


class MakeraPost:
    def __init__(self, machine: dict):
        self.machine = machine or {}
        self.air_assist = bool(self.machine.get("air_assist"))

    def to_gcode(self, moves: List[Move]) -> str:
        lines: List[str] = []
        lines.append("G21")            # mm (default)
        lines.append("G90")            # coordinate assolute (default)
        lines.append("G17")            # piano XY
        lines.append(comment("OrcaForge - Makera (Smoothieware)"))
        if self.air_assist:
            lines.append("M7")          # air assist on (aspirazione trucioli)
        for mv in moves:
            if mv.comment:
                lines.append(comment(mv.comment))
            if mv.tool:
                lines.append(comment(f"{mv.tool} - CAMBIO UTENSILE MANUALE (leva)"))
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
        lines.append("M9")             # air assist off (no-op se disattivato)
        lines.append("M30")            # fine programma (Makera)
        return "\n".join(lines) + "\n"
