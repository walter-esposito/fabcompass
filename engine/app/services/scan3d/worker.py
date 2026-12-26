"""La scansione completa, in un processo a parte.

Un processo separato perché: si può fermare in ogni momento, lavora a bassa
priorità (le macchine vengono prima) e se una libreria nativa va in crash il
motore resta in piedi. Legge `<cartella>/scan.json` ("options"), scrive lo
stato in `<cartella>/stato.json` e lascia `superficie.npz` + `pezzo.stl`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import numpy as np

from . import align as A
from . import frames as F
from . import sheet as SH
from . import solid as SO
from . import tools
from .frames import ScanError

# fase -> quota del tempo totale (per la barra)
STEPS = [("frames", 0.07), ("points", 0.10), ("cameras", 0.23), ("dense", 0.42), ("surface", 0.06), ("solid", 0.12)]

FEW = 1200             # punti sull'oggetto sotto i quali le foto da sole non bastano
DARK = "Il video è troppo scuro o mosso: accendi più luci, muoviti piano e rifallo."
PLAIN = ("Vedo il piano ma non l'oggetto: è liscio, lucido o trasparente. Se è lucido opacizzalo con talco o spray per "
         "scansioni; se è tutto liscio aggiungi puntini o nastro colorato. E usa il foglio stampato.")


class Status:
    def __init__(self, folder: Path):
        self.path = folder / "stato.json"
        self.data = {"state": "running", "step": "frames", "progress": 0.0, "started": time.time(), "warnings": []}
        self._lock = threading.Lock()

    def write(self, **kw) -> None:
        with self._lock:
            self.data.update(kw)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data), encoding="utf-8")
            for _ in range(20):               # Windows: il motore può averlo aperto
                try:
                    os.replace(tmp, self.path)
                    break
                except PermissionError:
                    time.sleep(0.02)

    def step(self, name: str, part: float = 0.0) -> None:
        done = 0.0
        for n, w in STEPS:
            if n == name:
                done += w * min(1.0, max(0.0, part))
                break
            done += w
        self.write(step=name, progress=round(done, 3))

    def warn(self, text: str, **values) -> None:
        self.write(warnings=self.data["warnings"] + [{"text": text, "values": values}])


_CHILD: list = []


def _follow_parent() -> None:
    """Se il motore si chiude (o va giù), la scansione si ferma con lui: alla
    riapertura riparte dal video. Senza, resterebbe a occupare il PC."""
    ppid = os.getppid()
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x00100000, False, ppid)              # SYNCHRONIZE
        if not h:
            return

        def wait():
            k.WaitForSingleObject(ctypes.c_void_p(h), 0xFFFFFFFF)
    else:
        def wait():
            while os.getppid() == ppid:
                time.sleep(2)

    def work():
        wait()
        for p in _CHILD:
            try:
                p.kill()
            except OSError:
                pass
        os._exit(3)

    threading.Thread(target=work, daemon=True).start()


def _threads() -> int:
    n = os.cpu_count() or 2
    return max(1, n - 1)


def _run(exe: str, args, cwd: Path, tick=None) -> None:
    flags = (0x4000 | 0x08000000) if os.name == "nt" else 0       # priorità bassa, nessuna finestra
    with (cwd / f"{exe}.txt").open("wb") as log:
        env = dict(os.environ)
        if os.name != "nt":
            # il motore installato (PyInstaller) mette davanti le SUE librerie
            env.pop("LD_LIBRARY_PATH", None)
            if env.get("LD_LIBRARY_PATH_ORIG"):
                env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
        p = subprocess.Popen([str(tools.openmvs(exe)), *map(str, args), "--max-threads", str(_threads())],
                             cwd=str(cwd), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             creationflags=flags, env=env)
        _CHILD[:] = [p]
        while True:
            try:
                p.wait(1.0)
                break
            except subprocess.TimeoutExpired:
                if tick:
                    tick()
    if p.returncode != 0:
        raise RuntimeError(f"{exe}: codice {p.returncode}")


# ------------------------------------------------------------- posizioni

def _pairs(d, ids: dict, desc: dict, keep: int = 12):
    """Coppie di foto che si somigliano: confronto veloce dei soli punti più
    grandi. Confrontarle tutte per intero costerebbe minuti in più."""
    names = sorted(ids)
    big = []
    for n in names:
        kp = d.read_keypoints(ids[n])
        kp = np.asarray(getattr(kp, "data", kp))
        scale = np.hypot(kp[:, 2], kp[:, 4]) if kp.shape[1] >= 6 else kp[:, 2]
        big.append(desc[n][np.argsort(-scale)[:800]])
    n = len(names)
    score = np.zeros((n, n), np.int32)
    for i in range(n):
        for j in range(i + 1, n):
            score[i, j] = score[j, i] = len(A.match(big[i], big[j]))
    out = {(i, i + k) for k in (1, 2, 3) for i in range(n - k)}      # vicini nel video
    for i in range(n):
        for j in np.argsort(-score[i])[:keep]:
            if score[i, j] >= 12:
                out.add((min(i, int(j)), max(i, int(j))))
    return [(names[i], names[j]) for i, j in sorted(out)]


def _cameras(work: Path, st: Status, count: int):
    pc = tools.colmap()
    pc.logging.minloglevel = 2
    db, img = work / "db.db", work / "img"
    st.step("points")
    ex = pc.FeatureExtractionOptions()
    ex.num_threads = _threads()
    ex.use_gpu = False
    ex.sift.max_num_features = 3000
    pc.extract_features(db, img, camera_mode=pc.CameraMode.SINGLE, extraction_options=ex, device=pc.Device.cpu)
    st.step("cameras")
    # confronto dei punti fatto qui (numpy): quello di COLMAP sul processore è
    # decine di volte più lento; poi COLMAP controlla la geometria
    ids, desc = {}, {}
    with pc.Database.open(db) as d:
        for im in d.read_all_images():
            x = d.read_descriptors(im.image_id)
            ids[im.name] = im.image_id
            desc[im.name] = A.unit(np.asarray(getattr(x, "data", x)))
        pairs = _pairs(d, ids, desc)
        for k, (a, b) in enumerate(pairs):
            m = A.match(desc[a], desc[b])
            if len(m) >= 15:
                d.write_matches(ids[a], ids[b], m.astype(np.uint32))
            if k % 8 == 0:
                st.step("cameras", 0.55 * k / len(pairs))
    (work / "coppie.txt").write_text("".join(f"{a} {b}\n" for a, b in pairs), encoding="utf-8")
    pc.verify_matches(db, work / "coppie.txt")
    st.step("cameras", 0.6)
    seen = [0]

    def one():
        seen[0] += 1
        st.step("cameras", 0.6 + 0.4 * min(1, seen[0] / count))

    op = pc.IncrementalPipelineOptions()
    op.num_threads = _threads()
    (work / "sparse").mkdir()
    found = pc.incremental_mapping(db, img, work / "sparse", options=op, next_image_callback=one)
    if not found:
        raise ScanError("Non riesco a capire da dove è stato ripreso l'oggetto: rifai il video più lento, "
                        "con l'oggetto fermo sul foglio stampato (o su un giornale) e tanta luce.")
    rec = max(found.values(), key=lambda r: r.num_reg_images())
    return pc, db, rec


def _sheet_transform(pc, db: Path, rec, size: str, scale: float):
    """Similitudine nuvola -> mm del foglio (Z in alto), o None."""
    ref = SH.pattern(size)
    sift = pc.Sift(options=pc.FeatureExtractionOptions(use_gpu=False), device=pc.Device.cpu)
    kp, desc = sift.extract(np.asarray(ref, np.uint8))
    kp = np.asarray(kp)[:, :2] / SH.REF_PX_MM
    w, h = SH.SIZES[size]
    x0, y0, x1, y1 = SH.area(size)
    inside = (kp[:, 0] > x0) & (kp[:, 0] < x1) & (kp[:, 1] > y0) & (kp[:, 1] < y1)
    kp, desc = kp[inside], A.unit(np.asarray(desc)[inside])
    src, dst = [], []
    with pc.Database.open(db) as d:
        for iid in rec.reg_image_ids():
            im = rec.images[iid]
            has = np.array([p.point3D_id if p.has_point3D() else 0 for p in im.points2D], np.uint64)
            dd = np.asarray(getattr(x := d.read_descriptors(iid), "data", x))
            i3 = np.flatnonzero(has)
            if len(i3) < 20:
                continue
            for i, j in A.match(A.unit(dd[i3]), desc):
                src.append(rec.points3D[int(has[i3[i]])].xyz)
                dst.append([kp[j, 0] - w / 2, h / 2 - kp[j, 1], 0.0])
    if len(src) < 30:
        return None
    a, b = np.array(src), np.array(dst) * scale
    got = A.ransac(a, b, tol=1.5)
    if got is None or got[3].sum() < 30:
        return None
    s, r, t, ok = got
    err = np.linalg.norm(s * a[ok] @ r.T + t - b[ok], axis=1)
    return s, r, t, {"matches": int(ok.sum()), "error_mm": round(float(np.sqrt((err ** 2).mean())), 3)}


def _free_transform(rec, cams: np.ndarray, dirs: np.ndarray):
    """Senza foglio: piano d'appoggio in z=0, oggetto al centro, distanza
    media della camera = 350 (la misura vera arriva dopo)."""
    pts = np.array([p.xyz for p in rec.points3D.values() if p.track.length() >= 3])
    pl = A.plane(pts, cams)
    if pl is None:
        raise ScanError("Non trovo il piano su cui è appoggiato l'oggetto: mettilo sul foglio stampato o su un "
                        "giornale, che riempiono il piano di particolari.")
    n, d = pl
    r = A.upright(n)
    at = A.aim(cams, dirs)
    s = 350.0 / float(np.median(np.linalg.norm(cams - at, axis=1)))
    foot = at - n * (n @ at + d)
    return s, r, -s * r @ foot


# ------------------------------------------------------------- superficie

def _undistort(pc, rec, work: Path) -> Path:
    """Foto senza la curvatura della lente, con le camere già in mm."""
    und = work / "und"
    tmp = work / "model"
    tmp.mkdir()
    rec.write_binary(tmp)
    pc.undistort_images(und, tmp, work / "img", num_threads=_threads(), jpeg_quality=95)
    return und


def _hull(pc, und: Path, at, reach: float, sheet: str, scale: float, tick):
    """Ripiego per gli oggetti lisci o lucidi: la forma dalle sagome."""
    from PIL import Image
    from . import hull as H
    r2 = pc.Reconstruction(und / "sparse")
    views = []
    ids = sorted(r2.reg_image_ids())
    for iid in ids[::max(1, len(ids) // 40)]:
        im = r2.images[iid]
        cam = r2.cameras[im.camera_id]
        pic = Image.open(und / "images" / im.name).convert("RGB")
        k = 960 / max(pic.size)
        pic = pic.resize((round(pic.width * k), round(pic.height * k)), Image.LANCZOS)
        kk = np.array([[cam.focal_length_x * k, 0, cam.principal_point_x * k - 0.5],
                       [0, cam.focal_length_y * k, cam.principal_point_y * k - 0.5], [0, 0, 1]])
        views.append((np.asarray(pic), kk @ np.asarray(im.cam_from_world().matrix())))
    return H.shape(views, at, reach, sheet, scale, tick)


def _dense_scene(pc, und: Path, work: Path, lo, hi):
    """Ritaglia le foto sull'oggetto (molto più veloce) e scrive la scena in
    testo per OpenMVS."""
    from PIL import Image
    r2 = pc.Reconstruction(und / "sparse")
    out = work / "scena"
    (out / "images").mkdir(parents=True)
    (out / "sparse").mkdir()
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    cams, ims, kept = [], [], {}
    for iid in sorted(r2.reg_image_ids()):
        im = r2.images[iid]
        cam = r2.cameras[im.camera_id]
        fx, fy, cx, cy = cam.focal_length_x, cam.focal_length_y, cam.principal_point_x, cam.principal_point_y
        rt = np.asarray(im.cam_from_world().matrix())
        q = corners @ rt[:, :3].T + rt[:, 3]
        if (q[:, 2] <= 0).any():
            continue
        u, v = fx * q[:, 0] / q[:, 2] + cx, fy * q[:, 1] / q[:, 2] + cy
        m = 24
        x0, x1 = int(max(0, u.min() - m)), int(min(cam.width, u.max() + m))
        y0, y1 = int(max(0, v.min() - m)), int(min(cam.height, v.max() + m))
        full = (u.max() - u.min()) * (v.max() - v.min())
        if x1 - x0 < 120 or y1 - y0 < 120 or (x1 - x0 - 2 * m) * (y1 - y0 - 2 * m) < 0.4 * full:
            continue                    # l'oggetto è quasi fuori dall'inquadratura
        name = f"{iid:05d}.png"
        Image.open(und / "images" / im.name).convert("RGB").crop((x0, y0, x1, y1)).save(
            out / "images" / name, compress_level=1)
        qw = im.cam_from_world().rotation.quat            # x, y, z, w
        t = rt[:, 3]
        cams.append(f"{iid} PINHOLE {x1 - x0} {y1 - y0} {fx} {fy} {cx - x0} {cy - y0}")
        pts = []
        for p in im.points2D:
            ok = p.has_point3D()
            pts.append((p.xy[0] - x0, p.xy[1] - y0, int(p.point3D_id) if ok else -1))
        ims.append((iid, f"{iid} {qw[3]} {qw[0]} {qw[1]} {qw[2]} {t[0]} {t[1]} {t[2]} {iid} {name}", pts,
                    x1 - x0, y1 - y0))
        kept[iid] = {}
    # solo i punti visti dentro i ritagli
    lines = []
    for iid, head, pts, w, h in ims:
        row = []
        for x, y, pid in pts:
            if pid >= 0 and 0 <= x < w and 0 <= y < h:
                xyz = r2.points3D[pid].xyz
                if np.all(xyz > np.asarray(lo) - 40) and np.all(xyz < np.asarray(hi) + 40):
                    kept[iid].setdefault(pid, len(row))
                    row.append(f"{x} {y} {pid}")
        lines += [head, " ".join(row)]
    tracks = {}
    for iid, m in kept.items():
        for pid, k in m.items():
            tracks.setdefault(pid, []).append(f"{iid} {k}")
    tracks = {p: t for p, t in tracks.items() if len(t) >= 2}
    (out / "sparse" / "cameras.txt").write_text("\n".join(cams) + "\n", encoding="ascii")
    (out / "sparse" / "images.txt").write_text("\n".join(lines) + "\n", encoding="ascii")
    with (out / "sparse" / "points3D.txt").open("w", encoding="ascii") as f:
        for pid, t in tracks.items():
            p = r2.points3D[pid]
            f.write(f"{pid} {p.xyz[0]} {p.xyz[1]} {p.xyz[2]} {p.color[0]} {p.color[1]} {p.color[2]} {p.error} "
                    + " ".join(t) + "\n")
    return out, len(ims)


def _load_ply(path: Path):
    import trimesh
    m = trimesh.load(str(path), process=False)
    return np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int64)


# ------------------------------------------------------------------ tutto

def run(folder: Path) -> None:
    opt = json.loads((folder / "scan.json").read_text(encoding="utf-8"))["options"]
    st = Status(folder)
    st.write()
    work = folder / "lavoro"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    times, t0 = {}, time.time()

    def lap(name):
        nonlocal t0
        times[name] = round(time.time() - t0, 1)
        t0 = time.time()

    video = next(folder.glob("video.*"))
    fr = F.extract(video, work / "img", F.COUNT.get(opt.get("quality"), F.COUNT["veloce"]),
                   lambda x: st.step("frames", x))
    shutil.copy(work / "img" / fr[len(fr) // 8]["name"], folder / "foto.jpg")
    lap("frames")
    st.write(photo=True)
    dark, blur = F.poor(work / "img")
    if dark > 0.5 and blur >= 0.4:            # inutile lavorare dieci minuti
        raise ScanError(DARK)
    faint = dark > 0.5 or blur >= 0.4
    if faint:
        st.warn("Il video è un po' scuro o mosso: con più luce e muovendoti piano viene meglio.")
    pc, db, rec = _cameras(work, st, len(fr))
    used = rec.num_reg_images()
    if used < 12 or used < 0.35 * len(fr):
        raise ScanError("Riesco a seguire solo una parte del video: rifallo più lento, senza stacchi e senza "
                        "spostare l'oggetto.")
    if used < 0.8 * len(fr):
        st.warn("Ho potuto usare solo {{a}} immagini su {{b}}: qualche parte può essere meno precisa.", a=used, b=len(fr))
    lap("cameras")

    ids = sorted(rec.reg_image_ids())
    cams = np.array([rec.images[i].projection_center() for i in ids])
    dirs = np.array([rec.images[i].viewing_direction() for i in ids])
    info = {"frames": len(fr), "used": used, "sheet": None}
    known = None
    scale = float(opt.get("sheet_scale") or 1.0)
    sheet = opt.get("sheet")
    if sheet == "auto":                       # quale foglio? lo dicono i suoi punti
        tried = {k: _sheet_transform(pc, db, rec, k, scale) for k in SH.SIZES}
        sheet = max(tried, key=lambda k: tried[k][3]["matches"] if tried[k] else 0)
        known = tried[sheet]
    elif sheet:
        known = _sheet_transform(pc, db, rec, sheet, scale)
    if known:
        s, r, t, info["sheet"] = known
        info["sheet"]["size"] = sheet
    else:
        s, r, t = _free_transform(rec, cams, dirs)
    rec.transform(pc.Sim3d(s, pc.Rotation3d(r), t))
    cams, dirs = s * cams @ r.T + t, dirs @ r.T
    if (cams[:, 2] < 0).mean() > 0.2:
        raise ScanError("La ricostruzione non torna: rifai il video più lento e con più luce.")

    pts = np.array([p.xyz for p in rec.points3D.values() if p.error < 2 and p.track.length() >= 3])
    at = A.aim(cams, dirs)
    dist = float(np.median(np.linalg.norm(cams - at, axis=1)))
    if A.gap(np.arctan2(cams[:, 1] - at[1], cams[:, 0] - at[0]))[0] > 240:
        raise ScanError("Il telefono è rimasto quasi sempre dallo stesso lato: rifai il video girando tutto intorno "
                        "all'oggetto.")
    box = A.object_box(pts, at[:2], reach=0.55 * dist, floor=0.012 * dist)
    und = _undistort(pc, rec, work)
    st.step("dense")
    hull = None
    many = 0 if box is None else int(((pts > box[0]) & (pts < box[1]) & (pts[:, 2:] > 0.012 * dist)).all(1).sum())
    info["points"] = many
    if known and many < FEW:                  # pochi particolari: serve anche il contorno
        try:
            hull = _hull(pc, und, at, 0.45 * dist, sheet, scale,
                         lambda x: st.step("dense", (0.95 if box is None else 0.08) * x))
        except Exception:                     # è solo un ripiego: non deve fermare il resto
            traceback.print_exc()
    if hull:
        a, b = hull[0].min(0), hull[0].max(0)
        pad = 0.06 * float((b - a).max())
        if box is None:
            box = np.append(a[:2] - pad, 0.0), b + pad
            info["method"] = "sagome"
        elif max((b - a) / (box[1] - box[0])) < 2.5:         # i particolari possono stare solo in una parte
            box = np.minimum(box[0], np.append(a[:2] - pad, 0.0)), np.maximum(box[1], b + pad)
    if box is None:
        raise ScanError(DARK if faint else PLAIN)
    lap("hull")
    lo, hi = box
    mid = (lo + hi) / 2
    ang = np.arctan2(cams[:, 1] - mid[1], cams[:, 0] - mid[0])
    hole, side = A.gap(ang)
    info["gap_deg"] = round(hole)
    if hole > 50:
        st.warn("Manca un lato: per {{g}}° di giro non ci sono riprese, lì la forma è inventata.", g=round(hole))
    el = np.degrees(np.arctan2(cams[:, 2] - mid[2], np.hypot(cams[:, 0] - mid[0], cams[:, 1] - mid[1])))
    info["top_deg"] = round(float(np.percentile(el, 95)))
    if info["top_deg"] < 40:
        st.warn("Manca il giro dall'alto: la parte sopra può venire imprecisa.")

    done = None if info.get("method") else _photos(pc, und, work, lo, hi, known, dist, opt, st, lap)
    st.step("solid")
    if hull and not _agree(done, hull, float(np.percentile(el, 5))):
        info["method"] = "sagome"
        done = hull
    if done is None:
        raise ScanError(DARK if faint else PLAIN)
    if info.get("method"):
        st.warn("È liscio o lucido: ho ricavato la forma dal contorno. Le conche non si vedono e la cima può venire "
                "più tonda. Per copiarlo meglio, aggiungi puntini o nastro colorato e rifai il video.")
    v, f = done
    v = SO.square(v)
    size = SO.bounds(v)
    if min(size) < 1e-3:
        raise ScanError(PLAIN)
    real = bool(known)
    if not known and opt.get("height_mm"):
        v *= float(opt["height_mm"]) / size[2]
        real = True
    np.savez_compressed(folder / "superficie.npz", v=v.astype(np.float32), f=f.astype(np.int32))
    (folder / "pezzo.stl").write_bytes(SO.stl(v, f))
    lap("solid")
    if not opt.get("keep"):
        shutil.rmtree(work, ignore_errors=True)
        video.unlink(missing_ok=True)
    st.write(state="done", progress=1.0, size_mm=[round(x, 1) for x in SO.bounds(v)], real=real,
             triangles=len(f), info=info, times=times, finished=time.time())


def _agree(done, hull, low: float) -> bool:
    """La superficie dalle foto è credibile? Deve riempire la sagoma (una tazza
    vuota va bene: contano gli ingombri) e non uscirne. `low`: la ripresa più
    bassa in gradi; più è alta, più la sagoma fa la punta sopra il pezzo."""
    if done is None:
        return False
    v, (h, _) = done[0], hull
    a, b = np.ptp(v, axis=0), np.ptp(h, axis=0)
    tip = b[:2].min() / 2 * np.tan(np.radians(np.clip(low, 5, 80)))
    if (a[:2] / b[:2]).min() < 0.7 or a[2] + 1.2 * tip < 0.8 * b[2]:
        return False
    m = 0.05 * np.ptp(h, axis=0).max()
    return bool(((v > h.min(0) - m) & (v < h.max(0) + m)).all(1).mean() > 0.8)


def _photos(pc, und: Path, work: Path, lo, hi, known, dist: float, opt: dict, st: Status, lap):
    """Superficie dai particolari delle foto (OpenMVS), chiusa in un solido; o None."""
    scene, n = _dense_scene(pc, und, work, lo, hi)
    if n < 10:
        raise ScanError("L'oggetto esce spesso dall'inquadratura: tienilo sempre tutto al centro.")
    lap("prepare")
    _run("InterfaceCOLMAP", ["-i", ".", "-o", "s.mvs", "--image-folder", "images"], scene)
    again = 2 if opt.get("quality") == "preciso" else 1      # passaggi di coerenza dopo la stima
    begin = time.time()

    def tick():
        made = len(list(scene.glob("depth*.dmap")))
        st.step("dense", max(0.08, 0.75 * made / n if made < n else min(0.97, 0.75 + (time.time() - begin) / 3000)))

    _run("DensifyPointCloud", ["s.mvs", "-o", "d.mvs", "--resolution-level", "0", "--min-resolution", "320",
                               "--estimate-roi", "0", "--crop-to-roi", "0", "--tower-mode", "0",
                               "--geometric-iters", str(again), "--number-views-fuse", "3"], scene, tick)
    lap("dense")
    st.step("surface")
    _run("ReconstructMesh", ["d.mvs", "-o", "m.ply", "--crop-to-roi", "0", "--smooth", "1"], scene)
    lap("surface")
    st.step("solid")
    v, f = _load_ply(scene / "m.ply")
    floor = max(0.6, 0.0025 * dist) if known else 0.004 * dist
    # l'oggetto può essere più grande della prima stima, fatta su pochi punti
    grow = 0.05 * (hi - lo).max()
    return SO.close(v, f, np.array([lo[0] - grow, lo[1] - grow, 0.0]), hi + grow, floor)


def main(argv) -> int:
    folder = Path(argv[0])
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x4000)
    else:
        os.nice(10)
    _follow_parent()
    try:
        run(folder)
        return 0
    except ScanError as exc:
        err = str(exc)
    except MemoryError:
        err = "Memoria del PC insufficiente: chiudi gli altri programmi e riprova con «Veloce»."
    except Exception:
        traceback.print_exc()
        (folder / "errore.txt").write_text(traceback.format_exc(), encoding="utf-8")
        err = "La ricostruzione si è interrotta: riprova; se succede ancora, rifai il video."
    try:
        old = json.loads((folder / "stato.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    (folder / "stato.json").write_text(json.dumps({**old, "state": "error", "error": err}), encoding="utf-8")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
