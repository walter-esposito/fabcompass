"""Adapter Wikimedia Commons (SVG con licenza libera), offline su
httpx.MockTransport con la forma reale della risposta MediaWiki
(verificata live 2026-11-01)."""

import asyncio

import httpx
import pytest

from app.services.sites import base as sites_base
from app.services.sites import wikimedia
from app.services.sites.base import SiteError


def _page(index, title, mime="image/svg+xml", license="CC0", artist="<a href='x'>Ada</a>"):
    return {
        "pageid": index, "ns": 6, "title": title, "index": index,
        "imageinfo": [{
            "url": f"https://upload.wikimedia.org/x/{title[5:]}",
            "thumburl": f"https://upload.wikimedia.org/thumb/{title[5:]}.png",
            "descriptionurl": f"https://commons.wikimedia.org/wiki/{title}",
            "mime": mime, "size": 1234,
            "extmetadata": {
                "LicenseShortName": {"value": license},
                "Artist": {"value": artist},
                "ImageDescription": {"value": "<p>Ingranaggio &amp; dente</p>"},
            },
        }],
    }


def _run(handler, coro_fn):
    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await coro_fn(c)
    return asyncio.run(main())


def test_search_solo_svg_in_ordine_e_ripulito():
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        assert request.headers["user-agent"].startswith("FabCompass/")
        assert "github.com" in request.headers["user-agent"]   # policy API Wikimedia
        return httpx.Response(200, json={"query": {"pages": {
            "3": _page(3, "File:Terzo.svg"),
            "1": _page(1, "File:Gear logo icon.svg"),
            "2": _page(2, "File:Foto.jpg", mime="image/jpeg"),
        }}})

    out = _run(handler, lambda c: wikimedia.search("gear", limit=5, client=c))
    assert seen["gsrsearch"] == "gear filetype:drawing" and seen["gsrnamespace"] == "6"
    assert [r["id"] for r in out] == ["Gear logo icon.svg", "Terzo.svg"]   # niente JPG
    first = out[0]
    assert first == {
        "source": "wikimedia", "id": "Gear logo icon.svg", "title": "Gear logo icon",
        "author": "Ada", "thumbnail": "https://upload.wikimedia.org/thumb/Gear logo icon.svg.png",
        "license": "CC0", "kind": "laser_vector", "downloads": None,
        "url": "https://commons.wikimedia.org/wiki/File:Gear logo icon.svg",
    }


def test_detail_e_download_url():
    def handler(request):
        assert request.url.params["titles"] == "File:Gear logo icon.svg"
        return httpx.Response(200, json={"query": {"pages": {
            "1": _page(1, "File:Gear logo icon.svg", license="CC BY 4.0")}}})

    d = _run(handler, lambda c: wikimedia.detail("Gear logo icon.svg", client=c))
    assert d["license"] == "CC BY 4.0" and d["description"] == "Ingranaggio & dente"
    (f,) = d["files"]
    assert f == {"id": "Gear logo icon.svg", "name": "Gear_logo_icon.svg", "size": 1234,
                 "format": "svg", "url": "https://upload.wikimedia.org/x/Gear logo icon.svg"}
    assert asyncio.run(wikimedia.download_url(f)) == f["url"]


def test_detail_inesistente_o_non_svg():
    def missing(request):
        return httpx.Response(200, json={"query": {"pages": {
            "-1": {"ns": 6, "title": "File:Boh.svg", "missing": ""}}}})

    with pytest.raises(SiteError) as exc:
        _run(missing, lambda c: wikimedia.detail("Boh.svg", client=c))
    assert exc.value.status == 404

    def jpg(request):
        return httpx.Response(200, json={"query": {"pages": {
            "1": _page(1, "File:Foto.jpg", mime="image/jpeg")}}})

    with pytest.raises(SiteError, match="non e' un disegno SVG"):
        _run(jpg, lambda c: wikimedia.detail("Foto.jpg", client=c))
