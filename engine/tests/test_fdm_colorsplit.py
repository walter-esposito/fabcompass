"""Un colore per pezzo (services/fdm/colorsplit.py, 2026-12-09)."""

import io

import pytest
import trimesh

from app.services.fdm import color_export, colorsplit as cs
from app.services.fdm import split as sp

BED = (180.0, 180.0, 180.0)


def _box(size, at):
    b = trimesh.creation.box(extents=size)
    b.apply_translation([at[i] + size[i] / 2 for i in range(3)])
    return b


def _project(parts, colors):
    """3MF come quelli di Bambu Studio/OrcaSlicer: un oggetto, una parte per colore."""
    objs = [(f"p{i}", mat, b.vertices.tolist(), b.faces.tolist()) for i, (b, mat) in enumerate(parts)]
    return color_export.write_3mf(objs, colors, assembly_name="prova")


def _solids(res):
    return {a["ext"]: sp._to_manifold(trimesh.load(io.BytesIO(a["stl"]), file_type="stl"))
            for a in res["assembled"]}


def _run(parts, colors):
    data = _project(parts, colors)
    bodies, cols, painted = cs.load([(data, "prova.3mf")])
    return cs.build(bodies, cols, BED, painted=painted), bodies, cols


def test_legge_le_parti_con_il_loro_colore():
    data = _project([(_box((40, 20, 4), (0, 0, 0)), 0), (_box((10, 10, 2), (5, 5, 3)), 1)],
                    {0: "#FFFFFF", 1: "#000000"})
    bodies, cols, painted = cs.load([(data, "prova.3mf")])
    assert sorted(e for _m, e in bodies) == [1, 2]
    assert cols[1] == "#FFFFFF" and cols[2] == "#000000"
    assert painted["any"] is False and not painted["inlays"]


def test_scritte_incassate_entrano_a_pressione_e_il_puntino_resta_della_base():
    base = _box((60, 30, 4), (0, 0, 0))
    a = _box((10, 12, 2), (8, 8, 3))          # affondata 1 mm nella base
    b = _box((10, 12, 2), (30, 8, 3))
    dot = _box((1.5, 1.5, 1.0), (50, 20, 3.5))  # troppo piccolo da maneggiare
    res, _b, _c = _run([(base, 0), (a, 1), (b, 1), (dot, 1)], {0: "#FFFFFF", 1: "#111111"})

    names = {c["ext"]: c for c in res["colors"]}
    assert set(names) == {1, 2}
    assert names[1]["name"] == "bianco" and names[2]["name"] == "nero"
    assert names[2]["pieces"] == 2                       # le due scritte, non il puntino
    assert any(n["code"] == "small" and n["piece"] == 2 and n["into"] == 1 for n in res["notes"])
    assert {"piece": 2, "into": 1, "how": "press"} in res["joints"]
    step = next(s for s in res["steps"] if s["piece"] == 2)
    assert step["how"] == "press" and step["from"] == "alto"

    s = _solids(res)
    assert (s[1] ^ s[2]).volume() < 0.01                 # i pezzi non si compenetrano
    hole = 60 * 30 * 4 - s[1].volume()
    assert hole > 2 * 10 * 12 * 1.0                      # sede profonda 1 mm (piu' il gioco)


def test_blocchi_impilati_hanno_tenone_e_sede():
    low = _box((20, 20, 6), (0, 0, 0))
    up = _box((20, 20, 6), (0, 0, 6))
    res, _b, _c = _run([(low, 0), (up, 1)], {0: "#FFFFFF", 1: "#C8201E"})
    assert {"piece": 2, "into": 1, "how": "tenon"} in res["joints"]
    s = _solids(res)
    assert (s[1] ^ s[2]).volume() < 0.01
    b1, b2 = s[1].bounding_box(), s[2].bounding_box()
    # tenone sotto il pezzo di sopra (2 mm) oppure sopra quello di sotto
    assert b2[2] < 6 - 0.5 or b1[5] > 6 + 0.5
    # il tenone e' rientrato di WALL: le pareti esterne restano intere
    assert s[1].volume() + s[2].volume() < 20 * 20 * 12
    assert res["steps"][0]["how"] == "base"
    assert res["steps"][1]["how"] == "tenon"


def test_fianco_a_fianco_si_incollano():
    a = _box((20, 20, 10), (0, 0, 0))
    b = _box((15, 20, 10), (20, 0, 0))
    res, _b, _c = _run([(a, 0), (b, 1)], {0: "#FFFFFF", 1: "#2E9A48"})
    assert any(n["code"] == "glue" for n in res["notes"])
    assert res["steps"][1]["how"] == "glue"


def test_un_colore_solo_non_si_divide():
    data = _project([(_box((20, 20, 5), (0, 0, 0)), 0)], {0: "#FFFFFF"})
    bodies, cols, painted = cs.load([(data, "prova.3mf")])
    with pytest.raises(cs.ColorSplitError, match="un colore solo"):
        cs.build(bodies, cols, BED)


def test_piatti_stl_e_pezzo_troppo_grande():
    base = _box((60, 30, 4), (0, 0, 0))
    a = _box((10, 12, 2), (8, 8, 3))
    res, bodies, cols = _run([(base, 0), (a, 1)], {0: "#FFFFFF", 1: "#111111"})
    for c in res["colors"]:
        for stl in c["plates"]:
            m = trimesh.load(io.BytesIO(stl), file_type="stl")
            assert m.bounds[0][2] == pytest.approx(0.0, abs=1e-3)   # appoggiato sul piatto
    with pytest.raises(cs.ColorSplitError, match="non sta sul piatto"):
        cs.build(bodies, cols, (50.0, 50.0, 50.0))


def test_piu_stl_un_file_per_colore():
    a = _box((20, 20, 6), (0, 0, 0)).export(file_type="stl")
    b = _box((20, 20, 6), (0, 0, 6)).export(file_type="stl")
    bodies, cols, painted = cs.load([(a, "sotto.stl"), (b, "sopra.stl")])
    assert sorted(e for _m, e in bodies) == [1, 2] and len(cols) == 2
    res = cs.build(bodies, cols, BED)
    assert len(res["colors"]) == 2


def test_nome_del_colore():
    assert cs.color_name("#FFFFFF") == "bianco"
    assert cs.color_name("#0A0A0A") == "nero"
    assert cs.color_name("#D02020") == "rosso"


def test_api_anteprima_e_lavoro():
    from fastapi.testclient import TestClient

    from app import main

    data = _project([(_box((40, 20, 4), (0, 0, 0)), 0), (_box((10, 10, 2), (5, 5, 3)), 1)],
                    {0: "#FFFFFF", 1: "#111111"})
    with TestClient(main.app) as client:
        r = client.post("/api/fdm/colorsplit/preview", data={"machine_id": "bambu_lab_a1_mini"},
                        files=[("files", ("insegna.3mf", data, "model/3mf"))])
        assert r.status_code == 200, r.text
        j = r.json()
        assert [c["name"] for c in j["colors"]] == ["bianco", "nero"]
        assert j["colors"][0]["plates"][0]["filename"] == "insegna_bianco.stl"
        assert len(j["assembled"]) == 2 and j["steps"][0]["how"] == "base"
        # stampante sconosciuta, divisione dimenticata, piatto inesistente
        assert client.post("/api/fdm/colorsplit/preview", data={"machine_id": "nope"},
                           files=[("files", ("x.3mf", data, "model/3mf"))]).status_code == 404
        assert client.post("/api/fdm/colorsplit/job", json={"id": "zzz", "ext": 1,
                                                           "machine_id": "bambu_lab_a1_mini"}).status_code == 410
        assert client.post("/api/fdm/colorsplit/job", json={"id": j["id"], "ext": 9,
                                                           "machine_id": "bambu_lab_a1_mini"}).status_code == 404
        one = _project([(_box((20, 20, 5), (0, 0, 0)), 0)], {0: "#FFFFFF"})
        r = client.post("/api/fdm/colorsplit/preview", data={"machine_id": "bambu_lab_a1_mini"},
                        files=[("files", ("uno.3mf", one, "model/3mf"))])
        assert r.status_code == 422 and "un colore solo" in r.json()["detail"]
        r = client.get("/api/fdm/colorsplit/sample")
        assert r.status_code == 200 and r.content[:2] == b"PK"


def test_esempio_targhetta_mostra_tutti_e_due_gli_incastri():
    bodies, cols, _p = cs.load([(cs.sample(), "targhetta.3mf")])
    res = cs.build(bodies, cols, BED)
    assert [c["name"] for c in res["colors"]] == ["bianco", "nero", "rosso"]
    assert {"piece": 2, "into": 1, "how": "press"} in res["joints"]    # cuore nella base
    assert {"piece": 3, "into": 1, "how": "tenon"} in res["joints"]    # cornice sopra
    assert res["notes"] == []


# ------------------------------------------------------------ fase 2a: colori dipinti

def _painted_project(mesh, paint_of_face, colors=("#FFFFFF", "#000000")):
    """3MF con la pittura di Bambu Studio sui triangoli (attributo paint_color)."""
    import re
    import zipfile

    data = color_export.write_3mf([("pezzo", 0, mesh.vertices.tolist(), mesh.faces.tolist())],
                                  {i: c for i, c in enumerate(colors)}, assembly_name="prova")
    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename.endswith(".model") and b"<triangle " in raw:
                txt = raw.decode("utf-8")
                k = iter(range(len(mesh.faces)))

                def add(m):
                    code = paint_of_face(next(k))
                    return m.group(0) if not code else m.group(0).replace("<triangle ", f'<triangle paint_color="{code}" ')
                raw = re.sub(r"<triangle [^>]*>", add, txt).encode("utf-8")
            zout.writestr(item, raw)
    return out.getvalue()


def _fine_box(size, at, n=3):
    b = _box(size, at)
    for _ in range(n):
        b = b.subdivide()
    return b


def test_decodifica_della_pittura():
    import numpy as np

    tri = np.array([[0.0, 0, 0], [8, 0, 0], [0, 8, 0]])
    assert [s for _t, s in cs.decode_paint(tri, "8")] == [2]
    assert [s for _t, s in cs.decode_paint(tri, "0C")] == [3]
    assert [s for _t, s in cs.decode_paint(tri, "3C")] == [6]
    # diviso in quattro (letto dall'ultimo carattere): figli dall'ultimo al primo
    leaves = cs.decode_paint(tri, "48883")
    assert len(leaves) == 4
    corner = [t for t, s in leaves if s == 1]
    assert len(corner) == 1 and any(np.allclose(v, tri[0]) for v in corner[0])
    # una stringa vera (fischietto di MakerWorld): le foglie coprono il triangolo
    code = "000088838808308003388083880830800033008003003388083880830800033880838808308000330800030003300080030030033"
    leaves = cs.decode_paint(tri, code)
    area = sum(np.linalg.norm(np.cross(t[1] - t[0], t[2] - t[0])) / 2 for t, _s in leaves)
    assert len(leaves) > 10 and abs(area - 32.0) < 1e-6
    assert cs.decode_paint(tri, "3") == []          # troncata: niente pittura, come PrusaSlicer


def test_colore_dipinto_su_una_faccia_piatta_diventa_una_piastrina():
    plate = _fine_box((40, 40, 5), (0, 0, 0))
    t = plate.triangles
    top = plate.face_normals[:, 2] > 0.99
    inside = ((abs(t[:, :, 0] - 20) <= 10.01) & (abs(t[:, :, 1] - 20) <= 10.01)).all(axis=1)
    data = _painted_project(plate, lambda i: "8" if top[i] and inside[i] else None)
    bodies, cols, info = cs.load([(data, "prova.3mf")])
    assert info["any"] and info["inlays"] == {2}
    res = cs.build(bodies, cols, BED, painted=info)
    assert res["joints"] == [{"piece": 2, "into": 1, "how": "press"}]
    assert res["steps"][1]["from"] == "alto"
    assert any(n["code"] == "inlay" for n in res["notes"])
    sol = _solids(res)
    # piastrina 2 mm sotto la faccia, a filo; nel pezzo bianco la sede (col gioco)
    b = sol[2].bounding_box()
    assert abs(b[5] - 5.0) < 1e-3 and abs(b[2] - 3.0) < 1e-3
    assert 19.9 < b[3] - b[0] < 20.1
    assert sol[1].volume() < 40 * 40 * 5 - (b[3] - b[0]) * (b[4] - b[1]) * 2
    assert len(sol[1].decompose()) == 1


def test_fascia_dipinta_attorno_diventa_una_fetta_con_i_denti():
    cyl = trimesh.creation.cylinder(radius=10, height=20, sections=48)
    cyl.apply_translation((0, 0, 10))
    for _ in range(3):
        cyl = cyl.subdivide()
    side = abs(cyl.face_normals[:, 2]) < 0.1
    band = (cyl.triangles_center[:, 2] > 8) & (cyl.triangles_center[:, 2] < 12)
    data = _painted_project(cyl, lambda i: "8" if side[i] and band[i] else None)
    bodies, cols, info = cs.load([(data, "prova.3mf")])
    assert info["layers"] and not info["inlays"] and not info["left"]
    res = cs.build(bodies, cols, BED, painted=info)
    sol = _solids(res)
    # fetta nera fra 7,5 e 12,5 (le file di triangoli dipinte) + il suo dente
    b = sol[2].bounding_box()
    assert abs(b[5] - 12.5) < 1e-3 and b[2] < 7.5
    assert len(sol[1].decompose()) == 2          # bianco sotto e sopra
    assert {(j["piece"], j["into"]) for j in res["joints"] if j["how"] == "tenon"} == {(1, 2), (2, 1)}
    assert any(n["code"] == "layers" for n in res["notes"])


def test_faccia_dipinta_tutta_diventa_uno_strato():
    plate = _fine_box((40, 30, 4), (0, 0, 0))
    bottom = plate.face_normals[:, 2] < -0.99
    data = _painted_project(plate, lambda i: "8" if bottom[i] else None)
    bodies, cols, info = cs.load([(data, "prova.3mf")])
    assert info["layers"]
    res = cs.build(bodies, cols, BED, painted=info)
    sol = _solids(res)
    b = sol[2].bounding_box()
    assert abs(b[2]) < 1e-3 and b[5] < 4.0       # lo strato e' sotto
    assert sol[1].bounding_box()[2] > 0.5         # il resto ci appoggia sopra
    assert res["joints"] and res["joints"][0]["how"] in ("tenon", "glue")


def test_pittura_su_superficie_curva_resta_in_nota():
    ball = trimesh.creation.icosphere(subdivisions=4, radius=12)
    ball.apply_translation((0, 0, 12))
    spot = ball.triangles_center[:, 0] > 9
    data = _painted_project(ball, lambda i: "8" if spot[i] else None)
    bodies, cols, info = cs.load([(data, "prova.3mf")])
    assert info["any"] and not info["inlays"] and not info["layers"] and info["left"].get(2, 0) > 50
    with pytest.raises(cs.ColorSplitError, match="superfici curve"):
        cs.build(bodies, cols, BED, painted=info)


def test_il_gioco_segue_la_prova_degli_incastri():
    assert cs.fit_clear(0.0) == cs.CLEAR
    assert cs.fit_clear(-0.1) == pytest.approx(cs.CLEAR / 2)
    assert cs.fit_clear(0.2) == pytest.approx(cs.CLEAR * 2)
    assert cs.fit_clear(-0.5) == 0.05


# ---------------------------------------- piatti con più colori (2026-12-10)

def _fake_res(spec):
    """spec: [(ext, hex, [(w, d, h), ...])] -> risultato come quello di build."""
    cols = []
    for ext, hexc, boxes in spec:
        parts = [cs._orient(_box(b, (0, 0, 0))) for b in boxes]
        cols.append({"ext": ext, "hex": hexc, "parts": parts})
    return {"colors": cols}


def _gap(a, b):
    """Distanza fra i rettangoli di due gruppi sul piatto."""
    dx = max(b.bounds[0][0] - a.bounds[1][0], a.bounds[0][0] - b.bounds[1][0], 0)
    dy = max(b.bounds[0][1] - a.bounds[1][1], a.bounds[0][1] - b.bounds[1][1], 0)
    return max(dx, dy)


def test_piatti_misti_un_oggetto_alla_volta_distanziati_e_un_gruppo_per_colore():
    res = _fake_res([(1, "#FF0000", [(20, 20, 10), (15, 15, 10)]),
                     (2, "#00FF00", [(20, 20, 10)]),
                     (3, "#0000FF", [(25, 15, 10)])])
    plates = cs.mixed_plates(res, (270, 270), "oggetti", 4, 72.5, 27.5)
    assert len(plates) == 1
    pl = plates[0]
    # un gruppo per colore: un solo cambio filamento per colore
    assert sorted(e for e, _ in pl["groups"]) == [1, 2, 3] and sorted(pl["colors"]) == [1, 2, 3]
    gs = [g for _, g in pl["groups"]]
    for i in range(len(gs)):
        for j in range(i + 1, len(gs)):
            assert _gap(gs[i], gs[j]) >= 72.5
    data = cs.mixed_3mf(pl, {1: "#FF0000", 2: "#00FF00", 3: "#0000FF"})
    import zipfile
    ms = zipfile.ZipFile(io.BytesIO(data)).read("Metadata/model_settings.config").decode()
    assert ms.count('key="extruder" value="1"') and ms.count('key="extruder" value="3"')


def test_piatti_misti_limite_testine_e_pezzi_alti():
    spec = [(1, "#FF0000", [(50, 50, 40)]), (2, "#00FF00", [(50, 50, 40)]), (3, "#0000FF", [(20, 20, 5)])]
    # oggetto per oggetto: solo l'ultimo può superare la barra (27,5 mm)
    plates = cs.mixed_plates(_fake_res(spec), (270, 270), "oggetti", 4, 72.5, 27.5)
    assert len(plates) == 2
    for pl in plates:
        tall = [e for e, g in pl["groups"] if g.extents[2] > 27]
        assert len(tall) <= 1
        if tall:
            assert pl["colors"][-1] == tall[0] and pl["tall"]
    # strato per strato: l'altezza non conta, ma al massimo 2 colori per piatto
    plates = cs.mixed_plates(_fake_res(spec), (270, 270), "strati", 2, 72.5, 27.5)
    assert all(len(pl["colors"]) <= 2 for pl in plates) and len(plates) == 2
    for pl in plates:
        gs = [g for _, g in pl["groups"]]
        assert all(_gap(a, b) >= cs.GAP - 0.01 for i, a in enumerate(gs) for b in gs[i + 1:])
    with pytest.raises(cs.ColorSplitError):
        cs.mixed_plates(_fake_res(spec), (270, 270), "boh", 4, 72.5, 27.5)


def test_api_piatti_misti_solo_sulle_multicolore(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    data = _project([(_box((40, 20, 4), (0, 0, 0)), 0), (_box((10, 10, 2), (5, 5, 3)), 1)],
                    {0: "#FFFFFF", 1: "#111111"})
    info = {"available": True, "tools": 4, "toolchanger": False}
    monkeypatch.setattr(main, "_mixing_info", lambda m: info)
    monkeypatch.setattr(main, "_seq_clearance", lambda m: (73.0, 25.0))
    with TestClient(main.app) as client:
        def preview():
            r = client.post("/api/fdm/colorsplit/preview", data={"machine_id": "bambu_lab_a1_mini"},
                            files=[("files", ("insegna.3mf", data, "model/3mf"))])
            assert r.status_code == 200, r.text
            return r.json()
        # AMS (un ugello): solo un oggetto alla volta, mai strato per strato
        j = preview()
        assert j["mix"] == {"tools": 4, "toolchanger": False} and list(j["mixed"]) == ["oggetti"]
        assert j["mixed"]["oggetti"][0]["groups"][0]["stl_b64"]
        r = client.post("/api/fdm/colorsplit/job", json={"id": j["id"], "mode": "strati",
                                                         "machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 422
        assert client.post("/api/fdm/colorsplit/job", json={"id": j["id"], "mode": "oggetti", "plate": 5,
                                                            "machine_id": "bambu_lab_a1_mini"}).status_code == 404
        # cambio testina: anche strato per strato
        info.update(toolchanger=True)
        assert sorted(preview()["mixed"]) == ["oggetti", "strati"]
        # un colore solo: niente piatti misti
        info.update(available=False, tools=1)
        assert preview()["mixed"] == {}
