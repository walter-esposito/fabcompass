"""Spianatura CNC (cnc/facing + /api/cnc/facing/*)."""

import re

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.cnc import facing
from app.services.cnc.makera_post import MAX_LINE

BASE = {"width": 60, "length": 40, "stock_height": 12, "final_height": 10}


def _p(**kw):
    return facing.FacingParams(**{**BASE, **kw})


def test_passate_tutte_uguali_mai_oltre_il_massimo():
    assert facing.levels(2.0, 0.5) == [-0.5, -1.0, -1.5, -2.0]
    lv = facing.levels(1.9, 0.5)          # 4 passate da 0.475, non 3 + 0.4
    assert len(lv) == 4 and lv[-1] == -1.9
    steps = [a - b for a, b in zip([0] + lv, lv)]
    assert max(steps) - min(steps) < 1e-3 and max(steps) <= 0.5


def test_righe_coprono_entrambi_i_bordi():
    ys = facing.rows(40, 1.905)
    assert ys[0] == 0 and ys[-1] == 40
    assert max(b - a for a, b in zip(ys, ys[1:])) <= 1.905 + 1e-6


def test_discese_sempre_fuori_dal_pezzo():
    moves, info = facing.build_moves(_p())
    r = 3.175 / 2
    x = None
    for mv in moves:
        if mv.g == "G1" and mv.z is not None and mv.x is None and mv.y is None:
            assert x is not None and (x < -r or x > 60 + r), "discesa sopra il pezzo"
        if mv.x is not None:
            x = mv.x
    assert info["passes"] == 4 and info["depth_mm"] == 2.0


def test_quota_finale_esatta():
    moves, _ = facing.build_moves(_p(stock_height=12.3, final_height=10))
    zs = [mv.z for mv in moves if mv.g == "G1" and mv.z is not None]
    assert min(zs) == pytest.approx(-2.3)


@pytest.mark.parametrize("kw, msg", [
    ({"final_height": 13}, "minore dello spessore attuale"),
    ({"stepover_pct": 95}, "passo laterale"),
    ({"pass_depth": 5}, "diametro"),
    ({"width": 0}, "larghezza"),
])
def test_validazione(kw, msg):
    with pytest.raises(ValueError, match=msg):
        facing.build_moves(_p(**kw))


def test_api_preview_e_job_makera():
    c = TestClient(main_mod.app)
    body = {**BASE, "machine_id": "makera_z1pro", "rpm": 20000}
    r = c.post("/api/cnc/facing/preview", json=body)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["summary"]["passes"] == 4
    assert any("Morsetti" in w for w in d["warnings"])
    assert any("Giri ridotti" in w for w in d["warnings"])   # max 12000 rpm
    assert d["preview"]["paths"]
    r = c.post("/api/cnc/facing/job", json=body)
    assert r.status_code == 201
    jid = r.json()["job_id"]
    gc = c.get(f"/api/cnc/jobs/{jid}/gcode").text
    assert "M3 S12000" in gc and gc.rstrip().endswith("M30")
    assert all(len(line) <= MAX_LINE for line in gc.splitlines())
    assert re.search(r"^G1 Z-2(\.0+)? F200", gc, re.M)
    assert "G4 P3" in gc                                      # secondi


def test_api_grbl_pausa_in_secondi():
    c = TestClient(main_mod.app)
    r = c.post("/api/cnc/facing/job", json={**BASE, "machine_id": "genmitsu_3018_rex"})
    gc = c.get(f"/api/cnc/jobs/{r.json()['job_id']}/gcode").text
    assert re.search(r"^G4 P3\r?$", gc, re.M) and "G4 P3000" not in gc


def test_api_errori():
    c = TestClient(main_mod.app)
    assert c.post("/api/cnc/facing/preview", json={**BASE, "machine_id": "x"}).status_code == 404
    r = c.post("/api/cnc/facing/preview",
               json={**BASE, "final_height": 20, "machine_id": "makera_z1pro"})
    assert r.status_code == 422 and "minore" in r.json()["detail"]
