"""Adapter MakerWorld (https://makerworld.com).

API (web API pubblica, verificata 2026-11-09):
    https://makerworld.com/api/v1
- search:  GET /search-service/select/design2
           ?keyword={q}&offset={o}&limit={n}&orderBy=hotScore&designType={0|1}
  -> {total, hits[], keywordBlock, blockedMessage, ...} (flat)
  designType 0 = modelli 3D (kind 3d_model), 1 = Laser & Cut 2D
  (kind laser_vector). Nessuna auth. Query bloccata -> keywordBlock/
  blockedMessage pieni: trattata come vuota (mai errore).
- detail:  GET /design-service/design/{id} (id int)
  -> {id, title, slug, designType, coverUrl, license, licenseDescriptionInfo,
      summary, designCreator, tags[], downloadCount (STRING),
      designExtension:{model_files:[...]}, instances:[...]} (flat)
- file grezzo: GET /design-service/design/{id}/model?type=download
           &key={unikey}&modelName={name}&modelType={type}
  Richiede il token di sessione MakerWorld (header `Cookie`): anonimo ->
  403 {"code":1,"error":"Please log in to download models."}; con token ->
  200 {"url": <URL firmata>}.

Tutte le richieste portano gli header del client web ufficiale:
X-BBL-Client-Type: web, X-BBL-Client-Version: 00.00.00.01,
X-BBL-App-Source: makerworld, X-BBL-Client-Name: MakerWorld.

I file grezzi (DXF/SVG/STL) richiedono il token MakerWorld
(credenziale makerworld_token / env ORCAFORGE_MAKERWORLD_TOKEN):
senza token download_url() alzza SiteError(status=401) SENZA chiamata di
rete (offline-safe, come thingiverse) -> il route risponde 502 assistito
("Scarica da <url> e usa la pagina Importa"). L'eventuale URL firmata gia'
presente nel file (dal detail) e' restituita senza rete.

Item normalizzato (search):
    {source, id, title, author, thumbnail, license, kind, downloads, url}
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlencode, urlsplit

import httpx

from .. import credentials
from .base import SiteError, fetch_json, _first_str

BASE = "https://makerworld.com/api/v1"
SEARCH_URL = BASE + "/search-service/select/design2"
SITE_MODEL_URL = "https://makerworld.com/en/models/{id}-{slug}"
SITE_MODEL_URL_BARE = "https://makerworld.com/en/models/{id}"
TOKEN_ENV = "ORCAFORGE_MAKERWORLD_TOKEN"

# Header del client web ufficiale (richiesti dall'API).
HEADERS = {
    "X-BBL-Client-Type": "web",
    "X-BBL-Client-Version": "00.00.00.01",
    "X-BBL-App-Source": "makerworld",
    "X-BBL-Client-Name": "MakerWorld",
}


def _ext(name) -> str:
    if not name:
        return ""
    suffix = str(name).rsplit(".", 1)[-1].lower()
    return suffix if suffix and len(suffix) <= 6 else ""


def _stem(name) -> str:
    """Nome base minuscolo senza estensione (per abbinare nome file e URL
    firmata)."""
    base = str(name or "").strip()
    if not base:
        return ""
    base = base.rsplit("/", 1)[-1]
    if "." in base:
        base = base.rsplit(".", 1)[0]
    return base.lower()


def _url_basename(url: str) -> str:
    path = urlsplit(url).path
    return path.rsplit("/", 1)[-1] or ""


def _site_url(mid_s: str, slug: str = "") -> str:
    if not mid_s:
        return ""
    if slug:
        return SITE_MODEL_URL.format(id=mid_s, slug=slug)
    return SITE_MODEL_URL_BARE.format(id=mid_s)


def _author(creator) -> str | None:
    """Nome autore da designCreator (dict con name) o stringa (difensivo)."""
    if isinstance(creator, dict):
        return _first_str(creator, ("name", "username", "nickname"))
    if isinstance(creator, str) and creator.strip():
        return creator.strip()
    return None


def _license_value(data: dict) -> str | None:
    lic = data.get("license")
    if isinstance(lic, dict):
        return _first_str(lic, ("name", "title", "label"))
    if isinstance(lic, str) and lic.strip():
        return lic.strip()
    return None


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


def _downloads(value) -> int | None:
    """downloadCount: int oppure stringa numerica (l'API lo espone come
    stringa in dettaglio); None se non e' un numero."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _slug(data: dict) -> str:
    slug = data.get("slug")
    if isinstance(slug, str) and slug.strip():
        return slug.strip()
    return ""


def _signed_urls(payload: dict) -> list[tuple[str, str]]:
    """URL firmate (OSS) dei file dal detail:
    instances[].extention.extensionModelFileList[].modelFile (il refuso
    "extention" e' dell'API). Ritorna (stem, url): stem dal nome
    dell'entry se presente, altrimenti dall'ultimo segmento dell'URL;
    stem = "" se non e' ricavabile."""
    out: list[tuple[str, str]] = []
    instances = payload.get("instances")
    if not isinstance(instances, list):
        return out
    for inst in instances:
        if not isinstance(inst, dict):
            continue
        ext = inst.get("extention")
        if not isinstance(ext, dict):
            continue
        files = ext.get("extensionModelFileList")
        if not isinstance(files, list):
            continue
        for item in files:
            if not isinstance(item, dict):
                continue
            url = _first_str(item, ("modelFile", "model_file", "url", "fileUrl"))
            if not url:
                continue
            name = _first_str(item, ("name", "fileName", "modelName", "file_name"))
            stem = _stem(name) if name else _stem(_url_basename(url))
            out.append((stem, url))
    return out


def _files(mid: str, payload: dict) -> list[dict]:
    """files[] del detail: un'entry per designExtension.model_files (skip
    isDir e nome vuoto). `url` = URL firmata (OSS) delle istanze,
    abbinata per stem del nome file (case-insensitive, senza estensione);
    fallback: prima firmata non ancora usata con la stessa estensione del
    file; assente se non e' abbinabile con certezza. design_id serve al
    download del file grezzo."""
    ext = payload.get("designExtension")
    model_files = ext.get("model_files") if isinstance(ext, dict) else None
    if not isinstance(model_files, list):
        model_files = []
    signed = _signed_urls(payload)
    by_stem: dict[str, str] = {}
    for stem, url in signed:
        if stem:
            by_stem.setdefault(stem, url)
    used: set[str] = set()
    files: list[dict] = []
    for f in model_files:
        if not isinstance(f, dict):
            continue
        if f.get("isDir"):
            continue
        name = _first_str(f, ("modelName", "name"))
        if not name:
            continue
        size = f.get("modelSize")
        unikey = f.get("unikey")
        entry: dict = {
            "id": str(unikey) if unikey is not None else "",
            "name": name,
            "size": size if isinstance(size, int) and size > 0 else None,
            "format": _first_str(f, ("modelType",)) or _ext(name),
            "design_id": mid,
        }
        url = by_stem.get(_stem(name))
        if not url:
            target_ext = _ext(name)
            if target_ext:
                for _, cand in signed:
                    if cand in used:
                        continue
                    if _ext(_url_basename(cand)) == target_ext:
                        url = cand
                        break
        if url:
            used.add(url)
            entry["url"] = url
        files.append(entry)
    return files


def _norm_hit(hit: dict) -> dict:
    """Hit della search -> item normalizzato (designType 1 = laser/vector)."""
    mid = hit.get("id")
    mid_s = str(mid) if mid is not None else ""
    slug = hit.get("slug")
    slug_s = slug.strip() if isinstance(slug, str) else ""
    return {
        "source": "makerworld",
        "id": mid_s,
        "title": _first_str(hit, ("title", "name")) or "",
        "author": _author(hit.get("designCreator")),
        "thumbnail": _first_str(hit, ("cover", "coverUrl", "thumbnail")),
        "license": _license_value(hit),
        "kind": "laser_vector" if hit.get("designType") == 1 else "3d_model",
        "downloads": _downloads(hit.get("downloadCount")),
        "url": _site_url(mid_s, slug_s),
    }


async def _search_type(
    client: httpx.AsyncClient, design_type: int, query: str, offset: int, limit: int
) -> list[dict]:
    """Una chiamata di search per un designType (0 = 3D, 1 = laser/vector).

    keywordBlock/blockedMessage -> [] (query bloccata dal sito, mai errore).
    """
    params = urlencode(
        {
            "keyword": query.strip(),
            "offset": offset,
            "limit": limit,
            "orderBy": "hotScore",
            "designType": design_type,
        }
    )
    payload = await fetch_json(client, "GET", f"{SEARCH_URL}?{params}", headers=HEADERS)
    if payload.get("keywordBlock") or payload.get("blockedMessage"):
        return []
    hits = payload.get("hits")
    if not isinstance(hits, list):
        return []
    return [_norm_hit(h) for h in hits if isinstance(h, dict)][:limit]


async def search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
    page: int = 1,
) -> list[dict]:
    """Cerca modelli MakerWorld (modelli 3D + laser/vector in parallelo,
    interleave round-robin, al massimo `limit` item).

    Ogni designType (0 e 1) usa offset=(page-1)*limit e limit=min(limit,20).
    Un designType in errore non blocca l'altro (errore parziale, come
    search.py); entrambi in errore -> SiteError del primo fallimento.
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        if not (query or "").strip():
            raise SiteError("MakerWorld search: query vuota")
        n = min(max(1, limit), 20)
        offset = (max(1, page) - 1) * limit
        outcomes = await asyncio.gather(
            _search_type(client, 0, query, offset, n),
            _search_type(client, 1, query, offset, n),
            return_exceptions=True,
        )
        lists = [o for o in outcomes if isinstance(o, list)]
        failed = [o for o in outcomes if not isinstance(o, list)]
        if not lists:
            exc = failed[0]
            if isinstance(exc, SiteError):
                raise exc
            if not isinstance(exc, Exception):
                raise exc
            raise SiteError(f"MakerWorld search: {exc}")
        out: list[dict] = []
        i = 0
        while any(i < len(lst) for lst in lists):
            for lst in lists:
                if i < len(lst):
                    out.append(lst[i])
                    if len(out) >= limit:
                        return out
            i += 1
        return out[:limit]
    finally:
        if own:
            await client.aclose()


async def detail(
    rid: int | str,
    client: httpx.AsyncClient | None = None,
) -> dict:
    """Dettaglio di un modello MakerWorld (id int) + files con URL firmate.

    Id non intero -> ValueError (route: 422). Modello inesistente
    (404) -> SiteError(status=404). Ritorna metadati normalizzati +
    files (id=unikey, name=modelName, size, format=modelType,
    design_id, e `url` firmata se abbinabile).
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        sid = str(rid).strip()
        try:
            mid = int(sid)
        except ValueError:
            raise ValueError(f"id non valido per makerworld: {rid!r}") from None
        try:
            payload = await fetch_json(
                client, "GET", f"{BASE}/design-service/design/{mid}", headers=HEADERS
            )
        except SiteError as exc:
            if exc.status == 404:
                raise SiteError(
                    f"MakerWorld: modello {mid} inesistente", status=404
                ) from None
            raise
        if not isinstance(payload, dict):
            raise SiteError(f"detail: payload non atteso per id {mid}")
        mid_api = payload.get("id", mid)
        mid_s = str(mid_api)
        slug = _slug(payload)
        return {
            "source": "makerworld",
            "id": mid_s,
            "title": _first_str(payload, ("title", "name")) or "",
            "author": _author(payload.get("designCreator")),
            "license": _license_value(payload),
            "description": _first_str(payload, ("summary", "description")),
            "tags": _tags(payload),
            "kind": "laser_vector" if payload.get("designType") == 1 else "3d_model",
            "url": _site_url(mid_s, slug),
            "files": _files(mid_s, payload),
        }
    finally:
        if own:
            await client.aclose()


async def download_url(
    file: dict,
    client: httpx.AsyncClient | None = None,
) -> str:
    """URL per scaricare un file grezzo MakerWorld (file del detail).

    Se il file porta gia' l'`url` firmata (dal detail) la restituisce
    senza rete. Altrimenti richiede il token MakerWorld
    (makerworld_token / ORCAFORGE_MAKERWORLD_TOKEN, header `Cookie`):
    senza token -> SiteError(status=401) SENZA chiamata di rete
    (offline-safe). Token rifiutato (401/403) -> SiteError(status=401).
    """
    if not isinstance(file, dict):
        raise SiteError("download_url: file non valido")
    url = file.get("url")
    if isinstance(url, str) and url.strip():
        return url.strip()
    token = credentials.get("makerworld_token").strip()
    if not token:
        raise SiteError(
            "MakerWorld: i file grezzi (DXF/SVG/STL) richiedono l'accesso: "
            "scarica dal progetto e usa la pagina Importa, oppure inserisci "
            "il token in Account portali",
            status=401,
        )
    design_id = file.get("design_id")
    if design_id in (None, ""):
        raise SiteError("download_url: design_id assente nel file")
    unikey = file.get("id")
    if unikey in (None, ""):
        raise SiteError("download_url: id file (unikey) assente nel file")
    params = urlencode(
        {
            "type": "download",
            "key": str(unikey),
            "modelName": file.get("name") or "",
            "modelType": file.get("format") or "",
        }
    )
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        try:
            payload = await fetch_json(
                client,
                "GET",
                f"{BASE}/design-service/design/{design_id}/model?{params}",
                headers={**HEADERS, "Cookie": token},
            )
        except SiteError as exc:
            if exc.status in (401, 403):
                raise SiteError(
                    "token MakerWorld non valido o scaduto: aggiorna il "
                    "token in Account portali",
                    status=401,
                ) from None
            raise
        out_url = _first_str(payload, ("url", "download_url", "modelUrl", "link"))
        if not out_url:
            raise SiteError("download_url: nessuna URL nella risposta MakerWorld")
        return out_url
    finally:
        if own:
            await client.aclose()


async def verify_token(token: str, client: httpx.AsyncClient | None = None) -> None:
    """Verifica leggera del token MakerWorld: token vuoto -> SiteError(401);
    altrimenti verifica la raggiungibilita' dell'API con una ricerca
    anonima minima (2 richieste, designType 0+1). Il token stesso e'
    validato solo dal primo download di file grezzo (l'unico endpoint che
    richiede la sessione)."""
    token = (token or "").strip()
    if not token:
        raise SiteError(
            "token MakerWorld vuoto: copia il cookie di sessione dal sito "
            "(Account portali)",
            status=401,
        )
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        try:
            await search("box", limit=1, client=client)
        except SiteError as exc:
            if exc.blocked:
                raise SiteError(
                    "MakerWorld non ha potuto essere verificato: la sua "
                    "protezione anti-bot blocca le richieste automatiche da "
                    "questa rete. Il token NON risulta sbagliato: salvalo "
                    "comunque e riprova più tardi",
                    status=exc.status,
                    blocked=True,
                ) from None
            raise
    finally:
        if own:
            await client.aclose()