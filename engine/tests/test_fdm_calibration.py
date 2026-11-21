"""Calibrazioni guidate FDM (services/fdm/calibration.py)."""

import pytest
import trimesh
from fastapi.testclient import TestClient

from app import main
from app.services.fdm import calibration as c


def test_spec_ranges():
    t = c.spec("temperatura", "PLA")
    assert t["values"][0] == 230 and t["values"][-1] == 190 and len(t["values"]) == 9
    assert c.spec("temperatura", "PETG")["values"][0] == 260
    assert c.spec("flusso")["values"] == [0.90, 0.95, 1.00, 1.05, 1.10]
    assert c.spec("pa")["end"] == 0.1 and c.spec("pa", bowden=True)["end"] == 1.0
    assert c.spec("retrazione")["values"][0] == 0.2
    with pytest.raises(c.CalibrationError):
        c.spec("boh")


@pytest.mark.parametrize("test", c.TESTS)
def test_models_sit_on_bed(test):
    m = c.build_model(c.spec(test))
    assert abs(m.bounds[0][2]) < 1e-6
    # STL valida, rileggibile
    again = trimesh.load(trimesh.util.wrap_as_stream(c.model_stl(c.spec(test))), file_type="stl")
    assert len(again.faces) > 0


GCODE = """; HEADER
M83
G1 E5 F300 ; spurgo
;LAYER_CHANGE
;Z:0.2
;TYPE:Outer wall
G1 X10 Y10 E0.5
G1 E-0.8 F2400
G1 X20 Y10
G1 E0.8
;LAYER_CHANGE
;Z:9.4
G1 X10 Y20 E0.5
G1 E-0.8
G1 E0.8
;LAYER_CHANGE
;Z:17.4
G1 X10 Y30 E0.5
; retraction_length = 0.8
"""


def _run(tmp_path, test, dialect="klipper"):
    p = tmp_path / "g.gcode"
    p.write_text(GCODE, encoding="utf-8")
    c.postprocess(str(p), c.spec(test), dialect)
    return p.read_text(encoding="utf-8")


def test_temperature_changes_per_segment(tmp_path):
    out = _run(tmp_path, "temperatura")
    temps = [ln for ln in out.splitlines() if ln.startswith("M104")]
    # z 0.2 (base) e 9.4 -> segmento 0 e 1, 17.4 -> segmento 2
    assert [t.split()[1] for t in temps] == ["S230", "S225", "S220"]


def test_pa_commands_by_dialect(tmp_path):
    k = _run(tmp_path, "pa", "klipper")
    assert "SET_PRESSURE_ADVANCE ADVANCE=0.0000" in k
    m = _run(tmp_path, "pa", "bambu")
    assert "M900 K0.0210" in m  # (9.4 - 1) * 0.1 / 40


def test_retraction_scaled_in_relative_mode(tmp_path):
    out = _run(tmp_path, "retrazione").splitlines()
    retr = [ln for ln in out if ln.startswith("G1 E-")]
    # z 0.2 -> 0.2 mm, z 9.4 -> segmento 2 = 0.6 mm
    assert retr == ["G1 E-0.2 F2400", "G1 E-0.6"]
    # lo spurgo prima del primo strato non cambia
    assert "G1 E5 F300 ; spurgo" in out


def test_flow_clusters():
    xs = [float(v) for a in (0, 25, 50) for v in range(a, a + 21)]
    assert c.flow_clusters(xs, 3) == [(0.0, 20.0), (25.0, 45.0), (50.0, 70.0)]


def test_result_values():
    assert c.result_value(c.spec("temperatura"), 2, {}) == {"temperature": 220.0}
    assert c.result_value(c.spec("flusso"), 3, {"flow_ratio": 0.98}) == {"flow_ratio": 1.029}
    assert c.result_value(c.spec("pa"), 12, {}) == {"pressure_advance": 0.03}
    assert c.result_value(c.spec("retrazione"), 4, {}) == {"retraction_length": 1.0}
    with pytest.raises(c.CalibrationError):
        c.result_value(c.spec("temperatura"), 99, {})


def test_store_and_overrides():
    c.save("u1", "PLA X", {"temperature": 215.0})
    c.save("u1", "PLA X", {"pressure_advance": 0.035})
    saved = c.get_saved("u1", "PLA X")
    assert saved["temperature"] == 215.0 and saved["pressure_advance"] == 0.035
    ov = c.filament_overrides(saved)
    assert ov["nozzle_temperature"] == ["215"]
    assert ov["pressure_advance"] == ["0.035"] and ov["enable_pressure_advance"] == ["1"]
    c.reset("u1", "PLA X")
    assert c.get_saved("u1", "PLA X") == {}


def test_api_rejects_machines_without_official_profile():
    with TestClient(main.app) as client:
        r = client.get("/api/fdm/calibration/fdm_generic")
        assert r.status_code == 422
        assert client.get("/api/fdm/calibration/nope").status_code == 404


def test_api_save_and_reset():
    with TestClient(main.app) as client:
        r = client.post("/api/fdm/calibration/save",
                        json={"machine_id": "snapmaker_u1", "test": "temperatura", "choice": 3})
        assert r.status_code == 200
        assert r.json()["value"] == {"temperature": 215.0}
        info = client.get("/api/fdm/calibration/snapmaker_u1").json()
        assert info["saved"]["temperature"] == 215.0
        assert info["effective"]["temperature"] == 215.0
        assert client.delete("/api/fdm/calibration/snapmaker_u1").json() == {"ok": True}
        assert client.get("/api/fdm/calibration/snapmaker_u1").json()["saved"] == {}


def test_pipeline_reads_slicer_summary(tmp_path):
    """Grammi per filamento e tempo stimato dal riepilogo di OrcaSlicer."""
    from app.services.fdm.pipeline import _duration_min, parse_gcode
    assert _duration_min(" 1h 2m 30s") == 62.5
    assert _duration_min(" 1d 0h 1m") == 1441.0
    g = tmp_path / "x.gcode"
    g.write_text("; model printing time: 6m 37s; total estimated time: 12m 11s\nG1 X1 Y1 E1\n"
                 "; filament used [g] = 1.50, 0.25\n", encoding="utf-8")
    p = parse_gcode(g)
    assert p["filament_g"] == [1.5, 0.25]
    assert p["est_time_min"] == 12.18
