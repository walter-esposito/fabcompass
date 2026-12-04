"""Mattoncini a incastro (2026-12-04): misure del passo 8 mm e incastro."""

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.fdm import bricks3d as B
from app.services.fdm import signs3d as S


@pytest.mark.parametrize("nx,ny,kind,h", [(2, 4, "mattoncino", 9.6 + B.STUD_H),
                                         (1, 3, "piastrina", 3.2 + B.STUD_H),
                                         (2, 2, "liscia", 3.2)])
def test_misure_esterne(nx, ny, kind, h):
    m = S.build("mattoncino", {"studs_x": nx, "studs_y": ny, "kind": kind, "fit": "normale"})
    v, _f = m.parts[0].mesh
    size = v.max(0) - v.min(0)
    assert size == pytest.approx([nx * 8 - 0.2, ny * 8 - 0.2, h], abs=0.01)
    assert B.brick_solid(nx, ny, kind, "normale").genus() == 0


@pytest.mark.parametrize("nx,ny", [(2, 4), (1, 4), (4, 1), (2, 2), (1, 1)])
def test_due_mattoncini_si_incastrano(nx, ny):
    """Uno sopra l'altro: con «Normale» i bottoncini entrano senza
    compenetrarsi (gioco 0,03 mm), con «Stretto» premono un poco."""
    sopra = B.brick_solid(nx, ny, "mattoncino", "normale").translate((0, 0, 9.6))
    normale = B.brick_solid(nx, ny, "mattoncino", "normale")
    assert (normale ^ sopra).volume() < 1e-3
    stretto = B.brick_solid(nx, ny, "mattoncino", "stretto")
    assert (stretto ^ sopra).volume() > 0.01


def test_sfalsato_di_un_bottoncino():
    sotto = B.brick_solid(2, 4, "mattoncino", "normale")
    sopra = B.brick_solid(2, 4, "mattoncino", "normale").translate((8, 8, 9.6))
    assert (sotto ^ sopra).volume() < 1e-3


def test_anteprima_api():
    c = TestClient(main_mod.app)
    r = c.post("/api/fdm/retro/preview", json={"kind": "mattoncino", "params": {"studs_x": 2, "studs_y": 3}})
    assert r.status_code == 200, r.text
    kinds = {k["id"]: k for k in c.get("/api/fdm/retro/kinds").json()["kinds"]}
    assert kinds["mattoncino"]["group"] == "Giochi"


def test_tetto_dei_mattoncini_niente_supporti(tmp_path, monkeypatch):
    """Il tetto del mattoncino e' un ponte corto fra pareti e tubi: il
    controllo non deve proporre i supporti (riempirebbero i tubi)."""
    from app.models import Job, JobStatus, Process
    assert S.build("mattoncino", {}).bridges_only
    g = tmp_path / "x.gcode"
    g.write_text("; vuoto\n")
    monkeypatch.setattr(main_mod.fdm_slicer, "gcode_config", lambda p: {"enable_support": "0"})
    monkeypatch.setattr(main_mod.fdm_overhangs, "check_supports", lambda d, cfg: {
        "supports_enabled": False, "overhangs": {"needs_support": True, "area_mm2": 300.0}})
    c = TestClient(main_mod.app)
    for jid, ov in (("brk00001", {"bridges_only": True}), ("brk00002", None)):
        main_mod._JOBS[jid] = Job(id=jid, name="m.3mf", process=Process.FDM, design_file=str(g),
                                  machine_id="snapmaker_u1", status=JobStatus.READY,
                                  created="2026-12-04T00:00:00", gcode_path=str(g), process_overrides=ov)
    try:
        assert c.get("/api/fdm/jobs/brk00001/checks").json()["overhangs"]["needs_support"] is False
        assert c.get("/api/fdm/jobs/brk00002/checks").json()["overhangs"]["needs_support"] is True
    finally:
        for jid in ("brk00001", "brk00002"):
            main_mod._JOBS.pop(jid, None)
            main_mod._FDM_CHECKS.pop(jid, None)
