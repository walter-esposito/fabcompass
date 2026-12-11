"""Laser xTool D1 / D1 Pro in rete (laser/xtool.py, 2026-12-11): solo
simulatore, mai una xTool vera."""

import time

import pytest
from fastapi.testclient import TestClient

from app.services.laser import xtool as X

GC = "G21\nG90\nM4 S0\n; incisione\nG0 X0 Y0 S0\nG1 X10 Y0 S500 F1200\nG1 X10 Y20 S500\nM5\nG0 X0 Y0\nM2\n"
D1 = {"id": "xtool_d1pro", "bed": {"x": 430, "y": 390}, "gcode_dialect": "xtool_grbl"}


def test_adatta_il_gcode():
    out = X.adapt(GC, D1).splitlines()
    assert out[1:7] == ["M17 S1", "M207 S1", "M106 S0", "M205 X430 Y390", "M101", "G92 X0 Y0"]
    assert out[-1] == "M18" and "M2" not in out
    # Y ribaltata: il punto piu' in alto del disegno (Y20) diventa Y0
    assert "G1 X10 Y0 S500" in out and "G1 X10 Y20 S500 F1200" in out
    assert X.bounds("\n".join(out)) == (0, 0, 10, 20)
    fr = X.frame("\n".join(out), D1)
    assert "M106 S1" in fr and " S" not in fr.split("G90", 1)[1].replace("M106 S0", "")   # niente laser


def test_prova_di_collegamento():
    assert X.check("10.0.0.9", X.SimXTool())["ok"]
    r = X.check("10.0.0.9", X.SimXTool("xTool S1"))
    assert r["ok"] and "D1" in r["detail"]

    def dead(*_a):
        raise OSError("timeout")
    assert not X.check("10.0.0.9", dead)["ok"]
    with pytest.raises(ValueError):
        X.XTool("")


def test_invio_pausa_stop_simulati():
    sim = X.SimXTool(steps=4)
    m = {**D1, "id": "xtool_test", "connection": {"host": "10.0.0.9"}}
    r = X.send(m, GC, sim, poll=0.01)
    assert r["streaming"]
    from app.services.cnc import grbl_stream
    job = grbl_stream.get("xtool_test")
    for _ in range(300):
        if job.info()["state"] != "invio":
            break
        time.sleep(0.01)
    assert job.info()["state"] == "finito" and job.info()["progress"] == 1.0
    assert sim.files["/tmp.gcode"].startswith("; FabCompass -> xTool")
    assert "GET /read" in sim.calls
    # stop: azione + comandi di arresto
    sim2 = X.SimXTool(steps=1000)
    m2 = {**m, "id": "xtool_test2"}
    X.send(m2, GC, sim2, poll=0.01)
    j2 = grbl_stream.get("xtool_test2")
    time.sleep(0.05)
    j2.control("pause")
    assert j2.info()["state"] == "in pausa"
    with pytest.raises(ValueError):
        j2.control("feed+")
    j2.control("stop")
    assert j2.info()["state"] == "fermato" and "M108" in sim2.cmds[-1]


def test_api_xtool(tmp_path, monkeypatch):
    from app import config, main
    monkeypatch.setattr(config, "CONNECTIONS_CONFIG_PATH", tmp_path / "conn.json")
    sim = X.SimXTool(steps=2)
    monkeypatch.setattr(X, "_urllib", sim)
    c = TestClient(main.app)
    assert c.post("/api/laser/xtool/xtool_d1pro/host", json={"host": "bad host!"}).status_code == 422
    r = c.post("/api/laser/xtool/xtool_d1pro/host", json={"host": "192.168.1.50"}).json()
    assert r["ok"] and r["type"] == "xTool D1Pro"
    assert c.get("/api/laser/xtool/xtool_d1pro").json()["host"] == "192.168.1.50"
    conns = {x["machine_id"]: x for x in c.get("/api/connections").json()["connections"]}
    assert conns["xtool_d1pro"]["type"] == "xtool" and conns["xtool_d1pro"]["configured"]
    assert c.get("/api/laser/xtool/xtool_s1").status_code == 422
    # un lavoro vero (prova del fuoco) mandato alla D1 Pro simulata
    j = c.post("/api/laser/metalcolor/job", json={"machine_id": "xtool_d1pro", "what": "fuoco", "length": 60}).json()
    fr = c.post(f"/api/laser/jobs/{j['id']}/frame", params={"machine_id": "xtool_d1pro", "dry_run": False})
    assert fr.status_code == 200 and "/frame.gcode" in sim.files
    s = c.post(f"/api/laser/machines/xtool_d1pro/send", params={"job_id": j["id"], "dry_run": False})
    assert s.status_code == 200 and s.json()["streaming"]
    for _ in range(100):
        st = c.get("/api/grbl/xtool_d1pro/stream").json()["stream"]
        if st["state"] != "invio":
            break
        time.sleep(0.1)
    assert st["state"] == "finito"
    # S1: solo file
    j2 = c.post("/api/laser/metalcolor/job", json={"machine_id": "xtool_s1", "what": "fuoco"}).json()
    r = c.post(f"/api/laser/machines/xtool_s1/send", params={"job_id": j2["id"], "dry_run": False})
    assert r.status_code == 422 and "xTool Creative Space" in r.json()["detail"]


def test_teste_xtool_e_colori():
    from app import main
    from app.services.laser import metal_color as MC
    d1 = main._effective_machine("xtool_d1pro")
    k = {h["id"]: h["kind"] for h in MC.heads(d1)}
    assert k == {"d10": None, "d20": "diodo", "d40": "diodo", "ir": None}
    assert not MC.can_color(main._effective_machine("xtool_p2"))
    assert not MC.can_color(main._effective_machine("xtool_f1"))
