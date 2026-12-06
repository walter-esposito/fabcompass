"""Cristallo K9 da foto e laser galvo JCZ diretto (2026-12-06), senza macchina."""

import json
import struct
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.services.laser import crystal as C
from app.services.laser.galvo import jcz as J
from app.services.laser.galvo import session as S
from app.services.laser.galvo.sim import SimBoard

PROFILES = Path(__file__).resolve().parents[1] / "profiles/machines"


def _profile(pid):
    return json.loads((PROFILES / f"{pid}.json").read_text(encoding="utf-8"))


def _photo():
    im = Image.new("RGB", (300, 400), "black")
    d = ImageDraw.Draw(im)
    d.ellipse((60, 80, 240, 340), fill=(235, 225, 210))
    d.ellipse((110, 170, 140, 200), fill=(15, 15, 15))
    return im


# ------------------------------------------------------------- cristallo

def test_foto_piatta_dentro_i_margini():
    j = C.build(_photo(), (50, 80, 50), mode="2d", layers=2, layer_gap=0.3, subject=False)
    p = j.points
    assert j.count > 10000
    # dentro la faccia con 3 mm di margine
    assert np.abs(p[:, 0]).max() <= 25 - 3 and np.abs(p[:, 1]).max() <= 40 - 3
    assert p[:, 2].min() >= 3 and p[:, 2].max() <= 47
    assert len(j.layers()) == 2
    # nessun puntino nel nero (bordo della foto)
    assert np.abs(p[:, 0]).max() < 20


def test_puntini_mai_troppo_vicini():
    with pytest.raises(ValueError, match="troppo vicini"):
        C.build(_photo(), mode="2d", pitch=0.05, subject=False)
    j = C.build(_photo(), mode="2d", pitch=0.1, layers=1, subject=False)
    xy = np.floor(j.points[:, :2] / 0.1 + 1e-6).astype(int)   # centri delle celle
    assert len(np.unique(xy, axis=0)) == j.count        # un puntino per cella


def test_strati_dal_piu_profondo():
    j = C.build(_photo(), (50, 80, 50), mode="2d", layers=3, layer_gap=0.4, subject=False)
    depths = [d for d, _ in j.layers()]
    assert depths == sorted(depths, reverse=True) and len(depths) == 3


def test_3d_segue_la_profondita(monkeypatch):
    from app.services import depth as D

    def fake(img, w, h, **kw):          # meta' sinistra vicina, destra lontana
        a = np.zeros((h, w), np.float32)
        a[:, : w // 2] = 1.0
        a[:, w // 2:] = 0.3
        return a, "profondita", []
    monkeypatch.setattr(D, "heights", fake)
    j = C.build(Image.new("RGB", (200, 200), "white"), (60, 60, 60), mode="3d", relief=10, subject=False)
    left = j.points[j.points[:, 0] < -2][:, 2].mean()
    right = j.points[j.points[:, 0] > 2][:, 2].mean()
    assert left < right                      # piu' vicino a chi guarda = meno profondo
    assert j.points[:, 2].max() - j.points[:, 2].min() <= 10 + 0.11


def test_rifrazione_k9():
    assert C.focus_mm(15.17) == pytest.approx(10.0, abs=0.01)


def test_ply_e_anteprime():
    j = C.build(_photo(), mode="2d", subject=False)
    back = C.from_ply(C.to_ply(j))
    assert back.shape == (j.count, 3)
    assert np.allclose(back, j.points, atol=1e-4)
    for v in ("front", "side"):
        png = C.preview_png(j, v)
        assert png[:8] == b"\x89PNG\r\n\x1a\n"


# --------------------------------------------------------------- protocollo

def test_pacchetti_jcz():
    assert J.pack(J.GET_VERSION) == struct.pack("<6H", 7, 0, 0, 0, 0, 0)
    lb = J.ListBuilder()
    for i in range(300):
        lb.add(J.L_JUMP, i, i)
    pk = lb.packets()
    assert len(pk) == 2 and all(len(p) == 0xC00 for p in pk)
    assert J.unpack(pk[1][-12:])[0] == J.L_END


def test_lente_mm_unita():
    lens = J.Lens(110.0)
    assert lens.units(0, 0) == (0x8000, 0x8000)
    gx, gy = lens.units(55 - 1e-3, -55 + 1e-3)
    assert gx <= 0xFFFF and gy >= 0
    with pytest.raises(ValueError, match="fuori dal campo"):
        lens.units(60, 0)


def test_tabella_correzione_cor():
    # formato a interi: etichetta 0x16 + 0xE byte, poi 65 x 65 coppie
    body = b"".join(struct.pack("<ii", i % 7 - 3, -(i % 5)) for i in range(65 * 65))
    tab = J.read_cor(b"\x00" * (0x16 + 0xE) + body)
    assert len(tab) == 65 * 65
    assert tab[3] == (0, 0x8003)              # -3 -> 3 + 0x8000


# ------------------------------------------------------ sicurezza e simulatore

def test_avvio_come_ezcad_e_luce_rossa():
    sim = SimBoard()
    b = J.JczBoard(sim, J.Lens(110))
    info = b.init()
    assert info["serial"].startswith("12345678")
    ops = [c[0] for c in sim.singles]
    assert ops.index(J.RESET) < ops.index(J.ENABLE_LASER) < ops.index(J.ENABLE_Z)
    assert sim.mo == 0 and not sim.port & 1
    b.trace(S.rect(-10, -10, 10, 10))
    assert sim.light_on and len(sim.jumps) == 5 and all(l for *_, l in sim.jumps)
    assert sim.fired == [] and sim.laser_cmds == 0


def test_solo_luce_rifiuta_ogni_comando_laser():
    sim = SimBoard()
    b = J.JczBoard(sim, J.Lens(110))
    b.init()
    n = len(sim.singles)
    with pytest.raises(J.FireBlocked):
        b.mark_points([(0, 0)], 100, 50, 30)
    for op, v in ((J.FIBER_SET_MO, 1), (J.WRITE_PORT, 1), (J.LASER_SIGNAL_ON, 0)):
        with pytest.raises(J.FireBlocked):
            b.cmd(op, v)
    lb = J.ListBuilder().add(J.L_JUMP, 1, 1).add(J.L_LASER_ON_POINT, 100)
    with pytest.raises(J.FireBlocked):
        b.send_list(lb)
    # niente e' arrivato alla scheda
    assert len(sim.singles) == n and sim.lists == 1 - 1 + 0 and sim.laser_cmds == 0
    b.stop()                                  # lo stop passa sempre
    assert sim.port == 0 and sim.mo == 0


def test_lavoro_con_permesso_spara_i_punti():
    sim = SimBoard(source="uv")
    b = J.JczBoard(sim, J.Lens(110), source="uv", allow_fire=True)
    b.init()
    pts = [(x * 0.1 - 25, 0.0) for x in range(600)]
    b.mark_points(pts, dwell_us=80, power=60, freq_khz=30)
    assert len(sim.fired) == 600
    assert sim.fired[0][2] == 80
    assert not sim.port & 1                    # porta laser richiusa a fine lista


def test_asse_z():
    sim = SimBoard()
    b = J.JczBoard(sim, J.Lens(110))
    b.init()
    b.move_axis(-1234)
    assert sim.axis == -1234 and b.axis_pos() == -1234


# --------------------------------------------------------------- sessione

def test_b4_cristallo_rifiutato():
    b4 = _profile("commarker_b4_mopa")
    j = C.build(_photo(), mode="2d", layers=1, subject=False)
    why = S.job_checks(b4, j, list(S.CHECKS))
    assert any("verde" in w and "UV" in w for w in why)


def test_uv_senza_asse_z_solo_uno_strato():
    uv = _profile("galvo_uv_jcz")
    one = C.build(_photo(), mode="2d", layers=1, subject=False)
    two = C.build(_photo(), mode="2d", layers=2, subject=False)
    assert S.job_checks(uv, one, list(S.CHECKS)) == []
    assert any("asse Z" in w for w in S.job_checks(uv, two, list(S.CHECKS)))
    assert any("conferme" in w for w in S.job_checks(uv, one, ["occhiali"]))


def test_sessione_simulata_contorno_e_lavoro():
    uv = _profile("galvo_uv_jcz")
    uv["galvo"]["z_axis"] = {"steps_per_mm": 100}
    s = S.open_session(uv, sim=True)
    try:
        S.frame(uv["id"], S.rect(-5, -5, 5, 5), seconds=1.0)
        time.sleep(0.4)
        assert s.link.jumps
        S.stop(uv["id"])
        assert not s.fire and s.link.fired == []
    finally:
        S.close(uv["id"])
    j = C.build(_photo(), (50, 80, 50), mode="2d", layers=2, layer_gap=0.5, pitch=0.3, subject=False)
    s = S.open_session(uv, sim=True, fire=True)
    try:
        S.run_job(uv, j, dwell_us=60, power=50, freq_khz=30)
        for _ in range(200):
            if s.job["phase"] != "running":
                break
            time.sleep(0.02)
        assert s.job["phase"] == "done", s.job
        assert len(s.link.fired) == j.count
        # asse riportato all'inizio
        assert s.link.axis == 0
    finally:
        S.close(uv["id"])


# ---------------------------------------------------------------------- API

def test_api_anteprima_e_simulatore():
    import base64
    import io

    from fastapi.testclient import TestClient

    from app import main as main_mod

    buf = io.BytesIO()
    _photo().save(buf, "PNG")
    photo = base64.b64encode(buf.getvalue()).decode()
    c = TestClient(main_mod.app)
    r = c.post("/api/laser/crystal/preview", json={"photo_b64": photo, "subject": False,
                                                   "machine_id": "commarker_b4_mopa"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["summary"]["points"] > 1000 and d["manual_focus_mm"] == pytest.approx(25 / C.K9_INDEX, abs=0.01)
    assert d["laser"]["inside_ok"] is False and d["blocked"]
    r = c.post("/api/laser/crystal/ply", json={"photo_b64": photo, "subject": False})
    assert r.status_code == 200 and r.content.startswith(b"ply\n")
    # B4: collegamento simulato, contorno con la luce rossa, niente lavoro cristallo
    assert c.post("/api/galvo/commarker_b4_mopa/connect", json={"sim": True}).json()["connected"]
    r = c.post("/api/galvo/commarker_b4_mopa/frame", json={"x0": -10, "y0": -10, "x1": 10, "y1": 10, "seconds": 1})
    assert r.status_code == 200 and r.json()["tracing"]
    assert c.post("/api/galvo/commarker_b4_mopa/stop").status_code == 200
    r = c.post("/api/galvo/commarker_b4_mopa/crystal/start",
               json={"photo_b64": photo, "subject": False, "sim": True, "confirmations": list(S.CHECKS)})
    assert r.status_code == 422 and "verde" in r.json()["detail"]
    c.post("/api/galvo/commarker_b4_mopa/disconnect")
    # un laser che non e' galvo: errore chiaro
    assert c.get("/api/galvo/mecpow_x5pro/state").status_code == 422
