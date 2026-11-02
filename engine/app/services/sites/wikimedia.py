"""Adapter Wikimedia Commons (https://commons.wikimedia.org) - disegni SVG
con licenza libera (pubblico dominio, CC0, CC BY, CC BY-SA), no-auth.

API ufficiale MediaWiki (https://commons.wikimedia.org/w/api.php),
verificata live 2026-11-01:
- search: action=query&generator=search&gsrnamespace=6 (namespace File)
  &gsrsearch="<q> filetype:drawing" (SVG/disegni vettoriali)
  &prop=imageinfo&iiprop=url|mime|size|extmetadata&iiurlwidth=240
  -> query.pages{...}: title "File:Nome.svg", imageinfo[0] con url
  (file originale su upload.wikimedia.org), thumburl (anteprima PNG),
  descriptionurl, size, mime, extmetadata{LicenseShortName, Artist,
  ImageDescription} (HTML: ripulito).
- detail: stessa query con titles=File:<id>.
L'uso dell'API richiede un User-Agent descrittivo con un contatto
(base.USER_AGENT). Solo file image/svg+xml.

id = nome del file senza il prefisso "File:" (es. "Gear logo icon.svg").
Item normalizzato (search):
    {source, id, title, author, thumbnail, license, kind, downloads, url}
kind: "laser_vector"; format file: "svg".
"""

from __future__ import annotations

import html
import re
from urllib.parse import urlencode

import httpx

from .base import SiteError, fetch_json

API_URL = "https://commons.wikimedia.org/w/api.php"
SVG_MIME = "image/svg+xml"
_FIELDS = "LicenseShortName|Artist|ImageDescription"


def _strip_html(value) -> str | None:
    """Testo semplice da un campo extmetadata (spesso HTML)."""
    if not isinstance(value, str):
        return None
    text = html.unescape(re.sub(r"<[^>]+>", " ", value))
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def _meta(info: dict, key: str) -> str | None:
    field = (info.get("extmetadata") or {}).get(key) or {}
    return _strip_html(field.get("value"))


def _base_params(**extra) -> dict:
    params = {
        "action": "query",
        "format": "json",
        "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata",
        "iiextmetadatafilter": _FIELDS,
        "iiurlwidth": 240,
    }
    params.update(extra)
    return params


def _pages(payload: dict) -> list[dict]:
    pages = (payload.get("query") or {}).get("pages") or {}
    items = list(pages.values()) if isinstance(pages, dict) else list(pages)
    # generator=search restituisce "index" = rango di rilevanza
    items.sort(key=lambda p: p.get("index", 0))
    return [p for p in items if isinstance(p, dict)]


def _svg_info(page: dict) -> dict | None:
    infos = page.get("imageinfo") or []
    info = infos[0] if infos and isinstance(infos[0], dict) else None
    if not info or info.get("mime") != SVG_MIME or not info.get("url"):
        return None
    return info


def _file_id(page: dict) -> str:
    return str(page.get("title") or "").split(":", 1)[-1]


def _title(fid: str) -> str:
    return re.sub(r"\.svg$", "", fid, flags=re.I).replace("_", " ")


def _norm_search(page: dict, info: dict) -> dict:
    fid = _file_id(page)
    return {
        "source": "wikimedia",
        "id": fid,
        "title": _title(fid),
        "author": _meta(info, "Artist"),
        "thumbnail": info.get("thumburl"),
        "license": _meta(info, "LicenseShortName"),
        "kind": "laser_vector",
        "downloads": None,
        "url": info.get("descriptionurl") or "",
    }


async def search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
    page: int = 1,
) -> list[dict]:
    """Cerca disegni SVG per keyword (solo file SVG, ordine di rilevanza)."""
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        params = _base_params(
            generator="search",
            gsrsearch=f"{(query or '').strip()} filetype:drawing",
            gsrnamespace=6,
            # piu' risultati del limite: alcuni "drawing" non sono SVG
            gsrlimit=min(50, max(1, limit) * 2),
        )
        if page > 1:  # finestre consecutive dei risultati grezzi
            params["gsroffset"] = (page - 1) * params["gsrlimit"]
        payload = await fetch_json(client, "GET", f"{API_URL}?{urlencode(params)}")
        out: list[dict] = []
        for page in _pages(payload):
            info = _svg_info(page)
            if info:
                out.append(_norm_search(page, info))
            if len(out) >= max(1, limit):
                break
        return out
    finally:
        if own:
            await client.aclose()


async def detail(
    rid: int | str,
    client: httpx.AsyncClient | None = None,
) -> dict:
    """Dettaglio di un file SVG (id = nome file senza "File:")."""
    fid = str(rid).strip()
    if not fid:
        raise ValueError("id vuoto")
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        params = _base_params(titles=f"File:{fid}")
        payload = await fetch_json(client, "GET", f"{API_URL}?{urlencode(params)}")
        pages = _pages(payload)
        page = pages[0] if pages else {}
        if "missing" in page or not page:
            raise SiteError(f"Wikimedia Commons: file {fid} inesistente", status=404)
        info = _svg_info(page)
        if info is None:
            raise SiteError(f"Wikimedia Commons: {fid} non e' un disegno SVG", status=404)
        item = _norm_search(page, info)
        name = _file_id(page).replace(" ", "_")
        return {
            "source": "wikimedia",
            "id": item["id"],
            "title": item["title"],
            "author": item["author"],
            "license": item["license"],
            "description": _meta(info, "ImageDescription"),
            "tags": [],
            "url": item["url"],
            "files": [
                {
                    "id": item["id"],
                    "name": name,
                    "size": info.get("size"),
                    "format": "svg",
                    "url": info["url"],
                }
            ],
        }
    finally:
        if own:
            await client.aclose()


async def download_url(
    file: dict,
    client: httpx.AsyncClient | None = None,
) -> str:
    """URL diretta del file SVG originale (upload.wikimedia.org)."""
    if not isinstance(file, dict) or not file.get("url"):
        raise SiteError("download_url: URL del file assente")
    return str(file["url"])
