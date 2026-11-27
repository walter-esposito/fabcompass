"""Laser: foto incise, scritte piene, idee, griglia di prova, copie e
incastro, prova del riquadro, potenza Grbl in base a $30 (2026-11-21)."""

import base64
import io
import re

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main as main_mod
from app.services.laser import ideas as I
from app.services.laser import raster as R

MECPOW = main_mod.MACHINES["mecpow_x5pro"].model_dump()
MAKERA = main_mod.MACHINES["makera_z1pro_laser"].model_dump()


def _png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _sfumatura():
    return _png(Image.linear_gradient("L").resize((200, 120)).convert("RGB"))


def _svg():
    return base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
                            b'viewBox="0 0 60 40"><path d="M5 5 H55 V35 H5 Z M20 15 H40 V25 H20 Z" '
                            b'fill="none" stroke="#000"/></svg>').decode()


# --- motore -------------------------------------------------------------

def test_contorni_esterni_antiorari_fori_orari():
    m = np.zeros((60, 60), bool)
    m[10:50, 10:50] = True
    m[25:35, 25:35] = False
    loops = R.mask_contours(m, 1.0, 0.0, 60.0)
    areas = sorted(R.signed_area(p) for p in loops)
    assert len(loops) == 2
    assert areas[0] == pytest.approx(-100, rel=0.05)     # foro 10x10, orario
    assert areas[1] == pytest.approx(1600, rel=0.05)     # esterno 40x40, antiorario
    assert R.signed_area(R.order_cuts(loops)[0]) < 0      # prima il foro


def test_righe_da_maschera_e_angolo():
    m = np.zeros((10, 20), bool)
    m[2:8, 5:15] = True
    rows = R.mask_to_rows(m, 1.0, 0.0, 10.0, 50, 3000)
    assert len(rows) == 6 and all(len(r) == 1 for r in rows)
    x0, y0, x1, y1, p, f = rows[0][0]
    assert (x0, x1, p, f) == (5.0, 15.0, 50, 3000) and y0 == y1
    diag = R.mask_to_rows(m, 0.2, 0.0, 10.0, 50, 3000, 45)
    s = diag[len(diag) // 2][0]
    assert abs(abs(s[2] - s[0]) - abs(s[3] - s[1])) < 0.3   # righe a 45 gradi


def test_retinature():
    burn = np.tile(np.linspace(0, 1, 100), (50, 1)).astype(np.float32)
    for mode in ("puntini", "retino", "soglia"):
        d = R.dither(burn, mode)
        assert set(np.unique(d)) <= {0.0, 1.0}
        assert d[:, :20].mean() < d[:, -20:].mean()        # piu' scuro = piu' puntini
    g = R.dither(burn, "sfumature")
    assert len(np.unique(g)) > 10


def test_gcode_grbl_potenza_su_s_max_e_spostamenti_spenti():
    prog = I.build("scritta", {"text": "AB"}, MECPOW)
    g, minutes = R.program_gcode(prog, MECPOW)
    assert "M4 S0" in g and g.rstrip().endswith("M2")
    ss = [float(x) for x in re.findall(r" S([\d.]+)", g)]
    assert max(ss) == pytest.approx(350)                  # 35% di $30=1000
    assert all(" S0" in line for line in g.splitlines() if line.startswith("G0 X") and "X0 Y0" not in line)
    assert minutes > 0


def test_gcode_makera():
    prog = I.build("scritta", {"text": "AB"}, MAKERA)
    g, _m = R.program_gcode(prog, MAKERA)
    assert "M321" in g.splitlines()[:6] and g.rstrip().endswith("M30")
    assert re.search(r"^M3 S35$", g, re.M)
    with pytest.raises(ValueError, match="puntini"):
        R.program_gcode(I.build("foto", {"image": _sfumatura(), "dither": "sfumature"}, MAKERA), MAKERA)


# --- generatori ----------------------------------------------------------

@pytest.mark.parametrize("kind,params", [
    ("foto", {"image": _sfumatura(), "width": 60}),
    ("foto", {"image": _sfumatura(), "frame": "cerchio"}),
    ("scritta", {"cut": "lettere"}), ("portachiavi", {}), ("portachiavi", {"shape": "lettere"}),
    ("targhetta", {}), ("sottobicchiere", {"deco": "raggi"}),
    ("sottobicchiere", {"deco": "foto", "image": _sfumatura()}), ("segnalibro", {}),
    ("prova", {}), ("prova", {"mode": "taglio"}), ("disegno", {"file": _svg(), "outline": "taglia"}),
])
def test_generatori(kind, params):
    prog = I.build(kind, params, MECPOW)
    x0, y0, x1, y1 = prog.bounds()
    assert x0 == pytest.approx(0, abs=0.01) and y0 == pytest.approx(0, abs=0.01)
    assert 5 < x1 < 400 and 5 < y1 < 400
    g, _m = R.program_gcode(prog, MECPOW)
    assert len(g.splitlines()) > 20
    assert R.program_png(prog)[:4] == b"\x89PNG"


def test_portachiavi_foro_tagliato_prima():
    prog = I.build("portachiavi", {}, MECPOW)
    cut = [op for op in prog.ops if isinstance(op, R.VectorOp)][0]
    assert len(cut.paths) == 2
    assert R.signed_area(cut.paths[0]) < 0                # il foro prima del contorno


def test_disegno_riempito_con_foro():
    prog = I.build("disegno", {"file": _svg()}, MECPOW)
    rows = prog.ops[0].rows
    mid = rows[len(rows) // 2]
    assert len(mid) == 2                                   # il foro centrale resta vuoto


def test_materiale_che_non_si_taglia():
    prog = I.build("targhetta", {}, MECPOW, material="ardesia")
    assert not any(isinstance(op, R.VectorOp) for op in prog.ops)
    assert any("non si taglia" in n for n in prog.notes)
    only = I.build("targhetta", {}, MECPOW, do_cut=False)
    assert not any(isinstance(op, R.VectorOp) for op in only.ops)


def test_preset_scalati_sulla_potenza():
    p33 = {m["id"]: m for m in I.presets(MECPOW)}
    p5 = {m["id"]: m for m in I.presets(MAKERA)}
    assert p33["compensato_3"]["engrave"]["speed"] > p5["compensato_3"]["engrave"]["speed"]
    assert p33["compensato_3"]["cut"]["passes"] < p5["compensato_3"]["cut"]["passes"]
    assert p33["ardesia"]["cut"] is None and p33["ardesia"]["invert"]


def test_prova_griglia_potenze_e_velocita():
    prog = I.build("prova", {"rows": 3, "cols": 2, "power_min": 20, "power_max": 80,
                             "speed_min": 1000, "speed_max": 2000}, MECPOW)
    segs = [s for r in prog.ops[0].rows for s in r]
    assert {s[4] for s in segs} >= {20.0, 50.0, 80.0}
    assert {s[5] for s in segs} >= {1000.0, 2000.0}


# --- copie, incastro, riquadro ------------------------------------------

def test_copie_a_griglia_e_incastro():
    prog = I.build("portachiavi", {"shape": "cuore"}, MECPOW)
    _grid, n_grid, _ = R.nest(prog, 30, 200, 200, 3, 2, smart=False)
    best, n_best, notes = R.nest(prog, 30, 200, 200, 3, 2, smart=True, rotate90=True)
    assert n_best >= n_grid >= 12
    x0, y0, x1, y1 = best.bounds()
    assert x0 >= 0 and y0 >= 0 and x1 <= 200 and y1 <= 200
    assert "secondo foglio" in notes[0]
    # dopo l'incastro: prima tutte le incisioni, poi i tagli
    kinds = ["r" if isinstance(op, R.RasterOp) else op.kind for op in best.ops]
    assert kinds[0] == "r" and kinds[-1] == "cut"


def test_copie_non_si_sovrappongono():
    prog = I.build("sottobicchiere", {}, MECPOW)
    out, n, _ = R.nest(prog, 4, 210, 210, 3, 2, smart=True)
    assert n == 4
    cut = [op for op in out.ops if isinstance(op, R.VectorOp)][0]
    centers = [np.mean(np.array(p), axis=0) for p in cut.paths]
    for i in range(len(centers)):
        for j in range(i + 1, len(centers)):
            assert np.hypot(*(centers[i] - centers[j])) > 95


def test_riquadro_gcode():
    g = R.frame_gcode((2, 2, 52, 32), MECPOW, "luce")
    assert "M3 S10" in g and g.count("G1 ") == 4
    g = R.frame_gcode((2, 2, 52, 32), MECPOW, "spento")
    assert "M3" not in g and all("S0" in ln for ln in g.splitlines() if ln.startswith("G1"))
    gm = R.frame_gcode((2, 2, 52, 32), MAKERA, "luce")
    assert "M323" in gm and "M324" in gm and gm.rstrip().endswith("M30")


# --- API -----------------------------------------------------------------

@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    return TestClient(main_mod.app)


def test_api_idee_anteprima_job_riquadro(client):
    kinds = client.get("/api/laser/ideas/kinds").json()["kinds"]
    assert {k["id"] for k in kinds} == set(I.KINDS)
    mats = client.get("/api/laser/presets?machine_id=mecpow_x5pro").json()
    assert mats["s_max"] == 1000 and len(mats["materials"]) == len(I.MATERIALS)
    r = client.post("/api/laser/ideas/preview", json={"kind": "portachiavi", "copies": 6,
                                                       "sheet_w": 150, "sheet_h": 100})
    assert r.status_code == 200 and r.json()["placed"] == 6
    r = client.post("/api/laser/ideas/job", json={"kind": "targhetta"})
    assert r.status_code == 201
    job = r.json()
    assert job["status"] == "ready" and job["preview"]["bounds"]["width"] > 100
    g = client.get(f"/api/laser/jobs/{job['id']}/gcode").text
    assert "M4 S0" in g
    fr = client.post(f"/api/laser/jobs/{job['id']}/frame?mode=spento").json()
    assert fr["dry_run"] is True and "G1" in fr["gcode"]
    bad = client.post("/api/laser/ideas/preview", json={"kind": "portachiavi", "params": {"size": 999}})
    assert bad.status_code == 422
    r = client.post("/api/laser/ideas/job", json={"kind": "targhetta", "machine_id": "snapmaker_u1"})
    assert r.status_code == 404


# ---- occhiello da portachiavi sulla foto (2026-11-21)

def _foto_b64():
    import base64
    import io as _io

    import numpy as _np
    from PIL import Image as _Image
    a = _np.full((200, 200, 3), 255, _np.uint8)
    yy, xx = _np.mgrid[:200, :200]
    a[(yy - 100) ** 2 + (xx - 100) ** 2 < 70 ** 2] = (60, 60, 60)
    b = _io.BytesIO()
    _Image.fromarray(a).save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


@pytest.mark.parametrize("frame", ["contorno", "cerchio", "rettangolo"])
@pytest.mark.parametrize("ring,axis", [("sopra", 1), ("sinistra", 0), ("destra", 0)])
def test_foto_occhiello_allunga_il_pezzo_e_fa_il_foro(frame, ring, axis):
    import json as _json
    mac = _json.load(open("profiles/machines/mecpow_x5pro.json", encoding="utf-8"))
    base = {"image": _foto_b64(), "width": 40, "frame": frame}
    a = I.build("foto", dict(base), mac)
    b = I.build("foto", dict(base, ring=ring), mac)
    ca = [op for op in a.ops if isinstance(op, R.VectorOp) and op.kind == "cut"][0]
    cb = [op for op in b.ops if isinstance(op, R.VectorOp) and op.kind == "cut"][0]
    assert len(cb.paths) == len(ca.paths) + 1                 # il foro dell'anellino
    sa = [a.bounds()[2] - a.bounds()[0], a.bounds()[3] - a.bounds()[1]]
    sb = [b.bounds()[2] - b.bounds()[0], b.bounds()[3] - b.bounds()[1]]
    assert sb[axis] > sa[axis] + 6                            # l'occhiello sporge
    assert abs(sb[1 - axis] - sa[1 - axis]) < 1.0
    # il foro e' il primo taglio (prima dei contorni esterni) ed e' ~5 mm
    hole = np.array(cb.paths[0])
    assert 4.5 < hole[:, 0].max() - hole[:, 0].min() < 6.0


def test_foto_occhiello_ignorato_senza_ritaglio():
    import json as _json
    mac = _json.load(open("profiles/machines/mecpow_x5pro.json", encoding="utf-8"))
    p = I.build("foto", {"image": _foto_b64(), "width": 40, "frame": "nessuno", "ring": "sopra"}, mac)
    assert not [op for op in p.ops if isinstance(op, R.VectorOp)]


# --- immagine facoltativa accanto alla scritta (2026-11-25) --------------

def _logo():
    im = Image.new("RGB", (120, 80), "white")
    from PIL import ImageDraw
    ImageDraw.Draw(im).ellipse((10, 10, 110, 70), fill="black")
    return _png(im)


@pytest.mark.parametrize("kind,extra", [
    ("scritta", {"pic_pos": "sopra"}),
    ("scritta", {"pic_pos": "sinistra", "cut": "rettangolo"}),
    ("scritta", {"text": "", "cut": "lettere"}),
    ("targhetta", {"pic_pos": "sinistra"}),
    ("targhetta", {"pic_pos": "sopra"}),
    ("targhetta", {"text": "", "text2": ""}),
    ("portachiavi", {}),
    ("portachiavi", {"text": ""}),
])
@pytest.mark.parametrize("pic", ["foto", "disegno"])
def test_scritte_con_immagine(kind, extra, pic):
    key = "pic_photo" if pic == "foto" else "pic_draw"
    img = _sfumatura() if pic == "foto" else _logo()
    prog = I.build(kind, {"pic": pic, key: img, **extra}, MECPOW)

    def segs(pr):
        return [g for o in pr.ops if isinstance(o, R.RasterOp) for row in o.rows for g in row]

    def burn(pr, keep=lambda g: True):
        return sum(abs(g[2] - g[0]) for g in segs(pr) if keep(g))
    assert burn(prog) > 0
    if extra.get("text", "x"):
        # dove c'e' l'immagine si incide di piu' che con la sola scritta (in
        # una delle due meta' della targa: con l'immagine sopra la scritta si
        # rimpicciolisce, e in tutto si puo' incidere anche meno)
        plain = I.build(kind, {k: v for k, v in extra.items() if k != "pic_pos"}, MECPOW)
        ys = [g[1] for g in segs(prog) + segs(plain)]
        mid = (min(ys) + max(ys)) / 2
        assert any(burn(prog, lambda g, s=s: (g[1] > mid) == s) > burn(plain, lambda g, s=s: (g[1] > mid) == s)
                   for s in (True, False))


def test_immagine_obbligatoria_se_scelta():
    with pytest.raises(ValueError):
        I.build("scritta", {"pic": "foto"}, MECPOW)


# ---- SVG per Bambu Suite / MakerWorld (2026-11-27)

def _svg_parts(svg):
    import xml.etree.ElementTree as ET
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    return root, root.findall(f"{ns}path"), root.findall(f"{ns}image")


def test_svg_colori_per_lavorazione_e_misure():
    prog = I.build("portachiavi", {}, MECPOW)
    root, paths, imgs = _svg_parts(R.program_svg(prog, "prova"))
    x0, y0, x1, y1 = prog.bounds()
    assert root.get("width") == f"{x1 - x0:.3f}mm" and root.get("viewBox").startswith("0 0 ")
    fills = [p for p in paths if p.get("fill") == R.SVG_FILL]
    cuts = [p for p in paths if p.get("stroke") == R.SVG_CUT]
    assert fills and cuts and not imgs
    # tutto dentro il riquadro
    import re
    nums = [float(v) for p in paths for v in re.findall(r"-?\d+\.\d+", p.get("d"))]
    assert min(nums) >= -0.5 and max(nums) <= max(x1 - x0, y1 - y0) + 0.5


def test_svg_foto_diventa_immagine_a_toni():
    import base64, io
    from PIL import Image
    prog = I.build("scritta", {"pic": "foto", "pic_photo": _sfumatura()}, MECPOW)
    _root, _paths, imgs = _svg_parts(R.program_svg(prog))
    assert len(imgs) == 1
    href = imgs[0].get("{http://www.w3.org/1999/xlink}href")
    im = Image.open(io.BytesIO(base64.b64decode(href.split(",", 1)[1])))
    a = np.asarray(im)
    assert a.min() < 100 and a.max() == 255      # bruciato e bianco


def test_api_svg_scaricabile():
    from fastapi.testclient import TestClient
    r = TestClient(main_mod.app).post("/api/laser/ideas/svg", json={"kind": "scritta", "params": {"text": "Ciao"}})
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert 'filename="orcaforge_scritta.svg"' in r.headers["content-disposition"]
    assert R.SVG_CUT in r.text or R.SVG_FILL in r.text
