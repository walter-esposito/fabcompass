"""Accademia: ogni file di prova passa davvero dalla pipeline del suo
processo con le scelte che la lezione chiede di fare (macchine e
utensili reali dei profili), senza avvisi. Gli STL vengono anche
slicizzati con OrcaSlicer quando disponibile (ORCASLICER_PATH)."""

import math
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.models import Operation, OperationType
from app.services import academy
from app.services.cnc import pipeline as cnc
from app.services.fdm import pipeline as fdm
from app.services.imports import stl_bbox
from app.services.laser import pipeline as laser

ORCA = os.environ.get("ORCASLICER_PATH")


def _write(tmp_path, sample_id):
    name, content = academy.sample(sample_id)
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return p


def _work(res, kind):
    return [p["points"] for p in res["preview"]["paths"]
            if p.get("rapid") is False and p["type"] == kind]


def test_endpoint(tmp_path):
    with TestClient(main_mod.app) as c:
        r = c.get("/api/academy/samples/cnc_quadrato")
        assert r.status_code == 200
        assert 'filename="quadrato_40mm.svg"' in r.headers["content-disposition"]
        assert r.text.startswith("<svg")
        assert c.get("/api/academy/samples/boh").status_code == 404
        for sid in academy.SAMPLES:
            assert c.get(f"/api/academy/samples/{sid}").status_code == 200


@pytest.mark.parametrize("sid, size, closed", [
    ("cnc_quadrato", (40, 40), 1),
    ("cnc_piastra_foro", (50, 30), 2),
    ("cnc_stella", (None, None), 1),
    ("cnc_fori", (50, 50), 5),
    ("cnc_portachiavi", (60, 30), 3),
    ("cnc_taglio_materiale", (40, 28), 3),
    ("cnc_test_corrivo", (36, 22), 8),
    ("cnc_tasca", (60, 40), 3),
    ("cnc_incastro", (50, 50), 2),
    ("laser_cerchio", (30, 30), 1),
    ("laser_quadrato", (30, 30), 1),
    ("laser_kerf", (30, 30), 2),
    ("laser_sottobicchiere", (90, 90), 3),
    ("laser_centraggio", (30, 30), 7),
    ("laser_matrice", (34, 22), 6),
])
def test_svg_misure_e_forme(tmp_path, sid, size, closed):
    shapes = cnc.load_shapes(_write(tmp_path, sid))
    assert sum(1 for _p, c in shapes if c) == closed and all(c for _p, c in shapes)
    box = cnc._bbox([p for pts, _c in shapes for p in pts])
    if size[0]:
        assert math.isclose(box["width"], size[0], abs_tol=0.2)
        assert math.isclose(box["height"], size[1], abs_tol=0.2)


def _cnc(tmp_path, sid, ops, machine="genmitsu_3018_rex", material="mat_mdf_3"):
    m = main_mod.MACHINES[machine]
    mat = main_mod.MATERIALS[material].model_dump()
    return cnc.generate(_write(tmp_path, sid), m, ops, main_mod.TOOLS,
                        material=mat, origin="bottom_left")


def test_lezioni_cnc(tmp_path):
    prof = Operation(type=OperationType.PROFILE, tool_id="tool_endmill_3", depth=3.3, stepdown=1)
    # 1. quadrato: il percorso e' 3 mm piu' grande (fresa da 3 fuori dalla linea)
    res = _cnc(tmp_path, "cnc_quadrato", [prof])
    assert res["preview"]["warnings"] == []
    assert math.isclose(res["preview"]["bounds"]["width"], 43, abs_tol=0.01)
    # 2. foro: la fresa gira DENTRO il foro (raggio percorso 5 - 1.5)
    res = _cnc(tmp_path, "cnc_piastra_foro", [prof])
    assert res["preview"]["warnings"] == [] and len(_work(res, "profile")) == 8   # 2 forme x 4 passate
    # 4. incisione stella con V-bit
    engr = Operation(type=OperationType.ENGRAVE_2D, tool_id="tool_vbit_60", depth=0.5)
    res = _cnc(tmp_path, "cnc_stella", [engr])
    assert res["preview"]["warnings"] == [] and len(_work(res, "engrave_2d")) == 1
    # 5. fori con punta da 3: 4 fori al centro dei cerchi, nessun avviso
    drill = Operation(type=OperationType.DRILL, tool_id="tool_drill_3", depth=3.5, stepdown=3)
    res = _cnc(tmp_path, "cnc_fori", [drill, prof])
    assert res["preview"]["warnings"] == []
    assert res["gcode"].count("G1 Z-3.5 F300") == 4
    assert len(_work(res, "profile")) == 4      # solo il contorno: i fori li fa la punta
    # 6. portachiavi: incisione + foro + ritaglio PER ULTIMO
    res = _cnc(tmp_path, "cnc_portachiavi", [engr, prof])
    assert res["preview"]["warnings"] == []
    kinds = [p["type"] for p in res["preview"]["paths"] if p.get("rapid") is False]
    assert kinds[0] == "engrave_2d" and kinds[-1] == "profile"
    # 7. taglio materiale: incisione decorativa + ritaglio (contorno e foro)
    res = _cnc(tmp_path, "cnc_taglio_materiale", [engr, prof])
    assert res["preview"]["warnings"] == []
    assert len(_work(res, "profile")) == 8    # 2 forme (contorno + foro) x 4 passate
    assert len(_work(res, "engrave_2d")) == 1
    kinds = [p["type"] for p in res["preview"]["paths"] if p.get("rapid") is False]
    assert kinds[0] == "engrave_2d" and kinds[-1] == "profile"
    # 8. test corrivo: 5 linee + quadrato + foro + angolo L, tutto in taglio
    res = _cnc(tmp_path, "cnc_test_corrivo", [prof])
    assert res["preview"]["warnings"] == []
    assert len(_work(res, "profile")) == 32   # 8 forme x 4 passate


def test_lezioni_cnc_tasca_ponticelli_tacche(tmp_path):
    prof = Operation(type=OperationType.PROFILE, tool_id="tool_endmill_3", depth=3.3, stepdown=1)
    # 10. tasche: con il ritaglio attivo si svuotano solo le forme interne,
    # il ritaglio viene per ultimo
    pocket = Operation(type=OperationType.POCKET, tool_id="tool_endmill_3", depth=1.5, stepdown=0.75)
    res = _cnc(tmp_path, "cnc_tasca", [pocket, prof])
    assert res["preview"]["warnings"] == []
    kinds = [p["type"] for p in res["preview"]["paths"] if p.get("rapid") is False]
    assert kinds[0] == "pocket" and kinds[-1] == "profile"
    pts = [q for path in _work(res, "pocket") for q in path]
    xs = [q[0] for q in pts]
    assert max(xs) - min(xs) < 45                   # solo le due tasche (il pezzo e' 60)
    # 11. ponticelli + tacche: piu' percorso del ritaglio semplice
    plain = _cnc(tmp_path, "cnc_incastro", [prof])
    both = _cnc(tmp_path, "cnc_incastro", [prof.model_copy(update={"tabs": True, "dogbone": True})])
    assert both["preview"]["warnings"] == [] or all("ponticell" in w.lower() for w in both["preview"]["warnings"])
    assert both["gcode"] != plain["gcode"]


def test_lezioni_laser(tmp_path):
    m = main_mod.MACHINES["mecpow_x5pro"]
    tool = "laser_mecpow"
    engr = Operation(type=OperationType.ENGRAVE_2D, tool_id=tool, power=40, feed=1500)
    cut = Operation(type=OperationType.PROFILE, tool_id=tool, power=100, feed=200)
    mat = main_mod.MATERIALS["mat_mdf_3"].model_dump()
    for sid, ops in [("laser_cerchio", [engr]), ("laser_quadrato", [cut]),
                     ("laser_kerf", [cut]), ("laser_sottobicchiere", [engr, cut]),
                     ("laser_centraggio", [engr, cut]), ("laser_matrice", [engr])]:
        res = laser.generate(_write(tmp_path, sid), m, ops, main_mod.TOOLS,
                             material=mat, origin="bottom_left")
        assert res["preview"]["warnings"] == [], (sid, res["preview"]["warnings"])
        assert "S" in res["gcode"]


@pytest.mark.parametrize("sid, dims", [
    ("fdm_cubo", (20, 20, 20)),
    ("fdm_primo_strato", (40, 40, 0.6)),
    ("fdm_sbalzo", (40, 10, 23)),
    ("fdm_gancio", (40, 10, 34)),
    ("fdm_torre_temperatura", (30, 30, 36)),
    ("fdm_test_ritiro", (40, 8, 24)),
])
def test_stl_misure(tmp_path, sid, dims):
    bbox = stl_bbox(_write(tmp_path, sid))
    got = (bbox["width_mm"], bbox["depth_mm"], bbox["height_mm"]) if isinstance(bbox, dict) else bbox
    assert all(math.isclose(a, b, abs_tol=0.01) for a, b in zip(got, dims)), got


@pytest.mark.skipif(not (ORCA and os.path.exists(ORCA)),
                    reason="OrcaSlicer assente (impostare ORCASLICER_PATH)")
@pytest.mark.parametrize("sid", ["fdm_cubo", "fdm_primo_strato", "fdm_sbalzo", "fdm_gancio",
                                 "fdm_torre_temperatura", "fdm_test_ritiro"])
def test_stl_slicing_reale(tmp_path, sid):
    res = fdm.generate(_write(tmp_path, sid), main_mod.MACHINES["bambu_lab_a1_mini"])
    assert Path(res["gcode_path"]).exists()
    assert res["preview"]["layers"]
