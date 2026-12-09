"""Kit card generate (2026-12-09): sagoma a croce, con zampe, modello a fette."""

import base64
import io

import numpy as np
import pytest
import trimesh
from PIL import Image, ImageDraw

from app.services.fdm import kitcard as K
from app.services.fdm import kitcard_custom as KC


def _drawing(shape: str = "razzo") -> bytes:
    """Un disegno nero su bianco (niente modello di ritaglio: si legge da solo)."""
    im = Image.new("RGB", (400, 400), "white")
    d = ImageDraw.Draw(im)
    if shape == "razzo":
        d.polygon([(200, 20), (250, 120), (250, 300), (300, 380), (100, 380), (150, 300), (150, 120)], fill="black")
    else:  # un animale di profilo: corpo, collo, testa, pancia in basso
        d.ellipse([60, 150, 340, 300], fill="black")
        d.rectangle([280, 60, 330, 200], fill="black")
        d.ellipse([270, 30, 370, 100], fill="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _stl(mesh) -> bytes:
    buf = io.BytesIO()
    mesh.export(buf, file_type="stl")
    return buf.getvalue()


def _pieces(stl: bytes) -> int:
    return len(trimesh.load(io.BytesIO(stl), file_type="stl").split(only_watertight=False))


def test_croce_da_un_disegno():
    r = KC.build("croce", 80, image=_drawing("razzo"))
    assert len(r["cards"]) == 1 and [p["name"] for p in r["parts"]] == ["sagoma A", "sagoma B"]
    assert max(r["parts"][0]["size"][:2]) <= 80.5
    assert _pieces(r["stl"]) == 1                     # la carta e' un pezzo solo
    assert "sagoma B (2)" in " ".join(r["steps"]) or "sagoma B (1)" in " ".join(r["steps"])


def test_croce_con_fessure_a_meta_che_si_incontrano():
    mask = KC.mask_from_image(_drawing("razzo"))
    cs = KC.outline(mask, 80)
    parts, _steps, _notes = KC.croce(cs)
    a, b = parts
    ra, rb = np.array(a.cuts[0]), np.array(b.cuts[0])
    # stessa colonna, e le due fessure si sovrappongono di 2 x SLOT_EXTRA
    assert ra[:, 0].mean() == pytest.approx(rb[:, 0].mean())
    assert ra[:, 1].max() - rb[:, 1].min() == pytest.approx(2 * K.SLOT_EXTRA)


def test_sagoma_su_una_punta_ha_il_piedino():
    im = Image.new("RGB", (300, 300), "white")
    ImageDraw.Draw(im).polygon([(150, 290), (290, 20), (10, 20)], fill="black")   # triangolo a punta in giu'
    buf = io.BytesIO()
    im.save(buf, "PNG")
    r = KC.build("croce", 70, image=buf.getvalue())
    assert any("piedino" in n for n in r["notes"])


def test_testo_a_croce_tiene_insieme_le_lettere():
    r = KC.build("croce", 100, text="Ciao")
    assert len(r["parts"]) == 2 and _pieces(r["stl"]) == 1
    assert r["title"] == "Ciao"


def test_zampe_da_un_profilo():
    r = KC.build("zampe", 90, image=_drawing("animale"))
    names = [p["name"] for p in r["parts"]]
    assert names[0] == "corpo" or "corpo" in names
    assert sum(1 for n in names if n.startswith("zampe")) == 2
    assert _pieces(r["stl"]) == 1


def test_fette_di_una_sfera_e_di_una_ciambella():
    r = KC.build("fette", 60, model=_stl(trimesh.creation.icosphere(subdivisions=3, radius=30)),
                 model_name="sfera.stl", slices=3, bed=(256, 256))
    xs = [p for p in r["parts"] if p["name"].startswith("fetta X")]
    ys = [p for p in r["parts"] if p["name"].startswith("fetta Y")]
    assert len(xs) == 3 and len(ys) == 3
    for c in r["cards"]:
        assert _pieces(c["stl"]) == 1
    # ciambella: le fette che la tagliano due volte diventano due pezzi (a, b)
    r = KC.build("fette", 100, model=_stl(trimesh.creation.torus(30, 10)), model_name="ciambella.stl",
                 slices=4, bed=(256, 256))
    assert any(p["name"].endswith("a") for p in r["parts"])
    assert sum(len(c["parts"]) for c in r["cards"]) == len(r["parts"])


def test_fette_ogni_incrocio_ha_due_fessure_complementari():
    m = KC.load_model(_stl(trimesh.creation.box((40, 40, 40))), "cubo.stl")
    parts, _s, _n = KC.fette(m, 40, 2)
    # cubo da 40 tagliato 2 x 2: ogni fetta ha 2 fessure, alte meta' piu' SLOT_EXTRA
    for p in parts:
        b = p.cs.bounds()
        assert b[3] - b[1] == pytest.approx(40, abs=0.01)
        assert p.cs.area() < 40 * 40 - 2 * (K.T + K.CLEAR) * 19.5


def test_errori_chiari():
    with pytest.raises(K.KitCardError):
        KC.build("statua", 80, text="x")
    with pytest.raises(K.KitCardError):
        KC.build("croce", 80)
    with pytest.raises(K.KitCardError):
        KC.build("fette", 80, model=b"niente", model_name="x.stl")
    with pytest.raises(K.KitCardError):
        KC.build("croce", 500, text="x")


def test_api_anteprima_e_lavoro():
    from fastapi.testclient import TestClient

    from app import main

    with TestClient(main.app) as client:
        r = client.post("/api/fdm/kitcard/custom/preview",
                        json={"kind": "croce", "size": 70, "image_b64": base64.b64encode(_drawing()).decode(),
                              "machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["cards"] and j["cards"][0]["stl_b64"] and j["id"]
        r = client.post("/api/fdm/kitcard/custom/preview", json={"kind": "croce", "size": 70})
        assert r.status_code == 422
        r = client.post("/api/fdm/kitcard/custom/job", json={"id": "nessuno", "machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 410
        r = client.post("/api/fdm/kitcard/custom/job", json={"id": j["id"], "card": 5,
                                                             "machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 404
