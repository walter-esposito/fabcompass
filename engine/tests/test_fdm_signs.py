"""Insegne e retrò (fdm/signs3d, 2026-11-20): motore a strati + 7 generatori."""

import base64
import math
import io
import os
import re
import subprocess
import zipfile

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.fdm import pipeline, slicer
from app.services.fdm import signs3d as S


def _closed(mesh):
    v, f = mesh
    tm = trimesh.Trimesh(v, f, process=False)
    return tm.is_watertight and tm.is_winding_consistent and tm.volume > 0, tm


# --- motore ---------------------------------------------------------------

def test_extrude_chiuso_e_volume_giusto():
    cv = S.Canvas(40, 30, 0.2)
    m = cv.ellipse(-8, 0, 9) | cv.rect(2, -8, 16, 8, 2)
    m &= ~cv.ellipse(-8, 0, 3)                       # un buco
    m |= cv.polygon(S.star_pts(10, 10, 5))
    ok, tm = _closed(S.extrude(m, 1.0, 3.0, cv))
    assert ok
    area = S.no_diagonals(m).sum() * cv.cell ** 2
    assert tm.volume == pytest.approx(area * 2.0, rel=1e-6)
    assert tm.bounds[0][2] == pytest.approx(1.0) and tm.bounds[1][2] == pytest.approx(3.0)


def test_pixel_in_diagonale_non_rompono_il_solido():
    cv = S.Canvas(4, 4, 1.0, margin=2)
    m = cv.blank()
    m[3, 3] = m[4, 4] = m[3, 6] = m[4, 5] = True      # solo spigoli in comune
    ok, _tm = _closed(S.extrude(m, 0, 1, cv))
    assert ok


def test_riempie_i_buchi_e_allarga():
    cv = S.Canvas(30, 30, 0.2)
    ring = cv.ellipse(0, 0, 10) & ~cv.ellipse(0, 0, 5)
    assert S.fill_holes(ring).sum() == cv.ellipse(0, 0, 10).sum()
    big = S.dilate(cv.ellipse(0, 0, 5), 2.0, cv.cell)
    assert S.bbox(big, cv)[2] == pytest.approx(7.0, abs=0.4)
    assert S.erode(big, 2.0, cv.cell).sum() == pytest.approx(cv.ellipse(0, 0, 5).sum(), rel=0.05)


def test_dettagli_sottili_segnalati():
    cv = S.Canvas(60, 20, 0.1)
    thin = cv.rect(-25, 0, 25, 0.5)
    thick = cv.rect(-25, 0, 25, 2.0)
    assert S.is_thin(thin, cv.cell)
    assert not S.is_thin(thick, cv.cell)


RETRO = ["neon", "videogioco", "targa", "ricercato", "synthwave", "spiaggia", "controller"]


@pytest.mark.parametrize("kind", RETRO)
def test_ogni_generatore_parti_chiuse(kind):
    m = S.build(kind, None, preview=True)
    assert len(m.parts) >= 2
    assert m.parts[0].color == 0
    for pt in m.parts:
        ok, _ = _closed(pt.mesh)
        assert ok, pt.name
    assert 10 < m.width <= 260 and 10 < m.depth <= 260
    assert m.view is not None and S.view_png(m)[:8] == b"\x89PNG\r\n\x1a\n"


def test_neon_strati_e_asole():
    m = S.build("neon", {"text": "Ciao"}, preview=True)
    names = [p.name for p in m.parts]
    assert names == ["Fondo", "Alone", "Tubi (sopra)"]
    zs = [(round(p.mesh[0][:, 2].min(), 2), round(p.mesh[0][:, 2].max(), 2)) for p in m.parts]
    assert zs == [(0.0, 3.2), (3.2, 4.0), (4.0, 5.0)]     # alone sul fondo, tubi sull'alone
    # le asole tolgono materiale dal retro
    no = S.build("neon", {"text": "Ciao", "hang": "nessuno"}, preview=True)
    v1 = _closed(m.parts[0].mesh)[1].volume
    v0 = _closed(no.parts[0].mesh)[1].volume
    assert v1 < v0 - 50


def test_neon_scritta_lunga_rimpicciolita():
    m = S.build("neon", {"text": "Officina del Maker", "height": 60}, preview=True)
    assert m.sizes["letter_height"] < 40
    assert any("ridotte" in n for n in m.notes)
    assert m.width < 250


def test_portachiavi_stili_e_anello():
    for st in ("scritta", "titolo", "risultato", "stelle", "punteggio"):
        m = S.build("videogioco", {"style": st}, preview=True)
        assert m.width < 100, st
    with_ring = S.build("videogioco", {"ring": "sinistra"}, preview=True)
    without = S.build("videogioco", {"ring": "nessuno"}, preview=True)
    assert with_ring.width > without.width + 8
    stars = S.build("videogioco", {"style": "stelle", "stars": 2}, preview=True)
    assert {p.color for p in stars.parts} == {0, 1, 2}   # piene nel colore dei dettagli


def test_controllo_campi():
    with pytest.raises(ValueError, match="da 15 a 80"):
        S.build("neon", {"height": 200})
    with pytest.raises(ValueError, match="al massimo"):
        S.build("targa", {"text": "X" * 30})
    with pytest.raises(ValueError, match="scegli fra"):
        S.build("synthwave", {"shape": "esagono"})
    with pytest.raises(ValueError, match="tipo non valido"):
        S.build("drago", {})
    with pytest.raises(ValueError, match="font a puntini"):
        S.build("videogioco", {"face": "classico", "text": "CIAO#"})
    with pytest.raises(ValueError, match="colori"):
        S.build("neon", None, colors=["#ffffff"])


def test_un_colore_tutto_filamento_1():
    m = S.build("targa", None, multicolor=False, preview=True)
    assert {p.color for p in m.parts} == {0}
    assert set(np.unique(m.view)) <= {-1, 0}


def test_supporto_controller():
    m = S.build("controller", {"count": "2"}, preview=True)
    one = S.build("controller", {"count": "1"}, preview=True)
    assert m.width > one.width + 80
    stand = _closed(m.parts[0].mesh)[1]
    assert stand.bounds[0][2] == pytest.approx(0.0)
    # scritta in rilievo sulla faccia davanti (y = 0, 1 mm in fuori)
    tag = m.parts[1].mesh[0]
    assert tag[:, 1].min() == pytest.approx(-1.0) and tag[:, 1].max() == pytest.approx(0.0)


# --- API ------------------------------------------------------------------

@pytest.fixture()
def client():
    return TestClient(main_mod.app)


def test_api_tipi_e_anteprima(client):
    kinds = client.get("/api/fdm/retro/kinds").json()["kinds"]
    assert [k["id"] for k in kinds] == list(S.KINDS) and len(kinds) == 42  # + stencil, rilievo, oggetto3d (2026-11-23), pupazzetto (2026-12-01), mattoncino e pezzo_catalogo (2026-12-04), 10 generatori (2026-12-10), quadrante da polso (2026-12-11), tessuto a maglie, stampa sul tulle, borsa, vestiti, cintura, scarpe e tenda a piastrine (2026-12-15)
    neon = kinds[0]
    face = next(f for f in neon["fields"] if f["key"] == "face")
    assert face["type"] == "choice" and ["corsivo", "Corsivo"] in face["options"]
    r = client.post("/api/fdm/retro/preview", json={"kind": "targa", "params": {"text": "AB 123"}})
    assert r.status_code == 200
    d = r.json()
    assert [p["filament"] for p in d["parts"]] == [1, 2, 3]
    assert d["width_mm"] == pytest.approx(180, abs=1)
    assert base64.b64decode(d["view_png_b64"])[:4] == b"\x89PNG"
    assert d["filename"] == "targa_AB123.3mf"
    bad = client.post("/api/fdm/retro/preview", json={"kind": "targa", "params": {"width": 999}})
    assert bad.status_code == 422 and "Larghezza" in bad.json()["detail"]


def test_api_3mf_a_colori(client):
    r = client.post("/api/fdm/retro/model", json={"kind": "synthwave", "copies": 2})
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    cfg = z.read("Metadata/model_settings.config").decode()
    assert cfg.count('key="extruder" value="4"') >= 2      # 4 colori, 2 copie
    r = client.post("/api/fdm/retro/job", json={"kind": "neon", "machine_id": "nessuna"})
    assert r.status_code == 404


def test_slicer_non_ruota_i_pezzi(monkeypatch, tmp_path):
    """OrcaSlicer di default gira i pezzi sul piatto (insegne a 90 gradi o
    storte): sempre --allow-rotations=0 (forma con '=', altrimenti 0 e'
    letto come un file)."""
    exe = tmp_path / "orca-slicer.exe"
    exe.write_text("")
    monkeypatch.setenv("ORCA_TEST_PATH", str(exe))
    machine = {"name": "Prova", "slicer": {"executable": "orca-slicer", "env": "ORCA_TEST_PATH",
                                           "search_paths": []}}
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 1, "", "stop")

    monkeypatch.setattr(slicer.subprocess, "run", fake_run)
    model = tmp_path / "pezzo.stl"
    model.write_bytes(b"solid x\nendsolid x\n")
    with pytest.raises(slicer.FdmSlicerError):
        slicer.run_slicer(machine, model, tmp_path / "job")
    cmd = seen["cmd"]
    assert "--allow-rotations=0" in cmd
    assert cmd[cmd.index("--arrange") + 2] == str(model)


ORCA = os.environ.get("ORCASLICER_PATH", "")


@pytest.mark.skipif(not (ORCA and os.path.exists(ORCA)),
                    reason="OrcaSlicer assente (impostare ORCASLICER_PATH)")
def test_e2e_u1_neon_tre_colori_dritto(tmp_path):
    body = main_mod.RetroIn(kind="neon", params={"text": "Ciao"})
    f = tmp_path / "neon.3mf"
    m = main_mod._retro_build(body, False)
    f.write_bytes(main_mod._retro_3mf(body, m))
    res = pipeline.generate(f, main_mod.MACHINES["snapmaker_u1"])
    g = open(res["gcode_path"], encoding="utf-8", errors="replace").read()
    tools = set(re.findall(r"^T(\d)\s*$", g, re.M))
    assert {"0", "1", "2"} <= tools
    b = res["preview"]["bounds"]
    # dritto: largo come il disegno, non girato
    assert b["width"] == pytest.approx(m.width, abs=1.5)
    assert b["height"] == pytest.approx(m.depth, abs=1.5)


# --- Idee da stampare (fdm/ideas3d + cutout, 2026-11-20) ---------------------

from PIL import Image, ImageDraw  # noqa: E402

from app.services.fdm import cutout  # noqa: E402
from app.services.fdm import ideas3d  # noqa: E402,F401


def _png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _figura_trasparente():
    """Omino a 3 colori su sfondo trasparente (niente modello da scaricare)."""
    im = Image.new("RGBA", (200, 400), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([70, 10, 130, 70], fill=(230, 180, 150, 255))       # testa
    d.rectangle([60, 70, 140, 250], fill=(30, 60, 140, 255))      # corpo
    d.rectangle([60, 250, 95, 390], fill=(40, 40, 40, 255))       # gambe
    d.rectangle([105, 250, 140, 390], fill=(40, 40, 40, 255))
    return _png(im)


def _disegno():
    im = Image.new("RGB", (300, 300), (255, 255, 255))
    ImageDraw.Draw(im).polygon([(150, 20), (280, 280), (20, 280)], fill=(0, 0, 0))
    return _png(im)


NEW_KINDS = ["formina", "timbro", "portafoto", "vaso", "scatola", "medaglietta"]


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_idee_parti_chiuse(kind):
    m = S.build(kind, None, preview=True)
    for pt in m.parts:
        ok, _ = _closed(pt.mesh)
        assert ok, pt.name
    assert S.view_png(m)[:4] == b"\x89PNG"


def test_sagoma_da_png_trasparente():
    m = S.build("sagoma", {"image": _figura_trasparente(), "height": 80, "name": "LUCA"},
                preview=True)
    assert m.auto_colors and len(m.colors) == 4 and m.colors[0] == "#ffffff"
    assert {p.color for p in m.parts} == {0, 1, 2, 3}
    for pt in m.parts:
        assert _closed(pt.mesh)[0], pt.name
    fig = [p for p in m.parts if p.name == "Retro e bordo"][0].mesh[0]
    assert fig[:, 1].max() - fig[:, 1].min() == pytest.approx(80 + 7 + 3.2, abs=2)
    base = [p for p in m.parts if p.name == "Base"][0].mesh[0]
    assert base[:, 2].max() == pytest.approx(10.0)
    # colori scelti da me: si usano quelli passati
    mine = S.build("sagoma", {"image": _figura_trasparente(), "palette": "miei"},
                   colors=["#ffffff", "#ff0000", "#00ff00", "#0000ff"], preview=True)
    assert mine.colors == ["#ffffff", "#ff0000", "#00ff00", "#0000ff"]


def test_sagoma_senza_foto():
    with pytest.raises(ValueError, match="Carica"):
        S.build("sagoma", None, preview=True)


def test_ritaglio_ripiego_senza_modello(monkeypatch):
    """Senza modello (offline) si stima lo sfondo dai bordi."""
    monkeypatch.setattr(cutout, "_u2net", lambda *a: (_ for _ in ()).throw(OSError("offline")))
    im = Image.new("RGB", (200, 200), (200, 220, 240))
    ImageDraw.Draw(im).ellipse([50, 50, 150, 150], fill=(200, 30, 30))
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    mask, _rgb, how = cutout.subject_mask(buf.getvalue(), "persona")
    assert how == "sfondo"
    assert abs(mask.sum() - math.pi * 50 ** 2) < 0.1 * math.pi * 50 ** 2


def test_formina_da_disegno_e_forme():
    m = S.build("formina", {"source": "immagine", "image": _disegno(), "size": 60}, preview=True)
    v = m.parts[0].mesh[0]
    assert v[:, 2].max() == pytest.approx(15.0)
    assert 55 < m.width < 72                                      # 60 + bordo largo
    for shape in ("cuore", "stella", "fiore", "albero", "orsetto", "luna"):
        assert _closed(S.build("formina", {"shape": shape}, preview=True).parts[0].mesh)[0]


def test_vaso_modalita_vaso_e_portapenne():
    v = S.build("vaso", {"kind": "vaso"}, preview=True)
    assert v.process_set["spiral_mode"] == "1"
    pp = S.build("vaso", {"kind": "portapenne", "pattern": "sfaccettato", "waves": 6}, preview=True)
    assert pp.process_set == {}
    ok, tm = _closed(pp.parts[0].mesh)
    assert ok
    full = _closed(v.parts[0].mesh)[1]
    assert tm.volume < 0.4 * full.volume                          # e' cavo


def test_scatola_coperchio_e_scritta_a_specchio():
    m = S.build("scatola", {"text": "VITI"}, preview=True)
    names = [p.name for p in m.parts]
    assert names == ["Scatola", "Coperchio", "Scritta"]
    lid = m.parts[1].mesh[0]
    txt = m.parts[2].mesh[0]
    # la scritta sta sul coperchio, nei primi strati (lato del piatto)
    assert lid[:, 0].min() < txt[:, 0].min() and txt[:, 0].max() < lid[:, 0].max()
    assert txt[:, 2].max() == pytest.approx(0.6)
    without = S.build("scatola", {"lid": "no"}, preview=True)
    assert [p.name for p in without.parts] == ["Scatola"]


def test_medaglietta_due_lati_a_filo():
    m = S.build("medaglietta", {"name": "Rex", "phone": "333 111"}, preview=True)
    back = [p for p in m.parts if p.name.startswith("Telefono")][0].mesh[0]
    front = [p for p in m.parts if p.name == "Nome"][0].mesh[0]
    assert back[:, 2].max() == pytest.approx(0.6)                # dietro, sul piatto
    assert front[:, 2].min() == pytest.approx(2.6) and front[:, 2].max() == pytest.approx(3.2)
    assert max(p.mesh[0][:, 2].max() for p in m.parts) == pytest.approx(3.2)   # tutto a filo


def test_timbro_a_specchio():
    m = S.build("timbro", {"text": "L", "text2": "", "border": "no"}, preview=True)
    ink = m.parts[1].mesh[0]
    # "L" a specchio: il tratto verticale finisce a DESTRA
    top = ink[ink[:, 1] > ink[:, 1].max() - 2]
    assert top[:, 0].mean() > ink[:, 0].mean()
    assert ink[:, 2].min() == pytest.approx(4.0)


def test_lampada_base_e_litofania():
    im = Image.linear_gradient("L").resize((300, 200)).convert("RGB")
    m = S.build("lampada", {"image": _png(im), "diameter": 70, "height": 80}, preview=True)
    assert m.process_set["layer_height"] == "0.12"
    lit, base = m.parts[0].mesh[0], m.parts[1].mesh[0]
    assert lit[:, 2].max() == pytest.approx(80, abs=1.5)
    assert base[:, 2].max() == pytest.approx(20.0)
    assert m.image_png[:4] == b"\x89PNG"


def test_api_sagoma_colori_dalla_foto(client):
    r = client.post("/api/fdm/retro/preview",
                    json={"kind": "sagoma", "params": {"image": _figura_trasparente()}})
    assert r.status_code == 200
    d = r.json()
    assert d["colors"] and d["colors"][0] == "#ffffff"
    r = client.post("/api/fdm/retro/preview", json={"kind": "targa"})
    assert r.json()["colors"] is None


@pytest.mark.skipif(not (ORCA and os.path.exists(ORCA)),
                    reason="OrcaSlicer assente (impostare ORCASLICER_PATH)")
def test_e2e_u1_vaso_in_modalita_vaso(tmp_path):
    body = main_mod.RetroIn(kind="vaso", params={"height": 40, "diameter": 50})
    m = main_mod._retro_build(body, False)
    f = tmp_path / "vaso.3mf"
    f.write_bytes(main_mod._retro_3mf(body, m))
    res = pipeline.generate(f, main_mod.MACHINES["snapmaker_u1"], {"process_set": m.process_set})
    g = open(res["gcode_path"], encoding="utf-8", errors="replace").read()
    assert re.search(r"^; spiral_mode = 1", g, re.M)


def test_idee_da_foto_campi_per_la_pagina_a_passi():
    """2026-11-25: le idee «Dalle foto» hanno una pagina a passi (foto, forma
    e misure, colori): le scelte su come leggere la foto vanno al passo «La
    foto» (section="foto"); il dettaglio dell'oggetto 3D è a parole."""
    from app.services.fdm import signs3d as S
    ks = {k["id"]: k for k in S.kinds() if k["group"] == "Dalle foto"}
    assert {"sagoma", "lampada", "rilievo", "oggetto3d"} <= set(ks)
    foto = {k: sorted(f["key"] for f in ks[k]["fields"] if f.get("section") == "foto") for k in ks}
    assert foto["sagoma"] == ["subject"] and foto["lampada"] == ["fit"]
    assert foto["rilievo"] == ["source", "subject"] and foto["oggetto3d"] == []
    q = next(f for f in ks["oggetto3d"]["fields"] if f["key"] == "quality")
    assert [o[0] for o in q["options"]] == ["96", "128", "256", "512"]
    assert not any(ch.isdigit() for _v, lab in q["options"][:2] for ch in lab)


def test_ricercato_con_foto_al_centro():
    """Manifesto «Ricercato» con il ritratto al centro (2026-11-25): piu'
    alto, foto a righe (o bianco e nero) nel colore delle scritte."""
    import base64
    import io

    from PIL import Image, ImageDraw

    im = Image.linear_gradient("L").resize((200, 200)).convert("RGB")   # tutti i grigi
    d = ImageDraw.Draw(im)
    d.ellipse((50, 30, 150, 170), fill=(40, 40, 40))
    d.ellipse((75, 70, 95, 90), fill=(240, 240, 240))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    b = base64.b64encode(buf.getvalue()).decode()
    senza = S.build("ricercato", {}, None, preview=True)
    for style in ("righe", "contrasto"):
        m = S.build("ricercato", {"photo": b, "photo_style": style, "photo_bg": "tieni"}, None, preview=True)
        assert m.depth > senza.depth + 20
    # contrasto e chiaro/scuro: piu' scura = piu' inchiostro
    def ink(tone, contrast="forte"):
        m = S.build("ricercato", {"photo": b, "photo_bg": "tieni", "photo_tone": tone,
                                  "photo_contrast": contrast}, None, preview=True)
        return int((m.view == 1).sum())
    assert ink(2) < ink(5) < ink(8)
    for c in ("normale", "forte", "molto"):
        assert ink(5, c) > 0
    for style in ("righe", "contrasto"):
        m = S.build("ricercato", {"photo": b, "photo_style": style, "photo_bg": "tieni"}, None, preview=True)
        assert m.depth > senza.depth + 20   # foto: manifesto piu' alto
        assert 1 in S.used_colors(m)
