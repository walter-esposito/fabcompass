"""Le conferme «Sicuro?» dell'interfaccia (2026-12-28).

Nel programma installato window.confirm è sostituito da Tauri con una
funzione asincrona: «if (!window.confirm(...)) return» non fermava MAI il
comando (avvio di una stampa compreso). Si usa solo ask() con await.
"""

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"
FILES = [f for f in SRC.rglob("*.ts*") if f.name != "ask.ts"]


def test_niente_conferme_del_browser():
    bad = [f"{f.name}: {line.strip()[:80]}" for f in FILES for line in f.read_text(encoding="utf-8").splitlines()
           if re.search(r"(?<![\w.])(window\.)?confirm\(", line)]
    assert FILES and not bad, bad


def test_ask_sempre_atteso():
    bad = [f"{f.name}: {line.strip()[:80]}" for f in FILES for line in f.read_text(encoding="utf-8").splitlines()
           if re.search(r"(?<![\w.])ask\((?!\))", line) and "ask.ts" not in line
           and not re.search(r"(await|void) ask\(", line) and '/ask"' in f.read_text(encoding="utf-8")]
    assert not bad, bad
