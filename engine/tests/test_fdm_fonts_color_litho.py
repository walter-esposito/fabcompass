"""Font scelti per Biglietto/Portachiavi, immagini PNG/JPEG come logo e
litofania a colori CMY + bianco (2026-11-15)."""
import base64
import collections
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import main as main_mod
from app.services.fdm import card3d, coaster3d, fonts3d, photo3d as ph


@pytest.fixture()
def client():
    return TestClient(main_mod.app)


# --- font ------------------------------------------------------------------

def test_font_disponibili_e_caricabili():
    ids = [f["id"] for f in fonts3d.faces()]
    assert ids[0] == "classico" and len(ids) >= 5
    for f in ids[1:]:
        assert fonts3d.sample_png(f).startswith(b"\x89PNG")
    with pytest.raises(ValueError):
        fonts3d.check_face("comic")


def test_font_rettangoli_dentro_la_riga():
    size = 5.0
    rects = fonts3d.text_rects("Mario Rossì gjpq", 10.0, 50.0, size, "arrotondato")
    w = fonts3d.text_width("Mario Rossì gjpq", size, "arrotondato")
    assert rects and w > 0
    for x0, y0, x1, y1 in rects:
        assert 10.0 - 1e-6 <= x0 < x1 <= 10.0 + w + 1e-6
        assert 50.0 - 1.4 * size - 1e-6 <= y0 < y1 <= 50.0 + 1e-6
    # spaziatura: piu' larga
    assert fonts3d.text_width("ABC", size, "pieno", 1.0) > fonts3d.text_width("ABC", size, "pieno")


def test_portachiavi_e_biglietto_con_font(client):
    for face in ("arrotondato", "corsivo", "alto"):
        r = client.post("/api/fdm/coaster/preview", json={
            "text": "Walter è qui", "diameter": 80, "hole": 0, "font_face": face})
        assert r.status_code == 200, r.text
        r = client.post("/api/fdm/card/preview", json={
            "name": "Mario Rossi", "role": "Fotografo", "font_face": face, "auto_fit": True})
        assert r.status_code == 200, r.text
    # classico invariato: le minuscole diventano maiuscole
    a = coaster3d.build_coaster_stl(coaster3d.CoasterParams(text="abc", diameter=50, hole=0))
    b = coaster3d.build_coaster_stl(coaster3d.CoasterParams(text="ABC", diameter=50, hole=0))
    assert a == b
    r = client.post("/api/fdm/coaster/preview", json={"text": "x", "font_face": "nessuno"})
    assert r.status_code == 422


def test_api_elenco_font(client):
    r = client.get("/api/fdm/fonts")
    assert r.status_code == 200
    fonts = r.json()["fonts"]
    assert fonts[0]["id"] == "classico" and "sample_png_b64" not in fonts[0]
    assert all(f.get("sample_png_b64") for f in fonts[1:])


# --- immagini PNG/JPEG come logo -------------------------------------------

def _logo(fmt="JPEG", bg="white", fg=(20, 20, 90), alpha=False):
    im = Image.new("RGBA" if alpha else "RGB", (200, 100), (0, 0, 0, 0) if alpha else bg)
    ImageDraw.Draw(im).rectangle([80, 20, 120, 80], fill=fg)
    buf = io.BytesIO()
    im.save(buf, fmt)
    return buf.getvalue()


def test_logo_scuro_su_bianco_jpeg():
    g = np.array(card3d.image_ink_grid(_logo("JPEG")))
    # il rettangolo scuro (ritagliato e centrato) e' l'inchiostro, non lo sfondo
    assert g[14, 14] and not g[0, 0]
    assert 0.2 < g.mean() < 0.8


def test_logo_png_trasparente_e_chiaro_su_scuro():
    g = np.array(card3d.image_ink_grid(_logo("PNG", fg=(0, 0, 0, 255), alpha=True)))
    assert g[14, 14] and not g[0, 0]
    g = np.array(card3d.image_ink_grid(_logo("PNG", bg="black", fg=(255, 255, 255))))
    assert g[14, 14] and not g[0, 0]
    with pytest.raises(ValueError, match="PNG o un JPEG"):
        card3d.image_ink_grid(b"nulla")


def test_api_logo_jpeg(client):
    b64 = base64.b64encode(_logo("JPEG")).decode()
    r = client.post("/api/fdm/coaster/preview", json={
        "text": "AB", "diameter": 60, "hole": 0, "logo_b64": b64})
    assert r.status_code == 200, r.text
    r = client.post("/api/fdm/card/preview", json={"name": "AB", "icon_b64": b64})
    assert r.status_code == 200, r.text


# --- litofania a colori ----------------------------------------------------

def _rgb_img():
    a = np.zeros((90, 120, 3), np.uint8)
    a[:, :40] = (220, 30, 30)
    a[:, 40:80] = (30, 160, 60)
    a[:, 80:] = (40, 60, 200)
    a[30:60, 45:75] = 250
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "PNG")
    return buf.getvalue()


def _closed(mesh):
    v, f = mesh
    e = collections.Counter()
    for a, b, c in f.tolist():
        for x, y in ((a, b), (b, c), (c, a)):
            e[(x, y)] += 1
    return all(n == 1 and e.get((y, x)) == 1 for (x, y), n in e.items())


def test_litofania_colori_parti_chiuse():
    r = ph.build_color_litho(_rgb_img(), ph.ColorLithoParams(width=60), preview=True)
    assert len(r["meshes"]) == 4 and len(r["grams"]) == 4
    for m in r["meshes"]:
        assert _closed(m) and ph.signed_volume(m) > 0
    # zona colore: ciano solo nella sua fascia di strati
    zl = ph._zone_levels(ph.ColorLithoParams())
    cz = r["meshes"][1][0][:, 2]
    assert cz.min() == pytest.approx(0) and cz.max() == pytest.approx(zl[5])
    yz = r["meshes"][3][0][:, 2]
    assert yz.min() == pytest.approx(zl[10]) and yz.max() == pytest.approx(zl[15])


def test_cmy_separazione():
    k, cmy = ph._cmy(np.array([[[1.0, 0.0, 0.0], [1, 1, 1], [0.5, 0.5, 0.5]]]))
    assert np.allclose(cmy[0, 0], [0, 1, 1])      # rosso = magenta + giallo
    assert np.allclose(cmy[0, 1], 0) and k[0, 1] == 0
    assert np.allclose(cmy[0, 2], 0) and k[0, 2] == pytest.approx(0.5)


def test_suggerimento_cmyw():
    spools = [{"id": i, "color": c, "material": "PLA", "remaining_g": 500}
              for i, c in enumerate(["#FAFAFA", "#10A0E0", "#E0108A", "#F5E020", "#101010"])]
    assert [s["id"] for s in ph.suggest_cmyw(spools)] == [0, 1, 2, 3]
    assert ph.suggest_cmyw(spools[:2]) == []


def test_api_litofania_colori(client):
    b64 = base64.b64encode(_rgb_img()).decode()
    r = client.post("/api/fdm/photo/preview", json={"image_b64": b64, "mode": "colori", "width": 60})
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["parts_stl_b64"]) == 4 and len(d["grams"]) == 4
    r = client.post("/api/fdm/photo/model", json={"image_b64": b64, "mode": "colori", "width": 50})
    assert r.status_code == 200
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(r.content))
    cfg = z.read("Metadata/model_settings.config").decode()
    assert cfg.count('key="extruder" value="4"') == 1
    assert "#00AEEF" in z.read("Metadata/project_settings.config").decode()


# --- loghi ad alta risoluzione (2026-11-15) --------------------------------

def test_logo_risoluzione_secondo_la_misura():
    assert card3d.ink_cells(5) == 28          # minimo
    assert card3d.ink_cells(15) == 60         # ~0,25 mm
    assert card3d.ink_cells(40) == 160
    assert card3d.ink_cells(200) == 240       # massimo
    g, n = card3d.decode_icon_b64(base64.b64encode(_logo("PNG")).decode(), 120)
    assert n == 120 and len(g) == 120 and len(g[0]) == 120


def test_logo_box_uniti_e_area_giusta():
    b64 = base64.b64encode(_logo("JPEG")).decode()
    p = coaster3d.CoasterParams(text="", diameter=60, hole=0, logo_b64=b64, logo_size=30)
    L = coaster3d._layout(p)
    n = len(L.logo_grid)
    assert n == card3d.ink_cells(30)
    boxes = coaster3d._feature_boxes(L, p)
    cells = sum(sum(r) for r in L.logo_grid)
    area = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in boxes)
    assert area == pytest.approx(cells * (30 / n) ** 2, rel=1e-6)
    assert len(boxes) < cells / 5           # corse unite: molti meno box


def test_api_anteprima_rilievo_logo(client):
    b64 = base64.b64encode(_logo("JPEG")).decode()
    r = client.post("/api/fdm/image/ink", json={"image_b64": b64, "size_mm": 40})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["cells"] == 160 and d["cell_mm"] == 0.25
    assert base64.b64decode(d["png_b64"]).startswith(b"\x89PNG")
    assert client.post("/api/fdm/image/ink", json={"image_b64": "QUJD"}).status_code == 422
    # portachiavi col solo logo: l'altezza conta il rilievo
    r = client.post("/api/fdm/coaster/preview", json={
        "text": "", "diameter": 60, "hole": 0, "logo_b64": b64, "logo_size": 30})
    assert r.status_code == 200 and r.json()["height_mm"] == pytest.approx(4.0)
