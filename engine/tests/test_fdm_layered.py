"""Quadro a strati con la luce (2026-12-10): toni, lastre, base, laser, API."""

import base64
import io

import numpy as np
import pytest
import trimesh
from PIL import Image, ImageDraw

from app.services.fdm import layered as L


def _image() -> bytes:
    """Tre toni su bianco: grigio chiaro, grigio, quasi nero (uno dentro l'altro)."""
    im = Image.new("RGB", (400, 300), "white")
    d = ImageDraw.Draw(im)
    d.ellipse((40, 40, 360, 260), fill=(200, 200, 200))
    d.ellipse((100, 80, 300, 220), fill=(120, 120, 120))
    d.rectangle((170, 120, 230, 180), fill=(20, 20, 20))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _mesh(stl: bytes) -> trimesh.Trimesh:
    return trimesh.load(io.BytesIO(stl), file_type="stl")


def test_toni_in_fasce_dalla_piu_chiara_alla_piu_scura():
    src = L.load(_image())
    b, notes = L.bands(src, 3, 160, 120)
    assert not notes
    h, w = b.shape
    assert b[2, 2] == 0                       # bianco: vuoto
    assert b[h // 2, w // 2] == 3             # quadrato scuro: davanti
    assert b[h // 2, int(w * 0.25)] == 2      # grigio
    assert b[h // 2, int(w * 0.04)] == 1      # grigio chiaro: dietro
    # niente righine di una fascia di mezzo sul bordo fra chiaro e scuro
    m2 = L.clean(b == 2, 0.2)
    lab, k = __import__("scipy").ndimage.label(m2)
    assert k == 1


def test_pochi_toni_avvisa():
    im = Image.new("RGB", (200, 200), "white")
    ImageDraw.Draw(im).ellipse((20, 20, 180, 180), fill="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    _b, notes = L.bands(L.load(buf.getvalue()), 4, 100, 100)
    assert notes and "pochi toni" in notes[0]


def test_lastre_e_base_stampate():
    r = L.build_fdm(_image(), 3, 100, 8, bed=(180.0, 180.0))
    d = r["dims"]
    assert d["plate_w"] == 108.0 and d["n"] == 3
    whats = [p["what"] for p in r["prints"]]
    assert whats[-1] == "base" and whats.count("base") == 1
    assert sorted(k for p in r["prints"] for k in p["plates"]) == [1, 2, 3]
    for p in r["prints"]:
        m = _mesh(p["stl"])
        assert m.is_watertight
        assert m.extents[0] <= 174 and m.extents[1] <= 174
        if p["what"] == "lastre":
            assert m.extents[2] == pytest.approx(L.T_FDM, abs=0.01)
        else:
            assert m.extents[2] == pytest.approx(L.CHANNEL_H + L.SLOT_DEPTH, abs=0.01)
    # montato: un pezzo solo, alto quanto base + lastra
    a = _mesh(r["assembled_stl"])
    assert a.body_count == 1
    assert a.extents[2] == pytest.approx(L.CHANNEL_H + d["plate_h"], abs=0.05)
    assert len(r["layer_pngs"]) == 3


def test_lastra_davanti_ha_meno_rilievo():
    src = L.load(_image())
    dm = L.dims(src.aspect, 100, 3, 8, L.T_FDM, L.CLEAR_FDM)
    b, _ = L.bands(src, 3, int(round(dm.img_w / 0.2)), int(round(dm.img_h / 0.2)))
    vols = [L.fdm_plate(m, dm, k).volume() for k, m in enumerate(L.layer_masks(b, 3, 0.2, True), 1)]
    assert vols[0] > vols[1] > vols[2]


def test_base_per_plexiglass_e_fessure():
    r = L.build_fdm(_image(), 4, 100, 8, plates="plexiglass", acrylic_t=3.0)
    assert [p["what"] for p in r["prints"]] == ["base"]
    dm = L.dims(4 / 3, 100, 4, 8, 3.0, L.CLEAR_FDM)
    assert dm.slot_w == pytest.approx(3.2)
    base = L.fdm_base(dm)
    # dentro una fessura (sopra il gradino) e' vuoto, fra due fessure e' pieno
    x = L.SIDE + 2
    zt = L.CHANNEL_H + L.SLOT_DEPTH / 2
    probe = lambda y: base.volume() - (base - __import__("manifold3d").Manifold.cube((0.4, 0.4, 0.4)).translate((x, y, zt))).volume()  # noqa: E731
    assert probe(dm.slot_y(1) - 0.2) == pytest.approx(0, abs=1e-3)
    assert probe(dm.slot_y(1) + dm.spacing / 2 - 0.2) == pytest.approx(0.064, abs=1e-3)
    # le fessure dalla 1 (dietro) alla n (davanti)
    assert dm.slot_y(1) > dm.slot_y(4)


def test_misure_non_valide():
    with pytest.raises(L.LayeredError):
        L.dims(1.0, 30, 3, 8, 1.6, 0.2)
    with pytest.raises(L.LayeredError):
        L.dims(1.0, 100, 3, 3, 1.6, 0.2)
    with pytest.raises(L.LayeredError):
        L.dims(1.0, 100, 6, 8, 1.6, 0.2)
    with pytest.raises(L.LayeredError):
        L.build_fdm(_image(), 3, 250, 8, bed=(180.0, 180.0))


def test_laser_lastre_e_base():
    from app.main import MACHINES
    from app.services.laser import ideas

    img = base64.b64encode(_image()).decode()
    md = MACHINES["mecpow_x5pro"].model_dump()
    # plexiglass trasparente: il diodo blu non lo lavora
    with pytest.raises(ValueError, match="plexiglass trasparente"):
        ideas.build("quadro_lastre", {"image": img}, md, "acrilico_trasparente")
    prog = ideas.build("quadro_lastre", {"image": img, "layers": "3"}, md, "compensato_3")
    x0, y0, x1, y1 = prog.bounds()
    assert y1 - y0 == pytest.approx(82.8, abs=0.5)
    assert {op.label for op in prog.ops} == {"incisione", "taglio"}
    cuts = [op for op in prog.ops if op.label == "taglio"][0]
    assert len(cuts.paths) == 3
    prog = ideas.build("quadro_base", {"image": img, "layers": "3", "plate_t": 3.0, "sheet_t": 3.0}, md,
                       "compensato_3")
    cuts = [op for op in prog.ops if op.label == "taglio"][0]
    # 3 strati con 3 fessure (contorno + 3 fori) e 2 a U
    assert len(cuts.paths) == 3 * 4 + 2
    assert any("2 a U" in n for n in prog.notes)


def test_api_anteprima_e_lavoro(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    async def fake_run(*_a, **_k):
        return None

    monkeypatch.setattr(main, "_run_fdm_job", fake_run)
    with TestClient(main.app) as client:
        r = client.post("/api/fdm/layered/preview",
                        json={"image_b64": base64.b64encode(_image()).decode(), "layers": 3,
                              "machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["id"] and j["prints"][-1]["what"] == "base" and j["assembled_stl_b64"]
        assert j["prints"][-1]["filename"] == "quadro_strati_base.stl"
        r = client.post("/api/fdm/layered/preview", json={"image_b64": "", "layers": 3})
        assert r.status_code == 422
        r = client.post("/api/fdm/layered/job", json={"id": "nessuno", "machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 410
        r = client.post("/api/fdm/layered/job", json={"id": j["id"], "index": 9, "machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 404
        r = client.post("/api/fdm/layered/job", json={"id": j["id"], "index": len(j["prints"]) - 1,
                                                      "machine_id": "bambu_lab_a1_mini"})
        assert r.status_code == 202, r.text
        assert "quadro_strati_base" in r.json()["name"]


def test_svg_per_un_altro_laser():
    """Plexiglass trasparente sul diodo: l'anteprima e' bloccata, l'SVG si
    scarica lo stesso (per un laser CO2 o UV) con l'avviso dentro le note."""
    from fastapi.testclient import TestClient

    from app import main

    body = {"kind": "quadro_lastre", "machine_id": "mecpow_x5pro", "material": "acrilico_trasparente",
            "params": {"image": base64.b64encode(_image()).decode(), "layers": "2"}}
    with TestClient(main.app) as client:
        assert client.post("/api/laser/ideas/preview", json=body).status_code == 422
        assert client.post("/api/laser/ideas/job", json=body).status_code == 422
        r = client.post("/api/laser/ideas/svg", json=body)
        assert r.status_code == 200, r.text
        assert r.text.lstrip().startswith("<") and "<svg" in r.text
