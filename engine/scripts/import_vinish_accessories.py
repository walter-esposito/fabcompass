"""Occhiali e cappelli dei modelli di vinish.dev (CC BY 4.0) per il pupazzetto.

    https://vinish.dev/free-3d-models/glasses-and-sunglasses
    https://vinish.dev/free-3d-models/hats-and-caps

I file si scaricano da https://vinish-models.pages.dev/<cartella>/<nome>.glb
(<cartella> = glasses-and-sunglasses o hats).

    cd engine
    .venv/Scripts/python.exe scripts/import_vinish_accessories.py <cartella occhiali> <cartella cappelli>

- occhiali: solo la parte davanti (montatura, ponte; lenti a parte, solo se
  colorate), in metri, larghezza reale; le stanghette le fa il pupazzetto;
- cappelli: tutto il cappello, nelle coordinate della testa del manichino
  (come i capelli), vertici in float16 per stare leggeri.
Licenza: CC BY 4.0, credito di ogni file in CREDITS.json; FabCompass li
modifica (adattati alla testa del pupazzetto, ingrossati e resi solidi).
"""

import json
import struct
import sys
from pathlib import Path

import numpy as np
import trimesh

BASE = Path(__file__).resolve().parents[1] / "app" / "services" / "fdm"


def _credit(f: Path) -> str:
    b = f.read_bytes()
    ln = struct.unpack("<I", b[12:16])[0]
    return json.loads(b[20:20 + ln])["asset"]["copyright"]


def _mat(g) -> str:
    return getattr(getattr(g.visual, "material", None), "name", "") or ""


def glasses(src: Path):
    out = BASE / "glasses"
    out.mkdir(parents=True, exist_ok=True)
    credits = {}
    for f in sorted(src.glob("*.glb")):
        n = f.stem
        credits[n] = _credit(f)
        sc = trimesh.load(str(f))
        frame, lens = [], []
        for g in sc.dump() if hasattr(sc, "dump") else sc.geometry.values():
            mat = _mat(g)
            if g.bounds[0][2] < -0.03:            # stanghette (vanno indietro): le fa il pupazzetto
                continue
            if mat.startswith("Pad"):
                continue
            if mat.startswith("Lens"):
                if "Clear" not in mat:
                    lens.append(g)
                continue
            frame.append(g)
        fr = trimesh.util.concatenate(frame)
        ln = trimesh.util.concatenate(lens) if lens else None
        np.savez_compressed(out / f"{n}.npz", v=fr.vertices.astype(np.float32), f=fr.faces.astype(np.int32),
                            lv=(ln.vertices if ln is not None else np.zeros((0, 3))).astype(np.float32),
                            lf=(ln.faces if ln is not None else np.zeros((0, 3))).astype(np.int32))
        print(n, len(fr.faces), "lenti" if ln is not None else "", credits[n])
    (out / "CREDITS.json").write_text(json.dumps(credits, ensure_ascii=False, indent=2), encoding="utf-8")


def hats(src: Path):
    out = BASE / "hats"
    out.mkdir(parents=True, exist_ok=True)
    credits = {}
    for f in sorted(src.glob("*.glb")):
        n = f.stem
        credits[n] = _credit(f)
        sc = trimesh.load(str(f))
        parts = [g for g in (sc.dump() if hasattr(sc, "dump") else sc.geometry.values())
                 if not any(w in _mat(g) for w in ("Lining", "_In"))]      # dentro non si vede
        m = trimesh.util.concatenate(parts)
        np.savez_compressed(out / f"{n}.npz", v=m.vertices.astype(np.float16), f=m.faces.astype(np.int32))
        print(n, len(m.faces), credits[n])
    (out / "CREDITS.json").write_text(json.dumps(credits, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    glasses(Path(sys.argv[1]))
    hats(Path(sys.argv[2]))
