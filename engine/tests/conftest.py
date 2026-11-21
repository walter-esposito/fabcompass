"""Fixture comuni: i test non devono mai leggere le credenziali reali
salvate dall'utente in ~/.orcaforge/credentials.json."""

import pytest

from app import config


@pytest.fixture(autouse=True)
def _credenziali_isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CREDENTIALS_PATH", tmp_path / "credentials.json")
    # i job dei test non finiscono fra i lavori salvati dell'utente
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")


@pytest.fixture(autouse=True)
def _ricerca_siti_pulita():
    """Cache e pause della ricerca siti non passano da un test all'altro."""
    from app.services.sites import search

    search.reset_state()
    yield
    search.reset_state()
