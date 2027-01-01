"""Controllo errori di stampa con la fotocamera (2026-11-21).

Rete neurale del progetto Obico (ex The Spaghetti Detective, AGPL-3.0):
riconosce gli "spaghetti" e le stampe staccate nella foto della
fotocamera. Gira sul PC con onnxruntime: nessuna immagine esce di casa.
Il modello (~200 MB) si scarica una volta, su richiesta dell'utente, dal
sito di Obico e si verifica con lo SHA-256 pubblicato nel loro repository.

Decodifica come obico-server/ml_api/lib/onnx.py: ingresso RGB 0..1
ridimensionato a 416x416 (senza bordi), uscite [box 1xNx1x4 normalizzati
x1y1x2y2, confidenze 1xNx1], soglia 0,08 e NMS 0,45; punteggio = somma
delle confidenze, mediato nel tempo (come Obico) per non dare falsi
allarmi su una foto sola.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from .. import config

log = logging.getLogger("orcaforge.watch")

MODEL_URL = "https://www.obico.io/static_pub/ml-models/model-weights-5a6b1be1fa.onnx"
MODEL_SHA256 = "0a6ebd8e30dbf6a450c50f9c0a5406f04ba7eb1c99fd5996e888c78bb383b9aa"
THRESH = 0.08
NMS = 0.45
ALERT = 0.40          # punteggio medio oltre il quale si avvisa
PAUSE = 0.60          # ... e si mette in pausa (se scelto)
DARK = 14             # luminosita' media (0-255) sotto cui la foto non serve
BLIND = 5             # foto mancate di fila prima di dirlo
# avvisi: on_event(machine_id, "alarm" | "paused" | "blind"), lo imposta main
on_event: Optional[Callable[[str, str], None]] = None


class WatchError(RuntimeError):
    pass


def model_path() -> Path:
    return config.MODELS_DIR / "obico-failure.onnx"


def model_ready() -> bool:
    p = model_path()
    return p.exists() and p.stat().st_size > 10_000_000


_DL: Dict[str, Any] = {"running": False, "done": 0, "total": 0, "error": None}


def download_state() -> Dict[str, Any]:
    return dict(_DL, ready=model_ready())


def download() -> None:
    """Scarica il modello (bloccante: da eseguire in un thread)."""
    import httpx
    if model_ready() or _DL["running"]:
        return
    _DL.update(running=True, done=0, total=0, error=None)
    p = model_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    part = p.with_suffix(".part")
    h = hashlib.sha256()
    try:
        with httpx.stream("GET", MODEL_URL, follow_redirects=True, timeout=60.0) as r:
            r.raise_for_status()
            _DL["total"] = int(r.headers.get("content-length") or 0)
            with part.open("wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
                    h.update(chunk)
                    _DL["done"] += len(chunk)
        if h.hexdigest() != MODEL_SHA256:
            part.unlink(missing_ok=True)
            raise WatchError("il file scaricato non corrisponde a quello pubblicato da Obico (SHA-256)")
        part.replace(p)
    except Exception as exc:
        _DL["error"] = str(exc)
    finally:
        _DL["running"] = False


_SESSION: Dict[str, Any] = {}


def _session():
    if "s" not in _SESSION:
        if not model_ready():
            raise WatchError("modello non scaricato")
        import onnxruntime
        _SESSION["s"] = onnxruntime.InferenceSession(str(model_path()), providers=["CPUExecutionProvider"])
    return _SESSION["s"]


def _nms(boxes: np.ndarray, scores: np.ndarray, thr: float) -> List[int]:
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-9)
        order = order[1:][iou <= thr]
    return keep


def detect(jpeg: bytes) -> List[Tuple[float, Tuple[float, float, float, float]]]:
    """[(confidenza, (x1, y1, x2, y2) in 0..1)] dei difetti trovati."""
    s = _session()
    inp = s.get_inputs()[0]
    h, w = int(inp.shape[2]), int(inp.shape[3])
    img = Image.open(io.BytesIO(jpeg)).convert("RGB").resize((w, h), Image.BILINEAR)
    x = (np.asarray(img, dtype=np.float32) / 255.0).transpose(2, 0, 1)[None]
    boxes, confs = s.run(None, {inp.name: x})[:2]
    boxes = boxes[0, :, 0, :]
    conf = confs[0].max(axis=1)
    sel = conf > THRESH
    if not sel.any():
        return []
    b, c = boxes[sel], conf[sel]
    return [(float(c[i]), tuple(float(v) for v in b[i])) for i in _nms(b, c, NMS)]


def too_dark(jpeg: bytes) -> bool:
    try:
        return float(np.asarray(Image.open(io.BytesIO(jpeg)).convert("L").resize((64, 64))).mean()) < DARK
    except OSError:
        return False


def score(dets) -> float:
    return float(sum(c for c, _b in dets))


# ---------------------------------------------------------------- sorveglianza

class Watch:
    def __init__(self, machine_id: str, interval: float, auto_pause: bool):
        self.machine_id = machine_id
        self.interval = interval
        self.auto_pause = auto_pause
        self.ewm = 0.0
        self.last = 0.0
        self.checks = 0
        self.state = "attesa"        # attesa / controlla / allarme / in pausa / finito
        self.alert_at: Optional[str] = None
        self.error: Optional[str] = None
        self.stop_requested = False
        self.task: Optional[asyncio.Task] = None
        self.frame: Optional[bytes] = None
        self.misses = 0
        self.held = False            # la stampante ha confermato la nostra pausa

    def info(self) -> Dict[str, Any]:
        return {"state": self.state, "score": round(self.ewm, 3), "last": round(self.last, 3),
                "checks": self.checks, "auto_pause": self.auto_pause, "interval": self.interval,
                "alert_at": self.alert_at, "error": self.error}


_W: Dict[str, Watch] = {}


def current(machine_id: str) -> Optional[Watch]:
    w = _W.get(machine_id)
    return w if w and w.state != "finito" else None


def _tell(w: Watch, what: str) -> None:
    if on_event is not None:
        try:
            on_event(w.machine_id, what)
        except Exception:  # noqa: BLE001 - l'avviso non ferma il controllo
            log.warning("avviso non registrato", exc_info=True)


async def _loop(w: Watch, get_status: Callable[[], Awaitable[dict]],
                snapshot: Callable[[Optional[str]], Awaitable[bytes]],
                pause: Callable[[], Awaitable[Any]]) -> None:
    printed = False
    try:
        while not w.stop_requested:
            try:
                state = (await get_status() or {}).get("state")
            except Exception as exc:
                w.error, state = str(exc), None
            if state == "printing":
                printed = True
                if w.state == "attesa":
                    w.state = "controlla"
                elif w.state == "in pausa" and w.held:
                    # l'utente ha guardato e ripreso: si ricomincia a contare,
                    # senza fermarla di nuovo contro la sua scelta
                    w.state, w.held, w.auto_pause, w.ewm, w.checks = "controlla", False, False, 0.0, 0
                try:
                    frame = await snapshot(None)
                    if too_dark(frame):
                        raise WatchError("la foto è troppo buia, accendi la luce")
                    dets = await asyncio.to_thread(detect, frame)
                    w.last = score(dets)
                    w.frame = frame
                    w.checks += 1
                    # media mobile esponenziale: una foto sola non basta
                    w.ewm = w.last if w.checks == 1 else 0.7 * w.ewm + 0.3 * w.last
                    w.error = None
                    w.misses = 0
                    if w.checks > 1 and w.ewm >= ALERT and w.state == "controlla":
                        w.state = "allarme"
                        w.alert_at = time.strftime("%H:%M")
                        _tell(w, "alarm")
                    if w.auto_pause and w.checks > 1 and w.ewm >= PAUSE:
                        first = w.state != "in pausa"
                        await pause()
                        w.state = "in pausa"
                        if first:
                            _tell(w, "paused")
                except Exception as exc:
                    w.error = f"controllo non riuscito: {exc}"
                    w.misses += 1
                    if w.misses == BLIND:
                        _tell(w, "blind")
            elif state == "paused":
                w.held = w.state == "in pausa"
            elif printed and state in ("idle", "complete", "error", "cancelling", "standby"):
                break
            await asyncio.sleep(w.interval)
    finally:
        w.state = "finito"


def start(machine_id: str, interval: float, auto_pause: bool, get_status, snapshot, pause) -> Watch:
    if current(machine_id):
        return _W[machine_id]
    if not model_ready():
        raise WatchError("Prima scarica il modello per il controllo errori.")
    w = Watch(machine_id, interval, auto_pause)
    _W[machine_id] = w
    w.task = asyncio.create_task(_loop(w, get_status, snapshot, pause))
    return w


def stop(machine_id: str) -> Optional[Watch]:
    w = current(machine_id)
    if w:
        w.stop_requested = True
    return w
