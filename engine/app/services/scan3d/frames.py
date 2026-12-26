"""Dal video ai fotogrammi buoni: uno per ogni tratto, il più nitido."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List

import numpy as np

MIN_SECONDS = 8.0
MAX_SECONDS = 300.0
LONG_SIDE = 1600        # px: basta per 0,2-0,3 mm su un oggetto da tavolo
COUNT = {"veloce": 48, "preciso": 80}


class ScanError(Exception):
    """Errore spiegato all'utente (testo in italiano, chiave di traduzione)."""


def _sharp(gray: np.ndarray) -> float:
    g = gray.astype(np.float32)
    lap = 4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    # si divide per il contrasto: un'inquadratura più ricca non vince sempre
    return float(lap.var() / (g.var() + 25.0))


def _gray(frame, w: int, h: int) -> np.ndarray:
    k = 480 / max(w, h)
    f = frame.reformat(width=max(2, int(w * k) // 2 * 2), height=max(2, int(h * k) // 2 * 2), format="gray")
    p = f.planes[0]
    return np.frombuffer(bytes(p), np.uint8).reshape(f.height, p.line_size)[:, :f.width]


def _save(frame, path: Path) -> None:
    from PIL import Image
    w, h = frame.width, frame.height
    k = min(1.0, LONG_SIDE / max(w, h))
    f = frame.reformat(width=int(w * k) // 2 * 2, height=int(h * k) // 2 * 2, format="rgb24", interpolation="AREA")
    im = Image.fromarray(f.to_ndarray())
    rot = int(getattr(frame, "rotation", 0) or 0) % 360      # video girati in verticale
    if rot:
        im = im.rotate(rot, expand=True)
    im.save(path, quality=95, subsampling=0)


def extract(video: Path, out: Path, count: int, progress: Callable[[float], None]) -> List[dict]:
    """Salva i fotogrammi in `out`; per ognuno nome, secondo e nitidezza."""
    import av
    out.mkdir(parents=True, exist_ok=True)
    try:
        box = av.open(str(video))
        st = box.streams.video[0]
    except Exception:
        raise ScanError("Non riesco ad aprire questo video: prova con un MP4 o un MOV del telefono.") from None
    with box:
        dur = float(st.duration * st.time_base) if st.duration else (box.duration or 0) / 1e6
        if dur < MIN_SECONDS:
            raise ScanError("Il video è troppo corto: servono due giri lenti, circa un minuto.")
        if dur > MAX_SECONDS:
            raise ScanError("Il video è troppo lungo: bastano uno o due minuti.")
        st.thread_type = "AUTO"
        step = dur / count
        found: List[dict] = []
        best, best_s, slot, t0 = None, -1.0, 0, None

        def close():
            nonlocal best, best_s
            if best is not None:
                name = f"f{len(found):03d}.jpg"
                _save(best, out / name)
                found.append({"name": name, "t": round(float(best.time) - t0, 2), "sharp": round(best_s, 4)})
            best, best_s = None, -1.0

        try:
            for frame in box.decode(st):
                if frame.time is None:
                    continue
                if t0 is None:
                    t0 = float(frame.time)
                k = min(count - 1, int((float(frame.time) - t0) / step))
                if k != slot:
                    close()
                    slot = k
                    progress(k / count)
                s = _sharp(_gray(frame, frame.width, frame.height))
                if s > best_s:
                    best, best_s = frame, s
            close()
        except av.FFmpegError:
            close()                       # coda rovinata: si tiene ciò che c'è
    if len(found) < 15:
        raise ScanError("Dal video ricavo troppo poche immagini: rifallo più lungo e lento.")
    # i fotogrammi mossi rovinano la superficie: via quelli molto sotto la media
    med = float(np.median([f["sharp"] for f in found]))
    good = [f for f in found if f["sharp"] >= 0.25 * med]
    if len(good) >= 0.7 * len(found):
        for f in found:
            if f not in good:
                (out / f["name"]).unlink(missing_ok=True)
        found = good
    return found


def poor(folder: Path):
    """(scure, mosse): quota delle immagini troppo buie e di quelle sfocate."""
    from PIL import Image
    from scipy.ndimage import gaussian_filter
    dark, blur = [], []
    for p in sorted(folder.glob("*.jpg"))[::3]:
        im = Image.open(p).convert("L")
        im.thumbnail((800, 800))
        a = gaussian_filter(np.asarray(im, np.float32), 1)
        gy, gx = np.gradient(a)
        span = float(np.ptp(np.percentile(a, [1, 99]))) + 5
        blur.append(min(np.percentile(np.abs(gx), 99.5), np.percentile(np.abs(gy), 99.5)) / span < 0.085)
        dark.append(np.percentile(a, 97) < 95)
    return float(np.mean(dark or [0])), float(np.mean(blur or [0]))
