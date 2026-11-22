"""Account portali: credenziali personali (Thingiverse, MakerOnline).

Il conftest isola config.CREDENTIALS_PATH in tmp: nessuna credenziale
reale dell'utente viene letta o scritta.
"""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config
from app import main as main_mod
from app.services import credentials as creds
from app.services.sites import makeronline as sites_makeronline
from app.services.sites import thingiverse as sites_thingiverse
from app.services.sites.base import SiteError


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.delenv("ORCAFORGE_THINGIVERSE_KEY", raising=False)
    monkeypatch.delenv("ORCAFORGE_MO_TOKEN", raising=False)
    with TestClient(main_mod.app) as c:
        yield c


def _status(client):
    return {c["name"]: c for c in client.get("/api/credentials").json()["credentials"]}


def test_salva_maschera_e_rimuove(client):
    st = _status(client)
    assert st["thingiverse_key"] == {"name": "thingiverse_key", "configured": False,
                                     "source": None, "masked": None}
    r = client.post("/api/credentials/thingiverse_key", json={"value": "  abcdef123456789  "})
    assert r.status_code == 200
    assert r.json() == {"name": "thingiverse_key", "configured": True, "source": "app",
                        "masked": "•••••••••••6789"}
    # mai in chiaro nelle risposte, salvata ripulita nel profilo
    assert "abcdef" not in client.get("/api/credentials").text
    assert json.loads(config.CREDENTIALS_PATH.read_text()) == {"thingiverse_key": "abcdef123456789"}
    assert creds.get("thingiverse_key") == "abcdef123456789"
    # value vuoto = rimuove
    client.post("/api/credentials/thingiverse_key", json={"value": ""})
    assert _status(client)["thingiverse_key"]["configured"] is False
    assert client.post("/api/credentials/boh", json={"value": "x"}).status_code == 404


def test_precedenza_app_poi_variabile_ambiente(client, monkeypatch):
    monkeypatch.setenv("ORCAFORGE_MO_TOKEN", "DA_ENV_1234")
    assert _status(client)["makeronline_token"]["source"] == "env"
    assert creds.get("makeronline_token") == "DA_ENV_1234"
    client.post("/api/credentials/makeronline_token", json={"value": "DALLAPP_9999"})
    assert _status(client)["makeronline_token"]["source"] == "app"
    assert creds.get("makeronline_token") == "DALLAPP_9999"
    # header usato davvero dall'adapter
    assert sites_makeronline._auth_headers() == {"Authorization": "Bearer DALLAPP_9999"}


def test_verifica_endpoint(client, monkeypatch):
    seen = []

    async def ok(value, client=None):
        seen.append(value)

    async def ko(value, client=None):
        raise SiteError("chiave rifiutata", status=401)

    monkeypatch.setattr(sites_thingiverse, "verify_key", ok)
    r = client.post("/api/credentials/thingiverse_key/test", json={"value": "NUOVA"})
    assert r.json() == {"ok": True, "detail": None} and seen == ["NUOVA"]
    # senza value usa quella salvata
    client.post("/api/credentials/thingiverse_key", json={"value": "SALVATA"})
    client.post("/api/credentials/thingiverse_key/test", json={})
    assert seen[-1] == "SALVATA"

    monkeypatch.setattr(sites_thingiverse, "verify_key", ko)
    r = client.post("/api/credentials/thingiverse_key/test", json={"value": "X"})
    assert r.json() == {"ok": False, "detail": "chiave rifiutata", "unverified": False}

    # 2026-11-22: verifica bloccata dall'anti-bot -> unverified (la UI offre "Salva comunque")
    async def blocked(value, client=None):
        raise SiteError("bloccato da Cloudflare", status=403, blocked=True)

    monkeypatch.setattr(sites_thingiverse, "verify_key", blocked)
    r = client.post("/api/credentials/thingiverse_key/test", json={"value": "X"})
    assert r.json()["ok"] is False and r.json()["unverified"] is True

    r = client.post("/api/credentials/makeronline_token/test", json={})
    assert r.json()["ok"] is False and "inserisci" in r.json()["detail"]


def test_thingiverse_verify_key_messaggio():
    def handler(request):
        assert request.headers["authorization"] == "Bearer SBAGLIATA"
        return httpx.Response(401, json={"error": "Unauthorized"})

    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await sites_thingiverse.verify_key("SBAGLIATA", client=c)

    with pytest.raises(SiteError, match="App Token"):
        asyncio.run(main())


def test_thingiverse_verify_key_cloudflare_non_incolpa_la_chiave():
    """La sfida anti-bot di Cloudflare (403 "Just a moment...") non e' un
    rifiuto della chiave: il messaggio deve dirlo chiaramente."""
    def handler(request):
        return httpx.Response(
            403,
            headers={"server": "cloudflare", "cf-mitigated": "challenge"},
            text="<!DOCTYPE html><html><head><title>Just a moment...</title>",
        )

    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await sites_thingiverse.verify_key("BUONA", client=c)

    with pytest.raises(SiteError) as info:
        asyncio.run(main())
    assert info.value.blocked is True
    assert "Cloudflare" in info.value.detail
    assert "App Token" not in info.value.detail


def test_makeronline_verify_token(monkeypatch):
    async def fake_search(q, limit=20, client=None):
        return [{"id": "52003"}]

    async def fake_detail(rid, client=None):
        return {"files": [{"id": "154233", "name": "Box.stl"}]}

    monkeypatch.setattr(sites_makeronline, "search", fake_search)
    monkeypatch.setattr(sites_makeronline, "detail", fake_detail)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/file/get-download-url")
        assert json.loads(request.content) == {"id": 154233}
        if request.headers.get("authorization") == "Bearer BUONO":
            return httpx.Response(200, json={"code": 0, "data": {"url": "https://x/y.stl"}})
        return httpx.Response(401, json={"message": "unauthorized"})

    async def run(token):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await sites_makeronline.verify_token(token, client=c)

    asyncio.run(run("BUONO"))
    with pytest.raises(SiteError, match="scaduto"):
        asyncio.run(run("SCADUTO"))
