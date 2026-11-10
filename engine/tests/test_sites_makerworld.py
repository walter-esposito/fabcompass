"""Adapter MakerWorld (makerworld.py): test OFFLINE.

Tutti i test usano httpx.MockTransport (nessun accesso di rete) e funzioni
sincrone che eseguono le coroutines con asyncio.run. API web pubblica
(https://makerworld.com/api/v1, header X-BBL-*), verificata live 2026-11-09:
- search: GET /api/v1/search-service/select/design2?keyword&offset&limit&
  orderBy=hotScore&designType={0|1} (0 = 3D -> kind 3d_model, 1 = Laser &
  Cut 2D -> kind laser_vector): i due designType girano in parallelo,
  risultati interleave round-robin troncati a limit, offset =
  (page-1)*limit per tipo; keywordBlock -> [] (mai errore); query vuota
  -> SiteError; un designType in errore -> risultato parziale, entrambi
  in errore -> SiteError.
- detail: GET /api/v1/design-service/design/{id}: files da
  designExtension.model_files (id = unikey, design_id, size, format; url
  firmata abbinata per stem da
  instances[].extention.extensionModelFileList[].modelFile); 404 ->
  SiteError(404); id non numerico -> ValueError senza rete.
- download_url(file): URL firmata gia' nel file -> restituita senza rete;
  senza token (cred makerworld_token) -> SiteError(401) SENZA chiamate di
  rete (offline-safe); con token 403 login -> SiteError(401); con token
  200 {"url"} -> url (header Cookie; design_id/unikey presi dal file).
- verify_token: token vuoto -> SiteError(401); raggiungibile -> ok (2
  richieste anonime, designType 0+1).
"""

import asyncio

import httpx
import pytest

from app.services.sites import makerworld as mw
from app.services.sites.base import SiteError

TOKEN = "MW_SESSION_TOKEN"


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_search_field_mapping():
    """designType 0 -> item normalizzato (mappatura campi, URL, download)."""
    def handler(request):
        assert request.url.host == "makerworld.com"
        assert request.url.path == "/api/v1/search-service/select/design2"
        assert request.headers.get("x-bbl-client-type") == "web"
        assert request.headers.get("x-bbl-client-name") == "MakerWorld"
        assert request.url.params["keyword"] == "clamp"
        assert request.url.params["limit"] == "10"
        assert request.url.params["offset"] == "0"
        assert request.url.params["orderBy"] == "hotScore"
        if request.url.params.get("designType") == "0":
            return httpx.Response(200, json={"total": 1, "hits": [
                {"id": 3001, "title": "Clamp One", "slug": "clamp-one",
                 "designType": 0,
                 "cover": "https://cdn.makerworld.com/c/3001.jpg",
                 "license": "CC0", "downloadCount": "4242",
                 "designCreator": {"name": "ada"},
                 "designExtension": {"model_files": []}},
            ]})
        return httpx.Response(200, json={"total": 0, "hits": []})

    async def run():
        async with _client(handler) as c:
            return await mw.search("clamp", limit=10, client=c)

    results = asyncio.run(run())
    assert len(results) == 1
    r = results[0]
    assert r["source"] == "makerworld"
    assert r["id"] == "3001"                       # id normalizzato a str
    assert r["title"] == "Clamp One"
    assert r["author"] == "ada"                    # designCreator.name
    assert r["thumbnail"] == "https://cdn.makerworld.com/c/3001.jpg"
    assert r["license"] == "CC0"
    assert r["kind"] == "3d_model"                 # designType 0
    assert r["downloads"] == 4242                  # downloadCount str->int
    assert r["url"] == "https://makerworld.com/en/models/3001-clamp-one"


def test_search_design_type_mapping():
    """designType 1 -> kind laser_vector; interleave round-robin 0 poi 1."""
    def handler(request):
        assert request.url.path == "/api/v1/search-service/select/design2"
        if request.url.params.get("designType") == "0":
            return httpx.Response(200, json={"total": 1, "hits": [
                {"id": 3001, "title": "T0", "designType": 0,
                 "designCreator": {"name": "a"},
                 "designExtension": {"model_files": []}},
            ]})
        return httpx.Response(200, json={"total": 1, "hits": [
            {"id": 4001, "title": "T1", "designType": 1,
             "designCreator": {"name": "a"},
             "designExtension": {"model_files": []}},
        ]})

    async def run():
        async with _client(handler) as c:
            return await mw.search("gear", limit=10, client=c)

    results = asyncio.run(run())
    assert [r["id"] for r in results] == ["3001", "4001"]
    assert [r["kind"] for r in results] == ["3d_model", "laser_vector"]


def test_search_both_types_interleaved_truncated():
    """6 item (3+3) con limit 4 -> interleave troncati a 4."""
    def handler(request):
        if request.url.params.get("designType") == "0":
            return httpx.Response(200, json={"total": 3, "hits": [
                {"id": i, "designType": 0,
                 "designExtension": {"model_files": []}}
                for i in (3001, 3002, 3003)]})
        return httpx.Response(200, json={"total": 3, "hits": [
            {"id": i, "designType": 1,
             "designExtension": {"model_files": []}}
            for i in (4001, 4002, 4003)]})

    async def run():
        async with _client(handler) as c:
            return await mw.search("gear", limit=4, client=c)

    results = asyncio.run(run())
    assert [r["id"] for r in results] == ["3001", "4001", "3002", "4002"]


def test_search_page_offset():
    """page 2, limit 10 -> offset 10 per designType (2 richieste)."""
    seen = []

    def handler(request):
        seen.append(request.url.params.get("offset"))
        return httpx.Response(200, json={"total": 0, "hits": []})

    async def run():
        async with _client(handler) as c:
            return await mw.search("gear", limit=10, client=c, page=2)

    results = asyncio.run(run())
    assert results == []
    assert len(seen) == 2                          # designType 0 e 1
    assert set(seen) == {"10"}


def test_search_empty_hits():
    """Nessun hit nei due designType -> []."""
    def handler(request):
        return httpx.Response(200, json={"total": 0, "hits": []})

    async def run():
        async with _client(handler) as c:
            return await mw.search("zzz", client=c)

    assert asyncio.run(run()) == []


def test_search_keyword_block():
    """keywordBlock -> [] (mai errore), anche col blocco presente."""
    def handler(request):
        return httpx.Response(200, json={
            "total": 0, "hits": [], "keywordBlock": True,
            "blockedMessage": "no results",
        })

    async def run():
        async with _client(handler) as c:
            return await mw.search("blocked-word", client=c)

    assert asyncio.run(run()) == []


def test_search_one_type_500_partial():
    """Un designType 500 -> risultato parziale dell'altro."""
    def handler(request):
        if request.url.params.get("designType") == "0":
            return httpx.Response(500)
        return httpx.Response(200, json={"total": 2, "hits": [
            {"id": i, "designType": 1,
             "designExtension": {"model_files": []}} for i in (4001, 4002)]})

    async def run():
        async with _client(handler) as c:
            return await mw.search("gear", client=c)

    results = asyncio.run(run())
    assert [r["id"] for r in results] == ["4001", "4002"]


def test_search_both_types_500_raises():
    """Entrambi i designType 500 -> SiteError."""
    def handler(request):
        return httpx.Response(500)

    async def run():
        async with _client(handler) as c:
            return await mw.search("gear", client=c)

    with pytest.raises(SiteError):
        asyncio.run(run())


def test_search_empty_query_raises():
    """query vuota -> SiteError (validazione pre-rete)."""
    def handler(request):
        raise AssertionError("no network")

    async def run():
        async with _client(handler) as c:
            return await mw.search("", client=c)

    with pytest.raises(SiteError):
        asyncio.run(run())


def test_detail_field_mapping():
    """Mappatura files: unikey/design_id/size/format + url firmata per stem."""
    def handler(request):
        assert request.url.path == "/api/v1/design-service/design/301"
        assert request.url.host == "makerworld.com"
        return httpx.Response(200, json={
            "id": 301, "name": "Flower", "slug": "flower",
            "designType": 1,
            "designCreator": {"name": "ada"},
            "license": "CC-BY", "cover": "https://cdn.makerworld.com/f/301.jpg",
            "downloadCount": "12",
            "designExtension": {"model_files": [
                {"unikey": "u-dxf", "modelName": "flower.dxf",
                 "modelType": "dxf", "modelSize": 2048},
                {"unikey": "u-zip", "modelName": "preview.zip",
                 "modelSize": 4096},
            ]},
            "instances": [{
                "id": 55, "name": "Ada",
                "extention": {"extensionModelFileList": [
                    {"unikey": "u-dxf", "modelName": "flower.dxf",
                     "modelType": "dxf",
                     "modelFile":
                         "https://oss.makerworld.com/f/flower?sig=a"},
                    {"unikey": "u-zip", "modelName": "preview.zip",
                     "modelType": "zip",
                     "modelFile":
                         "https://oss.makerworld.com/f/preview?sig=b"},
                ]},
            }],
        })

    async def run():
        async with _client(handler) as c:
            return await mw.detail("301", client=c)

    d = asyncio.run(run())
    assert d["source"] == "makerworld"
    assert d["id"] == "301"
    assert d["title"] == "Flower"
    assert d["author"] == "ada"
    assert d["license"] == "CC-BY"
    assert d["kind"] == "laser_vector"
    assert d["url"] == "https://makerworld.com/en/models/301-flower"
    assert d["files"] == [
        {"id": "u-dxf", "name": "flower.dxf", "size": 2048, "format": "dxf",
         "design_id": "301",
         "url": "https://oss.makerworld.com/f/flower?sig=a"},
        {"id": "u-zip", "name": "preview.zip", "size": 4096, "format": "zip",
         "design_id": "301",
         "url": "https://oss.makerworld.com/f/preview?sig=b"},
    ]


def test_detail_404():
    """Dettaglio inesistente -> SiteError(404)."""
    def handler(request):
        return httpx.Response(404)

    async def run():
        async with _client(handler) as c:
            return await mw.detail("999999999", client=c)

    with pytest.raises(SiteError) as ei:
        asyncio.run(run())
    assert ei.value.status == 404


def test_detail_non_numeric_id_value_error():
    """id non numerico -> ValueError senza alcuna chiamata di rete."""
    def handler(request):
        raise AssertionError("no network")

    async def run():
        async with _client(handler) as c:
            return await mw.detail("abc-123", client=c)

    with pytest.raises(ValueError):
        asyncio.run(run())


def test_download_url_signed_passthrough_no_network():
    """File gia' con url firmata -> restituita senza chiamate di rete."""
    def handler(request):
        raise AssertionError("no network")

    async def run():
        async with _client(handler) as c:
            return await mw.download_url(
                {"id": "u1", "name": "x.stl",
                 "url": "https://oss.makerworld.com/x?sig=1"},
                client=c)

    url = asyncio.run(run())
    assert url == "https://oss.makerworld.com/x?sig=1"


def test_download_url_no_token_401_no_network(monkeypatch):
    """Senza token -> SiteError(401) offline-safe (zero chiamate di rete)."""
    monkeypatch.delenv("ORCAFORGE_MAKERWORLD_TOKEN", raising=False)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(403, json={"error": "login required"})

    async def run():
        async with _client(handler) as c:
            return await mw.download_url(
                {"id": "u1", "name": "x.stl", "design_id": "1"}, client=c)

    with pytest.raises(SiteError) as ei:
        asyncio.run(run())
    assert ei.value.status == 401
    assert "Account portali" in ei.value.detail
    assert calls == []


def test_download_url_token_403_login_maps_401(monkeypatch):
    """Token scaduto: 403 login -> SiteError(401) (token da aggiornare)."""
    monkeypatch.setenv("ORCAFORGE_MAKERWORLD_TOKEN", TOKEN)

    def handler(request):
        assert request.url.path == (
            "/api/v1/design-service/design/7/model")
        assert request.url.params["type"] == "download"
        assert request.url.params["key"] == "u1"
        assert request.url.params["modelName"] == "x.stl"
        assert request.url.params["modelType"] == "stl"
        assert request.headers.get("cookie") == TOKEN
        return httpx.Response(
            403, json={"error": "Please log in to download models."})

    async def run():
        async with _client(handler) as c:
            return await mw.download_url(
                {"id": "u1", "name": "x.stl", "format": "stl",
                 "design_id": "7"},
                client=c)

    with pytest.raises(SiteError) as ei:
        asyncio.run(run())
    assert ei.value.status == 401


def test_download_url_token_200_returns_url(monkeypatch):
    """Token valido: 200 {"url"} -> url restituita."""
    monkeypatch.setenv("ORCAFORGE_MAKERWORLD_TOKEN", TOKEN)

    def handler(request):
        assert request.headers.get("cookie") == TOKEN
        return httpx.Response(200, json={
            "url": "https://oss.makerworld.com/x?sig=2"})

    async def run():
        async with _client(handler) as c:
            return await mw.download_url(
                {"id": "u1", "name": "x.stl", "format": "stl",
                 "design_id": "7"},
                client=c)

    url = asyncio.run(run())
    assert url == "https://oss.makerworld.com/x?sig=2"


def test_verify_token_empty():
    """Token vuoto -> SiteError(401)."""
    async def run():
        async with _client(None) as c:
            return await mw.verify_token("", client=c)

    with pytest.raises(SiteError) as ei:
        asyncio.run(run())
    assert ei.value.status == 401


def test_verify_token_reachable_ok():
    """API raggiungibile -> ok (2 richieste anonime, designType 0+1)."""
    seen = []

    def handler(request):
        seen.append(request.url.params.get("designType"))
        return httpx.Response(200, json={"total": 0, "hits": []})

    async def run():
        async with _client(handler) as c:
            return await mw.verify_token(TOKEN, client=c)

    asyncio.run(run())
    assert sorted(seen) == ["0", "1"]
