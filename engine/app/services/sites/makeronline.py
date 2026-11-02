"""Adapter MakerOnline (https://www.makeronline.com).

API:
- search:        POST /api/search/model  {"keyword","page","page_size","print_type":0}
- detail:        GET  /api/mold/detail?id=<mold_id>
- download_url:  POST /api/file/get-download-url {"id":<file_id>} (serve il token)

Item normalizzato (search):
    {source, id, title, author, thumbnail, license, kind, downloads, url}

La licenza in API e' un codice int (8 = "Standard Digital File
License", verificato sul sito). I codici non mappati sono resi come
"Licenza MakerOnline (codice N)" per non dichiarare diritti errati.
download_url() richiede ORCAFORGE_MO_TOKEN; senza token l'API risponde
401 -> SiteError(status=401).
"""

from __future__ import annotations


import httpx

from .. import credentials
from .base import SiteError, fetch_json, _first_str

BASE = "https://www.makeronline.com/api"
SEARCH_URL = BASE + "/search/model"
DETAIL_URL = BASE + "/mold/detail"
DOWNLOAD_URL = BASE + "/file/get-download-url"
PRINT_TYPE = 0  # 0 = All (verificato live 2026-10-31: piu' completo di 1=FDM);
# fallback 1 se 0 venisse ritirato dall'API.
SITE_MODEL_URL = "https://www.makeronline.com/model/{id}.html"
TOKEN_ENV = "ORCAFORGE_MO_TOKEN"

# Mappatura codice int -> nome licenza (solo codici verificati sul sito).
LICENSE_CODES = {
    8: "Standard Digital File License",
}


def _auth_headers(token: str | None = None) -> dict[str, str] | None:
    """Header Authorization solo se c'e' un token (salvato nell'app o
    ORCAFORGE_MO_TOKEN)."""
    token = (token if token is not None else credentials.get("makeronline_token")).strip()
    if not token:
        return None
    return {"Authorization": f"Bearer {token}"}


def _license_label(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, int):
        return LICENSE_CODES.get(value) or f"Licenza MakerOnline (codice {value})"
    return str(value)


def _items(payload: dict) -> list[dict]:
    """Estrae la lista item da data.data (difensivo su data lista)."""
    data = payload.get("data")
    if isinstance(data, dict):
        for key in ("data", "list", "items", "results", "records"):
            value = data.get(key)
            if isinstance(value, list):
                return [i for i in value if isinstance(i, dict)]
        return []
    if isinstance(data, list):
        return [i for i in data if isinstance(i, dict)]
    return []


def _ext(name) -> str:
    if not name:
        return ""
    suffix = str(name).rsplit(".", 1)[-1].lower()
    return suffix if suffix and len(suffix) <= 6 else ""


def _norm_list(item: dict) -> dict:
    mid = item.get("mold_id", item.get("id"))
    return {
        "source": "makeronline",
        "id": str(mid) if mid is not None else "",
        "title": _first_str(item, ("title", "name")) or "",
        "author": _first_str(
            item, ("user_name", "show_user_name", "user_display_name", "creator")
        ),
        "thumbnail": _first_str(item, ("mold_image", "image", "thumbnail", "cover")),
        "license": _license_label(item.get("license")),
        "kind": "3d_model",
        "downloads": item.get("download_num")
        if isinstance(item.get("download_num"), int)
        else None,
        "url": _first_str(item, ("target_url", "url"))
        or (SITE_MODEL_URL.format(id=mid) if mid is not None else ""),
    }


async def search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
    page: int = 1,
) -> list[dict]:
    """Cerca modelli MakerOnline per keyword (ricerca server-side).

    Ritorna al massimo `limit` item normalizzati.
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        body = {
            "keyword": query or "",
            "page": max(1, page),
            "page_size": max(1, limit),
            "print_type": PRINT_TYPE,
        }
        # Ricerca ANONIMA: funziona senza token. NON inviare il token: se
        # e' scaduto o errato l'API risponde 401 e MakerOnline sparirebbe
        # dai risultati (prima funzionava, "ora no" dopo aver salvato un
        # token non valido). Il token serve solo al download diretto.
        payload = await fetch_json(
            client, "POST", SEARCH_URL, json_body=body
        )
        items = _items(payload)
        return [_norm_list(i) for i in items[: max(1, limit)]]
    finally:
        if own:
            await client.aclose()


async def detail(
    model_id: int | str,
    client: httpx.AsyncClient | None = None,
) -> dict:
    """Dettagli di un modello MakerOnline (mold_id).

    Ritorna metadati + files (file_id/nome/dimensione/formato) pronti
    per download_url(file_id).
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        # Dettaglio ANONIMO (come la ricerca): niente token, cosi' un token
        # scaduto non blocca la navigazione. Il token serve solo al download.
        payload = await fetch_json(
            client, "GET", f"{DETAIL_URL}?id={model_id}"
        )
        data = payload.get("data")
        if not isinstance(data, dict):
            raise SiteError(f"detail: payload non atteso per id {model_id}")
        mid = data.get("id", model_id)

        files: list[dict] = []
        for f in data.get("files") or []:
            if not isinstance(f, dict):
                continue
            size = f.get("file_size")
            files.append(
                {
                    "id": str(f.get("file_id")),
                    "name": f.get("file_name") or "",
                    "size": size if isinstance(size, int) else None,
                    "format": _ext(f.get("file_name")),
                }
            )

        tags: list[str] = []
        t = data.get("tags")
        if isinstance(t, list):
            tags = [x for x in t if isinstance(x, str) and x.strip()]
        elif isinstance(t, str) and t.strip():
            tags = [x for x in t.split(",") if x.strip()]
        if not tags:
            for c in data.get("categories") or []:
                if isinstance(c, dict):
                    n = c.get("name")
                    if isinstance(n, str) and n.strip():
                        tags.append(n)

        return {
            "source": "makeronline",
            "id": str(mid) if mid is not None else str(model_id),
            "title": _first_str(data, ("title", "name")) or "",
            "author": _first_str(
                data, ("user_name", "show_user_name", "user_display_name", "creator")
            ),
            "license": _license_label(data.get("license")),
            "description": _first_str(data, ("desc", "description", "content")),
            "tags": tags,
            "url": _first_str(data, ("target_url", "url"))
            or SITE_MODEL_URL.format(id=mid),
            "files": files,
        }
    finally:
        if own:
            await client.aclose()


def _extract_url(value) -> str:
    """Estrae l'URL (firmato) da data (str, dict o lista), ricorsivo."""
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, dict):
        url = _first_str(value, ("url", "download_url", "signed_url", "file_url", "link"))
        if url:
            return url
    if isinstance(value, list):
        for item in value:
            found = _extract_url(item)
            if found:
                return found
    raise SiteError("download_url: nessuna URL nella risposta")


async def download_url(
    file_id: int | str | dict,
    client: httpx.AsyncClient | None = None,
) -> str:
    """URL (firmata) per scaricare un file MakerOnline.

    `file_id` e' l'id numerico del file (chiamata by-rid,
    retrocompatibile) oppure il file dict del detail (da cui viene
    letto il campo "id"): contratto uniforme adapter
    download_url(file). Richiede ORCAFORGE_MO_TOKEN; senza token
    l'API risponde 401 -> SiteError(status=401).
    """
    if isinstance(file_id, dict):
        file_id = file_id.get("id")
    if file_id is None:
        raise SiteError("download_url: id file assente")
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        payload = await fetch_json(
            client, "POST", DOWNLOAD_URL,
            json_body={"id": int(file_id)},
            headers=_auth_headers(),
        )
        if payload.get("code") not in (0, None):
            raise SiteError(f"download_url: {payload.get('message', 'errore API')}")
        return _extract_url(payload.get("data"))
    finally:
        if own:
            await client.aclose()


async def verify_token(token: str, client: httpx.AsyncClient | None = None) -> None:
    """Prova il token chiedendo il link di download di un file reale (il
    primo file del primo risultato di una ricerca): e' l'unica operazione
    che richiede il token. Nessun file viene scaricato. SiteError con un
    messaggio comprensibile se il token non va."""
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        found = await search("box", limit=5, client=client)
        file_id = None
        for item in found:
            files = (await detail(item["id"], client=client)).get("files") or []
            ids = [str(f.get("id")) for f in files if str(f.get("id")).isdigit()]
            if ids:
                file_id = ids[0]
                break
        if file_id is None:
            raise SiteError("MakerOnline: nessun file su cui provare il token, riprova")
        try:
            payload = await fetch_json(
                client, "POST", DOWNLOAD_URL,
                json_body={"id": int(file_id)},
                headers=_auth_headers(token),
            )
        except SiteError as exc:
            if exc.status in (401, 403):
                raise SiteError(
                    "MakerOnline ha rifiutato il token: probabilmente è scaduto o "
                    "incompleto. Rientra nel sito e copialo di nuovo",
                    status=exc.status,
                ) from None
            raise
        if payload.get("code") not in (0, None):
            raise SiteError(
                f"MakerOnline ha rifiutato il token: {payload.get('message', 'errore')}",
                status=401,
            )
    finally:
        if own:
            await client.aclose()
