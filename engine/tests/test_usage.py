"""Ore di stampa e filamento per stampante (2026-12-27)."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import usage as U
from app.services.connections.bambu_lan import normalize_report
from app.services.connections.moonraker import MoonrakerClient

M = "bambu_lab_a1_mini"


def _p(p, file="gufo_1a2b3c4d", state="printing"):
    return {"state": state, "progress": p, "file": file}


DONE = {"state": "idle", "progress": 1.0, "detail": "stampa completata"}


def test_una_stampa_intera():
    U.sent(M, "gufo_1a2b3c4d.gcode.3mf", [20.0, 5.0])
    for k in range(61):
        U.observe(M, _p(k / 60), now=1000 + 60 * k)
    t = U.totals(M)
    assert t["hours"] == 1.0 and t["kg"] == 0.025      # a fine corsa conta gia'
    U.observe(M, DONE, now=1000 + 61 * 60)
    U.observe(M, DONE, now=1000 + 90 * 60)
    t = U.totals(M)
    assert t["hours"] == pytest.approx(61 / 60, abs=0.01) and t["kg"] == 0.025 and t["unknown"] == 0
    assert U._load()[M]["jobs"] == 1


def test_annullata_conta_solo_il_fatto():
    U.sent(M, "a.gcode", [100.0])
    U.observe(M, _p(0.0, "a"), now=0)
    U.observe(M, _p(0.3, "a"), now=60)
    U.observe(M, _p(0.3, "a", "cancelling"), now=100)
    U.observe(M, {"state": "idle"}, now=120)
    assert U.totals(M)["kg"] == 0.03


def test_la_pausa_non_conta():
    U.observe(M, _p(0.1), now=0)
    U.observe(M, _p(0.1, state="paused"), now=60)
    U.observe(M, _p(0.1, state="paused"), now=36000)
    U.observe(M, _p(0.1), now=36060)
    U.observe(M, _p(0.2), now=36120)
    assert U.totals(M)["hours"] == pytest.approx(60 / 3600, abs=0.02)


def test_rete_caduta_non_chiude_e_file_sconosciuto():
    U.observe(M, _p(0.1, "x"), now=0)
    U.observe(M, {"state": "offline"}, now=60)
    U.observe(M, _p(0.2, "x"), now=600)
    U.observe(M, DONE, now=660)
    t = U.totals(M)
    assert t["unknown"] == 1 and t["kg"] == 0 and t["hours"] == pytest.approx(660 / 3600, abs=0.01)


def test_motore_spento_mentre_finiva():
    U.observe(M, _p(0.0), now=0)
    U.observe(M, _p(0.5), now=3600)
    U.observe(M, DONE, now=3600 * 48)                # ne mancava circa un'ora, non due giorni
    assert U.totals(M)["hours"] == pytest.approx(2.0, abs=0.01)


def test_due_stampe_di_fila():
    U.sent(M, "a.gcode", [10.0])
    U.observe(M, _p(0.9, "a"), now=0)
    U.observe(M, _p(1.0, "a"), now=60)
    U.observe(M, _p(0.0, "a"), now=120)
    U.observe(M, _p(1.0, "a"), now=180)
    U.observe(M, DONE, now=240)
    assert U._load()[M]["jobs"] == 2 and U.totals(M)["kg"] == 0.02


def test_il_cento_per_cento_della_stampa_prima():
    U.sent(M, "a.gcode", [10.0])
    for k, p in enumerate((1.0, 1.0, 0.0, 0.5)):
        U.observe(M, _p(p, "a"), now=60 * k)
    U.observe(M, DONE, now=300)
    assert U._load()[M]["jobs"] == 1 and U.totals(M)["kg"] == 0.01


def test_ferma_non_scrive_niente():
    U.observe(M, DONE, now=0)
    assert M not in U._load()


def test_valori_del_display_poi_continua():
    c = TestClient(main.app)
    r = c.post(f"/api/printers/{M}/usage", json={"hours": 500, "kg": 12.5}).json()
    assert (r["hours"], r["kg"], r["corrected"]) == (500, 12.5, True)
    U.sent(M, "a.gcode", [100.0])
    U.observe(M, _p(0.0, "a"), now=0)
    U.observe(M, _p(1.0, "a"), now=3600)
    U.observe(M, DONE, now=3600)
    assert (U.totals(M)["hours"], U.totals(M)["kg"]) == (501, 12.6)
    assert c.post(f"/api/printers/{M}/usage", json={"hours": -1}).status_code == 422


def _moon(handler):
    return MoonrakerClient("h", client=httpx.AsyncClient(base_url="http://h", transport=httpx.MockTransport(handler)))


def test_totali_della_u1():
    # risposta vera di una Snapmaker U1 (2026-12-27)
    def h(req):
        if req.url.path.endswith("totals"):
            return httpx.Response(200, json={"result": {"job_totals": {
                "total_print_time": 786673.6, "total_filament_used": 1195804.4}}})
        return httpx.Response(200, json={"result": {"jobs": [
            {"metadata": {"filament_weight_total": 27.56, "filament_total": 9239.46}}, {"metadata": {}}]}})
    t = asyncio.run(_moon(h).usage_totals())
    assert t["hours"] == 218.52 and t["kg"] == pytest.approx(3.567, abs=0.005)
    U.from_printer("snapmaker_u1", t)
    assert U.totals("snapmaker_u1")["source"] == "printer"


def test_klipper_senza_cronologia():
    assert asyncio.run(_moon(lambda r: httpx.Response(404)).usage_totals()) is None


def test_nome_della_stampa_bambu():
    st = normalize_report({"print": {"gcode_state": "RUNNING", "gcode_file": "/data/Metadata/plate_1.gcode",
                                     "subtask_name": "gufo_1a2b3c4d"}})
    assert st["file"] == "gufo_1a2b3c4d"


def test_usage_spenta_usa_gli_ultimi(monkeypatch):
    class Off:
        async def usage_totals(self):
            raise main.PrinterOfflineError("spenta")
    U.from_printer("snapmaker_u1", {"hours": 218.5, "kg": 3.57})
    monkeypatch.setattr(main, "_require_client", lambda m: Off())
    assert TestClient(main.app).get("/api/printers/snapmaker_u1/usage").json()["kg"] == 3.57


def test_lavoro_cnc_da_fabcompass(monkeypatch):
    from app.services.cnc import makera_play as MP
    st = {"phase": "running", "percent": 10, "name": "a.nc"}
    monkeypatch.setattr(MP, "active", lambda mid: st["phase"] != "idle")
    monkeypatch.setattr(MP, "state", lambda mid: st)
    run = lambda now: U.observe("makera_z1pro", main._local_run("makera_z1pro", "makera"), now=now)
    run(0)
    st["percent"] = 50
    run(60)
    st["phase"] = "tool"                      # aspetta la fresa: non e' lavoro
    run(70)
    run(1000)
    st.update(phase="running", percent=99)
    run(1010)
    run(1070)
    st["phase"] = "idle"
    run(1080)
    run(1090)
    r = TestClient(main.app).get("/api/printers/makera_z1pro/usage").json()
    assert r["jobs"] == 1 and r["source"] == "counted" and r["hours"] == pytest.approx(140 / 3600, abs=0.01)


def test_utensile_nel_riepilogo():
    from app.services import overview as O
    assert O.from_makera({"state": "Idle", "tool": (2, 0.0)})["tool"] == 2
    assert "tool" not in O.from_makera({"state": "Idle", "tool": (-1, 0.0)})
