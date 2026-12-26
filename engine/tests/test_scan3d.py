"""«Copia un oggetto»: foglio, fotogrammi, misure, solido chiuso, coda e API.
COLMAP e OpenMVS (scaricati a parte) qui non servono."""

import hashlib
import io
import json
import sys
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import config, routes_scan
from app.main import app
from app.services.scan3d import align as A
from app.services.scan3d import frames as F
from app.services.scan3d import sheet as SH
from app.services.scan3d import solid as SO
from app.services.scan3d import store as ST


# ---------------------------------------------------------------- foglio

def test_il_disegno_del_foglio_non_cambia_mai():
    """I fogli già stampati devono restare riconoscibili."""
    pts = [round(c, 2) for poly, g in SH._shapes("a4") for x in (*poly, (g, 0)) for c in x]
    assert hashlib.sha256(json.dumps(pts).encode()).hexdigest()[:16] == "9f03d2323ea02d6e"


def test_pdf_a_misura_reale():
    data = SH.pdf("a4", "en")
    assert data.startswith(b"%PDF")
    box = data.split(b"/MediaBox [")[1].split(b"]")[0].split()
    assert float(box[2]) / 72 * 25.4 == pytest.approx(210, abs=0.1)
    assert float(box[3]) / 72 * 25.4 == pytest.approx(297, abs=0.1)


# ----------------------------------------------------------- fotogrammi

def _video(path, seconds, blur=(), rot=0):
    import av
    from PIL import Image, ImageFilter
    rng = np.random.default_rng(0)
    big = Image.fromarray(rng.integers(0, 255, (30, 45), np.uint8)).resize((900, 600), Image.NEAREST).convert("RGB")
    with av.open(str(path), "w") as box:
        st = box.add_stream("libx264", rate=10)
        st.width, st.height, st.pix_fmt = 320, 240, "yuv420p"
        for i in range(int(seconds * 10)):
            im = big.crop((i, i, i + 320, i + 240))
            if any(a <= i / 10 < b for a, b in blur):
                im = im.filter(ImageFilter.GaussianBlur(6))
            for p in st.encode(av.VideoFrame.from_image(im)):
                box.mux(p)
        for p in st.encode():
            box.mux(p)


def test_scarta_i_fotogrammi_mossi(tmp_path):
    _video(tmp_path / "v.mp4", 12, blur=[(3, 5)])
    out = F.extract(tmp_path / "v.mp4", tmp_path / "img", 24, lambda x: None)
    assert 18 <= len(out) <= 22
    assert not [f for f in out if 3.2 < f["t"] < 4.8]
    assert len(list((tmp_path / "img").glob("*.jpg"))) == len(out)


def test_video_corto_o_rotto(tmp_path):
    _video(tmp_path / "v.mp4", 3)
    with pytest.raises(F.ScanError, match="troppo corto"):
        F.extract(tmp_path / "v.mp4", tmp_path / "a", 24, lambda x: None)
    (tmp_path / "x.mp4").write_bytes(b"non un video" * 100)
    with pytest.raises(F.ScanError, match="aprire"):
        F.extract(tmp_path / "x.mp4", tmp_path / "b", 24, lambda x: None)


# --------------------------------------------------------------- misure

def _rot(seed):
    q = np.linalg.qr(np.random.default_rng(seed).normal(size=(3, 3)))[0]
    return q if np.linalg.det(q) > 0 else -q


def test_similitudine_con_meta_coppie_sbagliate():
    rng = np.random.default_rng(2)
    b = np.column_stack([rng.uniform(-90, 90, 200), rng.uniform(-120, 120, 200), np.zeros(200)])
    r, t = _rot(1), np.array([3.0, -1.0, 7.0])
    a = (b - t) @ r / 37.0 + rng.normal(0, 0.002, b.shape)
    a[:100] = rng.uniform(-3, 3, (100, 3))
    s, r2, t2, ok = A.ransac(a, b, tol=1.5)
    assert s == pytest.approx(37.0, rel=0.003)
    assert np.allclose(r2, r, atol=0.01) and np.allclose(t2, t, atol=0.5)
    assert ok[100:].mean() > 0.95 and ok[:100].mean() < 0.1


def test_abbinamento_unico_e_reciproco():
    rng = np.random.default_rng(0)
    d = A.unit(rng.integers(0, 255, (60, 128)))
    perm = rng.permutation(60)
    m = A.match(d, d[perm])
    assert len(m) == 60 and all(perm[j] == i for i, j in m)
    assert len(A.match(np.vstack([d[:1], d[:1]]), np.vstack([d[:1], d[:1]]))) == 0     # doppioni: ambiguo


def test_piano_e_oggetto():
    rng = np.random.default_rng(3)
    table = np.column_stack([rng.uniform(-200, 200, (1500, 2)), rng.normal(0, 0.3, 1500)])
    thing = rng.uniform([-20, -15, 1], [20, 15, 70], (900, 3))
    lamp = rng.uniform([150, 150, 1], [170, 170, 90], (300, 3))
    ang = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    cams = np.column_stack([330 * np.cos(ang), 330 * np.sin(ang), np.full(40, 180.0)])
    r = _rot(5)
    pts = np.vstack([table, thing, lamp]) @ r.T
    n, d = A.plane(pts, cams @ r.T)
    assert abs(n @ (r @ [0, 0, 1])) > 0.9999 and n @ (r @ [0, 0, 1]) > 0
    up = A.upright(n)
    assert np.allclose(up @ n, [0, 0, 1]) and np.linalg.det(up) == pytest.approx(1)
    lo, hi = A.object_box(np.vstack([table, thing, lamp]), np.array([5.0, -4.0]), 190, 4)
    assert lo[0] == pytest.approx(-20, abs=6) and hi[2] == pytest.approx(70, abs=6) and hi[0] < 40
    assert A.gap(np.radians([0, 90, 180]))[0] == pytest.approx(180)


def test_linux_troppo_vecchio(monkeypatch):
    import platform
    from app.services import optional_models as OM
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform, "libc_ver", lambda: ("glibc", "2.35"))
    assert "Ubuntu 24.04" in OM.state("scan3d")["blocked"]
    monkeypatch.setattr(platform, "libc_ver", lambda: ("glibc", "2.39"))
    assert OM.state("scan3d")["blocked"] is None


# --------------------------------------------------------------- solido

def _open_shape():
    """Cilindro 40×60 senza fondo, con un buco sul fianco e il tavolo intorno."""
    import manifold3d as m3
    m = m3.Manifold.cylinder(60, 20, 20, 96).refine(6).to_mesh()
    v, f = np.asarray(m.vert_properties)[:, :3].astype(float), np.asarray(m.tri_verts).astype(int)
    c = v[f].mean(1)
    side = (c[:, 0] > 17) & (abs(c[:, 1]) < 4) & (abs(c[:, 2] - 30) < 5)
    f = f[(c[:, 2] > 0.01) & ~side]
    t = np.array([[-80, -80, 0.1], [80, -80, 0.1], [80, 80, 0.1], [-80, 80, 0.1]], float)
    return np.vstack([v, t]), np.vstack([f, np.array([[0, 1, 2], [0, 2, 3]]) + len(v)])


def test_solido_chiuso_con_misure_giuste():
    import manifold3d as m3
    v, f = _open_shape()
    v, f = SO.close(v, f, np.array([-23.0, -23, 0]), np.array([23.0, 23, 63]), 0.8, grid=110)
    w, d, h = SO.bounds(v)
    assert (w, d, h) == pytest.approx((40, 40, 60), abs=0.6)
    assert v[:, 2].min() == pytest.approx(0, abs=1e-6)
    m = m3.Manifold(m3.Mesh(vert_properties=v.astype(np.float32), tri_verts=f.astype(np.uint32)))
    assert m.status() == m3.Error.NoError
    assert m.volume() == pytest.approx(np.pi * 400 * 60, rel=0.03)
    import trimesh
    back = trimesh.load(io.BytesIO(SO.stl(v, f)), file_type="stl")
    assert back.is_watertight and len(back.faces) == len(f)


def test_pezzo_raddrizzato():
    box = np.array([[x, y, z] for x in (0, 30.0) for y in (0, 80.0) for z in (0, 10.0)])
    a = np.radians(37)
    r = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    out = SO.square(box @ r.T + [5, 9, 0])
    assert SO.bounds(out) == pytest.approx((80, 30, 10), abs=0.02)
    # solo girato, mai specchiato
    m = np.linalg.lstsq(box - box.mean(0), out - out.mean(0), rcond=None)[0]
    assert np.linalg.det(m) == pytest.approx(1)


def test_superficie_vuota():
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    assert SO.close(v, np.array([[0, 1, 2]]), v.min(0), v.max(0) + 1, 0.5) is None


# ------------------------------------------------------------ coda e API

FAKE = """
import json, pathlib, sys, time
sys.path.insert(0, {root!r})
import numpy as np
from app.services.scan3d import solid as SO
d = pathlib.Path(sys.argv[1])
o = json.loads((d / "scan.json").read_text(encoding="utf-8"))["options"]
(d / "stato.json").write_text(json.dumps({{"state": "running", "step": "dense", "progress": .5, "started": time.time()}}))
if o["quality"] == "preciso": time.sleep(60)
if o["sheet"] == "a3": sys.exit(9)
v = np.array([[0,0,0],[10,0,0],[0,20,0],[0,0,40]], float); f = np.array([[0,2,1],[0,1,3],[0,3,2],[1,2,3]])
np.savez(d / "superficie.npz", v=v, f=f); (d / "pezzo.stl").write_bytes(SO.stl(v, f)); (d / "foto.jpg").write_bytes(b"x")
(d / "stato.json").write_text(json.dumps({{"state": "done", "progress": 1, "size_mm": [10,20,40], "real": False, "warnings": []}}))
"""


@pytest.fixture
def api(tmp_path, monkeypatch):
    fake = tmp_path / "finto.py"
    fake.write_text(FAKE.format(root=str(config.BASE_DIR)), encoding="utf-8")
    monkeypatch.setattr(ST, "command", lambda d: [sys.executable, str(fake), str(d)])
    monkeypatch.setattr(ST, "ready", lambda: True)
    monkeypatch.setitem(ST._STATE, "resumed", False)
    with TestClient(app) as c:
        yield c
        for s in ST.listing():
            ST.delete(s["id"])


def _send(c, fname="v.mp4", data=b"video", **form):
    return c.post("/api/scan", files={"file": (fname, data)}, data=form)


def _wait(c, sid, *states):
    for _ in range(200):
        s = c.get(f"/api/scan/{sid}").json()
        if s["state"] in states:
            return s
        time.sleep(0.05)
    raise AssertionError(s)


def test_dal_video_al_pezzo_e_misura(api):
    r = _send(api, "IMG 1.MOV", name="Gufo", sheet="no", height_mm="80")
    assert r.status_code == 202, r.text
    s = _wait(api, r.json()["id"], "done")
    assert s["options"]["sheet"] == ""
    assert s["name"] == "Gufo" and s["options"]["height_mm"] == 80 and not s["real"] and s["photo"]
    s = api.post(f"/api/scan/{s['id']}/size", json={"height_mm": 80}).json()
    assert s["size_mm"] == [20, 40, 80] and s["real"]
    stl = api.get(f"/api/scan/{s['id']}/stl")
    assert "Gufo.stl" in stl.headers["content-disposition"]
    assert np.frombuffer(stl.content[80:84], "<u4")[0] == 4
    assert [x["id"] for x in api.get("/api/scan").json()["scans"]] == [s["id"]]
    assert api.delete(f"/api/scan/{s['id']}").json() == {"ok": True}
    assert api.get(f"/api/scan/{s['id']}").status_code == 404
    assert not list(config.SCANS_DIR.iterdir())


def test_ferma_quella_in_corso_e_passa_alla_prossima(api):
    a = _send(api, quality="preciso").json()["id"]
    b = _send(api).json()["id"]
    _wait(api, a, "running")
    assert api.get(f"/api/scan/{b}").json()["state"] == "waiting"
    t = time.time()
    api.delete(f"/api/scan/{a}")
    assert time.time() - t < 15
    _wait(api, b, "done")


def test_processo_caduto_si_puo_riprovare(api):
    sid = _send(api, sheet="a3").json()["id"]
    s = _wait(api, sid, "error")
    assert s["can_retry"] and "riprova" in s["error"]
    assert api.post(f"/api/scan/{sid}/retry", json={}).status_code == 202
    _wait(api, sid, "error")
    next((config.SCANS_DIR / sid).glob("video.*")).unlink()
    assert api.post(f"/api/scan/{sid}/retry", json={}).status_code == 409


def test_riprende_dopo_il_riavvio(api, monkeypatch):
    d = ST.new_folder()
    (d / "video.mp4").write_bytes(b"v")
    (d / "scan.json").write_text(json.dumps({"name": "x", "created": 1, "options": {"sheet": "", "quality": "veloce"}}))
    (d / "stato.json").write_text(json.dumps({"state": "running", "progress": 0.4}))
    monkeypatch.setitem(ST._STATE, "resumed", False)
    api.get("/api/scan")
    _wait(api, d.name, "done")


def test_richieste_sbagliate(api, monkeypatch):
    assert _send(api, "foto.jpg").status_code == 422
    assert _send(api, sheet="b5").status_code == 422
    assert _send(api, ruler_mm="200").status_code == 422
    assert api.get("/api/scan/..%2F..").status_code == 404
    assert api.get("/api/scan/sheet.pdf?size=b5").status_code == 422
    monkeypatch.setattr(routes_scan, "MAX_VIDEO_MB", 1)
    assert _send(api, data=b"0" * (1 << 21)).status_code == 413
    monkeypatch.setattr(ST, "ready", lambda: False)
    assert _send(api).status_code == 409
    assert not config.SCANS_DIR.exists() or not list(config.SCANS_DIR.iterdir())


def test_video_scuro_o_mosso(tmp_path):
    from PIL import Image, ImageFilter
    rng = np.random.default_rng(0)
    im = Image.fromarray(rng.integers(0, 255, (40, 30), np.uint8)).resize((900, 1200), Image.NEAREST)
    for name, x in {"a": im, "b": im.point(lambda v: v * 0.3), "c": im.filter(ImageFilter.GaussianBlur(9))}.items():
        (tmp_path / name).mkdir()
        x.save(tmp_path / name / "1.jpg", quality=95)
    assert [F.poor(tmp_path / k) for k in "abc"] == [(0, 0), (1, 0), (0, 1)]


# ------------------------------------------------- forma dalle sagome (lisci)

def _scene(r=16.0, tall=50.0, colour=150, n=24):
    """Un cilindro tutto grigio sul foglio A4, visto da `n` telefoni."""
    from PIL import Image
    pat = np.asarray(SH.pattern("a4"), np.float32)
    w, h, foc = 360, 480, 520.0
    vv, uu = np.mgrid[0:h, 0:w]
    out = []
    for i in range(n):
        a, el = 2 * np.pi * i / n * 2, np.radians(22 if i < n // 2 else 55)
        c = np.array([0, 0, 22.0]) + 300 * np.array([np.cos(a) * np.cos(el), np.sin(a) * np.cos(el), np.sin(el)])
        z = np.array([0, 0, 22.0]) - c
        z /= np.linalg.norm(z)
        x = np.cross(z, [0, 0, 1])
        x /= np.linalg.norm(x)
        rot = np.stack([x, np.cross(z, x), z])
        k = np.array([[foc, 0, w / 2], [0, foc, h / 2], [0, 0, 1]])
        d = np.stack([(uu - w / 2) / foc, (vv - h / 2) / foc, np.ones_like(uu, float)], -1) @ rot
        t = -c[2] / np.minimum(d[..., 2], -1e-6)
        fx, fy = c[0] + t * d[..., 0], c[1] + t * d[..., 1]
        col, row = ((fx + 105) * SH.REF_PX_MM).astype(int), ((148.5 - fy) * SH.REF_PX_MM).astype(int)
        on = (col >= 0) & (row >= 0) & (col < pat.shape[1]) & (row < pat.shape[0]) & (d[..., 2] < 0)
        im = np.where(on, pat[np.clip(row, 0, pat.shape[0] - 1), np.clip(col, 0, pat.shape[1] - 1)] * 0.85, 90.0)
        qa = (d[..., :2] ** 2).sum(-1)
        qb = (d[..., :2] * c[:2]).sum(-1)
        disc = qb ** 2 - qa * ((c[:2] ** 2).sum() - r * r)
        ts = (-qb - np.sqrt(np.maximum(disc, 0))) / qa
        zs = c[2] + ts * d[..., 2]
        side = (disc > 0) & (zs > 0) & (zs < tall)
        tt = (tall - c[2]) / np.minimum(d[..., 2], -1e-6)
        top = np.hypot(c[0] + tt * d[..., 0], c[1] + tt * d[..., 1]) < r
        im = np.where(side, colour * 0.9, np.where(top, colour, im))
        pic = np.repeat(np.clip(im, 0, 255).astype(np.uint8)[..., None], 3, 2)
        out.append((np.asarray(Image.fromarray(pic)), k @ np.column_stack([rot, -rot @ c])))
    return out


def test_oggetto_tutto_liscio_dal_contorno():
    from app.services.scan3d import hull as H
    v, f = H.shape(_scene(), np.array([0, 0, 22.0]), 130, "a4")
    w, d, h = SO.bounds(v)
    assert (w, d) == pytest.approx((32, 32), abs=2.5)
    assert 48 < h < 60                                    # la cima viene a cupola
    assert abs(v[:, :2].mean(0)).max() < 3 and v[:, 2].min() == pytest.approx(0, abs=0.01)


def test_quando_vale_il_contorno():
    from app.services.scan3d.worker import _agree
    box = np.array([[x, y, z] for x in (-20, 20.0) for y in (-20, 20.0) for z in (0, 50.0)])
    whole = (box, None)
    assert _agree(whole, whole, 25)
    assert not _agree(None, whole, 25)
    assert not _agree((box * [0.4, 1, 1], None), whole, 25)          # visto solo un pezzo
    assert not _agree((box * [1, 1, 0.3], None), whole, 25)          # manca la cima
    assert not _agree((box * [3, 3, 1], None), whole, 25)            # è anche il tavolo
    # una moneta: vista dall'alto la sagoma fa la punta, la superficie è giusta
    assert _agree((box * [1, 1, 0.04], None), (box * [1, 1, 0.25], None), 28)
