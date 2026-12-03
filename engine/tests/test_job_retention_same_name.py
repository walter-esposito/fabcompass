"""Pulizia dei job vecchi e file con lo stesso nome (2026-12-03).

I caricamenti tengono il nome del file: ricaricando "t.svg" quando i job
superavano MAX_JOBS, la pulizia del job piu' vecchio (stesso file)
cancellava il file appena caricato e il lavoro nuovo falliva con
"No such file or directory". Trovato provando il motore impacchettato.
"""

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod

SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
       b'viewBox="0 0 60 40"><rect x="5" y="5" width="50" height="30" '
       b'fill="none" stroke="black"/></svg>')


@pytest.fixture()
def client(tmp_path, monkeypatch):
    for d in ("gcode", "designs"):
        (tmp_path / d).mkdir()
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    monkeypatch.setattr(main_mod, "MAX_JOBS", 2)
    main_mod._JOBS.clear()
    yield TestClient(main_mod.app)
    main_mod._JOBS.clear()


@pytest.mark.parametrize("proc", ["laser", "cnc"])
def test_ricaricare_lo_stesso_file_oltre_il_limite(client, proc):
    for _ in range(4):
        r = client.post(f"/api/{proc}/jobs", files={"file": ("t.svg", SVG, "image/svg+xml")})
        assert r.status_code == 201, r.text
    assert (main_mod.DESIGNS_DIR / "t.svg").exists()
