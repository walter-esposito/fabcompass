"""Parti sospese senza supporti: analisi del modello e GET /checks."""

import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.fdm import overhangs as oh


def _box(x0, y0, z0, x1, y1, z1):
    """12 triangoli di un parallelepipedo, normali verso l'esterno."""
    v = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
         (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return v[np.array(f)]


def test_cubo_non_ha_parti_sospese():
    r = oh.analyze_triangles(_box(0, 0, 0, 20, 20, 20))
    assert not r["needs_support"] and r["area_mm2"] == 0 and r["height_mm"] == 20


def test_fungo_cappello_sospeso():
    fungo = np.concatenate([_box(8, 8, 0, 12, 12, 10), _box(0, 0, 10, 20, 20, 13)])
    r = oh.analyze_triangles(fungo)
    assert r["needs_support"]
    assert r["area_mm2"] == 400.0  # sotto del cappello
    assert r["from_mm"] == 10.0 and r["to_mm"] == 10.0 and r["height_mm"] == 13.0


def test_rilievo_appoggiato_sulla_base_non_e_sospeso():
    """Scritte/QR come parte separata sopra una base: la loro faccia
    inferiore poggia sulla faccia superiore della base, non nel vuoto."""
    base = _box(0, 0, 0, 40, 40, 3)
    rilievi = np.concatenate([_box(5 + 4 * i, 10, 3, 7 + 4 * i, 30, 4)
                              for i in range(8)])
    r = oh.analyze_triangles(np.concatenate([base, rilievi]))
    assert not r["needs_support"] and r["area_mm2"] == 0


def test_rilievo_fuori_dalla_base_resta_sospeso():
    base = _box(0, 0, 0, 10, 10, 3)
    sporgente = _box(20, 0, 3, 40, 20, 4)  # stessa quota ma nel vuoto
    assert oh.analyze_triangles(np.concatenate([base, sporgente]))["needs_support"]


def test_dettaglio_minuscolo_trascurato():
    pezzo = np.concatenate([_box(0, 0, 0, 20, 20, 20), _box(20, 0, 10, 21, 1, 11)])
    assert not oh.analyze_triangles(pezzo)["needs_support"]


def test_parete_inclinata_sopra_la_soglia_non_conta():
    # faccia a 60 gradi dall'orizzontale rivolta in basso: si stampa senza supporti
    a, b, c = [0, 0, 5], [10, 0, 5], [0, 5 * np.tan(np.radians(30)), 10]
    tri = np.array([[a, c, b]], float)
    floor = _box(0, 0, 0, 1, 1, 1)
    r = oh.analyze_triangles(np.concatenate([tri, floor]), threshold_deg=30)
    assert r["area_mm2"] == 0


def _write_3mf(path, scale):
    obj = ('<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
           '<object id="1" type="model"><mesh><vertices>'
           + "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>'
                     for x, y, z in [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)])
           + '</vertices><triangles><triangle v1="0" v2="2" v3="1"/><triangle v1="0" v2="1" v3="3"/>'
           '<triangle v1="0" v2="3" v3="2"/><triangle v1="1" v2="2" v3="3"/></triangles></mesh></object>'
           '</resources></model>')
    root = ('<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
            'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"><resources>'
            '<object id="2" type="model"><components>'
            '<component p:path="/3D/Objects/o.model" objectid="1" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>'
            f'</components></object></resources><build><item objectid="2" '
            f'transform="{scale} 0 0 0 {scale} 0 0 0 {scale} 100 100 5"/></build></model>')
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", root)
        z.writestr("3D/Objects/o.model", obj)


def test_3mf_con_componenti_e_scala(tmp_path):
    p = tmp_path / "t.3mf"
    _write_3mf(p, 0.2)
    tris = oh.load_triangles(p)
    assert tris.shape == (4, 3, 3)
    assert np.allclose(tris[:, :, 2].min(), 5) and np.allclose(tris[:, :, 2].max(), 7)
    assert np.allclose(tris[:, :, 0].max(), 102)


def test_check_supports_attivi_salta_l_analisi(tmp_path):
    r = oh.check_supports(tmp_path / "inesistente.stl", {"enable_support": "1"})
    assert r == {"supports_enabled": True, "overhangs": None}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    gcode = tmp_path / "gcode" / "fake.gcode"

    def fake_generate(dest, machine, *args, **kwargs):
        gcode.write_text("G28\n; enable_support = 0\n; support_threshold_angle = 0\n",
                         encoding="utf-8")
        return {"gcode_path": str(gcode), "preview": {"paths": [], "layers": []}}

    monkeypatch.setattr(main_mod.fdm_pipeline, "generate", fake_generate)
    with TestClient(main_mod.app) as c:
        yield c


def _stl(tris):
    out = ["solid t"]
    for t in tris:
        out.append(" facet normal 0 0 0\n  outer loop")
        out += [f"   vertex {x} {y} {z}" for x, y, z in t]
        out.append("  endloop\n endfacet")
    out.append("endsolid t")
    return "\n".join(out).encode()


def test_endpoint_checks_fungo_senza_supporti(client):
    pytest.importorskip("trimesh")  # dipendenza opzionale: STL passa da trimesh
    fungo = np.concatenate([_box(8, 8, 0, 12, 12, 10), _box(0, 0, 10, 20, 20, 13)])
    job = client.post("/api/fdm/jobs", files={"file": ("fungo.stl", _stl(fungo), "model/stl")}).json()
    # preparazione in background (202): con la suite lenta il controllo
    # partiva prima del G-code e rispondeva 404 (test intermittente)
    import time
    for _ in range(100):
        if client.get(f"/api/fdm/jobs/{job['id']}").json().get("status") != "draft":
            break
        time.sleep(0.05)
    r = client.get(f"/api/fdm/jobs/{job['id']}/checks")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["supports_enabled"] is False
    assert body["overhangs"]["needs_support"] is True
    assert body["overhangs"]["threshold_deg"] == 30.0  # 0 = automatico
