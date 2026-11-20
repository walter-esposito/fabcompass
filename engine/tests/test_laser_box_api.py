"""Test API generatore casse laser (2026-11-05): POST /api/laser/box
(anteprima) e POST /api/laser/box/job (job laser reale attraverso la
pipeline laser esistente).

Offline-safe: TestClient + cartelle tmp (nessun hardware reale); le
macchine laser sono quelle dei profili spediti (mecpow_x5pro,
makera_z1pro_laser). Stile e convenzioni come tests/test_cnc_api.py.

Si esegue da engine/ con:  python -m pytest tests/test_laser_box_api.py -q
"""

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod

# Stesse misure del default della pagina /laser tab "Casse"
# (BoxGenerator.tsx): 120 x 90 x 50, spessore 3, kerf 0.2, finger 10.
BOX = {
    "width": 120,
    "depth": 90,
    "height": 50,
    "thickness": 3,
    "kerf": 0.2,
    "finger_size": 10,
    "lid": False,
}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con GCODE_DIR/DESIGNS_DIR su cartelle tmp isolate
    (stessa convenzione di test_cnc_api): i test non scrivono in
    ~/.orcaforge."""
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    with TestClient(main_mod.app) as c:
        yield c


# --- POST /api/laser/box (anteprima) -------------------------------------


def test_box_preview_200_shape(client):
    """200 col contratto BoxFlatPreview: svg + dimensioni mm + filename;
    la piattina ha 5 pannelli (senza lid) con stroke rosso di taglio."""
    r = client.post("/api/laser/box", json=BOX)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"svg", "width_mm", "height_mm", "filename"}
    assert body["svg"].startswith("<svg") and "viewBox" in body["svg"]
    assert body["filename"].endswith(".svg")
    assert body["width_mm"] > 120
    assert body["height_mm"] > 90
    # Le dimensioni mm coincidono con lo <svg> root.
    assert 'width="%.3fmm"' % body["width_mm"] in body["svg"]
    assert 'height="%.3fmm"' % body["height_mm"] in body["svg"]
    # 5 pannelli chiusi (fondo + 4 pareti) con stroke rosso di taglio.
    assert body["svg"].count("<path") == 5
    assert body["svg"].count('stroke="#ff0000"') == 5


def test_box_preview_defaults_and_null_finger(client):
    """kerf/finger_size assenti -> default del dataclass; anche
    finger_size=null (frontend "vuoto = auto") e' accettato; lid=True
    aggiunge il sesto pannello."""
    r = client.post(
        "/api/laser/box",
        json={"width": 120, "depth": 90, "height": 50, "thickness": 3},
    )
    assert r.status_code == 200, r.text
    assert r.json()["svg"].count("<path") == 5

    r = client.post(
        "/api/laser/box",
        json={"width": 120, "depth": 90, "height": 50, "thickness": 3,
              "finger_size": None, "lid": True},
    )
    assert r.status_code == 200, r.text
    assert r.json()["svg"].count("<path") == 6  # con coperchio


@pytest.mark.parametrize(
    "body",
    [
        {**BOX, "width": 0},                       # deve essere > 0
        {**BOX, "width": 4, "thickness": 3},       # width <= 2*thickness
        {**BOX, "height": 0},
        {**BOX, "thickness": 0},
        {**BOX, "finger_size": 60},                # >= height
        {**BOX, "kerf": -0.1},                     # kerf negativo
        {**BOX, "width": "abc"},                   # non numerico
    ],
)
def test_box_preview_422_bad_params(client, body):
    """ValueError boxgen / tipo non valido -> 422 col motivo (mai 500)."""
    r = client.post("/api/laser/box", json=body)
    assert r.status_code == 422
    assert r.json()["detail"]


# --- POST /api/laser/box/job ---------------------------------------------


def test_box_job_201_ready(client):
    """201 {job_id} su macchina valida: job gia' READY, piattina SVG
    salvata, G-code generato, contratto frontend (dettaglio job + gcode)
    funzionante."""
    r = client.post(
        "/api/laser/box/job", json={**BOX, "machine_id": "mecpow_x5pro"})
    assert r.status_code == 201, r.text
    job_id = r.json()["job_id"]
    assert job_id

    job = client.get(f"/api/laser/jobs/{job_id}").json()
    assert job["id"] == job_id
    assert job["process"] == "laser"
    assert job["machine_id"] == "mecpow_x5pro"
    assert job["status"] == "ready"
    assert [o["type"] for o in job["operations"]] == ["profile"]
    # La piattina SVG e' salvata in DESIGNS_DIR e e' leggibile.
    design = Path(job["design_file"])
    assert design.exists()
    assert design.read_text(encoding="utf-8").startswith("<svg")
    assert design.name.startswith(f"box_{job_id}_")
    # G-code salvato, dialetto Grbl laser (S = potenza %, fine M2).
    gc = client.get(f"/api/laser/jobs/{job_id}/gcode").text
    assert "M3 S600" in gc and "M5" in gc and "G94" not in gc
    assert "M30" not in gc and "M2" in gc
    # La preview ha i paths di taglio (laser_on True, z=0) nel payload.
    assert job["preview"]["paths"]
    work = [p for p in job["preview"]["paths"] if p.get("laser_on") is True]
    assert work and work[0]["type"] == "profile"
    assert all(z == 0.0 for p in work for (_x, _y, z) in p["points"])
    # Il job e' nella lista laser, non in quella CNC.
    assert any(j["id"] == job_id for j in client.get("/api/laser/jobs").json())
    assert all(j["id"] != job_id for j in client.get("/api/cnc/jobs").json())


def test_box_job_makera_dialect(client):
    """Macchina Makera (modulo laser): stesso flusso, G-code col dialetto
    Makera (M321..M325, fine M30, mai M2)."""
    r = client.post(
        "/api/laser/box/job",
        json={**BOX, "machine_id": "makera_z1pro_laser"})
    assert r.status_code == 201, r.text
    gc = client.get(f"/api/laser/jobs/{r.json()['job_id']}/gcode").text
    assert "M321" in gc and "M322" in gc and "M30" in gc
    assert "M2" not in gc


def test_box_job_404_unknown_machine(client):
    """Macchina ignota -> 404 (verificata prima di generare qualsiasi cosa)."""
    r = client.post(
        "/api/laser/box/job",
        json={**BOX, "machine_id": "laser_inesistente"})
    assert r.status_code == 404
    assert "machine not found" in r.json()["detail"]


@pytest.mark.parametrize(
    "body",
    [
        {**BOX, "width": 0},
        {**BOX, "finger_size": 50},      # == height: non e' < height
        {**BOX, "kerf": -1},
    ],
)
def test_box_job_422_bad_params(client, body):
    """Misure non valide -> 422 (mai 500), come nell'anteprima."""
    r = client.post(
        "/api/laser/box/job",
        json={**BOX, "machine_id": "mecpow_x5pro", **body})
    assert r.status_code == 422
    assert r.json()["detail"]

# --- Divisori (2026-11-07): pannelli divisori interni --------------------
# (contratto esteso del dataclass boxgen.BoxParams: i dettagli della
#  geometria sono in tests/test_laser_boxgen.py)


def test_box_preview_200_dividers(client):
    """200 con dividers=2: 7 pannelli (fondo + 4 pareti + 2 divisori)
    con stroke rosso di taglio."""
    r = client.post("/api/laser/box", json={**BOX, "dividers": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["svg"].count("<path") == 7
    assert body["svg"].count('stroke="#ff0000"') == 7


def test_box_preview_200_dividers_con_lid(client):
    """200 con dividers=2 + lid=True: 8 pannelli (fondo + 4 pareti +
    2 divisori + pannello coperchio)."""
    r = client.post("/api/laser/box",
                    json={**BOX, "dividers": 2, "lid": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["svg"].count("<path") == 8
    assert body["svg"].count('stroke="#ff0000"') == 8


def test_box_job_201_dividers(client):
    """201 con dividers=2: job READY, disegno con 7 pannelli, G-code
    Grbl laser."""
    r = client.post("/api/laser/box/job",
                    json={**BOX, "dividers": 2,
                          "machine_id": "mecpow_x5pro"})
    assert r.status_code == 201, r.text
    job_id = r.json()["job_id"]
    job = client.get(f"/api/laser/jobs/{job_id}").json()
    assert job["status"] == "ready"
    design = Path(job["design_file"])
    assert design.read_text(encoding="utf-8").count("<path") == 7
    gc = client.get(f"/api/laser/jobs/{job_id}/gcode").text
    assert "M3 S600" in gc and "M2" in gc
    assert "G94" not in gc and "M30" not in gc


@pytest.mark.parametrize(
    ("dividers", "detail"),
    [
        (-1, "dividers non puo' essere negativo"),
        (40, "width insufficiente per 40 divisori"),
    ],
)
def test_box_preview_422_dividers(client, dividers, detail):
    """dividers non valido -> 422 col motivo (mai 500)."""
    r = client.post("/api/laser/box", json={**BOX, "dividers": dividers})
    assert r.status_code == 422
    assert detail in r.json()["detail"]


def test_box_preview_422_dividers_non_intero(client):
    """dividers non intero (float) -> 422 pydantic (campo intero)."""
    r = client.post("/api/laser/box", json={**BOX, "dividers": 1.5})
    assert r.status_code == 422
    assert r.json()["detail"]


def test_box_job_422_dividers_negativo(client):
    """dividers negativo -> 422 anche nel job (mai 500)."""
    r = client.post("/api/laser/box/job",
                    json={**BOX, "dividers": -1,
                          "machine_id": "mecpow_x5pro"})
    assert r.status_code == 422
    assert "dividers non puo' essere negativo" in r.json()["detail"]

# --- Divisori orizzontali + incrociati (dividers_horiz) ------------------
# (dettagli della geometria in tests/test_laser_boxgen.py)


def test_box_preview_200_dividers_horiz_incrociati(client):
    """200 con dividers=2 + dividers_horiz=2 (incrociati): 9 pannelli
    (fondo + 4 pareti + 2 verticali + 2 orizzontali con incavi a
    croce) con stroke rosso di taglio."""
    r = client.post(
        "/api/laser/box",
        json={**BOX, "dividers": 2, "dividers_horiz": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["svg"].count("<path") == 9
    assert body["svg"].count('stroke="#ff0000"') == 9


def test_box_preview_422_dividers_horiz_non_intero(client):
    """dividers_horiz non intero (stringa) -> 422 pydantic (campo intero)."""
    r = client.post("/api/laser/box", json={**BOX, "dividers_horiz": "x"})
    assert r.status_code == 422
    assert r.json()["detail"]


def test_box_preview_422_dividers_horiz_negativo(client):
    """dividers_horiz negativo -> 422 col motivo boxgen (mai 500)."""
    r = client.post("/api/laser/box", json={**BOX, "dividers_horiz": -1})
    assert r.status_code == 422
    assert "non puo' essere negativo" in r.json()["detail"]


def test_box_preview_422_dividers_horiz_spaziatura(client):
    """Incrociati con spaziatura insufficiente (c_h <= kerf) -> 422 col
    motivo (mai 500)."""
    r = client.post(
        "/api/laser/box",
        json={**BOX, "dividers": 1, "dividers_horiz": 2, "width": 200,
              "depth": 12.5, "thickness": 3})
    assert r.status_code == 422
    assert "spaziatura" in r.json()["detail"]


def test_box_job_201_dividers_horiz(client):
    """201 con dividers=2 + dividers_horiz=2: job READY, disegno con 9
    pannelli (fondo + 4 pareti + 2 verticali + 2 orizzontali con
    incavi a croce), G-code Grbl laser."""
    r = client.post(
        "/api/laser/box/job",
        json={**BOX, "dividers": 2, "dividers_horiz": 2,
              "machine_id": "mecpow_x5pro"})
    assert r.status_code == 201, r.text
    job_id = r.json()["job_id"]
    job = client.get(f"/api/laser/jobs/{job_id}").json()
    assert job["status"] == "ready"
    design = Path(job["design_file"])
    assert design.read_text(encoding="utf-8").count("<path") == 9
    gc = client.get(f"/api/laser/jobs/{job_id}/gcode").text
    assert "M3 S600" in gc and "M2" in gc
    assert "G94" not in gc and "M30" not in gc