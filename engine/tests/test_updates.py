"""Versione nuova di FabCompass (2026-12-12, services/updates.py)."""

import pytest

from app.services import updates


@pytest.fixture(autouse=True)
def _no_cache():
    updates._cache.update(t=0.0, data=None)
    yield
    updates._cache.update(t=0.0, data=None)


@pytest.mark.parametrize("a,b", [
    ("0.7.1-beta", "0.7.0-beta"),
    ("0.7.0", "0.7.0-beta"),
    ("0.10.0-beta", "0.9.0-beta"),
    ("1.0.0", "0.99.9"),
    ("0.7.0-beta.2", "0.7.0-beta.1"),
])
def test_newer(a, b):
    assert updates.newer(a, b)
    assert not updates.newer(b, a)


def test_same_version_is_not_newer():
    assert not updates.newer("0.7.0-beta", "0.7.0-beta")


def test_check_available_and_cache():
    calls = []

    def fetch(url):
        calls.append(url)
        return {"version": "0.8.0-beta"}

    r = updates.check("0.7.0-beta", fetch=fetch)
    assert r["available"] and r["latest"] == "0.8.0-beta" and r["error"] is None
    assert calls == [updates.LATEST_URL]
    updates.check("0.7.0-beta", fetch=fetch)
    assert len(calls) == 1  # seconda volta dalla cache


def test_check_offline_says_unknown():
    def fetch(url):
        raise OSError("niente rete")

    r = updates.check("0.7.0-beta", fetch=fetch)
    assert r["available"] is False and r["latest"] is None and "rete" in r["error"]


def test_endpoint(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setattr(updates, "_fetch", lambda url: {"version": "99.0.0"})
    r = TestClient(app).get("/api/update?force=true").json()
    assert r["available"] is True and r["latest"] == "99.0.0"
