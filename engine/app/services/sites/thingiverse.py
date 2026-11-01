"""Adapter Thingiverse (https://www.thingiverse.com).

API (key-based):
    https://api.thingiverse.com
- search:  GET /search/{query}/?type=things&sort=relevant&per_page={n}&page={n}
  -> {total, hits:[...]}
- detail:  GET /things/{id}
  -> {id, name, creator{id,name,public_url}, description, instructions,
      license, public_url, tags, download_count, ...}
- files:   GET /things/{id}/files
  -> [{id, name, size, formatted_size, download_url, thumbnail,
      download_count}] (download = download_url, URL diretta CDN)

Richiede ORCAFORGE_THINGIVERSE_KEY (env) come header
`Authorization: Bearer <key>`. OFFLINE-SAFE: senza chiave l'adapter
alza SiteError(status=401) SENZA chiamata di rete (il route potra'
rispondere 502 assistito).

Item normalizzato (search):
    {source, id, title, author, thumbnail, license, kind, downloads, url}

kind: "3d_model" di default; sui tag del detail con laser/svg/vector/
engraving/cut -> "laser_vector". I hit della search non espone
download_count -> downloads = None. UA desktop Chrome sulle richieste
per ridurre le sfide Cloudflare (base.py gia' ritenta su 429/5xx).
"""

from __future__ import annotations

import json
from urllib.parse import quote

import httpx

from .. import credentials
from .base import SiteError, fetch_json, fetch_raw, _first_str

BASE = "https://api.thingiverse.com"
SITE_THING_URL = "https://www.thingiverse.com/thing:{id}"
KEY_ENV = "ORCAFORGE_THINGIVERSE_KEY"
# UA desktop Chrome (fetch_raw li aggancia; User-Agent sovrascrive quello
# di default) per ridurre le sfide Cloudflare.
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
# Tag del detail che marcano un file laser/vector.
LASER_TAG_KEYWORDS = ("laser", "svg", "vector", "engraving", "cut")


def _headers(key: str | None = None) -> dict[str, str]:
    """Header Authorization + UA browser.

    Senza ORCAFORGE_THINGIVERSE_KEY -> SiteError(status=401) OFFLINE
    (nessuna chiamata di rete): il route risponde 502 assistito.
    """
    key = (key if key is not None else credentials.get("thingiverse_key")).strip()
    if not key:
        raise SiteError(
            "Thingiverse: manca la chiave API personale "
            "(inseriscila in Account portali)",
            status=401,
        )
    return {"Authorization": f"Bearer {key}", "User-Agent": BROWSER_UA}


def _ext(name) -> str:
    if not name:
        return ""
    suffix = str(name).rsplit(".", 1)[-1].lower()
    return suffix if suffix and len(suffix) <= 6 else ""


def _site_url(rid) -> str:
    return SITE_THING_URL.format(id=rid)


def _tags(data: dict) -> list[str]:
    """Tag: lista di str/dict o stringa separata da virgola (difensivo)."""
    tag = data.get("tags")
    if isinstance(tag, list):
        out: list[str] = []
        for t in tag:
            if isinstance(t, str) and t.strip():
                out.append(t.strip())
            elif isinstance(t, dict):
                name = _first_str(t, ("name", "title"))
                if name:
                    out.append(name)
        return out
    if isinstance(tag, str):
        return [t.strip() for t in tag.split(",") if t.strip()]
    return []


def _kind(tags: list[str]) -> str:
    """'laser_vector' se un tag contiene un keyword laser, altrimenti
    '3d_model'."""
    for tag in tags:
        low = tag.lower()
        if any(k in low for k in LASER_TAG_KEYWORDS):
            return "laser_vector"
    return "3d_model"


def _license_value(data: dict) -> str | None:
    lic = data.get("license")
    if isinstance(lic, dict):
        return _first_str(lic, ("name", "title"))
    if isinstance(lic, str) and lic.strip():
        return lic.strip()
    return None


def _author(creator) -> str | None:
    """Nome autore da creator (dict con name) o stringa (difensivo)."""
    if isinstance(creator, dict):
        return _first_str(creator, ("name", "username", "user_name"))
    if isinstance(creator, str) and creator.strip():
        return creator.strip()
    return None


def _hit_thumbnail(hit: dict) -> str | None:
    """Thumbnail del hit: thumbnail/preview_image, poi default_image."""
    thumb = _first_str(hit, ("thumbnail", "preview_image"))
    if thumb:
        return thumb
    di = hit.get("default_image")
    if isinstance(di, str):
        return di.strip() or None
    if isinstance(di, dict):
        url = _first_str(di, ("url",))
        if url:
            return url
        sizes = di.get("sizes")
        if isinstance(sizes, list):
            for s in sizes:
                if isinstance(s, str) and s.strip():
                    return s.strip()
                if isinstance(s, dict):
                    url = _first_str(s, ("url",))
                    if url:
                        return url
    return None


def _norm_hit(hit: dict) -> dict:
    """Hit della search -> item normalizzato.

    public_url con fallback https://www.thingiverse.com/thing:{id};
    i hit non espone download_count (né licenza) -> None.
    """
    tid = hit.get("id")
    tid_s = str(tid) if tid is not None else ""
    return {
        "source": "thingiverse",
        "id": tid_s,
        "title": _first_str(hit, ("name", "title")) or "",
        "author": _author(hit.get("creator")),
        "thumbnail": _hit_thumbnail(hit),
        "license": None,  # la search non espone la licenza (solo detail)
        "kind": "3d_model",  # i tag sono disponibili solo nel detail
        "downloads": None,  # i hit non espone download_count
        "url": _first_str(hit, ("public_url", "url"))
        or (_site_url(tid_s) if tid is not None else ""),
    }


async def search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
) -> list[dict]:
    """Cerca cose Thingiverse (key-based, ricerca server-side).

    Ritorna al massimo `limit` item normalizzati. Senza
    ORCAFORGE_THINGIVERSE_KEY -> SiteError(status=401) SENZA chiamata
    di rete (offline-safe). `client=None` -> client creato e chiuso
    internamente.
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        if not (query or "").strip():
            raise SiteError("Thingiverse search: query vuota")
        headers = _headers()
        n = max(1, limit)
        url = (
            f"{BASE}/search/{quote((query or '').strip())}/"
            f"?type=things&sort=relevant&per_page={n}&page=1"
        )
        payload = await fetch_json(client, "GET", url, headers=headers)
        hits = payload.get("hits")
        if not isinstance(hits, list):
            hits = []
        out = [_norm_hit(h) for h in hits if isinstance(h, dict)]
        return out[:n]
    finally:
        if own:
            await client.aclose()


async def _files(
    client: httpx.AsyncClient, sid: str, headers: dict[str, str]
) -> list[dict]:
    """Files di un Thing: GET /things/{id}/files (lista JSON, non object).

    Ogni file espone `url` (URL diretta CDN) oltre a `download_url`;
    size = None quando non int o 0 (ignota).
    """
    status, text = await fetch_raw(
        client, "GET", f"{BASE}/things/{sid}/files", headers=headers
    )
    try:
        payload = json.loads(text)
    except ValueError:
        raise SiteError(f"files: risposta non JSON ({status}) per id {sid}") from None
    if isinstance(payload, dict):  # difensivo: forma avvolta
        payload = payload.get("files", payload.get("data", []))
    if not isinstance(payload, list):
        payload = []
    files: list[dict] = []
    for f in payload:
        if not isinstance(f, dict):
            continue
        name = f.get("name") or ""
        download_url = _first_str(f, ("download_url", "downloadUrl", "url"))
        fid = f.get("id")
        size = f.get("size")
        downloads = f.get("download_count")
        files.append(
            {
                "id": str(fid) if fid is not None else sid,
                "name": name,
                "size": size if isinstance(size, int) and size > 0 else None,  # 0 = ignota
                "formatted_size": f.get("formatted_size"),
                "format": _ext(name),
                "thumbnail": _first_str(f, ("thumbnail",)),
                "download_count": downloads if isinstance(downloads, int) else None,
                "download_url": download_url,
                "url": download_url,
            }
        )
    return files


async def detail(
    rid: int | str,
    client: httpx.AsyncClient | None = None,
) -> dict:
    """Dettaglio di un Thing (id numerico) + files con URL di download.

    kind derivato dai tag (laser_vector se laser/svg/vector/engraving/
    cut, altrimenti 3d_model). Senza chiave -> SiteError(401) offline.
    Ritorna metadati normalizzati + files (campo `url` = URL diretta).
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        sid = str(rid).strip()
        if not sid:
            raise ValueError(f"id non valido per thingiverse: {rid!r}")
        headers = _headers()
        data = await fetch_json(client, "GET", f"{BASE}/things/{sid}", headers=headers)
        if not isinstance(data, dict):
            raise SiteError(f"detail: payload non atteso per id {sid}")
        mid = data.get("id", sid)
        mid_s = str(mid)
        tags = _tags(data)
        files = await _files(client, mid_s, headers)
        return {
            "source": "thingiverse",
            "id": mid_s,
            "title": _first_str(data, ("name", "title")) or "",
            "author": _author(data.get("creator")),
            "license": _license_value(data),
            "description": _first_str(
                data, ("description", "desc", "instructions")
            ),
            "tags": tags,
            "kind": _kind(tags),
            "url": _first_str(data, ("public_url", "url")) or _site_url(mid_s),
            "files": files,
        }
    finally:
        if own:
            await client.aclose()


async def download_url(
    file: dict,
    client: httpx.AsyncClient | None = None,
) -> str:
    """URL diretta di download di un file Thingiverse (file di detail).

    L'URL e' pubblica (CDN) e non richiede token; se il file non espone
    l'URL -> SiteError. `client` e' accettato per allineare la firma
    (non usato: nessuna chiamata di rete).
    """
    if not isinstance(file, dict):
        raise SiteError("download_url: file non valido")
    url = _first_str(file, ("download_url", "downloadUrl", "url"))
    if not url:
        raise SiteError("download_url: URL di download assente nel file")
    return url


async def verify_key(key: str, client: httpx.AsyncClient | None = None) -> None:
    """Prova la chiave con una ricerca minima (1 risultato). Solleva
    SiteError con un messaggio comprensibile se la chiave non va."""
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        url = f"{BASE}/search/{quote('box')}/?type=things&per_page=1&page=1"
        try:
            await fetch_raw(client, "GET", url, headers=_headers(key))
        except SiteError as exc:
            if exc.blocked:
                raise SiteError(
                    "Thingiverse non ha potuto verificare la chiave: la sua "
                    "protezione anti-bot (Cloudflare) blocca le richieste "
                    "automatiche da questa rete. La chiave NON risulta "
                    "sbagliata: salvala comunque e riprova più tardi",
                    status=exc.status,
                    blocked=True,
                ) from None
            if exc.status in (401, 403):
                raise SiteError(
                    "Thingiverse ha rifiutato la chiave: controlla di aver copiato "
                    "l'App Token (non il Client ID o il Client Secret)",
                    status=exc.status,
                ) from None
            raise
    finally:
        if own:
            await client.aclose()
