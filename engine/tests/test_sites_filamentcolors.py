"""Adapter filamentcolors.xyz: test OFFLINE (httpx.MockTransport, no rete).

L'endpoint reale (scoperto 2026-11-06) e' GET /library/?f=<q> con
header X-Searchbar: true -> frammento HTML con <swatch-card id color
mfr name type slug ...> (massimo ~15, page ignorato). Coprono:
- normalizzazione hex (casing/spazi/prefisso # -> #rrggbb) e campi
  mancanti tollerati (unitari + end-to-end via search);
- cache a disco: il primo call crea il json file; col secondo call a
  rete fallita tornano i colori in cache (stale=True, from_cache);
- query vuota -> lista non vuota (mock); limit rispettato
  (client-side);
- SiteError se la rete fallisce E non c'e' cache;
- TTL 24h: cache fresca -> nessun hit di rete; cache vecchia o query
  diversa -> refresh.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.services.sites import filamentcolors as fc
from app.services.sites.base import SiteError


def _card(attrs: dict) -> str:
    """Elemento <swatch-card> con attributi uno per riga (come il sito)."""
    inner = "".join(f'{key}="{value}"\n' for key, value in attrs.items())
    return f"<swatch-card\n{inner}></swatch-card>"


def _partial(cards: list[dict]) -> str:
    """Frammento HTML di ricerca (wrapper + swatch-card)."""
    wrapper = '<script id="filterValues" type="application/json">{}</script>\n'
    return wrapper + "\n".join(_card(c) for c in cards)


CARDS = [
    {
        "id": "4790",
        "color": "DD6B85",
        "mfr": "Inland",
        "name": "Glass Watermelon Red",
        "type": "PLA",
        "slug": "inland-glass-watermelon-red-pla-4790",
        "td": "100.0",
        "available": "True",
        "cardImgUrl": "/media/inland-glass-watermelon-red-pla-4790-thumb.jpg",
        "distance": "",
    },
    {
        "id": "3069",
        "color": "#E35E62",
        "mfr": "Sunlu",
        "name": "Red",
        "type": "PETG",
        "slug": "sunlu-red-petg-3069",
        "td": "",
        "available": "True",
        "cardImgUrl": "/media/sunlu-red-petg-3069-thumb.jpg",
        "distance": "",
    },
    {
        "id": "4850",
        "color": " 564745 ",
        "mfr": "Inland",
        "name": "Dark Red",
        "type": "ABS Carbon Fiber",
        "slug": "inland-dark-red-abs-carbon-fiber-4850",
        "td": "0.7",
        "available": "True",
        "cardImgUrl": "/media/inland-dark-red-abs-carbon-fiber-4850-thumb.jpg",
        "distance": "",
    },
    # record con campi mancanti: no color, mfr e name vuoti
    {
        "id": "4896",
        "color": "",
        "mfr": "",
        "name": "",
        "type": "PLA Pro",
        "slug": "matterhackers-translucent-red-pla-pro-4896",
        "td": "None",
        "available": "True",
        "cardImgUrl": "/media/matterhackers-translucent-red-pla-pro-4896-thumb.jpg",
        "distance": "",
    },
]


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _handler_ok(cards: list[dict]):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.host == "filamentcolors.xyz"
        assert request.url.path == "/library/"
        assert request.headers.get("x-searchbar") == "true"
        return httpx.Response(200, text=_partial(cards))

    return handler


def _handler_fail():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("rete offline (mock)")

    return handler


@pytest.fixture()
def cache_path(tmp_path) -> Path:
    return tmp_path / "cache" / "filamentcolors.json"


@pytest.fixture()
def client(cache_path) -> fc.FilamentcolorsClient:
    return fc.FilamentcolorsClient(cache_path=cache_path)


# ------------------------------------------------------------ normalizzazione


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("DD6B85", "#dd6b85"),
        ("dd6b85", "#dd6b85"),
        ("#DD6B85", "#dd6b85"),
        ("  E35E62  ", "#e35e62"),
        ("f00", "#ff0000"),
        ("", None),
        ("zzzzzz", None),
        ("12345", None),
        (None, None),
        (123, None),
    ],
)
def test_normalize_hex(raw, expected):
    assert fc.normalize_hex(raw) == expected


def test_normalize_record_missing_fields():
    """Campi mancanti tollerati: il record non va mai perso."""
    rec = fc.normalize_record(
        {"id": "4896", "slug": "matterhackers-translucent-red-pla-pro-4896"}
    )
    assert rec == {"id": "4896", "name": "4896", "brand": None, "hex": None}
    # id mancante: derivato dal suffisso numerico dello slug
    rec2 = fc.normalize_record({"slug": "sunlu-red-petg-3069", "color": "E35E62"})
    assert rec2["id"] == "3069"
    assert rec2["hex"] == "#e35e62"
    # tutto mancante: id sintattico numerato
    rec3 = fc.normalize_record({}, index=4)
    assert rec3["id"] == "filamentcolors-5"
    assert rec3["brand"] is None
    assert rec3["hex"] is None


def test_parse_cards_empty():
    assert fc.parse_cards("") == []
    assert fc.parse_cards("<html>nessun swatch-card qui</html>") == []


def test_search_normalizes(client):
    """End-to-end: casing/prefisso/spazi -> #rrggbb, campi tollerati."""
    with _client(_handler_ok(CARDS)) as http:
        results = client.search("red", client=http)
    assert len(results) == 4
    r0 = results[0]
    assert r0["id"] == "4790"
    assert r0["name"] == "Glass Watermelon Red"
    assert r0["brand"] == "Inland"
    assert r0["hex"] == "#dd6b85"
    # prefisso # e spazi normalizzati
    assert results[1]["hex"] == "#e35e62"
    assert results[2]["hex"] == "#564745"
    # record con campi mancanti: tollerato, hex None, name = id
    assert results[3]["hex"] is None
    assert results[3]["brand"] is None
    assert results[3]["name"] == "4896"


# ---------------------------------------------------------------------- cache


def test_first_call_populates_cache(client, cache_path):
    """Primo call (200): la cache a disco viene scritta."""
    with _client(_handler_ok(CARDS)) as http:
        results = client.search("red", client=http)
    assert results.stale is False
    assert results.from_cache is False
    assert cache_path.exists()
    payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert payload["query"] == "red"
    assert isinstance(payload["colors"], list) and len(payload["colors"]) == 4
    assert payload["colors"][0]["hex"] == "#dd6b85"
    # fetched_at ISO leggibile
    datetime.fromisoformat(payload["fetched_at"])


def test_offline_returns_cached_stale(client, cache_path):
    """Primo call 200 (cache scritta), rete fallita -> colori in cache.

    La cache viene invecchiata oltre il TTL in modo che il refresh
    venga effettivamente tentato (e fallisca): flag stale=True.
    """
    with _client(_handler_ok(CARDS)) as http:
        client.search("red", client=http)
    payload = json.loads(cache_path.read_text(encoding="utf-8"))
    payload["fetched_at"] = (
        datetime.now(timezone.utc) - timedelta(hours=25)
    ).isoformat()
    cache_path.write_text(json.dumps(payload), encoding="utf-8")
    with _client(_handler_fail()) as http:
        results = client.search("red", client=http)
    assert results.stale is True
    assert results.from_cache is True
    assert results.fetched_at is not None
    assert len(results) == 4
    assert results[0]["id"] == "4790"
    assert results[0]["hex"] == "#dd6b85"


def test_http_failure_without_cache_raises(client, cache_path):
    """Rete fallita E nessuna cache -> SiteError (mai una lista inventata)."""
    with _client(_handler_fail()) as http:
        with pytest.raises(SiteError):
            client.search("red", client=http)
    assert not cache_path.exists()


def test_fresh_cache_no_network(client):
    """Cache fresca (TTL 24h) e stessa query -> nessun hit di rete."""
    with _client(_handler_ok(CARDS)) as http:
        client.search("red", client=http)

    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError("la rete non va chiamata con cache fresca")

    with _client(never) as http:
        results = client.search("red", client=http)
    assert results.from_cache is True
    assert results.stale is False
    assert len(results) == len(CARDS)


def test_stale_cache_refetches(client, cache_path):
    """Cache vecchia di 25h (TTL superato) -> refresh di rete."""
    old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    cache_path.parent.mkdir(parents=True)
    cache_path.write_text(
        json.dumps({"fetched_at": old, "query": "red", "colors": []}),
        encoding="utf-8",
    )
    with _client(_handler_ok(CARDS)) as http:
        results = client.search("red", client=http)
    assert results.from_cache is False
    assert len(results) == len(CARDS)
    payload = json.loads(cache_path.read_text(encoding="utf-8"))
    age = datetime.now(timezone.utc) - datetime.fromisoformat(payload["fetched_at"])
    assert age.total_seconds() < 60


def test_query_change_refetches(client, cache_path):
    """Query diversa rispetto alla cache (per quanto fresca) -> refresh."""
    with _client(_handler_ok(CARDS)) as http:
        client.search("red", client=http)
    with _client(_handler_ok(CARDS)) as http:
        results = client.search("blue", client=http)
    assert results.from_cache is False
    payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert payload["query"] == "blue"


# ------------------------------------------------------------- query e limit


def test_empty_query_returns_nonempty(client):
    """Query vuota: i 15 swatch di default (mock 4) -> lista non vuota."""
    with _client(_handler_ok(CARDS)) as http:
        results = client.search(limit=50, client=http)
    assert len(results) == len(CARDS)
    assert all(isinstance(r, dict) for r in results)


def test_limit_respected(client):
    """limit applicato client-side sulla risposta del mock."""
    with _client(_handler_ok(CARDS)) as http:
        results = client.search("red", limit=2, client=http)
    assert len(results) == 2
    assert [r["id"] for r in results] == ["4790", "3069"]

# 2026-11-22: ricerca in italiano tradotta (la libreria e' in inglese)
def test_query_italiana_tradotta():
    from app.services.sites.filamentcolors import translate_query as tq

    assert tq("nero") == "black"
    assert tq("Nera") == "black"
    assert tq("PLA bianco opaco") == "PLA white matte"
    assert tq("grigia scura") == "grey dark"
    assert tq("rossi") == "red"
    assert tq("Prusament Galaxy Black") == "Prusament Galaxy Black"  # gia' inglese: uguale
    assert tq("") == ""
