"""Rullo rotativo laser (services/laser/rotary.py)."""

import math
import re

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services.laser import rotary as R


def test_scale():
    k = R.scale_for("rullo", 50.0, 25.0)
    assert k == pytest.approx(50 / (math.pi * 25))
    with pytest.raises(R.RotaryError):
        R.scale_for("boh", 50, 25)
    with pytest.raises(R.RotaryError):
        R.scale_for("rullo", 0, 25)


def test_apply_scales_only_y():
    g = "G90\nG0 X10 Y20\nG1 X30 Y40 S500 F1000 ; riga\nG1 X5\nM5\n"
    out, info = R.apply(g, 0.5)
    lines = out.splitlines()
    assert "G0 X10 Y10" in lines
    assert "G1 X30 Y20 S500 F1000 ; riga" in lines
    assert "G1 X5" in lines and "M5" in lines
    assert info["design_height"] == 20


def test_arcs_become_segments():
    out, _ = R.apply("G90\nG0 X10 Y0\nG2 X0 Y10 I-10 J0 S800 F600\n", 2.0)
    assert "G2" not in out
    ys = [float(m) for m in re.findall(r"Y([-\d.]+)", out)]
    assert max(ys) == pytest.approx(20.0, abs=0.01)


def test_turn_test_is_relative_and_off():
    g = R.turn_test(62.5)
    assert "G91" in g and "G1 Y62.5" in g and "S0" in g and g.strip().endswith("M5")


def test_api():
    with TestClient(main.app) as c:
        j = c.post("/api/laser/ideas/job", json={"kind": "scritta", "params": {"text": "Ciao"},
                                                 "machine_id": "mecpow_x5pro"}).json()
        jid = j.get("id") or j.get("job_id")
        r = c.post(f"/api/laser/jobs/{jid}/rotary",
                   json={"mode": "mandrino", "mm_per_rotation": 40, "diameter": 3})
        assert r.status_code == 201
        assert r.json()["notes"]          # scritta piu' alta del giro di un oggetto da 3 mm
        g = c.get(f"/api/laser/jobs/{r.json()['job_id']}/gcode").text
        assert "rullo rotativo" in g
        t = c.post("/api/laser/rotary/turn", json={"machine_id": "mecpow_x5pro", "mm_per_rotation": 40})
        assert t.status_code == 200 and t.json()["dry_run"] is True


def test_offset_moves_absolute_xy_only():
    g = "G90\nG0 X10 Y20\nG1 X30 Y40 S500 F1000 ; riga\nG91\nG1 X5\nG90\nM5\n"
    out = R.offset(g, 2.5, -5).splitlines()
    assert "G0 X12.5 Y15" in out
    assert "G1 X32.5 Y35 S500 F1000 ; riga" in out
    assert "G1 X5" in out            # relativo: non si sposta


def test_offset_api_shifts_bounds():
    with TestClient(main.app) as c:
        j = c.post("/api/laser/ideas/job", json={"kind": "scritta", "params": {"text": "Ciao"},
                                                 "machine_id": "mecpow_x5pro"}).json()
        jid = j.get("id") or j.get("job_id")
        b0 = c.get(f"/api/laser/jobs/{jid}").json()["preview"]["bounds"]
        r = c.post(f"/api/laser/jobs/{jid}/offset", json={"dx": 10, "dy": 5})
        assert r.status_code == 201
        b1 = c.get(f"/api/laser/jobs/{r.json()['job_id']}").json()["preview"]["bounds"]
        assert b1["min_x"] == pytest.approx(b0["min_x"] + 10) and b1["min_y"] == pytest.approx(b0["min_y"] + 5)
