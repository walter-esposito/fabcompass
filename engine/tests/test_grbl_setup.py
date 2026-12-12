"""Laser e CNC Grbl via USB: porta, impostazioni, controlli e correzioni
del profilo (2026-12-12, services/cnc/grbl_setup.py, machine_tweaks.py).
Scheda Grbl finta: nessuna macchina vera."""

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import machine_tweaks, outcomes
from app.services.cnc import grbl_setup


class FakeGrbl:
    """Risponde come Grbl 1.1h: saluto all'apertura, $I, $$ e $N=V."""

    def __init__(self, settings=None, banner=True):
        self.settings = dict(settings or {})
        self.out = bytearray(b"\r\nGrbl 1.1h ['$' for help]\r\n" if banner else b"")
        self.written = []
        self.closed = False

    def read(self, n):
        chunk, self.out[:n] = bytes(self.out[:n]), b""
        return chunk

    def write(self, data):
        self.written.append(data)
        cmd = data.decode().strip()
        if cmd == "$$":
            for k, v in sorted(self.settings.items()):
                self.out += f"${k}={v:g}\r\n".encode()
            self.out += b"ok\r\n"
        elif cmd == "$I":
            self.out += b"[VER:1.1h.20190825:]\r\n[OPT:V,15,128]\r\nok\r\n"
        elif cmd.startswith("$") and "=" in cmd:
            k, v = cmd[1:].split("=")
            self.settings[int(k)] = float(v)
            self.out += b"ok\r\n"

    def close(self):
        self.closed = True


S30 = {22: 0, 30: 1000, 32: 1, 110: 10000, 111: 10000, 130: 400, 131: 400}


def test_probe_reads_version_and_settings():
    dev = FakeGrbl(S30)
    r = grbl_setup.probe("COM9", opener=lambda: dev, wait_banner=0.2)
    assert r["grbl"] and r["version"] == "1.1h"
    assert r["settings"]["130"] == 400 and r["settings"]["32"] == 1
    assert dev.closed
    # nessun comando che muove o accende: solo invii vuoti, $I e $$
    assert all(w.strip() in (b"", b"$I", b"$$") for w in dev.written)


def test_probe_not_grbl():
    dev = FakeGrbl({}, banner=False)
    dev.write = lambda data: None
    r = grbl_setup.probe("COM9", opener=lambda: dev, wait_banner=0.1)
    assert r["grbl"] is False


def test_checks_all_good_for_s30_profile():
    m = main.MACHINES["sculpfun_s30_pro_max"].model_dump()
    cs = {c["id"]: c for c in grbl_setup.checks({str(k): v for k, v in S30.items()}, m)}
    assert cs["laser_mode"]["level"] == "ok"
    assert cs["s_max"]["level"] == "ok"
    assert cs["area"]["level"] == "ok"
    assert cs["speed"]["level"] == "ok"
    assert "fix" not in cs["area"]


def test_checks_laser_mode_off_and_wrong_smax():
    m = main.MACHINES["sculpfun_s30_pro_max"].model_dump()
    st = {**{str(k): v for k, v in S30.items()}, "32": 0, "30": 255, "130": 410}
    cs = {c["id"]: c for c in grbl_setup.checks(st, m)}
    assert cs["laser_mode"]["level"] == "warn"
    assert cs["laser_mode"]["fix"] == {"kind": "machine", "key": 32, "value": 1,
                                       "label": "Metti $32=1 sulla macchina"}
    assert cs["s_max"]["level"] == "warn" and "troppo scure" in cs["s_max"]["text"]
    assert cs["s_max"]["fix"]["patch"] == {"laser": {"s_max": 255}}
    assert cs["area"]["fix"]["patch"] == {"bed": {"x": 410, "y": 400}}


def test_checks_cnc_has_no_laser_items():
    m = main.MACHINES["genmitsu_3018_rex"].model_dump()
    cs = [c["id"] for c in grbl_setup.checks({"130": 300, "131": 180, "32": 0, "30": 1000}, m)]
    assert "laser_mode" not in cs and "s_max" not in cs and "area" in cs


def test_write_setting_only_allowed():
    dev = FakeGrbl(S30)
    grbl_setup.write_setting("COM9", 115200, 32, 1, opener=lambda: dev)
    assert dev.written[-1] == b"$32=1\n"
    with pytest.raises(ValueError):
        grbl_setup.write_setting("COM9", 115200, 130, 500, opener=lambda: dev)
    with pytest.raises(ValueError):
        grbl_setup.write_setting("COM9", 115200, 32, 2, opener=lambda: dev)


def test_tweaks_clean_and_apply():
    with pytest.raises(ValueError):
        machine_tweaks.clean({"name": {"x": 1}})
    with pytest.raises(ValueError):
        machine_tweaks.clean({"bed": {"x": 0}})
    prof = {"bed": {"x": 400, "y": 400, "z": 0}, "laser": {"s_max": 1000, "max_speed": 10000},
            "limits": {"max_feed": 10000}}
    out = machine_tweaks.apply(prof, {"bed": {"x": 410}, "laser": {"max_speed": 6000}})
    assert out["bed"] == {"x": 410, "y": 400, "z": 0}
    assert out["limits"]["max_feed"] == 6000
    assert prof["bed"]["x"] == 400  # l'originale non cambia


@pytest.fixture
def fake_port(monkeypatch):
    dev = {"d": FakeGrbl({**S30, 32: 0, 130: 410})}
    real_probe, real_write = grbl_setup.probe, grbl_setup.write_setting

    def probe(port, baud=115200, opener=None, wait_banner=2.5):
        d = dev["d"]
        d.out = bytearray(b"Grbl 1.1h ['$' for help]\r\n")
        return real_probe(port, baud, opener=lambda: d, wait_banner=0.2)

    def write(port, baud, key, value, opener=None):
        return real_write(port, baud, key, value, opener=lambda: dev["d"])

    monkeypatch.setattr(grbl_setup, "probe", probe)
    monkeypatch.setattr(grbl_setup, "write_setting", write)
    return dev


def test_api_connect_fix_adopt_and_reset(fake_port):
    c = TestClient(main.app)
    mid = "sculpfun_s30_pro_max"
    assert c.get(f"/api/grbl/{mid}").json()["port"] is None
    assert c.post(f"/api/grbl/{mid}/connect", json={"port": "rm -rf"}).status_code == 422

    r = c.post(f"/api/grbl/{mid}/connect", json={"port": "COM7"}).json()
    assert r["ok"] and r["port"] == "COM7"
    cs = {x["id"]: x for x in r["checks"]}
    assert cs["laser_mode"]["level"] == "warn"
    assert mid in c.get("/api/my-machines").json()["ids"]

    # $32=1 sulla macchina (solo $32 e $30 si possono scrivere)
    r = c.post(f"/api/grbl/{mid}/setting", json={"key": 32, "value": 1}).json()
    assert {x["id"]: x for x in r["checks"]}["laser_mode"]["level"] == "ok"
    assert c.post(f"/api/grbl/{mid}/setting", json={"key": 130, "value": 1}).status_code == 422

    # area della macchina nel profilo: vale per tutto il programma
    r = c.post(f"/api/grbl/{mid}/adopt", json={"patch": {"bed": {"x": 410, "y": 400}}}).json()
    assert {x["id"]: x for x in r["last"]["checks"]}["area"]["level"] == "ok"
    assert main.MACHINES[mid].bed["x"] == 410
    assert machine_tweaks.get(mid) == {"bed": {"x": 410.0, "y": 400.0}}
    assert c.post(f"/api/grbl/{mid}/adopt", json={"patch": {"name": {"x": 1}}}).status_code == 422

    c.delete(f"/api/grbl/{mid}/tweaks")
    assert main.MACHINES[mid].bed["x"] == 400


def test_api_rejects_non_grbl_machines():
    c = TestClient(main.app)
    assert c.get("/api/grbl/xtool_d1pro").status_code == 422
    assert c.get("/api/grbl/commarker_b4_mopa").status_code == 422
    assert c.get("/api/grbl/genmitsu_3018_rex").status_code == 200


def test_laser_send_uses_saved_port(monkeypatch):
    """Prima della 0.7 l'invio leggeva la porta solo dal profilo (sempre vuota)."""
    from app.services.connections import store as conn_store
    from app.services.cnc import grbl_stream
    conn_store.save_config("sculpfun_s30_pro_max", {"type": "usb", "port": "COM7", "baud": 115200})
    seen = {}
    monkeypatch.setattr(grbl_stream, "start", lambda mid, port, baud, g: seen.update(port=port))
    m = main._effective_machine("sculpfun_s30_pro_max")
    main.laser_machine.send_gcode(m, "G0 X1\n", dry_run=False)
    assert seen["port"] == "COM7"


def test_outcomes_api():
    c = TestClient(main.app)
    assert c.post("/api/outcomes", json={"process": "laser", "machine_id": "sculpfun_s30_pro_max",
                                         "rating": "ottimo"}).status_code == 422
    r = c.post("/api/outcomes", json={"process": "laser", "machine_id": "sculpfun_s30_pro_max",
                                      "rating": "bene", "note": "taglio pulito", "what": "portachiavi"})
    assert r.status_code == 201 and r.json()["machine"] == "Sculpfun S30 Pro Max"
    out = c.get("/api/outcomes?machine_id=sculpfun_s30_pro_max").json()
    assert out["summary"] == {"bene": 1, "cosi_cosi": 0, "male": 0}
    assert out["items"][0]["note"] == "taglio pulito"
    assert len(outcomes.load()) == 1


def test_api_wrong_port_is_not_saved(monkeypatch):
    def boom(port, baud=115200, opener=None, wait_banner=2.5):
        raise OSError("could not open port")

    monkeypatch.setattr(grbl_setup, "probe", boom)
    c = TestClient(main.app)
    r = c.post("/api/grbl/sculpfun_s30_pro_max/connect", json={"port": "COM250"}).json()
    assert r["ok"] is False and "LightBurn" in r["detail"]
    assert c.get("/api/grbl/sculpfun_s30_pro_max").json()["port"] is None
    assert "sculpfun_s30_pro_max" not in c.get("/api/my-machines").json()["ids"]
