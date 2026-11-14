"""Test API FDM color/mode (2026-11-06): estensione dei 3 endpoint
preview (POST /api/fdm/qr|card|coaster/preview) con i campi opzionali
mode ("rilievo"|"piano"), color, base_color, feature_color, px_per_mm:
- piano: solo la piastra/disco base (STL base dello split; height_mm =
  base per QR/biglietto, thickness per portachiavi);
- color=true: chiavi color_3mf_b64 + base_stl_b64 + features_stl_b64
  (mode rilievo: 3MF a 2 materiali base/features + le due STL ASCII
  dello split, le stesse riusate per il 3MF) oppure png_b64 (mode
  piano, PNG del raster); base_stl_b64/features_stl_b64 assenti in
  piano e con color=false.
Default (campi assenti) -> contratto precedente invariato. Le route
/job restano invariate (i campi colore/modo sono ignorati).

Offline-safe: TestClient + cartelle tmp + worker FDM fake (stesso
pattern di test_fdm_qr_api.py).

Si esegue da engine/ con:
python -m pytest tests/test_fdm_color_api.py -q
"""

import base64
import io
import os
import sys
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod

# Parametri d'esempio (stessi dei test tool FDM). COASTER: foro spostato
# in bordo (hole_y_mm=-55), col foro centrale (default 0,0) testo/QR al
# centro alzerrebbero ValueError "foro sovrapposto".
QR = {"text": "https://example.com", "height": 12, "cell": 2, "quiet": 4,
      "base": 2}
# CARD: col QR l'area libera e' 36.1 - margine contenuto 2 mm = 34.1 mm,
# quindi font 5.0 ("Walter" 6 char = 30 mm).
CARD = {"name": "Walter", "role": "CEO", "qr": "https://example.com",
        "font": 5.0}
COASTER = {"text": "WALTER", "qr": "https://example.com",
          "diameter": 120.0, "hole_y_mm": -55.0}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con GCODE_DIR/DESIGNS_DIR su cartelle tmp isolate +
    worker FDM fake (stesso pattern di test_fdm_qr_api)."""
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


def _stl_zmax(stl: str) -> float:
    """Z massimo dei vertici di un STL ASCII."""
    zmax = -1e9
    for line in stl.splitlines():
        if line.strip().startswith("vertex"):
            z = float(line.split()[3])
            if z > zmax:
                zmax = z
    return zmax


def _check_3mf(b64: str) -> None:
    """color_3mf_b64 decodifica in un 3MF valido (pacchetto OPC con i
    file minimi attesi da color_export.write_3mf)."""
    data = base64.b64decode(b64)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
    assert "[Content_Types].xml" in names
    assert "_rels/.rels" in names
    assert "3D/3dmodel.model" in names
    # UN oggetto con 2 parti (base T1, rilievi T2): con 2 oggetti separati
    # lo slicer appoggiava i rilievi sul piatto accanto alla base.
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        top = z.read("3D/3dmodel.model").decode()
        cfg = ET.fromstring(z.read("Metadata/model_settings.config"))
    assert top.count("<item ") == 1 and top.count("<component ") == 2
    objs = cfg.findall("object")
    assert len(objs) == 1
    ext = [p.find("metadata[@key='extruder']").get("value")
           for p in objs[0].findall("part")]
    assert ext == ["1", "2"]
    # i rilievi restano sopra la base (nessuna parte spostata a z=0)
    from app.services.fdm import overhangs
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "x.3mf")
        open(f, "wb").write(data)
        r = overhangs.analyze_triangles(overhangs.load_triangles(f))
    assert not r["needs_support"], r


def _check_png(b64: str) -> None:
    """png_b64 decodifica in un PNG valido (magic 8 byte)."""
    png = base64.b64decode(b64)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def _check_stl_ascii(b64: str) -> None:
    """base64 decodifica in un STL ASCII valido (prefisso "solid")."""
    stl = base64.b64decode(b64).decode("utf-8")
    assert stl.startswith("solid")


# --- QR 3D ------------------------------------------------------------------


def test_qr_preview_default_contract_unchanged(client):
    """Campi colore/modo assenti -> risposta identica al contratto
    precedente (stesse 5 chiavi, nessuna chiave colore)."""
    r = client.post("/api/fdm/qr/preview", json=QR)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"stl_b64", "width_mm", "depth_mm", "height_mm",
                         "filename"}
    assert "base_stl_b64" not in body and "features_stl_b64" not in body
    assert body["height_mm"] == QR["height"]


def test_qr_preview_piano_base_only(client):
    """mode=piano -> solo la piastra base: height_mm = base, Z max dello
    STL = base (nessun rilievo QR), impronta invariata."""
    r = client.post("/api/fdm/qr/preview", json={**QR, "mode": "piano"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["height_mm"] == QR["base"]
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid")
    assert _stl_zmax(stl) == pytest.approx(QR["base"], abs=1e-2)
    # Impronta identica al rilievo (stessa matrice QR).
    r2 = client.post("/api/fdm/qr/preview", json=QR)
    assert body["width_mm"] == r2.json()["width_mm"]


def test_qr_preview_color_rilievo_3mf(client):
    """color=true con mode rilievo -> chiavi color_3mf_b64 (3MF a 2
    materiali: base + features) + base_stl_b64/features_stl_b64 (STL
    ASCII valide), senza png_b64."""
    r = client.post("/api/fdm/qr/preview", json={**QR, "color": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "color_3mf_b64" in body
    assert "png_b64" not in body
    _check_3mf(body["color_3mf_b64"])
    assert "base_stl_b64" in body and "features_stl_b64" in body
    _check_stl_ascii(body["base_stl_b64"])
    _check_stl_ascii(body["features_stl_b64"])


def test_qr_preview_color_piano_png(client):
    """color=true con mode piano -> chiave png_b64 (PNG del raster),
    senza color_3mf_b64."""
    r = client.post("/api/fdm/qr/preview",
                    json={**QR, "mode": "piano", "color": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "png_b64" in body
    assert "color_3mf_b64" not in body
    assert "base_stl_b64" not in body and "features_stl_b64" not in body
    _check_png(body["png_b64"])


@pytest.mark.parametrize("extra", [
    {"mode": "foo"},               # mode non valida
    {"base_color": "notahex"},     # colore base non esadecimale
    {"feature_color": "#12345"},   # colore features a 5 cifre
    {"px_per_mm": 1},              # sotto il minimo 2
    {"px_per_mm": 17},             # sopra il massimo 16
    {"px_per_mm": "quattro"},      # non int
])
def test_qr_preview_422_color_fields(client, extra):
    """Campi colore/modo non validi -> 422 col motivo (mai 500)."""
    r = client.post("/api/fdm/qr/preview", json={**QR, **extra})
    assert r.status_code == 422
    assert r.json()["detail"]


def test_qr_job_route_unchanged(client):
    """POST /api/fdm/qr/job invariato: i campi colore/modo nel body sono
    ignorati e il job parte lo stesso (202, DRAFT -> READY)."""
    r = client.post("/api/fdm/qr/job", json={**QR, "machine_id":
                                             "fdm_generic", "mode": "piano",
                                             "color": True})
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    assert r.json()["status"] == "draft"
    deadline = time.time() + 5
    status = "draft"
    while time.time() < deadline:
        status = client.get(f"/api/fdm/jobs/{job_id}").json()["status"]
        if status != "draft":
            break
        time.sleep(0.05)
    assert status == "ready", status


# --- Biglietto --------------------------------------------------------------


def test_card_preview_piano_base_only(client):
    """mode=piano -> solo la piastra base: height_mm = base (default
    2.0), Z max dello STL = base, width/depth = dimensioni carta."""
    r = client.post("/api/fdm/card/preview", json={**CARD, "mode": "piano"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "base_stl_b64" not in body and "features_stl_b64" not in body
    assert body["height_mm"] == 2.0
    assert body["width_mm"] == 85.6
    assert body["depth_mm"] == 54.0
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert _stl_zmax(stl) == pytest.approx(2.0, abs=1e-2)
    # In rilievo l'altezza e' base + emboss (testo presente).
    r2 = client.post("/api/fdm/card/preview", json=CARD)
    assert r2.json()["height_mm"] == 3.0


def test_card_preview_color(client):
    """color=true: color_3mf_b64 + base_stl_b64/features_stl_b64 in
    rilievo, png_b64 in piano; chiavi STL assenti in piano."""
    r = client.post("/api/fdm/card/preview",
                    json={**CARD, "color": True, "base_color": "#ffffff",
                          "feature_color": "#000000"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "color_3mf_b64" in body and "png_b64" not in body
    _check_3mf(body["color_3mf_b64"])
    assert "base_stl_b64" in body and "features_stl_b64" in body
    _check_stl_ascii(body["base_stl_b64"])
    _check_stl_ascii(body["features_stl_b64"])
    r2 = client.post("/api/fdm/card/preview",
                     json={**CARD, "mode": "piano", "color": True,
                           "px_per_mm": 2})
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert "png_b64" in body2 and "color_3mf_b64" not in body2
    assert "base_stl_b64" not in body2 and "features_stl_b64" not in body2
    _check_png(body2["png_b64"])


# --- Portachiavi -------------------------------------------------------------


def test_coaster_preview_piano_base_only(client):
    """mode=piano -> solo il disco base: height_mm = thickness (default
    3.0), Z max dello STL = thickness, diametro invariato."""
    r = client.post("/api/fdm/coaster/preview", json={**COASTER,
                                                      "mode": "piano"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "base_stl_b64" not in body and "features_stl_b64" not in body
    assert body["height_mm"] == 3.0
    assert body["width_mm"] == 120.0
    assert body["depth_mm"] == 120.0
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert _stl_zmax(stl) == pytest.approx(3.0, abs=1e-2)
    # In rilievo l'altezza e' thickness + emboss (testo presente).
    r2 = client.post("/api/fdm/coaster/preview", json=COASTER)
    assert r2.json()["height_mm"] == 4.0


def test_coaster_preview_color(client):
    """color=true: color_3mf_b64 + base_stl_b64/features_stl_b64 in
    rilievo, png_b64 in piano; chiavi STL assenti in piano."""
    r = client.post("/api/fdm/coaster/preview", json={**COASTER,
                                                      "color": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "color_3mf_b64" in body and "png_b64" not in body
    _check_3mf(body["color_3mf_b64"])
    assert "base_stl_b64" in body and "features_stl_b64" in body
    _check_stl_ascii(body["base_stl_b64"])
    _check_stl_ascii(body["features_stl_b64"])
    r2 = client.post("/api/fdm/coaster/preview",
                     json={**COASTER, "mode": "piano", "color": True,
                           "px_per_mm": 4})
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert "png_b64" in body2 and "color_3mf_b64" not in body2
    assert "base_stl_b64" not in body2 and "features_stl_b64" not in body2
    _check_png(body2["png_b64"])