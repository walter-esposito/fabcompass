"""Timelapse delle stampe con la fotocamera della stampante (2026-11-21).

FabCompass legge gia' le foto della fotocamera (Snapmaker U1, Bambu,
webcam di Moonraker). Il registratore scatta una foto ogni N secondi
mentre la stampante stampa; quando la stampa finisce (o l'utente ferma)
le foto diventano un video MP4 H.264 (PyAV, FFmpeg incluso: niente
programmi esterni), che si apre con un doppio clic in Windows e nei
telefoni. Fino al 2026-12-06 era un WebP animato: i vecchi si convertono
in MP4 la prima volta che servono (Foto di Windows mostrava solo la prima
immagine del WebP).

Codice originale (idea: moonraker-timelapse, GPL-3.0, solo idea).
"""

from __future__ import annotations

import asyncio
import io
import json
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Iterable, Iterator, List, Optional

from PIL import Image

from .. import config

MAX_FRAMES = 2000
MAX_HOURS = 24
FPS = 12
WIDTH = 720
_CONVERT = threading.Lock()   # un vecchio WebP si converte una volta sola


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


def _even(im: Image.Image) -> Image.Image:
    """Larghezza massima WIDTH e misure pari (H.264 in yuv420p le vuole pari)."""
    im = im.convert("RGB")
    if im.width > WIDTH:
        im = im.resize((WIDTH, int(im.height * WIDTH / im.width)), Image.LANCZOS)
    w, h = im.width // 2 * 2, im.height // 2 * 2
    return im if (w, h) == im.size else im.crop((0, 0, w, h))


def write_mp4(frames: Iterable[Image.Image], out: Path, fps: int = FPS) -> int:
    """Fotogrammi -> MP4 H.264 (yuv420p, faststart: parte subito anche
    nel browser). Ritorna quanti fotogrammi ha scritto."""
    import av

    tmp = out.with_suffix(".tmp.mp4")
    n = 0
    with av.open(str(tmp), "w", options={"movflags": "+faststart"}) as box:
        stream = None
        size = None
        for im in frames:
            im = _even(im)
            if stream is None:
                size = im.size
                stream = box.add_stream("libx264", rate=fps)
                stream.width, stream.height = size
                stream.pix_fmt = "yuv420p"
                stream.options = {"crf": "23", "preset": "veryfast"}
            elif im.size != size:
                im = im.resize(size, Image.LANCZOS)
            for packet in stream.encode(av.VideoFrame.from_image(im)):
                box.mux(packet)
            n += 1
        if stream is not None:
            for packet in stream.encode():
                box.mux(packet)
    if n < 2:
        tmp.unlink(missing_ok=True)
        return 0
    tmp.replace(out)
    return n


def _jpg_frames(files: List[Path]) -> Iterator[Image.Image]:
    for f in files:
        try:
            yield Image.open(io.BytesIO(f.read_bytes()))
        except Exception:
            continue


def build(frames_dir: Path, name: str) -> Optional[Path]:
    """Foto -> video MP4 (12 fotogrammi al secondo, largo 720) e immagine
    ferma (l'ultima foto, la stampa finita)."""
    files = sorted(frames_dir.glob("*.jpg"))
    if len(files) < 2:
        return None
    out = _root() / f"{name}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    n = write_mp4(_jpg_frames(files), out)
    if n < 2:
        return None
    for f in reversed(files):
        try:
            _even(Image.open(f)).save(_root() / f"{name}.jpg", "JPEG", quality=80)
            break
        except Exception:
            continue
    meta = {"name": name, "frames": n, "created": time.strftime("%Y-%m-%d %H:%M")}
    (_root() / f"{name}.json").write_text(json.dumps(meta), encoding="utf-8")
    return out


def videos(machine_id: str) -> List[Dict[str, Any]]:
    out = []
    for meta in sorted(_root().glob(f"{machine_id}_*.json"), reverse=True):
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if _safe(m.get("name", "")) and any((_root() / f"{m['name']}{e}").exists() for e in (".mp4", ".webp")):
            out.append(m)
    return out


def _safe(name: str) -> bool:
    return bool(name) and not ("/" in name or "\\" in name or ".." in name)


def _webp_frames(path: Path) -> Iterator[Image.Image]:
    with Image.open(path) as im:
        for i in range(getattr(im, "n_frames", 1)):
            im.seek(i)
            yield im.convert("RGB")


def video_path(name: str) -> Optional[Path]:
    """Il video MP4; un vecchio WebP animato viene convertito la prima volta."""
    if not _safe(name):
        return None
    mp4 = _root() / f"{name}.mp4"
    if mp4.exists():
        return mp4
    webp = _root() / f"{name}.webp"
    if not webp.exists():
        return None
    with _CONVERT:
        if mp4.exists():
            return mp4
        poster_path(name)                   # l'immagine ferma prima di togliere il WebP
        if write_mp4(_webp_frames(webp), mp4) < 2:
            return None
        webp.unlink(missing_ok=True)
    return mp4


def poster_path(name: str) -> Optional[Path]:
    """Ultimo fotogramma come JPEG (fatto una volta, poi riusato)."""
    if not _safe(name):
        return None
    out = _root() / f"{name}.jpg"
    if out.exists():
        return out
    webp = _root() / f"{name}.webp"
    mp4 = _root() / f"{name}.mp4"
    last = None
    if webp.exists():
        with Image.open(webp) as im:
            im.seek(max(0, getattr(im, "n_frames", 1) - 1))
            last = im.convert("RGB")
    elif mp4.exists():
        import av
        with av.open(str(mp4)) as box:
            for frame in box.decode(video=0):
                last = frame
        last = last.to_image() if last is not None else None
    if last is None:
        return None
    last.save(out, "JPEG", quality=80)
    return out


def delete(name: str) -> bool:
    if not _safe(name) or not (_root() / f"{name}.json").exists():
        return False
    for ext in (".mp4", ".webp", ".jpg"):
        (_root() / f"{name}{ext}").unlink(missing_ok=True)
    (_root() / f"{name}.json").unlink(missing_ok=True)
    import shutil
    shutil.rmtree(_root() / "frames" / name, ignore_errors=True)
    return True
