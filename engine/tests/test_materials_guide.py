"""Coerenza tra la guida Materiali del frontend e i materiali dell'engine:
ogni pulsante "Usalo nella CNC/nel laser" deve puntare a un materiale
esistente e lavorabile con quel processo."""

import re
from pathlib import Path

from app import main as main_mod

GUIDE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "features" / "materials" / "materials.ts"


def test_guida_punta_a_materiali_esistenti_e_compatibili():
    text = GUIDE.read_text(encoding="utf-8")
    refs = re.findall(r'engine:\s*\{([^}]*)\}', text)
    assert refs, "nessun collegamento trovato nella guida"
    pairs = [(p, mid) for block in refs for p, mid in re.findall(r'(cnc|laser):\s*"([^"]+)"', block)]
    assert len(pairs) >= 10
    for process, mid in pairs:
        assert mid in main_mod.MATERIALS, mid
        procs = main_mod.MATERIALS[mid].processes
        assert not procs or process in procs, (mid, process)


def test_materiali_engine_campi():
    m = main_mod.MATERIALS
    assert m["mat_aluminium_2"].max_stepdown == 0.2 and m["mat_aluminium_2"].processes == ["cnc"]
    assert m["mat_fr4_16"].processes == ["cnc"]          # mai al laser
    assert m["mat_cardboard_3"].processes == ["laser"]
    assert m["mat_pvc_3"].safe is False
