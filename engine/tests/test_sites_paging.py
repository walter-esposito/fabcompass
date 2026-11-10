"""Ricerca siti a pagine: ogni sito riceve la sua pagina, SVGRepo una
richiesta sola per tutte le pagine, has_more nella risposta HTTP."""

import asyncio
import json

import httpx
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.sites import (makeronline, makerworld, search,
                                   snapmaker, svgrepo, thingiverse,
                                   wikimedia)


def _run(handler, fn):
    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await fn(c)
    return asyncio.run(main())


def test_thingiverse_chiede_la_pagina(monkeypatch):
    monkeypatch.setenv("ORCAFORGE_THINGIVERSE_KEY", "K")
    seen = []

    def handler(req):
        seen.append(dict(req.url.params))
        return httpx.Response(200, json={"hits": [{"id": 1, "name": "a"}]})

    _run(handler, lambda c: thingiverse.search("clamp", limit=8, client=c, page=3))
    assert seen[0]["page"] == "3" and seen[0]["per_page"] == "8"


def test_snapmaker_pagina_successiva():
    seen = []

    def handler(req):
        seen.append(dict(req.url.params))
        return httpx.Response(200, json={"data": {"list": [], "total": 0}})

    _run(handler, lambda c: snapmaker.search("clamp", limit=8, client=c, page=2))
    assert len(seen) == 1 and seen[0]["page"] == "2" and seen[0]["pageSize"] == "8"


def test_makeronline_pagina_nel_body():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json={"code": 200, "data": {"list": []}})

    _run(handler, lambda c: makeronline.search("buddha", limit=8, client=c, page=4))
    assert bodies[0]["page"] == 4 and bodies[0]["page_size"] == 8


def test_wikimedia_offset():
    seen = []

    def handler(req):
        seen.append(dict(req.url.params))
        return httpx.Response(200, json={"query": {"pages": {}}})

    _run(handler, lambda c: wikimedia.search("gear", limit=8, client=c, page=3))
    assert seen[0]["gsrlimit"] == "16" and seen[0]["gsroffset"] == "32"


def test_makerworld_page_offset():
    """MakerWorld: entrambi i designType (0 e 1) con offset =
    (page-1)*limit (page 3, limit 8 -> offset 16, limit 8)."""
    seen = []

    def handler(req):
        assert req.url.host == "makerworld.com"
        assert req.url.path == "/api/v1/search-service/select/design2"
        seen.append(dict(req.url.params))
        return httpx.Response(200, json={"total": 0, "hits": []})

    _run(handler, lambda c: makerworld.search("laser", limit=8, client=c,
                                              page=3))
    assert len(seen) == 2
    assert {p["designType"] for p in seen} == {"0", "1"}
    for p in seen:
        assert p["offset"] == "16" and p["limit"] == "8"
        assert p["keyword"] == "laser" and p["orderBy"] == "hotScore"


def test_svgrepo_una_richiesta_per_tutte_le_pagine():
    data = [{"id": str(i), "title": f"t{i}", "svg": f"https://www.svgrepo.com/download/{i}/x{i}.svg"}
            for i in range(10)]
    calls = []

    def handler(req):
        calls.append(req.url)
        return httpx.Response(200, json={"data": data})

    async def fn(c):
        p1 = await svgrepo.search("flower", limit=4, client=c)
        p2 = await svgrepo.search("flower", limit=4, client=c, page=2)
        p3 = await svgrepo.search("flower", limit=4, client=c, page=3)
        return p1, p2, p3

    p1, p2, p3 = _run(handler, fn)
    assert len(calls) == 1
    assert [len(p) for p in (p1, p2, p3)] == [4, 4, 2]
    assert {r["id"] for r in p1}.isdisjoint({r["id"] for r in p2})


class _Src:
    def __init__(self, n):
        self.n = n
        self.pages = []

    async def search(self, query, limit=20, client=None, page=1):
        self.pages.append(page)
        count = max(0, min(limit, self.n - (page - 1) * limit))
        return [{"id": f"{page}-{i}"} for i in range(count)]


def test_paged_search_mescola_e_dice_chi_ha_altro(monkeypatch):
    a, b = _Src(20), _Src(3)
    monkeypatch.setattr(search, "SOURCES", [("a", a), ("b", b)])
    res, errors, more = asyncio.run(search.paged_search("x", page=1, per_source=5, client=object()))
    assert len(res) == 8 and res[0]["id"] == "1-0" and errors == []
    assert more == ["a"]
    res2, _, _ = asyncio.run(search.paged_search("x", page=2, per_source=5, client=object()))
    assert a.pages == [1, 2] and len(res2) == 5


def test_endpoint_paginato(monkeypatch):
    a = _Src(12)
    monkeypatch.setattr(search, "SOURCES", [("a", a)])
    monkeypatch.setattr(main_mod, "SOURCE_NAMES", ["a"])
    with TestClient(main_mod.app) as client:
        r = client.get("/api/sites/search", params={"q": "gear", "page": 2, "per_source": 5}).json()
    assert r["page"] == 2 and len(r["results"]) == 5 and r["has_more"] is True
