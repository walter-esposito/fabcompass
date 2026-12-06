"""Timelapse delle stampe con la fotocamera della stampante (2026-11-21).

OrcaForge legge gia' le foto della fotocamera (Snapmaker U1, Bambu,
webcam di Moonraker). Il registratore scatta una foto ogni N secondi
mentre la stampante stampa; quando la stampa finisce (o l'utente ferma)
le foto diventano un'animazione WebP (Pillow: niente programmi esterni).

Codice originale (idea: moonraker-timelapse, GPL-3.0, solo idea).
"""

from __future__ import annotations

import asyncio
import io
import json
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from PIL import Image

from .. import config

MAX_FRAMES = 2000
MAX_HOURS = 24
FPS = 12
WIDTH = 720


def _root() -> Path:
    return config.TIMELAPSE_DIR


class Recorder:
    def __init__(self, machine_id: str, interval: float, camera: Optional[str]):
        self.machine_id = machine_id
        self.interval = interval
        self.camera = camera
        self.started = time.time()
        self.name = f"{machine_id}_{time.strftime('%Y%m%d_%H%M%S')}"
        self.dir = _root() / "frames" / self.name
        self.frames = 0
        self.state = "attesa"          # attesa della stampa / registra / finito
        self.task: Optional[asyncio.Task] = None
        self.stop_requested = False
        self.error: Optional[str] = None

    def info(self) -> Dict[str, Any]:
        return {"name": self.name, "frames": self.frames, "state": self.state,
                "interval": self.interval, "started": time.strftime("%H:%M", time.localtime(self.started)),
                "error": self.error}


_REC: Dict[str, Recorder] = {}


def current(machine_id: str) -> Optional[Recorder]:
    r = _REC.get(machine_id)
    return r if r and r.state != "finito" else None


async def _loop(rec: Recorder, get_status: Callable[[], Awaitable[dict]],
                snapshot: Callable[[Optional[str]], Awaitable[bytes]]) -> None:
    rec.dir.mkdir(parents=True, exist_ok=True)
    printed = False
    deadline = rec.started + MAX_HOURS * 3600
    try:
        while not rec.stop_requested and time.time() < deadline and rec.frames < MAX_FRAMES:
            try:
                st = await get_status()
                state = (st or {}).get("state")
            except Exception as exc:  # stampante momentaneamente non raggiungibile
                rec.error = str(exc)
                state = None
            if state in ("printing", "paused"):
                printed = True
                rec.state = "registra"
                if state == "printing":
                    try:
                        frame = await snapshot(rec.camera)
                        rec.frames += 1
                        (rec.dir / f"{rec.frames:05d}.jpg").write_bytes(frame)
                        rec.error = None
                    except Exception as exc:
                        rec.error = f"foto non riuscita: {exc}"
            elif printed and state in ("idle", "complete", "error", "cancelling", "standby"):
                break                      # stampa finita
            await asyncio.sleep(rec.interval)
    finally:
        rec.state = "finito"
        if rec.frames >= 2:
            await asyncio.to_thread(build, rec.dir, rec.name)


def start(machine_id: str, interval: float, camera: Optional[str],
          get_status: Callable[[], Awaitable[dict]],
          snapshot: Callable[[Optional[str]], Awaitable[bytes]]) -> Recorder:
    if current(machine_id):
        return _REC[machine_id]
    rec = Recorder(machine_id, interval, camera)
    _REC[machine_id] = rec
    rec.task = asyncio.create_task(_loop(rec, get_status, snapshot))
    return rec


def stop(machine_id: str) -> Optional[Recorder]:
    rec = current(machine_id)
    if rec:
        rec.stop_requested = True
    return rec


def build(frames_dir: Path, name: str) -> Optional[Path]:
    """Foto -> animazione WebP (12 fotogrammi al secondo, largo 720)."""
    files = sorted(frames_dir.glob("*.jpg"))
    if len(files) < 2:
        return None
    imgs: List[Image.Image] = []
    for f in files:
        try:
            im = Image.open(io.BytesIO(f.read_bytes())).convert("RGB")
        except Exception:
            continue
        if im.width > WIDTH:
            im = im.resize((WIDTH, int(im.height * WIDTH / im.width)), Image.LANCZOS)
        imgs.append(im)
    if len(imgs) < 2:
        return None
    out = _root() / f"{name}.webp"
    out.parent.mkdir(parents=True, exist_ok=True)
    imgs[0].save(out, "WEBP", save_all=True, append_images=imgs[1:], duration=int(1000 / FPS),
                 loop=0, quality=70, method=4)
    meta = {"name": name, "frames": len(imgs), "created": time.strftime("%Y-%m-%d %H:%M")}
    (_root() / f"{name}.json").write_text(json.dumps(meta), encoding="utf-8")
    return out


def videos(machine_id: str) -> List[Dict[str, Any]]:
    out = []
    for meta in sorted(_root().glob(f"{machine_id}_*.json"), reverse=True):
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (_root() / f"{m['name']}.webp").exists():
            out.append(m)
    return out


def video_path(name: str) -> Optional[Path]:
    if "/" in name or "\\" in name or ".." in name:
        return None
    p = _root() / f"{name}.webp"
    return p if p.exists() else None


def poster_path(name: str) -> Optional[Path]:
    """Ultimo fotogramma come JPEG (fatto una volta, poi riusato)."""
    p = video_path(name)
    if not p:
        return None
    out = _root() / f"{name}.jpg"
    if not out.exists() or out.stat().st_mtime < p.stat().st_mtime:
        with Image.open(p) as im:
            im.seek(max(0, getattr(im, "n_frames", 1) - 1))
            im.convert("RGB").save(out, "JPEG", quality=80)
    return out


def delete(name: str) -> bool:
    p = video_path(name)
    if not p:
        return False
    p.unlink(missing_ok=True)
    (_root() / f"{name}.jpg").unlink(missing_ok=True)
    (_root() / f"{name}.json").unlink(missing_ok=True)
    import shutil
    shutil.rmtree(_root() / "frames" / name, ignore_errors=True)
    return True
