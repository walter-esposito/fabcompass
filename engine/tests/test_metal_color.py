"""Colori sul metallo con il laser MOPA (laser/metal_color.py, 2026-12-11)."""

import base64
import io
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.services.laser import metal_color as MC


def _img() -> str:
    im = Image.new("RGBA", (300, 200), (255, 255, 255, 255))
    d = ImageDraw.Draw(im)
    d.ellipse((10, 10, 150, 150), fill=(230, 180, 30, 255))
    d.rectangle((160, 40, 290, 190), fill=(40, 60, 200, 255))
    d.rectangle((0, 170, 40, 199), fill=(0, 0, 0, 0))          # trasparente: metallo
    b = io.BytesIO()
    im.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


COLS = [{"name": "oro", "color": "#D4A017", "power": 40, "speed": 500, "freq": 200, "pulse": 200, "interval": 0.01},
        {"name": "blu", "color": "#2840B0", "power": 40, "speed": 150, "freq": 100, "pulse": 200, "interval": 0.01}]


def test_griglia():
    g = MC.check_grid({})
    cells = MC.grid_cells(g)
    assert len(cells) == 25 and cells[0]["id"] == "A1" and cells[-1]["id"] == "E5"
    assert cells[6]["speed"] == 300 and cells[6]["freq"] == 100        # B2
    g2 = MC.check_grid({"rows": "pulse", "row_values": [50, 200], "col_values": [40, 400], "speed": 800})
    assert [c["pulse"] for c in MC.grid_cells(g2)] == [50, 50, 200, 200]
    with pytest.raises(ValueError):
        MC.check_grid({"row_values": list(range(100, 900, 100)), "col_values": list(range(10, 90, 10))})
    with pytest.raises(ValueError, match="impulso"):
        MC.check_grid({"rows": "pulse", "row_values": [1, 600]})
    cv, layers = MC.grid_layers(g)
    assert len(layers) == 26 and layers[0][0] == "scritte"
    assert all(m.any() for _n, _c, _p, m in layers)


def test_immagine_a_livelli():
    data = base64.b64decode(_img())
    cv, layers, prev = MC.image_layers(data, 30.0, COLS)
    names = [n for n, *_ in layers]
    assert names == ["oro", "blu"]
    m_oro, m_blu = layers[0][3], layers[1][3]
    assert not (m_oro & m_blu).any()
    # bianco e trasparente restano metallo
    assert (m_oro | m_blu).mean() < 0.8
    assert prev.shape[:2] == m_oro.shape
    z = zipfile.ZipFile(io.BytesIO(MC.build_zip(cv, layers, prev)))
    assert {"disegno.svg", "parametri.csv", "LEGGIMI.txt", "anteprima.png"} <= set(z.namelist())
    assert z.read("disegno.svg").decode().count("<g id=") == 2
    csv = z.read("parametri.csv").decode("utf-8-sig")
    assert "00 oro;#D4A017" in csv and "01 blu;#2840B0" in csv


def test_api_solo_mopa_e_tavolozza(tmp_path, monkeypatch):
    from app import config, main
    monkeypatch.setattr(config, "LASER_COLORS_PATH", tmp_path / "laser_colors.json")
    c = TestClient(main.app)
    r = c.get("/api/laser/metalcolor/palette", params={"machine_id": "makera_z1pro_laser"})
    assert r.status_code == 422 and "20 W" in r.json()["detail"]
    r = c.put("/api/laser/metalcolor/palette", json={"machine_id": "commarker_b4_mopa", "colors": COLS})
    assert r.status_code == 200 and [x["name"] for x in r.json()["colors"]] == ["oro", "blu"]
    assert c.get("/api/laser/metalcolor/palette", params={"machine_id": "commarker_b4_mopa"}).json()["colors"][1]["freq"] == 100
    r = c.post("/api/laser/metalcolor/preview", json={"machine_id": "commarker_b4_mopa", "image_b64": _img(),
                                                       "width": 30, "colors": COLS})
    assert r.status_code == 200 and len(r.json()["layers"]) == 2
    r = c.post("/api/laser/metalcolor/grid.zip", json={"machine_id": "commarker_b4_mopa", "grid": {}})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    bad = {**COLS[0], "pulse": 900}
    assert c.put("/api/laser/metalcolor/palette", json={"machine_id": "commarker_b4_mopa", "colors": [bad]}).status_code == 422


# ---------------------------------------------------------------- teste e diodo

def test_teste_delle_macchine():
    from app import main
    x5 = main._effective_machine("mecpow_x5pro")
    hs = {h["id"]: h for h in MC.heads(x5)}
    assert hs["orig33"]["kind"] == "diodo" and hs["b40w"]["kind"] == "diodo"
    assert MC.key(x5, "b40w") == "mecpow_x5pro:b40w"
    carv = main._effective_machine("makera_carvera_laser")
    assert not MC.can_color(carv) and all("20 W" in h["why"] for h in MC.heads(carv))
    b4 = main._effective_machine("commarker_b4_mopa")
    assert MC.heads(b4)[0]["kind"] == "mopa" and MC.key(b4, None) == "commarker_b4_mopa"
    with pytest.raises(ValueError):
        MC.head_of(x5, "laser_fantasma")


def test_griglia_diodo_e_lavoro_gcode(tmp_path, monkeypatch):
    g = MC.check_grid({}, "diodo")
    cells = MC.grid_cells(g)
    assert cells[0]["power"] == 30 and cells[-1]["power"] == 100 and cells[0]["freq"] == 0
    assert cells[5]["speed"] == 4                                       # B1
    cv, layers = MC.grid_layers(g)
    prog = MC.diode_program(cv, layers)
    assert len(prog.ops) == 26
    from app import config, main
    monkeypatch.setattr(config, "LASER_COLORS_PATH", tmp_path / "laser_colors.json")
    c = TestClient(main.app)
    r = c.post("/api/laser/metalcolor/job", json={"machine_id": "mecpow_x5pro", "head": "b40w", "what": "grid",
                                                   "grid": {"row_values": [5, 10], "col_values": [60, 100]}})
    assert r.status_code == 200, r.text
    gcode = open(main._JOBS[r.json()["id"]].gcode_path, encoding="utf-8").read()
    assert "S1000" in gcode and "F600" in gcode                       # 100 % a 10 mm/s
    # la palette e' della testa: l'altra resta vuota
    c.put("/api/laser/metalcolor/palette", json={"machine_id": "mecpow_x5pro", "head": "b40w",
                                                  "colors": [{"name": "giallo", "color": "#C8A040", "power": 100,
                                                              "speed": 6, "interval": 0.08}]})
    assert c.get("/api/laser/metalcolor/palette", params={"machine_id": "mecpow_x5pro", "head": "orig33"}).json()["colors"] == []
    # prova del fuoco anche sui laser che non colorano
    r = c.post("/api/laser/metalcolor/job", json={"machine_id": "makera_z1pro_laser", "what": "fuoco", "length": 80})
    assert r.status_code == 200, r.text
    assert c.post("/api/laser/metalcolor/job", json={"machine_id": "commarker_b4_mopa", "what": "fuoco"}).status_code == 422


def test_rampa_del_fuoco():
    cv, layers = MC.focus_ramp(100, "diodo")
    assert layers[0][3].any()
    assert MC.focus_offset(50, 100, 10) == 0
    assert MC.focus_offset(100, 100, 10) == 5 and MC.focus_offset(0, 100, 10) == -5
    with pytest.raises(ValueError):
        MC.focus_ramp(10, "mopa")


def test_righe_hatch():
    m = np.zeros((20, 40), bool)
    m[5:15, 10:30] = True
    segs = MC.hatch(m, 0.05, 0.1, -1.0, 0.5)
    assert len(segs) == 5
    assert all(abs(abs(s[2] - s[0]) - 1.0) < 1e-9 for s in segs)
    assert segs[0][0] < segs[0][2] and segs[1][0] > segs[1][2]        # zig-zag


# ---------------------------------------------------------------- B4: invio diretto (simulato)

def test_b4_lente_conferme_e_invio_simulato(tmp_path, monkeypatch):
    import time as _t
    from app import config, main
    from app.services.laser.galvo import jcz as J
    from app.services.laser.galvo import session as S
    monkeypatch.setattr(config, "LASER_COLORS_PATH", tmp_path / "laser_colors.json")
    c = TestClient(main.app)
    mid = "commarker_b4_mopa"
    work = {"machine_id": mid, "what": "grid", "grid": {"row_values": [300, 800], "col_values": [100, 400]}}
    try:
        # senza collegamento niente quadrato
        assert c.post("/api/laser/metalcolor/lens/square", json={"machine_id": mid}).status_code == 409
        assert c.post(f"/api/galvo/{mid}/connect", json={"sim": True}).status_code == 200
        assert c.post("/api/laser/metalcolor/lens/square", json={"machine_id": mid}).status_code == 200
        s = S.get(mid)
        assert not s.fire and s.link.fired == []
        # lente sbagliata nel profilo: 50 mm diventano 68 -> suggerisce un'altra lente
        r = c.post("/api/laser/metalcolor/lens/check", json={"machine_id": mid, "measured": 68}).json()
        assert not r["ok"] and r["suggest"] == round(s.lens_mm * 68 / 50)
        all_ok = list(S.COLOR_CHECKS)
        r = c.post("/api/laser/metalcolor/galvo/start", json={**work, "confirmations": all_ok, "sim": True})
        assert r.status_code == 422 and "lente" in r.json()["detail"]
        assert c.post("/api/laser/metalcolor/lens/use", json={"machine_id": mid, "lens_mm": 150}).status_code == 200
        assert S.get(mid).lens_mm == 150
        assert c.post("/api/laser/metalcolor/lens/square", json={"machine_id": mid}).status_code == 200
        assert c.post("/api/laser/metalcolor/lens/check", json={"machine_id": mid, "measured": 50.4}).json()["ok"]
        c.post(f"/api/galvo/{mid}/stop")
        # contorno con la luce rossa
        r = c.post("/api/laser/metalcolor/galvo/frame", json=work)
        assert r.status_code == 200 and r.json()["bounds"][2] > 0
        c.post(f"/api/galvo/{mid}/stop")
        # mancano conferme
        r = c.post("/api/laser/metalcolor/galvo/start", json={**work, "confirmations": ["occhiali"], "sim": True})
        assert r.status_code == 422 and "coperchio" in r.json()["detail"]
        r = c.post("/api/laser/metalcolor/galvo/start", json={**work, "confirmations": all_ok, "sim": True})
        assert r.status_code == 200, r.text
        for _ in range(200):
            st = c.get(f"/api/galvo/{mid}/state").json()
            if st["job"]["phase"] != "running":
                break
            _t.sleep(0.05)
        assert st["job"]["phase"] == "done" and st["job"]["layers"] == 5
        s = S.get(mid)
        assert not s.fire and not s.board.allow_fire                 # torna solo luce rossa
        marked = s.link.marked
        assert marked
        # i parametri delle celle arrivano alla scheda: 400 kHz -> 50, 100 kHz -> 200
        qs = {p[J.L_QSWITCH] for *_xy, p in marked}
        assert {50, 200} <= qs
        assert {p[J.L_PULSE_WIDTH] for *_xy, p in marked} == {200}
        # dopo il lavoro un comando laser e' rifiutato
        with pytest.raises(J.FireBlocked):
            s.board.mark_hatch([(0, 0, 1, 0)], 40, 500, 100)
    finally:
        S.close(mid)
