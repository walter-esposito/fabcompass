"""Test API business card 3D FDM - righe aggiuntive (lines) e icona
laterale (icon_b64) (2026-11-06): campi opzionali aggiunti ai contratti
POST /api/fdm/card/preview e POST /api/fdm/card/job (card3d): lines =
max 4 coppie {text, size_mm} (size 1.5..10, text vuoto saltato nel
layout) e icon_b64 = base64 di PNG 8-bit (byte decodificati <= 512 KB)
-> griglia bool 28x28 via card3d.decode_icon_b64.

Offline-safe: TestClient + cartelle tmp + worker FDM fake (stesso
pattern di tests/test_fdm_card_api.py: niente OrcaSlicer reale); la
macchina FDM e' quella dei profili spediti (fdm_generic).

Si esegue da engine/ con:  python -m pytest tests/test_fdm_card_lines_api.py -q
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
from app.services.fdm import card3d, color_export

# Pezzo d'esempio con testo (stessi parametri di test_fdm_card_api.py):
# con il QR l'area libera e' ~36 mm, font 6 -> "WALTER" sta (36 mm).
CARD = {"name": "WALTER", "role": "CEO", "qr": "https://example.com"}

# 3 righe aggiuntive, la seconda vuota (deve essere saltata nel layout).
LINES = [
    {"text": "MI", "size_mm": 4.0},
    {"text": "", "size_mm": 3.0},
    {"text": "IT", "size_mm": 2.5},
]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con GCODE_DIR/DESIGNS_DIR su cartelle tmp isolate +
    worker FDM fake (stesso pattern di test_fdm_card_api.py)."""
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


def _tiny_icon_b64() -> str:
    """PNG 8x8 semi bianco/nero (color_export.write_png) in base64:
    decodifica in griglia 28x28 con 392 celle ON (14 colonne x 28 righe;
    l'assesto medio d'area e' netto sul confine 4/4, nessuna cella ambigua)."""
    px = [[(255, 255, 255) if c < 4 else (0, 0, 0)
          for c in range(8)] for r in range(8)]
    b64 = base64.b64encode(color_export.write_png(px, 8, 8)).decode("ascii")
    grid, n = card3d.decode_icon_b64(b64)
    assert n == 28 and len(grid) == 28
    assert sum(1 for row in grid for v in row if v) == 392
    return b64


# --- POST /api/fdm/card/preview: default invariato ---------------------------


def test_card_preview_default_unchanged(client):
    """200 con body vuoto: STL byte-identica a build_card_stl coi
    parametri default (nuovi campi assenti -> default non modificati) e
    stesse dimensioni/contratto del test originale."""
    r = client.post("/api/fdm/card/preview", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    expected = card3d.build_card_stl(card3d.CardParams())
    assert base64.b64decode(body["stl_b64"]).decode("utf-8") == expected
    assert body["width_mm"] == 85.6
    assert body["depth_mm"] == 54.0
    assert body["height_mm"] == 2.0
    assert body["filename"] == "card3d_card.stl"


# --- POST /api/fdm/card/preview: lines e icona --------------------------------


def test_card_preview_lines_200(client):
    """200 con 3 righe (una vuota): STL valida, dimensioni invariate,
    height_mm = base + emboss; le righe non vuote aggiungono facet
    (quelle della riga vuota sono saltate)."""
    r = client.post(
        "/api/fdm/card/preview", json={**CARD, "lines": LINES})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["width_mm"] == 85.6
    assert body["depth_mm"] == 54.0
    assert body["height_mm"] == 3.0  # base 2.0 + emboss 1.0
    # Pi? facet della stessa card senza righe (celle delle 2 righe
    # non vuote).
    plain = card3d.build_card_stl(
        card3d.CardParams(name=CARD["name"], role=CARD["role"],
                          qr=CARD["qr"]))
    assert stl.count("facet normal") > plain.count("facet normal")


def test_card_preview_lines_only_height(client):
    """200 con solo righe (niente nome/ruolo/QR): height_mm = base +
    emboss (le righe non vuote sono rilievo)."""
    r = client.post("/api/fdm/card/preview",
                    json={"lines": [{"text": "MI", "size_mm": 4.0}]})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["height_mm"] == 3.0
    assert stl.count("facet normal") > 12  # celle riga oltre la piastra


def test_card_preview_icon_200(client):
    """200 con icon_b64 (PNG 8x8 valido): STL valida, dimensioni
    invariate, height_mm = base + emboss, pi? facet della card senza
    icona (392 celle ON)."""
    r = client.post("/api/fdm/card/preview",
                    json={"name": "MI", "icon_b64": _tiny_icon_b64()})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["width_mm"] == 85.6
    assert body["depth_mm"] == 54.0
    assert body["height_mm"] == 3.0
    plain = card3d.build_card_stl(card3d.CardParams(name="MI"))
    assert stl.count("facet normal") > plain.count("facet normal")


def test_card_preview_icon_only_height(client):
    """200 con solo icona (niente testo/QR/line): STL valida, height_mm
    = base + emboss (l'icona e' rilievo)."""
    r = client.post("/api/fdm/card/preview",
                    json={"icon_b64": _tiny_icon_b64()})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("utf-8")
    assert stl.startswith("solid") and "endsolid" in stl
    assert body["height_mm"] == 3.0
    assert stl.count("facet normal") > 12  # celle icona oltre la piastra


# --- POST /api/fdm/card/job: lines + icona -----------------------------------


def test_card_job_lines_icon_202_ready(client):
    """202 con lines + icona (stesso contratto di
    test_fdm_card_api.test_card_job_202_draft): job DRAFT, .stl con nome
    univoco (stesso build path, ora con righe/icona), worker (fake)
    porta il job a READY."""
    r = client.post("/api/fdm/card/job", json={
        "name": "MI", "lines": LINES, "icon_b64": _tiny_icon_b64(),
        "machine_id": "fdm_generic",
    })
    assert r.status_code == 202, r.text
    body = r.json()
    job_id = body["id"]
    assert job_id
    assert body["process"] == "fdm"
    assert body["status"] == "draft"
    assert "preview" not in body
    design = Path(body["design_file"])
    assert design.exists()
    assert design.name.startswith(f"fdm_{job_id}_card3d_")
    stl = design.read_text(encoding="utf-8")
    assert stl.startswith("solid")
    # L'STL salvata ha righe e icona: pi? facet della stessa card senza
    # campi nuovi.
    plain = card3d.build_card_stl(card3d.CardParams(name="MI"))
    assert stl.count("facet normal") > plain.count("facet normal")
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


# --- 422: lines e icona non valide (mai 500) ----------------------------------


@pytest.mark.parametrize("body", [
    {"lines": [{"text": "A", "size_mm": 2.0}] * 5},    # 5 righe (> max 4)
    {"lines": [{"text": "A", "size_mm": 0.5}]},        # size_mm < 1.5
    {"lines": [{"text": "A", "size_mm": 12.0}]},       # size_mm > 10
    {"icon_b64": "!!notbase64"},                       # base64 non valido
    {"icon_b64": base64.b64encode(b"non sono un PNG")
     .decode("ascii")},                                # payload non-PNG
    {"icon_b64": base64.b64encode(
            b"\x89PNG\r\n\x1a\n" + b"\x00" * (600 * 1024))
     .decode("ascii")},                                # byte > 512 KB
])
def test_card_preview_422_lines_icon(client, body):
    """lines oltre il max/size_mm fuori 1.5..10, icona con base64 non
    valida, payload non-PNG o immagine > 512 KB -> 422 col motivo
    (mai 500)."""
    r = client.post("/api/fdm/card/preview", json=body)
    assert r.status_code == 422
    assert r.json()["detail"]


def test_card_job_422_bad_lines(client):
    """lines non valide nel job -> 422 (mai 500), come nell'anteprima."""
    r = client.post("/api/fdm/card/job", json={
        "machine_id": "fdm_generic",
        "lines": [{"text": "A", "size_mm": 0.5}],
    })
    assert r.status_code == 422
    assert r.json()["detail"]
