"""Controlli prima di usare una macchina (services/readiness.py, 2026-12-13)."""

from fastapi.testclient import TestClient

from app import config, main
from app.services import readiness as rd
from app.services.fdm import calibration as c


def _ids(r):
    return {i["id"]: i["status"] for i in r["items"]}


def test_stampa_3d_calibrazioni_per_filamento(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONNECTIONS_CONFIG_PATH", tmp_path / "connections.json")
    mid = "bambu_lab_a1_mini"
    with TestClient(main.app) as client:
        r = client.get(f"/api/readiness/{mid}").json()
        st = _ids(r)
        assert st["collega"] == "todo" and st["temperatura"] == "todo" and st["supporti"] == "todo"
        assert r["filament"] and r["done"] == 0
        # la prova dei supporti salvata per QUEL filamento si vede subito
        c.save(mid, r["filament"], {"support_top_z": 0.14, "temperature": 215.0})
        r2 = client.get(f"/api/readiness/{mid}").json()
        st2 = _ids(r2)
        assert st2["supporti"] == "done" and st2["temperatura"] == "done" and r2["done"] == 2
        # con un altro filamento no
        other = next(f for f in main._fdm_presets(main.MACHINES[mid])["filament"] if f != r["filament"])
        assert _ids(client.get(f"/api/readiness/{mid}", params={"filament_preset": other}).json())["supporti"] == "todo"
        # gli incastri si segnano anche se erano già giusti (correzione 0)
        assert client.post("/api/fdm/calibration/joints",
                           json={"machine_id": mid, "answers": {"pins": 0}}).status_code == 200
        assert _ids(client.get(f"/api/readiness/{mid}").json())["incastri"] == "done"
        # le calibrazioni non si segnano a mano
        assert client.post(f"/api/readiness/{mid}/supporti", json={"done": True}).status_code == 422


def test_laser_e_cnc_controlli_a_mano(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONNECTIONS_CONFIG_PATH", tmp_path / "connections.json")
    with TestClient(main.app) as client:
        r = client.get("/api/readiness/sculpfun_s30_pro_max").json()
        assert list(_ids(r)) == ["collega", "occhiali", "impostazioni", "fuoco", "prova"]
        assert r["total"] == 5 and r["done"] == 0
        r = client.post("/api/readiness/sculpfun_s30_pro_max/fuoco", json={"done": True}).json()
        assert _ids(r)["fuoco"] == "done" and r["done"] == 1
        assert next(i for i in r["items"] if i["id"] == "fuoco")["done_on"]
        r = client.post("/api/readiness/sculpfun_s30_pro_max/fuoco", json={"done": False}).json()
        assert _ids(r)["fuoco"] == "todo"
        # laser col programma del produttore: il collegamento non serve
        assert _ids(client.get("/api/readiness/xtool_f1").json())["collega"] == "na"
        r = client.get("/api/readiness/genmitsu_3018_rex").json()
        st = _ids(r)
        assert {"sicurezza", "impostazioni", "prime_mosse", "taglio_prova", "spianatura"} <= set(st)
        spian = next(i for i in r["items"] if i["id"] == "spianatura")
        assert spian["optional"] and r["total"] == 5     # la facoltativa non conta
        assert client.get("/api/readiness/non_esiste").status_code == 404
        assert client.post("/api/readiness/genmitsu_3018_rex/boh", json={"done": True}).status_code == 422


def test_collegamento_usb_e_impostazioni_grbl(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONNECTIONS_CONFIG_PATH", tmp_path / "connections.json")
    from app.services.connections import store
    mid = "sculpfun_s30_pro_max"
    assert _ids(main._readiness_for(mid))["collega"] == "todo"
    store.save_config(mid, {"type": "usb", "port": "COM5", "baud": 115200})
    assert _ids(main._readiness_for(mid))["collega"] == "done"
    rd.mark(mid, "impostazioni", True)
    assert _ids(main._readiness_for(mid))["impostazioni"] == "done"
    rd.mark(mid, "impostazioni", False)
    assert _ids(main._readiness_for(mid))["impostazioni"] == "todo"
