"""Scheda Foto: litofania e foto a strati (fdm/photo3d, 2026-11-15)."""
import base64
import collections
import io
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main as main_mod
from app.services.fdm import color_export, photo3d as ph, slicer


@pytest.fixture()
def client():
    return TestClient(main_mod.app)


def _img(fmt="PNG", size=(120, 80), fill=None):
    im = Image.new("RGB", size)
    a = np.zeros((size[1], size[0], 3), np.uint8)
    a[:] = (np.linspace(0, 255, size[0])[None, :, None]).astype(np.uint8)
    im = Image.fromarray(a) if fill is None else Image.new("RGB", size, fill)
    buf = io.BytesIO()
    im.save(buf, fmt)
    return buf.getvalue()


def _closed(mesh):
    v, f = mesh
    e = collections.Counter()
    for a, b, c in f.tolist():
        for x, y in ((a, b), (b, c), (c, a)):
            e[(x, y)] += 1
    return all(n == 1 and e.get((y, x)) == 1 for (x, y), n in e.items())


def test_load_image_formati():
    assert ph.load_image(_img("PNG")).mode == "L"
    assert ph.load_image(_img("JPEG")).mode == "L"
    with pytest.raises(ValueError, match="PNG o JPEG"):
        ph.load_image(b"non un'immagine")
    with pytest.raises(ValueError, match="PNG o JPEG"):
        ph.load_image(_img("BMP"))
    with pytest.raises(ValueError):
        ph.load_image(b"")


def test_load_image_trasparenza_su_bianco():
    buf = io.BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(buf, "PNG")
    assert ph.load_image(buf.getvalue()).getextrema() == (255, 255)


@pytest.mark.parametrize("shape,standing", [("piatta", True), ("piatta", False),
                                            ("curva", True), ("cilindro", True)])
def test_litofania_mesh_chiuse(shape, standing):
    r = ph.build_lithophane(_img(), ph.LithoParams(shape=shape, standing=standing,
                                                   width=60), preview=True)
    for m in r["meshes"]:
        assert _closed(m)
        assert ph.signed_volume(m) > 0
    assert r["grams"] > 0 and r["light_png"].startswith(b"\x89PNG")


def test_litofania_spessori():
    p = ph.LithoParams(width=40, frame=0, autocontrast=False)
    T, _ = ph._litho_thickness(ph.load_image(_img(fill=(0, 0, 0))), p, 5000)
    assert np.allclose(T, p.max_t)          # nero -> spesso
    T, _ = ph._litho_thickness(ph.load_image(_img(fill=(255, 255, 255))), p, 5000)
    assert np.allclose(T, p.min_t)          # bianco -> sottile
    neg = ph.LithoParams(width=40, frame=0, autocontrast=False, negative=True)
    T, _ = ph._litho_thickness(ph.load_image(_img(fill=(255, 255, 255))), neg, 5000)
    assert np.allclose(T, p.max_t)


def test_litofania_cornice_e_validazione():
    p = ph.LithoParams(width=50, frame=3)
    T, cell = ph._litho_thickness(ph.load_image(_img()), p, 20000)
    assert np.allclose(T[0], p.max_t) and np.allclose(T[:, 0], p.max_t)
    with pytest.raises(ValueError):
        ph.build_lithophane(_img(), ph.LithoParams(min_t=3, max_t=2))
    with pytest.raises(ValueError):
        ph.build_lithophane(_img(), ph.LithoParams(shape="stella"))


def test_strati_quote_allineate_agli_strati():
    p = ph.LayeredParams(colors=("#000000", "#808080", "#ffffff"))
    bands = ph.color_bands(p)
    tops = set(round(t, 4) for t in ph.layer_tops(p, 5))
    assert all(b in tops for b in bands) and bands == sorted(bands)
    ch = ph.layer_changes(p)
    assert [f for _z, f in ch] == [2, 3]
    assert all(round(z - p.layer, 4) in tops for z, _f in ch)


def test_strati_modello():
    p = ph.LayeredParams(width=60, colors=("#000000", "#ffffff"))
    r = ph.build_layered(_img(), p, preview=True)
    assert _closed(r["meshes"][0]) and len(r["grams"]) == 2
    assert r["height_mm"] <= p.height + p.layer
    with pytest.raises(ValueError, match="da 2 a 4"):
        ph.build_layered(_img(), ph.LayeredParams(colors=("#000000",)))


def _zip(data):
    return zipfile.ZipFile(io.BytesIO(data))


def test_3mf_cambi_filamento_e_colori():
    v = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    t = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
    cols = {0: "#111111", 1: "#ffffff"}
    z = _zip(color_export.write_3mf([("foto", 0, v, t)], cols, assembly_name="FabCompass",
                                    layer_changes=[(0.8, 2)]))
    xml = z.read("Metadata/custom_gcode_per_layer.xml").decode()
    assert 'top_z="0.8" type="2" extruder="2"' in xml and "MultiAsSingle" in xml
    assert "#FFFFFF" in z.read("Metadata/project_settings.config").decode()
    z = _zip(color_export.write_3mf([("foto", 0, v, t)], cols, assembly_name="FabCompass",
                                    layer_changes=[(0.8, 2)], manual_change=True))
    xml = z.read("Metadata/custom_gcode_per_layer.xml").decode()
    assert 'type="1"' in xml and "SingleExtruder" in xml
    assert "#FFFFFF" not in z.read("Metadata/project_settings.config").decode()
    with pytest.raises(ValueError):
        color_export.write_3mf([("foto", 0, v, t)], cols, assembly_name="X",
                               layer_changes=[(0.8, 5)])


def test_process_set():
    preset = {"layer_height": "0.2"}
    slicer._apply_process_set(preset, {"process_set": {"layer_height": "0.12",
                                                       "sparse_infill_density": "100%"}})
    assert preset == {"layer_height": "0.12", "sparse_infill_density": "100%",
                      **slicer.PROCESS_DEFAULTS}
    slicer._apply_process_set(preset, None)


_SPOOLS = [
    {"id": 1, "material": "PLA", "color": "#F5F5F0", "remaining_g": 500},
    {"id": 2, "material": "PLA", "color": "#101010", "remaining_g": 800},
    {"id": 3, "material": "PLA", "color": "#7F7F80", "remaining_g": 50},
    {"id": 4, "material": "PETG", "color": "#FFFFFF", "remaining_g": 900},
    {"id": 5, "material": "PLA", "color": "#E02020", "remaining_g": 900},
    {"id": 6, "material": "PLA", "color": "#FFFFFF", "remaining_g": 10, "archived": True},
]


def test_suggerimenti_bobine():
    lit = ph.suggest_litho(_SPOOLS, need_g=30)
    assert lit[0]["id"] == 1 and lit[0]["enough"] is True
    lay = ph.suggest_layered(_SPOOLS, 3, need_g=[10, 100, 10])
    assert [s["id"] for s in lay] == [2, 3, 1]          # scuro -> chiaro, grigio neutro
    assert lay[1]["enough"] is False                    # 50 g < 100 g
    assert ph.suggest_layered(_SPOOLS[:1], 2) == []


def test_api_anteprima_e_modello(client):
    b64 = base64.b64encode(_img("JPEG")).decode()
    r = client.post("/api/fdm/photo/preview", json={"image_b64": b64, "width": 60})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["sim_png_b64"] and d["width_mm"] == pytest.approx(60, abs=0.5)
    r = client.post("/api/fdm/photo/preview", json={
        "image_b64": "data:image/jpeg;base64," + b64, "mode": "strati", "width": 60,
        "colors": ["#000000", "#808080", "#ffffff"]})
    assert r.status_code == 200, r.text
    assert [c["filament"] for c in r.json()["changes"]] == [2, 3]
    r = client.post("/api/fdm/photo/model", json={"image_b64": b64, "mode": "strati", "width": 40})
    assert r.status_code == 200
    assert "Metadata/custom_gcode_per_layer.xml" in _zip(r.content).namelist()
    r = client.post("/api/fdm/photo/preview", json={"image_b64": "QUJD"})
    assert r.status_code == 422 and "PNG o JPEG" in r.json()["detail"]


def test_api_suggerimenti_senza_spoolman(client, monkeypatch):
    monkeypatch.setattr(main_mod.spoolman_svc, "get_url", lambda: "")
    r = client.get("/api/fdm/photo/suggest?mode=strati&colors=3")
    assert r.status_code == 200 and r.json()["configured"] is False
    assert client.get("/api/fdm/photo/suggest?mode=x").status_code == 422
