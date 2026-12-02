"""Dove spurga la stampante al cambio colore (scelta per stampante).

- "torre": torre di spurgo accanto al pezzo (di serie, la più sicura);
- "riempimento": torre più piccola, il resto dello spurgo finisce nel
  riempimento interno e nei supporti. Serve solo con UN ugello che cambia
  filamento (AMS e simili): con più testine (Snapmaker U1) ogni colore ha
  il suo ugello, non c'è colore vecchio da spurgare e il file non cambia
  (provato il 2026-12-02);
- "nessuna": niente torre. Ha senso solo con più testine: la testina che
  rientra si pulisce da sola (sulla U1 SM_PRINT_PREEXTRUDE_FILAMENT).
  Sul pupazzetto a 4 colori: 27 g e 1 h 52 invece di 47 g e 2 h 54, ma
  qualche filo o un inizio di linea scarso sul pezzo è possibile.
"""

import json
from pathlib import Path
from typing import Dict

from ... import config

MODES = ("torre", "riempimento", "nessuna")
DEFAULT = "torre"

_KEYS: Dict[str, Dict[str, str]] = {
    "torre": {},
    "riempimento": {"enable_prime_tower": "1", "flush_into_infill": "1", "flush_into_support": "1"},
    "nessuna": {"enable_prime_tower": "0"},
}


def _path() -> Path:
    return config.FDM_PREFS_PATH


def _load() -> Dict[str, dict]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(machine_id: str) -> str:
    v = ((_load().get(machine_id or "") or {}).get("purge"))
    return v if v in MODES else DEFAULT


def set_mode(machine_id: str, mode: str) -> str:
    if mode not in MODES:
        raise ValueError(f"spurgo non valido: {mode}")
    data = _load()
    data.setdefault(machine_id, {})["purge"] = mode
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return mode


def process_keys(mode: str) -> Dict[str, str]:
    return dict(_KEYS.get(mode, {}))
