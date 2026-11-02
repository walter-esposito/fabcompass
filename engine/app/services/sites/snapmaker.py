"""Adapter Snapmaker Space (https://space.snapmaker.com/en).

API (nuova host, confermata anonima live 2026-10-31):
    https://api-models.snapmaker.com/api/model
- search: GET /list?page=N&pageSize=N&keyword=<kw> — keyword SERVER-SIDE;
  risposta {code:200, msg:"success", data:{list:[...], total, page,
  pageSize}}. pageSize = min(limit, 20); se limit > 20 si scarica anche
  la pagina 2. L'antica host api.snapmaker.com e' morta (richiede auth)
  e resta solo fallback per detail.
- detail: GET /detail/{id} — files in printProfiles[] (fileUrl/fileName/
  fileSize, uno per profilo di stampa); shape legacy (campo `model` +
  `size`) resta gestita.

Item normalizzato (search):
    {source, id, title, author, thumbnail, license, kind, downloads, url}
"""

from __future__ import annotations

from urllib.parse import quote

import httpx

from .base import SiteError, fetch_json, _first_str

API = "https://api-models.snapmaker.com/api/model"  # nuova host (anonima, confermata)
LEGACY_API = "https://api.snapmaker.com/api/model"  # vecchia host: morta per list (auth); fallback detail
LIST_URL = API + "/list"
SITE_MODEL_URL = "https://space.snapmaker.com/en/model/{id}"
PAGE_SIZE = 20  # tetto pageSize accettato dall'API
HEADERS = {"Accept": "application/json", "x-custom-site": "Web-Space"}
LICENSE_LABEL = "Uso personale, non commerciale"


def _models(payload: dict) -> list[dict]:
    """Estrae la lista dei modelli da una pagina (data.list, difensivo)."""
    data = payload.get("data")
    if isinstance(data, dict):
        for key in ("list", "models"):
            models = data.get(key)
            if isinstance(models, list):
                return [m for m in models if isinstance(m, dict)]
    if isinstance(data, list):
        return [m for m in data if isinstance(m, dict)]
    return []


def _total(payload: dict) -> int | None:
    """Total risultati (data.total, poi page.total difensivo); None se assente."""
    data = payload.get("data")
    if isinstance(data, dict):
        total = data.get("total")
        if isinstance(total, int):
            return total
    page = payload.get("page")
    if isinstance(page, dict):
        total = page.get("total")
        if isinstance(total, int):
            return total
    return None


def _license(data: dict) -> str | None:
    """Nome dell'oggetto copyright (copyright.name) se presente, altrimenti etichetta fissa."""
    cp = data.get("copyright")
    if isinstance(cp, dict):
        return _first_str(cp, ("name", "title")) or LICENSE_LABEL
    if cp:
        return LICENSE_LABEL
    return None


def _site_url(model_id) -> str:
    return SITE_MODEL_URL.format(id=model_id)


def _ext(name) -> str:
    if not name:
        return ""
    suffix = str(name).rsplit(".", 1)[-1].lower()
    return suffix if suffix and len(suffix) <= 5 else ""


def _clean_name(url: str, fallback: str) -> str:
    """Nome file dall'URL (senza query string) con fallback."""
    return str(url).split("?", 1)[0].rsplit("/", 1)[-1] or fallback


def _tags(data: dict) -> list[str]:
    """Tag: lista (nuova shape) o stringa separata da virgola (shape legacy)."""
    tag = data.get("tags")
    if tag is None:
        tag = data.get("tag")
    if isinstance(tag, list):
        return [t.strip() for t in tag if isinstance(t, str) and t.strip()]
    if isinstance(tag, str):
        return [t.strip() for t in tag.split(",") if t.strip()]
    return []


def _file_size(value) -> int | None:
    return value if isinstance(value, int) and value > 0 else None


def _files(data: dict, mid) -> list[dict]:
    """Files di download dal detail.

    Nuova shape: printProfiles[] con fileUrl/fileName/fileSize (un file
    per profilo di stampa). Fallback: fileUrl top-level (nuova shape) o
    campo `model` + `size` (shape legacy).
    """
    files: list[dict] = []
    for p in data.get("printProfiles") or []:
        if not isinstance(p, dict):
            continue
        url = _first_str(p, ("fileUrl", "file_url")) or _first_str(
            p, ("gcodeUrl", "gcode_url")
        )
        if not url:
            continue
        name = _first_str(p, ("fileName", "file_name")) or _clean_name(url, "model")
        size = p.get("fileSize", p.get("file_size"))
        pid = p.get("id")
        files.append(
            {
                "id": str(pid) if pid is not None else str(mid),
                "name": name,
                "size": _file_size(size),
                "format": _ext(name) or "3mf",
                "url": str(url),
            }
        )
    if not files:
        url = _first_str(data, ("fileUrl", "file_url", "model"))
        if url:
            name = (
                _first_str(data, ("fileName", "file_name"))
                or _clean_name(url, "model")
            )
            files.append(
                {
                    "id": str(mid),
                    "name": name,
                    "size": _file_size(data.get("size")),
                    "format": _ext(name) or "3mf",
                    "url": str(url),
                }
            )
    return files


def _norm_list(item: dict) -> dict:
    mid = item.get("id")
    return {
        "source": "snapmaker",
        "id": str(mid) if mid is not None else "",
        "title": _first_str(item, ("title", "translatedTitle", "name")) or "",
        "author": _first_str(
            item, ("creator_name", "creatorName", "creator", "author", "user_name")
        ),
        "thumbnail": _first_str(
            item, ("cover_url", "coverUrl", "pic", "thumbnail", "image", "cover")
        ),
        "license": None,  # la lista non espone la licenza (solo detail)
        "kind": "3d_model",
        "downloads": (
            item.get("download_count")
            if isinstance(item.get("download_count"), int)
            else None
        ),
        "url": _site_url(mid) if mid is not None else "",
    }


def _search_url(page: int, page_size: int, query: str) -> str:
    return (
        f"{LIST_URL}?page={page}&pageSize={page_size}"
        f"&keyword={quote(query or '')}"
    )


async def search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
    page: int = 1,
) -> list[dict]:
    """Cerca modelli Snapmaker (keyword server-side, nuova API).

    pageSize = min(limit, 20); se limit > 20 si scarica anche la pagina 2
    (solo se la pagina 1 non ha esaurito il total). Ritorna al massimo
    `limit` item normalizzati. `client=None` -> client creato e chiuso
    internamente.
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        n = min(max(1, limit), PAGE_SIZE)
        if page > 1:  # paginazione dell'app: una pagina da n
            payload = await fetch_json(
                client, "GET", _search_url(page, n, query), headers=HEADERS
            )
            return [_norm_list(m) for m in _models(payload)][:n]
        payload = await fetch_json(
            client, "GET", _search_url(1, n, query), headers=HEADERS
        )
        models = _models(payload)
        out = [_norm_list(m) for m in models]
        total = _total(payload)
        if (
            limit > PAGE_SIZE
            and len(out) < limit
            and (total is None or total > len(models))
        ):
            payload2 = await fetch_json(
                client, "GET", _search_url(2, n, query), headers=HEADERS
            )
            for m in _models(payload2):
                if len(out) >= limit:
                    break
                out.append(_norm_list(m))
        return out[: max(1, limit)]
    finally:
        if own:
            await client.aclose()


async def detail(
    model_id: int | str,
    client: httpx.AsyncClient | None = None,
) -> dict:
    """Dettagli di un modello Snapmaker (id numerico dell'API).

    Nuova host api-models.snapmaker.com (confermata anonima 2026-10-31);
    fallback sulla host legacy solo se la nuova risponde 401/403/404.
    Ritorna metadati normalizzati + files (3MF da printProfiles, con
    l'URL di download nel file dict). size e' None quando ignota/0.
    """
    sid = str(model_id).strip()
    if not sid.isdigit():
        raise ValueError(f"id non valido per snapmaker: {model_id!r}")
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        try:
            payload = await fetch_json(client, "GET", f"{API}/detail/{sid}")
        except SiteError as exc:
            if exc.status not in (401, 403, 404):
                raise
            try:
                payload = await fetch_json(client, "GET", f"{LEGACY_API}/detail/{sid}")
            except SiteError:
                raise exc from None
        data = payload.get("data")
        if not isinstance(data, dict):
            raise SiteError(f"detail: payload non atteso per id {sid}")
        mid = data.get("id", sid)

        return {
            "source": "snapmaker",
            "id": str(mid) if mid is not None else sid,
            "title": _first_str(data, ("title", "translatedTitle", "name")) or "",
            "author": _first_str(
                data, ("creatorName", "creator_name", "creator", "author", "user_name")
            ),
            "license": _license(data),
            "description": _first_str(
                data, ("description", "translatedDescription", "desc", "content")
            ),
            "tags": _tags(data),
            "url": _site_url(mid) if mid is not None else "",
            "files": _files(data, mid),
        }
    finally:
        if own:
            await client.aclose()


async def download_url(
    file: dict,
    client: httpx.AsyncClient | None = None,
) -> str:
    """URL di download di un file del detail (contratto uniforme adapter).

    Niente rete: l'URL e' gia' nel file dict (campo `url` esposto da
    _files). SiteError se il file o l'URL sono assenti. `client` e'
    accettato per allineare la firma (non usato).
    """
    if not isinstance(file, dict):
        raise SiteError("download_url: file non valido")
    url = _first_str(file, ("url", "download_url"))
    if not url:
        raise SiteError("download_url: url di download assente nel file")
    return url
