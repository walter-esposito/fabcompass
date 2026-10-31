"""Adapter SVGRepo: test OFFLINE (httpx.MockTransport, no rete).

L'endpoint e' 429 rate-limited da molte reti: i test usano la shape
documentata {data:[{svg, preview_url, ...}], total}. Coprono:
- search: parse data -> item laser_vector (id = URL svg, thumbnail da
  preview_url, titolo con fallback dal nome file).
- detail: su id cacheato (dopo search) ritorna l'item con files
  (format svg, url = svg); su id non cacheato -> SiteError(404)
  "cerca prima su /cerca".
- download_url: = URL svg diretta del file; SiteError se assente.
"""

import asyncio

import httpx
import pytest

from app.services.sites import SiteError, svgrepo


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


SVG1 = "https://www.svgrepo.com/download/1001/flower.svg"
SVG2 = "https://www.svgrepo.com/download/1002/leaf.svg"
SVG_MISSING = "https://www.svgrepo.com/download/9999/none.svg"

DATA = [
    {
        "svg": SVG1,
        "preview_url": "https://www.svgrepo.com/preview/1001.jpg",
        "name": "Flower Outline",
        "tags": ["flower", "plant"],
    },
    {"svg": SVG2, "preview_url": "https://www.svgrepo.com/preview/1002.jpg"},
]


def _search_handler(request):
    assert request.method == "GET"
    assert request.url.host == "www.svgrepo.com"
    assert request.url.path == "/api/search"
    assert request.url.params.get("keyword") == "flower"
    return httpx.Response(200, json={"data": DATA, "total": len(DATA)})


def test_search_mapping():
    """Parse data -> item normalizzati laser_vector (single-file svg)."""

    async def _run():
        async with _client(_search_handler) as client:
            return await svgrepo.search("flower", limit=20, client=client)

    results = asyncio.run(_run())
    assert len(results) == 2
    assert all(r["source"] == "svgrepo" for r in results)
    assert all(r["kind"] == "laser_vector" for r in results)
    assert all(r["downloads"] is None for r in results)
    r0 = results[0]
    assert r0["id"] == SVG1  # id = URL svg diretta
    assert r0["title"] == "Flower Outline"  # da name
    assert r0["author"] is None
    assert r0["thumbnail"] == "https://www.svgrepo.com/preview/1001.jpg"
    assert r0["license"] is None
    assert r0["url"] == SVG1
    r1 = results[1]
    assert r1["id"] == SVG2
    assert r1["title"] == "leaf.svg"  # fallback dal nome file dell'URL


def test_search_limit():
    """I risultati sono tagliati a limit."""

    async def _run():
        async with _client(_search_handler) as client:
            return await svgrepo.search("flower", limit=1, client=client)

    results = asyncio.run(_run())
    assert [r["id"] for r in results] == [SVG1]


def test_detail_cached_after_search():
    """Dopo una search, detail(id cacheato) ritorna l'item con files."""

    async def _run():
        async with _client(_search_handler) as client:
            results = await svgrepo.search("flower", limit=10, client=client)
            d = await svgrepo.detail(results[0]["id"], client=client)
            url = await svgrepo.download_url(d["files"][0], client=client)
            return d, url

    d, url = asyncio.run(_run())
    assert d["source"] == "svgrepo"
    assert d["id"] == SVG1
    assert d["title"] == "Flower Outline"
    assert d["tags"] == ["flower", "plant"]
    assert d["url"] == SVG1
    assert len(d["files"]) == 1
    f0 = d["files"][0]
    assert f0["id"] == SVG1
    assert f0["name"] == "flower.svg"
    assert f0["size"] is None
    assert f0["format"] == "svg"
    assert f0["svg"] == SVG1
    assert f0["url"] == SVG1  # campo usabile per il download
    assert url == SVG1  # download_url() = URL svg diretta


def test_detail_uncached_raises_404():
    """Id non cacheato (nessuna search precedente) -> SiteError(404)."""

    async def _run():
        async with _client(_search_handler) as client:
            return await svgrepo.detail(SVG_MISSING, client=client)

    with pytest.raises(SiteError) as exc:
        asyncio.run(_run())
    assert exc.value.status == 404
    assert "/cerca" in exc.value.detail


def test_download_url_missing():
    """File senza URL svg -> SiteError; argomento non dict -> SiteError."""

    async def _run():
        return await svgrepo.download_url({"name": "x.svg"})

    with pytest.raises(SiteError):
        asyncio.run(_run())

    async def _run2():
        return await svgrepo.download_url("non-dict")

    with pytest.raises(SiteError):
        asyncio.run(_run2())
