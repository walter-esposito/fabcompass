"""Colori misti / sfumature (OrcaSlicer 2.5, services/fdm/mixcolor.py) e
adattamento alla CLI 2.5 (profili .opc, slicer._adapt_for_cli_25)."""

import io
import json
import os
import re
import struct
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.services.fdm import mixcolor, presets, slicer

ORCA = os.environ.get("ORCASLICER_PATH", "")


def _cube_stl(size=20.0) -> bytes:
    s = size
    v = [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0), (0, 0, s), (s, 0, s), (s, s, s), (0, s, s)]
    t = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
         (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    out = bytearray(b"\0" * 80 + struct.pack("<I", len(t)))
    for a, b, c in t:
        out += struct.pack("<3f", 0, 0, 0)
        for i in (a, b, c):
            out += struct.pack("<3f", *v[i])
        out += b"\0\0"
    return bytes(out)


SPEC = {"colors": ["#ff0000", "#0000FF", "#FFFFFF"], "components": [1, 2]}


def test_validazione():
    s = mixcolor.validate(SPEC)
    assert s["colors"] == ["#FF0000", "#0000FF", "#FFFFFF"]
    assert s["ratios"] == [0.5, 0.5] and s["sublayer"] is True and s["gradient"] is False
    bad = [
        {**SPEC, "colors": ["#FF0000"]},
        {**SPEC, "colors": ["rosso", "#0000FF"]},
        {**SPEC, "components": [1, 1]},
        {**SPEC, "components": [1, 4]},
        {**SPEC, "ratios": [0.9, 0.3]},
        {**SPEC, "ratios": [0.99, 0.01]},
        {**SPEC, "components": [1, 2, 3], "gradient": True},
        {**SPEC, "gradient": True, "range": [0.5, 0.52]},
    ]
    for b in bad:
        with pytest.raises(ValueError):
            mixcolor.validate(b)


def test_colore_misto_e_sfumatura():
    assert mixcolor.mix_hex(["#FF0000", "#0000FF"], [0.5, 0.5]) == "#BC00BC"
    assert mixcolor.mix_hex(["#000000", "#FFFFFF"], [1.0, 0.0]) == "#000000"
    p = mixcolor.preview_colors({**SPEC, "gradient": True, "range": [0.9, 0.1]})
    assert set(p) == {"bottom", "middle", "top"} and p["bottom"] != p["top"]
    assert mixcolor.preview_colors(SPEC) == {"mixed": "#BC00BC"}


def test_3mf_con_slot_misto():
    data, pset = mixcolor.build_3mf(_cube_stl(), "cubo", {**SPEC, "gradient": True, "range": [0.9, 0.1]})
    assert pset == {"enable_mixed_color_sublayer": "1"}
    z = zipfile.ZipFile(io.BytesIO(data))
    cfg = json.loads(z.read("Metadata/project_settings.config"))
    assert cfg["filament_colour"][:3] == ["#FF0000", "#0000FF", "#FFFFFF"] and len(cfg["filament_colour"]) == 4
    assert cfg["filament_is_mixed"] == ["0", "0", "0", "1"]
    assert cfg["filament_mixed_components"][3] == "1,2"
    assert cfg["filament_mixed_gradient"][3] == "1"
    assert cfg["filament_mixed_gradient_range"][3] == "0.90,0.10"
    assert all(len(v) == 4 for k, v in cfg.items() if k.startswith("filament_mixed") or k == "filament_is_mixed")
    # il pezzo sta sullo slot misto (4, 1-based); il progetto chiede 4 filamenti
    ms = z.read("Metadata/model_settings.config").decode()
    assert 'key="extruder" value="4"' in ms
    tmp = Path(os.environ.get("TEMP", ".")) / "mix_test.3mf"
    tmp.write_bytes(data)
    try:
        assert len(slicer.project_filaments(tmp)) == 4
    finally:
        tmp.unlink()


def test_adattamento_cli_25(tmp_path):
    exe = tmp_path / "orca-slicer.exe"
    exe.write_text("")
    prof = tmp_path / "resources" / "profiles"
    prof.mkdir(parents=True)
    assert not presets.packaged_profiles(str(exe))
    (prof / "BBL.opc").write_bytes(b"ZCRO")
    assert presets.packaged_profiles(str(exe))
    m = {"name": "U1", "inherits": "U1", "printer_extruder_id": ["1", "1"], "nozzle_diameter": ["0.4"]}
    slicer._adapt_for_cli_25(m)
    assert m == {"name": "U1", "nozzle_diameter": ["0.4"]}


def test_api_mixing(monkeypatch):
    from app import main

    c = TestClient(main.app)
    assert c.get("/api/fdm/mixing?machine_id=nessuna").status_code == 404
    assert c.get("/api/fdm/mixing?machine_id=makera_z1pro").status_code == 404
    r = c.post("/api/fdm/mixing/preview", json={"mix": SPEC})
    assert r.status_code == 200 and r.json() == {"mixed": "#BC00BC"}
    assert c.post("/api/fdm/mixing/preview", json={"mix": {"colors": []}}).status_code == 422

    # stampante senza colori misti -> 422 col motivo, niente job
    monkeypatch.setattr(main, "_mixing_info", lambda m: {"available": False, "tools": 1, "detail": "Serve OrcaSlicer 2.5"})
    r = c.post("/api/fdm/jobs", files={"file": ("c.stl", _cube_stl())},
               data={"machine_id": "snapmaker_u1", "mix": json.dumps(SPEC)})
    assert r.status_code == 422 and "2.5" in r.json()["detail"]
    monkeypatch.setattr(main, "_mixing_info", lambda m: {"available": True, "tools": 4, "detail": None})
    r = c.post("/api/fdm/jobs", files={"file": ("c.3mf", b"PK")},
               data={"machine_id": "snapmaker_u1", "mix": json.dumps(SPEC)})
    assert r.status_code == 422
    r = c.post("/api/fdm/jobs", files={"file": ("c.stl", _cube_stl())},
               data={"machine_id": "snapmaker_u1", "mix": json.dumps({**SPEC, "components": [1, 1]})})
    assert r.status_code == 422


def _slicer_25() -> bool:
    if not (ORCA and os.path.exists(ORCA)):
        return False
    exe = ORCA if os.path.isfile(ORCA) else str(Path(ORCA) / "orca-slicer.exe")
    return presets.packaged_profiles(exe)


@pytest.mark.skipif(not _slicer_25(), reason="serve OrcaSlicer 2.5+ (ORCASLICER_PATH)")
def test_e2e_sfumatura_u1():
    """Slicing reale: cubo 20 mm, sfumatura rosso 90% -> 10% sulla U1."""
    from app import main

    mix = {"colors": ["#FF0000", "#0000FF"], "components": [1, 2], "gradient": True, "range": [0.9, 0.1]}
    with TestClient(main.app) as c:  # il lifespan fa girare lo slicing in background
        r = c.post("/api/fdm/jobs", files={"file": ("cubo.stl", _cube_stl())},
                   data={"machine_id": "snapmaker_u1", "mix": json.dumps(mix)})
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
    tool, z, typ, zt = 0, 0.0, "", {}
    for line in g.splitlines():
        if re.match(r"^T\d", line):
            tool = int(line[1])
        m = re.match(r"^G1 Z([\d.]+)", line)
        if m:
            z = float(m.group(1))
        if line.startswith(";TYPE:"):
            typ = line[6:]
        if line.startswith("G1") and " E" in line and "X" in line and typ in ("Outer wall", "Inner wall"):
            zt[round(z, 3)] = tool
    share = {"basso": [0.0, 0.0], "alto": [0.0, 0.0]}
    prev = 0.0
    for zz in sorted(zt):
        band = "basso" if zz < 5 else "alto" if zz > 15 else None
        if band:
            share[band][zt[zz]] += zz - prev
        prev = zz
    rosso_basso = share["basso"][0] / sum(share["basso"])
    rosso_alto = share["alto"][0] / sum(share["alto"])
    assert rosso_basso > 0.75 and rosso_alto < 0.25, (rosso_basso, rosso_alto)
