"""COLMAP e OpenMVS scaricati: estrazione e caricamento."""

from __future__ import annotations

import os
import shutil
import sys
import zipfile
from pathlib import Path

from .. import optional_models as OM
from ..fdm import cutout

MODEL = "scan3d"


def folder() -> Path:
    return cutout.MODELS_DIR / "scan3d"


def unpack() -> Path:
    """Estrae i due pacchetti una volta sola; cartella pronta."""
    out = folder()
    done = out / "pronto-4.2.1-2.4.0"
    if done.exists():
        return out
    if not OM.ready(MODEL):
        raise RuntimeError("programmi non scaricati")
    tmp = out.with_name(f"scan3d.tmp{os.getpid()}")
    shutil.rmtree(tmp, ignore_errors=True)
    for (name, *_r), sub in zip(OM.files(MODEL), ("colmap", "openmvs")):
        with zipfile.ZipFile(OM.path(MODEL, name)) as z:
            # librerie per compilare e visualizzatore: non servono
            for i in z.infolist():
                if not i.filename.lower().endswith((".lib", ".a", ".h", "viewer.exe", "tests.exe")):
                    z.extract(i, tmp / sub)
    if os.name != "nt":
        for p in tmp.rglob("*"):
            if p.is_file() and p.suffix in ("", ".so"):
                p.chmod(0o755)
    (tmp / done.name).write_text("ok", encoding="utf-8")
    shutil.rmtree(out, ignore_errors=True)
    tmp.replace(out)
    return out


def colmap():
    """Il modulo pycolmap (solo nel processo della scansione)."""
    p = str(unpack() / "colmap")
    if p not in sys.path:
        sys.path.append(p)
    import pycolmap
    return pycolmap


def openmvs(name: str) -> Path:
    exe = name + (".exe" if os.name == "nt" else "")
    for p in (unpack() / "openmvs").rglob(exe):
        if p.is_file():
            return p
    raise RuntimeError(f"{exe} non trovato")
