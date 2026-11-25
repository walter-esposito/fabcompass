"""Test API QR 3D FDM (2026-11-06): POST /api/fdm/qr/preview (anteprima) e
POST /api/fdm/qr/job (job FDM reale dall'STL generata, stesso contratto di
POST /api/fdm/jobs: 202 + worker in background).

Offline-safe: TestClient + cartelle tmp + worker FDM fake (stesso pattern
delle test API di tests/test_fdm.py: niente OrcaSlicer reale); la macchina
FDM e' quella dei profili spediti (fdm_generic). Stile e convenzioni come
tests/test_laser_box_api.py.

Si esegue da engine/ con:  python -m pytest tests/test_fdm_qr_api.py -q
"""

import base64
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import segno
from app import main as main_mod

# Parametri del pezzo d'esempio (stessi dei test di test_fdm_qr3d.py).
QR = {"text": "https://example.com", "height": 12, "cell": 2, "quiet": 4,
      "base": 2}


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


# --- POST /api/fdm/qr/preview (anteprima) ----------------------------------


def test_qr_preview_200_shape(client):
    """200: stl_b64 decodifica in STL ASCII (parte con 'solid'),
    dimensioni positive e coerenti con la matrice segno, height_mm =
    altezza richiesta, filename presente."""
    r = client.post("/api/fdm/qr/preview", json=QR)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"stl_b64", "width_mm", "depth_mm", "height_mm",
                         "filename"}
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    # Impronta = (n + 2*quiet) * cell, n = lato matrice segno (stessa
    # formula di qr3d.build_qr_stl).
    n = len(segno.make(QR["text"]).matrix)
    span = (n + 2 * QR["quiet"]) * QR["cell"]
    assert body["width_mm"] == pytest.approx(span)
    assert body["width_mm"] > 0
    assert body["depth_mm"] == body["width_mm"]  # pezzo quadrato
    assert body["height_mm"] == QR["height"]     # altezza richiesta
    assert body["filename"].startswith("qr3d_")
    assert body["filename"].endswith(".stl")


def test_qr_preview_defaults(client):
    """Campi opzionali assenti -> default del dataclass (height 12, cell
    2, quiet 4, base 2)."""
    r = client.post("/api/fdm/qr/preview", json={"text": QR["text"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["height_mm"] == 12
    n = len(segno.make(QR["text"]).matrix)
    assert body["width_mm"] == pytest.approx((n + 2 * 4) * 2)
    assert body["depth_mm"] == body["width_mm"]


@pytest.mark.parametrize("body", [
    {**QR, "text": ""},           # testo vuoto
    {**QR, "text": "   "},        # solo spazi
    {**QR, "text": "x" * 5000},   # troppo lungo per qualsiasi QR
])
def test_qr_preview_422_bad_text(client, body):
    """ValueError di QrParams (testo vuoto/troppo lungo) -> 422 col motivo
    (mai 500)."""
    r = client.post("/api/fdm/qr/preview", json=body)
    assert r.status_code == 422
    assert r.json()["detail"]


def test_qr_preview_422_bad_dims(client):
    """Misure non valide (height <= base) -> 422 (mai 500)."""
    r = client.post("/api/fdm/qr/preview", json={**QR, "height": 1.0,
                                                 "base": 2.0})
    assert r.status_code == 422
    assert r.json()["detail"]


# --- POST /api/fdm/qr/job ---------------------------------------------------


def test_qr_job_202_draft(client):
    """202 con payload del job (stesso contratto di POST /api/fdm/jobs) su
    macchina FDM valida: job DRAFT, .stl salvata nella cartella job
    (design file) con nome univoco; il worker (fake) porta il job a
    READY."""
    r = client.post(
        "/api/fdm/qr/job", json={**QR, "machine_id": "fdm_generic"})
    assert r.status_code == 202, r.text
    body = r.json()
    job_id = body["id"]
    assert job_id
    assert body["process"] == "fdm"
    assert body["machine_id"] == "fdm_generic"
    assert body["status"] == "draft"
    assert "preview" not in body
    # La .stl e' salvata nella cartella del job (design file) col nome
    # univoco fdm_<job_id>_...stl.
    design = Path(body["design_file"])
    assert design.exists()
    assert design.suffix == ".stl"
    assert design.name.startswith(f"fdm_{job_id}_")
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


def test_qr_job_404_unknown_machine(client):
    """Macchina ignota -> 404 (verificata prima di generare qualcosa)."""
    r = client.post(
        "/api/fdm/qr/job", json={**QR, "machine_id": "fdm_inesistente"})
    assert r.status_code == 404
    assert "machine not found" in r.json()["detail"]


def test_qr_job_404_non_fdm_machine(client):
    """Macchina esistente ma non FDM (laser) -> 404, come le route FDM."""
    r = client.post(
        "/api/fdm/qr/job", json={**QR, "machine_id": "mecpow_x5pro"})
    assert r.status_code == 404
    assert r.json()["detail"]


@pytest.mark.parametrize("body", [
    {**QR, "text": ""},          # testo vuoto
    {**QR, "text": "x" * 5000},  # troppo lungo per qualsiasi QR
    {**QR, "height": 0.5},       # height <= base (base default 2.0)
])
def test_qr_job_422_bad_geometry(client, body):
    """Geometria non valida -> 422 (mai 500), come nell'anteprima."""
    r = client.post(
        "/api/fdm/qr/job", json={**body, "machine_id": "fdm_generic"})
    assert r.status_code == 422
    assert r.json()["detail"]


def test_supporto_facoltativo_per_la_targhetta(client):
    """Supporto dove infilare il QR in piedi (2026-11-25): l'anteprima lo
    restituisce a parte, il file da stampare lo contiene accanto al QR."""
    import io
    import zipfile

    import trimesh

    from app.services.fdm import qr3d

    r = client.post("/api/fdm/qr/preview", json={**QR, "stand": True})
    assert r.status_code == 200, r.text
    m = trimesh.load(io.BytesIO(base64.b64decode(r.json()["stand_stl_b64"])), file_type="stl")
    span = r.json()["width_mm"]
    assert m.bounds[1][1] < 0                      # davanti alla targhetta, non sopra
    assert m.extents[0] > span                     # piu' largo della targhetta
    thick, depth = qr3d.stand_size(qr3d.QrParams(**QR))
    assert thick == QR["base"] and 4 <= depth <= 10  # la fessura prende solo il bordo bianco
    assert "stand_stl_b64" not in client.post("/api/fdm/qr/preview", json=QR).json()

    body = main_mod.QrJobParamsIn(**QR, stand=True, machine_id="x")
    p = main_mod._qr_params(body)
    name, data = main_mod._generator_design(
        body, p, qr3d.build_qr_stl(p), qr3d.build_qr_split, "qr.stl",
        [("supporto", 0, *main_mod.bumpmesh.load_mesh(qr3d.build_stand_stl(p).encode()))])
    assert name.endswith(".3mf")
    assert b"supporto" in b"".join(zipfile.ZipFile(io.BytesIO(data)).read(n) for n in zipfile.ZipFile(io.BytesIO(data)).namelist())
