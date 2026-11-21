"""PCB da Gerber ed Excellon (services/cnc/gerber_import.py)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services.cnc import gerber_import as G

D = Path(__file__).parent / "data"
CU = (D / "prova-F_Cu.gtl").read_text()
EDGE = (D / "prova-Edge_Cuts.gm1").read_text()
DRL = (D / "prova.drl").read_text()


def test_parse_gerber_primitives():
    prims = G.parse_gerber(CU)["prims"]
    kinds = [p[0] for p in prims]
    assert kinds.count("flash") == 4 and kinds.count("region") == 1
    assert kinds.count("line") >= 3
    # l'arco G02 viene spezzato in molti punti
    assert max(len(p[2]) for p in prims if p[0] == "line") > 10


def test_excellon_metric_decimals():
    holes = G.parse_excellon(DRL)
    assert (130.0, -90.0, 0.8) in holes and (103.0, -68.0, 3.0) in holes


def test_excellon_inch_without_decimals():
    txt = "M48\nINCH,LZ\nT1C0.0320\n%\nT1\nX0105Y0200\nM30\n"
    (x, y, d), = G.parse_excellon(txt)
    assert x == pytest.approx(25.4 * 1.05) and y == pytest.approx(25.4 * 2.0)   # formato 2.4, zeri iniziali
    assert d == pytest.approx(0.8128)


def test_import_board_holes_and_isolation():
    p, warns = G.import_gerber(CU, EDGE, DRL)
    assert (p.width_mm, p.height_mm) == (50.0, 40.0)
    assert p.holes == ((3.0, 37.0), (47.0, 37.0)) and p.hole_diameter_mm == 3.0
    assert p.trace_svg.count("<path") >= 2           # isolamento attorno al rame
    assert p.trace_svg.count("<circle") == 2         # fori piccoli segnati
    assert any("fori piccoli" in w for w in warns)


def test_mirror_for_bottom_layer():
    p, _ = G.import_gerber(CU, EDGE, DRL, mirror=True)
    assert p.holes == ((47.0, 37.0), (3.0, 37.0))


def test_errors_and_api():
    with pytest.raises(G.GerberError):
        G.import_gerber("%FSLAX46Y46*%\n%MOMM*%\nM02*\n")
    with TestClient(main.app) as c:
        r = c.post("/api/cnc/pcb/gerber", files={"copper": ("a.gtl", CU), "outline": ("a.gm1", EDGE),
                                                  "drill": ("a.drl", DRL)})
        assert r.status_code == 200
        assert r.json()["params"]["width_mm"] == 50.0 and r.json()["preview"]["svg"]
        job = c.post("/api/cnc/pcb/job", json={"machine_id": "genmitsu_3018_rex", **{
            "width": 50, "height": 40}}).status_code
        assert job == 201
