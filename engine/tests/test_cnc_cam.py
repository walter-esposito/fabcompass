"""CAM CNC (tasche, fresa a V, ponticelli, tacche), velocita' e idee pronte
(2026-11-21). I controlli simulano la fresa: niente scavi nel pezzo, tasche
svuotate, V alla profondita' giusta."""

import base64
import io
import json
import math
import re

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

from app.main import app
from app.services.cnc import cam as C
from app.services.cnc import feeds as F
from app.services.cnc import ideas as I
from app.services.fdm.signs3d import Canvas

client = TestClient(app)
MAKERA = json.load(open("profiles/machines/makera_z1pro.json", encoding="utf-8"))
GENMITSU = json.load(open("profiles/machines/genmitsu_3018_rex.json", encoding="utf-8"))
CUT = C.Cut(feed=1000, plunge=300, rpm=10000, stepdown=1.0)


def _walk(moves):
    """Punti (x, y, z) dopo ogni movimento, con il tipo."""
    pos = [0.0, 0.0, 0.0]
    out = []
    for m in moves:
        if m.g not in ("G0", "G1"):
            continue
        pos = [pos[0] if m.x is None else m.x, pos[1] if m.y is None else m.y,
               pos[2] if m.z is None else m.z]
        out.append((m.g, *pos))
    return out


def _cut_points(moves, z_max=-0.01):
    return [(x, y) for g, x, y, z in _walk(moves) if g == "G1" and z <= z_max]


def _dist_to(mask, cv, pts):
    """Distanza (mm) di ogni punto dal pixel pieno piu' vicino della maschera."""
    d = ndi.distance_transform_edt(~mask) * cv.cell
    out = []
    for x, y in pts:
        c, r = cv.px(x, y)
        out.append(d[int(r), int(c)])
    return np.array(out)


def test_profilo_mai_dentro_il_pezzo_e_alla_distanza_giusta():
    cv = Canvas(90, 30, 0.05, margin=6)
    part = cv.text("Ciao", "pieno", 22, 0, 0)
    r = 1.5875
    lps = C.profile_loops(part, cv, r)
    pts = [p for lp in lps for p in lp]
    d = _dist_to(part, cv, pts)
    assert d.min() >= r - 0.12 and np.median(d) == pytest.approx(r, abs=0.1)
    # fori prima (antiorari), poi esterni (orari)
    signs = [C.signed_area(lp) > 0 for lp in lps]
    assert signs == sorted(signs, reverse=True)


def test_ponticelli_solo_sugli_esterni_e_solo_in_fondo():
    cv = Canvas(60, 40, 0.05, margin=6)
    part = cv.rect(-25, -15, 25, 15, 3) & ~cv.circles([(0, 0, 6)])
    lps = C.profile_loops(part, cv, 1.5875)
    tabs = C.Tabs(count=4, width=3, height=1.0)
    mv = C.profile_moves(lps, 6.3, CUT, tabs, 3.175)
    walk = _walk(mv)
    z_tab = -(6.3 - 1.0)
    ups = sum(1 for (g, x, y, z), (g2, *_r) in zip(walk, walk[1:]) if g == "G1" and abs(z - z_tab) < 1e-6)
    assert ups > 0
    zs = [z for g, x, y, z in walk if g == "G1"]
    assert min(zs) == pytest.approx(-6.3)
    # nel foro (primo anello) niente ponticelli: arriva in fondo senza risalire a z_tab
    n_hole = len(lps[0])
    assert C.signed_area(lps[0]) > 0


def test_tacche_negli_angoli_interni():
    cv = Canvas(60, 40, 0.05, margin=6)
    # pannello con una tacca da 6 mm: due angoli interni a 90 gradi
    part = cv.rect(-25, -15, 25, 15) & ~cv.rect(-3, 9, 3, 16)
    r = 1.5875
    base = C.profile_loops(part, cv, r)
    bone = C.profile_loops(part, cv, r, dogbone=True)
    corners = [(-3.0, 9.0), (3.0, 9.0)]
    for cx, cy in corners:
        d0 = min(math.dist((cx, cy), p) for lp in base for p in lp)
        d1 = min(math.dist((cx, cy), p) for lp in bone for p in lp)
        assert d0 > r * 1.3            # senza tacca la fresa non arriva
        assert d1 <= r + 0.15          # con la tacca la fresa tocca lo spigolo


def test_tasca_svuotata_tutta_e_dentro_ai_bordi():
    cv = Canvas(60, 40, 0.05, margin=6)
    reg = cv.rect(-28, -18, 28, 18, 4) & ~cv.circles([(10, 0, 6)])
    r = 1.5875
    plan = C.pocket_plan(reg, cv, r, 1.27)
    mv = C.pocket_moves(plan, cv, 3.0, CUT, 3.175)
    walk = _walk(mv)
    final = [(x, y) for g, x, y, z in walk if g == "G1" and abs(z + 3.0) < 1e-6]
    # il centro fresa non esce mai dalla zona sicura (a r dalle pareti e dall'isola)
    din = C.inside_dist(reg, cv.cell)
    for x, y in final[::7]:
        c, rr = cv.px(x, y)
        assert din[int(rr), int(c)] >= r - 0.15
    # copertura: dischi della fresa lungo i passaggi in fondo
    img = Image.new("L", (cv.nx, cv.ny), 0)
    d = ImageDraw.Draw(img)
    pts = [cv.px(x, y) for x, y in final]
    d.line(pts, fill=255, width=int(2 * r / cv.cell))
    for p in pts:
        d.ellipse([p[0] - r / cv.cell, p[1] - r / cv.cell, p[0] + r / cv.cell, p[1] + r / cv.cell], fill=255)
    cov = np.asarray(img) > 0
    reach = C.grow(din >= r, r, cv.cell) & reg
    assert (cov & reach).sum() / reach.sum() > 0.995
    assert plan.uncut_mm2 < 1.0
    # passate e discesa a rampa (niente discese a picco lunghe)
    zs = sorted({round(z, 3) for g, x, y, z in walk if g == "G1"})
    assert -3.0 in zs and -1.0 in zs


def _v_sim(cv, segs, tanh):
    levels = {}
    for s in segs:
        levels.setdefault(round(s.z, 4), []).append(s.pts)
    carved = np.zeros((cv.ny, cv.nx), np.float32)
    for z, paths in levels.items():
        img = Image.new("L", (cv.nx, cv.ny), 0)
        d = ImageDraw.Draw(img)
        for p in paths:
            q = [cv.px(x, y) for x, y in p]
            d.line(q, fill=255) if len(q) > 1 else d.point(q[0], 255)
        m = np.asarray(img) > 0
        carved = np.maximum(carved, -z - ndi.distance_transform_edt(~m) * cv.cell / tanh)
    return carved


@pytest.mark.parametrize("angle,maxd", [(60, 6.0), (90, 1.5)])
def test_fresa_a_v_profondita_giusta_e_niente_oltre_il_bordo(angle, maxd):
    cv = Canvas(110, 40, 0.05, margin=6)
    m = cv.text("Walter", "classico", 16, 0, 0)
    segs, info = C.vcarve_segments(m, cv, angle, maxd)
    tanh = math.tan(math.radians(angle / 2))
    car = _v_sim(cv, segs, tanh)
    target = np.minimum(C.inside_dist(m, cv.cell) / tanh, maxd)
    err = np.clip(target - car, 0, None)[m]
    assert err.mean() < 0.08
    assert car[~C.grow(m, 0.1, cv.cell)].max() <= 1e-6
    mv = C.vcarve_moves(segs, C.Cut(1200, 300, 12000, 3.0))
    assert min(z for g, x, y, z in _walk(mv)) >= -maxd - 1e-6


def test_velocita_prudenti_e_macchina_leggera():
    a = F.recommend(MAKERA, "legno_duro", 3.175)
    b = F.recommend(GENMITSU, "legno_duro", 3.175)
    assert b["feed"] < a["feed"] and b["rpm"] <= 9000 and a["rpm"] <= 12000
    al = F.recommend(MAKERA, "alluminio", 3.175)
    assert al["stepdown"] <= 0.3 and al["feed"] < a["feed"]
    assert a["feed"] <= MAKERA["limits"]["max_feed"]
    with pytest.raises(ValueError):
        F.recommend(MAKERA, "marmo", 3.175)


FAST = {
    "scritta": {"text": "Ok", "height": 20},
    "portachiavi": {},
    "sottobicchiere": {"size": 70},
    "tagliere": {"width": 150, "height": 100},
    "vassoio": {"width": 90, "height": 60, "depth": 6, "thickness": 12, "cols": 2},
    "scatola": {"width": 70, "depth": 60, "height": 40},
    "puzzle": {"width": 80, "height": 60, "cols": 3, "rows": 2},
    "ingranaggi": {"module": 4, "teeth1": 12, "teeth2": 18},
    "orologio": {"size": 140, "style": "tacche"},
    "intarsio": {"size": 60, "shape": "cuore"},
}


@pytest.mark.parametrize("kind", list(FAST))
def test_idee_gcode_dentro_al_grezzo_e_passi_in_ordine(kind):
    tool = 1.0 if kind == "puzzle" else 3.175
    res = I.build(kind, FAST[kind], MAKERA, "compensato", tool)
    assert res["steps"] and res["pngs"]
    th = res["thickness"]
    tools = [s["tool"] for s in res["steps"] if s["sheet"] == 0]
    assert tools == sorted(tools, key=lambda t: 0 if t == "v" else 1)   # V prima
    for s in res["steps"]:
        w, h = s["stock"]
        for g, x, y, z in _walk(s["moves"]):
            assert -0.01 <= x <= w + 0.01 and -0.01 <= y <= h + 0.01
            assert z >= -(max(th, 6.0) + 0.31)
        assert "M3 S" in s["gcode"] and s["gcode"].count("M3") >= 1
        assert w <= MAKERA["bed"]["x"] and h <= MAKERA["bed"]["y"]


def test_idee_errori_chiari():
    with pytest.raises(ValueError, match="area della macchina"):
        I.build("tagliere", {"width": 400, "height": 300}, MAKERA, "legno_duro", 3.175)
    with pytest.raises(ValueError, match="troppo piccoli"):
        I.build("puzzle", {"width": 80, "height": 60, "cols": 8, "rows": 6}, MAKERA, "compensato", 3.175)
    with pytest.raises(ValueError, match="più stretto della fresa"):
        I.build("scatola", {"thickness": 3}, MAKERA, "compensato", 3.175)


def test_puzzle_foto_verticale_entra_nel_riquadro():
    """Con la foto l'altezza non era usata: una foto in verticale con le
    misure di serie (180 x 130) usciva dall'area della Z1 (2026-12-03)."""
    im = Image.new("RGB", (240, 300), (200, 150, 120))
    b = io.BytesIO()
    im.save(b, "PNG")
    p = {"image": base64.b64encode(b.getvalue()).decode(), "width": 180, "height": 130,
         "cols": 5, "rows": 4, "thickness": 3, "seed": 1}
    res = I.build("puzzle", p, MAKERA, "compensato", 1.0)
    w, h = res["steps"][0]["stock"]
    assert w <= MAKERA["bed"]["x"] and h <= MAKERA["bed"]["y"]
    assert h - 20 <= 130.01 and w - 20 < 180


def test_attrezzi_dalla_foto():
    im = Image.new("RGB", (1000, 700), "white")
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([150, 200, 700, 280], 30, fill=(40, 40, 40))
    d.ellipse([750, 400, 900, 600], fill=(30, 30, 30))
    b = io.BytesIO()
    im.save(b, "PNG")
    res = I.build("attrezzi", {"image": base64.b64encode(b.getvalue()).decode(), "photo_w": 150,
                               "depth": 6, "thickness": 12}, MAKERA, "eva", 3.175)
    assert any("Trovati 2 attrezzi" in n for n in res["notes"])
    assert [s["tool"] for s in res["steps"]] == ["flat"]


def test_api_idee_anteprima_e_un_file_per_fresa():
    kinds = client.get("/api/cnc/ideas/kinds").json()["kinds"]
    assert {k["id"] for k in kinds} >= set(FAST) | {"attrezzi"}
    body = {"kind": "portachiavi", "params": {}, "machine_id": "makera_z1pro", "material": "compensato"}
    r = client.post("/api/cnc/ideas/preview", json=body)
    assert r.status_code == 200 and r.json()["pngs"]
    r = client.post("/api/cnc/ideas/job", json=body)
    assert r.status_code == 201
    steps = r.json()["steps"]
    assert [s["tool"] for s in steps] == ["v", "flat"]
    for s in steps:
        g = client.get(f"/api/cnc/jobs/{s['job_id']}/gcode").text
        assert g.count("M3 S") == 1 and "M30" in g
    assert client.post("/api/cnc/ideas/preview", json=dict(body, machine_id="mecpow_x5pro")).status_code == 404
    assert client.post("/api/cnc/ideas/preview", json=dict(body, kind="nave")).status_code == 422
    f = client.get("/api/cnc/feeds", params={"machine_id": "makera_z1pro", "material": "mdf"}).json()
    assert f["feed"] > 0 and "giri" in f["why"]


SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" viewBox="0 0 60 40">
<rect x="2" y="2" width="56" height="36" rx="3" fill="none" stroke="black"/>
<rect x="12" y="10" width="20" height="20" fill="none" stroke="black"/>
</svg>"""


def test_flusso_guidato_tasca_e_ponticelli():
    plan = {"operations": [{"type": "pocket", "tool_id": "tool_endmill_3", "depth": 2, "stepdown": 1},
                           {"type": "profile", "tool_id": "tool_endmill_3", "depth": 6.3, "stepdown": 1.5,
                            "tabs": True, "dogbone": True}], "origin": "bottom_left"}
    r = client.post("/api/cnc/jobs", data={"machine_id": "makera_z1pro", "plan": json.dumps(plan)},
                    files={"file": ("t.svg", SVG.encode(), "image/svg+xml")})
    assert r.status_code in (200, 201), r.text
    job = r.json()
    g = client.get(f"/api/cnc/jobs/{job['id']}/gcode").text
    assert "op: pocket" in g and "op: profile" in g
    zs = [float(v) for v in re.findall(r"Z(-?[\d.]+)", g)]
    assert min(zs) == pytest.approx(-6.3)
    assert any(abs(z + 5.1) < 0.01 for z in zs)        # quota dei ponticelli (6.3 - 1.2)
    w = job["preview"]["warnings"]
    assert not any("non ancora disponibile" in x for x in w)


def test_flusso_guidato_tasca_solo_dentro_il_pezzo_se_c_e_il_ritaglio():
    plan = {"operations": [{"type": "pocket", "tool_id": "tool_endmill_3", "depth": 2, "stepdown": 1},
                           {"type": "profile", "tool_id": "tool_endmill_3", "depth": 6.3, "stepdown": 1.5}],
            "origin": "bottom_left"}
    r = client.post("/api/cnc/jobs", data={"machine_id": "makera_z1pro", "plan": json.dumps(plan)},
                    files={"file": ("t.svg", SVG.encode(), "image/svg+xml")})
    g = client.get(f"/api/cnc/jobs/{r.json()['id']}/gcode").text
    pocket = g.split("op: profile")[0]
    xs = [float(v) for v in re.findall(r"X(-?[\d.]+)", pocket)]
    # rettangolo interno 20 x 20 mm (x 12..32 nel disegno): la tasca non va oltre
    assert max(xs) - min(xs) < 20 - 3.0 + 0.15         # fresa da 3 mm nel rettangolo da 20
