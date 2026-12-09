"""Capelli dei modelli di vinish.dev (CC BY 4.0) per il pupazzetto a kit.

I modelli (https://vinish.dev/free-3d-models/hairstyles) sono 12
acconciature su una testa-manichino: qui si tiene solo la parte dei
capelli, nelle coordinate della testa del manichino (Y in alto, davanti
+Z, metri), con la riga di credito che ogni file porta dentro.

    cd engine
    .venv/Scripts/python.exe scripts/import_vinish_hair.py <cartella con i .glb>

Licenza: CC BY 4.0, «"<titolo>" by vinish.dev
(https://vinish.dev/free-3d-models/), CC BY 4.0»; FabCompass li modifica
(solo capelli, adattati alla testa del pupazzetto e resi solidi).
"""

import json
import struct
import sys
from pathlib import Path

import numpy as np
import trimesh

OUT = Path(__file__).resolve().parents[1] / "app" / "services" / "fdm" / "hair"
NAMES = ("bob-cut", "buzz-cut", "curly-afro", "double-braids", "long-straight", "mohawk", "ponytail",
         "short-crop", "side-part", "spiky", "top-bun", "wavy-shoulder")


def main(src: Path):
    OUT.mkdir(parents=True, exist_ok=True)
    credits = {}
    for n in NAMES:
        f = src / f"{n}.glb"
        b = f.read_bytes()
        ln = struct.unpack("<I", b[12:16])[0]
        js = json.loads(b[20:20 + ln])
        credits[n] = js["asset"]["copyright"]
        mats = [m.get("name", "") for m in js["materials"]]
        sc = trimesh.load(str(f))
        hair = None
        for name, g in sc.geometry.items():
            mat = getattr(getattr(g.visual, "material", None), "name", "") or ""
            if mat.startswith("Hair"):
                hair = g if hair is None else trimesh.util.concatenate([hair, g])
        if hair is None:                      # come in tutti i file: 3a parte = capelli
            hair = list(sc.geometry.values())[mats.index(next(m for m in mats if m.startswith("Hair")))]
        np.savez_compressed(OUT / f"{n}.npz", v=np.asarray(hair.vertices, np.float32),
                            f=np.asarray(hair.faces, np.int32))
        print(n, len(hair.faces), credits[n])
    (OUT / "CREDITS.json").write_text(json.dumps(credits, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
