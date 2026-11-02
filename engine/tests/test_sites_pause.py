"""Ricerca siti: pausa dopo blocco anti-bot / 429 e cache delle ricerche."""

import asyncio

from app.services.sites import search
from app.services.sites.base import SiteError


class _Src:
    def __init__(self, exc=None):
        self.calls = 0
        self.exc = exc

    async def search(self, query, limit=20, client=None):
        self.calls += 1
        if self.exc:
            raise self.exc
        return [{"source": "x", "id": query}]


def _run(monkeypatch, sources, q="clamp"):
    monkeypatch.setattr(search, "SOURCES", sources)
    return asyncio.run(search.combined_search(q, client=object()))


def test_429_mette_in_pausa_col_retry_after(monkeypatch):
    sr = _Src(SiteError("troppe richieste", status=429, retry_after=120))
    _, errors = _run(monkeypatch, [("svgrepo", sr)])
    assert errors[0]["kind"] == "rate_limited" and "riprova da solo" in errors[0]["error"]
    _, errors2 = _run(monkeypatch, [("svgrepo", sr)], q="altro")
    assert sr.calls == 1  # in pausa: nessuna nuova richiesta al sito
    assert errors2[0]["retry_at"] == errors[0]["retry_at"]


def test_blocco_cloudflare_in_pausa_e_chiave_mancante_no(monkeypatch):
    tv = _Src(SiteError("anti-bot", status=403, blocked=True))
    mo = _Src(SiteError("manca la chiave", status=401))
    for _ in range(2):
        _, errors = _run(monkeypatch, [("thingiverse", tv), ("makeronline", mo)])
    assert tv.calls == 1 and mo.calls == 2
    kinds = {e["source"]: e["kind"] for e in errors}
    assert kinds == {"thingiverse": "blocked", "makeronline": "auth"}


def test_stessa_ricerca_dalla_cache(monkeypatch):
    sp = _Src()
    _run(monkeypatch, [("snapmaker", sp)])
    results, _ = _run(monkeypatch, [("snapmaker", sp)], q=" CLAMP ")
    assert sp.calls == 1 and results == [{"source": "x", "id": "clamp"}]
