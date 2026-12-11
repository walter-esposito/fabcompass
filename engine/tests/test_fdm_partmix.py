"""Colore misto o sfumato per ogni pezzo dei generatori (fdm/partmix.py,
2026-12-11): riscrittura del 3MF, intestazione X-Color-Mix, solo stampanti
a piu' testine e slicing vero sulla U1 (OrcaSlicer 2.5)."""

import io
import json
import os
import re
import time
import zipfile
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.services.fdm import color_export, partmix, presets

ORCA = os.environ.get("ORCASLICER_PATH", "")

CUBE_V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]
CUBE_T = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
          (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]


def _two_colour_3mf() -> bytes:
    top = [(x, y, z + 10) for x, y, z in CUBE_V]
    return color_export.write_3mf([("Base", 0, CUBE_V, CUBE_T), ("Scritta", 1, top, CUBE_T)],
                                  {0: "#C62828", 1: "#F4F1EA"}, assembly_name="prova")


def _read(data: bytes):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        cfg = json.loads(z.read("Metadata/project_settings.config"))
        ms = z.read("Metadata/model_settings.config").decode()
    return cfg, [int(n) for n in re.findall(r'<part[^>]*>\s*<metadata key="name" value="[^"]*"/>\s*'
                                             r'<metadata key="matrix" value="[^"]*"/>\s*'
                                             r'<metadata key="extruder" value="(\d+)"/>', ms)]


def test_validate():
    ok = partmix.validate({"tools": ["#ff0000", "#00ff00"], "slots": [{"tool": 1}, {"mix": [1, 2], "ratio": 0.3}]}, 4)
    assert ok["tools"] == ["#FF0000", "#00FF00"] and partmix.used(ok)
    assert not partmix.used(partmix.validate({"tools": ["#ff0000"], "slots": [{"tool": 1}]}, 4))
    for bad in ({"tools": ["#ff0000"] * 5, "slots": [{"tool": 1}]},          # piu' testine della stampante
                {"tools": ["#ff0000", "#00ff00"], "slots": [{"mix": [1, 1]}]},
                {"tools": ["#ff0000", "#00ff00"], "slots": [{"tool": 3}]},
                {"tools": ["#ff0000", "#00ff00"], "slots": [{"mix": [1, 2], "ratio": 0.99}]},
                {"tools": ["rosso"], "slots": [{"tool": 1}]}):
        with pytest.raises(ValueError):
            partmix.validate(bad, 4)


def test_riscrive_slot_e_campi_misti():
    spec = partmix.validate({"tools": ["#C62828", "#FFFFFF", "#FDD835"],
                             "slots": [{"gradient": [1, 2], "range": [0.9, 0.1]}, {"mix": [2, 3], "ratio": 0.5}]}, 4)
    cfg, parts = _read(partmix.rewrite_3mf(_two_colour_3mf(), spec))
    assert parts == [4, 5]                                   # due slot virtuali dopo le 3 testine
    assert cfg["filament_colour"][:3] == ["#C62828", "#FFFFFF", "#FDD835"] and len(cfg["filament_colour"]) == 5
    assert cfg["filament_is_mixed"] == ["0", "0", "0", "1", "1"]
    assert cfg["filament_mixed_components"][3:] == ["1,2", "2,3"]
    assert cfg["filament_mixed_gradient"][3:] == ["1", "0"]
    # pezzi con lo stesso misto: uno slot solo; colore pieno: la sua testina
    spec = partmix.validate({"tools": ["#FFFFFF", "#000000"],
                             "slots": [{"tool": 2}, {"mix": [1, 2], "ratio": 0.5}]}, 4)
    cfg, parts = _read(partmix.rewrite_3mf(_two_colour_3mf(), spec))
    assert parts == [2, 3] and len(cfg["filament_colour"]) == 3


def test_colori_diversi_dal_lavoro_e_cambi_a_mano():
    spec = partmix.validate({"tools": ["#FFFFFF", "#000000"], "slots": [{"mix": [1, 2], "ratio": 0.5}]}, 4)
    with pytest.raises(ValueError, match="colori"):
        partmix.rewrite_3mf(_two_colour_3mf(), spec)
    swaps = color_export.write_3mf([("A", 0, CUBE_V, CUBE_T)], {0: "#FFFFFF", 1: "#000000"},
                                   assembly_name="a", layer_changes=[(5.0, 2)], manual_change=True)
    with pytest.raises(ValueError, match="cambi"):
        partmix.rewrite_3mf(swaps, spec)


def test_modello_a_un_colore():
    import struct
    stl = bytearray(b"\0" * 80 + struct.pack("<I", len(CUBE_T)))
    for t in CUBE_T:
        stl += struct.pack("<3f", 0, 0, 0)
        for i in t:
            stl += struct.pack("<3f", *CUBE_V[i])
        stl += b"\0\0"
    spec = partmix.validate({"tools": ["#FF0000", "#0000FF"], "slots": [{"gradient": [1, 2], "range": [1, 0]}]}, 4)
    cfg, _ = _read(partmix.from_mesh(bytes(stl), "cubo", spec))
    assert cfg["filament_is_mixed"] == ["0", "0", "1"]


def test_niente_misto_con_ams():
    """A1 mini (un ugello + AMS lite): ogni strato sarebbe un cambio con lo spurgo."""
    from app import main
    p = Path(main.DESIGNS_DIR) / "partmix_test.3mf"
    p.write_bytes(_two_colour_3mf())
    try:
        with pytest.raises(ValueError, match="più testine|OrcaSlicer"):
            main._apply_part_mix(json.dumps({"tools": ["#FFFFFF", "#000000"],
                                             "slots": [{"tool": 1}, {"mix": [1, 2], "ratio": 0.5}]}),
                                 p, main.MACHINES["bambu_lab_a1_mini"], None)
    finally:
        p.unlink(missing_ok=True)


def _slicer_25() -> bool:
    if not (ORCA and os.path.exists(ORCA)):
        return False
    exe = ORCA if os.path.isfile(ORCA) else str(Path(ORCA) / "orca-slicer.exe")
    return presets.packaged_profiles(exe)


@pytest.mark.skipif(not _slicer_25(), reason="serve OrcaSlicer 2.5+ (ORCASLICER_PATH)")
def test_e2e_generatore_con_nome_misto_u1():
    """Decorazione con il nome: la richiesta del generatore porta il misto
    nell'intestazione; nel G-code il nome alterna le testine 2 e 3."""
    from app import main

    mix = {"tools": ["#C62828", "#FFFFFF", "#FDD835"], "slots": [{"tool": 1}, {"mix": [2, 3], "ratio": 0.5}]}
    body = {"kind": "decorazione", "params": {"shape": "stella", "text": "ADA", "size": 50},
            "colors": ["#C62828", "#F4F1EA"], "machine_id": "snapmaker_u1"}
    with TestClient(main.app) as c:
        r = c.post("/api/fdm/retro/job", json=body, headers={"X-Color-Mix": json.dumps(mix)})
        assert r.status_code == 202, r.text
        jid = r.json()["id"]
        for _ in range(300):
            j = c.get(f"/api/fdm/jobs/{jid}").json()
            if j["status"] in ("ready", "error"):
                break
            time.sleep(1)
        assert j["status"] == "ready", j.get("error")
        g = c.get(f"/api/fdm/jobs/{jid}/gcode").text
        c.delete(f"/api/fdm/jobs/{jid}")
    assert re.search(r"^; filament_is_mixed = 0,0,0,1$", g, re.M)
    tools = Counter()
    for layer in g.split(";LAYER_CHANGE")[1:]:
        zm = re.search(r";Z:([\d.]+)", layer)
        if zm and float(zm.group(1)) > 3.1:                  # strati del nome
            tools.update(re.findall(r"^T(\d+)\s*$", layer, re.M))
    assert tools["1"] >= 2 and tools["2"] >= 2, tools
