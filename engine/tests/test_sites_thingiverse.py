"""Adapter Thingiverse: test OFFLINE (httpx.MockTransport, no rete).

Coprono:
- search: parse hits -> item normalizzati (kind 3d_model, downloads
  None, url public_url con fallback), per_page/limit, header
  Authorization Bearer.
- detail: files con download_url (URL diretta CDN), kind laser_vector
  da tag laser, kind 3d_model di default, licenza.
- download_url: URL diretta dal file + SiteError se assente.
- OFFLINE-SAFE: senza ORCAFORGE_THINGIVERSE_KEY -> SiteError(401)
  SENZA chiamata di rete.
"""

import asyncio

import httpx
import pytest

from app.services.sites import SiteError, thingiverse

KEY = "TEST_KEY"


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


HITS = [
    {
        "id": 12345,
        "name": "Laser Cut Flower",
        "public_url": "https://www.thingiverse.com/thing:12345",
        "creator": {
            "id": 9,
            "name": "alice",
            "public_url": "https://www.thingiverse.com/thingiverse:alice",
        },
        "thumbnail": "https://cdn.thingiverse/uploads/1/preview.png",
        "like_count": 42,
        "make_count": 3,
    },
    {
        # senza public_url (fallback) e con default_image invece di thumbnail
        "id": 77,
        "name": "Plain Bolt",
        "creator": {"name": "bob"},
        "default_image": {
            "url": "https://cdn.thingiverse/uploads/77/x.jpg",
            "sizes": ["https://cdn.thingiverse/uploads/77/s.jpg"],
        },
        "like_count": 1,
        "make_count": 0,
    },
]


def _search_handler(request):
    assert request.method == "GET"
    assert request.url.host == "api.thingiverse.com"
    assert request.url.path == "/search/clamp/"
    params = request.url.params
    assert params.get("type") == "things"
    assert params.get("sort") == "relevant"
    assert params.get("page") == "1"
    assert request.headers.get("authorization") == f"Bearer {KEY}"
    return httpx.Response(200, json={"total": len(HITS), "hits": HITS})


def test_search_mapping(monkeypatch):
    """Parse hits -> item normalizzati (kind, downloads None, url)."""
    monkeypatch.setenv("ORCAFORGE_THINGIVERSE_KEY", KEY)

    async def _run():
        async with _client(_search_handler) as client:
            return await thingiverse.search("clamp", limit=20, client=client)

    results = asyncio.run(_run())
    assert [r["id"] for r in results] == ["12345", "77"]
    assert all(r["source"] == "thingiverse" for r in results)
    r0 = results[0]
    assert r0["title"] == "Laser Cut Flower"
    assert r0["author"] == "alice"  # da creator.name
    assert r0["thumbnail"] == "https://cdn.thingiverse/uploads/1/preview.png"
    assert r0["license"] is None  # la search non espone la licenza
    assert r0["kind"] == "3d_model"
    assert r0["downloads"] is None  # i hit non espone download_count
    assert r0["url"] == "https://www.thingiverse.com/thing:12345"
    r1 = results[1]
    assert r1["url"] == "https://www.thingiverse.com/thing:77"  # fallback
    assert r1["thumbnail"] == "https://cdn.thingiverse/uploads/77/x.jpg"


def test_search_sends_per_page_and_limit(monkeypatch):
    """per_page = limit e i risultati sono tagliati a limit."""
    monkeypatch.setenv("ORCAFORGE_THINGIVERSE_KEY", KEY)
    seen = {}

    def handler(request):
        seen["per_page"] = request.url.params.get("per_page")
        return httpx.Response(200, json={"total": len(HITS), "hits": HITS})

    async def _run():
        async with _client(handler) as client:
            return await thingiverse.search("clamp", limit=1, client=client)

    results = asyncio.run(_run())
    assert seen["per_page"] == "1"
    assert [r["id"] for r in results] == ["12345"]


DETAIL = {
    "id": 12345,
    "name": "Laser Cut Flower",
    "creator": {
        "id": 9,
        "name": "alice",
        "public_url": "https://www.thingiverse.com/thingiverse:alice",
    },
    "description": "Un fiore da tagliare al laser.",
    "instructions": "Taglia a 500 mm/min su MDF 3mm.",
    "license": "CC0",
    "public_url": "https://www.thingiverse.com/thing:12345",
    "tags": ["laser", "cut", "flower"],
    "download_count": 500,
}

FILES = [
    {
        "id": 501,
        "name": "flower.dxf",
        "size": 1234,
        "formatted_size": "1.2 KB",
        "download_url": "https://cdn.thingiverse/files/501.dxf",
        "thumbnail": "https://cdn.thingiverse/files/501.jpg",
        "download_count": 10,
    },
    {
        "id": 502,
        "name": "flower.svg",
        "size": 0,
        "formatted_size": "0 B",
        "download_url": "https://cdn.thingiverse/files/502.svg",
        "thumbnail": None,
        "download_count": 3,
    },
]


def _detail_handler(request):
    assert request.url.host == "api.thingiverse.com"
    assert request.headers.get("authorization") == f"Bearer {KEY}"
    if request.url.path == "/things/12345":
        return httpx.Response(200, json=DETAIL)
    if request.url.path == "/things/12345/files":
        return httpx.Response(200, json=FILES)
    raise AssertionError(f"path inatteso: {request.url.path}")


def test_detail_files_and_laser_kind(monkeypatch):
    """Detail: metadati + files con download_url; tag laser -> laser_vector."""
    monkeypatch.setenv("ORCAFORGE_THINGIVERSE_KEY", KEY)

    async def _run():
        async with _client(_detail_handler) as client:
            return await thingiverse.detail(12345, client=client)

    d = asyncio.run(_run())
    assert d["source"] == "thingiverse"
    assert d["id"] == "12345"
    assert d["title"] == "Laser Cut Flower"
    assert d["author"] == "alice"
    assert d["license"] == "CC0"
    assert d["description"] == "Un fiore da tagliare al laser."
    assert d["tags"] == ["laser", "cut", "flower"]
    assert d["url"] == "https://www.thingiverse.com/thing:12345"
    assert d["kind"] == "laser_vector"  # tag laser/cut
    assert len(d["files"]) == 2
    f0 = d["files"][0]
    assert f0["id"] == "501"
    assert f0["name"] == "flower.dxf"
    assert f0["size"] == 1234
    assert f0["format"] == "dxf"
    assert f0["formatted_size"] == "1.2 KB"
    assert f0["download_count"] == 10
    assert f0["download_url"] == "https://cdn.thingiverse/files/501.dxf"
    assert f0["url"] == f0["download_url"]  # campo usabile per il download
    f1 = d["files"][1]
    assert f1["size"] is None  # size 0 -> ignota
    assert f1["format"] == "svg"


def test_detail_kind_default_3d_model(monkeypatch):
    """Tag senza keyword laser -> kind 3d_model."""
    monkeypatch.setenv("ORCAFORGE_THINGIVERSE_KEY", KEY)
    detail = dict(DETAIL, tags=["3d printing", "fdm"], license=None)

    def handler(request):
        if request.url.path == "/things/12345":
            return httpx.Response(200, json=detail)
        return httpx.Response(200, json=[])

    async def _run():
        async with _client(handler) as client:
            return await thingiverse.detail("12345", client=client)

    d = asyncio.run(_run())
    assert d["kind"] == "3d_model"
    assert d["license"] is None
    assert d["files"] == []


def test_download_url_direct():
    """download_url() = URL diretta CDN dal file (no rete, no token)."""

    async def _run():
        direct = await thingiverse.download_url(FILES[0])
        via_url = await thingiverse.download_url(
            {"url": "https://cdn.thingiverse/files/9.stl"}
        )
        return direct, via_url

    direct, via_url = asyncio.run(_run())
    assert direct == "https://cdn.thingiverse/files/501.dxf"
    assert via_url == "https://cdn.thingiverse/files/9.stl"


def test_download_url_missing_raises():
    """File senza URL -> SiteError."""

    async def _run():
        return await thingiverse.download_url({"id": "1", "name": "x.stl"})

    with pytest.raises(SiteError):
        asyncio.run(_run())

    async def _run2():
        return await thingiverse.download_url("non-dict")

    with pytest.raises(SiteError):
        asyncio.run(_run2())


def test_search_without_key_offline(monkeypatch):
    """Senza chiave -> SiteError(401) SENZA chiamata di rete."""
    monkeypatch.delenv("ORCAFORGE_THINGIVERSE_KEY", raising=False)
    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(401, text="unauthorized")

    async def _run():
        async with _client(handler) as client:
            return await thingiverse.search("clamp", limit=20, client=client)

    with pytest.raises(SiteError) as exc:
        asyncio.run(_run())
    assert exc.value.status == 401
    assert calls == []  # nessuna richiesta spedita


def test_detail_without_key_offline(monkeypatch):
    """Senza chiave -> SiteError(401) SENZA chiamata di rete (detail)."""
    monkeypatch.delenv("ORCAFORGE_THINGIVERSE_KEY", raising=False)
    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(401, text="unauthorized")

    async def _run():
        async with _client(handler) as client:
            return await thingiverse.detail(12345, client=client)

    with pytest.raises(SiteError) as exc:
        asyncio.run(_run())
    assert exc.value.status == 401
    assert calls == []
