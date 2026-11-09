"""Test API business card 3D FDM (2026-11-06): POST /api/fdm/card/preview
(anteprima) e POST /api/fdm/card/job (job FDM reale dall'STL generata,
stesso contratto di POST /api/fdm/jobs: 202 + worker in background).

Offline-safe: TestClient + cartelle tmp + worker FDM fake (stesso pattern
delle test API di tests/test_fdm.py: niente OrcaSlicer reale); la macchina
FDM e' quella dei profili spediti (fdm_generic). Stile e convenzioni come
tests/test_fdm_qr_api.py.

Si esegue da engine/ con:  python -m pytest tests/test_fdm_card_api.py -q
"""

import base64
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod

# Parametri del pezzo d'esempio (stessi di test_fdm_card3d.py: nome/ruolo
# corti; con il QR l'area libera e' ~34.1 mm = 36.1 - margine 2 mm del
# contenuto, quindi font 5.0: name 6 char = 30 mm).
CARD = {"name": "WALTER", "role": "CEO", "qr": "https://example.com",
        "font": 5.0}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con GCODE_DIR/DESIGNS_DIR su cartelle tmp isolate +
    worker FDM fake (stesso pattern di test_fdm: niente OrcaSlicer
    reale)."""
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    gcode = tmp_path / "gcode" / "fake_fdm.gcode"

    def fake_generate(dest, machine, *args, **kwargs):
        gcode.write_text("G28\nG1 X0.0 Y0.0 Z0.2 F1000\n", encoding="utf-8")
        return {"gcode_path": str(gcode),
                "preview": {"paths": [], "layers": []}}

    monkeypatch.setattr(main_mod.fdm_pipeline, "generate", fake_generate)
    with TestClient(main_mod.app) as c:
        yield c


# --- POST /api/fdm/card/preview (anteprima) ----------------------------------


def test_card_preview_200_default(client):
    """200 con body vuoto: stl_b64 decodifica in STL ASCII, width_mm=85.6
    e depth_mm=54.0 (default del dataclass), height_mm=base (niente
    testo/QR), filename con fallback 'card'."""
    r = client.post("/api/fdm/card/preview", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"stl_b64", "width_mm", "depth_mm", "height_mm",
                         "filename"}
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["width_mm"] == 85.6
    assert body["depth_mm"] == 54.0
    assert body["height_mm"] == 2.0  # solo base: niente testo/QR
    assert body["filename"] == "card3d_card.stl"


def test_card_preview_200_with_name_and_qr(client):
    """200 con name+role+qr: STL decodifica, height_mm = base + emboss,
    filename dal nome (primi 8 char safe)."""
    r = client.post("/api/fdm/card/preview", json=CARD)
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["width_mm"] == 85.6
    assert body["depth_mm"] == 54.0
    assert body["height_mm"] == 3.0  # base 2.0 + emboss 1.0
    # "WALTER" -> primi 8 char safe = "WALTER".
    assert body["filename"] == "card3d_WALTER.stl"


@pytest.mark.parametrize("body", [
    {"name": "JOHN#DOE"},                           # char non supportato
    {"name": "WALTER", "width": -1},                 # width negativo
    {"name": "A" * 12, "qr": "https://example.com"},  # testo lungo con QR
])
def test_card_preview_422_bad_geometry(client, body):
    """ValueError di build_card_stl (char male, misura non positiva, testo
    troppo lungo per l'area con QR) -> 422 col motivo (mai 500)."""
    r = client.post("/api/fdm/card/preview", json=body)
    assert r.status_code == 422
    assert r.json()["detail"]


# --- POST /api/fdm/card/job ---------------------------------------------------


def test_card_job_202_draft(client):
    """202 con payload del job (stesso contratto di POST /api/fdm/jobs) su
    macchina FDM valida: job DRAFT, .stl salvata come design file con nome
    univoco fdm_<job_id>_card3d_*.stl; il worker (fake) porta il job a
    READY."""
    r = client.post(
        "/api/fdm/card/job", json={**CARD, "machine_id": "fdm_generic"})
    assert r.status_code == 202, r.text
    body = r.json()
    job_id = body["id"]
    assert job_id
    assert body["process"] == "fdm"
    assert body["machine_id"] == "fdm_generic"
    assert body["status"] == "draft"
    assert "preview" not in body
    # La .stl e' salvata come design file col nome univoco
    # fdm_<job_id>_card3d_...stl.
    design = Path(body["design_file"])
    assert design.exists()
    assert design.suffix == ".stl"
    assert design.name.startswith(f"fdm_{job_id}_card3d_")
    assert design.read_text(encoding="utf-8").startswith("solid")
    # Il job e' nella lista FDM, non in quelle laser/CNC.
    assert any(j["id"] == job_id for j in client.get("/api/fdm/jobs").json())
    assert all(j["id"] != job_id for j in client.get("/api/laser/jobs").json())
    assert all(j["id"] != job_id for j in client.get("/api/cnc/jobs").json())
    # Il worker in background (fake) porta il job a READY.
    detail = {}
    deadline = time.time() + 5
    while time.time() < deadline:
        detail = client.get(f"/api/fdm/jobs/{job_id}").json()
        if detail["status"] != "draft":
            break
        time.sleep(0.05)
    assert detail["status"] == "ready", detail
    assert detail["gcode_path"]


def test_card_job_404_unknown_machine(client):
    """Macchina ignota -> 404 (verificata prima di generare qualcosa)."""
    r = client.post(
        "/api/fdm/card/job", json={**CARD, "machine_id": "fdm_inesistente"})
    assert r.status_code == 404
    assert "machine not found" in r.json()["detail"]


@pytest.mark.parametrize("body", [
    {"name": "JOHN#DOE"},                           # char non supportato
    {"name": "WALTER", "width": -1},                 # width negativo
    {"name": "A" * 12, "qr": "https://example.com"},  # testo lungo con QR
])
def test_card_job_422_bad_geometry(client, body):
    """Geometria non valida -> 422 (mai 500), come nell'anteprima."""
    r = client.post(
        "/api/fdm/card/job", json={**body, "machine_id": "fdm_generic"})
    assert r.status_code == 422
    assert r.json()["detail"]


# --- char_spacing (spaziatura tra caratteri, 0..5 mm) ----------------------


def test_card_preview_200_char_spacing(client):
    """200 con char_spacing=2.0: STL decodificabile e diversa dall'anteprima
    dello stesso body senza char_spacing (default 0.0 = glifi a
    contatto)."""
    body = {"name": "ABC"}
    r0 = client.post("/api/fdm/card/preview", json=body)
    assert r0.status_code == 200, r0.text
    r = client.post("/api/fdm/card/preview",
                    json={**body, "char_spacing": 2.0})
    assert r.status_code == 200, r.text
    assert r.json()["stl_b64"] != r0.json()["stl_b64"]


def test_card_preview_422_char_spacing_negativo(client):
    """char_spacing < 0 -> 422 col motivo in detail (char_spacing)."""
    r = client.post("/api/fdm/card/preview",
                    json={"name": "A", "char_spacing": -1})
    assert r.status_code == 422
    assert "char_spacing" in r.json()["detail"]


def test_card_preview_422_char_spacing_eccessivo(client):
    """char_spacing > 5 -> 422 col motivo in detail (char_spacing)."""
    r = client.post("/api/fdm/card/preview",
                    json={"name": "A", "char_spacing": 6})
    assert r.status_code == 422
    assert "char_spacing" in r.json()["detail"]


def test_card_job_202_char_spacing(client):
    """202 con char_spacing=2.0: job DRAFT (stesso contratto)."""
    r = client.post("/api/fdm/card/job",
                    json={"name": "ABC", "char_spacing": 2.0,
                          "machine_id": "fdm_generic"})
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "draft"