"""Adapter siti 3D (Snapmaker + MakerOnline) + ricerca combinata: test OFFLINE.

Tutti i test usano httpx.MockTransport (nessun accesso di rete) e
funzioni sincronhe che eseguono i coroutines con asyncio.run. Coprono:
- Snapmaker: ricerca con filtro lato client su piu' pagine + limite +
  nessuna corrispondenza; mappatura detail (licenza copyright, tag, 3MF).
- MakerOnline: mappatura search (licenza int->label, downloads, url);
  mappatura detail (files file_id/nome/size/format, tag); download_url
  senza token (401 -> SiteError) e con token (URL firmata).
- base.download_to_file: streaming 1MB + 1 retry su 5xx.
- combined_search: interleave per rango + raccolta errori per sito.
"""

import asyncio
import json

import httpx
import pytest

from app.services.sites import SiteError, base, combined_search, makeronline, snapmaker


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------------------
# Snapmaker
# ---------------------------------------------------------------------------

SM_CATALOG = [
    {"id": 1, "name": "Edge Clamp Vise", "creator": "Alice", "pic": "https://img/1.jpg"},
    {"id": 2, "name": "Wooden Box", "creator": "Bob", "pic": "https://img/2.jpg"},
    {"id": 3, "name": "Edge Holder", "creator": "Carol", "pic": "https://img/3.jpg"},
    {"id": 4, "name": "Plastic Clamp", "creator": "Dave", "pic": "https://img/4.jpg"},
    {"id": 5, "name": "Steel Clamp", "creator": "Eve", "pic": "https://img/5.jpg"},
    {"id": 6, "name": "Random Thing", "creator": "Frank", "pic": "https://img/6.jpg"},
]
SM_PAGE = 3  # il mock restituisce 3 item per pagina (come il server a blocchi)


def _sm_handler(request):
    if request.url.path.endswith("/list"):
        page = int(request.url.params.get("page", "1"))
        start = (page - 1) * SM_PAGE
        chunk = SM_CATALOG[start:start + SM_PAGE]
        return httpx.Response(200, json={
            "code": 0, "msg": "ok",
            "data": {"models": chunk},
            "page": {"page": page, "pageSize": SM_PAGE,
                     "total": len(SM_CATALOG), "next": None},
        })
    raise AssertionError(f"URL inattesa: {request.url}")


def test_snapmaker_search_filters_across_pages():
    """Filtro 'clamp' su 2 pagine: solo 1,4,5; mappatura + url sito corretti."""
    async def _run():
        async with _client(_sm_handler) as client:
            return await snapmaker.search("clamp", limit=20, client=client)
    results = asyncio.run(_run())
    assert [r["id"] for r in results] == ["1", "4", "5"]
    assert all(r["source"] == "snapmaker" for r in results)
    assert all(r["kind"] == "3d_model" for r in results)
    assert results[0]["title"] == "Edge Clamp Vise"
    assert results[0]["author"] == "Alice"
    assert results[0]["thumbnail"] == "https://img/1.jpg"
    assert results[0]["url"] == "https://space.snapmaker.com/en/model/1"
    assert results[0]["downloads"] is None  # l'API lista non lo espone


def test_snapmaker_search_respects_limit():
    async def _run():
        async with _client(_sm_handler) as client:
            return await snapmaker.search("clamp", limit=2, client=client)
    results = asyncio.run(_run())
    assert [r["id"] for r in results] == ["1", "4"]


def test_snapmaker_search_no_match_empty():
    async def _run():
        async with _client(_sm_handler) as client:
            return await snapmaker.search("zzznotfound", limit=20, client=client)
    assert asyncio.run(_run()) == []


def test_snapmaker_detail_mapping():
    def handler(request):
        return httpx.Response(200, json={
            "code": 0,
            "data": {
                "id": 139,
                "name": "SnapMates Connectors (Emoji Pack)",
                "creator": "Jonathan Michael Johnson",
                "description": "<p>Summary</p>",
                "tag": "connectors, emoji",
                "model": "https://public.resource.snapmaker.com/178/model.3mf",
                "size": 12345,
                "copyright": {"id": 1, "name": "SnapMaker Space License"},
            },
        })
    async def _run():
        async with _client(handler) as client:
            return await snapmaker.detail(139, client=client)
    d = asyncio.run(_run())
    assert d["source"] == "snapmaker"
    assert d["id"] == "139"
    assert d["title"] == "SnapMates Connectors (Emoji Pack)"
    assert d["author"] == "Jonathan Michael Johnson"
    assert d["license"] == "SnapMaker Space License"  # da copyright.name
    assert d["description"] == "<p>Summary</p>"
    assert d["tags"] == ["connectors", "emoji"]
    assert d["url"] == "https://space.snapmaker.com/en/model/139"
    assert len(d["files"]) == 1
    f0 = d["files"][0]
    assert f0["id"] == "139"
    assert f0["name"] == "model.3mf"
    assert f0["size"] == 12345
    assert f0["format"] == "3mf"


# ---------------------------------------------------------------------------
# MakerOnline
# ---------------------------------------------------------------------------


def test_makeronline_search_mapping():
    def handler(request):
        assert request.method == "POST"
        return httpx.Response(200, json={
            "code": 0, "message": "Successful operation",
            "data": {
                "data": [
                    {"mold_id": 180285, "title": "Buddha Ornamental Statue",
                     "user_name": "29flo", "mold_image": "https://cdn/x.jpg",
                     "license": 8, "download_num": 215,
                     "target_url": "https://www.makeronline.com/model/Buddha/180285.html"},
                    {"mold_id": 2, "title": "Other", "user_name": "bob",
                     "mold_image": "https://cdn/y.jpg", "license": 2,
                     "download_num": 5,
                     "target_url": "https://www.makeronline.com/model/Other/2.html"},
                ],
                "page": {"total": 2, "per_page": 2, "current_page": 1,
                         "last_page": 1},
            },
        })
    async def _run():
        async with _client(handler) as client:
            return await makeronline.search("buddha", limit=10, client=client)
    results = asyncio.run(_run())
    assert len(results) == 2
    r0 = results[0]
    assert r0["source"] == "makeronline"
    assert r0["id"] == "180285"
    assert r0["title"] == "Buddha Ornamental Statue"
    assert r0["author"] == "29flo"
    assert r0["thumbnail"] == "https://cdn/x.jpg"
    assert r0["license"] == "Standard Digital File License"  # codice 8
    assert r0["downloads"] == 215
    assert r0["kind"] == "3d_model"
    assert r0["url"] == "https://www.makeronline.com/model/Buddha/180285.html"
    # codice non mappato -> label sicura (non inventare diritti)
    assert results[1]["license"] == "Licenza MakerOnline (codice 2)"


def test_makeronline_detail_files():
    def handler(request):
        assert request.url.params.get("id") == "180285"
        return httpx.Response(200, json={
            "code": 0,
            "data": {
                "id": 180285,
                "title": "Buddha Ornamental Statue",
                "user_name": "29flo",
                "license": 8,
                "desc": "A statue description",
                "tags": ["shelf", "decoration"],
                "files": [
                    {"file_id": 407518, "file_name": "buddha.stl",
                     "file_size": 25005284},
                    {"file_id": 407519, "file_name": "buddha.3mf",
                     "file_size": 7531112},
                ],
            },
        })
    async def _run():
        async with _client(handler) as client:
            return await makeronline.detail(180285, client=client)
    d = asyncio.run(_run())
    assert d["source"] == "makeronline"
    assert d["id"] == "180285"
    assert d["title"] == "Buddha Ornamental Statue"
    assert d["author"] == "29flo"
    assert d["license"] == "Standard Digital File License"
    assert d["description"] == "A statue description"
    assert d["tags"] == ["shelf", "decoration"]
    assert len(d["files"]) == 2
    f0 = d["files"][0]
    assert f0["id"] == "407518"
    assert f0["name"] == "buddha.stl"
    assert f0["size"] == 25005284
    assert f0["format"] == "stl"
    assert d["files"][1]["format"] == "3mf"


def test_makeronline_download_url_requires_token(monkeypatch):
    """Senza token l'API risponde 401 -> SiteError(status=401)."""
    monkeypatch.delenv("ORCAFORGE_MO_TOKEN", raising=False)

    def handler(request):
        return httpx.Response(401, json={
            "code": -1, "message": "access token authentication failed",
            "data": [],
        })

    async def _run():
        async with _client(handler) as client:
            return await makeronline.download_url(407518, client=client)

    with pytest.raises(SiteError) as exc:
        asyncio.run(_run())
    assert exc.value.status == 401


def test_makeronline_download_url_with_token(monkeypatch):
    """Con token viene spedito Authorization Bearer e ritorna l'URL."""
    monkeypatch.setenv("ORCAFORGE_MO_TOKEN", "TEST_TOKEN")

    def handler(request):
        assert request.headers.get("authorization") == "Bearer TEST_TOKEN"
        body = json.loads(request.content)
        assert body == {"id": 407518}
        return httpx.Response(200, json={
            "code": 0, "message": "ok",
            "data": "https://cdn.example/signed.stl?sig=abc",
        })

    async def _run():
        async with _client(handler) as client:
            return await makeronline.download_url(407518, client=client)

    url = asyncio.run(_run())
    assert url == "https://cdn.example/signed.stl?sig=abc"


# ---------------------------------------------------------------------------
# base.download_to_file
# ---------------------------------------------------------------------------


def test_download_to_file_streams_and_retries(tmp_path):
    """500 alla prima, 200 alla seconda: 1 retry + streaming 1MB (3 chunk)."""
    calls = {"n": 0}
    dest = tmp_path / "sub" / "model.stl"
    body = b"x" * (3 * 1024 * 1024)  # 3MB -> 3 chunk da 1MB

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(500, text="boom")

        async def gen():
            for i in range(0, len(body), 1024 * 1024):
                yield body[i:i + 1024 * 1024]

        return httpx.Response(200, content=gen())

    async def _run():
        async with _client(handler) as client:
            return await base.download_to_file(
                client, "https://cdn.example/model.stl", dest
            )

    written = asyncio.run(_run())
    assert written == 3 * 1024 * 1024
    assert dest.exists()
    assert dest.stat().st_size == 3 * 1024 * 1024
    assert calls["n"] == 2  # 1 retry su 5xx


# ---------------------------------------------------------------------------
# combined_search
# ---------------------------------------------------------------------------


def test_combined_search_collects_site_errors():
    """Snapmaker ok, MakerOnline 500: risultato + errore per sito."""

    def handler(request):
        host = request.url.host
        if host == "api.snapmaker.com":
            return httpx.Response(200, json={
                "code": 0,
                "data": {"models": [
                    {"id": 10, "name": "Clamp A", "creator": "X",
                     "pic": "https://i/10.jpg"},
                    {"id": 11, "name": "Box B", "creator": "Y",
                     "pic": "https://i/11.jpg"},
                ]},
                "page": {"page": 1, "pageSize": 3, "total": 2, "next": None},
            })
        if host == "www.makeronline.com":
            return httpx.Response(500, text="boom")
        raise AssertionError(host)

    async def _run():
        async with _client(handler) as client:
            return await combined_search("clamp", limit=10, client=client)

    results, errors = asyncio.run(_run())
    assert len(errors) == 1
    assert errors[0]["source"] == "makeronline"
    assert [r["id"] for r in results] == ["10"]  # solo "Clamp A"
    assert results[0]["source"] == "snapmaker"


def test_combined_search_interleaves_results():
    """Entrambi ok: interleave round-robin sp[0], mo[0], sp[1], mo[1], sp[2]."""

    def handler(request):
        host = request.url.host
        if host == "api.snapmaker.com":
            return httpx.Response(200, json={
                "code": 0,
                "data": {"models": [
                    {"id": 10, "name": "Clamp One", "creator": "X",
                     "pic": "https://i/10.jpg"},
                    {"id": 11, "name": "Clamp Two", "creator": "Y",
                     "pic": "https://i/11.jpg"},
                    {"id": 12, "name": "Clamp Three", "creator": "Z",
                     "pic": "https://i/12.jpg"},
                ]},
                "page": {"page": 1, "pageSize": 3, "total": 3, "next": None},
            })
        if host == "www.makeronline.com":
            return httpx.Response(200, json={
                "code": 0,
                "data": {"data": [
                    {"mold_id": 100, "title": "MO Clamp One", "user_name": "a",
                     "mold_image": "https://m/1.jpg", "license": 8,
                     "download_num": 1, "target_url": "https://mo/1"},
                    {"mold_id": 101, "title": "MO Clamp Two", "user_name": "b",
                     "mold_image": "https://m/2.jpg", "license": 8,
                     "download_num": 2, "target_url": "https://mo/2"},
                ], "page": {"total": 2}},
            })
        raise AssertionError(host)

    async def _run():
        async with _client(handler) as client:
            return await combined_search("clamp", limit=10, client=client)

    results, errors = asyncio.run(_run())
    assert errors == []
    assert [(r["source"], r["id"]) for r in results] == [
        ("snapmaker", "10"), ("makeronline", "100"),
        ("snapmaker", "11"), ("makeronline", "101"),
        ("snapmaker", "12"),
    ]
