"""Profili dei laser piu' diffusi (2026-12-11): caricano, teste sensate,
invio solo dove FabCompass sa parlare con la scheda."""

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services.laser import metal_color as MC

GRBL = ["ortur_lm3", "ortur_lm2pro_s2", "atomstack_a10pro", "atomstack_a20pro", "atomstack_s20pro",
        "sculpfun_s9", "sculpfun_s10", "sculpfun_s30_pro_max", "creality_falcon_10w", "creality_falcon2",
        "longer_ray5", "snapmaker_ray"]


@pytest.mark.parametrize("mid", GRBL + ["galvo_fiber_ezcad2", "galvo_mopa_ezcad2", "co2_ruida", "k40"])
def test_profilo(mid):
    m = main._effective_machine(mid)
    assert m["process"] == "laser" and m["bed"]["x"] > 0 and m["heads"]
    for h in MC.heads(m):
        assert h["kind"] or h["why"]


def test_chi_colora_il_metallo():
    col = {mid: MC.can_color(main._effective_machine(mid)) for mid in GRBL}
    assert col["creality_falcon2"] and col["snapmaker_ray"] and col["sculpfun_s30_pro_max"]
    assert not col["sculpfun_s9"] and not col["atomstack_a10pro"]
    assert MC.heads(main._effective_machine("galvo_mopa_ezcad2"))[0]["kind"] == "mopa"
    assert not MC.can_color(main._effective_machine("galvo_fiber_ezcad2"))
    assert not MC.can_color(main._effective_machine("k40"))


def test_grbl_lavoro_e_solo_file():
    c = TestClient(main.app)
    j = c.post("/api/laser/metalcolor/job", json={"machine_id": "creality_falcon2", "head": "d40",
                                                   "what": "fuoco"})
    assert j.status_code == 200, j.text
    assert c.post("/api/laser/machines/creality_falcon2/send",
                  params={"job_id": j.json()["id"], "dry_run": True}).json()["dry_run"]
    k = c.post("/api/laser/metalcolor/job", json={"machine_id": "k40", "what": "fuoco"}).json()
    r = c.post("/api/laser/machines/k40/send", params={"job_id": k["id"], "dry_run": False})
    assert r.status_code == 422 and "MeerK40t" in r.json()["detail"]
