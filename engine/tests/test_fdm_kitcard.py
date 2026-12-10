"""Kit card da montare (services/fdm/kitcard.py)."""

import io

import pytest
import trimesh
from fastapi.testclient import TestClient

from app import main
from app.services.fdm import kitcard as K


@pytest.mark.parametrize("model", list(K.MODELS))
def test_card_fits_a1_mini_and_is_one_piece(model):
    r = K.build(model, 1.0, (180.0, 180.0))
    m = trimesh.load(io.BytesIO(r["stl"]), file_type="stl")
    assert m.is_watertight
    assert len(m.split(only_watertight=False)) == 1        # la carta e' un pezzo solo
    assert m.extents[0] <= 170 and m.extents[1] <= 170
    assert m.bounds[0][2] == pytest.approx(0.0)
    assert m.extents[2] == pytest.approx(K.FRAME_H + K.EMBOSS, abs=0.01) or m.extents[2] == pytest.approx(K.T)
    # numeri 1..n, istruzioni con i numeri dei pezzi, nessun segnaposto rimasto
    assert [p["n"] for p in r["parts"]] == list(range(1, len(r["parts"]) + 1))
    assert r["steps"] and all("{" not in st for st in r["steps"])
    assert any("(" in st for st in r["steps"])


def test_copies_get_their_own_numbers():
    r = K.build("auto")
    names = [p["name"] for p in r["parts"]]
    assert names.count("ruota") == 4 and names.count("asse") == 2
    assert "ruota (" in " ".join(r["steps"])


def test_slots_match_the_thickness():
    # fessure a croce larghe T + gioco: l'albero B entra nell'albero A
    a, b = K._tree(1.0)
    ca, cb = K._section(a), K._section(b)
    full = K._section(K.Part("x", a.outline))
    assert full.area() - ca.area() > (K.T + K.CLEAR) * 40 * 0.9
    assert full.area() - cb.area() > (K.T + K.CLEAR) * 20 * 0.5


def test_too_big_or_unknown():
    with pytest.raises(K.KitCardError):
        K.build("albero", 2.0, (180.0, 180.0))
    with pytest.raises(K.KitCardError):
        K.build("drago")
    with pytest.raises(K.KitCardError):
        K.build("albero", 0.3)


def test_bigger_bed_allows_bigger_card():
    r = K.build("dinosauro", 1.4, (300.0, 300.0))
    assert r["size"][0] > 170


def test_api_models_and_preview():
    with TestClient(main.app) as client:
        ms = client.get("/api/fdm/kitcard/models").json()
        assert {m["id"] for m in ms} == set(K.MODELS)
        r = client.post("/api/fdm/kitcard/preview",
                        json={"model": "aereo", "scale": 1.0, "machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 200
        d = r.json()
        assert d["stl_b64"] and d["parts"][0]["n"] == 1 and d["filename"].endswith(".stl")
        assert client.post("/api/fdm/kitcard/preview", json={"model": "aereo", "scale": 2.0,
                                                              "machine_id": "bambu_lab_a1_mini"}).status_code == 422
        assert client.post("/api/fdm/kitcard/job", json={"model": "aereo", "machine_id": "nope"}).status_code == 404


@pytest.mark.parametrize("scale", [0.6, 1.0, 1.5])
def test_attacchi_dell_albero_lontani_dalle_fessure(scale):
    # al 60% l'attacco cadeva sull'angolo della fessura: lo spunzone
    # rimasto fermava l'altro pezzo un paio di millimetri sopra il piano
    slot = (K.T + K.CLEAR) / 2
    a, b = K._tree(scale)
    # A ha la fessura in basso, B in alto: li' l'attacco non ci deve stare
    for p, low in ((a, True), (b, False)):
        cs = K._section(p)
        box = K._bounds(cs)
        spot = K._gate_spot(cs, (box[0] + box[2]) / 2, box, low)
        assert spot is not None
        assert abs(spot[0]) - K.GATE_W / 2 >= slot + 0.3


@pytest.mark.parametrize("scale", [0.6, 1.0])
def test_albero_montato_poggia_sulle_due_basi(scale):
    a, b = K._tree(scale)
    A = K._section(a).extrude(K.T).translate((0, 0, -K.T / 2))
    B = K._section(b).extrude(K.T).translate((0, 0, -K.T / 2)).rotate((0, 90, 0))
    # basi allineate: nessuna compenetrazione...
    assert (A ^ B).volume() < 1e-6
    # ...e i fondi delle fessure non si toccano: c'e' ancora corsa
    assert (A ^ B.translate((0, -2 * K.SLOT_EXTRA + 0.05, 0))).volume() < 1e-6


# ------------------------------------------------ colori per pezzo (2026-12-10)

def test_oggetti_separati_per_i_colori():
    """Cornice (con gli attacchi) e ogni pezzo sono oggetti chiusi a se'; tutti
    insieme hanno lo stesso volume della carta in un pezzo."""
    r = K.build("auto")
    c = r["cards"][0]
    objs = c["objects"]
    assert objs[0][0] == "Cornice" and len(objs) == 1 + len(r["parts"])
    total = 0.0
    for _name, _group, v, f in objs:
        tm = trimesh.Trimesh(v, f)
        assert tm.is_watertight
        total += tm.volume
    card = trimesh.load(io.BytesIO(c["stl"]), file_type="stl")
    assert total == pytest.approx(card.volume, rel=0.01)
    assert {g for _n, g, _v, _f in objs[1:]} == {p["name"] for p in r["parts"]}


def test_colori_per_pezzo_3mf_e_troppi_colori(monkeypatch):
    import zipfile
    c = K.build("albero")["cards"][0]
    cols = {"Cornice": "#888888", "albero A": "#2e7d32", "albero B": "#2e7d32"}
    assert K.distinct_colors(c, cols) == 2
    data = K.color_3mf(c, cols)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert any(n.endswith(".model") for n in z.namelist())
    # stesso colore ovunque = un colore solo: niente controllo dei filamenti
    assert K.distinct_colors(c, {"Cornice": "#888888", "albero A": "#888888", "albero B": "#888888"}) == 1
    # stampante con 2 filamenti: 3 colori sono troppi
    monkeypatch.setattr(main, "_mixing_info", lambda machine: {"available": True, "tools": 2})
    with TestClient(main.app) as client:
        r = client.post("/api/fdm/kitcard/job", json={
            "model": "albero", "machine_id": "bambu_lab_a1_mini",
            "colors": {"Cornice": "#888888", "albero A": "#ff0000", "albero B": "#00ff00"}})
        assert r.status_code == 422 and "colori" in r.json()["detail"]
        r = client.post("/api/fdm/kitcard/job", json={
            "model": "albero", "machine_id": "bambu_lab_a1_mini", "colors": {"Cornice": "rosso", "albero A": "#00ff00"}})
        assert r.status_code == 422
