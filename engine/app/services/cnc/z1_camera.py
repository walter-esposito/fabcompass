"""Telecamera integrata della Makera Z1 (2026-11-22).

La Z1 manda la telecamera su un WebSocket separato dal controllo:
ws://<ip>:82/ws_video; dopo il messaggio di testo "start_stream" arrivano
fotogrammi JPEG binari (640x480, ~20 al secondo, verificato su Z1 Pro).
Non esiste un messaggio di stop: si chiude il WebSocket. La porta 2222
(movimenti) non viene toccata.

La Z1 serve probabilmente UN solo spettatore (mentre FabCompass la guarda,
la vista di Makera Studio puo' fermarsi): qui c'e' UN collegamento per
macchina condiviso da tutte le finestre, aperto al primo spettatore e
chiuso IDLE_CLOSE_S secondi dopo l'ultimo.

Protocollo ricavato da ha-makera-z1 (Kannix2005, licenza MIT): solo l'idea
(URL e messaggio), codice scritto da FabCompass.
"""

from __future__ import annotations

import asyncio
import time
from typing import AsyncIterator, Dict, Optional

JPEG_MAGIC = b"\xff\xd8"
MAX_FRAME = 4 * 1024 * 1024
FIRST_FRAME_S = 8.0
IDLE_CLOSE_S = 10.0


def camera_url(host: str) -> str:
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"ws://{host}:82/ws_video"


class CameraError(Exception):
    pass


class _Feed:
    def __init__(self, host: str):
        self.host = host
        self.frame: Optional[bytes] = None
        self.frame_at = 0.0
        self.error: Optional[str] = None
        self.viewers = 0
        self._cond = asyncio.Condition()
        self._task: Optional[asyncio.Task] = None
        self._idle: Optional[asyncio.TimerHandle] = None

    def _ensure(self) -> None:
        if self._task is None or self._task.done():
            self.error = None
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        import websockets  # dipendenza di uvicorn[standard]

        try:
            async with websockets.connect(camera_url(self.host), max_size=MAX_FRAME,
                                          open_timeout=FIRST_FRAME_S, ping_interval=None) as ws:
                await ws.send("start_stream")
                while True:
                    msg = await asyncio.wait_for(ws.recv(), timeout=FIRST_FRAME_S)
                    if isinstance(msg, (bytes, bytearray)) and msg[:2] == JPEG_MAGIC:
                        async with self._cond:
                            self.frame = bytes(msg)
                            self.frame_at = time.monotonic()
                            self._cond.notify_all()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # rete, macchina spenta, telecamera occupata
            self.error = f"telecamera non raggiungibile ({self.host}:82): {exc or exc.__class__.__name__}"
            async with self._cond:
                self._cond.notify_all()

    def _close(self) -> None:
        self._idle = None
        if self.viewers == 0 and self._task is not None:
            self._task.cancel()
            self._task = None
            self.frame = None

    def acquire(self) -> None:
        self.viewers += 1
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        self._ensure()

    def release(self) -> None:
        self.viewers = max(0, self.viewers - 1)
        if self.viewers == 0 and self._idle is None:
            self._idle = asyncio.get_running_loop().call_later(IDLE_CLOSE_S, self._close)

    async def next_frame(self, after: float = 0.0, timeout: float = FIRST_FRAME_S) -> bytes:
        """Il primo fotogramma piu' recente di `after` (monotonic)."""
        deadline = time.monotonic() + timeout
        async with self._cond:
            while self.frame is None or self.frame_at <= after:
                if self.error:
                    raise CameraError(self.error)
                left = deadline - time.monotonic()
                if left <= 0:
                    raise CameraError("la telecamera non manda immagini (è usata da Makera Studio?)")
                try:
                    await asyncio.wait_for(self._cond.wait(), timeout=left)
                except asyncio.TimeoutError:
                    pass
            return self.frame


_FEEDS: Dict[str, _Feed] = {}


def _feed(host: str) -> _Feed:
    f = _FEEDS.get(host)
    if f is None:
        f = _FEEDS[host] = _Feed(host)
    return f


async def snapshot(host: str) -> bytes:
    f = _feed(host)
    f.acquire()
    try:
        return await f.next_frame()
    finally:
        f.release()


async def mjpeg(host: str, fps: float = 10.0) -> AsyncIterator[bytes]:
    """Parti multipart/x-mixed-replace (boundary 'frame') per un <img>."""
    f = _feed(host)
    f.acquire()
    try:
        last = 0.0
        period = 1.0 / max(1.0, min(fps, 25.0))
        while True:
            jpg = await f.next_frame(after=last)
            last = f.frame_at
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                   + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
            await asyncio.sleep(period)
    except CameraError:
        return
    finally:
        f.release()
