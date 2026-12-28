"""Profili ufficiali di OrcaSlicer da mettere nel programma installato (2026-12-28).

Da OrcaSlicer 2.5 i profili delle stampanti sono impacchettati in un formato
binario (.opc) e FabCompass non puo' leggerli: chi installava OrcaSlicer dal
sito non riusciva a preparare nessuna stampa. Qui si prendono i JSON dal
repository ufficiale (AGPL-3.0, come FabCompass) e si raggruppano: un file per
produttore e tipo invece di migliaia, veloci da installare e da leggere.

    python scripts/orca_profiles_bundle.py [tag]

Scrive engine/orca_profiles/: VERSIONE, <Vendor>.json, <Vendor>/<tipo>.tutti.json.
Li legge services/fdm/presets.py quando OrcaSlicer ha solo i .opc.
"""

from __future__ import annotations

import json
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

TAG = "v2.5.4"
URL = "https://codeload.github.com/OrcaSlicer/OrcaSlicer/tar.gz/refs/tags/{tag}"
OUT = Path(__file__).resolve().parents[1] / "orca_profiles"
KINDS = ("machine", "process", "filament")


def build(tag: str) -> None:
    groups: dict = {}
    names: dict = {}
    # l'archivio si legge mentre arriva: sul disco non si scrive niente
    with urllib.request.urlopen(URL.format(tag=tag), timeout=60) as r, tarfile.open(fileobj=r, mode="r|gz") as tar:
        for m in tar:
            parts = m.name.split("/")[1:]                # OrcaSlicer-x.y.z/…
            if not m.isfile() or parts[:2] != ["resources", "profiles"] or not m.name.endswith(".json"):
                continue
            parts = parts[2:]
            try:
                d = json.loads(tar.extractfile(m).read().decode("utf-8-sig"))
            except ValueError:
                print("saltato (JSON non valido):", m.name)
                continue
            if not isinstance(d, dict):
                continue
            if len(parts) == 1:
                names[parts[0][:-5]] = {k: d[k] for k in ("name", "version") if k in d}
            elif parts[1] in KINDS and d.get("name"):
                groups.setdefault((parts[0], parts[1]), []).append(d)
    if len(groups) < 50:
        raise SystemExit(f"troppo pochi profili: {len(groups)} gruppi")
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    for v, d in names.items():
        (OUT / f"{v}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    for (v, kind), items in groups.items():
        (OUT / v).mkdir(exist_ok=True)
        (OUT / v / f"{kind}.tutti.json").write_text(
            json.dumps(items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (OUT / "VERSIONE").write_text(tag + "\n", encoding="utf-8")
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"{sum(map(len, groups.values()))} profili di {len(names)} produttori, "
          f"{len(groups)} file, {size / 1e6:.0f} MB ({tag})")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else TAG)
