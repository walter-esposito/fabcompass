"""API connessioni stampanti (wave 6-2): store overlay + route
/api/connections e /api/printers/{machine_id}/* (status/upload/start/
pause/resume/cancel).

Test offline: nessuna rete.
- connections.json isolato in tmp (monkeypatch CONNECTIONS_CONFIG_PATH);
- connection_from_profile sostituita da una factory fake con client stub
  (FakePrinter): stesso comportamento del registry reale (stub per type
  completo, None per macchina locale, NotConfiguredError per campi
  mancanti) - mai client Moonraker/Bambu reali.
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import config as config_mod
from app import main as main_mod
from app.models import Job, JobStatus, Process
from app.services.connections import (
    NotConfiguredError,
    PrinterOfflineError,
    make_status,
)
from app.services.connections import store as conn_store

A1 = "bambu_lab_a1_mini"
KOBRA = "any_cubic_kobra_x"
BAMBU_CFG = {
    "type": "bambu_lan",
    "host": "192.168.1.77",
    "uuid": "8A2B4C6D",
    "access_code": "segreto123",
}


class FakePrinter:
    """Client di stampa fake (niente rete): registra le chiamate e simula
    stato/offline/errori secondo la configurazione del test."""

    def __init__(self):
        self.calls: list = []
        self.status = make_status(
            False, "offline", detail="stampante offline (stub)"
        )
        self.status_exc = None
        self.upload_name = None
        self.upload_exc = None
        self.control_exc = None

    async def health(self):
        return self.status.get("online", False)

    async def get_status(self):
        self.calls.append(("get_status",))
        if self.status_exc is not None:
            raise self.status_exc
        return self.status

    async def upload_file(self, local_path, remote_name=None):
        self.calls.append(("upload_file", local_path))
        self.remote_names = getattr(self, "remote_names", []) + [remote_name]
        if self.upload_exc is not None:
            raise self.upload_exc
        return self.upload_name or remote_name or Path(local_path).name

    def _control(self, name, arg=None):
        self.calls.append((name, arg))
        if self.control_exc is not None:
            raise self.control_exc

    async def start(self, file, ams_slot=None, mapping=None):
        self._control("start", file)
        self.start_mapping = mapping

    async def pause(self):
        self._control("pause")

    async def resume(self):
        self._control("resume")

    async def cancel(self):
        self._control("cancel")

    camera_jpegs = (b"\xff\xd8uno\xff\xd9", b"\xff\xd8due\xff\xd9")
    camera_exc = None

    async def cameras(self):
        return [{"id": "internal", "name": "Fotocamera interna"}, {"id": "webcam:usb", "name": "Webcam usb"}]

    async def camera_snapshot(self, camera=None):
        self.last_camera = camera
        if self.camera_exc is not None:
            raise self.camera_exc
        return self.camera_jpegs[0]

    async def camera_frames(self, camera=None):
        self.last_camera = camera
        if self.camera_exc is not None:
            raise self.camera_exc
        for jpeg in self.camera_jpegs:
            yield jpeg


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con connections.json isolato in tmp e factory client
    fake (stesso contratto del registry: client per moonraker/bambu_lan
    con campi completi, None per locale, NotConfiguredError se
    incompleta)."""
    monkeypatch.setattr(
        config_mod, "CONNECTIONS_CONFIG_PATH", tmp_path / "connections.json"
    )
    # Cartelle job isolate (stesso pattern di test_fdm/test_imports).
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()

    fakes: dict = {}

    def fake_factory(machine):
        conn = machine.get("connection") or {}
        t = conn.get("type")
        if t == "moonraker":
            if conn.get("host"):
                if machine["id"] not in fakes:
                    fakes[machine["id"]] = FakePrinter()
                return fakes[machine["id"]]
            raise NotConfiguredError(
                f"moonraker: manca 'host' (macchina {machine.get('id')})"
            )
        if t == "bambu_lan":
            if (
                conn.get("host")
                and conn.get("uuid")
                and conn.get("access_code")
            ):
                if machine["id"] not in fakes:
                    fakes[machine["id"]] = FakePrinter()
                return fakes[machine["id"]]
            raise NotConfiguredError(
                "bambu_lan: connection richiede host, uuid e access_code"
            )
        return None

    monkeypatch.setattr(main_mod, "connection_from_profile", fake_factory)
    with TestClient(main_mod.app) as c:
        c.printer_fakes = fakes
        yield c


@pytest.fixture()
def job_fdm(client, tmp_path):
    """Job FDM pronto con file G-code esistente (per upload)."""
    gcode = tmp_path / "gcode" / "job123.gcode"
    gcode.write_text("G28\nG1 X10.0 Y0.0\n", encoding="utf-8")
    job = Job(
        id="job123",
        name="cube.stl",
        process=Process.FDM,
        design_file=str(tmp_path / "designs" / "cube.stl"),
        machine_id=A1,
        status=JobStatus.READY,
        created="2026-10-31T00:00:00+00:00",
        gcode_path=str(gcode),
    )
    main_mod._JOBS[job.id] = job
    yield job
    main_mod._JOBS.pop(job.id, None)


def _configure(client, machine_id=A1, cfg=None):
    r = client.post(f"/api/connections/{machine_id}/config", json=cfg or BAMBU_CFG)
    assert r.status_code == 200
    return r.json()


def _conn_map(client):
    return {
        c["machine_id"]: c
        for c in client.get("/api/connections").json()["connections"]
    }


# ------------------------------------------------------------------
# GET /api/connections
# ------------------------------------------------------------------


def test_connections_list_shape(client):
    r = client.get("/api/connections")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"connections"}
    conns = _conn_map(client)
    assert A1 in conns and KOBRA in conns and "snapmaker_u1" in conns
    for c in body["connections"]:
        assert set(c) == {
            "machine_id",
            "name",
            "process",
            "type",
            "configured",
            "host",
            "port",
            "uuid",
            "detail",
            "requires",
        }
    # Kobra X: nessun accesso da FabCompass -> handoff (slicer Anycubic / USB)
    k = conns[KOBRA]
    assert k["type"] == "handoff"
    assert k["configured"] is False
    assert k["host"] is None
    assert "Anycubic Slicer Next" in k["detail"]
    assert k["port"] is None
    assert k["uuid"] is None
    # placeholder "network" senza store -> type none
    assert conns["snapmaker_u1"]["type"] == "none"
    assert conns["snapmaker_u1"]["process"] == "fdm"


def test_connections_list_makera_collegata_dalla_pagina_cnc(client):
    """La Z1 Pro collegata dalla pagina CNC (IP salvato) risulta collegata
    anche in Profili (prima: «nessuna, non configurata»)."""
    z1 = _conn_map(client)["makera_z1pro"]
    assert z1["type"] == "makera" and z1["configured"] is False
    assert z1["process"] == "cnc" and "pagina CNC" in z1["detail"]
    r = client.post("/api/cnc/machines/makera_z1pro/connection", json={"host": "192.168.1.49", "port": 2222})
    assert r.status_code == 200
    z1 = _conn_map(client)["makera_z1pro"]
    assert z1["type"] == "makera" and z1["configured"] is True
    assert z1["host"] == "192.168.1.49" and z1["port"] == 2222 and z1["detail"] is None
    laser = _conn_map(client)["makera_z1pro_laser"]
    assert laser["type"] == "makera" and laser["process"] == "laser"


def test_connections_list_overlay_store_vince(client):
    _configure(client)
    a1 = _conn_map(client)[A1]
    # lo store vince sul profilo (type "network" placeholder): overlay
    assert a1["type"] == "bambu_lan"
    assert a1["configured"] is True
    assert a1["host"] == "192.168.1.77"
    assert a1["detail"] is None


# ------------------------------------------------------------------
# POST /api/connections/{machine_id}/config
# ------------------------------------------------------------------


def test_post_config_valido_persistito_e_masked(client):
    body = _configure(client)
    assert body["machine_id"] == A1
    assert body["type"] == "bambu_lan"
    assert body["host"] == "192.168.1.77"
    assert body["uuid"] == "8A2B4C6D"
    assert body["access_code_masked"] == "***"
    assert "access_code" not in body
    # persistito nel file store (isolato in tmp)
    assert config_mod.CONNECTIONS_CONFIG_PATH.exists()
    saved = conn_store.load_configs()
    assert saved[A1]["access_code"] == "segreto123"
    assert saved[A1]["uuid"] == "8A2B4C6D"


def test_post_config_moonraker_port_default_e_esplicita(client):
    body = _configure(client, KOBRA, {"type": "moonraker", "host": "10.0.0.5"})
    assert body["type"] == "moonraker"
    assert body["host"] == "10.0.0.5"
    assert body["port"] == 7125  # default se assente
    assert body["access_code_masked"] == "***"
    assert "uuid" not in body
    assert _conn_map(client)[KOBRA]["configured"] is True

    body = _configure(
        client, KOBRA, {"type": "moonraker", "host": "10.0.0.5", "port": 8080}
    )
    assert body["port"] == 8080
    assert conn_store.load_configs()[KOBRA]["port"] == 8080


def test_post_config_404_machine(client):
    r = client.post("/api/connections/machine_inesistente/config", json=BAMBU_CFG)
    assert r.status_code == 404
    assert r.json()["detail"] == "machine not found"


def test_post_config_422(client):
    # type non valida
    r = client.post(
        f"/api/connections/{A1}/config",
        json={"type": "ethernet", "host": "10.0.0.1"},
    )
    assert r.status_code == 422
    assert "detail" in r.json()
    # host vuoto
    r = client.post(
        f"/api/connections/{A1}/config",
        json={"type": "bambu_lan", "host": ""},
    )
    assert r.status_code == 422
    # bambu_lan senza uuid/access_code
    r = client.post(
        f"/api/connections/{A1}/config",
        json={
            "type": "bambu_lan",
            "host": "10.0.0.1",
            "uuid": "",
            "access_code": "",
        },
    )
    assert r.status_code == 422


# ------------------------------------------------------------------
# GET /api/printers/{machine_id}/status
# ------------------------------------------------------------------


def test_status_not_configured_usb(client):
    r = client.get(f"/api/printers/{KOBRA}/status")
    assert r.status_code == 200
    s = r.json()
    assert s["online"] is False
    assert s["state"] == "not_configured"
    assert s["detail"] == "macchina locale (USB), nessun controllo di rete"
    assert set(s) == {
        "online",
        "state",
        "progress",
        "file",
        "nozzle_temp",
        "bed_temp",
        "time_remaining_min",
        "detail",
    }


def test_status_offline_e_502(client):
    _configure(client)
    r = client.get(f"/api/printers/{A1}/status")
    assert r.status_code == 200
    assert r.json()["online"] is False
    assert r.json()["state"] == "offline"

    # stub in printing: PrinterStatus completo di passthrough
    fake = client.printer_fakes[A1]
    fake.status = make_status(True, "printing", progress=0.5, file="cubo.gcode")
    r = client.get(f"/api/printers/{A1}/status")
    assert r.status_code == 200
    assert r.json()["state"] == "printing"
    assert r.json()["progress"] == 0.5

    # PrinterOfflineError -> 502 {detail}
    fake.status_exc = PrinterOfflineError("stampante offline (stub)")
    r = client.get(f"/api/printers/{A1}/status")
    assert r.status_code == 502
    assert r.json()["detail"] == "stampante offline (stub)"


def test_status_409_config_incompleta(client):
    # store scritto a mano con config incompleta (bypass API): il registry
    # solleva NotConfiguredError -> 409 (mai 500)
    conn_store.save_config(A1, {"type": "moonraker"})
    r = client.get(f"/api/printers/{A1}/status")
    assert r.status_code == 409
    assert "host" in r.json()["detail"]


def test_status_404(client):
    r = client.get("/api/printers/machine_inesistente/status")
    assert r.status_code == 404
    assert r.json()["detail"] == "machine not found"


# ------------------------------------------------------------------
# POST /api/printers/{machine_id}/upload
# ------------------------------------------------------------------


def test_upload_200(client, job_fdm):
    _configure(client)
    r = client.post(f"/api/printers/{A1}/upload", json={"job_id": "job123"})
    assert r.status_code == 200
    assert r.json() == {"machine_id": A1, "remote_name": "job123.gcode"}
    fake = client.printer_fakes[A1]
    assert fake.calls[0] == ("upload_file", job_fdm.gcode_path)


def test_upload_409_not_configured(client, job_fdm):
    r = client.post(f"/api/printers/{KOBRA}/upload", json={"job_id": "job123"})
    assert r.status_code == 409
    assert r.json()["detail"] == "macchina locale (USB), nessun controllo di rete"


def test_upload_502(client, job_fdm):
    _configure(client)
    # forza la creazione del FakePrinter (status e la prima chiamata
    # che arriva al client)
    client.get(f"/api/printers/{A1}/status")
    client.printer_fakes[A1].upload_exc = PrinterOfflineError("upload fallito")
    r = client.post(f"/api/printers/{A1}/upload", json={"job_id": "job123"})
    assert r.status_code == 502
    assert r.json()["detail"] == "upload fallito"


def test_upload_404_e_422(client, job_fdm):
    r = client.post(
        "/api/printers/machine_inesistente/upload", json={"job_id": "job123"}
    )
    assert r.status_code == 404
    assert r.json()["detail"] == "machine not found"
    _configure(client)
    r = client.post(f"/api/printers/{A1}/upload", json={"job_id": "non_esiste"})
    assert r.status_code == 404
    assert "detail" in r.json()
    # job_id assente -> 422
    r = client.post(f"/api/printers/{A1}/upload", json={})
    assert r.status_code == 422
    assert "detail" in r.json()


# ------------------------------------------------------------------
# POST /api/printers/{machine_id}/start|pause|resume|cancel
# ------------------------------------------------------------------


def test_controls_200(client):
    _configure(client)
    r = client.post(f"/api/printers/{A1}/start", json={"file": "cubo.gcode"})
    assert r.status_code == 200
    assert r.json() == {"machine_id": A1, "ok": True}
    for action in ("pause", "resume", "cancel"):
        r = client.post(f"/api/printers/{A1}/{action}")
        assert r.status_code == 200
        assert r.json() == {"machine_id": A1, "ok": True}
    fake = client.printer_fakes[A1]
    assert [c[0] for c in fake.calls] == ["start", "pause", "resume", "cancel"]
    assert fake.calls[0][1] == "cubo.gcode"


def test_controls_409_locale(client):
    for action in ("pause", "resume", "cancel"):
        r = client.post(f"/api/printers/{KOBRA}/{action}")
        assert r.status_code == 409
        assert "detail" in r.json()
    r = client.post(f"/api/printers/{KOBRA}/start", json={"file": "c.gcode"})
    assert r.status_code == 409
    assert "detail" in r.json()


def test_controls_404_e_502(client):
    r = client.post("/api/printers/machine_inesistente/pause")
    assert r.status_code == 404
    assert r.json()["detail"] == "machine not found"
    _configure(client)
    client.get(f"/api/printers/{A1}/status")
    client.printer_fakes[A1].control_exc = PrinterOfflineError(
        "stampante offline (stub)"
    )
    r = client.post(f"/api/printers/{A1}/pause")
    assert r.status_code == 502
    assert r.json()["detail"] == "stampante offline (stub)"


def test_start_422_file_assente(client):
    _configure(client)
    r = client.post(f"/api/printers/{A1}/start", json={})
    assert r.status_code == 422
    assert "detail" in r.json()



# ------------------------------------------------------------------
# GET /api/connections: port e uuid
# ------------------------------------------------------------------


def test_connections_list_port_e_uuid(client):
    # bambu_lan: uuid presente, port null
    _configure(client, A1, BAMBU_CFG)
    a1 = _conn_map(client)[A1]
    assert a1["type"] == "bambu_lan"
    assert a1["uuid"] == "8A2B4C6D"
    assert a1["port"] is None
    # moonraker: port (default 7125), uuid null
    _configure(client, KOBRA, {"type": "moonraker", "host": "10.0.0.5"})
    k = _conn_map(client)[KOBRA]
    assert k["type"] == "moonraker"
    assert k["port"] == 7125
    assert k["uuid"] is None


# ------------------------------------------------------------------
# POST /api/connections/{machine_id}/config: edit-aware
# ------------------------------------------------------------------


def test_post_config_edit_bambu_host_cambia_access_code_preservato(client):
    _configure(client, A1, BAMBU_CFG)
    assert conn_store.load_configs()[A1]["access_code"] == "segreto123"
    # ri-configurazione: cambia host, access_code omesso -> conservato
    r = client.post(
        f"/api/connections/{A1}/config",
        json={"type": "bambu_lan", "host": "192.168.1.99", "uuid": "8A2B4C6D"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["host"] == "192.168.1.99"
    assert body["uuid"] == "8A2B4C6D"
    assert body["access_code_masked"] == "***"
    assert "access_code" not in body
    # access_code preservato dallo store
    assert conn_store.load_configs()[A1]["access_code"] == "segreto123"


def test_post_config_edit_moonraker_port_omessa_mantiene_salvata(client):
    _configure(client, KOBRA, {"type": "moonraker", "host": "10.0.0.5"})
    assert conn_store.load_configs()[KOBRA]["port"] == 7125
    # ri-config: host cambia, port omessa -> conserva 7125
    r = client.post(
        f"/api/connections/{KOBRA}/config",
        json={"type": "moonraker", "host": "10.0.0.6"},
    )
    assert r.status_code == 200
    assert r.json()["host"] == "10.0.0.6"
    assert r.json()["port"] == 7125
    # ri-config: port esplicita -> sovrascrive
    r = client.post(
        f"/api/connections/{KOBRA}/config",
        json={"type": "moonraker", "host": "10.0.0.6", "port": 8080},
    )
    assert r.json()["port"] == 8080
    assert conn_store.load_configs()[KOBRA]["port"] == 8080


def test_post_config_moonraker_port_non_valida(client):
    for bad in (70000, 0, "abc"):
        r = client.post(
            f"/api/connections/{KOBRA}/config",
            json={"type": "moonraker", "host": "10.0.0.5", "port": bad},
        )
        assert r.status_code == 422
        assert r.json()["detail"] == "porta non valida"


def test_post_config_bambu_422_uuid_e_access_code(client):
    # uuid vuoto
    r = client.post(
        f"/api/connections/{A1}/config",
        json={"type": "bambu_lan", "host": "10.0.0.1", "uuid": "", "access_code": "x"},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "uuid e' richiesto"
    # access_code vuoto e nessuno salvato
    r = client.post(
        f"/api/connections/{A1}/config",
        json={"type": "bambu_lan", "host": "10.0.0.1", "uuid": "8A2B4C6D"},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "access_code e' richiesto (bambu_lan)"


# ------------------------------------------------------------------
# POST /api/connections/test
# ------------------------------------------------------------------


class _FakeNetClient:
    """Client throwaway fake per POST /api/connections/test (offline):
    health() controllabile (valore/eccezione/delay) + close() tracciato."""

    def __init__(self, result=True, exc=None, delay=0.0, *args, **kwargs):
        self._result = result
        self._exc = exc
        self._delay = delay
        self.closed = False

    async def health(self):
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._exc is not None:
            raise self._exc
        return self._result

    def close(self):
        self.closed = True


def _patch_test_client(monkeypatch, result=True, exc=None, delay=0.0):
    """Sostituisce MoonrakerClient/BambuLanClient nel main con una factory
    che restituisce _FakeNetClient preconfigurati; restituisce l'elenco dei
    client creati (per verificare close())."""
    created: list = []

    def _factory(*args, **kwargs):
        c = _FakeNetClient(result=result, exc=exc, delay=delay)
        created.append(c)
        return c

    _factory.DEFAULT_PORT = 7125  # attr esposto dal client reale (usato nel route)
    monkeypatch.setattr(main_mod, "MoonrakerClient", _factory)
    monkeypatch.setattr(main_mod, "BambuLanClient", _factory)
    return created


def test_conn_test_moonraker_ok(client, monkeypatch):
    fakes = _patch_test_client(monkeypatch, result=True)
    r = client.post(
        "/api/connections/test",
        json={"type": "moonraker", "host": "10.0.0.5", "port": 8080},
    )
    assert r.status_code == 200
    assert r.json() == {"ok": True, "detail": None}
    # client throwaway chiuso dopo il test
    assert len(fakes) == 1 and fakes[0].closed


def test_conn_test_moonraker_offline(client, monkeypatch):
    _patch_test_client(monkeypatch, result=False)
    r = client.post(
        "/api/connections/test", json={"type": "moonraker", "host": "10.0.0.5"}
    )
    assert r.status_code == 200
    assert r.json() == {"ok": False, "detail": "non raggiungibile"}


def test_conn_test_moonraker_timeout(client, monkeypatch):
    monkeypatch.setattr(main_mod, "_CONN_TEST_TIMEOUT_S", 0.05)
    _patch_test_client(monkeypatch, delay=1.0)
    r = client.post(
        "/api/connections/test", json={"type": "moonraker", "host": "10.0.0.5"}
    )
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert "timeout" in (r.json()["detail"] or "").lower()


def test_conn_test_bambu_ok(client, monkeypatch):
    fakes = _patch_test_client(monkeypatch, result=True)
    r = client.post(
        "/api/connections/test",
        json={
            "type": "bambu_lan",
            "host": "192.168.1.77",
            "uuid": "8A2B4C6D",
            "access_code": "segreto123",
        },
    )
    assert r.status_code == 200
    assert r.json() == {"ok": True, "detail": None}
    assert len(fakes) == 1 and fakes[0].closed


def test_conn_test_bambu_offline(client, monkeypatch):
    _patch_test_client(monkeypatch, result=False)
    r = client.post(
        "/api/connections/test",
        json={
            "type": "bambu_lan",
            "host": "192.168.1.77",
            "uuid": "8A2B4C6D",
            "access_code": "segreto123",
        },
    )
    assert r.status_code == 200
    assert r.json() == {"ok": False, "detail": "non raggiungibile"}


def test_conn_test_422(client):
    # type non valida
    r = client.post(
        "/api/connections/test", json={"type": "ethernet", "host": "10.0.0.1"}
    )
    assert r.status_code == 422
    assert (
        r.json()["detail"]
        == "test di rete disponibile solo per: moonraker, bambu_lan, prusalink, octoprint, anycubic_lan"
    )
    # host vuoto
    r = client.post(
        "/api/connections/test", json={"type": "moonraker", "host": ""}
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "host e' richiesto"
    # bambu_lan senza access_code
    r = client.post(
        "/api/connections/test",
        json={
            "type": "bambu_lan",
            "host": "10.0.0.1",
            "uuid": "8A2B4C6D",
            "access_code": "",
        },
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "access_code e' richiesto per il test bambu_lan"


# ------------------------------------------------------------------
# GET /api/printers/{machine_id}/camera/snapshot|stream
# ------------------------------------------------------------------


def test_camera_snapshot_e_stream(client):
    _configure(client)
    r = client.get(f"/api/printers/{A1}/camera/snapshot")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert r.content == FakePrinter.camera_jpegs[0]

    r = client.get(f"/api/printers/{A1}/camera/stream")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("multipart/x-mixed-replace")
    for jpeg in FakePrinter.camera_jpegs:
        assert b"Content-Type: image/jpeg\r\n" in r.content
        assert jpeg in r.content


def test_camera_errori(client):
    # macchina locale (usb) -> 409; sconosciuta -> 404
    r = client.get(f"/api/printers/{KOBRA}/camera/stream")
    assert r.status_code == 409
    r = client.get("/api/printers/machine_inesistente/camera/snapshot")
    assert r.status_code == 404
    # fotocamera non disponibile -> 502 {detail} (anche per lo stream:
    # il primo frame e' letto prima di rispondere)
    _configure(client)
    client.get(f"/api/printers/{A1}/status")
    client.printer_fakes[A1].camera_exc = PrinterOfflineError("niente camera")
    for path in ("snapshot", "stream"):
        r = client.get(f"/api/printers/{A1}/camera/{path}")
        assert r.status_code == 502
        assert r.json()["detail"] == "niente camera"


# ------------------------------------------------------------------
# POST /api/fdm/machines/{machine_id}/send: invio via RETE se la
# stampante ha una connessione configurata (non piu' la porta USB).
# ------------------------------------------------------------------


def test_fdm_send_via_rete_carica_il_file(client, job_fdm):
    _configure(client)
    r = client.post(f"/api/fdm/machines/{A1}/send?job_id=job123&dry_run=false")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["via"] == "bambu_lan"
    # nome riconoscibile: modello + id job (non "plate_1.gcode")
    assert body["remote_name"] == "cube_job123.gcode"
    assert body["can_start"] is True
    fake = client.printer_fakes[A1]
    # solo caricamento: la stampa NON parte da sola
    assert fake.calls == [("upload_file", job_fdm.gcode_path)]


def test_fdm_send_dry_run_via_rete_non_tocca_la_stampante(client, job_fdm):
    _configure(client)
    r = client.post(f"/api/fdm/machines/{A1}/send?job_id=job123&dry_run=true")
    assert r.status_code == 200
    assert r.json()["dry_run"] is True and r.json()["gcode_lines"] == 2
    assert client.printer_fakes.get(A1) is None or client.printer_fakes[A1].calls == []


def test_fdm_send_senza_rete_ne_usb_spiega_cosa_fare(client, job_fdm):
    job_fdm.machine_id = KOBRA
    r = client.post(f"/api/fdm/machines/{KOBRA}/send?job_id=job123&dry_run=false")
    assert r.status_code == 409
    assert "Profili" in r.json()["detail"]
    assert "connection.port" not in r.json()["detail"]


def test_fdm_send_rifiuta_file_di_un_altra_stampante(client, job_fdm):
    _configure(client, "snapmaker_u1", {"type": "moonraker", "host": "10.0.0.9", "port": 7125})
    r = client.post("/api/fdm/machines/snapmaker_u1/send?job_id=job123&dry_run=false")
    assert r.status_code == 409
    assert "rigeneralo" in r.json()["detail"]


def test_fdm_job_usa_la_stampante_del_form(client, monkeypatch):
    """Il frontend manda machine_id nel form multipart: deve essere
    rispettato (prima si affettava sempre con fdm_generic)."""
    async def fake_run(job_id, dest, machine, overrides=None):
        return None

    monkeypatch.setattr(main_mod, "_run_fdm_job", fake_run)
    r = client.post(
        "/api/fdm/jobs",
        files={"file": ("cubo.stl", b"solid x\nendsolid x\n", "model/stl")},
        data={"machine_id": A1},
    )
    assert r.status_code == 202, r.text
    assert r.json()["machine_id"] == A1
    main_mod._JOBS.pop(r.json()["id"], None)


# ------------------------------------------------------------------
# Le mie macchine (Profili → «Le tue macchine», 2026-12-02)
# ------------------------------------------------------------------


def test_mie_macchine_iniziali_sono_le_collegate(client):
    """Primo avvio: solo le collegate (e le aggiunte), non tutti i profili di serie."""
    _configure(client)                                    # A1 collegata
    client.post("/api/cnc/machines/makera_z1pro/connection", json={"host": "192.168.1.49"})
    ids = client.get("/api/my-machines").json()["ids"]
    assert A1 in ids and "makera_z1pro" in ids
    # il modulo laser della Z1 è la stessa macchina
    assert "makera_z1pro_laser" in ids
    assert KOBRA not in ids and "genmitsu_3018_rex" not in ids


def test_mie_macchine_aggiungi_togli(client):
    assert client.get("/api/my-machines").json()["ids"] == []
    r = client.post("/api/my-machines", json={"machine_id": "genmitsu_3018_rex"})
    assert r.status_code == 200 and r.json()["ids"] == ["genmitsu_3018_rex"]
    assert client.post("/api/my-machines", json={"machine_id": "non_esiste"}).status_code == 404
    # collegarla in rete la aggiunge da sola
    _configure(client)
    assert A1 in client.get("/api/my-machines").json()["ids"]
    r = client.delete("/api/my-machines/genmitsu_3018_rex")
    assert r.status_code == 200 and "genmitsu_3018_rex" not in r.json()["ids"]
    # il profilo di serie resta
    assert any(m["id"] == "genmitsu_3018_rex" for m in client.get("/api/machines").json())


def test_mie_macchine_custom_aggiunta_e_tolta(client, tmp_path):
    body = {"process": "cnc", "name": "La mia CNC di prova", "x": 300, "y": 200, "z": 50}
    r = client.post("/api/machines/custom", json=body)
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    assert mid in client.get("/api/my-machines").json()["ids"]
    client.delete(f"/api/machines/{mid}")
    assert mid not in client.get("/api/my-machines").json()["ids"]


def test_prima_di_stampare_salvate_e_passate_all_avvio(client, tmp_path, monkeypatch):
    """GET/POST /api/fdm/machines/{id}/prestart: scelte della famiglia della
    stampante, salvate, e passate a client.start(prepare=...)."""
    monkeypatch.setattr(config_mod, "FDM_PREFS_PATH", tmp_path / "fdm_prefs.json")
    r = client.get(f"/api/fdm/machines/{A1}/prestart")
    assert r.status_code == 200 and r.json()["options"] == []  # non collegata
    _configure(client)
    client.get(f"/api/printers/{A1}/status")
    fake = client.printer_fakes[A1]
    # client senza scelte: start senza prepare (firma vecchia)
    assert client.post(f"/api/printers/{A1}/start", json={"file": "a.gcode"}).status_code == 200

    async def fam():
        return "bambu"

    got = {}

    async def start(file, ams_slot=None, mapping=None, prepare=None):
        got["prepare"] = prepare

    fake.prestart_family = fam
    fake.start = start
    r = client.get(f"/api/fdm/machines/{A1}/prestart")
    opts = {o["id"]: o["value"] for o in r.json()["options"]}
    assert opts == {"livellamento": True, "flusso": False, "vibrazioni": False}
    r = client.post(f"/api/fdm/machines/{A1}/prestart", json={"values": {"flusso": True}})
    assert r.status_code == 200
    assert client.post(f"/api/fdm/machines/{A1}/prestart",
                       json={"values": {"nonesiste": True}}).status_code == 422
    assert client.post(f"/api/printers/{A1}/start", json={"file": "a.gcode"}).status_code == 200
    assert got["prepare"] == {"livellamento": True, "flusso": True, "vibrazioni": False}
