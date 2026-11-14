"""Test API coaster 3D FDM (2026-11-06): POST /api/fdm/coaster/preview
(anteprima) e POST /api/fdm/coaster/job (job FDM reale dall'STL generata,
stesso contratto di POST /api/fdm/jobs: 202 + worker in background).

Offline-safe: TestClient + cartelle tmp + worker FDM fake (stesso pattern
delle test API di tests/test_fdm.py: niente OrcaSlicer reale); la macchina
FDM e' quella dei profili spediti (fdm_generic). Stile e convenzioni come
tests/test_fdm_card_api.py.

Si esegue da engine/ con:  python -m pytest tests/test_fdm_coaster_api.py -q
"""

import base64
import os
import struct
import sys
import time
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod

# Pezzo d'esempio col QR: diametro 120 (area libera di raggio 58 mm, come i
# test di test_fdm_coaster3d.py: a 50 mm il QR da solo non sta). Il foro e'
# spostato in bordo (hole_y_mm=-55): col foro centrale (default 0,0) il
# contenuto al centro alzerebbe ValueError "foro sovrapposto".
COASTER = {"text": "WALTER", "qr": "https://example.com", "diameter": 120.0,
           "hole_y_mm": -55.0}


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


# --- POST /api/fdm/coaster/preview (anteprima) --------------------------------


def test_coaster_preview_200_default(client):
    """200 con body vuoto: stl_b64 decodifica in STL ASCII,
    width_mm=depth_mm=50.0 (default del dataclass), height_mm=thickness
    (niente testo/QR), filename con fallback 'coaster'."""
    r = client.post("/api/fdm/coaster/preview", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"stl_b64", "width_mm", "depth_mm", "height_mm",
                         "filename"}
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["width_mm"] == 50.0
    assert body["depth_mm"] == 50.0
    assert body["height_mm"] == 3.0  # solo base: niente testo/QR
    assert body["filename"] == "coaster3d_coaster.stl"


def test_coaster_preview_200_with_text(client):
    """200 con testo: STL decodifica, height_mm = thickness + emboss,
    filename dal testo (primi 8 char safe)."""
    # Col foro centrale (default 0,0) il testo al centro alzerebbe
    # ValueError "foro sovrapposto": lo sposto in bordo con hole_y_mm.
    r = client.post("/api/fdm/coaster/preview",
                    json={"text": "WALTER", "hole_y_mm": -20.0})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["width_mm"] == 50.0
    assert body["depth_mm"] == 50.0
    assert body["height_mm"] == 4.0  # thickness 3.0 + emboss 1.0
    assert body["filename"] == "coaster3d_WALTER.stl"


def test_coaster_preview_200_with_qr(client):
    """200 con QR su diametro 120 (foro spostato in bordo con
    hole_y_mm, altrimenti il foro centrale lo toccherebbe):
    width_mm=depth_mm=diameter, height_mm = thickness + emboss, filename
    con fallback 'coaster' (il QR non entra nel nome)."""
    r = client.post("/api/fdm/coaster/preview",
                    json={"qr": "https://example.com", "diameter": 120.0,
                          "hole_y_mm": -55.0})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["width_mm"] == 120.0
    assert body["depth_mm"] == 120.0
    assert body["height_mm"] == 4.0
    assert body["filename"] == "coaster3d_coaster.stl"


def test_coaster_preview_200_hole_spostato(client):
    """200 col foro spostato in bordo (diameter 80, hole_y_mm=-35:
    margine 2 mm > minimo 1.5 mm, niente contenuto): STL valida,
    dimensioni dal diametro, height_mm = thickness (niente testo/QR)."""
    r = client.post("/api/fdm/coaster/preview",
                    json={"diameter": 80.0, "hole_y_mm": -35.0})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["width_mm"] == 80.0
    assert body["depth_mm"] == 80.0
    assert body["height_mm"] == 3.0


@pytest.mark.parametrize("body", [
    {"text": "WALTER#"},   # char non supportato
    {"diameter": -5.0},    # diametro negativo
    {"hole": 25.0},        # hole = diameter/2 (troppo grande)
    {"hole": 30.0},        # hole > diameter/2
])
def test_coaster_preview_422_bad_geometry(client, body):
    """ValueError di build_coaster_stl (char male, diametro negativo, hole
    >= diameter/2) -> 422 col motivo (mai 500)."""
    r = client.post("/api/fdm/coaster/preview", json=body)
    assert r.status_code == 422
    assert r.json()["detail"]


def test_coaster_preview_422_foro_sovrapposto_qr(client):
    """422 col motivo col foro centrale (default 0,0) + QR: il
    contenuto al centro va spostato col foro (mai 500)."""
    r = client.post("/api/fdm/coaster/preview",
                    json={"qr": "https://example.com", "diameter": 120.0})
    assert r.status_code == 422
    assert "foro per l'anello finisce sopra le scritte" in r.json()["detail"]


def test_coaster_preview_422_foro_vicino_bordo(client):
    """422 col motivo col foro spostato a 100 mm: oltre il margine
    minimo di 1.5 mm dal bordo del disco (diametro default 50)."""
    r = client.post("/api/fdm/coaster/preview", json={"hole_x_mm": 100.0})
    assert r.status_code == 422
    assert "troppo vicino al bordo" in r.json()["detail"]


# --- POST /api/fdm/coaster/job --------------------------------------------------


def test_coaster_job_202_draft(client):
    """202 con payload del job (stesso contratto di POST /api/fdm/jobs) su
    macchina FDM valida: job DRAFT, .stl salvata come design file con nome
    univoco fdm_<job_id>_coaster3d_*.stl; il worker (fake) porta il job a
    READY."""
    r = client.post("/api/fdm/coaster/job",
                    json={**COASTER, "machine_id": "fdm_generic"})
    assert r.status_code == 202, r.text
    body = r.json()
    job_id = body["id"]
    assert job_id
    assert body["process"] == "fdm"
    assert body["machine_id"] == "fdm_generic"
    assert body["status"] == "draft"
    assert "preview" not in body
    # La .stl e' salvata come design file col nome univoco
    # fdm_<job_id>_coaster3d_...stl.
    design = Path(body["design_file"])
    assert design.exists()
    assert design.suffix == ".stl"
    assert design.name.startswith(f"fdm_{job_id}_coaster3d_")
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


def test_coaster_job_404_unknown_machine(client):
    """Macchina ignota -> 404 (verificata prima di generare qualcosa)."""
    r = client.post("/api/fdm/coaster/job",
                    json={**COASTER, "machine_id": "fdm_inesistente"})
    assert r.status_code == 404
    assert "machine not found" in r.json()["detail"]


@pytest.mark.parametrize("body", [
    {"text": "WALTER#"},   # char non supportato
    {"diameter": -5.0},    # diametro negativo
    {"hole": 25.0},        # hole = diameter/2 (troppo grande)
    {"text": "WALTER"},    # foro centrale (default) + testo sovrapposto
])
def test_coaster_job_422_bad_geometry(client, body):
    """Geometria non valida -> 422 (mai 500), come nell'anteprima."""
    r = client.post("/api/fdm/coaster/job",
                    json={**body, "machine_id": "fdm_generic"})
    assert r.status_code == 422
    assert r.json()["detail"]

# --- Nuovi campi coaster (2026-11-07): shape/side/text_pos/logo/icona ---
# (contratto esteso del dataclass coaster3d.CoasterParams: qui si copre
#  l'API, i dettagli della geometria sono in tests/test_fdm_coaster3d.py)


def _logo_px():
    """Griglia 28x28 8-bit (riga 0 = alto): quadranti TL/BR bianchi
    (255), TR/BL neri (0) (stesso pattern di test_fdm_coaster3d.py)."""
    return [[255 if (r < 14) == (c < 14) else 0
             for c in range(28)] for r in range(28)]


def _png_b64(px):
    """PNG 8-bit grayscale 28x28 in base64, solo stdlib (struct+zlib):
    IHDR colortype 0 (grayscale), bit depth 8, filtro 0 per riga, IDAT
    compresso con zlib (livello 9), CRC32 per chunk."""
    w = h = len(px)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(row) for row in px)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    return base64.b64encode(png).decode("ascii")


_LOGO_B64 = _png_b64(_logo_px())


def test_coaster_preview_200_quadrato_icona_logo(client):
    """200 con shape="quadrato" + icona + logo: STL valida,
    width_mm=depth_mm=diameter (100.0), height_mm = thickness + emboss
    (testo presente)."""
    r = client.post("/api/fdm/coaster/preview", json={
        "shape": "quadrato", "side": 100.0, "diameter": 100.0,
        "icona": "stella", "logo_b64": _LOGO_B64, "text": "WALTER",
        "hole": 0.0})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["width_mm"] == 100.0 and body["depth_mm"] == 100.0
    assert body["height_mm"] == 4.0  # thickness 3.0 + emboss 1.0


def test_coaster_preview_200_text_pos_sotto(client):
    """200 con text_pos="sotto": STL valida (testo sul lato inferiore)."""
    r = client.post("/api/fdm/coaster/preview",
                    json={**COASTER, "text_pos": "sotto"})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"shape": "ovale"}, "shape deve essere 'tondo' o 'quadrato'"),
        ({"text_pos": "diagonale"},
         "text_pos deve essere 'lato', 'sopra' o 'sotto'"),
        ({"icona": "cuore"}, "icona non valida"),
        ({"logo_size": -5.0}, "logo_size deve essere > 0"),
        ({"logo_b64": "!!!!"}, "base64 non valido"),
    ],
)
def test_coaster_preview_422_new_fields(client, body, detail):
    """Nuovi campi non validi -> 422 col motivo (mai 500)."""
    r = client.post("/api/fdm/coaster/preview", json={**COASTER, **body})
    assert r.status_code == 422
    assert detail in r.json()["detail"]


def test_coaster_job_202_new_fields(client):
    """202 con i nuovi campi (shape quadrato + icona + logo): job DRAFT
    -> READY, .stl salvata col nome univoco
    fdm_<job_id>_coaster3d_*.stl."""
    r = client.post("/api/fdm/coaster/job", json={
        "shape": "quadrato", "side": 100.0, "diameter": 100.0,
        "icona": "stella", "logo_b64": _LOGO_B64, "text": "WALTER",
        "hole": 0.0, "machine_id": "fdm_generic"})
    assert r.status_code == 202, r.text
    body = r.json()
    job_id = body["id"]
    design = Path(body["design_file"])
    assert design.name.startswith(f"fdm_{job_id}_coaster3d_")
    assert design.read_text(encoding="utf-8").startswith("solid")
    # Il worker in background (fake) porta il job a READY.
    detail = {}
    deadline = time.time() + 5
    while time.time() < deadline:
        detail = client.get(f"/api/fdm/jobs/{job_id}").json()
        if detail["status"] != "draft":
            break
        time.sleep(0.05)
    assert detail["status"] == "ready", detail


@pytest.mark.parametrize(
    "body",
    [
        {**COASTER, "shape": "ovale", "machine_id": "fdm_generic"},
        {**COASTER, "icona": "cuore", "machine_id": "fdm_generic"},
        {**COASTER, "logo_size": -5.0, "machine_id": "fdm_generic"},
    ],
)
def test_coaster_job_422_new_fields(client, body):
    """Nuovi campi non validi -> 422 (mai 500), come nell'anteprima."""
    r = client.post("/api/fdm/coaster/job", json=body)
    assert r.status_code == 422
    assert r.json()["detail"]


# --- Principianti (2026-11-14): foro automatico, job a colori, suggerimenti ---


def test_coaster_hole_auto_evita_il_testo(client):
    """Foro centrale di default + testo = errore; con hole_auto il foro va
    da solo vicino al bordo e l'anteprima riesce."""
    body = {"text": "LUCA", "diameter": 50}
    assert client.post("/api/fdm/coaster/preview", json=body).status_code == 422
    r = client.post("/api/fdm/coaster/preview", json={**body, "hole_auto": True})
    assert r.status_code == 200, r.text


def test_coaster_foro_sovrapposto_suggerisce_la_posizione(client):
    r = client.post("/api/fdm/coaster/preview", json={"text": "LUCA", "diameter": 50})
    d = r.json()["detail"]
    assert "Foro Y" in d and "foro_x" not in d


def test_coaster_testo_troppo_lungo_suggerisce_misure(client):
    r = client.post("/api/fdm/coaster/preview",
                    json={"text": "YOUTUBE", "qr": "https://youtube.com",
                          "diameter": 50, "hole": 0})
    assert r.status_code == 422
    assert "diametro" in r.json()["detail"]


def test_card_testo_troppo_lungo_suggerisce_carattere(client):
    r = client.post("/api/fdm/card/preview",
                    json={"name": "MARIO ROSSI", "role": "MAKER",
                          "qr": "https://example.com/mario"})
    assert r.status_code == 422
    assert "carattere" in r.json()["detail"]


def test_coaster_job_a_colori_affetta_il_3mf(client):
    """color=true sul job: si affetta il 3MF (base + rilievi come parti
    di un oggetto), non l'STL a un colore."""
    r = client.post("/api/fdm/coaster/job",
                    json={"text": "LUCA", "diameter": 50, "hole_auto": True,
                          "color": True, "base_color": "#ffffff",
                          "feature_color": "#ff0000",
                          "machine_id": "fdm_generic"})
    assert r.status_code == 202, r.text
    name = r.json()["name"]
    assert name.endswith(".3mf")
    import zipfile
    with zipfile.ZipFile(main_mod.DESIGNS_DIR / name) as z:
        assert "3D/Objects/object_1.model" in z.namelist()


def test_coaster_job_senza_colore_resta_stl(client):
    r = client.post("/api/fdm/coaster/job",
                    json={"text": "LUCA", "diameter": 50, "hole_auto": True,
                          "machine_id": "fdm_generic"})
    assert r.status_code == 202 and r.json()["name"].endswith(".stl")
