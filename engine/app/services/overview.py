"""Riepilogo di tutte le macchine per il telefono e la pagina Code (2026-12-24).

Una richiesta sola invece di una per macchina, e uno stato riletto al
massimo ogni FRESH secondi anche con piu' pagine aperte. Una macchina spenta
non blocca le altre: si aspetta fino a WAIT e si risponde con l'ultimo stato
noto (o «sto cercando»), mentre la lettura prosegue.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable, Dict, List, Tuple

FRESH = 3.0
WAIT = 4.0
_CACHE: Dict[str, dict] = {}


def status(state: str, **extra: Any) -> dict:
    """state: idle | printing | paused | cancelling | error | offline |
    attention | not_configured. «printing» vale anche per laser e CNC."""
    return {"online": state not in ("offline", "not_configured"), "state": state, **extra}


async def _refresh(mid: str, read: Callable[[], Awaitable[dict]]) -> None:
    try:
        st = await read()
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - macchina spenta: e' uno stato, non un errore
        st = status("offline", detail=str(getattr(exc, "detail", None) or exc))
    _CACHE[mid] = {**_CACHE.get(mid, {}), "status": st, "t": time.monotonic()}


async def collect(readers: List[Tuple[str, Callable[[], Awaitable[dict]]]]) -> Dict[str, dict]:
    loop = asyncio.get_running_loop()
    wait = []
    for mid, read in readers:
        c = _CACHE.get(mid, {})
        task = c.get("task")
        running = task is not None and not task.done() and task.get_loop() is loop
        if not running and time.monotonic() - c.get("t", -1e9) > FRESH:
            task = loop.create_task(_refresh(mid, read))
            _CACHE[mid] = {**c, "task": task}
            running = True
        if running:
            wait.append(task)
    if wait:
        await asyncio.wait(wait, timeout=WAIT)
    return {mid: _CACHE.get(mid, {}).get("status") or status("offline", detail="sto cercando la macchina…")
            for mid, _ in readers}


def forget(mid: str) -> None:
    """Dopo un comando: la prossima lettura e' nuova."""
    _CACHE.get(mid, {}).pop("t", None)


# --- traduzione degli stati delle altre macchine -----------------------------

_MAKERA = {"idle": "idle", "sleep": "idle", "run": "printing", "home": "printing", "jog": "printing",
           "hold": "paused", "pause": "paused", "wait": "paused", "tool": "attention",
           "alarm": "error", "halt": "error", "door": "attention"}
_PLAY = {"starting": "printing", "running": "printing", "finishing": "printing", "paused": "paused",
         "tool": "attention"}


def from_play(p: dict) -> dict:
    """Programma avviato da FabCompass sulla Makera: lo segue gia' un thread,
    non si apre un altro collegamento."""
    pct = p.get("percent")
    return status(_PLAY.get(str(p.get("phase")), "printing"), file=p.get("name"),
                  progress=pct / 100 if isinstance(pct, (int, float)) else None,
                  detail="aspetta l'utensile" if p.get("phase") == "tool" else p.get("error"))


def from_makera(s: dict) -> dict:
    raw = str(s.get("state") or "")
    pr = s.get("progress")
    pct = pr[0] if isinstance(pr, (list, tuple)) and pr else None
    state = _MAKERA.get(raw.lower(), "attention")
    known = raw.lower() in _MAKERA
    detail = s.get("halt_reason") or ("aspetta l'utensile" if raw.lower() == "tool" else None if known else raw)
    tool = (s.get("tool") or [None])[0]
    extra = {"tool": int(tool)} if isinstance(tool, (int, float)) and tool >= 1 else {}   # 0 = sonda
    return status(state, detail=detail, **extra,
                  progress=pct / 100 if state in ("printing", "paused") and isinstance(pct, (int, float)) else None)


_GRBL = {"connessione": "printing", "invio": "printing", "in pausa": "paused", "errore": "error"}


def from_grbl(info: dict) -> dict:
    state = _GRBL.get(str(info.get("state")), "idle")
    done, frac = info.get("elapsed_s") or 0, info.get("progress") or 0.0
    left = done * (1 - frac) / frac / 60 if state == "printing" and frac > 0.03 else None
    return status(state, progress=frac if state != "idle" else None, detail=info.get("error"),
                  time_remaining_min=round(left, 1) if left is not None else None)


def from_galvo(s: dict) -> dict:
    job = s.get("job") or {}
    if job.get("phase") in ("running", "layer"):
        n = job.get("points") or 0
        return status("printing", progress=min(1.0, (job.get("done") or 0) / n) if n else None)
    return status("idle") if s.get("connected") else status("offline", detail="collegala dalla pagina Laser")
