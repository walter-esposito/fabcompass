"""Foto incisa sui galvo a fibra (B4) e Monport UV con scheda BSL (2026-12-16)."""

import base64
import io
import time

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.services.laser import galvo_photo as GP
from app.services.laser.galvo import session as S


def _photo(w=120, h=90) -> bytes:
    x = np.linspace(0, 255, w, dtype=np.float32)[None, :].repeat(h, 0)
    im = Image.fromarray(x.astype(np.uint8), "L").convert("RGB")
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _work(**kw):
    return {"machine_id": "commarker_b4_mopa", "what": "photo", "image_b64": base64.b64encode(_photo()).decode(),
            "width": 30, "material": "inox", **kw}


def test_sfumatura_diventa_puntini():
    cv, layers, rgb, _n = GP.photo_layers(_photo(), 30, "inox", "mopa")
    m = layers[0][3]
    # da sinistra (nero, si incide tutto) a destra (bianco, niente)
    w = m.shape[1]
    assert m[:, : w // 10].mean() > 0.85 and m[:, -w // 10:].mean() < 0.15
    assert abs(cv.w - 30) < 0.1 and abs(cv.h - 22.5) < 0.1
    assert rgb.shape[:2] == m.shape
    p = layers[0][2]
    assert p["pulse"] > 0 and p["interval"] == GP.DETAILS["normale"]


def test_materiale_chiaro_incide_le_parti_chiare():
    _cv, layers, _rgb, notes = GP.photo_layers(_photo(), 30, "anodizzato", "fiber")
    m = layers[0][3]
    w = m.shape[1]
    assert m[:, -w // 10:].mean() > 0.85 and m[:, : w // 10].mean() < 0.15
    assert layers[0][2]["pulse"] == 0          # fibra normale: niente durata dell'impulso
    assert notes


def test_info_e_anteprima():
    c = TestClient(main.app)
    info = c.get("/api/laser/galvophoto/info").json()
    ms = {m["id"]: m for m in info["machines"]}
    assert ms["commarker_b4_mopa"]["direct"] and ms["commarker_b4_mopa"]["why"] is None
    mon = ms["monport_uv_pro_6w"]
    assert not mon["direct"] and mon["why"]
    assert {x["id"] for x in info["materials"]["mopa"]} >= {"inox", "anodizzato", "ardesia"}
    r = c.post("/api/laser/galvophoto/preview", json=_work())
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["preview_png"] and j["size"] == [30.0, 22.5] and j["seconds"] > 0
    bad = c.post("/api/laser/galvophoto/preview", json=_work(machine_id="monport_uv_pro_6w"))
    assert bad.status_code == 422


def test_invio_al_b4_simulato(tmp_path, monkeypatch):
    from app import config
    from app.services.laser import metal_color as MC

    monkeypatch.setattr(config, "LASER_COLORS_PATH", tmp_path / "laser_colors.json")
    c = TestClient(main.app)
    m = main._effective_machine("commarker_b4_mopa")
    try:
        # senza lente verificata e conferme: rifiutato
        r = c.post("/api/laser/metalcolor/galvo/start", json={**_work(), "confirmations": [], "sim": True})
        assert r.status_code == 422
        MC.set_lens("commarker_b4_mopa", 110.0, "2026-12-16")
        r = c.post("/api/laser/metalcolor/galvo/start",
                   json={**_work(), "confirmations": list(S.COLOR_CHECKS), "sim": True})
        assert r.status_code == 200, r.text
        for _ in range(200):
            st = S.state(m)
            if st["job"]["phase"] != "running":
                break
            time.sleep(0.05)
        assert st["job"]["phase"] == "done", st["job"]
        assert st["sim_state"]["marked"] > 100
    finally:
        S.close("commarker_b4_mopa")


def test_monport_bsl_niente_gcode():
    m = main._effective_machine("monport_uv_pro_6w")
    assert m["laser"]["wavelength_nm"] == 355 and m["bed"]["x"] == 150
    assert S.is_any_galvo(m) and not S.is_galvo(m)
    c = TestClient(main.app)
    r = c.post("/api/laser/metalcolor/job", json={"machine_id": "monport_uv_pro_6w", "what": "fuoco"})
    assert r.status_code == 422
