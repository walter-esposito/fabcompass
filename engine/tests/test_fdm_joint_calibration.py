"""Prova degli incastri nelle calibrazioni guidate (2026-12-08)."""

import collections

import pytest

from app.services.fdm import calibration as C
from app.services.fdm import split as S


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_store_path", lambda: tmp_path / "calibrations.json")
    return tmp_path


def test_spec_lists_the_three_joints():
    sp = C.spec("incastri")
    assert sp["test"] == "incastri"
    assert sp["joints"] == ["pins", "dovetail", "inserts"]


def test_plate_has_all_three_tests_and_fits_a1_mini():
    pieces = C.joint_pieces()
    count = collections.Counter(j for j, _ in pieces)
    assert count == {"pins": 2, "dovetail": 4, "inserts": 2, "perno": 4}
    m = C.joint_plate()
    assert m.extents[0] <= 170 and m.extents[1] <= 170   # A1 mini: 180 x 180
    assert m.bounds[0][2] == pytest.approx(0.0)
    assert all(p.is_watertight for _, p in pieces)
    # altezze diverse per riconoscere le prove
    heights = {j: round(float(p.extents[2]), 1) for j, p in pieces if j != "perno"}
    assert heights == {"pins": 16.0, "dovetail": 22.0, "inserts": 24.0}


def test_postprocess_leaves_gcode_alone(tmp_path):
    g = tmp_path / "x.gcode"
    g.write_text("G1 X1\n", encoding="utf-8")
    assert C.postprocess(str(g), C.spec("incastri"), "klipper") == {}
    assert g.read_text(encoding="utf-8") == "G1 X1\n"


def test_answers_move_the_clearance_and_stay_in_limits():
    zero = {"pins": 0.0, "dovetail": 0.0, "inserts": 0.0}
    r = C.joint_result(zero, {"pins": 1, "dovetail": -1, "inserts": 0})
    assert r == {"pins": 0.05, "dovetail": -0.1, "inserts": 0.0}
    for _ in range(20):
        r = C.joint_result(r, {"pins": 1, "dovetail": -1, "inserts": -1})
    assert r == {"pins": 0.35, "dovetail": -0.15, "inserts": -0.3}
    with pytest.raises(C.CalibrationError):
        C.joint_result(zero, {"viti": 1})
    with pytest.raises(C.CalibrationError):
        C.joint_result(zero, {"pins": 2})


def test_fit_is_saved_per_machine(store):
    assert C.joint_fit("u1") == {"pins": 0.0, "dovetail": 0.0, "inserts": 0.0}
    C.save_joint_fit("u1", {"pins": 0.1, "dovetail": 0.2, "inserts": -0.1})
    assert C.joint_fit("u1") == {"pins": 0.1, "dovetail": 0.2, "inserts": -0.1}
    assert C.joint_fit("a1mini")["pins"] == 0.0
    # non si mescola con le calibrazioni del filamento
    C.save("u1", "PLA", {"temperature": 210.0})
    assert C.get_saved("u1", "PLA")["temperature"] == 210.0
    assert C.joint_fit("u1")["dovetail"] == 0.2
    C.reset_joint_fit("u1")
    assert C.joint_fit("u1")["dovetail"] == 0.0
    assert C.get_saved("u1", "PLA")["temperature"] == 210.0


def _hole_radius(mesh):
    """Raggio del foro del perno sulla faccia di taglio (pezzo 30 x 24)."""
    import numpy as np
    v = mesh.vertices
    lo, hi = mesh.bounds
    inner = v[(v[:, 1] > lo[1] + 4) & (v[:, 1] < hi[1] - 4) & (v[:, 2] > lo[2] + 3) & (v[:, 2] < hi[2] - 3)]
    c = np.median(inner[:, 1:], axis=0)
    return float(np.median(np.linalg.norm(inner[:, 1:] - c, axis=1)))


def test_split_uses_the_fit():
    block = C._rounded_block(60, 24, 16)
    bed = (50.0, 200.0, 200.0)
    import io
    import trimesh

    def radius(fit):
        r = S.split(block, bed, pins=True, joint="pins", fit=fit)
        return _hole_radius(trimesh.load(io.BytesIO(r["parts"][0]["stl"]), file_type="stl"))

    base = radius(None)
    assert base == pytest.approx(S.PIN_R + S.PIN_CLEAR, abs=0.02)
    assert radius({"pins": 0.1}) == pytest.approx(base + 0.1, abs=0.02)
    # il foro dell'inserto torna di serie dopo la divisione
    S.split(C._rounded_block(70, 24, 24), bed, joint="inserts", fit={"inserts": 0.2})
    assert S._ins_r() == S.INS_R


def test_api_joints_save_and_reset(store):
    from fastapi.testclient import TestClient
    from app import main
    with TestClient(main.app) as client:
        info = client.get("/api/fdm/calibration/snapmaker_u1").json()
        assert info["joints"] == {"pins": 0.0, "dovetail": 0.0, "inserts": 0.0}
        r = client.post("/api/fdm/calibration/joints",
                        json={"machine_id": "snapmaker_u1", "answers": {"pins": 1, "dovetail": 0, "inserts": -1}})
        assert r.status_code == 200
        assert r.json()["joints"] == {"pins": 0.05, "dovetail": 0.0, "inserts": -0.1}
        assert client.get("/api/fdm/calibration/snapmaker_u1").json()["joints"]["pins"] == 0.05
        bad = client.post("/api/fdm/calibration/joints",
                          json={"machine_id": "snapmaker_u1", "answers": {"pins": 5}})
        assert bad.status_code == 422
        r = client.delete("/api/fdm/calibration/snapmaker_u1/joints")
        assert r.json()["joints"]["pins"] == 0.0
