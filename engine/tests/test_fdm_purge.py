"""Spurgo al cambio colore: scelta per stampante (torre / riempimento / nessuna)."""

from fastapi.testclient import TestClient

from app import main as main_mod
from app.models import MachineProfile
from app.services.fdm import purge, slicer


def test_di_serie_torre_e_scelta_salvata():
    assert purge.get("snapmaker_u1") == "torre"
    purge.set_mode("snapmaker_u1", "nessuna")
    assert purge.get("snapmaker_u1") == "nessuna"
    assert purge.get("altra") == "torre"
    assert purge.process_keys("nessuna") == {"enable_prime_tower": "0"}
    assert purge.process_keys("riempimento")["flush_into_infill"] == "1"
    assert purge.process_keys("torre") == {}


def test_valore_sbagliato():
    import pytest
    with pytest.raises(ValueError):
        purge.set_mode("snapmaker_u1", "boh")


def test_api():
    c = TestClient(main_mod.app)
    assert c.get("/api/fdm/machines/snapmaker_u1/purge").json()["mode"] == "torre"
    r = c.post("/api/fdm/machines/snapmaker_u1/purge", json={"mode": "riempimento"})
    assert r.status_code == 200 and r.json()["mode"] == "riempimento"
    assert c.get("/api/fdm/machines/snapmaker_u1/purge").json()["mode"] == "riempimento"
    assert c.post("/api/fdm/machines/snapmaker_u1/purge", json={"mode": "x"}).status_code == 422
    assert c.get("/api/fdm/machines/nessuna_macchina/purge").status_code == 404
