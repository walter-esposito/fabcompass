"""Generatori FDM (2026-11-23): il profilo filamento (PLA, PETG...) si
sceglie PRIMA di preparare e arriva allo slicer, come nella pagina Stampa 3D."""

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def captured(monkeypatch):
    seen = {}

    async def fake_run(job_id, dest, machine, overrides=None):
        seen["overrides"] = overrides

    monkeypatch.setattr(main, "_run_fdm_job", fake_run)
    monkeypatch.setattr(main, "_fdm_presets", lambda machine: {
        "available": True, "process": ["0.20mm Standard"],
        "filament": ["Generic PLA", "Generic PETG"],
        "default_process": "0.20mm Standard", "default_filament": "Generic PLA"})
    return seen


def test_idee_con_filamento_scelto(captured):
    c = TestClient(main.app)
    r = c.post("/api/fdm/retro/job", json={"kind": "neon", "machine_id": "bambu_lab_a1_mini",
                                          "filament_preset": "Generic PETG"})
    assert r.status_code in (200, 202), r.text
    assert captured["overrides"]["filament_preset"] == "Generic PETG"
    assert r.json()["process_overrides"]["filament_preset"] == "Generic PETG"


def test_senza_scelta_resta_il_predefinito(captured):
    c = TestClient(main.app)
    r = c.post("/api/fdm/qr/job", json={"text": "ciao", "machine_id": "bambu_lab_a1_mini"})
    assert r.status_code in (200, 202), r.text
    assert not (captured["overrides"] or {}).get("filament_preset")


def test_profilo_non_compatibile(captured):
    c = TestClient(main.app)
    r = c.post("/api/fdm/retro/job", json={"kind": "neon", "machine_id": "bambu_lab_a1_mini",
                                          "filament_preset": "Profilo Inventato"})
    assert r.status_code == 422 and "non compatibile" in r.json()["detail"]
