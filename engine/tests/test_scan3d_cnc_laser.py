"""«Copia un oggetto» verso CNC (rilievo, due metà) e laser (fette)."""

import json

import manifold3d as mf
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import app
from app.services.cnc import ideas as CI
from app.services.cnc import simulate as SIM
from app.services.laser import ideas as LI
from app.services.laser import raster as R
from app.services.scan3d import shape as SP
from app.services.scan3d import sheet as SH
from app.services.scan3d import solid as SO
from app.services.scan3d import store as ST

SID = "0123456789ab"
CNC = {"id": "x", "bed": {"x": 200, "y": 200, "z": 100}, "spindle": {"max_rpm": 12000},
       "limits": {"max_feed": 2000, "max_rapid": 3000}, "gcode_dialect": "grbl"}


def _statuina():
    """Corpo, testa, due orecchie separate, un braccio solo a destra (x+) e un
    naso davanti (y-): si riconosce ogni lato."""
    m = mf.Manifold.cylinder(40, 16, 12, 64)
    m += mf.Manifold.sphere(13, 48).translate((0, 0, 48))
    m += mf.Manifold.cylinder(14, 4, 2, 24).translate((-7, 0, 56))
    m += mf.Manifold.cylinder(14, 4, 2, 24).translate((7, 0, 56))
    m += mf.Manifold.cube((14, 8, 6)).translate((10, -4, 20))
    m += mf.Manifold.sphere(3, 24).translate((0, -13, 48))
    me = m.to_mesh()
    return np.asarray(me.vert_properties)[:, :3].astype(float), np.asarray(me.tri_verts).astype(int)


@pytest.fixture()
def scan(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SCANS_DIR", tmp_path)
    d = tmp_path / SID
    d.mkdir()
    v, f = _statuina()
    np.savez(d / "superficie.npz", v=v, f=f)
    (d / "pezzo.stl").write_bytes(SO.stl(v, f))
    (d / "scan.json").write_text(json.dumps({"name": "Gatto", "created": 1, "options": {}}), encoding="utf-8")
    (d / "stato.json").write_text(json.dumps({"state": "done", "real": True, "size_mm": [40, 32, 70]}),
                                  encoding="utf-8")
    return SID


def test_misura_corretta_dall_utente(scan):
    v, _f, name = SP.load(scan)
    assert name == "Gatto" and np.ptp(v[:, 2]) == pytest.approx(70, abs=0.01)
    before = SP.stamp(scan)
    import os
    ST.resize(scan, 140)
    os.utime(config.SCANS_DIR / SID / "pezzo.stl", (before + 5, before + 5))
    v, _f, _n = SP.load(scan)
    assert np.ptp(v[:, 2]) == pytest.approx(140, abs=0.01) and SP.stamp(scan) != before


def test_lati_non_specchiati(scan):
    v, f, _ = SP.load(scan)
    for side, right in (("davanti", 1), ("dietro", -1)):
        h, x0, _y = SP.heights(SP.turn(v, side), f, 0.2)
        ears = np.flatnonzero(np.isfinite(h[5]))             # le orecchie: il braccio sta dall'altra parte
        assert (x0 + ears.mean() * 0.2) * right < -2
    # il naso si vede da davanti
    front, _x, _y = SP.heights(SP.turn(v, "davanti"), f, 0.2)
    back, _x, _y = SP.heights(SP.turn(v, "dietro"), f, 0.2)
    assert front.max() > back.max() - 0.5
    # confronto con la sezione esatta: nessun buco nella mappa
    top, _x, _y = SP.heights(SP.turn(v, "alto"), f, 0.2)
    m = mf.Manifold(mf.Mesh(v.astype(np.float32), f.astype(np.uint32)))
    assert np.isfinite(top).sum() * 0.04 == pytest.approx(m.project().area(), rel=0.02)


def _solco(res, th, tool=3.175):
    return SIM.simulate_steps([(res["steps"][0]["gcode"], tool, None)], th)


def test_rilievo(scan):
    r = CI.build("oggetto", {"scan": scan}, CNC, "legno_duro", 3.175)
    assert r["sheets"] == 1 and len(r["steps"]) == 1
    z = [m.z for m in r["steps"][0]["moves"] if m.g == "G1" and m.z is not None]
    assert min(z) == pytest.approx(-20.3, abs=0.01)             # ritaglio passante
    assert r["steps"][0]["stock"][0] < 80
    for border in ("ovale", "no"):
        r = CI.build("oggetto", {"scan": scan, "border": border, "side": "alto"}, CNC, "legno_duro", 3.175)
        assert r["steps"][0]["gcode"]


def _heightmap(gcode, d, cell, x0, y0, W, H):
    """Superficie lasciata dalla fresa, per confrontarla con l'oggetto."""
    top = np.zeros((H, W))
    r = d / 2
    n = int(np.ceil(r / cell))
    dy, dx = np.mgrid[-n:n + 1, -n:n + 1]
    disc = np.hypot(dx, dy) * cell <= r
    for a, b in SIM.cut_segments(gcode):
        k = max(1, int(np.hypot(*(b[:2] - a[:2])) / (cell * 0.9)))
        for t in np.linspace(0, 1, k + 1):
            p = a + (b - a) * t
            i, j = int(round((p[1] - y0) / cell)), int(round((p[0] - x0) / cell))
            i0, i1, j0, j1 = max(0, i - n), min(H, i + n + 1), max(0, j - n), min(W, j + n + 1)
            if i0 >= i1 or j0 >= j1:
                continue
            s = disc[i0 - i + n:i1 - i + n, j0 - j + n:j1 - j + n]
            sub = top[i0:i1, j0:j1]
            sub[s] = np.minimum(sub[s], p[2])
    return top


def test_due_meta_ricompongono_l_oggetto(scan):
    """Le due metà fresate, incollate, danno l'oggetto: mai meno materiale."""
    th = 18.0
    r = CI.build("oggetto", {"scan": scan, "mode": "intero", "thickness": th}, CNC, "legno_duro", 2.0)
    assert r["sheets"] == 2 and [s["title"][0] for s in r["steps"]] == ["1", "2"]
    v, f, _ = SP.load(scan)
    cell = 0.4
    for s, side in zip(r["steps"], ("davanti", "dietro")):
        w, h = s["stock"]
        W, H = int(w / cell), int(h / cell)
        got = _heightmap(s["gcode"], 2.0, cell, 0, 0, W, H) + th          # spessore sul piano di giunzione
        q = SP.turn(v, side)
        q -= (q.max(0) + q.min(0)) / 2
        want, x0, y1 = SP.heights(q, f, cell)
        want = np.maximum(np.where(np.isfinite(want), want, 0), 0)[::-1]
        # allineamento: il pezzo è l'unica cosa più alta del solco, al centro del grezzo
        best = 1e9
        for di in range(-4, 5):
            for dj in range(-4, 5):
                oi, oj = (H - want.shape[0]) // 2 + di, (W - want.shape[1]) // 2 + dj
                g = got[oi:oi + want.shape[0], oj:oj + want.shape[1]]
                m = want > 1.5
                e = g[m] - want[m]
                if np.median(np.abs(e)) < best:
                    best, err = float(np.median(np.abs(e))), e
        assert best < 0.35
        assert np.percentile(err, 2) > -0.6                               # non intacca
    # tutto il grezzo sta attorno: resta attaccato dai ponticelli
    assert any("ponticelli" in x for x in r["steps"][0]["what"])


def test_tavola_sottile_rimpicciolisce_e_misura_impossibile(scan):
    r = CI.build("oggetto", {"scan": scan, "mode": "intero", "thickness": 8}, CNC, "legno_duro", 2.0)
    assert any("Rimpicciolito" in n for n in r["notes"])
    with pytest.raises(ValueError, match="Altezza massima"):
        CI.build("oggetto", {"scan": scan, "mode": "intero", "thickness": 8, "height": 70}, CNC, "legno_duro", 2.0)


LASER = {"id": "l", "bed": {"x": 300, "y": 200}, "laser": {"kerf": 0.2, "s_max": 1000, "wavelength_nm": 450,
                                                            "power_w": 10}, "limits": {"max_feed": 10000}}


def _prog(**p):
    return LI.build("oggetto", {"scan": SID, **p}, LASER, "compensato_3")


def test_fette(scan):
    prog = _prog()
    kinds = [o.label for o in prog.ops]
    assert kinds == ["numeri", "contorno della fetta sopra", "taglio"]
    assert any("23 fette" in n for n in prog.notes)                  # 70 / 3
    assert any("stecchini" in n for n in prog.notes)
    cut = prog.ops[-1]
    outer = sum(max(0.0, abs(R.signed_area(p))) for p in cut.paths)
    v, f, _ = SP.load(SID)
    vol = mf.Manifold(mf.Mesh(v.astype(np.float32), f.astype(np.uint32))).volume()
    assert outer * 3 == pytest.approx(vol, rel=0.06)                 # le fette rifanno il volume
    x0, y0, x1, y1 = prog.bounds()
    assert x1 - x0 <= 300 and y1 - y0 <= 200


def test_quello_che_si_incide_resta_coperto(scan):
    """Numeri e contorni stanno dentro i tagli, mai a cavallo."""
    prog = _prog(pin=0)
    polys = mf.CrossSection([np.array(p[:-1]) for p in prog.ops[-1].paths], mf.FillRule.EvenOdd)
    inner = polys.offset(-0.3, mf.JoinType.Round)
    for row in prog.ops[0].rows:
        for s in row:
            bar = mf.CrossSection.square((abs(s[2] - s[0]) + 0.01, 0.01)).translate((min(s[0], s[2]), s[1]))
            assert (bar - inner).is_empty()


def test_piu_fogli(scan):
    small = {**LASER, "bed": {"x": 120, "y": 90}}
    a = LI.build("oggetto", {"scan": scan}, small, "compensato_3")
    note = next(n for n in a.notes if "fogli" in n)
    tot = int(note.split()[1])
    assert tot >= 2
    n = 0
    for k in range(1, tot + 1):
        pr = LI.build("oggetto", {"scan": scan, "sheet": k}, small, "compensato_3")
        x0, y0, x1, y1 = pr.bounds()
        assert x1 - x0 <= 120 and y1 - y0 <= 90
        n += int(next(x for x in pr.notes if "fogli" in x).split("(")[1].split()[0])
    assert n == 23
    with pytest.raises(ValueError, match="scegli un numero"):
        LI.build("oggetto", {"scan": scan, "sheet": 12}, small, "compensato_3")


def test_in_piedi_e_materiale_che_non_si_taglia(scan):
    assert any("da dietro" in n for n in _prog(direction="piedi").notes)
    with pytest.raises(ValueError, match="vanno tagliate"):
        LI.build("oggetto", {"scan": scan}, LASER, "vetro" if False else "legno")


def test_senza_altezza_vera_o_cancellato(scan):
    p = config.SCANS_DIR / SID / "stato.json"
    p.write_text(json.dumps({"state": "done", "real": False}), encoding="utf-8")
    for fn in (lambda: _prog(), lambda: CI.build("oggetto", {"scan": SID}, CNC, "legno_duro", 3.175)):
        with pytest.raises(ValueError, match="altezza vera"):
            fn()
    with pytest.raises(ValueError, match="non c'è più"):
        LI.build("oggetto", {"scan": "ffffffffffff"}, LASER)
    with pytest.raises(ValueError, match="Scegli"):
        LI.build("oggetto", {}, LASER)


def test_api(scan):
    c = TestClient(app)
    r = c.post("/api/laser/ideas/preview", json={"kind": "oggetto", "params": {"scan": scan}})
    assert r.status_code == 200, r.text
    assert c.post("/api/laser/ideas/svg", json={"kind": "oggetto", "params": {"scan": scan}}).status_code == 200
    r = c.post("/api/cnc/ideas/preview", json={"kind": "oggetto", "params": {"scan": scan, "mode": "intero"},
                                               "machine_id": "makera_z1pro"})
    assert r.status_code == 200 and len(r.json()["pngs"]) == 2, r.text
    r = c.post("/api/cnc/ideas/preview", json={"kind": "oggetto", "params": {"scan": "../x"},
                                               "machine_id": "makera_z1pro"})
    assert r.status_code == 422


def test_gira_l_oggetto(scan):
    """Girato di 90° da davanti = visto da un lato, con le stesse misure."""
    a = CI.build("oggetto", {"scan": scan, "turn": 90}, CNC, "legno_duro", 3.175)["steps"][0]
    b = CI.build("oggetto", {"scan": scan, "turn": -90}, CNC, "legno_duro", 3.175)["steps"][0]
    c = CI.build("oggetto", {"scan": scan, "side": "destra"}, CNC, "legno_duro", 3.175)["steps"][0]
    assert a["stock"] == pytest.approx(c["stock"], abs=0.5)
    assert c["gcode"] in (a["gcode"], b["gcode"]) or a["est_time_min"] == pytest.approx(c["est_time_min"], rel=0.1)


def test_foglio_come_immagine():
    c = TestClient(app)
    r = c.get("/api/scan/sheet.png?size=a4&lang=it")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    import io

    from PIL import Image
    im = Image.open(io.BytesIO(r.content))
    assert im.size == (2480, 3508) and round(im.info["dpi"][0]) == 300
    assert np.array_equal(np.asarray(im)[200:1500], np.asarray(SH.pattern("a4", 300 / 25.4))[200:1500])
    assert c.get("/api/scan/sheet.png?size=a9").status_code == 422
