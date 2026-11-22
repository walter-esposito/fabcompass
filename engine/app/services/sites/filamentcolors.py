"""Adapter per filamentcolors.xyz (database community dei colori filamento FDM).

Il sito (Django + HTMX, dietro Cloudflare) NON espone un'API JSON:
/api, /api/filaments e /api/colors sono 404 (scoperto 2026-11-06 con
probe dirette; robots.txt e sitemap verificati). L'interfaccia dati
utilizzabile e' la pagina-parte di ricerca della libreria, servita ad
htmx con l'header X-Searchbar:

    GET https://filamentcolors.xyz/library/?f=<query>
    headers: X-Searchbar: true

La risposta e' un frammento HTML con al massimo ~15 elementi
<swatch-card ...> (stesso template per query vuota e query a parole;
il parametro page e' ignorato dal sito, quindi la slice limit e'
applicata client-side):

    <swatch-card id="4790" color="DD6B85" mfr="Inland"
                 name="Glass Watermelon Red" type="PLA"
                 slug="inland-glass-watermelon-red-pla-4790"
                 td="100.0" available="True" cardImgUrl="/media/..." />

Attributi usati: id (int univoco), color (hex 6 cifre, senza #),
mfr (marca), name (nome colore), type (materiale), slug (fallback
per l'id). Record normalizzato: {id, name, brand, hex} con hex in
forma #rrggbb (minuscolo). Errore rete/HTTP: SiteError (base.py) con
status quando disponibile.

Cache a disco (stessa convenzione ~/.orcaforge di config.DATA_DIR):
    ~/.orcaforge/cache/filamentcolors.json
    {"fetched_at": iso, "query": str, "colors": [record, ...]}
TTL ~24h: cache fresca e con la stessa query -> nessun hit di rete;
altrimenti si tenta il refresh e, se la rete fallisce, si ritorna
comunque la cache (stale, flag stale=True). Niente rete a import.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import httpx

from app import config
from .base import USER_AGENT, SiteError, _is_cloudflare_challenge

LIBRARY_URL = "https://filamentcolors.xyz/library/"
SEARCH_HEADERS = {"X-Searchbar": "true", "User-Agent": USER_AGENT}
CACHE_PATH = config.DATA_DIR / "cache" / "filamentcolors.json"
TTL_S = 24 * 60 * 60
RETRY_BACKOFF_S = 0.5
HTTP_TIMEOUT_S = 10.0

# Apertura di un <swatch-card>: gli attributi stanno uno per riga e i
# valori non contengono '>', quindi si ferma al primo '>'.
_CARD_RE = re.compile(r"<swatch-card\b([^>]*)>", re.DOTALL)
_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')
_HEX_RE = re.compile(r"^[0-9a-fA-F]{6}$")


class ColorResults(list):
    """Lista di record normalizzati + provenienza della chiamata.

    E' una list[dict] ({id, name, brand, hex}) con in piu' gli
    attributi:
    - from_cache: True se i dati vengono dalla cache a disco.
    - stale: True se la cache e' usata dopo un fallimento di rete
      (dato vecchio, accettabile: "stale ok").
    - fetched_at: istante ISO della raccolta (cache o rete).
    """

    def __init__(
        self,
        colors: list[dict],
        *,
        from_cache: bool = False,
        stale: bool = False,
        fetched_at: str | None = None,
    ) -> None:
        super().__init__(colors)
        self.from_cache = from_cache
        self.stale = stale
        self.fetched_at = fetched_at



# Ricerca in italiano (2026-11-22): la libreria e' in inglese ("nero" non
# trova nulla, "black" si'). Le parole di colore/finitura italiane vengono
# tradotte prima della ricerca; marche e parole sconosciute restano uguali.
_IT_EN = {
    "nero": "black", "bianco": "white", "rosso": "red", "verde": "green",
    "blu": "blue", "azzurro": "blue", "celeste": "light blue", "giallo": "yellow",
    "arancione": "orange", "arancio": "orange", "viola": "purple", "lilla": "lilac",
    "rosa": "pink", "fucsia": "magenta", "magenta": "magenta", "grigio": "grey",
    "marrone": "brown", "beige": "beige", "panna": "cream", "crema": "cream",
    "oro": "gold", "dorato": "gold", "argento": "silver", "argentato": "silver",
    "bronzo": "bronze", "rame": "copper", "trasparente": "clear",
    "turchese": "turquoise", "acquamarina": "aqua", "ciano": "cyan",
    "bordeaux": "burgundy", "corallo": "coral", "pesca": "peach", "lime": "lime",
    "oliva": "olive", "militare": "olive", "sabbia": "sand", "legno": "wood",
    "marmo": "marble", "seta": "silk", "opaco": "matte", "lucido": "glossy",
    "scuro": "dark", "chiaro": "light", "fluorescente": "neon", "fluo": "neon",
    "fosforescente": "glow", "glitter": "glitter", "brillantini": "sparkle",
    "pietra": "stone", "cielo": "sky", "mare": "ocean", "notte": "night",
    "neve": "snow", "fuoco": "fire", "cioccolato": "chocolate", "caffe": "coffee",
    "caffè": "coffee", "carbonio": "carbon", "galassia": "galaxy",
}
# femminili e plurali: nera/neri/nere, bianca/bianchi/bianche, grigia/grigi...
_IRREG = {"bianca": "bianco", "bianchi": "bianco", "bianche": "bianco",
          "grigia": "grigio", "grigi": "grigio", "grigie": "grigio",
          "lucida": "lucido", "lucidi": "lucido", "lucide": "lucido",
          "arancioni": "arancione", "marroni": "marrone", "trasparenti": "trasparente",
          "fluorescenti": "fluorescente", "fosforescenti": "fosforescente",
          "celesti": "celeste", "turchesi": "turchese", "argentata": "argentato",
          "dorata": "dorato", "dorati": "dorato", "dorate": "dorato"}


def _it_word(w: str) -> str | None:
    w = _IRREG.get(w, w)
    if w in _IT_EN:
        return _IT_EN[w]
    for end in ("a", "i", "e"):  # nera -> nero, rossi -> rosso
        if w.endswith(end) and w[:-1] + "o" in _IT_EN:
            return _IT_EN[w[:-1] + "o"]
    return None


def translate_query(query: str) -> str:
    """'PLA nero opaco' -> 'PLA black matte'. Senza parole italiane la
    query resta identica."""
    out = []
    for word in (query or "").split():
        en = _it_word(word.lower())
        out.append(en if en else word)
    return " ".join(out)

def normalize_hex(value: object) -> str | None:
    """Hex -> #rrggbb minuscolo; None se non e' un hex valido.

    Tollera spazi, il prefisso '#' e la forma corta rgb (3 cifre,
    espansa a 6).
    """
    if not isinstance(value, str):
        return None
    raw = value.strip().lstrip("#")
    if len(raw) == 3 and all(c in "0123456789abcdefABCDEF" for c in raw):
        raw = "".join(ch * 2 for ch in raw)
    if not _HEX_RE.match(raw):
        return None
    return "#" + raw.lower()


def normalize_record(attrs: dict, index: int = 0) -> dict:
    """Attributi grezzi di <swatch-card> -> {id, name, brand, hex}.

    Campi mancanti/invalidi tollerati (il record non va mai perso):
    hex -> None se non valido, brand -> None, id -> suffisso
    numerico dello slug (convenzione <...>-<id>) -> slug -> id
    sintetico numerato, name -> id.
    """
    hex_color = normalize_hex(attrs.get("color"))
    name = str(attrs.get("name") or "").strip()
    brand = str(attrs.get("mfr") or "").strip() or None
    rid = str(attrs.get("id") or "").strip()
    if not rid:
        # lo slug del sito e' <marca>-<nome>-<id>: l'id e' il suffisso
        # numerico, se presente
        slug = str(attrs.get("slug") or "").strip()
        match = re.search(r"-(\d+)$", slug)
        rid = match.group(1) if match else (
            slug or f"filamentcolors-{index + 1}"
        )
    return {
        "id": rid,
        "name": name or rid,
        "brand": brand,
        "hex": hex_color,
    }


def parse_cards(html: str) -> list[dict]:
    """Estrae i record normalizzati da un frammento HTML di ricerca."""
    records = []
    for block in _CARD_RE.findall(html):
        attrs = dict(_ATTR_RE.findall(block))
        records.append(normalize_record(attrs, len(records)))
    return records


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _age_s(fetched_at: str | None) -> float | None:
    """Eta' in secondi della cache (None se l'istante non e' leggibile)."""
    if not isinstance(fetched_at, str):
        return None
    try:
        fetched = datetime.fromisoformat(fetched_at)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - fetched).total_seconds()


class FilamentcolorsClient:
    """Client della libreria colori di filamentcolors.xyz con cache a disco.

    Uso:
        client = FilamentcolorsClient()           # cache in CACHE_PATH
        results = client.search("red", limit=10)  # list[dict] + flag

    I test iniettano `client` (httpx.MockTransport) o una cache_path
    isolata; senza argomenti usa la cache in ~/.orcaforge/cache/.
    """

    def __init__(
        self,
        cache_path: str | Path | None = None,
        timeout: float = HTTP_TIMEOUT_S,
    ) -> None:
        self.cache_path = Path(cache_path) if cache_path else CACHE_PATH
        self.timeout = timeout

    # ---------------------------------------------------------------- cache

    def _load_cache(self) -> dict | None:
        """Cache a disco o None (assente, corrotta o non una dict)."""
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        return payload

    def _save_cache(self, query: str, colors: list[dict], fetched_at: str) -> None:
        """Scrivi la cache (write atomico: file temporaneo + replace)."""
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"fetched_at": fetched_at, "query": query, "colors": colors}
        tmp = self.cache_path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        tmp.replace(self.cache_path)

    # ----------------------------------------------------------------- rete

    def _fetch(self, query: str, client: httpx.Client | None) -> list[dict]:
        """GET ?f=<query> con X-Searchbar; 1 retry su errore di trasporto.

        Fallimento HTTP/timeout -> SiteError (status quando c'e').
        Risposta 200 che e' la sfida Cloudflare -> SiteError(blocked).
        """
        url = f"{LIBRARY_URL}?f={quote(query)}"
        own = client is None
        if own:
            client = httpx.Client(follow_redirects=True)
        try:
            response: httpx.Response | None = None
            for attempt in (1, 2):
                try:
                    response = client.get(
                        url, headers=SEARCH_HEADERS, timeout=self.timeout
                    )
                    break
                except httpx.TransportError as exc:  # timeout incluso
                    if attempt == 1:
                        time.sleep(RETRY_BACKOFF_S)
                        continue
                    raise SiteError(
                        f"filamentcolors.xyz non raggiungibile: {exc}"
                    ) from None
            if response is None:  # difensivo (irraggiungibile)
                raise SiteError(f"richiesta interrotta su {url}")
            if response.status_code >= 400:
                raise SiteError(
                    f"HTTP {response.status_code} su {url}: "
                    f"{response.text[:200]}",
                    status=response.status_code,
                )
            if _is_cloudflare_challenge(response):
                raise SiteError(
                    "filamentcolors.xyz sta bloccando le richieste "
                    "automatiche da questa rete (protezione anti-bot "
                    "Cloudflare); riprova piu' tardi",
                    status=response.status_code,
                    blocked=True,
                )
            return parse_cards(response.text)
        finally:
            if own:
                client.close()

    # --------------------------------------------------------------- search

    def search(
        self,
        query: str = "",
        limit: int = 50,
        client: httpx.Client | None = None,
    ) -> ColorResults:
        """Cerca colori (query vuota = i 15 swatch di default della libreria).

        Ritorna ColorResults (una list[dict] di {id, name, brand, hex})
        con i flag from_cache/stale/fetched_at:
        - cache fresca (TTL 24h) e con la stessa query -> cache,
          nessun hit di rete;
        - altrimenti fetch di rete; al successo la cache e' rinfrescata;
        - fallimento di rete + cache esistente -> si ritorna comunque
          la cache (stale=True); senza cache -> SiteError.
        `limit` e' applicato client-side (il sito risponde con ~15 item
        al massimo e ignora la pagina). `client` e' per dependency
        injection (test: httpx.MockTransport).
        """
        q = (query or "").strip()
        limit = max(1, int(limit))
        cached = self._load_cache()
        age = _age_s(cached.get("fetched_at")) if cached else None
        if cached and cached.get("query") == q and age is not None and age < TTL_S:
            colors = [c for c in cached.get("colors", []) if isinstance(c, dict)]
            return ColorResults(
                colors[:limit],
                from_cache=True,
                stale=False,
                fetched_at=cached.get("fetched_at"),
            )
        try:
            fetched_at = _now_iso()
            colors = self._fetch(q, client)
            self._save_cache(q, colors, fetched_at)
            return ColorResults(colors[:limit], fetched_at=fetched_at)
        except SiteError:
            if cached and cached.get("colors"):
                colors = [c for c in cached["colors"] if isinstance(c, dict)]
                return ColorResults(
                    colors[:limit],
                    from_cache=True,
                    stale=True,
                    fetched_at=cached.get("fetched_at"),
                )
            raise