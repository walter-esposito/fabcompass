"""Foglio laser con oggetti diversi (2026-12-07): incastro di pezzi
diversi, fogli in più quando non ci stanno, API con foto/disegni in blob."""

import base64

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import main as main_mod
from app.services.laser import ideas as I
from app.services.laser import raster as R

MECPOW = main_mod.MACHINES["mecpow_x5pro"].model_dump()


def _svg():
    return base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
                            b'viewBox="0 0 60 40"><path d="M5 5 H55 V35 H5 Z M20 15 H40 V25 H20 Z" '
                            b'fill="none" stroke="#000"/></svg>').decode()


def _outer_masks(prog, w, h, cell=0.5):
    """Una maschera per ogni contorno esterno tagliato."""
    masks = []
    for op in prog.ops:
        if isinstance(op, R.VectorOp) and op.kind == "cut":
            for p in op.paths:
                if R.signed_area(p) > 0:
                    img = Image.new("1", (int(w / cell), int(h / cell)), 0)
                    ImageDraw.Draw(img).polygon([(x / cell, (h - y) / cell) for x, y in p], fill=1)
                    masks.append(np.asarray(img, bool))
    return masks


def test_pezzi_diversi_sullo_stesso_foglio_senza_sovrapporsi():
    tondo = I.build("sottobicchiere", {}, MECPOW)
    chiave = I.build("portachiavi", {}, MECPOW)
    sheets, too_big = R.nest_many([(tondo, 2), (chiave, 3)], 300, 200, 3, 2)
    assert too_big == [] and len(sheets) == 1
    prog, counts = sheets[0]
    assert counts == [2, 3]
    x0, y0, x1, y1 = prog.bounds()
    assert x0 >= 0.9 and y0 >= 0.9 and x1 <= 299.1 and y1 <= 199.1      # dentro il foglio
    masks = _outer_masks(prog, 300, 200)
    assert len(masks) == 5
    assert np.sum(masks, axis=0).max() == 1               # nessun pezzo sopra un altro
    kinds = [op.kind if isinstance(op, R.VectorOp) else "raster" for op in prog.ops]
    assert kinds[-1] == "cut" and "cut" not in kinds[:kinds.index("cut")]   # tagli in fondo


def test_quello_che_non_ci_sta_va_su_un_altro_foglio():
    tondo = I.build("sottobicchiere", {}, MECPOW)
    targa = I.build("targhetta", {}, MECPOW)
    sheets, too_big = R.nest_many([(tondo, 6), (targa, 1)], 210, 210, 3, 2)
    assert too_big == [] and len(sheets) >= 2
    assert [sum(c[0] for _p, c in sheets), sum(c[1] for _p, c in sheets)] == [6, 1]


def test_pezzo_piu_grande_del_foglio():
    targa = I.build("targhetta", {}, MECPOW)
    chiave = I.build("portachiavi", {}, MECPOW)
    sheets, too_big = R.nest_many([(targa, 1), (chiave, 1)], 60, 60, 3, 2)
    assert too_big == [0]
    assert len(sheets) == 1 and sheets[0][1] == [0, 1]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    monkeypatch.setattr(main_mod, "SHEET_DIR", tmp_path / "designs" / "foglio")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    main_mod._SHEET_CACHE.clear()
    return TestClient(main_mod.app)


def test_api_foglio(client):
    blob = client.post("/api/laser/sheet/blob", json={"data": _svg()}).json()["id"]
    assert blob.startswith("blob:")
    assert client.post("/api/laser/sheet/blob", json={"data": _svg()}).json()["id"] == blob
    body = {"machine_id": "mecpow_x5pro", "material": "compensato_3",
            "items": [{"kind": "disegno", "params": {"file": blob, "inside": "niente", "outline": "taglia"},
                       "copies": 2, "label": "Il tuo disegno"},
                      {"kind": "portachiavi", "copies": 3}]}
    r = client.post("/api/laser/sheet/preview", json=body)
    assert r.status_code == 200, r.text
    p = r.json()
    assert len(p["sheets"]) == 1 and p["sheets"][0]["pieces"] == 5
    assert p["items"][0]["size_mm"][0] == pytest.approx(50, abs=1)
    assert all(i["error"] is None for i in p["items"])
    j = client.post("/api/laser/sheet/job", json={**body, "sheet": 0})
    assert j.status_code == 201, j.text
    g = client.get(f"/api/laser/jobs/{j.json()['id']}/gcode").text
    assert "G1" in g
    assert client.post("/api/laser/sheet/job", json={**body, "sheet": 3}).status_code == 422

    # blob sparito: l'oggetto è segnato, gli altri restano
    gone = {**body, "items": [{"kind": "disegno", "params": {"file": "blob:0123456789abcdef"}},
                              {"kind": "portachiavi"}]}
    p = client.post("/api/laser/sheet/preview", json=gone).json()
    assert p["items"][0]["error"] and p["items"][1]["error"] is None
    assert p["sheets"][0]["pieces"] == 1
    assert client.post("/api/laser/sheet/job", json={**gone, "sheet": 0}).status_code == 422

    # foglio piccolo: la targa non ci sta
    small = {**body, "sheet_w": 60, "sheet_h": 60, "items": [{"kind": "targhetta"}, {"kind": "portachiavi"}]}
    p = client.post("/api/laser/sheet/preview", json=small).json()
    assert "più grande del foglio" in p["items"][0]["error"]

    # materiale che non si taglia / limiti
    assert client.post("/api/laser/sheet/preview", json={**body, "items": []}).status_code == 422
    assert client.post("/api/laser/sheet/preview",
                       json={**body, "items": [{"kind": "portachiavi", "copies": 500}]}).status_code == 422


def test_anteprima_con_pezzi_girati_in_versi_diversi():
    """Righe orizzontali e verticali nella stessa incisione: si vedono tutte
    (prima l'anteprima disegnava solo il verso del segmento più lungo)."""
    import io
    chiave = I.build("portachiavi", {"text": "ANNA"}, MECPOW).moved_to_origin()
    one = R.Program(R.finish_ops(chiave.ops))
    two = R.Program(R.finish_ops(chiave.ops + chiave.transformed(1, 120, 0).ops))

    def dark(prog):
        a = np.asarray(Image.open(io.BytesIO(R.program_png(prog, (200, 60)))).convert("L"))
        return int((a < 150).sum())
    assert dark(two) > 1.8 * dark(one)
