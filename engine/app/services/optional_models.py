"""Modelli facoltativi grandi (2026-11-23): si scaricano SOLO se l'utente
li attiva, con la barra di avanzamento, si verificano con lo SHA-256 e si
possono togliere per liberare spazio. Girano sul PC (onnxruntime).

Oggi: "triposr" = TripoSR (Stability AI + Tripo, licenza MIT) diviso in
encoder (foto -> triplano, versione int8) e decoder (densità nei punti),
conversione ONNX pubblicata dal progetto Modelado (alegauss/modelado-models
su Hugging Face, ogni modello con la licenza di origine; SHA-256 nei file
*-meta.json del repository)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .fdm import cutout

_HF = "https://huggingface.co/alegauss/modelado-models/resolve/ccd238658dfac6c53c86b4e8cbd0ef3eebef013c/"

# id -> file: (nome locale, url, sha256, byte)
MODELS: Dict[str, Dict[str, Any]] = {
    "triposr": {
        "label": "Oggetto 3D da foto (TripoSR)",
        "license": "MIT",
        "files": [
            ("triposr-encoder-int8.onnx", _HF + "triposr-encoder-int8.onnx",
             "8a94284bc2c914323e17774a247e47de0dd5b3a6843d026c68b2765c68a67cbd", 433359857),
            ("triposr-decoder-fp32.onnx", _HF + "triposr-decoder-fp32.onnx",
             "1604a0dc1903eee485d5a388dd2b4bcac8fad484a96010a797d7c1f40583d985", 173374),
        ],
    },
}

_DL: Dict[str, Dict[str, Any]] = {}


def path(model: str, name: str) -> Path:
    return cutout.MODELS_DIR / name


def files(model: str) -> List[Tuple[str, str, str, int]]:
    if model not in MODELS:
        raise KeyError(model)
    return MODELS[model]["files"]


def ready(model: str) -> bool:
    return all(path(model, n).exists() and path(model, n).stat().st_size == size
               for n, _u, _s, size in files(model))


def state(model: str) -> Dict[str, Any]:
    total = sum(f[3] for f in files(model))
    d = _DL.get(model, {})
    return {"id": model, "ready": ready(model), "running": bool(d.get("running")),
            "done": int(d.get("done", 0)), "total": total, "mb": round(total / 1e6),
            "error": d.get("error"), "license": MODELS[model]["license"]}


def download(model: str) -> None:
    """Scarica i file mancanti (bloccante: da eseguire in un thread)."""
    import httpx
    d = _DL.setdefault(model, {})
    if d.get("running") or ready(model):
        return
    d.update(running=True, done=0, error=None)
    try:
        cutout.MODELS_DIR.mkdir(parents=True, exist_ok=True)
        for name, url, sha, size in files(model):
            p = path(model, name)
            if p.exists() and p.stat().st_size == size:
                d["done"] += size
                continue
            part = p.with_suffix(".part")
            h = hashlib.sha256()
            with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as r:
                r.raise_for_status()
                with part.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
                        h.update(chunk)
                        d["done"] += len(chunk)
            if h.hexdigest() != sha:
                part.unlink(missing_ok=True)
                raise RuntimeError(f"{name}: il file scaricato non è quello pubblicato (SHA-256 diverso)")
            part.replace(p)
    except Exception as exc:
        d["error"] = str(exc)
    finally:
        d["running"] = False


def remove(model: str) -> Dict[str, Any]:
    if _DL.get(model, {}).get("running"):
        raise RuntimeError("download in corso")
    for name, *_rest in files(model):
        for p in (path(model, name), path(model, name).with_suffix(".part")):
            p.unlink(missing_ok=True)
    cutout._SESSIONS.pop(model + ":enc", None)
    cutout._SESSIONS.pop(model + ":dec", None)
    return state(model)
