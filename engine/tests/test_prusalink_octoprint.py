"""Client PrusaLink e OctoPrint (risposte simulate secondo le API documentate)."""

import asyncio
import json

import httpx
import pytest

from app.services.connections import (
    OctoPrintClient,
    PrinterOfflineError,
    PrusaLinkClient,
    connection_from_profile,
)


def _run(cls, handler, fn, *args):
    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler),
                                     base_url="http://192.168.1.50") as http:
            return await fn(cls("192.168.1.50", *args, client=http))
    return asyncio.run(main())


# ------------------------------------------------------------ PrusaLink

def _prusa_handler(rec, state="PRINTING"):
    def handler(req):
        rec.append((req.method, req.url.path, dict(req.headers), req.content))
        p = req.url.path
        if p == "/api/v1/status":
            return httpx.Response(200, json={
                "printer": {"state": state, "temp_nozzle": 215.2, "temp_bed": 60.1},
                "job": {"id": 42, "progress": 37, "time_remaining": 1800}})
        if p == "/api/v1/job":
            return httpx.Response(200, json={"id": 42, "file": {"display_name": "cubo.gcode"}})
        if p == "/api/v1/storage":
            return httpx.Response(200, json={"storage_list": [
                {"type": "LOCAL", "path": "/local", "available": False, "read_only": True},
                {"type": "USB", "path": "/usb", "available": True, "read_only": False}]})
        if p.startswith("/api/v1/files/usb/"):
            return httpx.Response(201 if req.method == "PUT" else 204)
        if p.startswith("/api/v1/job/42"):
            return httpx.Response(204)
        if p == "/api/v1/cameras/snap":
            return httpx.Response(200, content=b"\x89PNG\r\n\x1a\nxx")
        return httpx.Response(404)
    return handler


def test_prusalink_stato():
    s = _run(PrusaLinkClient, _prusa_handler([]), lambda c: c.get_status(), "segreto")
    assert s["online"] and s["state"] == "printing"
    assert s["progress"] == 0.37 and s["time_remaining_min"] == 30.0
    assert s["file"] == "cubo.gcode" and s["nozzle_temp"] == 215.2


def test_prusalink_upload_su_usb_e_avvio(tmp_path):
    g = tmp_path / "a.gcode"
    g.write_bytes(b"G28\n")
    rec = []

    async def fn(c):
        name = await c.upload_file(str(g), "cubo_ab12.gcode")
        await c.start(name)
        await c.pause()
        await c.cancel()

    _run(PrusaLinkClient, _prusa_handler(rec), fn, "segreto")
    calls = [(m, p) for m, p, _, _ in rec]
    assert ("PUT", "/api/v1/files/usb/cubo_ab12.gcode") in calls
    assert ("POST", "/api/v1/files/usb/cubo_ab12.gcode") in calls
    assert ("PUT", "/api/v1/job/42/pause") in calls
    assert ("DELETE", "/api/v1/job/42") in calls
    put = next(r for r in rec if r[0] == "PUT" and "files" in r[1])
    assert put[2]["overwrite"] == "?1" and put[2]["print-after-upload"] == "?0"
    assert put[3] == b"G28\n"


def test_prusalink_password_errata():
    def handler(req):
        return httpx.Response(401)

    with pytest.raises(PrinterOfflineError, match="password PrusaLink"):
        _run(PrusaLinkClient, handler, lambda c: c.check(), "sbagliata")


def test_prusalink_fotocamera_png():
    frame = _run(PrusaLinkClient, _prusa_handler([]), lambda c: c.camera_snapshot(), "x")
    assert frame.startswith(b"\x89PNG")


# ------------------------------------------------------------ OctoPrint

def _octo_handler(rec):
    def handler(req):
        rec.append((req.method, req.url.path, dict(req.headers), req.content))
        p = req.url.path
        if req.headers.get("x-api-key") != "CHIAVE" and req.url.host == "192.168.1.50" \
                and p.startswith("/api"):
            return httpx.Response(403)
        if p == "/api/printer":
            return httpx.Response(200, json={
                "temperature": {"tool0": {"actual": 200.5}, "bed": {"actual": 55.0}},
                "state": {"text": "Printing", "flags": {"printing": True, "operational": True}}})
        if p == "/api/job":
            if req.method == "POST":
                return httpx.Response(204)
            return httpx.Response(200, json={"job": {"file": {"name": "cubo.gcode"}},
                                             "progress": {"completion": 50.0, "printTimeLeft": 600}})
        if p == "/api/files/local":
            return httpx.Response(201, json={"done": True})
        if p.startswith("/api/files/local/"):
            return httpx.Response(204)
        if p == "/api/settings":
            return httpx.Response(200, json={"webcam": {"snapshotUrl": "/webcam/?action=snapshot"}})
        if p == "/webcam/":
            return httpx.Response(200, content=b"\xff\xd8jpeg")
        return httpx.Response(404)
    return handler


def test_octoprint_stato_e_comandi(tmp_path):
    g = tmp_path / "a.gcode"
    g.write_bytes(b"G28\n")
    rec = []

    async def fn(c):
        s = await c.get_status()
        await c.upload_file(str(g), "cubo_ab12.gcode")
        await c.start("cubo_ab12.gcode")
        await c.pause()
        await c.resume()
        await c.cancel()
        frame = await c.camera_snapshot()
        return s, frame

    s, frame = _run(OctoPrintClient, _octo_handler(rec), fn, "CHIAVE")
    assert s["state"] == "printing" and s["progress"] == 0.5 and s["time_remaining_min"] == 10.0
    assert s["nozzle_temp"] == 200.5
    bodies = [json.loads(b) for m, p, _, b in rec if p == "/api/job" and m == "POST"]
    assert bodies == [{"command": "pause", "action": "pause"},
                      {"command": "pause", "action": "resume"}, {"command": "cancel"}]
    start = next(b for m, p, _, b in rec if p == "/api/files/local/cubo_ab12.gcode")
    assert json.loads(start) == {"command": "select", "print": True}
    upload = next(b for m, p, _, b in rec if p == "/api/files/local")
    assert b'filename="cubo_ab12.gcode"' in upload and b'name="print"' in upload
    assert frame.startswith(b"\xff\xd8")


def test_octoprint_chiave_errata():
    with pytest.raises(PrinterOfflineError, match="chiave API"):
        _run(OctoPrintClient, _octo_handler([]), lambda c: c.check(), "SBAGLIATA")


# ------------------------------------------------------------ registry

def test_registry_crea_i_client():
    c = connection_from_profile({"id": "mk4", "connection": {
        "type": "prusalink", "host": "1.2.3.4", "access_code": "pw"}})
    assert isinstance(c, PrusaLinkClient)
    c = connection_from_profile({"id": "op", "connection": {
        "type": "octoprint", "host": "1.2.3.4", "port": 5000, "access_code": "k"}})
    assert isinstance(c, OctoPrintClient) and c._port == 5000


# ------------------------------------------------------------ API config

def test_salvataggio_config_prusalink_e_octoprint(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config
    from app import main as main_mod

    monkeypatch.setattr(config, "CONNECTIONS_CONFIG_PATH", tmp_path / "connections.json")
    with TestClient(main_mod.app) as client:
        url = "/api/connections/fdm_generic/config"
        r = client.post(url, json={"type": "prusalink", "host": "192.168.1.60"})
        assert r.status_code == 422 and "password" in r.json()["detail"]
        r = client.post(url, json={"type": "prusalink", "host": "192.168.1.60", "access_code": "pw"})
        assert r.status_code == 200 and "pw" not in r.text
        # modifica senza ripetere la password: resta quella salvata
        r = client.post(url, json={"type": "prusalink", "host": "192.168.1.61", "port": 8080})
        assert r.status_code == 200
        conns = {c["machine_id"]: c for c in client.get("/api/connections").json()["connections"]}
        g = conns["fdm_generic"]
        assert g["type"] == "prusalink" and g["configured"] and g["port"] == 8080
        stored = json.loads((tmp_path / "connections.json").read_text())["fdm_generic"]
        assert stored["access_code"] == "pw" and stored["username"] == "maker"
        # passando a OctoPrint serve la sua chiave (la password PrusaLink non vale)
        r = client.post(url, json={"type": "octoprint", "host": "192.168.1.62"})
        assert r.status_code == 422 and "chiave API" in r.json()["detail"]


def test_kobra_3_e_s1_su_moonraker_con_rinkhals():
    from fastapi.testclient import TestClient

    from app import main as main_mod

    with TestClient(main_mod.app) as client:
        conns = {c["machine_id"]: c for c in client.get("/api/connections").json()["connections"]}
    for mid in ("anycubic_kobra_3", "anycubic_kobra_s1"):
        c = conns[mid]
        assert c["type"] == "moonraker" and c["requires"] == "rinkhals"
        assert not c["configured"] and "Rinkhals" in c["detail"]
