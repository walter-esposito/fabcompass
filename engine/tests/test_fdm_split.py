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


# ------------------------------------------------ progetti .3mf (2026-12-07)

def _bambu_3mf(boxes, gcode_only=False, colors=1) -> bytes:
    """Progetto in stile Bambu Studio / MakerWorld: ogni oggetto in un file
    a parte (p:path), centrato sull'origine, messo sul piatto dal transform
    dell'item della build."""
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        objs, items, ms = [], [], []
        for n, (dims, pos) in enumerate([] if gcode_only else boxes, start=1):
            b = trimesh.creation.box(dims)
            v = "".join(f'<vertex x="{x}" y="{y}" z="{zz}"/>' for x, y, zz in b.vertices)
            t = "".join(f'<triangle v1="{a}" v2="{c}" v3="{d}"/>' for a, c, d in b.faces)
            z.writestr(f"3D/Objects/object_{n}.model", '<?xml version="1.0"?><model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" unit="millimeter">'
                       f'<resources><object id="{n}" type="model"><mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh></object></resources><build/></model>')
            objs.append(f'<object id="{100 + n}" type="model"><components><component p:path="/3D/Objects/object_{n}.model" objectid="{n}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/></components></object>')
            items.append(f'<item objectid="{100 + n}" transform="1 0 0 0 1 0 0 0 1 {pos[0]} {pos[1]} {dims[2] / 2}" printable="1"/>')
            ms.append(f'<object id="{100 + n}"><metadata key="extruder" value="{1 + (n - 1) % colors}"/></object>')
        z.writestr("3D/3dmodel.model", '<?xml version="1.0"?><model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
                   'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" unit="millimeter" requiredextensions="p">'
                   f'<resources>{"".join(objs)}</resources><build>{"".join(items)}</build></model>')
        z.writestr("Metadata/model_settings.config", f'<?xml version="1.0"?><config>{"".join(ms)}</config>')
        if gcode_only:
            z.writestr("Metadata/plate_1.gcode", "G28")
    return buf.getvalue()


def test_3mf_misure_e_ridimensiona_attorno_al_centro():
    data = _bambu_3mf([((40, 30, 20), (90, 90)), ((10, 10, 50), (150, 40))])
    items = S.load_items(data, "p.3mf")
    assert len(items) == 2
    c = S.check_items(items, BED)
    assert c["objects"] == 2 and c["fits"] and c["size"] == [10.0, 10.0, 50.0]
    big = S.load_items(S.scale_3mf(data, 2.0), "p.3mf")
    for a, b in zip(items, big):
        assert np.allclose(b.extents, a.extents * 2)
        # stesso centro sul piatto, sempre appoggiato
        assert np.allclose(b.bounds.mean(axis=0)[:2], a.bounds.mean(axis=0)[:2], atol=1e-6)
        assert b.bounds[0][2] == pytest.approx(0, abs=1e-6)


def test_3mf_un_oggetto_si_divide_piu_oggetti_no():
    one = _bambu_3mf([((300, 60, 40), (150, 90))])
    with TestClient(main.app) as c:
        r = c.post("/api/fdm/split", files={"file": ("progetto.3mf", one)},
                   data={"machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 200 and len(r.json()["parts"]) == 2
        two = _bambu_3mf([((300, 60, 40), (150, 90)), ((20, 20, 20), (30, 30))])
        r = c.post("/api/fdm/split", files={"file": ("progetto.3mf", two)},
                   data={"machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 422 and "2 oggetti" in r.json()["detail"]
        r = c.post("/api/fdm/scale", files={"file": ("pro getto.3mf", two)}, data={"scale": "0.5"})
        assert r.status_code == 200 and 'filename="pro_getto_50pct.3mf"' in r.headers["content-disposition"]
        assert len(S.load_items(r.content, "x.3mf")) == 2


def test_3mf_colori_persi_nella_divisione_avvisa():
    data = _bambu_3mf([((300, 60, 40), (150, 90)), ((300, 60, 40), (150, 90))], colors=2)
    assert S.is_multicolor_3mf(data)
    assert not S.is_multicolor_3mf(_bambu_3mf([((300, 60, 40), (150, 90))]))


def test_3mf_solo_gcode():
    data = _bambu_3mf([], gcode_only=True)
    with pytest.raises(S.SplitError, match="già preparato"):
        S.load_items(data, "p.3mf")
    with pytest.raises(S.SplitError, match="già preparato"):
        S.scale_3mf(data, 2)


def test_buchi_piccoli_chiusi_e_pezzi_sul_piatto():
    # modello scaricato con un triangolo mancante: prima "buchi o facce rovinate"
    b = trimesh.creation.box((300, 60, 40))
    broken = trimesh.Trimesh(vertices=b.vertices, faces=b.faces[1:], process=False)
    assert not broken.is_watertight
    r = S.split(broken, BED)
    parts = [trimesh.load(io.BytesIO(p["stl"]), file_type="stl") for p in r["parts"]]
    assert len(parts) == 2 and all(p.is_watertight for p in parts)
    for p in parts:
        # al centro del piatto e appoggiato (la CLI non sposta i pezzi lontani)
        assert p.bounds[0][2] == pytest.approx(0, abs=1e-6)
        assert np.allclose(p.bounds.mean(axis=0)[:2], [BED[0] / 2, BED[1] / 2], atol=1e-6)


def test_3mf_parti_che_si_toccano_e_modificatori():
    # oggetto a due colori: due parti che si toccano (insieme non fanno un
    # solido chiuso) + un modificatore che non e' materiale
    import zipfile

    def mesh_xml(m, oid):
        v = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in m.vertices)
        t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in m.faces)
        return f'<object id="{oid}" type="model"><mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh></object>'

    a = trimesh.creation.box((150, 60, 40)).apply_translation((-75, 0, 0))
    b = trimesh.creation.box((150, 60, 40)).apply_translation((75, 0, 0))
    mod = trimesh.creation.box((500, 500, 500))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("3D/Objects/object_1.model", '<?xml version="1.0"?><model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
                   + mesh_xml(a, 1) + mesh_xml(b, 2) + mesh_xml(mod, 3) + "</resources><build/></model>")
        comps = "".join(f'<component p:path="/3D/Objects/object_1.model" objectid="{i}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>' for i in (1, 2, 3))
        z.writestr("3D/3dmodel.model", '<?xml version="1.0"?><model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
                   'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"><resources>'
                   f'<object id="9" type="model"><components>{comps}</components></object></resources>'
                   '<build><item objectid="9" transform="1 0 0 0 1 0 0 0 1 100 100 20"/></build></model>')
        z.writestr("Metadata/model_settings.config", '<?xml version="1.0"?><config><object id="9">'
                   '<part id="1" subtype="normal_part"><metadata key="extruder" value="1"/></part>'
                   '<part id="2" subtype="normal_part"><metadata key="extruder" value="2"/></part>'
                   '<part id="3" subtype="modifier_part"></part></object></config>')
    data = buf.getvalue()
    items = S.load_items(data, "p.3mf")
    assert len(items) == 1 and np.allclose(items[0].extents, (300, 60, 40))
    r = S.split(items[0], BED)
    parts = [trimesh.load(io.BytesIO(p["stl"]), file_type="stl") for p in r["parts"]]
    assert len(parts) == 2 and all(p.is_watertight for p in parts) and r["pins"] >= 1


# ------------------------------------------------ come unire i pezzi (2026-12-07)

def _placed(r):
    """I pezzi rimessi al loro posto (sono spostati al centro del piatto)."""
    out = []
    for p in r["parts"]:
        m = trimesh.load(io.BytesIO(p["stl"]), file_type="stl")
        m.apply_translation(-np.array(p["shift"]))
        out.append(m)
    return out


def _overlap(a, b, d):
    import manifold3d as mf

    def M(m):
        return mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                                   tri_verts=np.asarray(m.faces, np.uint32)))
    return (M(a).translate(tuple(d)) ^ M(b)).volume()


def test_coda_di_rondine_scorre_dall_alto_e_tiene_di_lato():
    r = S.split(trimesh.creation.box((300, 60, 40)), BED, joint="dovetail")
    a, b = _placed(r)
    assert r["dovetails"] >= 1 and r["pins"] == 0 and a.is_watertight and b.is_watertight
    assert _overlap(a, b, (0, 0, 0)) < 0.01                       # c'e' il gioco
    for dz in (-30, -5, 5, 30):                                    # scorre in verticale
        assert _overlap(a, b, (0, 0, dz)) < 0.01
    assert _overlap(a, b, (-1.0, 0, 0)) > 5                        # tirando di lato si blocca


def test_coda_di_rondine_tagli_orizzontali_con_perni():
    r = S.split(trimesh.creation.cylinder(150, 300, sections=64), BED, joint="dovetail")
    assert r["dovetails"] >= 8 and r["pins"] >= 4
    assert any("orizzontali" in n for n in r["notes"])
    assert all(p.is_watertight for p in _placed(r))


def test_viti_con_inserti_in_tasca_sotto():
    box = trimesh.creation.box((300, 60, 40))
    r = S.split(box, BED, joint="inserts")
    a, b = _placed(r)
    assert r["inserts"] == 2 and r["screws"] == {16: 2} and r["screws_from_below"] == 2 and r["pins"] == 0
    assert a.is_watertight and b.is_watertight
    # le tasche si aprono sulla faccia di sotto: il primo mm del pezzo ha
    # due buchi da 8 x 14 mm
    import manifold3d as mf
    missings = []
    for m in (a, b):
        lo, hi = m.bounds
        slab = mf.Manifold.cube((float(hi[0] - lo[0]), float(hi[1] - lo[1]), 1.0)).translate((float(lo[0]), float(lo[1]), float(lo[2])))
        M = mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32), tri_verts=np.asarray(m.faces, np.uint32)))
        missings.append(slab.volume() - (slab ^ M).volume())
    assert sorted(missings)[0] == pytest.approx(0, abs=1)
    assert sorted(missings)[1] == pytest.approx(2 * S.POCKET_W * S.POCKET_LEN, rel=0.05)
    assert sum(1 for m in (a, b) if m.volume < box.volume / 2 - 500) == 1


def test_viti_strati_simmetrici():
    # 2x2x2: le tasche dei pezzi di sopra restano nei pezzi di sopra
    r = S.split(trimesh.creation.cylinder(150, 300, sections=64), BED, joint="inserts")
    ps = list(zip([p["name"] for p in r["parts"]], _placed(r)))
    low = sum(m.volume for n, m in ps if "sotto" in n)
    up = sum(m.volume for n, m in ps if "sopra" in n)
    assert r["inserts"] >= 8 and abs(low - up) < 50


def test_api_giunzioni():
    big = _stl(trimesh.creation.box((300, 60, 40)))
    with TestClient(main.app) as c:
        r = c.post("/api/fdm/split", files={"file": ("b.stl", big)},
                   data={"machine_id": "bambu_lab_a1_mini", "joint": "inserts"}).json()
        assert r["joint"] == "inserts" and r["screws"] == {"16": 2} and r["pins_stl_b64"] is None
        r = c.post("/api/fdm/split", files={"file": ("b.stl", big)},
                   data={"machine_id": "bambu_lab_a1_mini", "joint": "boh"})
        assert r.status_code == 422
