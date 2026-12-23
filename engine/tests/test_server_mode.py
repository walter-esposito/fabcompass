"""Modalita' server e accesso dal telefono: mai il Tailscale o il registro veri."""

import json

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import app
from app.services import server_mode as S

ME = "io@example.com"
PROXY = {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8000"}}}


class FakeTailscale:
    def __init__(self):
        self.state = "Running"
        self.serve = {}
        self.calls = []
        self.reply = (0, "")
        self.tags = None

    def run(self, args, timeout=10):
        self.calls.append(args)
        if args[0] == "status":
            return 0, "Warning: versione\n" + json.dumps({
                "BackendState": self.state,
                "Self": {"DNSName": "officina.rete.ts.net.", "UserID": 7, "Tags": self.tags},
                "User": {"7": {"LoginName": ME}},
                "Peer": {"a": {"HostName": "iPhone", "OS": "iOS", "Online": True, "UserID": 7},
                         "b": {"HostName": "altrui", "OS": "iOS", "Online": True, "UserID": 8},
                         "c": {"HostName": "pc", "OS": "windows", "Online": True, "UserID": 7}}})
        if args[1] == "status":
            return 0, json.dumps(self.serve)
        if args[-1] == "off":
            self.serve = {}
        elif self.reply[0] == 0:
            port = next(a for a in args if a.startswith("--https=")).split("=")[1]
            self.serve = {"TCP": {port: {"HTTPS": True}}, "Web": {f"officina.rete.ts.net:{port}": PROXY}}
        return self.reply


@pytest.fixture
def ts(monkeypatch):
    fake = FakeTailscale()
    monkeypatch.delenv("ORCAFORGE_PORT", raising=False)
    monkeypatch.setattr(S, "_run", fake.run)
    monkeypatch.setattr(S, "tailscale_exe", lambda: "tailscale")
    monkeypatch.setattr(S.RemoteGuard, "_TTL", -1.0)
    return fake


@pytest.fixture
def client(ts):
    return TestClient(app)


def _from(login):
    return {"X-Forwarded-For": "100.64.0.9", "Tailscale-User-Login": login}


def test_accesso_dal_telefono_solo_del_proprietario(client, ts):
    assert client.get("/health", headers=_from(ME)).status_code == 403   # non ancora attivato
    r = client.post("/api/server/phone", json={"on": True}).json()["tailscale"]
    assert (r["serving"], r["url"]) == (True, "https://officina.rete.ts.net")
    assert [p["name"] for p in r["phones"]] == ["iPhone"]
    assert client.get("/health").status_code == 200                       # questo PC: sempre
    assert client.get("/health", headers=_from(ME.upper())).status_code == 200
    assert client.get("/health", headers=_from("altro@example.com")).status_code == 403
    # Funnel / dispositivi con etichetta: inoltrati ma senza utente
    assert client.get("/health", headers={"X-Forwarded-For": "1.2.3.4"}).status_code == 403
    assert client.get("/api/server/qr.svg").headers["content-type"].startswith("image/svg")
    r = client.post("/api/server/phone", json={"on": False}).json()["tailscale"]
    assert r["serving"] is False and ts.serve == {}
    assert client.get("/health", headers=_from(ME)).status_code == 403


def test_non_tocca_altre_pagine_gia_pubblicate(client, ts):
    ts.serve = {"TCP": {"443": {"HTTPS": True}},
                "Web": {"officina.rete.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}}
    r = client.post("/api/server/phone", json={"on": True}).json()["tailscale"]
    assert r["url"] == "https://officina.rete.ts.net:8443"


def test_https_da_abilitare_da_il_link(client, ts):
    ts.reply = (-1, "Serve is not enabled on your tailnet.\nTo enable, visit:\n\n"
                    "         https://login.tailscale.com/f/serve?node=abc\n")
    r = client.post("/api/server/phone", json={"on": True})
    assert r.status_code == 409
    assert r.json()["detail"]["url"] == "https://login.tailscale.com/f/serve?node=abc"
    assert S.load().get("remote_owner") is None


@pytest.mark.parametrize("change", [{"state": "Stopped"}, {"tags": ["tag:server"]}])
def test_senza_rete_o_senza_utente_non_apre(client, ts, change):
    for k, v in change.items():
        setattr(ts, k, v)
    assert client.post("/api/server/phone", json={"on": True}).status_code == 409
    assert not ts.serve


def test_dal_telefono_o_da_un_sito_non_si_cambia(client, ts):
    client.post("/api/server/phone", json={"on": True})
    assert client.get("/api/server", headers=_from(ME)).json()["remote"] is True
    for headers in (_from(ME), {"Origin": "https://sito.example"}):
        for path in ("/api/server/phone", "/api/server/mode"):
            assert client.post(path, json={"on": False}, headers=headers).status_code == 403
        assert client.post("/api/open-url", json={"url": "https://a.example"}, headers=headers).status_code == 403


def test_modalita_server(client, monkeypatch, tmp_path):
    runs = []
    monkeypatch.setattr(S, "_set_autostart", runs.append)
    monkeypatch.delenv("ORCAFORGE_SHELL_EXE", raising=False)
    assert client.post("/api/server/mode", json={"on": True}).status_code == 409   # non installato
    exe = tmp_path / "Fab Compass.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("ORCAFORGE_SHELL_EXE", str(exe))
    monkeypatch.setattr(S.sys, "platform", "win32")
    assert client.post("/api/server/mode", json={"on": True}).json()["enabled"] is True
    assert runs == [f'"{exe}" --server']
    assert json.loads(config.SERVER_PATH.read_text(encoding="utf-8"))["enabled"] is True
    assert client.post("/api/server/mode", json={"on": False}).json()["enabled"] is False
    assert runs[-1] is None


def test_laser_e_cnc_dal_telefono_solo_con_conferma(client, ts):
    client.post("/api/server/phone", json={"on": True})
    phone = _from(ME)
    here = {**phone, "X-FabCompass-Presente": "si"}
    blocked = ["/api/cnc/machines/x/send?job_id=a&dry_run=false", "/api/cnc/machines/x/files/play",
               "/api/cnc/machines/x/jog", "/api/cnc/machines/x/home", "/api/cnc/machines/x/resume",
               "/api/cnc/machines/x/autolevel", "/api/cnc/machines/x/comando-nuovo",
               "/api/laser/machines/x/send?job_id=a&dry_run=0", "/api/laser/jobs/a/frame?dry_run=false",
               "/api/laser/machines/x/send?dry_run=true&dry_run=false",
               "/api/laser/rotary/turn", "/api/galvo/x/crystal/start", "/api/galvo/x/frame",
               "/api/laser/metalcolor/galvo/start", "/api/laser/metalcolor/lens/square"]
    free = ["/api/cnc/machines/x/stop", "/api/cnc/machines/x/pause", "/api/cnc/machines/x/hold",
            "/api/galvo/x/stop", "/api/cnc/machines/x/send?job_id=a", "/api/laser/machines/x/send?dry_run=true"]
    for path in blocked:
        assert client.post(path, json={}, headers=phone).status_code == 428, path
        assert client.post(path, json={}, headers=here).status_code != 428, path
        assert client.post(path, json={}).status_code != 428, path          # dal PC non cambia niente
    for path in free:
        assert client.post(path, json={}, headers=phone).status_code != 428, path
    # la conferma non basta a un estraneo
    assert client.post(blocked[1], json={}, headers={**here, "Tailscale-User-Login": "altro@example.com"}).status_code == 403


def test_invio_usb_e_macchine_in_rete(client, ts):
    from app.main import MACHINES
    from app.models import Process
    client.post("/api/server/phone", json={"on": True})
    phone = _from(ME)
    for cmd, code in (("stop", 404), ("pause", 404), ("resume", 428), ("power+", 428)):
        assert client.post("/api/grbl/x/control", json={"cmd": cmd}, headers=phone).status_code == code
    fdm = next(i for i, m in MACHINES.items() if m.process == Process.FDM)
    laser = next(i for i, m in MACHINES.items() if m.process == Process.LASER)
    for path in ("/api/queue/{}/next", "/api/printers/{}/resume", "/api/printers/{}/start"):
        assert client.post(path.format(laser), json={"file": "a"}, headers=phone).status_code == 428
        assert client.post(path.format(fdm), json={"file": "a"}, headers=phone).status_code != 428
