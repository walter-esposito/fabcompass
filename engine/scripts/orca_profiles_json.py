"""Aggiunge i profili JSON a un'installazione di OrcaSlicer 2.5+.

Da OrcaSlicer 2.5 i profili di sistema sono impacchettati in
resources/profiles/<Vendor>.opc (formato binario, PR 14217) e i file JSON
non ci sono piu'. FabCompass legge i JSON per appiattire i preset
(services/fdm/presets.py) e per il catalogo stampanti: questo script li
prende dal repository ufficiale di OrcaSlicer, allo STESSO tag della
versione installata, e li copia accanto ai .opc senza sovrascrivere nulla
(OrcaSlicer continua a usare i .opc; i JSON li legge solo se la cache non
e' valida).

Uso (serve git):
    python scripts/orca_profiles_json.py <cartella OrcaSlicer> <tag>
    es. python scripts/orca_profiles_json.py "%LOCALAPPDATA%/orcaforge-tools/OrcaSlicer-2.5.1" v2.5.1
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = "https://github.com/OrcaSlicer/OrcaSlicer.git"


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    dest = Path(sys.argv[1]).expanduser() / "resources" / "profiles"
    tag = sys.argv[2]
    if not dest.is_dir():
        print(f"cartella dei profili non trovata: {dest}")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "orca"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", tag, "--filter=blob:none",
                        "--sparse", REPO, str(src)], check=True)
        subprocess.run(["git", "-C", str(src), "sparse-checkout", "set", "resources/profiles"], check=True)
        root = src / "resources" / "profiles"
        added = 0
        for f in root.rglob("*"):
            if f.is_file():
                t = dest / f.relative_to(root)
                if not t.exists():
                    t.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, t)
                    added += 1
    print(f"profili JSON aggiunti: {added} file in {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
