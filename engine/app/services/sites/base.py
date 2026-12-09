"""Layer HTTP condiviso per gli adapter dei siti 3D (Snapmaker, MakerOnline).

Pubblico:
- SiteError: eccezione degli adapter, attributi status (int | None) e
  detail (str).
- fetch_json: richiesta HTTP con 1 retry (status 429/500/502/503/504 o
  timeout, backoff 0.5s); ritorna il body parse come dict.
- download_to_file: download streaming a blocchi 1MB, 1 retry su
  5xx/timeout, crea le cartelle, ritorna i byte scritti.

Ogni funzione pubblica accetta `client: httpx.AsyncClient | None = None`:
se None crea un client proprio e lo chiude al termine (dependency
injection; i test iniettano un client su httpx.MockTransport).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

USER_AGENT = "FabCompass/0.1 (https://github.com/walter-esposito/fabcompass; single-user desktop app)"
# 429 (troppe richieste) NON si ritenta subito: riprovare dopo mezzo secondo
# allunga il blocco; la pausa la gestisce search.py (Retry-After).
RETRY_STATUS = {500, 502, 503, 504}
RETRY_BACKOFF_S = 0.5
CHUNK_SIZE = 1024 * 1024  # 1MB


class SiteError(Exception):
    """Errore dell'API di un sito (status HTTP o payload non valido).

    Attributi:
    - status: status HTTP (int) o None (es. timeout, body non JSON).
    - detail: messaggio leggibile.
    - blocked: True se la risposta e' la sfida anti-bot di Cloudflare
      (pagina "Just a moment..."): il servizio non ha nemmeno letto la
      richiesta, quindi NON dice nulla su chiavi o token.
    """

    def __init__(
        self, detail: str, *, status: int | None = None, blocked: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status = status
        self.blocked = blocked
        # secondi suggeriti dal sito (header Retry-After), se presenti
        self.retry_after = retry_after


def _is_cloudflare_challenge(response: httpx.Response) -> bool:
    if response.headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    return (
        response.status_code in (403, 503)
        and "cloudflare" in response.headers.get("server", "").lower()
        and "Just a moment" in response.text[:2000]
    )


def _retry_after(response: httpx.Response) -> float | None:
    """Header Retry-After in secondi (solo la forma numerica)."""
    try:
        return max(0.0, float(response.headers.get("retry-after", "")))
    except ValueError:
        return None


class _Retryable(Exception):
    """Segnale interno: condizione ripetibile (5xx o timeout a meta' stream)."""


def _first_str(mapping: dict, keys: tuple[str, ...]) -> str | None:
    """Primo str non vuoto tra le chiavi candidate (mappatura difensiva)."""
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


async def fetch_raw(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    json_body: dict | None = None,
    timeout: float = 12.0,
    headers: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Richiesta HTTP con 1 retry (backoff 0.5s) su
    {429, 500, 502, 503, 504} e timeout.

    4xx diverso da 429 -> SiteError subito (senza retry).
    Ritorna (status, testo del body).
    """
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    response: httpx.Response | None = None
    for attempt in (1, 2):
        try:
            response = await client.request(
                method, url, json=json_body, timeout=timeout, headers=hdrs
            )
        except httpx.TimeoutException:
            if attempt == 1:
                await asyncio.sleep(RETRY_BACKOFF_S)
                continue
            raise SiteError(f"timeout dopo {timeout:g}s su {url}") from None
        if response.status_code in RETRY_STATUS and attempt == 1:
            await asyncio.sleep(RETRY_BACKOFF_S)
            continue
        break
    if response is None:  # difensivo (irraggiungibile)
        raise SiteError(f"richiesta interrotta su {url}")
    if response.status_code >= 400:
        if _is_cloudflare_challenge(response):
            raise SiteError(
                "il sito blocca le richieste automatiche da questa rete con la "
                "protezione anti-bot (Cloudflare); riprova più tardi o da "
                "un'altra connessione",
                status=response.status_code,
                blocked=True,
            )
        snippet = response.text[:200]
        raise SiteError(
            f"HTTP {response.status_code} su {url}: {snippet}",
            status=response.status_code,
            retry_after=_retry_after(response),
        )
    return response.status_code, response.text


async def fetch_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    json_body: dict | None = None,
    timeout: float = 12.0,
    headers: dict[str, str] | None = None,
) -> dict:
    """Come fetch_raw, ma parse anche il body JSON e lo ritorna come dict.

    Body non JSON (o non object) -> SiteError con i primi 200 char.
    """
    status, text = await fetch_raw(
        client, method, url, json_body=json_body, timeout=timeout, headers=headers
    )
    try:
        payload = json.loads(text)
    except ValueError:
        raise SiteError(
            f"risposta non JSON ({status}) da {url}: {text[:200]}"
        ) from None
    if not isinstance(payload, dict):
        raise SiteError(
            f"payload atteso object, ricevuto {type(payload).__name__}: {text[:200]}"
        )
    return payload


# Formati testuali: un file piccolo servito come text/* e' valido se
# contiene il suo marcatore (altrimenti e' un messaggio d'errore del sito).
_TEXT_MARKERS = {".svg": "<SVG", ".dxf": "SECTION", ".gcode": "G", ".nc": "G",
                 ".tap": "G", ".stl": "SOLID", ".obj": "V "}


def _check_real_file(dest: Path, ctype: str, written: int, url: str) -> None:
    """Rifiuta le risposte 200 che non sono il file: messaggi brevi in
    testo (Snapmaker: "URL expired", "Missing ..." quando il download
    richiede il login) o un .3mf che non e' uno zip. Il file parziale
    viene cancellato."""
    message = None
    if ctype.startswith("text/") and written < 1024:
        text = dest.read_text(encoding="utf-8", errors="replace")
        marker = _TEXT_MARKERS.get(dest.suffix.lower())
        if marker is None or marker not in text.upper():
            message = text.strip()[:120]
    elif dest.suffix.lower() == ".3mf":
        with dest.open("rb") as fh:
            head = fh.read(4)
            # GLB (vinish.dev): lo converte in 3MF l'adapter subito dopo
            if head[:2] != b"PK" and head != b"glTF":
                message = "il file .3mf ricevuto non e' valido"
    if message is not None:
        dest.unlink(missing_ok=True)
        raise SiteError(
            f"il sito non ha consegnato il file ({message!r}): probabilmente il download "
            "richiede l'accesso al sito. Scaricalo dalla pagina del progetto e poi "
            "sceglilo qui",
            status=403,
        )


async def download_to_file(
    client: httpx.AsyncClient,
    url: str,
    dest: Path,
    *,
    timeout: float = 30.0,
) -> int:
    """Scarica `url` in `dest` con streaming a blocchi di 1MB.

    1 retry su 5xx/timeout (backoff 0.5s); 401/403/404 -> SiteError
    subito. Crea le cartelle mancanti e ritorna i byte scritti.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": USER_AGENT}

    for attempt in (1, 2):
        response: httpx.Response | None = None
        try:
            request = client.build_request("GET", url, headers=headers, timeout=timeout)
            # follow_redirects: i CDN dei siti (es. Snapmaker) rispondono 301
            # verso l'URL reale del file; senza, si salvava la pagina HTML
            # del redirect come se fosse il modello (.3mf "rotto").
            response = await client.send(request, stream=True, follow_redirects=True)
            if response.status_code in (401, 403, 404):
                raise SiteError(
                    f"HTTP {response.status_code} su {url}",
                    status=response.status_code,
                )
            if response.status_code >= 500:
                raise _Retryable()
            if response.status_code >= 300:
                raise SiteError(
                    f"HTTP {response.status_code} su {url}",
                    status=response.status_code,
                )
            ctype = response.headers.get("content-type", "").lower()
            if "text/html" in ctype and dest.suffix.lower() not in (".html", ".htm"):
                # pagina web (login, captcha, errore) al posto del file
                raise SiteError(
                    f"il sito ha restituito una pagina web invece del file {dest.name} "
                    f"({url}): scaricalo dal sito e usa la pagina Importa",
                    status=response.status_code,
                )
            written = 0
            with dest.open("wb") as fh:
                async for chunk in response.aiter_bytes(CHUNK_SIZE):
                    fh.write(chunk)
                    written += len(chunk)
            _check_real_file(dest, ctype, written, url)
            return written
        except SiteError:
            raise
        except (httpx.TimeoutException, _Retryable):
            if attempt == 1:
                await asyncio.sleep(RETRY_BACKOFF_S)
                continue
            status = response.status_code if response is not None else None
            raise SiteError(
                f"download fallito dopo retry su {url}", status=status
            ) from None
        finally:
            if response is not None:
                await response.aclose()
    raise SiteError(f"download fallito su {url}")
