"""Scansioni salvate in ~/.orcaforge/scansioni e lavoro in sottofondo.

Una alla volta (occupano tutto il processore); le altre aspettano. Se il
motore si chiude a metà, alla riapertura si riparte dal video.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from ... import config
from .. import optional_models as OM
from . import solid as SO

log = logging.getLogger(__name__)
VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".3gp", ".avi"}
QUALITIES = ("veloce", "preciso")
_ID = re.compile(r"^[0-9a-f]{12}$")
_QUEUE: "queue.Queue[str]" = queue.Queue()
_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {"thread": None, "proc": None, "id": None, "resumed": False, "known": set()}


class Missing(KeyError):
    pass


def _dir(sid: str) -> Path:
    p = config.SCANS_DIR / sid
    if not _ID.match(sid) or not (p / "scan.json").is_file():
        raise Missing(sid)
    return p


def _json(p: Path) -> dict:
    for _ in range(5):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            time.sleep(0.02)
    return {}


def _write(p: Path, data: dict) -> None:
    tmp = p.with_name(p.name + f".{secrets.token_hex(3)}")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for _ in range(20):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            time.sleep(0.02)
    tmp.unlink(missing_ok=True)


def get(sid: str) -> dict:
    d = _dir(sid)
    meta, st = _json(d / "scan.json"), _json(d / "stato.json")
    out = {"id": sid, "name": meta.get("name", ""), "created": meta.get("created"),
           "options": meta.get("options", {}), "photo": (d / "foto.jpg").is_file(), "state": "waiting",
           "step": None, "progress": 0.0, "warnings": [], "error": None, "size_mm": None, "real": False}
    out.update({k: v for k, v in st.items() if k != "photo"})
    out["can_retry"] = out["state"] == "error" and any(d.glob("video.*"))
    if out["state"] == "running" and st.get("started"):
        out["elapsed_s"] = round(time.time() - st["started"])
    return out


def listing() -> List[dict]:
    resume()
    if not config.SCANS_DIR.is_dir():
        return []
    ids = [p.name for p in config.SCANS_DIR.iterdir() if _ID.match(p.name) and (p / "scan.json").is_file()]
    return sorted((get(i) for i in ids), key=lambda s: -(s["created"] or 0))


def new_folder() -> Path:
    config.SCANS_DIR.mkdir(parents=True, exist_ok=True)
    p = config.SCANS_DIR / secrets.token_hex(6)
    p.mkdir()
    return p


def add(folder: Path, name: str, options: dict) -> dict:
    """Il video è già in `folder`: registra la scansione e la mette in fila."""
    _write(folder / "scan.json", {"name": name, "created": time.time(), "options": options})
    _enqueue(folder.name)
    return get(folder.name)


def _enqueue(sid: str) -> None:
    with _LOCK:
        if sid in _STATE["known"]:
            return
        _STATE["known"].add(sid)
        _QUEUE.put(sid)
        if _STATE["thread"] is None or not _STATE["thread"].is_alive():
            _STATE["thread"] = threading.Thread(target=_loop, name="scan3d", daemon=True)
            _STATE["thread"].start()


def resume() -> None:
    """Dopo un riavvio: riprende quelle rimaste a metà."""
    with _LOCK:
        if _STATE["resumed"]:
            return
        _STATE["resumed"] = True
    if not config.SCANS_DIR.is_dir():
        return
    for p in sorted(config.SCANS_DIR.iterdir(), key=lambda x: x.stat().st_mtime):
        if not _ID.match(p.name) or p.name in _STATE["known"]:
            continue
        if not (p / "scan.json").is_file():
            if time.time() - p.stat().st_mtime > 3600:
                shutil.rmtree(p, ignore_errors=True)        # caricamento interrotto
            continue
        if get(p.name)["state"] in ("waiting", "running") and any(p.glob("video.*")):
            (p / "stato.json").unlink(missing_ok=True)
            _enqueue(p.name)


def command(folder: Path) -> list:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--scan-worker", str(folder)]
    return [sys.executable, "-m", "app.services.scan3d.worker", str(folder)]


def _loop() -> None:
    while True:
        try:
            sid = _QUEUE.get(timeout=30)
        except queue.Empty:
            with _LOCK:
                if _QUEUE.empty():
                    _STATE["thread"] = None
                    return
            continue
        try:
            _one(sid)
        except Exception:
            log.exception("scansione %s", sid)
        finally:
            with _LOCK:
                _STATE["known"].discard(sid)
                _STATE["proc"] = _STATE["id"] = None


def _one(sid: str) -> None:
    try:
        d = _dir(sid)
    except Missing:
        return                          # cancellata mentre aspettava
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    with (d / "registro.txt").open("wb") as out:
        with _LOCK:
            p = subprocess.Popen(command(d), cwd=str(config.BASE_DIR), stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=subprocess.STDOUT, creationflags=flags,
                                 start_new_session=os.name != "nt")
            _STATE["proc"], _STATE["id"] = p, sid
        p.wait()
    if d.is_dir() and _json(d / "stato.json").get("state") not in ("done", "error"):
        _write(d / "stato.json", {"state": "error", "error":
                                  "La ricostruzione si è interrotta: riprova; se succede ancora, rifai il video."})


def _kill(sid: str) -> None:
    with _LOCK:
        p = _STATE["proc"] if _STATE["id"] == sid else None
    if p is None or p.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        import signal
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        pass


def delete(sid: str) -> None:
    d = _dir(sid)
    (d / "scan.json").unlink(missing_ok=True)          # da qui in poi non esiste più
    _kill(sid)
    for _ in range(20):
        shutil.rmtree(d, ignore_errors=True)
        if not d.exists():
            return
        time.sleep(0.1)


def retry(sid: str, quality: Optional[str] = None) -> dict:
    d = _dir(sid)
    if not get(sid)["can_retry"]:
        raise ValueError("Il video non c'è più: caricalo di nuovo.")
    if quality in QUALITIES:
        meta = _json(d / "scan.json")
        meta["options"]["quality"] = quality
        _write(d / "scan.json", meta)
    (d / "stato.json").unlink(missing_ok=True)
    _enqueue(sid)
    return get(sid)


def resize(sid: str, height_mm: float) -> dict:
    """Porta il pezzo all'altezza scritta dall'utente (in proporzione)."""
    d = _dir(sid)
    if get(sid)["state"] != "done":
        raise ValueError("La scansione non è ancora pronta.")
    with np.load(d / "superficie.npz") as z:
        v, f = z["v"].astype(np.float64), z["f"].astype(np.int64)
    v *= height_mm / SO.bounds(v)[2]
    (d / "pezzo.stl").write_bytes(SO.stl(v, f))
    st = _json(d / "stato.json")
    _write(d / "stato.json", {**st, "size_mm": [round(x, 1) for x in SO.bounds(v)], "real": True})
    return get(sid)


def rename(sid: str, name: str) -> dict:
    d = _dir(sid)
    _write(d / "scan.json", {**_json(d / "scan.json"), "name": name})
    return get(sid)


def ready() -> bool:
    return OM.ready("scan3d")
