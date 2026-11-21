"""Coda di stampa (services/print_queue.py)."""

from fastapi.testclient import TestClient

from app import main
from app.models import Job, JobStatus, Process
from app.services import print_queue as Q


def test_add_move_remove():
    Q.add("u1", "a")
    Q.add("u1", "b")
    Q.add("u1", "a")              # niente doppioni
    assert [i["job_id"] for i in Q.all_queues()["u1"]] == ["a", "b"]
    Q.move("u1", "b", -1)
    assert [i["job_id"] for i in Q.all_queues()["u1"]] == ["b", "a"]
    assert Q.remove("b") and not Q.remove("zz")
    Q.prune({"x"})
    assert Q.all_queues() == {}


def test_api_queue(tmp_path):
    g = tmp_path / "p.gcode"
    g.write_text("G1 X1\n", encoding="utf-8")
    job = Job(id="q1", name="pezzo", process=Process.FDM, design_file=str(g), machine_id="snapmaker_u1",
              status=JobStatus.READY, gcode_path=str(g), preview={"est_time_min": 12, "filament_g": [3.2]})
    with TestClient(main.app) as c:
        main._JOBS["q1"] = job
        try:
            r = c.post("/api/queue", json={"job_id": "q1"})
            assert r.status_code == 200
            assert r.json()["queues"]["snapmaker_u1"][0]["filament_g"] == [3.2]
            assert c.post("/api/queue", json={"job_id": "nope"}).status_code == 404
            assert c.delete("/api/queue/q1").json() == {"queues": {}}
            assert c.post("/api/queue/snapmaker_u1/next").status_code == 404
        finally:
            main._JOBS.pop("q1", None)
