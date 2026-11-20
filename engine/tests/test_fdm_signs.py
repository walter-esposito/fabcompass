"""Insegne e retrò (fdm/signs3d, 2026-11-20): motore a strati + 7 generatori."""

import base64
import io
import os
import re
import subprocess
import zipfile

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.fdm import pipeline, slicer
from app.services.fdm import signs3d as S


def _closed(mesh):
    v, f = mesh
    tm = trimesh.Trimesh(v, f, process=False)
    return tm.is_watertight and tm.is_winding_consistent and tm.volume > 0, tm


# --- motore ---------------------------------------------------------------

def test_extrude_chiuso_e_volume_giusto():
    cv = S.Canvas(40, 30, 0.2)
    m = cv.ellipse(-8, 0, 9) | cv.rect(2, -8, 16, 8, 2)
    m &= ~cv.ellipse(-8, 0, 3)                       # un buco
    m |= cv.polygon(S.star_pts(10, 10, 5))
    ok, tm = _closed(S.extrude(m, 1.0, 3.0, cv))
    assert ok
    area = S.no_diagonals(m).sum() * cv.cell ** 2
    assert tm.volume == pytest.approx(area * 2.0, rel=1e-6)
    assert tm.bounds[0][2] == pytest.approx(1.0) and tm.bounds[1][2] == pytest.approx(3.0)


def test_pixel_in_diagonale_non_rompono_il_solido():
    cv = S.Canvas(4, 4, 1.0, margin=2)
    m = cv.blank()
    m[3, 3] = m[4, 4] = m[3, 6] = m[4, 5] = True      # solo spigoli in comune
    ok, _tm = _closed(S.extrude(m, 0, 1, cv))
    assert ok


def test_riempie_i_buchi_e_allarga():
    cv = S.Canvas(30, 30, 0.2)
    ring = cv.ellipse(0, 0, 10) & ~cv.ellipse(0, 0, 5)
    assert S.fill_holes(ring).sum() == cv.ellipse(0, 0, 10).sum()
    big = S.dilate(cv.ellipse(0, 0, 5), 2.0, cv.cell)
    assert S.bbox(big, cv)[2] == pytest.approx(7.0, abs=0.4)
    assert S.erode(big, 2.0, cv.cell).sum() == pytest.approx(cv.ellipse(0, 0, 5).sum(), rel=0.05)


def test_dettagli_sottili_segnalati():
    cv = S.Canvas(60, 20, 0.1)
    thin = cv.rect(-25, 0, 25, 0.5)
    thick = cv.rect(-25, 0, 25, 2.0)
    assert S.is_thin(thin, cv.cell)
    assert not S.is_thin(thick, cv.cell)


@pytest.mark.parametrize("kind", list(S.KINDS))
def test_ogni_generatore_parti_chiuse(kind):
    m = S.build(kind, None, preview=True)
    assert len(m.parts) >= 2
    assert m.parts[0].color == 0
    for pt in m.parts:
        ok, _ = _closed(pt.mesh)
        assert ok, pt.name
    assert 10 < m.width <= 260 and 10 < m.depth <= 260
    assert m.view is not None and S.view_png(m)[:8] == b"\x89PNG\r\n\x1a\n"


def test_neon_strati_e_asole():
    m = S.build("neon", {"text": "Ciao"}, preview=True)
    names = [p.name for p in m.parts]
    assert names == ["Fondo", "Alone", "Tubi (sopra)"]
    zs = [(round(p.mesh[0][:, 2].min(), 2), round(p.mesh[0][:, 2].max(), 2)) for p in m.parts]
    assert zs == [(0.0, 3.2), (3.2, 4.0), (4.0, 5.0)]     # alone sul fondo, tubi sull'alone
    # le asole tolgono materiale dal retro
    no = S.build("neon", {"text": "Ciao", "hang": "nessuno"}, preview=True)
    v1 = _closed(m.parts[0].mesh)[1].volume
    v0 = _closed(no.parts[0].mesh)[1].volume
    assert v1 < v0 - 50


def test_neon_scritta_lunga_rimpicciolita():
    m = S.build("neon", {"text": "Officina del Maker", "height": 60}, preview=True)
    assert m.sizes["letter_height"] < 40
    assert any("ridotte" in n for n in m.notes)
    assert m.width < 250


def test_portachiavi_stili_e_anello():
    for st in ("scritta", "titolo", "risultato", "stelle", "punteggio"):
        m = S.build("videogioco", {"style": st}, preview=True)
        assert m.width < 100, st
    with_ring = S.build("videogioco", {"ring": "sinistra"}, preview=True)
    without = S.build("videogioco", {"ring": "nessuno"}, preview=True)
    assert with_ring.width > without.width + 8
    stars = S.build("videogioco", {"style": "stelle", "stars": 2}, preview=True)
    assert {p.color for p in stars.parts} == {0, 1, 2}   # piene nel colore dei dettagli


def test_controllo_campi():
    with pytest.raises(ValueError, match="da 15 a 80"):
        S.build("neon", {"height": 200})
    with pytest.raises(ValueError, match="al massimo"):
        S.build("targa", {"text": "X" * 30})
    with pytest.raises(ValueError, match="scegli fra"):
        S.build("synthwave", {"shape": "esagono"})
    with pytest.raises(ValueError, match="tipo non valido"):
        S.build("drago", {})
    with pytest.raises(ValueError, match="font a puntini"):
        S.build("videogioco", {"face": "classico", "text": "CIAO#"})
    with pytest.raises(ValueError, match="colori"):
        S.build("neon", None, colors=["#ffffff"])


def test_un_colore_tutto_filamento_1():
    m = S.build("targa", None, multicolor=False, preview=True)
    assert {p.color for p in m.parts} == {0}
    assert set(np.unique(m.view)) <= {-1, 0}


def test_supporto_controller():
    m = S.build("controller", {"count": "2"}, preview=True)
    one = S.build("controller", {"count": "1"}, preview=True)
    assert m.width > one.width + 80
    stand = _closed(m.parts[0].mesh)[1]
    assert stand.bounds[0][2] == pytest.approx(0.0)
    # scritta in rilievo sulla faccia davanti (y = 0, 1 mm in fuori)
    tag = m.parts[1].mesh[0]
    assert tag[:, 1].min() == pytest.approx(-1.0) and tag[:, 1].max() == pytest.approx(0.0)


# --- API ------------------------------------------------------------------

@pytest.fixture()
def client():
    return TestClient(main_mod.app)


def test_api_tipi_e_anteprima(client):
    kinds = client.get("/api/fdm/retro/kinds").json()["kinds"]
    assert [k["id"] for k in kinds] == list(S.KINDS)
    neon = kinds[0]
    face = next(f for f in neon["fields"] if f["key"] == "face")
    assert face["type"] == "choice" and ["corsivo", "Corsivo"] in face["options"]
    r = client.post("/api/fdm/retro/preview", json={"kind": "targa", "params": {"text": "AB 123"}})
    assert r.status_code == 200
    d = r.json()
    assert [p["filament"] for p in d["parts"]] == [1, 2, 3]
    assert d["width_mm"] == pytest.approx(180, abs=1)
    assert base64.b64decode(d["view_png_b64"])[:4] == b"\x89PNG"
    assert d["filename"] == "targa_AB123.3mf"
    bad = client.post("/api/fdm/retro/preview", json={"kind": "targa", "params": {"width": 999}})
    assert bad.status_code == 422 and "Larghezza" in bad.json()["detail"]


def test_api_3mf_a_colori(client):
    r = client.post("/api/fdm/retro/model", json={"kind": "synthwave", "copies": 2})
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    cfg = z.read("Metadata/model_settings.config").decode()
    assert cfg.count('key="extruder" value="4"') >= 2      # 4 colori, 2 copie
    r = client.post("/api/fdm/retro/job", json={"kind": "neon", "machine_id": "nessuna"})
    assert r.status_code == 404


def test_slicer_non_ruota_i_pezzi(monkeypatch, tmp_path):
    """OrcaSlicer di default gira i pezzi sul piatto (insegne a 90 gradi o
    storte): sempre --allow-rotations=0 (forma con '=', altrimenti 0 e'
    letto come un file)."""
    exe = tmp_path / "orca-slicer.exe"
    exe.write_text("")
    monkeypatch.setenv("ORCA_TEST_PATH", str(exe))
    machine = {"name": "Prova", "slicer": {"executable": "orca-slicer", "env": "ORCA_TEST_PATH",
                                           "search_paths": []}}
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 1, "", "stop")

    monkeypatch.setattr(slicer.subprocess, "run", fake_run)
    model = tmp_path / "pezzo.stl"
    model.write_bytes(b"solid x\nendsolid x\n")
    with pytest.raises(slicer.FdmSlicerError):
        slicer.run_slicer(machine, model, tmp_path / "job")
    cmd = seen["cmd"]
    assert "--allow-rotations=0" in cmd
    assert cmd[cmd.index("--arrange") + 2] == str(model)


ORCA = os.environ.get("ORCASLICER_PATH", "")


@pytest.mark.skipif(not (ORCA and os.path.exists(ORCA)),
                    reason="OrcaSlicer assente (impostare ORCASLICER_PATH)")
def test_e2e_u1_neon_tre_colori_dritto(tmp_path):
    body = main_mod.RetroIn(kind="neon", params={"text": "Ciao"})
    f = tmp_path / "neon.3mf"
    m = main_mod._retro_build(body, False)
    f.write_bytes(main_mod._retro_3mf(body, m))
    res = pipeline.generate(f, main_mod.MACHINES["snapmaker_u1"])
    g = open(res["gcode_path"], encoding="utf-8", errors="replace").read()
    tools = set(re.findall(r"^T(\d)\s*$", g, re.M))
    assert {"0", "1", "2"} <= tools
    b = res["preview"]["bounds"]
    # dritto: largo come il disegno, non girato
    assert b["width"] == pytest.approx(m.width, abs=1.5)
    assert b["height"] == pytest.approx(m.depth, abs=1.5)
