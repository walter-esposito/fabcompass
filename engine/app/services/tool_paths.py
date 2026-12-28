"""Programmi installati mentre FabCompass e' aperto (2026-12-23).

Un programma riceve il PATH quando parte e non lo vede cambiare: chi
installava Claude Code, OpenSCAD... con FabCompass aperto premeva
«Controlla di nuovo» e risultava ancora mancante fino al riavvio (che in
modalita' server puo' non arrivare per settimane).
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import List, Optional


def _registry_path() -> List[str]:
    import winreg
    out: List[str] = []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                out += os.path.expandvars(str(winreg.QueryValueEx(k, "Path")[0])).split(os.pathsep)
        except OSError:
            continue
    return out


def refresh_path() -> None:
    """Aggiunge in coda al PATH le cartelle comparse dopo l'avvio: l'ordine
    di quelle gia' note non cambia. Vale anche per i programmi avviati dopo."""
    if sys.platform == "darwin":
        # un'app aperta dal Finder non riceve il PATH del Terminale: Homebrew
        # e l'installatore di Claude Code mettono i programmi qui
        have = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
        extra = [str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin"]
        os.environ["PATH"] = os.pathsep.join([*have, *(p for p in extra if p not in have)])
        return
    if sys.platform != "win32":
        return
    have = os.environ.get("PATH", "").split(os.pathsep)
    seen = {p.rstrip("\\/").lower() for p in have}
    new = []
    for p in _registry_path():
        k = p.strip().rstrip("\\/").lower()
        if k and k not in seen:
            seen.add(k)
            new.append(p.strip())
    if new:
        os.environ["PATH"] = os.pathsep.join([*(p for p in have if p), *new])


def find_bash() -> Optional[str]:
    """Git Bash: su Windows Claude Code lo usa per i comandi, e FabCompass gli
    toglie PowerShell (claude_runner.DISALLOWED): senza, la chat non funziona."""
    if sys.platform != "win32":
        return shutil.which("bash")
    cands = [os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")]
    for var, sub in (("ProgramFiles", "Git"), ("ProgramFiles(x86)", "Git"), ("LOCALAPPDATA", r"Programs\Git")):
        if os.environ.get(var):
            cands.append(str(Path(os.environ[var]) / sub / "bin" / "bash.exe"))
    git = shutil.which("git")
    if git:         # …\Git\cmd\git.exe -> …\Git\bin\bash.exe
        cands.append(str(Path(git).parent.parent / "bin" / "bash.exe"))
    return next((c for c in cands if c and Path(c).is_file()), None)
