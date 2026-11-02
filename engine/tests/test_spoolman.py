"""Integrazione Spoolman: client (health/info/spools/use) + endpoint API.
Shape verificata sull'OpenAPI ufficiale (base /api/v1, senza auth)."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config
from app import main as main_mod
from app.services import spoolman as sp


SPOOL = {
    "id": 3, "remaining_weight": 742.5, "used_weight": 257.5,
    "remaining_length": 245000.0, "location": "Scaffale A", "archived": False,
    "comment": "",
    "filament": {"name": "PLA Nero", "material": "PLA", "color_hex": "1A1A1A",
                 "density": 1.24, "diameter": 1.75, "vendor": {"name": "Prusament"}},
}


def _run(handler, fn):
    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await fn(sp.SpoolmanClient("http://host:7912", client=c))
    return asyncio.run(main())


def test_normalize_url():
    assert sp._normalize_url("host:7912") == "http://host:7912"
    assert sp._normalize_url("http://host:7912/api/v1/") == "http://host:7912"
    assert sp._normalize_url("https://s.lan/") == "https://s.lan"


def test_spools_normalizzate():
    def handler(req):
        assert req.url.path == "/api/v1/spool"
        assert req.url.params.get("allow_archived") == "false"
        return httpx.Response(200, json=[SPOOL])

    out = _run(handler, lambda c: c.spools())
    assert out == [{
        "id": 3, "name": "PLA Nero", "material": "PLA", "color": "#1A1A1A",
        "vendor": "Prusament", "remaining_g": 742.5, "used_g": 257.5,
        "remaining_mm": 245000.0, "location": "Scaffale A", "archived": False,
        "comment": "",
    }]


def test_use_invia_i_grammi():
    seen = {}

    def handler(req):
        seen["path"] = req.url.path
        seen["body"] = json.loads(req.content)
        s = dict(SPOOL); s["remaining_weight"] = 722.5; s["used_weight"] = 277.5
        return httpx.Response(200, json=s)

    out = _run(handler, lambda c: c.use(3, grams=20.0))
    assert seen["path"] == "/api/v1/spool/3/use" and seen["body"] == {"use_weight": 20.0}
    assert out["remaining_g"] == 722.5


def test_use_senza_valori_errore():
    with pytest.raises(sp.SpoolmanError, match="grammi o i mm"):
        _run(lambda req: httpx.Response(200, json=SPOOL), lambda c: c.use(3))


def test_health_false_se_non_healthy():
    assert _run(lambda req: httpx.Response(500, text="x"), lambda c: c.health()) is False


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SPOOLMAN_CONFIG_PATH", tmp_path / "spoolman.json")
    with TestClient(main_mod.app) as c:
        yield c


def test_api_config_e_spools(client, monkeypatch):
    # non configurato
    assert client.get("/api/spoolman/config").json() == {"url": "", "configured": False}
    assert client.get("/api/spoolman/spools").status_code == 409

    # salva URL: l'engine prova /info
    async def fake_info(self):
        return {"version": "0.22.1"}

    monkeypatch.setattr(sp.SpoolmanClient, "info", fake_info)
    r = client.post("/api/spoolman/config", json={"url": "http://host:7912/api/v1"})
    assert r.json()["ok"] is True and r.json()["url"] == "http://host:7912"
    assert r.json()["version"] == "0.22.1"

    async def fake_spools(self, allow_archived=False):
        return [sp._normalize_spool(SPOOL)]

    monkeypatch.setattr(sp.SpoolmanClient, "spools", fake_spools)
    sr = client.get("/api/spoolman/spools").json()
    assert sr["spools"][0]["name"] == "PLA Nero"


def test_create_spool_crea_vendor_filament_spool():
    calls = []

    def handler(req):
        p = req.url.path
        calls.append((req.method, p))
        import json as _j
        if p == "/api/v1/vendor" and req.method == "GET":
            return httpx.Response(200, json=[{"id": 5, "name": "Prusament"}])
        if p == "/api/v1/vendor" and req.method == "POST":
            return httpx.Response(200, json={"id": 9, "name": _j.loads(req.content)["name"]})
        if p == "/api/v1/filament":
            body = _j.loads(req.content)
            assert body["material"] == "PETG" and body["density"] == 1.27
            assert body["diameter"] == 1.75 and body["color_hex"] == "2D9E59"
            assert body["vendor_id"] == 9 and body["weight"] == 1000
            return httpx.Response(200, json={"id": 7})
        if p == "/api/v1/spool":
            body = _j.loads(req.content)
            assert body == {"filament_id": 7, "initial_weight": 1000.0}
            s = dict(SPOOL); s["id"] = 7
            return httpx.Response(200, json=s)
        return httpx.Response(404)

    out = _run(handler, lambda c: c.create_spool(
        material="PETG", weight_g=1000, color="#2D9E59", vendor="Esun"))
    assert out["id"] == 7
    assert ("POST", "/api/v1/vendor") in calls  # "Esun" non c'era -> creato


def test_create_spool_valida():
    import pytest as _p
    with _p.raises(sp.SpoolmanError, match="materiale"):
        _run(lambda req: httpx.Response(200, json={}), lambda c: c.create_spool(material="", weight_g=1000))
    with _p.raises(sp.SpoolmanError, match="grammi"):
        _run(lambda req: httpx.Response(200, json={}), lambda c: c.create_spool(material="PLA", weight_g=0))


def test_densita_per_materiale():
    assert sp._density_for("PLA Silk") == 1.24
    assert sp._density_for("PETG") == 1.27
    assert sp._density_for("Generic ABS") == 1.04
    assert sp._density_for("sconosciuto") == 1.24
