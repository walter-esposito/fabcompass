"""Mattoncini da una foto (services/fdm/brickart.py, 2026-12-09)."""

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.services.fdm import brickart as BA


def _photo(w=400, h=300) -> bytes:
    im = Image.new("RGB", (w, h), (40, 110, 200))
    d = ImageDraw.Draw(im)
    d.ellipse([100, 50, 300, 250], fill=(240, 200, 30))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _cover(pieces, z, shape):
    """Quante volte ogni cella dello strato z e' coperta da un pezzo."""
    cov = np.zeros(shape, int)
    col = np.full(shape, -1)
    for p in pieces:
        if p["z"] != z:
            continue
        for k in range(p["len"]):
            x, y = (p["x"] + k, p["y"]) if p["dir"] == "x" else (p["x"], p["y"] + k)
            cov[y, x] += 1
            col[y, x] = p["color"]
    return cov, col


def test_ogni_cella_ha_un_pezzo_solo_e_del_suo_colore():
    cells = np.array([[0, 0, 1, 1, 1, -1],
                      [0, 0, 0, 1, -1, -1],
                      [2, 2, 2, 2, 2, 2]])
    pieces = BA.plan(cells, None, base_color=2)
    assert {p["len"] for p in pieces} <= set(BA.RUNS)
    base, base_col = _cover(pieces, 0, cells.shape)
    top, top_col = _cover(pieces, 1, cells.shape)
    assert (base == (cells >= 0)).all() and (top == (cells >= 0)).all()
    assert (base_col[cells >= 0] == 2).all()
    assert (top_col[cells >= 0] == cells[cells >= 0]).all()
    # base per colonne, foto per righe: si incrociano e tengono il set unito
    assert {p["dir"] for p in pieces if p["z"] == 0} == {"y"}
    assert {p["dir"] for p in pieces if p["z"] == 1} == {"x"}


def test_misure_delle_piastrine_e_giunte_sfalsate():
    assert BA._split_run(13, False) == [8, 4, 1]
    assert BA._split_run(13, True) == [1, 4, 8]
    cells = np.zeros((2, 13), int)
    pieces = [p for p in BA.plan(cells, None, 0) if p["z"] == 1]
    joints = [{p["x"] for p in pieces if p["y"] == r} for r in (0, 1)]
    assert joints[0] != joints[1]


def test_rilievo_strati_alternati_e_pieni_sotto():
    cells = np.zeros((4, 4), int)
    levels = np.array([[1, 1, 1, 1], [1, 3, 3, 1], [1, 3, 2, 1], [1, 1, 1, 1]])
    pieces = BA.plan(cells, levels, 0)
    assert max(p["z"] for p in pieces) == 3
    for z in (1, 2, 3):
        cov, _c = _cover(pieces, z, cells.shape)
        assert (cov == (levels >= z)).all()
        assert {p["dir"] for p in pieces if p["z"] == z} == {"x" if z % 2 else "y"}


def test_mosaico_da_una_foto():
    r = BA.build(_photo(), mode="mosaico", width=20, n_colors=2, bed=(180, 180))
    assert r["studs"] == [20, 15] and r["layers"] == 2
    assert len(r["colors"]) == 2 and r["pieces"] > 30
    assert [s["layer"] for s in r["steps"]] == [0, 1]
    assert r["steps"][1]["map_png"][:4] == b"\x89PNG"
    assert sum(c["pieces"] for c in r["parts"]) == r["pieces"]
    assert all(c["plates"] and c["grams"] > 0 for c in r["parts"])
    assert r["size"][0] == pytest.approx(160.0)


def test_colori_scelti_e_foto_rovinata():
    r = BA.build(_photo(), width=12, colors=["#FFFFFF", "#F0C820", "#2060C0"], with_plates=False)
    assert "#F0C820" in r["colors"] and "#2060C0" in r["colors"]
    assert "#FFFFFF" not in r["colors"]         # colore che non serve: tolto
    with pytest.raises(BA.BrickArtError):
        BA.build(b"non sono una foto")
    with pytest.raises(BA.BrickArtError):
        BA.build(_photo(), mode="statua")


def test_api_anteprima_piatto_e_lavoro():
    from fastapi.testclient import TestClient

    from app import main

    with TestClient(main.app) as client:
        r = client.post("/api/fdm/brickart/preview",
                        data={"machine_id": "bambu_lab_a1_mini", "width": "16", "n_colors": "2"},
                        files={"file": ("sole.png", _photo(), "image/png")})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["steps"][0]["map_png_b64"] and j["preview"]
        c = j["parts"][0]
        assert c["plates"][0]["filename"].startswith("sole_mattoncini_")
        r = client.get(f"/api/fdm/brickart/{j['id']}/plate/{c['color']}/0")
        assert r.status_code == 200 and len(r.content) > 1000
        assert client.get(f"/api/fdm/brickart/{j['id']}/plate/{c['color']}/99").status_code == 404
        assert client.post("/api/fdm/brickart/job", json={"id": "zzz", "color": 0,
                                                          "machine_id": "bambu_lab_a1_mini"}).status_code == 410
        assert client.post("/api/fdm/brickart/preview", data={"machine_id": "nope"},
                           files={"file": ("x.png", _photo(), "image/png")}).status_code == 404
        r = client.post("/api/fdm/brickart/preview", data={"machine_id": "bambu_lab_a1_mini", "mode": "statua"},
                        files={"file": ("x.png", _photo(), "image/png")})
        assert r.status_code == 422


def test_un_dettaglio_nero_piccolo_resta_nero():
    im = Image.new("RGB", (400, 300), (240, 240, 235))
    d = ImageDraw.Draw(im)
    d.ellipse([110, 40, 290, 260], fill=(220, 40, 40))
    d.rectangle([170, 110, 230, 190], fill=(30, 30, 30))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    cells, pal, _rgb, _n = BA._grid(buf.getvalue(), 24, 3, False, None)
    assert len(pal) == 3
    assert min(pal.sum(1)) < 200  # c'e' il nero
    assert (cells == int(np.argmin(pal.sum(1)))).sum() >= 4


def test_foto_con_grana_esce_a_zone_nette():
    # prima ogni bottoncino prendeva la media dei colori: una foto con grana
    # usciva a puntini. Ora la foto passa «a fumetto» e ogni bottoncino vota
    rng = np.random.default_rng(1)
    im = Image.new("RGB", (480, 360), (200, 200, 190))
    d = ImageDraw.Draw(im)
    d.ellipse([140, 60, 340, 300], fill=(200, 60, 50))
    a = np.asarray(im, np.float32) + rng.normal(0, 28, (360, 480, 3))
    buf = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(buf, "PNG")
    cells, pal, _rgb, _n = BA._grid(buf.getvalue(), 32, 2, False, None)
    h, w = cells.shape
    inner = cells[h // 2 - 4:h // 2 + 4, w // 2 - 3:w // 2 + 3]
    outer = np.concatenate([cells[:3].ravel(), cells[-3:].ravel()])
    assert len(set(inner.ravel().tolist())) == 1
    assert len(set(outer.tolist())) == 1
    assert inner[0, 0] != outer[0]


def test_logo_con_linee_sottili_non_le_perde():
    # logo: righe nere di mezzo bottoncino su bianco (a 20 bottoncini su 160 px
    # un bottoncino e' 8 px, la riga 4): col voto a maggioranza sparivano
    im = Image.new("RGB", (160, 160), (250, 250, 250))
    d = ImageDraw.Draw(im)
    for x in range(20, 160, 40):
        d.rectangle([x, 10, x + 3, 150], fill=(10, 10, 10))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    assert BA._is_graphic(np.asarray(im, np.float32).reshape(-1, 3))
    cells, pal, _rgb, notes = BA._grid(buf.getvalue(), 20, 3, False, None)
    assert any("più sottili di un bottoncino" in n for n in notes)   # avviso
    light = int(np.argmax(pal.sum(1)))
    for x in range(20, 160, 40):
        col = cells[3:17, (x + 2) * 20 // 160]
        assert (col != light).mean() > 0.8      # la riga c'e' (nera o grigia)
    rng = np.random.default_rng(1)
    foto = np.clip(rng.normal(128, 40, (120, 160, 3)), 0, 255).astype(np.float32)
    assert not BA._is_graphic(foto.reshape(-1, 3))


def test_forme_semplici_niente_avviso_linee_sottili():
    im = Image.new("RGB", (400, 300), (20, 20, 20))
    d = ImageDraw.Draw(im)
    d.ellipse([100, 50, 300, 250], fill=(240, 240, 230))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    _c, _p, _r, notes = BA._grid(buf.getvalue(), 48, 2, False, None)
    assert not any("più sottili di un bottoncino" in n for n in notes)


def test_nitido_piastrelle_a_colori_con_fori():
    import zipfile

    r = BA.build(_photo(400, 300), mode="nitido", width=30, n_colors=2, bed=(180, 180))
    assert r["mode"] == "nitido" and r["studs"] == [30, 22]
    # 30 bottoncini su un piatto da 180 (20 al massimo): 2 x 2 piastrelle
    assert len(r["tiles"]) == 4 and r["pieces"] == 4
    assert sum(t["studs"][0] for t in r["tiles"][:2]) == 30
    t = r["tiles"][0]
    assert max(t["size"][:2]) <= 180 - 2 * BA.BED_MARGIN
    z = zipfile.ZipFile(io.BytesIO(t["3mf"]))
    assert "3D/Objects/object_1.model" in z.namelist()
    # la faccia sul piatto: il corpo parte da z=0 e i fori sono in alto
    body = BA._tile_body(np.ones((3, 4), bool), "normale")
    assert body.is_watertight
    full = (4 * 8 - 0.2) * (3 * 8 - 0.2) * BA.PLATE_H
    holes = 12 * np.pi * (4.95 / 2) ** 2 * BA.SHARP_HOLE   # 12 fori da 4,95 mm
    assert abs(body.volume - (full - holes)) < 0.02 * full
    assert r["steps"][0]["map_png"][:4] == b"\x89PNG" and r["preview"]


def test_nitido_senza_piatti_e_veloce_e_stima_i_grammi():
    r = BA.build(_photo(), mode="nitido", width=16, n_colors=2, with_plates=False)
    assert "3mf" not in r["tiles"][0]
    assert all(p["grams"] >= 0 for p in r["parts"]) and sum(p["grams"] for p in r["parts"]) > 10
