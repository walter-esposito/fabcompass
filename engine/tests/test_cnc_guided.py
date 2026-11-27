"""Lavoro guidato con la Z1 (2026-11-27): cambio utensile (M6 T), zero Z
con la sonda (G38.2 + G10 L20), prova in aria. Simulatore fedele a quanto
documentato da makera-z1-pendant e openspindle (stato Tool, |T:|,
Continua = M490.2)."""

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.cnc import aircut, machine
from z1_sim import Z1Sim


def _mac(sim):
    return {"id": "makera_z1pro", "gcode_dialect": "smoothieware",
            "connection": {"host": "127.0.0.1", "port": sim.port}}


@pytest.fixture()
def sim():
    s = Z1Sim(soft_limits=True, start_mpos=(-100.0, -100.0, -20.0))
    s.start()
    yield s
    s.stop()


def test_cambio_alla_sonda_aspetta_continua(sim):
    st = machine.machine_tool_change(_mac(sim), 0)
    assert st["state"] == "Tool" and st["tool"][0] == -1 and st["tool"][2] == 0
    assert "M6 T0" in sim.commands_seen
    st = machine.machine_confirm_tool(_mac(sim))
    st = machine.machine_status(_mac(sim)) if hasattr(machine, "machine_status") else st
    assert sim._tool == 0


def test_stesso_utensile_prima_si_dimentica(sim):
    machine.machine_tool_change(_mac(sim), 1)      # la sim parte con T1
    seen = sim.commands_seen
    assert seen.index("M493.2 T-1") < seen.index("M6 T1")


def test_zero_z_con_la_sonda(sim):
    sim._tool = 0
    sim.probe_surface_mz = -45.0
    st = machine.machine_probe_z(_mac(sim), 40.0, 150.0)
    # origine Z = superficie (la sim si ferma 0,02 mm dopo il contatto):
    # dopo la risalita di 5 mm la sonda e' a Z+5,02
    assert st["wpos"][2] == pytest.approx(5.02, abs=1e-3)
    assert st["probe_mz"] == pytest.approx(-45.0)
    assert st["state"] == "Idle"


def test_sonda_che_non_tocca_non_cambia_lorigine(sim):
    sim._tool = 0
    sim.probe_surface_mz = None
    with pytest.raises(RuntimeError, match="non ha toccato"):
        machine.machine_probe_z(_mac(sim), 20.0, 150.0)
    assert not any("G10" in c for c in sim.commands_seen)


def test_tastare_senza_sonda_rifiutato(sim):
    sim._tool = 1
    with pytest.raises(RuntimeError, match="sonda"):
        machine.machine_probe_z(_mac(sim), 20.0, 150.0)
    assert not any("G38" in c for c in sim.commands_seen)


def test_tastatura_non_oltre_la_corsa(sim):
    sim._tool = 0
    sim._mpos[2] = -101.0
    with pytest.raises(ValueError, match="fondo"):
        machine.machine_probe_z(_mac(sim), 30.0, 150.0)


def test_prova_in_aria():
    g = "\n".join(["G21", "G90", "M3 S10000", "G0 Z5", "G0 X10 Y10", "G1 Z-1.5 F300",
                   "G1 X20 Y10 Z-1.5 F1000", "G53 G0 Z-2", "M5", "M30"])
    out = aircut.air_gcode(g, 10).splitlines()
    assert "M3 S10000" not in out and "M30" in out
    assert "G0 Z15" in out and "G1 Z8.5 F300" in out and "G1 X20 Y10 Z8.5 F1000" in out
    assert "G53 G0 Z-2" in out and "M5" in out
    assert all(len(l) <= 63 for l in out)


def test_api_prova_in_aria(tmp_path):
    from app.models import Job, JobStatus, Process
    gfile = tmp_path / "x.nc"
    gfile.write_text("G21\nM3 S9000\nG0 Z5\nG1 Z-2 F200\nM5\nM30\n", encoding="utf-8")
    job = Job(id="guid0001", name="prova.dxf", process=Process.CNC, design_file="x",
              machine_id="makera_z1pro", status=JobStatus.READY, gcode_path=str(gfile))
    main_mod._JOBS[job.id] = job
    try:
        r = TestClient(main_mod.app).post(f"/api/cnc/jobs/{job.id}/aircut?lift=12")
        assert r.status_code == 201
        new = main_mod._JOBS[r.json()["id"]]
        text = open(new.gcode_path, encoding="utf-8").read()
        assert "G0 Z17" in text and "M3 S9000" not in text and new.name == "aria-prova.dxf"
        assert TestClient(main_mod.app).post(f"/api/cnc/jobs/{job.id}/aircut?lift=99").status_code == 422
    finally:
        main_mod._JOBS.pop(job.id, None)
