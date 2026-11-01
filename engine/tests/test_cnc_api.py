"""API CNC/laser guidate (2026-11-01).

Regressione: il frontend manda machine_id/operations come CAMPI DEL FORM
multipart, ma l'engine li leggeva solo dalla query -> veniva sempre
generato G-code per la macchina di default (Makera, dialetto
Smoothieware) con il solo contorno, qualunque cosa si scegliesse.
"""

import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    with TestClient(main_mod.app) as c:
        yield c


@pytest.fixture()
def plate(tmp_path):
    import ezdxf

    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True)
    msp.add_circle((30, 20), 5)
    p = tmp_path / "piastra.dxf"
    doc.saveas(str(p))
    return p.read_bytes()


def test_cnc_form_fields_rispettati(client, plate):
    r = client.post(
        "/api/cnc/jobs",
        files={"file": ("piastra.dxf", plate)},
        data={"machine_id": "genmitsu_3018_rex", "operations": "profile,drill"},
    )
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["machine_id"] == "genmitsu_3018_rex"
    assert [o["type"] for o in job["operations"]] == ["profile", "drill"]
    gcode = client.get(f"/api/cnc/jobs/{job['id']}/gcode").text
    assert "G94" in gcode and "M2" in gcode      # dialetto Grbl
    assert "Makera" not in gcode and "M30" not in gcode


def test_cnc_query_ancora_supportata(client, plate):
    r = client.post(
        "/api/cnc/jobs?machine_id=genmitsu_3018_rex&operations=profile",
        files={"file": ("piastra.dxf", plate)},
    )
    assert r.status_code == 201
    assert r.json()["machine_id"] == "genmitsu_3018_rex"


def test_cnc_plan_guidato(client, plate):
    plan = {
        "operations": [
            {"type": "profile", "tool_id": "tool_endmill_3", "depth": 3.2,
             "stepdown": 1.0, "feed": 800},
        ],
        "material_id": "mat_mdf_3",
        "origin": "bottom_left",
    }
    r = client.post(
        "/api/cnc/jobs",
        files={"file": ("piastra.dxf", plate)},
        data={"machine_id": "genmitsu_3018_rex", "plan": json.dumps(plan)},
    )
    assert r.status_code == 201, r.text
    job = r.json()
    op = job["operations"][0]
    assert (op["depth"], op["stepdown"], op["feed"]) == (3.2, 1.0, 800.0)
    preview = job["preview"]
    assert preview["bounds"]["min_x"] == 1.0 and preview["bounds"]["min_y"] == 1.0
    assert preview["design_size"] == {"width": 60.0, "height": 40.0}
    assert preview["warnings"] == []
    gcode = client.get(f"/api/cnc/jobs/{job['id']}/gcode").text
    assert gcode.count("G1 Z-3.2 F300") == 2       # ultima passata, 2 contorni
    assert "F800" in gcode


@pytest.mark.parametrize(
    "plan, detail",
    [
        ("non json", "JSON"),
        (json.dumps({"operations": []}), "lista non vuota"),
        (json.dumps({"operations": [{"type": "boh"}]}), "operazione sconosciuta"),
        (json.dumps({"operations": [{"type": "profile", "tool_id": "x"}]}), "utensile sconosciuto"),
        (json.dumps({"operations": [{"type": "profile"}], "material_id": "x"}), "materiale sconosciuto"),
        (json.dumps({"operations": [{"type": "profile"}], "origin": "x"}), "origin"),
    ],
)
def test_cnc_plan_non_valido_422(client, plate, plan, detail):
    r = client.post(
        "/api/cnc/jobs",
        files={"file": ("piastra.dxf", plate)},
        data={"machine_id": "genmitsu_3018_rex", "plan": plan},
    )
    assert r.status_code == 422
    assert detail in r.json()["detail"]


def test_laser_form_fields_e_plan(client, plate):
    r = client.post(
        "/api/laser/jobs",
        files={"file": ("piastra.dxf", plate)},
        data={"machine_id": "makera_z1pro_laser", "operations": "profile"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["machine_id"] == "makera_z1pro_laser"
    assert [o["type"] for o in r.json()["operations"]] == ["profile"]

    plan = {"operations": [{"type": "engrave_2d", "power": 40, "feed": 900}],
            "material_id": "mat_pvc_3", "origin": "bottom_left"}
    r = client.post(
        "/api/laser/jobs",
        files={"file": ("piastra.dxf", plate)},
        data={"machine_id": "mecpow_x5pro", "plan": json.dumps(plan)},
    )
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["operations"][0]["power"] == 40.0
    assert any("NON sicuro" in w for w in job["preview"]["warnings"])   # PVC


def test_materiali_per_processo_e_passata_massima(client, plate):
    # FR4 al laser: rifiutato con spiegazione (fumi tossici)
    plan = {"operations": [{"type": "profile"}], "material_id": "mat_fr4_16"}
    r = client.post("/api/laser/jobs", files={"file": ("p.dxf", plate)},
                    data={"machine_id": "mecpow_x5pro", "plan": json.dumps(plan)})
    assert r.status_code == 422 and "non si lavora con il laser" in r.json()["detail"]
    # cartone alla CNC: rifiutato
    plan = {"operations": [{"type": "profile"}], "material_id": "mat_cardboard_3"}
    r = client.post("/api/cnc/jobs", files={"file": ("p.dxf", plate)},
                    data={"machine_id": "makera_z1pro", "plan": json.dumps(plan)})
    assert r.status_code == 422 and "non si lavora con la CNC" in r.json()["detail"]

    # alluminio: passata da 1 mm -> avviso; da 0,2 mm -> nessun avviso
    def alu(stepdown):
        plan = {"operations": [{"type": "profile", "tool_id": "tool_endmill_3", "depth": 2.2,
                                "stepdown": stepdown, "feed": 500}],
                "material_id": "mat_aluminium_2", "origin": "bottom_left"}
        r = client.post("/api/cnc/jobs", files={"file": ("p.dxf", plate)},
                        data={"machine_id": "makera_z1pro", "plan": json.dumps(plan)})
        assert r.status_code == 201, r.text
        return r.json()["preview"]["warnings"]

    assert any("massimo consigliato" in w for w in alu(1.0))
    assert alu(0.2) == []
