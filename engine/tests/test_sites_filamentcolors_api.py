"""Test API libreria colori filamentcolors.xyz (2026-11-06):
GET /api/sites/filamentcolors?query=&limit= (query default "", limit
default 50, massimo 100).

Offline-safe: TestClient + httpx.MockTransport (stesso meccanismo di
test_sites_filamentcolors, che inietta il client in search(); qui
l'endpoint istanzia il proprio client, quindi il modulo httpx
nell'namespace dell'adapter viene sostituito con uno shim il cui
Client usa MockTransport) + cache a disco in cartella tmp isolata
(CACHE_PATH patchata, mai ~/.orcaforge).

Si esegue da engine/ con:
    python -m pytest tests/test_sites_filamentcolors_api.py -q
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod
from app.services.sites import filamentcolors as fc

try:  # riuso gli helper di mock (stessa cartella test, importabile in pytest)
    from test_sites_filamentcolors import CARDS, _handler_fail, _handler_ok
except ImportError:  # duplicato minimale se non importabile
    def _card(attrs):
        inner = "".join(f'{k}="{v}"\n' for k, v in attrs.items())
        return f"<swatch-card\n{inner}></swatch-card>"

    def _handler_ok(cards):
        def handler(request):
            return httpx.Response(200, text="\n".join(_card(c) for c in cards))
        return handler

    def _handler_fail():
        def handler(request):
            raise httpx.ConnectError("rete offline (mock)")
        return handler

    CARDS = [
        {"id": "4790", "color": "DD6B85", "mfr": "Inland",
         "name": "Glass Watermelon Red", "type": "PLA",
         "slug": "inland-glass-watermelon-red-pla-4790"},
        {"id": "3069", "color": "#E35E62", "mfr": "Sunlu", "name": "Red",
         "type": "PETG", "slug": "sunlu-red-petg-3069"},
    ]

# Molti swatch per verificare la limitazione di limit a 100 (il sito
# reale risponde al massimo con ~15 elementi).
BIG_CARDS = [
    {
        "id": str(1000 + i),
        "color": format(0xD00000 + i, "06X"),
        "mfr": "Mock",
        "name": f"Mock Color {i}",
        "type": "PLA",
        "slug": f"mock-color-{i}",
    }
    for i in range(150)
]

URL = "/api/sites/filamentcolors"


@pytest.fixture()
def cache_path(tmp_path):
    return tmp_path / "cache" / "filamentcolors.json"


@pytest.fixture()
def mock_http(monkeypatch, cache_path):
    """Sostituisce l'httpx dell'adapter con uno shim il cui Client usa
    httpx.MockTransport (stesso meccanismo di test_sites_filamentcolors)
    e la cache a disco con un percorso tmp. Ritorna set_handler(handler)."""
    real = httpx
    state = {}

    class _Client:
        def __init__(self, *args, **kwargs):
            self._c = real.Client(transport=real.MockTransport(state["handler"]))

        def get(self, *args, **kwargs):
            return self._c.get(*args, **kwargs)

        def close(self):
            self._c.close()

    class _Shim:
        Client = _Client
        TransportError = real.TransportError

    def set_handler(handler):
        state["handler"] = handler

    monkeypatch.setattr(fc, "httpx", _Shim)
    monkeypatch.setattr(fc, "CACHE_PATH", cache_path)
    return set_handler


@pytest.fixture()
def client():
    with TestClient(main_mod.app) as c:
        yield c


def test_200_fresh_fetch(client, mock_http):
    """200 su fetch fresco: colors e' una lista di dict con
    id/name/brand/hex, from_cache False, fetched_at presente."""
    mock_http(_handler_ok(CARDS))
    r = client.get(URL, params={"query": "red", "limit": 10})
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "filamentcolors.xyz"
    assert body["from_cache"] is False
    assert body["stale"] is False
    assert body["fetched_at"]
    colors = body["colors"]
    assert isinstance(colors, list) and len(colors) == len(CARDS)
    for c in colors:
        assert isinstance(c, dict)
        assert set(c) == {"id", "name", "brand", "hex"}
    assert colors[0]["id"] == "4790"
    assert colors[0]["name"] == "Glass Watermelon Red"
    assert colors[0]["brand"] == "Inland"
    assert colors[0]["hex"] == "#dd6b85"


def test_200_stale_cache(client, mock_http, cache_path):
    """200 sul percorso stale: HTTP mockato che fallisce + cache file
    esistente (scaduta) -> stale True, i dati tornano comunque."""
    old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    cache_path.parent.mkdir(parents=True)
    payload = {
        "fetched_at": old,
        "query": "red",
        "colors": [
            {"id": "4790", "name": "Glass Watermelon Red",
             "brand": "Inland", "hex": "#dd6b85"},
        ],
    }
    cache_path.write_text(json.dumps(payload), encoding="utf-8")
    mock_http(_handler_fail())
    r = client.get(URL, params={"query": "red"})
    assert r.status_code == 200
    body = r.json()
    assert body["stale"] is True
    assert body["from_cache"] is True
    assert body["fetched_at"] == old
    assert body["colors"][0]["id"] == "4790"


def test_502_network_down_no_cache(client, mock_http, cache_path):
    """502 con messaggio italiano ASCII leggibile: HTTP fallita +
    cartella cache vuota (mai un 500 grezzo)."""
    mock_http(_handler_fail())
    assert not cache_path.exists()
    r = client.get(URL, params={"query": "red"})
    assert r.status_code == 502
    detail = r.json()["detail"]
    assert "filamentcolors.xyz" in detail
    assert detail.isascii()


def test_limit_clamped_to_100(client, mock_http):
    """limit limitata a 100: richiesta limit=5000 -> al massimo 100
    colori (qui esattamente 100)."""
    mock_http(_handler_ok(BIG_CARDS))
    r = client.get(URL, params={"query": "mock", "limit": 5000})
    assert r.status_code == 200
    colors = r.json()["colors"]
    assert len(colors) <= 100
    assert len(colors) == 100


def test_empty_query_returns_colors(client, mock_http):
    """Query vuota (default) -> 200 con colori non vuoti (mock)."""
    mock_http(_handler_ok(CARDS))
    r = client.get(URL)
    assert r.status_code == 200
    colors = r.json()["colors"]
    assert isinstance(colors, list) and len(colors) > 0