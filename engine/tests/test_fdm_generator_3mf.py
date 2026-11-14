"""3MF a 2 colori dei generatori: mesh chiuse, scritte ancorate o a filo,
disposizione sul piatto (2026-11-14)."""
import base64
import collections
import io
import zipfile

import pytest

from app import main as main_mod
from app.services.fdm import coaster3d, color_export, slicer
from app.services.fdm.qr3d import union_boxes_lines
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    return TestClient(main_mod.app)


def _tris(lines):
    vs = [tuple(float(c) for c in ln.split()[1:]) for ln in lines
          if ln.strip().startswith("vertex")]
    return [vs[i:i + 3] for i in range(0, len(vs), 3)]


def test_union_boxes_chiusa():
    # 3 box che si toccano + 1 staccato: ogni lato condiviso da 2 triangoli
    boxes = [(0, 0, 1, 1), (1, 0, 2, 1), (0, 1, 1, 2), (5, 5, 6, 6)]
    tris = _tris(union_boxes_lines(boxes, 0.0, 1.0))
    edges = collections.Counter()
    for t in tris:
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            edges[tuple(sorted((a, b)))] += 1
    assert set(edges.values()) == {2}
    # niente pareti interne tra box adiacenti
    assert not any(all(abs(v[0] - 1.0) < 1e-9 for v in t) and
                   all(v[1] <= 1.0 for v in t) for t in tris)


def test_weld_mesh_unisce_e_scarta_degeneri():
    v = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
         (0, 0, 0), (0, 0, 0), (1, 1, 0)]
    wv, wt = color_export.weld_mesh(v, [(0, 1, 2), (3, 4, 5), (6, 7, 8)])
    assert len(wv) == 4 and len(wt) == 2


def test_3mf_assembly_vertici_condivisi():
    p = coaster3d.CoasterParams(text="AB", hole=0)
    body = main_mod.CoasterPreviewParamsIn(text="AB", hole=0, color=True)
    data = base64.b64decode(main_mod.fdm_coaster_preview(body)["color_3mf_b64"])
    sub = zipfile.ZipFile(io.BytesIO(data)).read("3D/Objects/object_1.model").decode()
    nv = sub.count("<vertex ")
    nt = sub.count("<triangle ")
    assert nv < nt   # mesh saldata: meno vertici che triangoli (zuppa: 3x)
    assert p.text == "AB"


def test_is_orcaforge_3mf(tmp_path):
    f = tmp_path / "a.3mf"
    f.write_bytes(color_export.write_3mf(
        [("x", 0, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])],
        {0: "#ffffff"}, assembly_name="OrcaForge"))
    assert slicer.is_orcaforge_3mf(f)
    g = tmp_path / "b.stl"
    g.write_text("solid x\nendsolid x\n")
    assert not slicer.is_orcaforge_3mf(g)


def test_quote_scritte_ancorate_e_a_filo():
    p = coaster3d.CoasterParams(text="A", thickness=3.0, emboss=1.0)
    assert coaster3d.feature_z(p, split=False) == (3.0, 4.0)
    assert coaster3d.feature_z(
        coaster3d.CoasterParams(text="A", anchor=0.6), split=True) == \
        pytest.approx((2.4, 4.0))
    assert coaster3d.feature_z(
        coaster3d.CoasterParams(text="A", inlay=True, emboss=1.0), True) == \
        pytest.approx((2.0, 3.0))
    # a filo il colore non scende sotto 0.6 mm di base piena
    assert coaster3d.feature_z(coaster3d.CoasterParams(
        text="A", inlay=True, emboss=2.0, thickness=2.0), True) == \
        pytest.approx((0.6, 2.0))
    with pytest.raises(ValueError, match="troppo sottile"):
        coaster3d._layout(coaster3d.CoasterParams(text="A", inlay=True,
                                                  thickness=0.8))


def test_api_a_filo_solo_a_colori(client):
    r = client.post("/api/fdm/coaster/preview",
                    json={"text": "LUCA", "inlay": True})
    assert r.status_code == 422
    assert "2 colori" in r.json()["detail"]
    r = client.post("/api/fdm/coaster/preview",
                    json={"text": "LUCA", "inlay": True, "color": True,
                          "hole_auto": True})
    assert r.status_code == 200, r.text
    assert r.json()["height_mm"] == 3.0          # niente sopra la base


def test_api_rilievo_a_colori_ancorato(client):
    r = client.post("/api/fdm/coaster/preview",
                    json={"text": "LUCA", "color": True, "hole_auto": True})
    feats = base64.b64decode(r.json()["features_stl_b64"]).decode()
    zs = [float(ln.split()[3]) for ln in feats.splitlines()
          if ln.strip().startswith("vertex")]
    assert min(zs) == pytest.approx(3.0 - main_mod.COASTER_ANCHOR_MM)
    assert max(zs) == pytest.approx(4.0)


def test_biglietto_a_filo_e_ancorato(client):
    body = {"name": "MARIO", "color": True}
    r = client.post("/api/fdm/card/preview", json={**body, "inlay": True})
    assert r.status_code == 200, r.text
    assert r.json()["height_mm"] == 2.0                   # tutto nella base
    r = client.post("/api/fdm/card/preview", json=body)
    feats = base64.b64decode(r.json()["features_stl_b64"]).decode()
    zs = [float(ln.split()[3]) for ln in feats.splitlines()
          if ln.strip().startswith("vertex")]
    assert min(zs) == pytest.approx(2.0 - main_mod.COASTER_ANCHOR_MM)
    r = client.post("/api/fdm/card/preview", json={"name": "MARIO", "inlay": True})
    assert r.status_code == 422


def test_biglietto_si_adatta_da_solo(client):
    body = {"name": "MARIO ROSSI", "role": "FOTOGRAFO",
            "qr": "https://example.com", "font": 4, "char_spacing": 1}
    assert client.post("/api/fdm/card/preview", json=body).status_code == 422
    r = client.post("/api/fdm/card/preview", json={**body, "auto_fit": True})
    assert r.status_code == 200, r.text
    fit = r.json()["auto_fit"]
    assert fit["font"] < 4 and fit["font_was"] == 4


# --- QR leggibili dal telefono: mai Micro QR (2026-11-14) ------------------
# segno.make sceglie un Micro QR per i testi corti: i telefoni non lo
# leggono. Tutti i generatori passano da qr3d.make_qr (micro=False).

@pytest.mark.parametrize("testo", ["ciao", "12345", "HTTPS://A.IT", "A"])
def test_make_qr_mai_micro(testo):
    from app.services.fdm.qr3d import make_qr
    qr = make_qr(testo)
    assert not qr.is_micro
    assert len(qr.matrix) >= 21  # QR standard: almeno 21x21 moduli


def test_portachiavi_qr_corto_standard():
    L = coaster3d._layout(coaster3d.CoasterParams(text="", qr="ciao",
                                                  diameter=80, hole=0))
    assert L.n == 21  # Micro QR sarebbe 15


def test_qr3d_e_biglietto_testo_corto_standard(client):
    r = client.post("/api/fdm/qr/preview", json={"text": "ciao"})
    assert r.status_code == 200, r.text
    from app.services.fdm import qr3d
    assert main_mod._qr_span_mm(qr3d.QrParams(text="ciao")) == (21 + 8) * 2.0
    from app.services.fdm import card3d
    m = card3d.make_qr("ciao").matrix
    assert len(m) == 21
