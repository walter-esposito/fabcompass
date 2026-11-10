"""Adapter siti (Snapmaker + MakerOnline + Thingiverse + SVGRepo +
Wikimedia + MakerWorld) + ricerca combinata (6 sorgenti) + download_url
uniforme: test OFFLINE.

Tutti i test usano httpx.MockTransport (nessun accesso di rete) e
funzioni sincronhe che eseguono i coroutines con asyncio.run. Coprono:
- Snapmaker: search con keyword SERVER-SIDE sulla NUOVA API (host
  api-models.snapmaker.com, path /api/model/list, shape data.list +
  data.total, pageSize = min(limit, 20), pagina 2 solo se limit > 20 e
  il total non e' esaurito); mappatura campi nuovi
  (title/creator_name/cover_url/download_count); detail nuova shape
  (files da printProfiles, tags lista, copyright.name) + shape legacy
  + fallback host legacy su 401.
- MakerOnline: mappatura search (print_type 0, licenza int->label,
  downloads, url); mappatura detail (files file_id/nome/size/format,
  tag); download_url senza token (401 -> SiteError) e con token (URL
  firmata).
- base.download_to_file: streaming 1MB + 1 retry su 5xx.
- combined_search (6 sorgenti): interleave round-robin sp/mo/tv/sr/wm/mw
  per rango + raccolta errori per sito (wikimedia e makerworld vuote nei
  mock: makerworld 200 {"total": 0, "hits": []});
- download_url uniforme: download_url(file dict) per gli adapter
  (snapmaker/thingiverse/svgrepo = URL gia' nel file, senza rete;
  makeronline = campo "id" + chiamata firmata by-rid).
"""

import asyncio
import json

import httpx
import pytest

from app.services.sites import (
    SiteError,
    base,
    combined_search,
    makeronline,
    snapmaker,
    svgrepo,
    thingiverse,
)


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------------------
# Snapmaker
# ---------------------------------------------------------------------------

SM_CATALOG = [
    {"id": "1", "title": "Edge Clamp Vise", "creator_name": "Alice",
     "cover_url": "https://img/1.jpg", "download_count": 10},
    {"id": "2", "title": "Wooden Box", "creator_name": "Bob",
     "cover_url": "https://img/2.jpg", "download_count": 2},
    {"id": "3", "title": "Edge Holder", "creator_name": "Carol",
     "cover_url": "https://img/3.jpg", "download_count": 1},
    {"id": "4", "title": "Plastic Clamp", "creator_name": "Dave",
     "cover_url": "https://img/4.jpg", "download_count": 0},
    {"id": "5", "title": "Steel Clamp", "creator_name": "Eve",
     "cover_url": "https://img/5.jpg", "download_count": 7},
    {"id": "6", "title": "Random Thing", "creator_name": "Frank",
     "cover_url": "https://img/6.jpg", "download_count": 3},
]


def _sm_page_response(request, catalog):
    """Mock della NUOVA API: keyword filtrata lato SERVER (come l'API
    reale), paginazione page/pageSize, shape data.list + data.total."""
    kw = (request.url.params.get("keyword") or "").lower()
    page = int(request.url.params.get("page", "1"))
    page_size = int(request.url.params.get("pageSize", "20"))
    hits = [
        m for m in catalog
        if not kw or kw in f"{m['title']} {m['creator_name']}".lower()
    ]
    start = (page - 1) * page_size
    return httpx.Response(200, json={
        "code": 200, "msg": "success",
        "data": {
            "list": hits[start:start + page_size],
            "total": len(hits),
            "page": page,
            "pageSize": page_size,
        },
    })


def _sm_handler(request):
    """Handler list: host/path/Headers della nuova API + filtro keyword."""
    assert request.url.host == "api-models.snapmaker.com"
    assert request.url.path == "/api/model/list"
    assert request.headers.get("accept") == "application/json"
    return _sm_page_response(request, SM_CATALOG)


def test_snapmaker_search_server_side_keyword():
    """Keyword 'clamp' server-side: solo 1,4,5; mappatura nuova + url."""
    async def _run():
        async with _client(_sm_handler) as client:
            return await snapmaker.search("clamp", limit=20, client=client)
    results = asyncio.run(_run())
    assert [r["id"] for r in results] == ["1", "4", "5"]
    assert all(r["source"] == "snapmaker" for r in results)
    assert all(r["kind"] == "3d_model" for r in results)
    assert all(r["license"] is None for r in results)  # solo nel detail
    r0 = results[0]
    assert r0["title"] == "Edge Clamp Vise"
    assert r0["author"] == "Alice"  # da creator_name
    assert r0["thumbnail"] == "https://img/1.jpg"  # da cover_url
    assert r0["downloads"] == 10  # da download_count
    assert r0["url"] == "https://space.snapmaker.com/en/model/1"


def test_snapmaker_search_sends_keyword_and_page_size():
    """pageSize = min(limit, 20) e keyword presente nella URL (server-side)."""
    seen = {}

    def handler(request):
        seen["params"] = dict(request.url.params)
        return _sm_page_response(request, SM_CATALOG)

    async def _run():
        async with _client(handler) as client:
            return await snapmaker.search("clamp", limit=7, client=client)

    asyncio.run(_run())
    assert seen["params"]["page"] == "1"
    assert seen["params"]["pageSize"] == "7"
    assert seen["params"]["keyword"] == "clamp"


def test_snapmaker_search_second_page_when_limit_over_20():
    """limit=30 (25 match): pageSize 20 + pagina 2, risultato 25 item."""
    catalog = [
        {"id": str(i), "title": f"Clamp {i}", "creator_name": "X",
         "cover_url": f"https://img/{i}.jpg", "download_count": i}
        for i in range(1, 26)
    ]
    pages = []

    def handler(request):
        pages.append(request.url.params.get("page"))
        return _sm_page_response(request, catalog)

    async def _run():
        async with _client(handler) as client:
            return await snapmaker.search("clamp", limit=30, client=client)

    results = asyncio.run(_run())
    assert pages == ["1", "2"]
    assert [r["id"] for r in results] == [str(i) for i in range(1, 26)]


def test_snapmaker_search_no_page2_when_total_fit():
    """limit=30 ma total == 20: la pagina 2 non serve."""
    catalog = [
        {"id": str(i), "title": f"Clamp {i}", "creator_name": "X",
         "cover_url": f"https://img/{i}.jpg", "download_count": 0}
        for i in range(1, 21)
    ]
    pages = []

    def handler(request):
        pages.append(request.url.params.get("page"))
        return _sm_page_response(request, catalog)

    async def _run():
        async with _client(handler) as client:
            return await snapmaker.search("clamp", limit=30, client=client)

    results = asyncio.run(_run())
    assert pages == ["1"]
    assert len(results) == 20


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


def test_snapmaker_detail_mapping_new_shape():
    """Detail NUOVA shape (confermata live): files da printProfiles
    (fileUrl/fileName/fileSize), tags lista, copyright.name, creatorName."""
    def handler(request):
        assert request.url.host == "api-models.snapmaker.com"
        assert request.url.path == "/api/model/detail/139"
        return httpx.Response(200, json={
            "code": 200, "msg": "success",
            "data": {
                "id": "139",
                "title": "SnapMates Connectors (Emoji Pack)",
                "creatorName": "Jonathan Michael Johnson",
                "description": "<p>Summary</p>",
                "tags": ["connectors", "emoji"],
                "copyright": {"id": 8, "name": "SnapMaker Space License"},
                "printProfiles": [
                    {"id": "9001", "title": "1 plate",
                     "fileUrl": "https://models.snapmaker.com/models/download/snapmaker/model-file/20260101/139/model.3mf",
                     "fileName": "model.3mf", "fileSize": 12345},
                    {"id": "9002", "title": "2 plates",
                     "fileUrl": "https://models.snapmaker.com/models/download/snapmaker/model-file/20260101/139/model_2plates.3mf",
                     "fileName": "model_2plates.3mf", "fileSize": 0},
                ],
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
    assert len(d["files"]) == 2
    f0 = d["files"][0]
    assert f0["id"] == "9001"
    assert f0["name"] == "model.3mf"
    assert f0["size"] == 12345
    assert f0["format"] == "3mf"
    assert f0["url"].startswith("https://models.snapmaker.com/")
    assert d["files"][1]["size"] is None  # fileSize 0 -> ignota


def test_snapmaker_detail_legacy_shape():
    """Shape legacy (campo `model` + size + tag csv) resta parseabile."""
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
    assert d["title"] == "SnapMates Connectors (Emoji Pack)"
    assert d["author"] == "Jonathan Michael Johnson"
    assert d["license"] == "SnapMaker Space License"
    assert d["tags"] == ["connectors", "emoji"]
    assert len(d["files"]) == 1
    f0 = d["files"][0]
    assert f0["name"] == "model.3mf"
    assert f0["size"] == 12345
    assert f0["format"] == "3mf"
    assert f0["url"] == "https://public.resource.snapmaker.com/178/model.3mf"


def test_snapmaker_detail_falls_back_to_legacy_host():
    """Nuova host 401 (auth) -> fallback host legacy (vecchio path)."""
    hits = []

    def handler(request):
        hits.append(request.url.host)
        if request.url.host == "api-models.snapmaker.com":
            return httpx.Response(401, json={"code": 401, "msg": "auth required"})
        return httpx.Response(200, json={
            "code": 0,
            "data": {
                "id": 139, "name": "Legacy Model", "creator": "X",
                "model": "https://public.resource.snapmaker.com/178/model.3mf",
                "size": 0,
            },
        })

    async def _run():
        async with _client(handler) as client:
            return await snapmaker.detail(139, client=client)

    d = asyncio.run(_run())
    assert hits == ["api-models.snapmaker.com", "api.snapmaker.com"]
    assert d["files"][0]["url"] == \
        "https://public.resource.snapmaker.com/178/model.3mf"


def test_snapmaker_detail_bad_id_raises_value_error():
    """Id non numerico -> ValueError (endpoint /api/sites -> 422)."""
    async def _run():
        async with _client(_sm_handler) as client:
            return await snapmaker.detail("abc", client=client)
    with pytest.raises(ValueError):
        asyncio.run(_run())


# ---------------------------------------------------------------------------
# MakerOnline
# ---------------------------------------------------------------------------


def test_makeronline_search_mapping():
    def handler(request):
        assert request.method == "POST"
        body = json.loads(request.content)
        assert body["print_type"] == 0  # 0 = All (piu' completo di 1=FDM)
        assert body["keyword"] == "buddha"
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


def test_combined_search_collects_site_errors(monkeypatch):
    """3 sorgenti con risultati (snapmaker/thingiverse/svgrepo) +
    wikimedia/makerworld vuote, MakerOnline 500: errore raccolto,
    risultati interleave delle sole riuscite."""
    monkeypatch.setenv("ORCAFORGE_THINGIVERSE_KEY", "TEST_KEY")

    def handler(request):
        host = request.url.host
        if host == "api-models.snapmaker.com":
            return _sm_page_response(request, [
                {"id": "10", "title": "Clamp A", "creator_name": "X",
                 "cover_url": "https://i/10.jpg", "download_count": 1},
                {"id": "11", "title": "Box B", "creator_name": "Y",
                 "cover_url": "https://i/11.jpg", "download_count": 2},
            ])
        if host == "www.makeronline.com":
            return httpx.Response(500, text="boom")
        if host == "api.thingiverse.com":
            assert request.headers.get("authorization") == "Bearer TEST_KEY"
            return httpx.Response(200, json={
                "total": 1,
                "hits": [
                    {"id": 601, "name": "Clamp TV One",
                     "creator": {"name": "tvauthor"},
                     "thumbnail": "https://cdn.tv/601.jpg",
                     "public_url": "https://www.thingiverse.com/thing:601"},
                ],
            })
        if host == "www.svgrepo.com":
            assert request.url.path == "/api/search"
            assert request.url.params.get("keyword") == "clamp"
            return httpx.Response(200, json={
                "data": [
                    {"svg": "https://www.svgrepo.com/download/701/clamp.svg",
                     "preview_url": "https://www.svgrepo.com/701/p.jpg",
                     "name": "Clamp SR"},
                ],
                "total": 1,
            })
        if host == "commons.wikimedia.org":
            return httpx.Response(200, json={"batchcomplete": ""})   # 0 risultati
        if host == "makerworld.com":
            assert request.url.path == (
                "/api/v1/search-service/select/design2")
            return httpx.Response(200, json={"total": 0, "hits": []})
        raise AssertionError(host)

    async def _run():
        async with _client(handler) as client:
            return await combined_search("clamp", limit=10, client=client)

    results, errors = asyncio.run(_run())
    assert len(errors) == 1
    assert errors[0]["source"] == "makeronline"
    assert errors[0]["error"]
    # Interleave 3 sorgenti riuscite: sp "Clamp A" (solo match keyword),
    # tv, sr ("Box B" non contiene 'clamp' -> escluso dal mock server-side).
    assert [(r["source"], r["id"]) for r in results] == [
        ("snapmaker", "10"),
        ("thingiverse", "601"),
        ("svgrepo", "https://www.svgrepo.com/download/701/clamp.svg"),
    ]


def test_combined_search_interleaves_results(monkeypatch):
    """Tutte le sorgenti ok (wikimedia e makerworld vuote): interleave
    round-robin per rango (sp0, mo0, tv0, sr0, sp1, mo1, sp2)."""
    monkeypatch.setenv("ORCAFORGE_THINGIVERSE_KEY", "TEST_KEY")

    def handler(request):
        host = request.url.host
        if host == "api-models.snapmaker.com":
            return _sm_page_response(request, [
                {"id": "10", "title": "Clamp One", "creator_name": "X",
                 "cover_url": "https://i/10.jpg", "download_count": 1},
                {"id": "11", "title": "Clamp Two", "creator_name": "Y",
                 "cover_url": "https://i/11.jpg", "download_count": 2},
                {"id": "12", "title": "Clamp Three", "creator_name": "Z",
                 "cover_url": "https://i/12.jpg", "download_count": 3},
            ])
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
        if host == "api.thingiverse.com":
            assert request.headers.get("authorization") == "Bearer TEST_KEY"
            return httpx.Response(200, json={
                "total": 1,
                "hits": [
                    {"id": 601, "name": "Clamp TV One",
                     "creator": {"name": "tvauthor"},
                     "thumbnail": "https://cdn.tv/601.jpg",
                     "public_url": "https://www.thingiverse.com/thing:601"},
                ],
            })
        if host == "www.svgrepo.com":
            assert request.url.path == "/api/search"
            assert request.url.params.get("keyword") == "clamp"
            return httpx.Response(200, json={
                "data": [
                    {"svg": "https://www.svgrepo.com/download/701/clamp.svg",
                     "preview_url": "https://www.svgrepo.com/701/p.jpg",
                     "name": "Clamp SR"},
                ],
                "total": 1,
            })
        if host == "commons.wikimedia.org":
            return httpx.Response(200, json={"batchcomplete": ""})   # 0 risultati
        if host == "makerworld.com":
            assert request.url.path == (
                "/api/v1/search-service/select/design2")
            return httpx.Response(200, json={"total": 0, "hits": []})
        raise AssertionError(host)

    async def _run():
        async with _client(handler) as client:
            return await combined_search("clamp", limit=10, client=client)

    results, errors = asyncio.run(_run())
    assert errors == []
    assert [(r["source"], r["id"]) for r in results] == [
        ("snapmaker", "10"), ("makeronline", "100"),
        ("thingiverse", "601"),
        ("svgrepo", "https://www.svgrepo.com/download/701/clamp.svg"),
        ("snapmaker", "11"), ("makeronline", "101"),
        ("snapmaker", "12"),
    ]


# ---------------------------------------------------------------------------
# download_url uniforme (4 adapter testati)
# ---------------------------------------------------------------------------


def test_download_url_uniform_no_network_sources():
    """Snapmaker/Thingiverse/SVGRepo: download_url(file) = URL gia' nel
    file dict (nessuna rete, client opzionale); SiteError se il file non
    e' dict o l'URL e' assente."""

    async def _run():
        sp = await snapmaker.download_url(
            {"id": "1", "name": "m.3mf",
             "url": "https://cdn.sp/models/m.3mf"})
        tv = await thingiverse.download_url(
            {"id": "501", "name": "f.dxf",
             "download_url": "https://cdn.tv/files/501.dxf"})
        sr = await svgrepo.download_url(
            {"id": "701", "name": "f.svg",
             "svg": "https://www.svgrepo.com/download/701/f.svg"})
        return sp, tv, sr

    sp, tv, sr = asyncio.run(_run())
    assert sp == "https://cdn.sp/models/m.3mf"
    assert tv == "https://cdn.tv/files/501.dxf"
    assert sr == "https://www.svgrepo.com/download/701/f.svg"

    for mod in (snapmaker, thingiverse, svgrepo):
        async def _missing(f={"name": "senza-url.stl"}):
            return await mod.download_url(f)

        async def _not_dict():
            return await mod.download_url("non-un-dict")

        with pytest.raises(SiteError):
            asyncio.run(_missing())
        with pytest.raises(SiteError):
            asyncio.run(_not_dict())


def test_download_url_uniform_makeronline_by_file(monkeypatch):
    """MakerOnline: download_url(file dict) legge il campo "id" e spedisce
    la chiamata firmata by-rid (retrocompatibile col contratto by-rid)."""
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
            return await makeronline.download_url(
                {"id": "407518", "name": "buddha.stl", "format": "stl"},
                client=client)

    url = asyncio.run(_run())
    assert url == "https://cdn.example/signed.stl?sig=abc"


def test_download_url_makeronline_file_dict_without_id():
    """File dict senza "id" -> SiteError PRIMA di qualsiasi chiamata di
    rete (niente client creato)."""

    async def _run():
        return await makeronline.download_url({"name": "x.stl"})

    with pytest.raises(SiteError):
        asyncio.run(_run())
