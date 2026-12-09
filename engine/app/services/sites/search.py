"""Ricerca combinata multi-sito (Snapmaker + MakerOnline + Thingiverse + SVGRepo + Wikimedia + MakerWorld).

combined_search() interroga tutte le sorgenti in PARALLELO con un solo
client httpx condiviso, mescola i risultati per rango (round-robin:
sp1, mo1, tv1, sr1, sp2, ...) e separa gli errori per sito, cosi' il
guasto di una sorgente non blocca le altre.

Rispetto dei siti (niente aggiramenti delle protezioni):
- cache: la stessa ricerca entro CACHE_TTL_S non richiama il sito;
- pausa: se un sito blocca la rete (sfida anti-bot Cloudflare) o limita
  le richieste (HTTP 429), non lo si interroga piu' per un po' (Retry-After
  se c'e'): insistere allunga solo il blocco. Nel frattempo l'errore dice
  quando si riprova e l'app propone la ricerca nel browser.

Ogni errore e' {source, error, kind, retry_at?}: kind = blocked |
rate_limited | auth (manca/errata la chiave) | other.
"""

from __future__ import annotations

import asyncio
import time

import httpx

from .base import SiteError
from . import makeronline, makerworld, snapmaker, svgrepo, thingiverse, vinish, wikimedia

# Sorgenti (nome, modulo adapter): l'ordine definisce l'interleave
# round-robin e la sequenza delle voci in "errors". Ogni modulo adapter
# espone search(query, limit=..., client=...) che ritorna list[dict].
SOURCES: list[tuple[str, object]] = [
    ("snapmaker", snapmaker),
    ("makeronline", makeronline),
    ("thingiverse", thingiverse),
    ("svgrepo", svgrepo),
    ("wikimedia", wikimedia),
    ("makerworld", makerworld),
    ("vinish", vinish),
]

# Nomi delle sorgenti nell'ordine di SOURCES (per il contratto HTTP).
SOURCE_NAMES = [name for name, _ in SOURCES]


CACHE_TTL_S = 15 * 60
CACHE_MAX = 100
BLOCKED_PAUSE_S = 15 * 60       # sfida anti-bot: la rete e' segnalata
RATE_LIMIT_PAUSE_S = 5 * 60     # 429 senza Retry-After
RATE_LIMIT_MAX_PAUSE_S = 30 * 60

# (sorgente, query, limit) -> (istante, risultati)
_CACHE: dict[tuple[str, str, int, int], tuple[float, list[dict]]] = {}
# sorgente -> (fine pausa, kind, messaggio)
_PAUSED: dict[str, tuple[float, str, str]] = {}


def reset_state() -> None:
    """Svuota cache e pause (test, o "riprova adesso" esplicito)."""
    _CACHE.clear()
    _PAUSED.clear()
    svgrepo._RAW.clear()


def _kind(exc: BaseException) -> str:
    if isinstance(exc, SiteError):
        if exc.blocked:
            return "blocked"
        if exc.status == 429:
            return "rate_limited"
        if exc.status in (401, 403):
            return "auth"
    return "other"


def _hhmm(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


async def _search_one(name: str, mod, query: str, limit: int, client,
                      page: int = 1) -> list[dict]:
    key = (name, query.strip().lower(), limit, page)
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < CACHE_TTL_S:
        return hit[1]
    paused = _PAUSED.get(name)
    if paused and now < paused[0]:
        raise _Paused(paused[2], paused[1], paused[0])
    try:
        kwargs = {"page": page} if page > 1 else {}
        res = await mod.search(query, limit=limit, client=client, **kwargs)
    except Exception as exc:
        kind = _kind(exc)
        if kind in ("blocked", "rate_limited"):
            if kind == "blocked":
                pause = BLOCKED_PAUSE_S
            else:
                ra = getattr(exc, "retry_after", None)
                pause = min(max(ra, 60.0), RATE_LIMIT_MAX_PAUSE_S) if ra else RATE_LIMIT_PAUSE_S
            _PAUSED[name] = (now + pause, kind, str(exc))
            raise _Paused(str(exc), kind, now + pause) from None
        raise
    _PAUSED.pop(name, None)
    if len(_CACHE) >= CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = (now, res)
    return res


class _Paused(Exception):
    def __init__(self, message: str, kind: str, until: float) -> None:
        super().__init__(message)
        self.kind = kind
        self.until = until


def _error_entry(name: str, exc: BaseException) -> dict:
    if isinstance(exc, _Paused):
        return {"source": name, "kind": exc.kind, "retry_at": int(exc.until),
                "error": f"{exc} — FabCompass lo lascia in pausa e riprova da solo "
                         f"dalle {_hhmm(exc.until)}"}
    return {"source": name, "kind": _kind(exc), "error": str(exc)}


async def combined_search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
) -> tuple[list[dict], list[dict]]:
    """Cerca in tutte le sorgenti, ritorna (risultati, errori).

    - `risultati`: item normalizzati mescolati per rango (round-robin),
      al massimo `limit` in totale.
    - `errori`: una voce {source, error} per ogni sorgente fallita
      (o vuota).

    Con `client=None` viene creato e chiuso un client unico condiviso
    da tutte le sorgenti.
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        outcomes = await asyncio.gather(
            *(_search_one(name, mod, query, limit, client)
              for name, mod in SOURCES),
            return_exceptions=True,
        )

        results: list[dict] = []
        errors: list[dict] = []
        lists: list[list[dict]] = []
        for (name, _), res in zip(SOURCES, outcomes):
            if isinstance(res, list):
                lists.append(res)
            else:
                errors.append(_error_entry(name, res))

        # Interleave per rango (round-robin sulle sorgenti riuscite):
        # sp[0], mo[0], tv[0], sr[0], sp[1], ...
        i = 0
        while any(i < len(lst) for lst in lists) and len(results) < limit:
            for lst in lists:
                if len(results) >= limit:
                    break
                if i < len(lst):
                    results.append(lst[i])
            i += 1

        return results[:limit], errors
    finally:
        if own:
            await client.aclose()


async def paged_search(
    query: str,
    page: int = 1,
    per_source: int = 8,
    client: httpx.AsyncClient | None = None,
) -> tuple[list[dict], list[dict], list[str]]:
    """Una pagina di risultati: la pagina `page` di OGNI sito (per_source
    item ciascuno), mescolati per rango. Ritorna (risultati, errori,
    siti che hanno probabilmente altre pagine)."""
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        outcomes = await asyncio.gather(
            *(_search_one(name, mod, query, per_source, client, page)
              for name, mod in SOURCES),
            return_exceptions=True,
        )
        lists: list[list[dict]] = []
        errors: list[dict] = []
        more: list[str] = []
        for (name, _), res in zip(SOURCES, outcomes):
            if isinstance(res, list):
                lists.append(res)
                if len(res) >= per_source:
                    more.append(name)
            else:
                errors.append(_error_entry(name, res))
        results: list[dict] = []
        for i in range(max((len(lst) for lst in lists), default=0)):
            results.extend(lst[i] for lst in lists if i < len(lst))
        return results, errors, more
    finally:
        if own:
            await client.aclose()
