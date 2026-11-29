"""OpenSCAD come programma esterno (2026-11-29).

OpenSCAD (GPL-2.0 o successiva, gratuito) non e' incluso in OrcaForge: si
installa a parte e OrcaForge lo usa da riga di comando, come OrcaSlicer.
Serve a "Disegna un pezzo con Claude Code" (Claude lo usa per fare l'STL) e
ad aprire i file .scad con le misure modificabili.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional

DOWNLOAD_URL = "https://openscad.org/downloads.html"


def _candidates() -> list:
    out = []
    env = os.environ.get("ORCAFORGE_OPENSCAD")
    if env:
        out.append(Path(env))
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                     os.environ.get("LOCALAPPDATA") and str(Path(os.environ["LOCALAPPDATA"]) / "Programs")):
            if not base:
                continue
            for name in ("OpenSCAD", "OpenSCAD (Nightly)", "OpenSCAD-Nightly"):
                # openscad.com e' la versione da riga di comando (scrive gli errori)
                out += [Path(base) / name / "openscad.com", Path(base) / name / "openscad.exe"]
    elif sys.platform == "darwin":
        out.append(Path("/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD"))
    return out


def find() -> Optional[str]:
    """Percorso di OpenSCAD, None se non c'e'."""
    for p in _candidates():
        if p.is_file():
            return str(p)
    for name in ("openscad", "openscad.com", "openscad.exe"):
        w = shutil.which(name)
        if w:
            return w
    return None
