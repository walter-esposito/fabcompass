"""Post-processor Grbl laser (dialetto LightBurn-compatible).

Differenze rispetto a GrblPost CNC:
- S = POTENZA laser in % (power_unit dal profilo, default "percent"), NON rpm mandrino.
- Nessun G94 (il feed e' sempre in mm/min) e nessun code refrigerante: nel laser
  on/off usano i code configurabili dal profilo (extra "laser"), default M3/M5.
- Dwell: G4 P<millisecondi> (Grbl usa i ms).
- Fine programma: M5 (laser off) + M2 (Grbl).

Fallback Makera laser (M321..M325, fase 2b): se il profilo ha postprocessor
"makera_laser" si procede comunque con Grbl-laser aggiungendo una nota in
header (vedi factory make_post in pipeline.py).
"""

from __future__ import annotations

from typing import List

from ..cnc.postprocessor import Move, _fmt


class GrblLaserPost:
    def __init__(self, machine: dict):
        self.machine = machine or {}
        # Code laser on/off e unita' di potenza dal profilo (extra "laser"),
        # default M3/M5 e percent.
        laser = self.machine.get("laser") or {}
        self.laser_on = str(laser.get("laser_on", "M3"))
        self.laser_off = str(laser.get("laser_off", "M5"))
        self.power_unit = str(laser.get("power_unit", "percent"))
        # Fallback Makera (fase 2b): nota in header, output resta Grbl laser.
        self.makera_fallback = "makera_laser" in str(self.machine.get("postprocessor") or "").lower()

    def to_gcode(self, moves: List[Move]) -> str:
        lines: List[str] = []
        lines.append("G21")            # mm
        lines.append("G90")            # coordinate assolute
        lines.append("G17")            # piano XY
        lines.append("; OrcaForge (scaffold) - dialetto Grbl laser (LightBurn-compatible): S = potenza % (non rpm) - verificare limiti macchina prima dell'uso")
        if self.makera_fallback:
            lines.append("; NOTE: dialetto Makera laser (M321..M325) non ancora implementato - output provvisorio Grbl-laser")
        for mv in moves:
            if mv.comment:
                lines.append(f"; {mv.comment}")
            if mv.m:
                # S accompagna solo il code laser on (potenza %), mai rpm.
                extra = f" S{_fmt(mv.s)}" if (mv.s and mv.m in (self.laser_on, "M3", "M4")) else ""
                lines.append(f"{mv.m}{extra}")
                continue
            if mv.dwell_ms is not None:
                lines.append(f"G4 P{int(mv.dwell_ms)}")    # Grbl: millisecondi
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
        # Tail: laser off + fine programma (Grbl). Se l'ultima operazione e'
        # gia' chiusa con laser off, niente duplicato (comportamento esplicito,
        # senza duplicati).
        last = moves[-1] if moves else None
        if not (last is not None and last.m == self.laser_off and last.s is None):
            lines.append(self.laser_off)
        lines.append("M2")
        return "\n".join(lines) + "\n"
