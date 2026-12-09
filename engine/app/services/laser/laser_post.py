"""Post-processor laser: dialetto Grbl laser (LightBurn) e dialetto Makera
(firmware Smoothieware, code M321..M325).

GrblLaserPost (dialetto LightBurn-compatible):
- S = POTENZA laser: % x s_max/100 (s_max = $30 del firmware, default 1000), NON rpm mandrino.
- Nessun G94 (il feed e' sempre in mm/min) e nessun code refrigerante: nel laser
  on/off usano i code configurabili dal profilo (extra "laser"), default M3/M5.
- Dwell: G4 P<secondi> (Grbl 1.1 come LinuxCNC: P in secondi; P500 = 500 s!).
- Fine programma: M5 (laser off) + M2 (Grbl).

MakeraLaserPost (dialetto Makera, firmware basato su Smoothieware - NON Grbl;
implementato 2026-10-31, rimpiazza il vecchio fallback Grbl-laser).
Fonte semantica (conferma alta, verificata 2026-10-31): firmware
MakeraInc/MakeraZ1Firmware src/modules/tools/laser/Laser.cpp + Makera Wiki
(supported-codes, speeds-and-feeds):
- M321 = ENTRA in laser mode (drop utensile corrente + offset G92.5 Z0
  working surface); subcode .2 = solo cambio modo.
- M322 = USCITA da laser mode (ripristino offset G92.1); subcode .2 = no G92.1.
- M323 = test mode ON (potenza fissa di test, usata per refocus).
- M324 = test mode OFF.
- M325 S<0-100> = override MODALE della scala di potenza laser (persiste; non
  resettato da M3/M5).
- In laser mode: M3 S<x> = laser ON a potenza S (0-100%), M5 = laser OFF;
  G0 = beam OFF (nessun punto bruciato sui rapid), G1/G2/G3 = beam ON.
- Dwell: G4 P<secondi> (Smoothieware: SECONDI, non millisecondi).
- Fine programma: M322 + M30 (MAI M2 - convenzione Smoothieware/Makera).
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
        # Valore di S per il 100% = $30 del firmware Grbl (default Grbl 1.1 e
        # LaserGRBL: 1000). BUG fino al 2026-11-21: S era la % pura (S60),
        # che con $30=1000 vuol dire 6% di potenza.
        self.s_max = float(laser.get("s_max", 1000))

    def _s(self, pct) -> str:
        try:
            p = max(0.0, min(100.0, float(pct)))
        except (TypeError, ValueError):
            p = 0.0
        return _fmt(round(p * self.s_max / 100.0, 1))

    def to_gcode(self, moves: List[Move]) -> str:
        lines: List[str] = []
        lines.append("G21")            # mm
        lines.append("G90")            # coordinate assolute
        lines.append("G17")            # piano XY
        lines.append(f"; FabCompass - Grbl laser: S = potenza % x {int(self.s_max)}/100 ($30={int(self.s_max)}): controlla $30 con $$")
        for mv in moves:
            if mv.comment:
                lines.append(f"; {mv.comment}")
            if mv.m:
                # S accompagna solo il code laser on (potenza %), mai rpm.
                extra = f" S{self._s(mv.s)}" if (mv.s and mv.m in (self.laser_on, "M3", "M4")) else ""
                lines.append(f"{mv.m}{extra}")
                continue
            if mv.dwell_ms is not None:
                lines.append(f"G4 P{_fmt(mv.dwell_ms / 1000.0)}")    # Grbl 1.1: P in SECONDI (non ms)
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


class MakeraLaserPost:
    """Dialetto Makera laser (firmware Smoothieware, code M321..M325).

    Il firmware Makera NON e' Grbl: il job ENTRA in laser mode con M321
    (drop utensile corrente + offset G92.5 Z0 working surface) e USCITA con
    M322 (ripristino offset G92.1). In laser mode: M3 S<x> = laser ON a
    potenza S (0-100%, clamped; MAI rpm), M5 = laser OFF, G0 = beam OFF
    (nessun punto bruciato sui rapid), G1/G2/G3 = beam ON. Dwell G4 in
    SECONDI e fine programma M30 (mai M2). La lista di Move (M3 S% + G0 + G1
    + M5 per op, gia' prodotta da pipeline._laser_path) e' compatibile col
    firmware: qui cambia solo header (M321) / tail (M322 + M30) / dwell.
    Fonte: MakeraZ1Firmware Laser.cpp + Makera Wiki, verificato 2026-10-31.
    """

    def __init__(self, machine: dict):
        self.machine = machine or {}
        # Code laser on/off e unita' di potenza dal profilo (extra "laser"),
        # default M3/M5 e percent.
        laser = self.machine.get("laser") or {}
        self.laser_on = str(laser.get("laser_on", "M3"))
        self.laser_off = str(laser.get("laser_off", "M5"))
        self.power_unit = str(laser.get("power_unit", "percent"))

    @staticmethod
    def _clamp_power(s) -> int:
        """Potenza % clamped al range firmware 0-100 (MAI rpm mandrino)."""
        try:
            p = int(round(float(s)))
        except (TypeError, ValueError):
            p = 0
        return max(0, min(100, p))

    def to_gcode(self, moves: List[Move]) -> str:
        lines: List[str] = []
        lines.append("G21")            # mm
        lines.append("G90")            # coordinate assolute
        lines.append("G17")            # piano XY
        lines.append("; FabCompass - Makera laser: S = potenza % 0-100")
        lines.append("M321")           # ENTRA in laser mode (offset G92.5 Z0 working surface)
        from ..cnc.makera_post import comment  # righe <= 63 caratteri (firmware Z1)
        for mv in moves:
            if mv.comment:
                lines.append(comment(mv.comment))
            if mv.m:
                # S accompagna solo il code laser on (potenza % 0-100), mai rpm.
                extra = f" S{_fmt(self._clamp_power(mv.s))}" if (mv.s and mv.m in (self.laser_on, "M3", "M4")) else ""
                lines.append(f"{mv.m}{extra}")
                continue
            if mv.dwell_ms is not None:
                lines.append(f"G4 P{_fmt(mv.dwell_ms / 1000.0)}")    # Smoothieware: SECONDI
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
        # Tail: laser off (deduplicato se l'ultima op e' gia' chiusa con off) +
        # USCITA da laser mode + fine programma (Smoothieware/Makera: M30, mai M2).
        last = moves[-1] if moves else None
        if not (last is not None and last.m == self.laser_off and last.s is None):
            lines.append(self.laser_off)
        lines.append("M322")           # USCITA da laser mode (ripristino offset G92.1)
        lines.append("M30")            # fine programma (Smoothieware/Makera, mai M2)
        return "\n".join(lines) + "\n"
