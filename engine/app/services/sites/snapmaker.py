"""Adapter Snapmaker Space (https://space.snapmaker.com/en).

L'API pubblica (https://api.snapmaker.com/api/model) NON supporta la
ricerca per keyword lato server: search() scarica le pagine del catalogo
(parallelle), filtra i termini lato client su nome+autore e ritorna gli
item normalizzati. detail() espone descrizione, tag, licenza e file 3MF.

Item normalizzato (search):
    {source, id, title, author, thumbnail, license, kind, downloads, url}

Nota: il server ignora il parametro pageSize e risponde a blocchi di 15,
quindi il numero di pagine e' calcolato da total (tetto MAX_PAGES).
"""

from __future__ import annotations

import asyncio

import httpx

from .base import SiteError, fetch_json, _first_str

API = "https://api.snapmaker.com/api/model"
LIST_URL = API + "/list"
SITE_MODEL_URL = "https://space.snapmaker.com/en/model/{id}"
PAGE_SIZE = 20  # parametro richiesto; il server risponde comunque a blocchi di 15
MAX_PAGES = 20  # tetto di sicurezza sul numero di pagine scaricate
LICENSE_LABEL = "Uso personale, non commerciale"


def _models(payload: dict) -> list[dict]:
    """Estrae la lista dei modelli da una pagina (data.models, difensivo)."""
    data = payload.get("data")
    if isinstance(data, dict):
        models = data.get("models")
        if isinstance(models, list):
            return [m for m in models if isinstance(m, dict)]
    if isinstance(data, list):
        return [m for m in data if isinstance(m, dict)]
    return []


def _total(payload: dict) -> int | None:
    """Legge page.total da una pagina (None se assente o non int)."""
    page = payload.get("page")
    if isinstance(page, dict):
        total = page.get("total")
        if isinstance(total, int):
            return total
    return None


def _terms(query: str) -> list[str]:
    return [t for t in (query or "").lower().split() if t]


def _matches(terms: list[str], name: str, creator: str) -> bool:
    """True se tutti i termini compaiono in nome+autore (AND, case-insens)."""
    if not terms:
        return True
    hay = f"{name or ''} {creator or ''}".lower()
    return all(t in hay for t in terms)


def _license(data: dict) -> str | None:
    """Nome dell'oggetto copyright se presente, altrimenti etichetta fissa."""
    cp = data.get("copyright")
    if isinstance(cp, dict):
        return _first_str(cp, ("name", "title")) or LICENSE_LABEL
    if cp:
        return LICENSE_LABEL
    return None


def _site_url(model_id) -> str:
    return SITE_MODEL_URL.format(id=model_id)


def _norm_list(item: dict) -> dict:
    mid = item.get("id")
    return {
        "source": "snapmaker",
        "id": str(mid) if mid is not None else "",
        "title": _first_str(item, ("name", "title")) or "",
        "author": _first_str(item, ("creator", "author", "user_name")),
        "thumbnail": _first_str(item, ("pic", "thumbnail", "image", "cover")),
        "license": None,  # la lista non espone la licenza (solo detail)
        "kind": "3d_model",
        "downloads": None,  # l'API lista non espone il conteggio download
        "url": _site_url(mid) if mid is not None else "",
    }


async def search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
) -> list[dict]:
    """Cerca modelli Snapmaker filtrando i termini di `query` lato client.

    L'API non supporta keyword server-side: si scaricano le pagine in
    parallelo (1..ceil(total/osservato), o 1..MAX_PAGES se l'API non
    riporta total; le pagine oltre il catalogo falliscono e vengono
    scartate), poi si filtrano nome+autore (AND) e si ritorna al massimo
    `limit` item. `client=None` -> client creato e chiuso internamente.
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        first = await fetch_json(
            client, "GET", f"{LIST_URL}?page=1&pageSize={PAGE_SIZE}"
        )
        models = _models(first)
        total = _total(first)
        observed = max(1, len(models))
        # total assente dal payload (API senza info pagina): si copre
        # fino al tetto MAX_PAGES; le pagine oltre il catalogo 404 e
        # vengono scartate da gather(return_exceptions=True).
        pages_needed = (
            min((total + observed - 1) // observed, MAX_PAGES) if total
            else MAX_PAGES
        )

        if pages_needed > 1:

            async def _page(n: int) -> list[dict]:
                payload = await fetch_json(
                    client, "GET", f"{LIST_URL}?page={n}&pageSize={PAGE_SIZE}"
                )
                return _models(payload)

            rest = await asyncio.gather(
                *[_page(n) for n in range(2, pages_needed + 1)],
                return_exceptions=True,
            )
            for chunk in rest:
                if isinstance(chunk, list):
                    models.extend(chunk)

        terms = _terms(query)
        out: list[dict] = []
        for m in models:
            if not _matches(terms, m.get("name") or "", m.get("creator") or ""):
                continue
            out.append(_norm_list(m))
            if len(out) >= limit:
                break
        return out
    finally:
        if own:
            await client.aclose()


async def detail(
    model_id: int | str,
    client: httpx.AsyncClient | None = None,
) -> dict:
    """Dettagli di un modello Snapmaker (id numerico dell'API).

    Ritorna metadati normalizzati + files (il 3MF del campo `model`,
    con l'URL di download nel file dict).
    size e' None quando l'API riporta 0 (ignoto).
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        payload = await fetch_json(client, "GET", f"{API}/detail/{model_id}")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise SiteError(f"detail: payload non atteso per id {model_id}")
        mid = data.get("id", model_id)

        model_url = _first_str(data, ("model",))
        fmt = "3mf"
        if model_url:
            suffix = str(model_url).rsplit(".", 1)[-1].lower()
            if suffix and len(suffix) <= 5:
                fmt = suffix
        files: list[dict] = []
        if model_url:
            path = str(model_url).split("?", 1)[0].rsplit("/", 1)[-1]
            size = data.get("size")
            files.append(
                {
                    "id": str(mid),
                    "name": path or "model",
                    "size": size if isinstance(size, int) and size > 0 else None,
                    "format": fmt,
                    "url": str(model_url),
                }
            )

        tag = data.get("tag")
        tags: list[str] = []
        if isinstance(tag, str):
            tags = [t.strip() for t in tag.split(",") if t.strip()]

        return {
            "source": "snapmaker",
            "id": str(mid) if mid is not None else str(model_id),
            "title": _first_str(data, ("name", "title")) or "",
            "author": _first_str(data, ("creator", "author", "user_name")),
            "license": _license(data),
            "description": _first_str(data, ("description", "desc", "content")),
            "tags": tags,
            "url": _site_url(mid) if mid is not None else "",
            "files": files,
        }
    finally:
        if own:
            await client.aclose()
