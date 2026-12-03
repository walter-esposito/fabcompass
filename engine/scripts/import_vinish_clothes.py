"""Vestiti e scarpe dei modelli di vinish.dev (CC BY 4.0) per il pupazzetto.

    https://vinish.dev/free-3d-models/shirts-and-tops
    https://vinish.dev/free-3d-models/pants-shorts-and-skirts
    https://vinish.dev/free-3d-models/dresses
    https://vinish.dev/free-3d-models/suits-and-uniforms
    https://vinish.dev/free-3d-models/shoes

I file: https://models.vinish.dev/<cartella>/<nome>.glb.

    cd engine
    .venv/Scripts/python.exe scripts/import_vinish_clothes.py <cartella con le sottocartelle cl_*>

Di ogni capo si tiene solo una nuvola di punti della superficie ESTERNA (i
materiali "..._In" sono la fodera interna), in metri, Y in alto, davanti +Z:
basta per montarlo sul pupazzetto (che lo rende solido) e pesa poco.
Licenza: CC BY 4.0, credito di ogni file in clothes/CREDITS.json; OrcaForge
li modifica (adattati al corpo del pupazzetto, maniche tolte, resi solidi).
"""

import json
import struct
import sys
from pathlib import Path

import numpy as np
import trimesh

OUT = Path(__file__).resolve().parents[1] / "app" / "services" / "fdm" / "clothes"
# tipo di capo per cartella; abiti troppo larghi o con lo strascico esclusi
KIND = {"cl_shoes": "shoes", "cl_pants-shorts-and-skirts": "bottom", "cl_shirts-and-tops": "top",
        "cl_dresses": "dress", "cl_suits-and-uniforms": "suit"}
SKIP = {"mermaid-gown", "red-evening-gown", "tulle-ball-gown", "wedding-gown", "boho-maxi-dress",
        "chef-uniform", "pilot-uniform", "school-uniform"}
N_PTS = 60000


def _credit(f: Path) -> str:
    b = f.read_bytes()
    ln = struct.unpack("<I", b[12:16])[0]
    return json.loads(b[20:20 + ln])["asset"]["copyright"]


def main(src: Path):
    OUT.mkdir(parents=True, exist_ok=True)
    credits, index = {}, {}
    for sub, kind in KIND.items():
        for f in sorted((src / sub).glob("*.glb")):
            n = f.stem
            if n in SKIP:
                continue
            sc = trimesh.load(str(f))
            parts = [g for g in sc.dump()
                     if not (getattr(getattr(g.visual, "material", None), "name", "") or "").endswith("_In")]
            m = trimesh.util.concatenate(parts)
            pts, _ = trimesh.sample.sample_surface(m, N_PTS, seed=1)
            np.savez_compressed(OUT / f"{n}.npz", p=pts.astype(np.float16))
            credits[n] = _credit(f)
            wx = float(np.abs(pts[:, 0]).max())
            # altezza delle spalle: il punto più alto in cui il BUSTO (senza le
            # maniche, che nei modelli scendono inclinate) è largo quasi quanto
            # il massimo
            sh = float(pts[:, 1].max()) - 0.06
            if kind in ("top", "suit", "dress"):
                torso = np.abs(pts[:, 0]) < 0.24
                y0 = pts[:, 1].max() * (0.6 if kind == "dress" else 0.0)   # vestiti: la gonna è più larga
                ys = np.linspace(max(pts[:, 1].min(), y0), pts[:, 1].max(), 60)
                wid = np.array([np.abs(pts[torso & (np.abs(pts[:, 1] - y) < 0.01), 0]).max(initial=0) for y in ys])
                full = ys[wid >= 0.85 * wid.max()]
                if len(full):
                    sh = float(full.max())
            index[n] = {"kind": kind, "top": float(pts[:, 1].max()), "wx": wx, "sh": sh}
            print(kind, n, credits[n])
    (OUT / "CREDITS.json").write_text(json.dumps(credits, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "INDEX.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
