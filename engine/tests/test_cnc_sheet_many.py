"""Pannello CNC con oggetti diversi (2026-12-07): pezzi spostati e girati,
un passo per fresa con tutti i pezzi, spessore del pannello, API."""

import re

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.cnc import sheet as SH
from app.services.cnc.postprocessor import Move

CARVERA = main_mod.MACHINES["makera_carvera"].model_dump()


def _xy(gcode):
    pts = []
    for ln in gcode.splitlines():
        mx, my = re.search(r"X(-?[\d.]+)", ln), re.search(r"Y(-?[\d.]+)", ln)
        if mx and my:
            pts.append((float(mx.group(1)), float(my.group(1))))
    return pts


def _min_z(gcode):
    return min(float(z) for z in re.findall(r"Z(-?[\d.]+)", gcode))


def test_mosse_girate_e_spostate():
    mv = [Move(g="G0", z=5), Move(g="G0", x=0, y=0), Move(g="G1", x=10), Move(g="G1", y=4), Move(g="G1", x=0)]
    out = SH.place_moves(mv, True, 100, 50, 4)          # grezzo 10 x 4 -> 4 x 10
    pts = [(m.x, m.y) for m in out if m.x is not None]
    assert pts == [(104, 50), (104, 60), (100, 60), (100, 50)]
    assert out[0].z == 5 and out[0].x is None


def test_pezzi_diversi_un_passo_per_fresa():
    chiave = SH.build_piece("portachiavi", {}, CARVERA, "legno_duro", 3.175, 60, 2, 6)
    tondo = SH.build_piece("sottobicchiere", {}, CARVERA, "legno_duro", 3.175, 60, 2, 6)
    out = SH.build_sheets([(chiave, 3), (tondo, 2)], (300, 200), CARVERA)
    assert out["too_big"] == [] and out["left"] == 0 and len(out["sheets"]) == 1
    sh = out["sheets"][0]
    assert sh["counts"] == {0: 3, 1: 2} and sh["pieces"] == 5
    assert [s["tool"] for s in sh["steps"]] == ["v", "flat"]
    for s in sh["steps"]:
        assert len(re.findall(r"^M3 ", s["gcode"], re.M)) == 1      # mandrino acceso una volta
        pts = _xy(s["gcode"])
        assert min(p[0] for p in pts) >= 0 and max(p[0] for p in pts) <= 300
        assert min(p[1] for p in pts) >= 0 and max(p[1] for p in pts) <= 200
    # spessore del pannello: il ritaglio arriva in fondo ai 6 mm
    assert _min_z(sh["steps"][1]["gcode"]) == pytest.approx(-6.3, abs=0.05)


def test_spessore_del_pannello_vale_per_tutti():
    tondo = SH.build_piece("sottobicchiere", {"thickness": 12}, CARVERA, "legno_duro", 3.175, 60, 2, 9)
    flat = tondo["pieces"][0]["steps"]["flat"]
    assert _min_z(SH.Move and "\n".join(
        f"Z{m.z}" for m in flat["moves"] if m.z is not None)) == pytest.approx(-9.3, abs=0.05)


def test_quello_che_non_ci_sta_va_su_un_altro_pannello():
    tondo = SH.build_piece("sottobicchiere", {}, CARVERA, "legno_duro", 3.175, 60, 2, 6)
    out = SH.build_sheets([(tondo, 5)], (220, 120), CARVERA)
    assert len(out["sheets"]) >= 2
    assert sum(s["pieces"] for s in out["sheets"]) == 5
    out = SH.build_sheets([(tondo, 1)], (60, 60), CARVERA)
    assert out["too_big"] == [0] and out["sheets"] == []


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    main_mod._CNC_SHEET_CACHE.clear()
    return TestClient(main_mod.app)


def test_api_pannello(client):
    body = {"machine_id": "makera_carvera", "thickness": 6, "board_w": 300, "board_h": 200,
            "items": [{"kind": "portachiavi", "params": {"text": "Anna"}, "copies": 2},
                      {"kind": "sottobicchiere", "copies": 1}]}
    r = client.post("/api/cnc/sheet/preview", json=body)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["sheets"] == 1 and len(p["pngs"]) == 1 and p["board"] == [300, 200]
    assert [s["tool"] for s in p["steps"]] == ["v", "flat"]
    assert p["sheet_items"][0] == [{"index": 0, "count": 2}, {"index": 1, "count": 1}]
    j = client.post("/api/cnc/sheet/job", json=body)
    assert j.status_code == 201, j.text
    ids = [s["job_id"] for s in j.json()["steps"]]
    assert len(ids) == 2
    g = client.get(f"/api/cnc/jobs/{ids[1]}/gcode").text
    assert "G1" in g

    small = {**body, "board_w": 60, "board_h": 60}
    p = client.post("/api/cnc/sheet/preview", json=small).json()
    assert "più grande del pannello" in p["items"][1]["error"]
    assert client.post("/api/cnc/sheet/job", json=small).status_code == 422

    assert client.post("/api/cnc/sheet/preview", json={**body, "board_w": 5000}).status_code == 422
    assert client.post("/api/cnc/sheet/preview", json={**body, "machine_id": "mecpow_x5pro"}).status_code == 404
