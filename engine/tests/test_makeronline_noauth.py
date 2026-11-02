"""MakerOnline: ricerca e dettaglio ANONIMI anche con un token salvato.

Regressione: la ricerca inviava il token; se scaduto/errato l'API risponde
401 e MakerOnline spariva dai risultati (prima funzionava). Il token deve
servire solo al download diretto."""

import asyncio

import httpx

from app.services import credentials
from app.services.sites import makeronline


def _auth_seen(handler_result):
    return handler_result


def _run_with_token(monkeypatch, fn):
    # token salvato (anche scaduto): NON deve finire nelle richieste di
    # ricerca/dettaglio
    monkeypatch.setattr(credentials, "get", lambda name: "token_qualsiasi")
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "data": {"data": []}})
        return httpx.Response(200, json={"code": 0, "data": {
            "id": 1, "title": "x", "file_list": []}})

    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await fn(c)
        return seen

    return asyncio.run(main())


def test_ricerca_non_invia_il_token(monkeypatch):
    seen = _run_with_token(monkeypatch, lambda c: makeronline.search("gear", client=c))
    assert seen["auth"] is None


def test_dettaglio_non_invia_il_token(monkeypatch):
    seen = _run_with_token(monkeypatch, lambda c: makeronline.detail(1, client=c))
    assert seen["auth"] is None
