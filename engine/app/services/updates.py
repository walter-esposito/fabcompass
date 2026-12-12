"""C'è una versione nuova di FabCompass? (2026-12-12)

L'aggiornamento vero lo fa la finestra di FabCompass (Tauri, plugin
updater: frontend/src-tauri/src/lib.rs) all'avvio. Qui il motore legge lo
stesso latest.json dall'ultima release su GitHub, così la pagina può dire
«È uscita la 0.8: chiudi e riapri FabCompass per aggiornare» anche a chi
tiene il programma aperto per giorni o ha scelto «Più tardi».

Una lettura ogni 6 ore al massimo; senza internet risponde «non so».
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, Optional, Tuple

LATEST_URL = "https://github.com/walter-esposito/fabcompass/releases/latest/download/latest.json"
RELEASES_URL = "https://github.com/walter-esposito/fabcompass/releases/latest"
CACHE_S = 6 * 3600

_cache: Dict[str, Any] = {"t": 0.0, "data": None}


def parse(v: str) -> Tuple[Tuple[int, int, int], Tuple]:
    """'0.7.1-beta' -> ((0, 7, 1), (0, 'beta')). Regole semver: una versione
    senza suffisso viene dopo la stessa con il suffisso (0.7.0 > 0.7.0-beta)."""
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?", v or "")
    if not m:
        raise ValueError(f"versione non valida: {v!r}")
    core = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    pre = m.group(4)
    if not pre:
        return core, (1,)
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return core, (0,) + parts


def newer(a: str, b: str) -> bool:
    """True se a è più nuova di b."""
    return parse(a) > parse(b)


def _fetch(url: str) -> dict:
    # httpx (certificati di certifi): urllib su alcuni PC Windows non trova
    # l'autorità del certificato di GitHub (CERTIFICATE_VERIFY_FAILED)
    import httpx
    r = httpx.get(url, headers={"User-Agent": "FabCompass-engine"}, timeout=8, follow_redirects=True)
    r.raise_for_status()
    return r.json()


def check(current: str, fetch: Optional[Callable[[str], dict]] = None, force: bool = False) -> dict:
    now = time.time()
    data = _cache["data"]
    error = None
    if force or data is None or now - _cache["t"] > CACHE_S:
        try:
            data = (fetch or _fetch)(LATEST_URL)
            _cache.update(t=now, data=data)
        except Exception as exc:  # noqa: BLE001 - senza rete non è un errore
            error = str(exc)
            data = _cache["data"]
    latest = (data or {}).get("version")
    out: Dict[str, Any] = {"current": current, "latest": latest, "available": False,
                           "url": RELEASES_URL, "error": error}
    if latest:
        try:
            out["available"] = newer(latest, current)
        except ValueError:
            pass
    return out
