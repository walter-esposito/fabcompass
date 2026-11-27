"""Prova in aria (2026-11-27, lavoro guidato con la Z1).

Lo stesso G-code del lavoro, con tutte le quote Z alzate di `lift` mm e
senza accendere il mandrino: la macchina fa il percorso sopra il pezzo e
si vede se l'origine, le misure e i morsetti vanno bene, senza tagliare
niente. Le righe in coordinate macchina (G53) restano come sono; i
commenti restano (accorciati come nel post Makera).
"""

from __future__ import annotations

import re

_Z = re.compile(r"(?<![A-Z])Z(-?\d+(?:\.\d*)?|-?\.\d+)", re.I)
_SPINDLE_ON = re.compile(r"^\s*M0*[34](?!\d)", re.I)
MAX_LINE = 63


def _fmt(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def air_gcode(gcode: str, lift: float = 10.0) -> str:
    out = [f"; PROVA IN ARIA: +{_fmt(lift)} mm, mandrino spento"[:MAX_LINE]]
    for raw in gcode.splitlines():
        code, sep, comment = raw.partition(";")
        if _SPINDLE_ON.match(code):
            continue                      # niente M3/M4: il mandrino resta fermo
        if "G53" in code.upper() or not _Z.search(code):
            out.append(raw)
            continue
        code = _Z.sub(lambda m: "Z" + _fmt(float(m.group(1)) + lift), code)
        line = code + (sep + comment if sep else "")
        out.append(line if len(line) <= MAX_LINE else code.rstrip())
    return "\n".join(out) + "\n"
