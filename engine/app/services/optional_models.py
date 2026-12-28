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

# Immagini da testo e "foto rimessa di fronte" (2026-11-24): FLUX.2 [klein] 4B
# (Black Forest Labs, Apache 2.0) quantizzato Q4_0 + Qwen3-4B Q4_K_M per il
# testo (Apache 2.0) + VAE FLUX.2, eseguiti da stable-diffusion.cpp (MIT,
# build Vulkan: usa da solo la scheda video NVIDIA/AMD/Intel, se no il
# processore). Versioni fissate (commit HF e release GitHub) e SHA-256.
_SD = "https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1127-79dc7ca/"
_SD_BIN = {
    "win32": ("sdcpp-79dc7ca-win-vulkan-x64.zip", _SD + "sd-master-79dc7ca-bin-win-vulkan-x64.zip",
              "cc504eabda2001367ab21d752b27da60a884e7c5c61f84d79e006b5ea4e5dc9f", 30956796),
    "linux": ("sdcpp-79dc7ca-linux-vulkan-x64.zip",
              _SD + "sd-master-79dc7ca-bin-Linux-Ubuntu-26.04-x86_64-vulkan.zip",
              "b00638b1ce9b5ec6e96169260a4cb40d67ac1d9284c95e71200b0cea9b2dcb86", 43890285),
    "darwin": ("sdcpp-79dc7ca-macos-arm64.zip", _SD + "sd-master-79dc7ca-bin-Darwin-macOS-26.7.2-arm64.zip",
               "3813e319158289a23e512992cf2a8429664c9af808305d2d9e5cdd150f803447", 39649910),
}


def _sd_bin():
    import sys
    plat = "win32" if sys.platform.startswith("win") else ("darwin" if sys.platform == "darwin" else "linux")
    return _SD_BIN[plat]


MODELS["imagegen"] = {
    "label": "Immagini da testo e foto di fronte (FLUX.2 klein)",
    "license": "Apache 2.0",
    "files": [
        _sd_bin(),
        ("flux2-klein-4b-Q4_0.gguf",
         "https://huggingface.co/leejet/FLUX.2-klein-4B-GGUF/resolve/"
         "3b1f5a9dc3abb32238b053aeb3d823c30afdacbd/flux-2-klein-4b-Q4_0.gguf",
         "d1023499ef3f2f82ff7c50e6778495195c1b6cc34835741778868428111f9ff4", 2460378560),
        ("qwen3-4b-Q4_K_M.gguf",
         "https://huggingface.co/unsloth/Qwen3-4B-GGUF/resolve/"
         "22c9fc8a8c7700b76a1789366280a6a5a1ad1120/Qwen3-4B-Q4_K_M.gguf",
         "f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a", 2497281312),
        ("flux2-vae.safetensors",
         "https://huggingface.co/black-forest-labs/FLUX.2-klein-4B/resolve/"
         "e7b7dc27f91deacad38e78976d1f2b499d76a294/vae/diffusion_pytorch_model.safetensors",
         "ca70d2202afe6415bdbcb8793ba8cd99fd159cfe6192381504d6c4d3036e0f04", 168120878),
    ],
    # cartelle create dopo il download (programma estratto): si tolgono insieme
    "dirs": ["sdcpp-79dc7ca"],
}

# «Copia un oggetto» (2026-12-26): COLMAP (BSD-3-Clause; il pacchetto Python
# ufficiale pycolmap, cp312 come il nostro motore) per le posizioni della camera
# e OpenMVS (AGPL-3.0, come FabCompass) per la superficie. Solo processore.
# SHA-256 pubblicati da PyPI e da GitHub.
_PYPI = "https://files.pythonhosted.org/packages/"
_MVS = "https://github.com/cdcseacave/openMVS/releases/download/v2.4.0/"
_SCAN = {
    "win32": [
        ("pycolmap-4.2.1-win.zip",
         _PYPI + "80/ab/bc60b841c8be56354bfad1b4c7b1f9b15ba92e4f2285f394b3a5dbaa27c7/pycolmap-4.2.1-cp312-cp312-win_amd64.whl",
         "b6a562b33bcbf0757c7b28c33b9166e095fa5451f9a4b38236018cf8a8d49380", 23973043),
        ("openmvs-2.4.0-win.zip", _MVS + "OpenMVS_Windows_x64.zip",
         "0c31660c15c9ebc4c106873cf67564d9570d404aef7a6403451da1b6178b2167", 22363227),
    ],
    "linux": [
        ("pycolmap-4.2.1-linux.zip",
         _PYPI + "a5/9a/a76e54e33730eceecb5da7eca38ad939cd6c69633339b3a53cf7299f7ea9/pycolmap-4.2.1-cp312-cp312-manylinux_2_28_x86_64.whl",
         "711cef7bd0d30326a5d75967043371c98667f24db305b8cd5cd19339d02a7073", 38191187),
        ("openmvs-2.4.0-linux.zip", _MVS + "OpenMVS_Ubuntu_x64.zip",
         "7104ae1ddd6ca38fbca9e0e4a70b20af59e21e0b497eb7181c864fbf38ca8d00", 165398013),
    ],
    "darwin": [
        ("pycolmap-4.2.1-mac.zip",
         _PYPI + "5a/1c/a3a80bb2a2b705b2e94074498fcd8a9de031f16a14fedaeb9a3628e7abb0/pycolmap-4.2.1-cp312-cp312-macosx_14_0_arm64.whl",
         "1cacb57103909bb0adec666b06122add8ea8024682d83fc5903145e01297f243", 20785309),
        ("openmvs-2.4.0-mac.zip", _MVS + "OpenMVS_macOS_arm64.zip",
         "3d4c616c97031b1ab6e2eecb0ddd5614fb99513c0782a32c9350602faf38799b", 68347008),
    ],
}


def _scan_files():
    import sys
    return _SCAN["win32" if sys.platform.startswith("win") else ("darwin" if sys.platform == "darwin" else "linux")]


MODELS["scan3d"] = {
    "label": "Copia un oggetto dal video (COLMAP + OpenMVS)",
    "license": "BSD-3-Clause + AGPL-3.0",
    "files": _scan_files(),
    "dirs": ["scan3d"],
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


def blocked(model: str) -> "str | None":
    """Perché su questo sistema non può funzionare (prima di scaricare)."""
    import platform
    import sys
    if sys.platform == "darwin" and model in ("scan3d", "imagegen") and platform.machine() != "arm64":
        return "Su questo Mac non può funzionare: serve un Mac con chip Apple (M1 o successivo)."
    if model == "scan3d" and sys.platform.startswith("linux"):
        name, ver = platform.libc_ver()
        nums = [int(x) for x in ver.split(".")[:2] if x.isdigit()]
        if name == "glibc" and nums < [2, 38]:       # OpenMVS 2.4.0 è compilato su Ubuntu 24.04
            return "Su questo Linux non può funzionare: serve Ubuntu 24.04 o più recente."
    return None


def state(model: str) -> Dict[str, Any]:
    total = sum(f[3] for f in files(model))
    d = _DL.get(model, {})
    return {"id": model, "ready": ready(model), "running": bool(d.get("running")),
            "done": int(d.get("done", 0)), "total": total, "mb": round(total / 1e6),
            "error": d.get("error"), "blocked": blocked(model), "license": MODELS[model]["license"]}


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
    import shutil
    for d in MODELS[model].get("dirs", []):
        shutil.rmtree(cutout.MODELS_DIR / d, ignore_errors=True)
    cutout._SESSIONS.pop(model + ":enc", None)
    cutout._SESSIONS.pop(model + ":dec", None)
    return state(model)
