"""Sgrossatura leggera della tasca: passo laterale dal plan (stepover)."""

import json

from fastapi.testclient import TestClient

from app import main
from app.services.cnc import simulate as SIM

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" viewBox="0 0 60 40">'
       '<rect x="10" y="10" width="40" height="20" stroke="#000" fill="none"/></svg>')


def _job(c, op):
    r = c.post("/api/cnc/jobs", files={"file": ("t.svg", SVG)},
               data={"machine_id": "genmitsu_3018_rex", "plan": json.dumps({"operations": [op]})})
    assert r.status_code == 201
    jid = r.json().get("job_id") or r.json().get("id")
    return main._JOBS[jid], c.get(f"/api/cnc/jobs/{jid}/gcode").text


def test_light_pocket_uses_stepover_and_clears_floor():
    with TestClient(main.app) as c:
        job, g = _job(c, {"type": "pocket", "tool_id": "tool_endmill_3", "depth": 3, "stepdown": 3,
                          "stepover": 0.45})
        assert job.operations[0].stepover == 0.45
        res = SIM.simulate(g, tool_d=3.0, thickness=10)
        assert res["deepest_mm"] == 3.0 and res["pieces"] == 0
        # passo assurdo: limitato al 5% del diametro
        job2, _ = _job(c, {"type": "pocket", "tool_id": "tool_endmill_3", "depth": 1, "stepover": 0.001})
        assert abs(job2.operations[0].stepover - 0.15) < 1e-9
