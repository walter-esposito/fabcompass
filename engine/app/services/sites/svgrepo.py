"""Adapter SVGRepo (https://www.svgrepo.com) - vettoriali SVG, no-auth.

API:
    GET https://www.svgrepo.com/api/search?keyword={q}
    -> {data:[{svg, preview_url, ...}], total}

Ogni item e' SINGLE-FILE: `svg` = URL di download diretta del .svg,
`preview_url` = thumbnail. NIENTE detail-by-id: l'adapter mantiene una
cache in-process bounded (id -> item della search corrente) e detail()
su un id non cacheato alza SiteError(status=404) "cerca prima su
/cerca". id = URL diretta .svg (identificativo unico disponibile).
L'endpoint e' 429 rate-limited da molte reti: l'implementazione segue
la shape documentata (test con httpx.MockTransport, no rete live).

Item normalizzato (search):
    {source, id, title, author, thumbnail, license, kind, downloads, url}

kind: "laser_vector"; format file: "svg".
"""

from __future__ import annotations

import time
from urllib.parse import quote

import httpx

from .base import SiteError, fetch_json, _first_str

SEARCH_URL = "https://www.svgrepo.com/api/search"
# Cache in-process bounded: id -> item (insertion order). L'API non ha
# detail-by-id, quindi l'unico contesto di un id e' la search eseguita
# in questo processo.
_CACHE: dict[str, dict] = {}
_CACHE_MAX = 200


def _clean_name(url: str, fallback: str) -> str:
    """Nome file dall'URL (senza query string) con fallback."""
    return str(url).split("?", 1)[0].rsplit("/", 1)[-1] or fallback


def _tags(item: dict) -> list[str]:
    """Tag: lista di str o stringa separata da virgola (difensivo)."""
    tag = item.get("tags")
    if isinstance(tag, list):
        return [t.strip() for t in tag if isinstance(t, str) and t.strip()]
    if isinstance(tag, str):
        return [t.strip() for t in tag.split(",") if t.strip()]
    return []


def _raw_svg(item: dict) -> str | None:
    """URL diretta di download del .svg (campo `svg`)."""
    return _first_str(item, ("svg", "svg_url", "svgUrl"))


def _item_id(item: dict, index: int) -> str:
    """id = URL diretta .svg (unica); fallback numerato se assente."""
    svg = _raw_svg(item)
    return svg if svg else f"svgrepo-{index + 1}"


def _item_name(item: dict, svg: str | None) -> str:
    """Titolo: name/title dell'item, altrimenti nome file dall'URL svg."""
    return _first_str(item, ("name", "title", "label")) or (
        _clean_name(svg, "svg") if svg else "svg"
    )


def _norm_search(item: dict, index: int) -> dict:
    """Item della search -> forma normalizzata (single-file SVG)."""
    svg = _raw_svg(item)
    return {
        "source": "svgrepo",
        "id": _item_id(item, index),
        "title": _item_name(item, svg),
        "author": None,  # l'API non espone l'autore per item
        "thumbnail": _first_str(
            item, ("preview_url", "previewUrl", "thumbnail", "preview")
        ),
        "license": None,  # non esposta per item (verificare sul sito)
        "kind": "laser_vector",
        "downloads": None,
        "url": svg
        or _first_str(item, ("preview_url", "previewUrl"))
        or "",
    }


def _norm_detail(item: dict, index: int) -> dict:
    """Item della search -> forma detail (con files per il download)."""
    svg = _raw_svg(item)
    rid = _item_id(item, index)
    files: list[dict] = []
    if svg:
        files.append(
            {
                "id": rid,
                "name": _clean_name(svg, "immagine.svg"),
                "size": None,  # l'API non espone le dimensioni
                "format": "svg",
                "svg": svg,
                "url": svg,
            }
        )
    return {
        "source": "svgrepo",
        "id": rid,
        "title": _item_name(item, svg),
        "author": None,
        "license": None,
        "description": _first_str(item, ("description", "desc")),
        "tags": _tags(item),
        "url": svg or _first_str(item, ("preview_url", "previewUrl")) or "",
        "files": files,
    }


def _remember(details: list[dict]) -> None:
    """Aggiorna la cache bounded (evince i piu' vecchi, insertion order)."""
    for item in details:
        _CACHE[item["id"]] = item
    while len(_CACHE) > _CACHE_MAX:
        oldest = next(iter(_CACHE))
        del _CACHE[oldest]


# Risposte grezze della search (url -> (istante, payload)): le pagine
# successive non rifanno la richiesta (SVGRepo limita molto: 429).
_RAW: dict[str, tuple[float, dict]] = {}
_RAW_TTL_S = 15 * 60


async def _fetch_cached(client: httpx.AsyncClient, url: str) -> dict:
    now = time.time()
    hit = _RAW.get(url)
    if hit and now - hit[0] < _RAW_TTL_S:
        return hit[1]
    payload = await fetch_json(client, "GET", url)
    if len(_RAW) >= 20:
        _RAW.pop(next(iter(_RAW)))
    _RAW[url] = (now, payload)
    return payload


async def search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
    page: int = 1,
) -> list[dict]:
    """Cerca SVG per keyword (no auth, ricerca server-side).

    Ritorna al massimo `limit` item normalizzati e li memorizza nella
    cache in-process (per detail()). `client=None` -> client creato e
    chiuso internamente.
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        url = f"{SEARCH_URL}?keyword={quote((query or '').strip())}"
        try:
            payload = await _fetch_cached(client, url)
        except SiteError as exc:
            if exc.status == 429:
                raise SiteError(
                    "SVGRepo sta limitando le richieste da questa rete (troppe "
                    "richieste): riprova tra qualche minuto",
                    status=429,
                    retry_after=exc.retry_after,
                ) from None
            raise
        data = payload.get("data")
        if isinstance(data, dict):  # difensivo: forma avvolta
            data = data.get("list", data.get("items", []))
        if not isinstance(data, list):
            data = []
        # l'API non pagina: le pagine dell'app sono fette della stessa risposta
        start = (max(1, page) - 1) * max(1, limit)
        items = [i for i in data if isinstance(i, dict)][start: start + max(1, limit)]
        details = [_norm_detail(i, n) for n, i in enumerate(items, start)]
        _remember(details)
        return [_norm_search(i, n) for n, i in enumerate(items, start)]
    finally:
        if own:
            await client.aclose()


async def detail(
    rid: int | str,
    client: httpx.AsyncClient | None = None,
) -> dict:
    """Item SVGRepo precedentemente visto in una search (cache in-process).

    L'API non ha detail-by-id: id non cacheato -> SiteError(status=404)
    "cerca prima su /cerca". `client` e' accettato per allineare la firma
    (non usato: nessuna chiamata di rete).
    """
    item = _CACHE.get(str(rid).strip())
    if item is None:
        raise SiteError(
            "SVGRepo: id non in cache, cerca prima su /cerca",
            status=404,
        )
    return item


async def download_url(
    file: dict,
    client: httpx.AsyncClient | None = None,
) -> str:
    """URL diretta di download del file SVG (campo `svg` del file).

    Se il file non espone l'URL -> SiteError. `client` e' accettato per
    allineare la firma (non usato: nessuna chiamata di rete).
    """
    if not isinstance(file, dict):
        raise SiteError("download_url: file non valido")
    url = _first_str(file, ("svg", "url", "download_url"))
    if not url:
        raise SiteError("download_url: URL svg assente nel file")
    return url
