"""Riepilogo delle macchine e avvio dalla coda col telefono (2026-12-24)."""

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app import main
from app.models import Job, JobStatus, Process
from app.services import overview as O
from app.services import print_queue as Q

MID = "bambu_lab_a1_mini"


def _job(tmp_path, jid, grams=(3.0,)):
    g = tmp_path / f"{jid}.gcode"
    g.write_text("G1 X1\n", encoding="utf-8")
    return Job(id=jid, name=jid, process=Process.FDM, design_file=str(g), machine_id=MID,
               status=JobStatus.READY, gcode_path=str(g),
               preview={"est_time_min": 12, "filament_g": list(grams)})


class FakePrinter:
    def __init__(self, state="idle"):
        self.state, self.started = state, []

    async def get_status(self):
        return {"online": True, "state": self.state}

    async def start(self, remote, **kw):
        await asyncio.sleep(0.05)
        self.started.append((remote, kw))


@pytest.fixture
def printer(tmp_path, monkeypatch):
    p = FakePrinter()

    async def send(machine_id, job_id=None, dry_run=True):
        return {"remote_name": f"{job_id}.gcode"}

    async def prep(*a):
        return {}

    async def status(mid):
        return await p.get_status()

    monkeypatch.setattr(main, "_require_client", lambda mid: p)
    monkeypatch.setattr(main, "send_fdm_machine", send)
    monkeypatch.setattr(main, "_prestart_values", prep)
    monkeypatch.setattr(main, "printer_status", status)
    for jid, g in (("oa", (3.0,)), ("ob", (3.0,)), ("oc", (1.0, 2.0))):
        main._JOBS[jid] = _job(tmp_path, jid, g)
        Q.add(MID, jid)
    yield p
    for jid in ("oa", "ob", "oc"):
        main._JOBS.pop(jid, None)
        Q.remove(jid)
    main._QUEUE_STARTING.clear()
    O._CACHE.clear()


def _next(c, **body):
    return c.post(f"/api/queue/{MID}/next", json=body)


def test_start_chosen_job_with_spool(printer):
    with TestClient(main.app) as c:
        r = _next(c, job_id="ob", mapping=[2])
        assert r.status_code == 200, r.text
        assert printer.started == [("ob.gcode", {"mapping": [2]})]
        assert [i["job_id"] for i in c.get("/api/queue").json()["queues"][MID]] == ["oa", "oc"]
        assert _next(c, job_id="ob").status_code == 404      # gia' partita


def test_start_without_body_takes_the_first(printer):
    with TestClient(main.app) as c:
        assert c.post(f"/api/queue/{MID}/next").status_code == 200
        assert printer.started == [("oa.gcode", {})]


def test_multicolour_needs_the_mapping(printer):
    with TestClient(main.app) as c:
        assert _next(c, job_id="oc").status_code == 409
        assert _next(c, job_id="oc", mapping=[0, 1]).status_code == 200


def test_two_taps_start_one_print(printer):
    async def go():
        from types import SimpleNamespace
        req = SimpleNamespace(headers={}, scope={}, state=SimpleNamespace(), client=None)
        return await asyncio.gather(
            main.queue_next(MID, req, main._QueueStart(job_id="oa", mapping=[0])),
            main.queue_next(MID, req, main._QueueStart(job_id="ob", mapping=[0])),
            return_exceptions=True)
    res = asyncio.run(go())
    assert [getattr(r, "status_code", 200) for r in res] == [200, 409]
    assert len(printer.started) == 1 and not main._QUEUE_STARTING


def test_failed_start_keeps_the_queue_and_unlocks(printer):
    printer.state = "printing"
    with TestClient(main.app) as c:
        assert _next(c, job_id="oa").status_code == 409
        assert not main._QUEUE_STARTING
        assert len(c.get("/api/queue").json()["queues"][MID]) == 3


def test_prune_keeps_queued_jobs(printer, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "MAX_JOBS", 3)
    main._JOBS["vecchio"] = _job(tmp_path, "vecchio")
    try:
        main._prune_jobs()
        assert {"oa", "ob", "oc"} <= set(main._JOBS)
    finally:
        main._JOBS.pop("vecchio", None)


def test_overview_lists_machine_and_queue(printer, monkeypatch):
    monkeypatch.setattr(main.conn_store, "effective_connection",
                        lambda m: {"type": "bambu_lan", "host": "h", "uuid": "u", "access_code": "x"})
    monkeypatch.setattr(main, "_mine_payload", lambda: {"ids": []})
    with TestClient(main.app) as c:
        d = c.get("/api/overview").json()
    m = d["machines"][0]           # in coda ma non fra le «mie»: si vede lo stesso
    assert (m["id"], m["kind"], m["status"]["state"]) == (MID, "printer", "idle")
    assert [i["job_id"] for i in d["queues"][MID]] == ["oa", "ob", "oc"]
    assert "access_code" not in str(d)


def test_slow_machine_does_not_block_the_others(monkeypatch):
    monkeypatch.setattr(O, "WAIT", 0.2)
    calls = []

    async def slow():
        calls.append(1)
        await asyncio.sleep(0.5)
        return O.status("idle")

    async def fast():
        return O.status("printing", progress=0.5)

    async def broken():
        raise RuntimeError("cavo staccato")

    async def go():
        rows = [("s", slow), ("f", fast), ("b", broken)]
        t = time.monotonic()
        a = await O.collect(rows)
        assert time.monotonic() - t < 0.45
        await O.collect(rows)                  # la lettura lenta non raddoppia
        await asyncio.sleep(0.5)
        return a, await O.collect(rows)
    try:
        a, b = asyncio.run(go())
    finally:
        O._CACHE.clear()
    assert a["s"]["state"] == "offline" and b["s"]["state"] == "idle" and len(calls) == 1
    assert a["f"]["progress"] == 0.5
    assert a["b"]["state"] == "offline" and a["b"]["detail"] == "cavo staccato"


def test_states_of_the_other_machines():
    assert O.from_makera({"state": "Run", "progress": [42, 1, 2]})["progress"] == 0.42
    assert O.from_makera({"state": "Idle", "progress": None})["state"] == "idle"
    assert O.from_makera({"state": "Alarm", "halt_reason": "finecorsa"}) == {
        "online": True, "state": "error", "detail": "finecorsa", "progress": None}
    assert O.from_makera({"state": "Boh"})["state"] == "attention"
    assert O.from_play({"phase": "tool", "percent": 10})["state"] == "attention"
    g = O.from_grbl({"state": "invio", "progress": 0.5, "elapsed_s": 600})
    assert g["state"] == "printing" and g["time_remaining_min"] == 10
    assert O.from_grbl({"state": "finito", "progress": 1.0})["state"] == "idle"
    assert O.from_galvo({"connected": True, "job": {"phase": "running", "points": 10, "done": 5}})["progress"] == 0.5
    assert O.from_galvo({"connected": False, "job": {"phase": "idle"}})["state"] == "offline"
