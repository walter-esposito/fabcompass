"""Fixture comuni: i test non devono mai leggere le credenziali reali
salvate dall'utente in ~/.orcaforge/credentials.json."""

import pytest

from app import config

# borsa e cintura si importano a vicenda passando da qui: prima questo modulo,
# come fa l'app, altrimenti test_bag e test_belt da soli non partono
from app.services.fdm import signs3d  # noqa: F401


@pytest.fixture(autouse=True)
def _credenziali_isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CREDENTIALS_PATH", tmp_path / "credentials.json")
    # i job dei test non finiscono fra i lavori salvati dell'utente
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(config, "USER_MACHINES_DIR", tmp_path / "machines")
    monkeypatch.setattr(config, "CALIBRATIONS_PATH", tmp_path / "calibrations.json")
    monkeypatch.setattr(config, "READINESS_PATH", tmp_path / "readiness.json")
    monkeypatch.setattr(config, "FDM_PREFS_PATH", tmp_path / "fdm_prefs.json")
    monkeypatch.setattr(config, "AI_PREFS_PATH", tmp_path / "ai_assistant.json")
    # libreria vinish.dev: nei test niente rete (indice vuoto, i suoi test
    # ne mettono uno finto)
    from app.services.sites import vinish as _vinish

    async def _no_index(client=None):
        return {"cats": [], "models": []}
    monkeypatch.setattr(_vinish, "_load_index", _no_index)
    monkeypatch.setattr(config, "MY_MACHINES_PATH", tmp_path / "my_machines.json")
    monkeypatch.setattr(config, "HEIGHTMAPS_DIR", tmp_path / "heightmaps")
    monkeypatch.setattr(config, "TIMELAPSE_DIR", tmp_path / "timelapse")
    monkeypatch.setattr(config, "SCANS_DIR", tmp_path / "scansioni")
    monkeypatch.setattr(config, "SERVER_PATH", tmp_path / "server.json")
    monkeypatch.setattr(config, "QUEUE_PATH", tmp_path / "queue.json")
    # mappe: mai la cache o le nazioni scaricate dall'utente
    monkeypatch.setattr(config, "MAPS_CACHE_DIR", tmp_path / "mapcache")
    monkeypatch.setattr(config, "MAPS_LOCAL_DIR", tmp_path / "maps")
    # bobine e Spoolman: mai quelli reali dell'utente
    monkeypatch.setattr(config, "SPOOLS_PATH", tmp_path / "spools.json")
    monkeypatch.setattr(config, "SPOOLMAN_CONFIG_PATH", tmp_path / "spoolman.json")
    # connessioni: mai le macchine vere dell'utente (2026-11-22: un test
    # raggiungeva la Z1 reale con l'IP salvato)
    monkeypatch.setattr(config, "CONNECTIONS_CONFIG_PATH", tmp_path / "connections.json")
    # correzioni ai profili e diario «Com'è andata?» (2026-12-12)
    monkeypatch.setattr(config, "MACHINE_TWEAKS_PATH", tmp_path / "machine_tweaks.json")
    monkeypatch.setattr(config, "OUTCOMES_PATH", tmp_path / "outcomes.json")
    monkeypatch.setattr(config, "USAGE_PATH", tmp_path / "usage.json")
    monkeypatch.setattr(config, "NOTIFY_PATH", tmp_path / "notify.json")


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
    # profili di serie senza le correzioni dell'utente (machine_tweaks)
    for k in main._BUILTIN_MACHINES:
        main.MACHINES[k] = main._PROFILE_ORIGINALS[k]
    main._GRBL_LAST.clear()
    yield
    for k in main._BUILTIN_MACHINES:
        main.MACHINES[k] = main._PROFILE_ORIGINALS[k]
    for k in [k for k in main.MACHINES if k not in main._BUILTIN_MACHINES]:
        main.MACHINES.pop(k)
    main.MACHINES.update(saved)


@pytest.fixture(autouse=True)
def _profondita_finta(monkeypatch):
    """Il modello di profondità (27 MB da Hugging Face) non si scarica nei
    test: al suo posto una cupola al centro (1 = vicino)."""
    import numpy as np

    from app.services import depth

    def fake(img):
        h, w = 64, max(8, int(64 * img.width / max(1, img.height)))
        yy, xx = np.mgrid[0:h, 0:w]
        r = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2))
        return np.clip(1 - r, 0, 1).astype(np.float32)

    monkeypatch.setattr(depth, "estimate", fake)
