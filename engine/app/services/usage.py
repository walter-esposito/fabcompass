"""Ore di stampa e filamento di ogni stampante (2026-12-27).

Klipper/Moonraker (Snapmaker U1) tiene da solo i totali di tutta la vita:
si leggono quelli. Bambu e Anycubic in rete locale non li danno (verificato
su A1 mini e Kobra X vere): li conta FabCompass guardando lo stato, da
quando c'e' questa funzione. L'utente puo' scrivere i valori che legge sul
display, e il conteggio prosegue da li'.

CNC e laser: ore e numero di lavori avviati da FabCompass (nessuna lettura in
piu' alla macchina: la Makera accetta un collegamento alla volta).

File: config.USAGE_PATH = {machine_id: {"since", "seconds", "grams", "jobs",
"unknown", "live", "sent", "printer"}}.
- live = stampa in corso {file, t, p, s, g}: ultima lettura, avanzamento,
  secondi contati, grammi previsti (None = file non preparato qui);
- sent = grammi degli ultimi file mandati alla stampante;
- printer = ultimi totali letti dalla stampante, per quando e' spenta.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Dict, List, Optional

from .. import config

KEEP_SENT = 60
STEP = 180.0              # letture piu' lontane di cosi': il motore era fermo
BUSY = ("printing", "paused", "cancelling", "attention")
STILL = ("paused", "attention")      # ferma: aspetta l'utente
PLA_G_PER_MM = 1.24 * 2.4053 / 1000     # filo da 1,75 mm, se la stampante non dice il peso
_LOCK = threading.RLock()


def _load() -> Dict[str, dict]:
    try:
        d = json.loads(config.USAGE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}


def _save(data: Dict[str, dict]) -> None:
    p = config.USAGE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _row(data: Dict[str, dict], mid: str) -> dict:
    r = data.setdefault(mid, {})
    for k, v in (("seconds", 0.0), ("grams", 0.0), ("jobs", 0), ("unknown", 0), ("since", time.strftime("%Y-%m-%d"))):
        r.setdefault(k, v)
    return r


def stem(name: Any) -> str:
    n = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    return re.sub(r"(\.gcode)?(\.3mf)?$", "", n)


def sent(mid: str, name: str, grams: Optional[List[float]]) -> None:
    """Un file preparato qui e' andato alla stampante: se ne ricorda il peso."""
    g = sum(x for x in grams or [] if isinstance(x, (int, float)))
    if g <= 0 or not stem(name):
        return
    with _LOCK:
        data = _load()
        r = _row(data, mid)
        files = {k: v for k, v in (r.get("sent") or {}).items() if k != stem(name)}
        files[stem(name)] = round(g, 2)
        r["sent"] = dict(list(files.items())[-KEEP_SENT:])
        _save(data)


def _used(live: dict, done: bool) -> float:
    return (live.get("g") or 0.0) * (1.0 if done else min(1.0, live.get("p") or 0.0))


def _close(r: dict, now: float, done: bool) -> None:
    live = r.pop("live")
    done = done or (live.get("p") or 0) >= 0.98
    gap = now - live["t"]
    if gap > STEP:
        # il motore era spento quando e' finita: il resto si stima dal ritmo
        p, s = live.get("p") or 0, live["s"]
        gap = min(gap, s / p * (1 - p)) if done and p > 0.05 else 0.0
    if not live.get("paused"):
        r["seconds"] += max(0.0, gap)
    r["grams"] += _used(live, done)
    r["jobs"] += 1
    if live.get("g") is None:
        r["unknown"] += 1


def observe(mid: str, st: Dict[str, Any], now: Optional[float] = None) -> None:
    """Uno stato appena letto. Una stampante spenta o irraggiungibile non
    chiude la stampa: magari e' caduta solo la rete."""
    now = time.time() if now is None else now
    state = st.get("state")
    if state in ("offline", "not_configured", None):
        return
    with _LOCK:
        data = _load()
        live = (data.get(mid) or {}).get("live")
        busy = state in BUSY
        if not live and not busy:
            return
        r = _row(data, mid)
        file, p = stem(st.get("file")), st.get("progress")
        p = float(p) if isinstance(p, (int, float)) else None
        # appena partita la stampante puo' dare ancora il 100% di quella prima
        if p is not None and p >= 0.98 and not (live or {}).get("p"):
            p = None
        if live and busy:
            # stesso file che riparte da capo = un'altra stampa
            other = (file and live.get("file") and file != live["file"]) or (
                p is not None and p < (live.get("p") or 0) - 0.3)
            if other:
                _close(r, now, False)
                live = None
        if live and not busy:
            _close(r, now, state == "idle" and st.get("detail") == "stampa completata")
        elif busy:
            if not live:
                live = r["live"] = {"file": file, "t": now, "p": p or 0.0, "s": 0.0, "g": None}
            dt = max(0.0, now - live["t"])
            if not live.get("paused") and state not in STILL:
                live["s"] += dt
                r["seconds"] += dt
            live.update(t=now, paused=state in STILL, file=live.get("file") or file)
            if p is not None:
                live["p"] = max(live.get("p") or 0.0, p)
            if live["g"] is None:
                live["g"] = (r.get("sent") or {}).get(live["file"])
        _save(data)


def from_printer(mid: str, totals: Optional[Dict[str, float]]) -> None:
    if not totals:
        return
    with _LOCK:
        data = _load()
        r = _row(data, mid)
        if r.get("printer") != totals:
            r["printer"] = totals
            _save(data)


def correct(mid: str, hours: Optional[float], kg: Optional[float]) -> None:
    """I totali veri, letti dall'utente sul display."""
    with _LOCK:
        data = _load()
        r = _row(data, mid)
        if hours is not None:
            r["seconds"] = hours * 3600.0
        if kg is not None:
            live = r.get("live")
            r["grams"] = kg * 1000.0 - (_used(live, False) if live else 0.0)
            r["unknown"] = 0
        r["set"] = time.strftime("%Y-%m-%d")
        _save(data)


def totals(mid: str) -> Dict[str, Any]:
    """{source: "printer" | "counted", hours, kg, since, unknown, corrected}"""
    r = _load().get(mid) or {}
    p = r.get("printer")
    if p:
        return {"source": "printer", "hours": p["hours"], "kg": p["kg"], "since": None, "unknown": 0,
                "jobs": r.get("jobs") or 0, "corrected": False}
    live = r.get("live")
    return {"source": "counted", "hours": round((r.get("seconds") or 0) / 3600, 2),
            "kg": round(max(0.0, (r.get("grams") or 0) + (_used(live, False) if live else 0)) / 1000, 3),
            "since": r.get("since") or time.strftime("%Y-%m-%d"), "unknown": r.get("unknown") or 0,
            "jobs": r.get("jobs") or 0,
            "corrected": bool(r.get("set"))}


def moonraker_totals(job_totals: Any, jobs: Any) -> Optional[Dict[str, float]]:
    """Moonraker conta il filo in millimetri: il peso viene dal rapporto
    grammi/mm degli ultimi file, altrimenti da un PLA da 1,75 mm."""
    if not isinstance(job_totals, dict):
        return None
    secs, mm = job_totals.get("total_print_time"), job_totals.get("total_filament_used")
    if not isinstance(secs, (int, float)) or not isinstance(mm, (int, float)):
        return None
    g = length = 0.0
    for j in jobs if isinstance(jobs, list) else []:
        m = (j.get("metadata") if isinstance(j, dict) else None) or {}
        w, x = m.get("filament_weight_total"), m.get("filament_total")
        if isinstance(w, (int, float)) and isinstance(x, (int, float)) and w > 0 and x > 0:
            g, length = g + w, length + x
    ratio = g / length if length else PLA_G_PER_MM
    if not 0.001 < ratio < 0.02:
        ratio = PLA_G_PER_MM
    return {"hours": round(secs / 3600, 2), "kg": round(mm * ratio / 1000, 3)}
