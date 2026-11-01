"""Fixture comuni: i test non devono mai leggere le credenziali reali
salvate dall'utente in ~/.orcaforge/credentials.json."""

import pytest

from app import config


@pytest.fixture(autouse=True)
def _credenziali_isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CREDENTIALS_PATH", tmp_path / "credentials.json")
