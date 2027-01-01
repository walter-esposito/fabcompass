"""Progetto su più stampanti (2027-01-01): piatti di un .3mf letti uno per
uno, un file per piatto coi suoi colori, un lavoro per stampante."""

import io
import json
import re
import time
import zipfile

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from app import main
from app.services.fdm import colorsplit
from app.services.fdm import pipeline
from app.services.fdm import project_plates as P
from app.services.fdm.slicer import FdmSlicerError, is_orcaforge_3mf, project_filaments

NS = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"'
PROD = 'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'


def _mesh(w, d, h, paint=""):
    m = trimesh.creation.box((w, d, h))
    v = "".join(f'<vertex x="{a}" y="{b}" z="{c}"/>' for a, b, c in m.vertices)
    t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"{paint if i < 2 else ""}/>' for i, (a, b, c) in enumerate(m.faces))
    return f"<mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh>"


def _inst(oid, n=0):
    return (f'<model_instance><metadata key="object_id" value="{oid}"/>'
            f'<metadata key="instance_id" value="{n}"/></model_instance>')


def project(extra=None) -> bytes:
    """Come li scrive OrcaSlicer: piatto 1 = base (filamento 1) in due copie;
    piatto 2 = coperchio (filamento 1) dipinto col 4; piatto 3 = torre (3)."""
    sub = {"a": (1, _mesh(50, 40, 4)), "b": (3, _mesh(60, 30, 3, ' paint_color="1C"')), "c": (5, _mesh(20, 20, 80))}
    objs = "".join(f'<object id="{i}" type="model"><components><component p:path="/3D/Objects/{k}.model" '
                   f'objectid="{m}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/></components></object>'
                   for i, (k, (m, _x)) in zip((2, 4, 6), sub.items()))
    items = [(2, 60, 2), (4, 319, 1.5), (2, 120, 2), (6, 90, 40)]
    build = "".join(f'<item objectid="{o}" transform="1 0 0 0 1 0 0 0 1 {x} 90 {z}" printable="1"/>' for o, x, z in items)
    cfg = "<config>" + "".join(
        f'<object id="{i}"><metadata key="name" value="{n}"/><metadata key="extruder" value="{e}"/>'
        f'<metadata key="wall_loops" value="4"/><part id="{i - 1}" subtype="normal_part">'
        f'<metadata key="name" value="{n}"/></part></object>'
        for i, n, e in ((2, "base.stl", 1), (4, "coperchio", 1), (6, "torre", 3)))
    cfg += (f'<plate><metadata key="plater_id" value="1"/><metadata key="plater_name" value=""/>{_inst(2)}{_inst(2, 1)}</plate>'
            f'<plate><metadata key="plater_id" value="2"/><metadata key="plater_name" value="Viti &amp; co"/>{_inst(4)}</plate>'
            f'<plate><metadata key="plater_id" value="3"/></plate>'
            f'<plate><metadata key="plater_id" value="4"/>{_inst(6)}</plate></config>')
    files = {
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship '
                       'Target="/3D/3dmodel.model" Id="r" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        "3D/3dmodel.model": f'<model unit="millimeter" {NS} {PROD}><metadata name="Application">BambuStudio-02.08</metadata>'
                            f"<resources>{objs}</resources><build>{build}</build></model>",
        "Metadata/model_settings.config": cfg,
        "Metadata/project_settings.config": json.dumps({
            "printer_model": "Snapmaker U1", "filament_colour": ["#FFFFFF", "#FF0000", "#00AA00", "#0000FF"],
            "filament_type": ["PLA", "PLA", "PETG", "PLA"], "layer_height": "0.3"}),
        **{f"3D/Objects/{k}.model": f'<model unit="millimeter" {NS}><resources><object id="{m}" type="model">{x}</object>'
                                    f"</resources><build/></model>" for k, (m, x) in sub.items()},
        **(extra or {}),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue()


@pytest.fixture
def src(tmp_path):
    p = tmp_path / "progetto.3mf"
    p.write_bytes(project())
    return p


def _open(data, tmp_path):
    p = tmp_path / "piatto.3mf"
    p.write_bytes(data)
    return p, zipfile.ZipFile(io.BytesIO(data))


def test_piatti_del_progetto(src):
    ps = P.plates(src)
    assert [p["id"] for p in ps] == [1, 2, 4]           # quello vuoto non conta
    assert ps[0]["objects"] == [{"name": "base.stl", "count": 2}]
    assert ps[0]["size_mm"] == [110.0, 40.0, 4.0] and ps[0]["biggest_mm"] == [50.0, 40.0]
    assert ps[1]["name"] == "Viti & co"
    assert [f["n"] for f in ps[1]["filaments"]] == [1, 4]       # anche quello della pittura
    assert ps[2]["filaments"] == [{"n": 3, "color": "#00AA00", "type": "PETG"}]
    assert all(p["png"].startswith(b"\x89PNG") for p in ps)     # niente miniature nel file: disegnate
    assert P.count(src) == 3 and P.count(io.BytesIO(b"no")) == 1


def test_un_piatto_solo(src, tmp_path):
    p, z = _open(P.extract(src, 1), tmp_path)
    root = z.read("3D/3dmodel.model").decode()
    assert root.count("<item ") == 2 and root.count("<object ") == 1
    assert [n for n in z.namelist() if n.startswith("3D/Objects")] == ["3D/Objects/a.model"]
    cfg = z.read(P.MODEL_CFG).decode()
    assert cfg.count("<model_instance>") == 2 and 'key="instance_id" value="1"' in cfg
    assert 'key="wall_loops" value="4"' in cfg          # impostazione del singolo oggetto
    # disposto dallo slicer, coi soli colori del piatto e senza le
    # impostazioni della stampante di prima
    assert is_orcaforge_3mf(p) and P.count(p) == 1
    assert json.loads(z.read(P.PROJECT_CFG)) == {"filament_colour": ["#FFFFFF"]}


def test_filamenti_rinumerati(src, tmp_path):
    p, z = _open(P.extract(src, 4), tmp_path)
    assert [f["color"] for f in project_filaments(p)] == ["#00AA00"]
    assert 'key="extruder" value="1"' in z.read(P.MODEL_CFG).decode()
    p, z = _open(P.extract(src, 2), tmp_path)
    assert [f["color"] for f in project_filaments(p)] == ["#FFFFFF", "#0000FF"]
    assert set(re.findall(r'paint_color="(\w+)"', z.read("3D/Objects/b.model").decode())) == {"8"}   # 4 -> 2
    p, z = _open(P.extract(src, 2, one_color=True), tmp_path)
    assert len(project_filaments(p)) == 1 and 'paint_color="4"' in z.read("3D/Objects/b.model").decode()


def test_pittura_divisa_e_molti_filamenti():
    tri = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float)
    # lato diviso in 2, con i filamenti 1 e 20 (stato lungo)
    code = P._walk_paint("".join(reversed("14CF2")), None, None)
    before = [s for _t, s in colorsplit.decode_paint(tri, code)]
    assert sorted(before) == [1, 20]
    seen = set()
    new = P._walk_paint(code, {1: 20, 20: 2}, seen)
    after = colorsplit.decode_paint(tri, new)
    assert seen == {1, 20} and [s for _t, s in after] == [{1: 20, 20: 2}[s] for s in before]
    for (a, _s), (b, _q) in zip(colorsplit.decode_paint(tri, code), after):
        assert np.allclose(a, b)                        # stesse divisioni
    rotta = b'<triangle paint_color="3"/>'
    assert P.remap_paint(rotta, {1: 2}) == rotta and P.paint_states(rotta) == set()


def test_cambi_per_strato_del_solo_piatto(tmp_path):
    lc = ('<custom_gcodes_per_layer><plate><plate_info id="1"/><layer top_z="2" type="2" extruder="2" color="#FF0000"/>'
          '<layer top_z="3" type="1" extruder="1" color=""/></plate>'
          '<plate><plate_info id="2"/><layer top_z="1" type="2" extruder="3" color=""/></plate></custom_gcodes_per_layer>')
    src = tmp_path / "p.3mf"
    src.write_bytes(project({P.LAYER_GCODE: lc, "Metadata/layer_heights_profile.txt": "object_id=1|0;0.2"}))
    ps = P.plates(src)
    assert [f["n"] for f in ps[0]["filaments"]] == [1, 2] and ps[0]["lost"] == ["l'altezza strato variabile"]
    z = zipfile.ZipFile(io.BytesIO(P.extract(src, 1)))
    got = z.read(P.LAYER_GCODE).decode()
    assert got.count("<plate>") == 1 and got.count("<layer ") == 2
    assert "Metadata/layer_heights_profile.txt" not in z.namelist()
    uno = zipfile.ZipFile(io.BytesIO(P.extract(src, 1, one_color=True))).read(P.LAYER_GCODE).decode()
    assert 'type="2"' not in uno and 'type="1"' in uno      # le pause restano
    assert P.LAYER_GCODE not in zipfile.ZipFile(io.BytesIO(P.extract(src, 4))).namelist()


def test_file_che_non_vanno(tmp_path):
    p = tmp_path / "x.3mf"
    p.write_bytes(b"non e' uno zip")
    with pytest.raises(P.ProjectError):
        P.plates(p)
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("3D/3dmodel.model", "<model><resources/><build/></model>")
        z.writestr("Metadata/plate_1.gcode", "G1")
    with pytest.raises(P.ProjectError, match="già preparata"):
        P.plates(p)


def test_lavoro_normale_con_piu_piatti(src):
    """Le altre strade (ricerca, importa) spiegano cosa fare."""
    with pytest.raises(FdmSlicerError, match="3 piatti"):
        pipeline.generate(src, main.MACHINES["snapmaker_u1"])


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "PROJECT_DIR", tmp_path / "progetti")
    monkeypatch.setattr(main, "DESIGNS_DIR", tmp_path / "disegni")
    (tmp_path / "disegni").mkdir()
    done = []

    def gen(dest, machine, overrides=None):
        done.append((machine.id, dest, overrides))
        return {"gcode_path": str(dest), "preview": {"est_time_min": 5}}
    monkeypatch.setattr(main.fdm_pipeline, "generate", gen)
    with TestClient(main.app) as c:
        yield c, done


def _wait(c, jid):
    for _ in range(100):
        j = c.get(f"/api/fdm/jobs/{jid}").json()
        if j["status"] != "draft":
            return j
        time.sleep(0.02)
    raise AssertionError("lavoro non finito")


def test_ogni_piatto_alla_sua_stampante(api, monkeypatch):
    c, done = api
    monkeypatch.setattr(main, "_mixing_info", lambda m: {"available": m.id != "bambu_lab_a1_mini",
                                                         "tools": 1 if m.id == "bambu_lab_a1_mini" else 4})
    r = c.post("/api/fdm/project/open", files={"file": ("lampada.3mf", project())}).json()
    assert r["machine_id"] == "snapmaker_u1" and [p["id"] for p in r["plates"]] == [1, 2, 4]
    assert r["plates"][0]["png_b64"] and "png" not in r["plates"][0]
    assert not [f for f in main.PROJECT_DIR.iterdir() if f.name.startswith("arrivo")]

    def job(plate, mid, **kw):
        return c.post("/api/fdm/project/job", json={"file_id": r["file_id"], "name": "lampada.3mf",
                                                    "plate": plate, "machine_id": mid, **kw})
    for plate, mid in ((1, "snapmaker_u1"), (2, "any_cubic_kobra_x"), (4, "bambu_lab_a1_mini")):
        res = job(plate, mid)
        assert res.status_code == 202, res.text
        j = _wait(c, res.json()["id"])
        assert j["status"] == "ready" and j["machine_id"] == mid and j["name"].endswith(f"lampada_piatto_{plate}.3mf")
    assert [d[0] for d in done] == ["snapmaker_u1", "any_cubic_kobra_x", "bambu_lab_a1_mini"]
    # due colori su una stampante che ne ha uno: si dice, e si può fare in uno
    no = job(2, "bambu_lab_a1_mini")
    assert no.status_code == 422 and "2 colori" in no.json()["detail"]
    ok = job(2, "bambu_lab_a1_mini", one_color=True, supports="on", support_type="tree")
    _wait(c, ok.json()["id"])
    assert len(project_filaments(done[-1][1])) == 1 and done[-1][2]["support_type"] == "tree"
    assert job(9, "snapmaker_u1").status_code == 422
    assert job(1, "non_esiste").status_code == 404
    assert c.post("/api/fdm/project/job", json={"file_id": "../segreto.3mf", "machine_id": "snapmaker_u1"}).status_code == 404


def test_un_modello_solo_su_piu_stampanti(api):
    c, done = api
    stl = trimesh.creation.box((30, 20, 10)).export(file_type="stl")
    r = c.post("/api/fdm/project/open", files={"file": ("gancio.stl", stl)}).json()
    assert len(r["plates"]) == 1 and r["plates"][0]["size_mm"] == [30.0, 20.0, 10.0]
    for mid in ("snapmaker_u1", "bambu_lab_a1_mini"):
        j = c.post("/api/fdm/project/job", json={"file_id": r["file_id"], "name": "gancio.stl", "machine_id": mid}).json()
        assert _wait(c, j["id"])["status"] == "ready" and j["name"].endswith("gancio.stl")
    assert c.post("/api/fdm/project/open", files={"file": ("x.txt", b"ciao")}).status_code == 422


def test_info_dice_quanti_piatti():
    c = TestClient(main.app)
    assert c.post("/api/fdm/project-info", files={"file": ("p.3mf", project())}).json()["plates"] == 3
    assert c.post("/api/fdm/project-info", files={"file": ("p.stl", b"solid")}).json()["plates"] == 1
