"""Bobine gestite da FabCompass, Spoolman facoltativo (2026-11-22)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import app
from app.services import spoolman as spoolman_svc
from app.services import spools


def _run(coro):
    return asyncio.run(coro)


def test_locale_aggiungi_scala_modifica_elimina():
    s = spools.add_local({"material": "PLA", "initial_g": 1000, "color": "1A9E59",
                          "price_eur": 20, "vendor": " Sunlu "})
    assert s["id"].startswith("s_") and s["color"] == "#1a9e59" and s["vendor"] == "Sunlu"
    assert s["remaining_g"] == 1000 and s["used_g"] == 0
    assert spools.price_per_kg(s) == 20.0
    s = spools.use_local(s["id"], 180.5)
    assert s["remaining_g"] == 819.5 and s["used_g"] == 180.5
    # non va sotto zero
    s = spools.use_local(s["id"], 5000)
    assert s["remaining_g"] == 0
    # pesata: rimasti piu' degli iniziali -> iniziali alzati
    s = spools.update_local(s["id"], {"remaining_g": 1200, "location": "", "name": None})
    assert s["initial_g"] == 1200 and s["location"] is None and s["name"] is None
    spools.delete_local(s["id"])
    assert spools.list_spools() == []


def test_dati_non_validi():
    with pytest.raises(spools.SpoolsError):
        spools.add_local({"initial_g": 1000})
    with pytest.raises(spools.SpoolsError):
        spools.add_local({"material": "PLA", "initial_g": 0})
    with pytest.raises(spools.SpoolsError):
        spools.add_local({"material": "PLA", "initial_g": 1000, "color": "verde"})
    with pytest.raises(spools.SpoolsError) as e:
        spools.use_local("s_nessuna", 10)
    assert e.value.status == 404


def test_merge_spoolman_aggiunge_aggiorna_archivia():
    sm = [
        {"id": 1, "name": "PLA Nero", "material": "PLA", "color": "#1A1A1A", "remaining_g": 800.0,
         "used_g": 200.0, "archived": False, "initial_g": 1000.0},
        {"id": 2, "material": "PETG", "color": "#00FF00", "remaining_g": 500.0, "archived": True},
    ]
    assert spools.merge_spoolman(sm) == {"added": 1, "updated": 0}  # l'archiviata non entra
    [s] = spools.list_spools()
    assert s["spoolman_id"] == 1 and s["remaining_g"] == 800 and s["used_g"] == 200
    sm[0]["remaining_g"] = 650.0
    assert spools.merge_spoolman(sm)["updated"] == 1
    assert spools.list_spools()[0]["remaining_g"] == 650
    # sparita da Spoolman -> archiviata (non cancellata)
    spools.merge_spoolman([])
    assert spools.list_spools() == [] and len(spools.list_spools(include_archived=True)) == 1


class _FakeSM:
    calls: list = []
    fail = False

    def __init__(self, url):
        pass

    async def spools(self, allow_archived=False):
        return []

    async def create_spool(self, **kw):
        if _FakeSM.fail:
            raise spoolman_svc.SpoolmanError("Spoolman non risponde")
        _FakeSM.calls.append(("create", kw["material"]))
        return {"id": 42}

    async def use(self, spool_id, grams=None, length_mm=None):
        if _FakeSM.fail:
            raise spoolman_svc.SpoolmanError("Spoolman non risponde")
        _FakeSM.calls.append(("use", spool_id, grams))
        return {}

    async def patch(self, spool_id, **fields):
        if _FakeSM.fail:
            raise spoolman_svc.SpoolmanError("Spoolman non risponde")
        _FakeSM.calls.append(("patch", spool_id, fields))
        return {}


@pytest.fixture
def fake_spoolman(monkeypatch):
    config.SPOOLMAN_CONFIG_PATH.write_text('{"url": "http://host:7912"}', encoding="utf-8")
    _FakeSM.calls = []
    _FakeSM.fail = False
    monkeypatch.setattr(spoolman_svc, "SpoolmanClient", _FakeSM)
    return _FakeSM


def test_con_spoolman_crea_scala_elimina(fake_spoolman):
    r = _run(spools.add({"material": "PLA", "initial_g": 1000, "price_eur": 18}))
    s = r["spool"]
    assert r["warning"] is None and s["spoolman_id"] == 42
    assert ("create", "PLA") in fake_spoolman.calls
    assert ("patch", 42, {"price": 18.0}) in fake_spoolman.calls
    _run(spools.use(s["id"], 30))
    assert ("use", 42, 30) in fake_spoolman.calls
    assert spools.get(s["id"])["remaining_g"] == 970
    # Spoolman giu': grammi NON scalati nemmeno in locale (502)
    fake_spoolman.fail = True
    with pytest.raises(spools.SpoolsError) as e:
        _run(spools.use(s["id"], 30))
    assert e.value.status == 502 and spools.get(s["id"])["remaining_g"] == 970
    fake_spoolman.fail = False
    _run(spools.delete(s["id"]))
    assert ("patch", 42, {"archived": True}) in fake_spoolman.calls


def test_spoolman_giu_salva_solo_in_orcaforge(fake_spoolman):
    fake_spoolman.fail = True
    r = _run(spools.add({"material": "PETG", "initial_g": 1000}))
    assert r["spool"]["spoolman_id"] is None and "solo in FabCompass" in r["warning"]
    # una bobina NON collegata si scala anche con Spoolman giu'
    assert _run(spools.use(r["spool"]["id"], 10))["remaining_g"] == 990


def test_abbina_slot_stampante():
    a = spools.add_local({"material": "PLA Silk", "initial_g": 1000, "color": "#101010", "name": "Nero seta"})
    b = spools.add_local({"material": "PLA", "initial_g": 1000, "color": "#F0F0F0"})
    spools.add_local({"material": "PETG", "initial_g": 1000, "color": "#111111"})
    slots = [
        {"slot": 0, "type": "PLA", "color": "#000000"},
        {"slot": 1, "type": "PLA", "color": "#FFFFFF"},
        {"slot": 2, "type": "PLA", "color": "#FF0000"},   # nessun PLA rosso
        {"slot": 3, "type": "ABS", "color": "#000000"},   # nessun ABS
    ]
    m = spools.match_slots(slots, spools.list_spools())
    assert m[0]["spool_id"] == a["id"] and m[0]["match"] == "sicura"
    assert m[1]["spool_id"] == b["id"]
    assert m[2]["spool_id"] is None and m[3]["spool_id"] is None


def test_endpoint_bobine():
    c = TestClient(app)
    r = c.get("/api/spools")
    assert r.status_code == 200 and r.json() == {"spools": [], "spoolman": {"configured": False}}
    r = c.post("/api/spools", json={"material": "PLA", "initial_g": 1000, "price_eur": 25, "color": "#ff0000"})
    assert r.status_code == 200
    sid = r.json()["spool"]["id"]
    assert r.json()["spool"]["price_per_kg"] == 25.0
    assert c.post(f"/api/spools/{sid}/use", json={"grams": 100}).json()["spool"]["remaining_g"] == 900
    assert c.patch(f"/api/spools/{sid}", json={"location": "Scaffale B"}).json()["spool"]["location"] == "Scaffale B"
    assert c.post(f"/api/spools/{sid}/td", json={"td": 1.6}).json()["spool"]["td"] == 1.6
    assert c.post("/api/spools", json={"material": ""}).status_code == 422
    assert c.post("/api/spools/s_x/use", json={"grams": 1}).status_code == 404
    assert c.delete(f"/api/spools/{sid}").json() == {"ok": True}
    assert c.get("/api/spools").json()["spools"] == []


def test_bobine_uguali_su_slot_diversi():
    a = spools.add_local({"material": "PETG", "initial_g": 1000, "color": "#FFFFFF"})
    b = spools.add_local({"material": "PETG", "initial_g": 1000, "color": "#FFFFFF"})
    m = spools.match_slots([{"slot": 0, "type": "PETG", "color": "#FFFFFF"},
                            {"slot": 1, "type": "PETG", "color": "#FFFFFF"}], spools.list_spools())
    assert {m[0]["spool_id"], m[1]["spool_id"]} == {a["id"], b["id"]}
