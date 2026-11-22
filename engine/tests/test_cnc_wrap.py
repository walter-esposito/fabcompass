"""Quarto asse CNC (services/cnc/wrap.py)."""

import math

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services.cnc import wrap as W


def test_y_becomes_degrees():
    g = "G90\nG0 X0 Y0 Z5\nG1 Z-1 F100\nG1 X10 Y15.70796 F300\nM5\n"
    out, info = W.wrap(g, 20.0)          # giro = 62,83 mm: 15,708 mm = 90 gradi
    lines = out.splitlines()
    assert "G1 X10 A90 F300" in lines
    assert any(ln.startswith("G0 Y0") for ln in lines)
    assert "Y15" not in out
    assert info["circumference"] == pytest.approx(math.pi * 20, abs=0.01)


def test_arcs_and_errors():
    out, _ = W.wrap("G90\nG0 X10 Y0\nG2 X0 Y10 I-10 J0 F100\n", 30)
    assert "G2" not in out and out.count("G1 X") > 5
    with pytest.raises(W.WrapError):
        W.wrap("G91\nG1 X1 Y1\n", 30)
    with pytest.raises(W.WrapError):
        W.wrap("G1 X1", 1)


def test_api():
    with TestClient(main.app) as c:
        job = c.post("/api/cnc/pcb/job", json={"machine_id": "genmitsu_3018_rex", "width": 60,
                                                "height": 40}).json()
        r = c.post(f"/api/cnc/jobs/{job['job_id']}/wrap", json={"diameter": 10})
        assert r.status_code == 201
        assert r.json()["notes"]          # 40 mm su un giro di 31 mm: si sovrappone
        g = c.get(f"/api/cnc/jobs/{r.json()['job_id']}/gcode").text
        assert " A" in g and "quarto asse" in g
