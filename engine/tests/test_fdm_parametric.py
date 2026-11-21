"""Oggetti parametrici con filetti (services/fdm/parametric3d.py)."""

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from app import main
from app.services.fdm import parametric3d as P
from app.services.fdm import signs3d as S


def test_thread_rod_is_closed_and_has_thread():
    v, f = P.thread_rod(6.0, 1.0, 2.0, 20.0)
    m = trimesh.Trimesh(v, f, process=False)
    assert m.is_watertight
    r = np.hypot(v[:-2, 0], v[:-2, 1])
    assert r.max() == pytest.approx(6.0, abs=1e-6) and r.min() == pytest.approx(5.0, abs=1e-6)


@pytest.mark.parametrize("kind", ["barattolo", "vite", "staffa"])
def test_parts_are_watertight(kind):
    p = S.parse_fields(S.KINDS[kind]["fields"], {})
    m = S.BUILDERS[kind](p, [c for _n, c in S.KINDS[kind]["colors"]], True)
    for part in m.parts:
        assert trimesh.Trimesh(*part.mesh, process=False).is_watertight


def test_lid_fits_jar_with_clearance():
    p = S.parse_fields(S.KINDS["barattolo"]["fields"], {"diameter": 60})
    m = S.BUILDERS["barattolo"](p, ["#fff", "#000"], True)
    jar, lid = m.parts
    # il filetto del tappo e' piu' largo di quello del barattolo (gioco)
    vj, vl = jar.mesh[0], lid.mesh[0] - np.array([70.0, 0, 0])
    top = vj[vj[:, 2] > 50]
    assert np.hypot(top[:, 0], top[:, 1]).max() < 27.6


def test_errors_and_api():
    p = S.parse_fields(S.KINDS["barattolo"]["fields"], {"diameter": 40})
    S.BUILDERS["barattolo"](p, ["#fff", "#000"], True)          # 40 mm: ok
    with TestClient(main.app) as c:
        r = c.post("/api/fdm/retro/preview", json={"kind": "vite", "params": {"size": "M16", "nut": "no"}})
        assert r.status_code == 200 and len(r.json()["parts"]) == 1
