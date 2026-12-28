"""Piatto con oggetti diversi (2026-12-06): idee di FabCompass e file
STL/3MF dell'utente disposti da soli sul piatto, quello che non ci sta su
un altro piatto, colori uniti, un job per piatto."""

import io
import re
import zipfile

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from app import main
from app.services import openscad
from app.services.fdm import color_export as CE
from app.services.fdm import plate as P


def _box(w, d, h, color="#ff0000", name="box", copies=1, **kw):
    m = trimesh.creation.box((w, d, h))
    return P.Item(name, P._normalize([(name, color, np.asarray(m.vertices), np.asarray(m.faces))]),
                  copies, **kw)


def _overlap(a, b):
    return (abs(a.x - b.x) * 2 < a.w + b.w - 1e-6) and (abs(a.y - b.y) * 2 < a.d + b.d - 1e-6)


def _check_plate(plate, bed, margin=P.MARGIN, spacing=P.SPACING):
    for p in plate:
        assert p.x - p.w / 2 >= -1e-6 and p.x + p.w / 2 <= bed[0] + 1e-6
        assert p.y - p.d / 2 >= -1e-6 and p.y + p.d / 2 <= bed[1] + 1e-6
    for i, a in enumerate(plate):
        for b in plate[i + 1:]:
            # mai sovrapposti, e con lo spazio fra i pezzi
            gx = abs(a.x - b.x) - (a.w + b.w) / 2
            gy = abs(a.y - b.y) - (a.d + b.d) / 2
            assert max(gx, gy) >= spacing - 1e-6, (a, b)


def test_pezzi_diversi_sullo_stesso_piatto():
    items = [_box(30, 15, 10, copies=4), _box(80, 40, 2, "#00ff00"), _box(120, 120, 1, "#0000ff")]
    plates = P.layout(items, (220, 220))
    assert len(plates) == 1 and len(plates[0]) == 6
    _check_plate(plates[0], (220, 220))
    # il gruppo è al centro del piatto
    x0 = min(p.x - p.w / 2 for p in plates[0])
    x1 = max(p.x + p.w / 2 for p in plates[0])
    assert abs((x0 + x1) / 2 - 110) < 1e-6


def test_quello_che_non_ci_sta_va_su_un_altro_piatto():
    items = [_box(100, 100, 5, copies=5)]
    plates = P.layout(items, (220, 220))
    assert [len(p) for p in plates] == [4, 1]
    for pl in plates:
        _check_plate(pl, (220, 220))
    # nessun pezzo perso
    assert sorted((p.item, p.copy) for pl in plates for p in pl) == [(0, k) for k in range(5)]


def test_girato_solo_se_serve():
    plates = P.layout([_box(50, 20, 5)], (220, 220))
    assert not plates[0][0].rotated
    plates = P.layout([_box(150, 60, 5)], (100, 200))
    assert plates[0][0].rotated and plates[0][0].w == pytest.approx(60)


def test_troppo_grande_o_troppi():
    with pytest.raises(ValueError, match="più grande del piatto"):
        P.layout([_box(300, 50, 5, name="Insegna")], (220, 220))
    with pytest.raises(ValueError, match="troppi pezzi"):
        P.layout([_box(5, 5, 5, copies=P.MAX_INSTANCES + 1)], (220, 220))


def test_colori_uniti():
    items = [_box(10, 10, 5, "#FF0000"), _box(10, 10, 5, "#ff0000"), _box(10, 10, 5, "#00ff00")]
    assert P.palette(items) == ["#ff0000", "#00ff00"]


def test_impostazioni_unite_o_rifiutate():
    a = _box(10, 10, 5, process_set={"enable_support": "1"})
    b = _box(10, 10, 5, process_set={"enable_support": "0", "wall_loops": "3"})
    s, bridges, notes = P.merged_settings([a, b])
    assert s == {"enable_support": "1", "wall_loops": "3"} and not bridges and notes
    c = _box(10, 10, 5, process_set={"wall_loops": "5"}, name="Vaso")
    with pytest.raises(ValueError, match="Vaso"):
        P.merged_settings([b, c])
    spiral = _box(10, 10, 5, process_set={"spiral_mode": "1"}, name="Vaso")
    with pytest.raises(ValueError, match="da solo"):
        P.merged_settings([spiral, a])
    P.merged_settings([spiral])        # da solo va bene
    assert P.merged_settings([_box(1, 1, 1, bridges_only=True)])[1]


def test_3mf_un_oggetto_per_pezzo_nella_sua_posizione():
    items = [_box(30, 15, 10, copies=2), _box(80, 40, 2, "#00ff00")]
    pl = P.layout(items, (220, 220))[0]
    pal = P.palette(items)
    data = CE.write_3mf_plate(P.groups(items, pl, pal), {i: c for i, c in enumerate(pal)})
    model = zipfile.ZipFile(io.BytesIO(data)).read("3D/3dmodel.model").decode()
    tr = re.findall(r'<item objectid="\d+" transform="([^"]+)"', model)
    assert len(tr) == 3
    got = sorted((round(float(t.split()[9]), 2), round(float(t.split()[10]), 2)) for t in tr)
    assert got == sorted((round(p.x, 2), round(p.y, 2)) for p in pl)


def test_file_stl_dell_utente():
    m = trimesh.creation.box((20, 10, 5))
    m.apply_translation((100, 100, 30))          # fuori centro e sollevato
    item = P.from_file(m.export(file_type="stl"), "scatola.stl", copies=3)
    assert item.name == "scatola" and item.copies == 3
    assert item.bounds() == pytest.approx((20, 10, 5))
    v = item.parts[0][2]
    assert v[:, 2].min() == pytest.approx(0) and v[:, 0].min() == pytest.approx(-10)
    with pytest.raises(ValueError):
        P.from_file(b"niente", "x.step")


def test_anteprima_png():
    items = [_box(30, 15, 10), _box(80, 40, 2, "#00ff00")]
    pl = P.layout(items, (220, 220))[0]
    png = P.plate_png(items, pl, (220, 220))
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


# ------------------------------------------------------------------- API


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "PLATE_DIR", tmp_path / "piatto")
    main._PLATE_CACHE.clear()
    return TestClient(main.app)


@pytest.fixture
def captured(monkeypatch):
    seen = {}

    async def fake_run(job_id, dest, machine, overrides=None):
        seen["overrides"] = overrides
        seen["dest"] = dest

    monkeypatch.setattr(main, "_run_fdm_job", fake_run)
    monkeypatch.setattr(main, "_mixing_info", lambda machine: {"available": False, "tools": 1})
    return seen


def _upload(client, w=20, d=10, h=5, name="scatola.stl"):
    data = trimesh.creation.box((w, d, h)).export(file_type="stl")
    r = client.post("/api/fdm/plate/upload", files={"file": (name, data, "model/stl")})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.skipif(not openscad.find(), reason="serve OpenSCAD")
def test_api_upload_anteprima_e_modello(client):
    up = _upload(client)
    assert re.fullmatch(r"[0-9a-f]{16}\.stl", up["file_id"]) and up["width_mm"] == 20
    assert _upload(client)["file_id"] == up["file_id"]          # stesso file, stesso id
    body = {"machine_id": "bambu_lab_a1_mini", "items": [
        {"source": "idea", "kind": "pezzo_catalogo",
         "params": {"famiglia": "mattoncini", "pezzo_mattoncini": "3001"}, "copies": 2},
        {"source": "file", "file_id": up["file_id"], "color": "#3366ff", "copies": 3}]}
    r = client.post("/api/fdm/plate/preview", json=body)
    assert r.status_code == 200, r.text
    js = r.json()
    assert js["bed"] == [180, 180] and len(js["plates"]) == 1
    assert js["plates"][0]["pieces"] == 5 and js["plates"][0]["png_b64"]
    assert "#3366ff" in js["plates"][0]["colors"]
    assert js["items"][1]["size_mm"] == [20, 10, 5]
    r = client.post("/api/fdm/plate/model", json={**body, "plate": 0})
    assert r.status_code == 200
    model = zipfile.ZipFile(io.BytesIO(r.content)).read("3D/3dmodel.model").decode()
    assert len(re.findall(r"<item ", model)) == 5


def test_api_errori_chiari(client):
    r = client.post("/api/fdm/plate/upload", files={"file": ("a.step", b"x", "application/octet-stream")})
    assert r.status_code == 422
    r = client.post("/api/fdm/plate/preview", json={"machine_id": "bambu_lab_a1_mini", "items": [
        {"source": "file", "file_id": "0123456789abcdef.stl"}]})
    assert r.status_code == 422 and "di nuovo" in r.json()["detail"]
    r = client.post("/api/fdm/plate/preview", json={"machine_id": "bambu_lab_a1_mini", "items": [
        {"source": "file", "file_id": "../../main.py"}]})
    assert r.status_code == 422
    r = client.post("/api/fdm/plate/preview", json={"machine_id": "bambu_lab_a1_mini", "items": []})
    assert r.status_code == 422
    tall = _upload(client, 10, 10, 250, "torre.stl")
    r = client.post("/api/fdm/plate/preview", json={"machine_id": "bambu_lab_a1_mini", "items": [
        {"source": "file", "file_id": tall["file_id"]}]})
    assert r.status_code == 422 and "Dividi" in r.json()["detail"]
    r = client.post("/api/fdm/plate/preview", json={"machine_id": "nessuna", "items": []})
    assert r.status_code == 404


def test_api_un_job_per_piatto(client, captured):
    up = _upload(client, 100, 100, 5)
    body = {"machine_id": "bambu_lab_a1_mini",
            "items": [{"source": "file", "file_id": up["file_id"], "copies": 3}]}
    js = client.post("/api/fdm/plate/preview", json=body).json()
    assert [p["pieces"] for p in js["plates"]] == [1, 1, 1]     # 100 mm sul piatto da 180: uno per piatto
    r = client.post("/api/fdm/plate/job", json={**body, "plate": 2})
    assert r.status_code == 202, r.text
    assert captured["dest"].name.endswith("piatto_3.3mf")
    r = client.post("/api/fdm/plate/job", json={**body, "plate": 3})
    assert r.status_code == 422


def test_api_troppi_colori_per_le_testine(client, monkeypatch, captured):
    monkeypatch.setattr(main, "_mixing_info", lambda machine: {"available": True, "tools": 2})
    ups = [_upload(client, 10 + i, 10, 5, f"p{i}.stl") for i in range(3)]
    body = {"machine_id": "bambu_lab_a1_mini", "items": [
        {"source": "file", "file_id": u["file_id"], "color": c}
        for u, c in zip(ups, ("#ff0000", "#00ff00", "#0000ff"))]}
    r = client.post("/api/fdm/plate/job", json={**body, "plate": 0})
    assert r.status_code == 422 and "testine" in r.json()["detail"]
    # con due colori va
    body["items"][2]["color"] = "#ff0000"
    assert client.post("/api/fdm/plate/job", json={**body, "plate": 0}).status_code == 202


def test_api_unisci_colori_anche_piu_volte(client, monkeypatch, captured):
    """5 colori con 4 testine (U1): l'utente unisce due colori, anche a catena."""
    monkeypatch.setattr(main, "_mixing_info", lambda machine: {"available": True, "tools": 2})
    cols = ("#ff0000", "#00ff00", "#0000ff", "#ffff00")
    ups = [_upload(client, 10 + i, 10, 5, f"q{i}.stl") for i in range(4)]
    body = {"machine_id": "bambu_lab_a1_mini", "items": [
        {"source": "file", "file_id": u["file_id"], "color": c} for u, c in zip(ups, cols)]}
    pv = client.post("/api/fdm/plate/preview", json=body).json()
    p0 = pv["plates"][0]
    assert pv["tools"] == 2 and len(p0["colors"]) == 4
    assert p0["pause"]["possible"] is False and "Unisci" in p0["pause"]["why"]
    assert client.post("/api/fdm/plate/job", json={**body, "plate": 0}).status_code == 422
    # verde -> rosso, poi giallo -> blu: 2 colori, va
    body["merge"] = {"#00ff00": "#ff0000", "#FFFF00": "#0000ff"}
    p0 = client.post("/api/fdm/plate/preview", json=body).json()["plates"][0]
    assert p0["colors"] == ["#ff0000", "#0000ff"] and p0["pause"] is None
    assert client.post("/api/fdm/plate/job", json={**body, "plate": 0}).status_code == 202
    # a catena: blu -> verde, verde -> rosso = tutto rosso
    body["merge"] = {"#00ff00": "#ff0000", "#0000ff": "#00ff00", "#ffff00": "#0000ff"}
    assert client.post("/api/fdm/plate/preview", json=body).json()["plates"][0]["colors"] == ["#ff0000"]
    body["merge"] = {"rosso": "#ff0000"}
    assert client.post("/api/fdm/plate/preview", json=body).status_code == 422


def test_cambio_filamento_con_pausa_se_i_colori_stanno_piu_in_alto(monkeypatch):
    """Colori in più che partono più in alto (scritte sopra una base): con
    la scelta «pausa» si fa, senza la scelta no."""
    monkeypatch.setattr(main, "_mixing_info", lambda machine: {"available": True, "tools": 2})

    def part(color, z0, z1, x=0.0):
        m = trimesh.creation.box((10, 10, z1 - z0))
        m.apply_translation((x, 0, (z0 + z1) / 2))
        return ("p", color, np.asarray(m.vertices), np.asarray(m.faces))

    a = P.Item("Targa", [part("#ff0000", 0, 2), part("#0000ff", 3, 5)])
    b = P.Item("Base", [part("#00ff00", 0, 2)])
    items = [a, b]
    pl = P.layout(items, (180, 180))[0]
    machine = main.MACHINES["bambu_lab_a1_mini"]
    with pytest.raises(ValueError, match="cambio filamento"):
        main._plate_3mf(items, pl, machine)
    data, _s, _b, swaps, _n = main._plate_3mf(items, pl, machine, color_change=True)
    assert len(swaps) == 1 and swaps[0]["z"] == 3 and swaps[0]["message"]
    cfg = zipfile.ZipFile(io.BytesIO(data)).read("Metadata/model_settings.config").decode()
    assert set(re.findall(r'key="extruder" value="(\d+)"', cfg)) == {"1", "2"}   # 2 testine nel file
