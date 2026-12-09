"""Post-processor Grbl.

Emette G-code dialetto Grbl da una lista di Move. Le regole specifiche Makera
(origine assi, riferimento Z, limiti) vivono nel profilo macchina e vanno
allineate al post-processor ufficiale di Makera (vedi docs/machine_research.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass
class Move:
    """Un comando macchina (scaffolding; 1 Move -> 1+ righe G-code)."""

    g: Optional[str] = None      # "G0","G1","G2","G3"
    x: Optional[float] = None
    y: Optional[float] = None
    z: Optional[float] = None
    i: Optional[float] = None    # centro arco (relativo) per G2/G3
    j: Optional[float] = None
    f: Optional[float] = None    # feed mm/min
    s: Optional[int] = None      # rpm mandrino
    m: Optional[str] = None      # "M3","M5","M8","M9"
    dwell_ms: Optional[int] = None
    comment: Optional[str] = None
    tool: Optional[str] = None   # es. "T2" (cambio manuale su Grbl)


def _fmt(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".") or "0"


class GrblPost:
    def __init__(self, machine: dict):
        self.machine = machine or {}

    def to_gcode(self, moves: List[Move]) -> str:
        lines: List[str] = []
        lines.append("G21")            # mm
        lines.append("G90")            # coordinate assolute
        lines.append("G94")            # feed per minuto
        lines.append("G17")            # piano XY
        lines.append("; FabCompass (scaffold) - verificare limiti macchina prima dell'uso")
        for mv in moves:
            if mv.comment:
                lines.append(f"; {mv.comment}")
            if mv.tool:
                # Grbl non fa cambio utensile automatico: cambio manuale + conferma
                lines.append(f"; {mv.tool} - CAMBIO UTENSILE MANUALE (confermare)")
            if mv.m:
                extra = f" S{_fmt(mv.s)}" if (mv.s and mv.m in ("M3", "M4")) else ""
                lines.append(f"{mv.m}{extra}")
                continue
            if mv.dwell_ms is not None:
                lines.append(f"G4 P{_fmt(mv.dwell_ms / 1000.0)}")  # Grbl 1.1: P in SECONDI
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
        lines.append("M9")             # refrigerante off
        lines.append("M2")
        return "\n".join(lines) + "\n"
