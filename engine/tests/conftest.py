"""Fixture comuni: i test non devono mai leggere le credenziali reali
salvate dall'utente in ~/.orcaforge/credentials.json."""

import pytest

from app import config


@pytest.fixture(autouse=True)
def _credenziali_isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CREDENTIALS_PATH", tmp_path / "credentials.json")
    # i job dei test non finiscono fra i lavori salvati dell'utente
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(config, "USER_MACHINES_DIR", tmp_path / "machines")
    monkeypatch.setattr(config, "CALIBRATIONS_PATH", tmp_path / "calibrations.json")
    monkeypatch.setattr(config, "HEIGHTMAPS_DIR", tmp_path / "heightmaps")
    monkeypatch.setattr(config, "TIMELAPSE_DIR", tmp_path / "timelapse")
    monkeypatch.setattr(config, "QUEUE_PATH", tmp_path / "queue.json")
    # bobine e Spoolman: mai quelli reali dell'utente
    monkeypatch.setattr(config, "SPOOLS_PATH", tmp_path / "spools.json")
    monkeypatch.setattr(config, "SPOOLMAN_CONFIG_PATH", tmp_path / "spoolman.json")
    # connessioni: mai le macchine vere dell'utente (2026-11-22: un test
    # raggiungeva la Z1 reale con l'IP salvato)
    monkeypatch.setattr(config, "CONNECTIONS_CONFIG_PATH", tmp_path / "connections.json")


@pytest.fixture(autouse=True)
def _ricerca_siti_pulita():
    """Cache e pause della ricerca siti non passano da un test all'altro."""
    from app.services.sites import search

    search.reset_state()
    yield
    search.reset_state()


@pytest.fixture(autouse=True)
def _macchine_utente_isolate():
    """Le macchine aggiunte dall'utente (~/.orcaforge/machines) non entrano
    nei test, e quelle aggiunte da un test non passano al successivo."""
    from app import main

    saved = {k: main.MACHINES.pop(k) for k in list(main.MACHINES) if k not in main._BUILTIN_MACHINES}
    yield
    for k in [k for k in main.MACHINES if k not in main._BUILTIN_MACHINES]:
        main.MACHINES.pop(k)
    main.MACHINES.update(saved)
