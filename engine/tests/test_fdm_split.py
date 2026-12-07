"""Dividere i modelli troppo grandi (services/fdm/split.py)."""

import io

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from app import main
from app.services.fdm import split as S

BED = (180.0, 180.0, 180.0)


def _stl(mesh) -> bytes:
    buf = io.BytesIO()
    mesh.export(buf, file_type="stl")
    return buf.getvalue()


def test_plan_and_check():
    assert S.plan((300, 60, 40), BED) == (2, 1, 1)
    assert S.plan((100, 100, 100), BED) == (1, 1, 1)
    assert S.plan((400, 300, 20), BED) == (3, 2, 1)
    c = S.check(trimesh.creation.box((300, 60, 40)), BED)
    assert c["fits"] is False and c["parts"] == 2


@pytest.mark.parametrize("dims,grid", [((300, 60, 40), [2, 1, 1]), ((60, 60, 300), [1, 1, 2]),
                                      ((300, 300, 30), [2, 2, 1])])
def test_split_volume_and_pins(dims, grid):
    r = S.split(trimesh.creation.box(dims), BED)
    assert r["grid"] == grid
    parts = [trimesh.load(io.BytesIO(p["stl"]), file_type="stl") for p in r["parts"]]
    assert len(parts) == int(np.prod(grid))
    for p in parts:
        assert p.is_watertight
        assert all(s <= b for s, b in zip(p.extents, BED))
    hole = np.pi * (S.PIN_R + S.PIN_CLEAR) ** 2 * (2 * S.PIN_DEPTH + 0.4)
    assert sum(p.volume for p in parts) == pytest.approx(np.prod(dims) - r["pins"] * hole, rel=1e-3)
    assert r["pins"] >= 1 and r["pins_stl"]


def test_thin_cut_has_no_pins():
    # piastra sottile 3 mm: nessun perno ci sta
    r = S.split(trimesh.creation.box((300, 40, 3)), BED)
    assert r["pins"] == 0 and r["notes"]


def _hole_volume():
    return np.pi * (S.PIN_R + S.PIN_CLEAR) ** 2 * (2 * S.PIN_DEPTH + 0.4)


@pytest.mark.parametrize("mesh", [trimesh.creation.box((300, 300, 300)),
                                  trimesh.creation.cylinder(150, 300, sections=96)])
def test_griglia_2x2x2_perni_per_ogni_coppia(mesh):
    # 2026-12-07: prima un solo perno per piano, proprio al centro dove
    # passano gli altri tagli: fori spezzati in quattro e pezzi non chiusi
    r = S.split(mesh, BED)
    parts = [trimesh.load(io.BytesIO(p["stl"]), file_type="stl") for p in r["parts"]]
    assert len(parts) == 8
    assert all(p.is_watertight for p in parts)
    # 3 piani x 4 coppie di pezzi, almeno un perno ciascuna
    assert r["pins"] >= 12
    removed = mesh.volume - sum(p.volume for p in parts)
    # ogni foro sta intero nel materiale (nessuna sovrapposizione)
    assert removed == pytest.approx(r["pins"] * _hole_volume(), rel=0.02)


def test_facce_girate_al_contrario():
    m = trimesh.creation.box((300, 60, 40))
    m.invert()
    r = S.split(S.load(_stl(m), "x.stl"), BED)
    assert len(r["parts"]) == 2 and r["pins"] >= 1


def test_oggetti_staccati_senza_avviso_inutile():
    a = trimesh.creation.box((80, 80, 20)).apply_translation((-120, 0, 10))
    b = trimesh.creation.box((80, 80, 20)).apply_translation((120, 0, 10))
    r = S.split(trimesh.util.concatenate([a, b]), BED)
    assert len(r["parts"]) == 2 and r["notes"] == []


def test_errors():
    with pytest.raises(S.SplitError):
        S.split(trimesh.creation.box((50, 50, 50)), BED)
    with pytest.raises(S.SplitError):
        S.split(trimesh.creation.box((2000, 2000, 10)), BED)
    with pytest.raises(S.SplitError):
        S.load(b"ciao", "x.3mf")


def test_api():
    data = _stl(trimesh.creation.box((300, 60, 40)))
    with TestClient(main.app) as c:
        chk = c.post("/api/fdm/split/check", files={"file": ("lungo.stl", data)},
                     data={"machine_id": "bambu_lab_a1_mini"}).json()
        assert chk["fits"] is False and chk["parts"] == 2
        r = c.post("/api/fdm/split", files={"file": ("lungo.stl", data)},
                   data={"machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 200
        j = r.json()
        assert [p["filename"] for p in j["parts"]] == ["lungo_pezzo1.stl", "lungo_pezzo2.stl"]
        assert j["pins_stl_b64"]
        small = _stl(trimesh.creation.box((20, 20, 20)))
        assert c.post("/api/fdm/split/check", files={"file": ("p.stl", small)},
                      data={"machine_id": "bambu_lab_a1_mini"}).json()["fits"] is True


def test_api_scala_ingrandisci_e_dividi():
    """Dimensione scelta dall'utente (2026-12-07): un pezzo piccolo
    ingrandito che non sta più sul piatto si divide in pezzi."""
    small = _stl(trimesh.creation.box((60, 40, 20)))
    with TestClient(main.app) as c:
        chk = c.post("/api/fdm/split/check", files={"file": ("p.stl", small)},
                     data={"machine_id": "bambu_lab_a1_mini", "scale": "4"}).json()
        assert chk["size"] == [240.0, 160.0, 80.0] and chk["fits"] is False and chk["parts"] == 2
        r = c.post("/api/fdm/split", files={"file": ("p.stl", small)},
                   data={"machine_id": "bambu_lab_a1_mini", "scale": "4"})
        assert r.status_code == 200 and len(r.json()["parts"]) == 2
        r = c.post("/api/fdm/scale", files={"file": ("pezzo è.stl", small)}, data={"scale": "1.5"})
        assert r.status_code == 200
        assert 'filename="pezzo_150pct.stl"' in r.headers["content-disposition"]
        m = trimesh.load(io.BytesIO(r.content), file_type="stl")
        assert np.allclose(m.extents, (90, 60, 30))
        assert c.post("/api/fdm/scale", files={"file": ("p.stl", small)}, data={"scale": "50"}).status_code == 422
