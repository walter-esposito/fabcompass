"""Mappa del piano CNC (services/cnc/autolevel.py)."""

import re

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services.cnc import autolevel as A


def tilted(x, y):
    # piano inclinato in coordinate macchina (z della superficie)
    return -10.0 + 0.004 * x + 0.002 * y


class FakeGrbl:
    def __init__(self, fail_at=None):
        self.x = self.y = 0.0
        self.sent = []
        self.fail_at = fail_at

    def __call__(self, line):
        self.sent.append(line)
        w = dict(re.findall(r"([XYZ])([-\d.]+)", line))
        if "G38.2" in line:
            if self.fail_at and abs(self.x - self.fail_at[0]) < 1e-6 and abs(self.y - self.fail_at[1]) < 1e-6:
                return ["[PRB:0.000,0.000,0.000:0]", "ok"]
            return [f"[PRB:{self.x:.3f},{self.y:.3f},{tilted(self.x, self.y):.3f}:1]", "ok"]
        if "X" in w:
            self.x = float(w["X"])
        if "Y" in w:
            self.y = float(w["Y"])
        return ["ok"]


def test_grid_points():
    xs, ys = A.grid_points(60, 40, 4, 3)
    assert xs[0] == 2 and xs[-1] == 58 and len(xs) == 4
    assert ys == [2.0, 20.0, 38.0]
    with pytest.raises(A.AutolevelError):
        A.grid_points(60, 40, 1, 3)


def test_parse_prb():
    assert A.parse_prb("[PRB:1.000,2.500,-3.125:1]") == (1.0, 2.5, -3.125, True)
    assert A.parse_prb("[PRB:0,0,0:0]")[3] is False
    assert A.parse_prb("ok") is None


def test_run_probe_relative_to_first_point():
    xs, ys = A.grid_points(60, 40, 3, 3)
    fake = FakeGrbl()
    m = A.run_probe(fake, xs, ys)
    z = m["z"]
    assert z[0][0] == 0
    assert z[0][2] == pytest.approx(0.004 * (xs[2] - xs[0]), abs=1e-3)
    assert z[2][0] == pytest.approx(0.002 * (ys[2] - ys[0]), abs=1e-3)
    # ogni punto: sale, va sopra il punto, sonda verso il basso
    assert any(ln.startswith("G38.2 Z-3") for ln in fake.sent)
    assert fake.sent[-1].startswith("G90 G0 Z")


def test_probe_miss_is_explained():
    xs, ys = A.grid_points(60, 40, 2, 2)
    with pytest.raises(A.AutolevelError, match="non ha toccato"):
        A.run_probe(FakeGrbl(fail_at=(xs[1], ys[0])), xs, ys)


def test_apply_corrects_and_segments():
    hm = A.HeightMap([0, 100], [0, 100], [[0, 0.1], [0.2, 0.3]])
    assert hm.at(50, 50) == pytest.approx(0.15)
    assert hm.at(-10, -10) == 0
    g = "G90\nG0 Z5\nG0 X0 Y0\nG1 Z-0.1 F100\nG1 X100 Y0 F300\nM5\n"
    out, n = A.apply(g, hm)
    lines = out.splitlines()
    cut = [ln for ln in lines if ln.startswith("G1 X")]
    # discesa + 100 mm spezzati in 34 tratti da 3 mm
    assert len(cut) == 35
    last = dict(re.findall(r"([XYZ])([-\d.]+)", cut[-1]))
    assert float(last["X"]) == 100 and float(last["Z"]) == pytest.approx(-0.1 + 0.1)
    assert "M5" in lines


def test_apply_linearizes_arcs_and_refuses_relative():
    hm = A.HeightMap([0, 10], [0, 10], [[0, 0], [0, 0]])
    out, _ = A.apply("G90\nG0 X10 Y0 Z-0.1\nG2 X0 Y10 I-10 J0 F100\n", hm)
    assert "G2" not in out and out.count("G1 X") > 5
    with pytest.raises(A.AutolevelError):
        A.apply("G91\nG1 X10 Z-1\n", hm)


def test_api_probe_and_correct_job(monkeypatch):
    def fake_run(machine, xs, ys, safe_z, depth, feed):
        return A.run_probe(FakeGrbl(), xs, ys, safe_z, depth, feed)

    monkeypatch.setattr(main.cnc_machine, "run_autolevel", fake_run)
    with TestClient(main.app) as c:
        assert c.get("/api/cnc/machines/genmitsu_3018_rex/autolevel").json() == {"map": None}
        r = c.post("/api/cnc/machines/genmitsu_3018_rex/autolevel", json={"width": 60, "height": 40})
        assert r.status_code == 200
        assert r.json()["stats"]["range"] > 0
        job = c.post("/api/cnc/pcb/job", json={"machine_id": "genmitsu_3018_rex", "width": 60,
                                                "height": 40}).json()
        r2 = c.post(f"/api/cnc/jobs/{job['job_id']}/autolevel")
        assert r2.status_code == 201
        g = c.get(f"/api/cnc/jobs/{r2.json()['job_id']}/gcode").text
        assert "mappa del piano" in g
        assert c.post("/api/cnc/machines/genmitsu_3018_rex/autolevel",
                      json={"width": 60, "height": 40, "depth": 50}).status_code == 422
