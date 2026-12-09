"""Un colore per pezzo (2026-12-09).

Un modello a piu' colori (progetto .3mf con una parte per colore, o piu'
STL, una per colore) diventa un pezzo per colore: ogni pezzo si stampa con
un filamento solo (niente cambi, niente spurgo, anche su una stampante a un
colore) e poi si monta.

Come si uniscono i pezzi:
- colore incassato in un altro (scritte affondate nella base): la sede
  resta nel pezzo che lo ospita, allargata del gioco -> incastro a pressione;
- colore appoggiato su un altro (piano orizzontale in comune): sotto il
  pezzo di sopra nasce un tenone (la forma del contatto, rientrata dal bordo
  per lasciare le pareti del pezzo di sotto) e nel pezzo di sotto la sua
  sede. Se il pezzo di sotto e' troppo sottile il tenone va verso l'alto;
- contatti di altro tipo (fianchi, superfici curve): si incollano.
Pezzi troppo piccoli per essere maneggiati (occhi, puntini) restano del
colore del pezzo che toccano di piu': si dipingono.

Fase 1: colori come volumi separati. I colori DIPINTI sulla superficie
(pittura di Bambu Studio/OrcaSlicer) non sono volumi e qui non si vedono:
painted=True li segnala.

Booleane con manifold3d (Apache-2.0), come split.py. Codice originale.
"""

from __future__ import annotations

import io
import math
import re
import zipfile
from typing import Dict, List, Optional, Tuple

import numpy as np
import trimesh

from . import split as sp

CLEAR = 0.15          # gioco per lato degli incastri a pressione e dei tenoni
WALL = 1.2            # parete lasciata attorno alla sede di un tenone
FLOOR = 0.8           # fondo lasciato sotto la sede
DEPTHS = (2.0, 1.6, 1.2, 0.8)   # profondita' del tenone, la prima che ci sta
MIN_AREA = 3.0        # mm2: contatti piu' piccoli non contano
MIN_VOL = 6.0         # mm3: pezzi piu' piccoli restano del colore vicino
MIN_W = 1.8           # mm: idem se la seconda misura e' sotto questa
MIN_T = 0.4           # mm: idem se lo spessore e' sotto questo
GAP = 6.0             # distanza fra i pezzi sul piatto
MARGIN = 10.0
MAX_COLORS = 16
DENSITY = 1.24        # g/cm3 (PLA): stima dei grammi

_NAMES = [
    ("bianco", (245, 245, 245)), ("nero", (20, 20, 20)), ("grigio", (128, 128, 128)),
    ("rosso", (200, 30, 30)), ("arancione", (240, 120, 20)), ("giallo", (245, 210, 30)),
    ("verde", (40, 150, 60)), ("verde chiaro", (140, 210, 90)), ("blu", (30, 70, 180)),
    ("azzurro", (90, 170, 230)), ("viola", (120, 60, 160)), ("rosa", (240, 140, 180)),
    ("marrone", (120, 75, 40)), ("beige", (225, 200, 160)), ("oro", (200, 160, 60)),
]


class ColorSplitError(ValueError):
    pass


def color_name(hex_color: str) -> str:
    """Nome italiano del colore piu' vicino (per le istruzioni)."""
    try:
        c = tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    except (ValueError, TypeError):
        return "colore"
    return min(_NAMES, key=lambda nc: sum((a - b) ** 2 for a, b in zip(nc[1], c)))[0]


# ------------------------------------------------------------ lettura

def load(files: List[Tuple[bytes, str]]) -> Tuple[List[Tuple[trimesh.Trimesh, int]], Dict[int, str], bool]:
    """(corpi con il loro filamento 1-based, colori dei filamenti, colori dipinti?).

    Un .3mf: le parti con il loro filamento (Bambu Studio / OrcaSlicer /
    PrusaSlicer). Piu' STL/OBJ: un file = un colore."""
    if not files:
        raise ColorSplitError("Carica un modello.")
    if len(files) == 1 and files[0][1].lower().endswith(".3mf"):
        return _load_3mf(files[0][0])
    bodies: List[Tuple[trimesh.Trimesh, int]] = []
    for k, (data, name) in enumerate(files):
        if name.lower().endswith(".3mf"):
            raise ColorSplitError("Un progetto .3mf va caricato da solo (contiene già tutti i colori).")
        try:
            items = sp.load_items(data, name)
        except sp.SplitError as exc:
            raise ColorSplitError(f"{name}: {exc}") from exc
        for m in items:
            bodies.append((m, k + 1))
    palette = ["#F5F5F5", "#1A1A1A", "#C8201E", "#2F6FD0", "#F2C21B", "#2E9A48", "#F07A14", "#8A4FB0"]
    colors = {k + 1: palette[k % len(palette)] for k in range(len(files))}
    return bodies, colors, False


def _load_3mf(data: bytes) -> Tuple[List[Tuple[trimesh.Trimesh, int]], Dict[int, str], bool]:
    from . import overhangs as oh

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ColorSplitError("Progetto 3MF non leggibile.") from exc
    with zf:
        names = set(zf.namelist())
        ms = (zf.read("Metadata/model_settings.config").decode("utf-8", "ignore")
              if "Metadata/model_settings.config" in names else "")
        prusa = (zf.read("Metadata/Slic3r_PE_model.config").decode("utf-8", "ignore")
                 if "Metadata/Slic3r_PE_model.config" in names else "")
        painted = any(n.endswith(".model") and (b"paint_color" in zf.read(n) or b"mmu_segmentation" in zf.read(n))
                      for n in names)
        colors = _3mf_colors(zf, names)

        obj_ext: Dict[str, int] = {}
        part_ext: Dict[Tuple[str, str], int] = {}
        skip: Dict[str, set] = {}
        for oid, body in re.findall(r'<object id="(\d+)"(.*?)</object>', ms, re.S):
            head = body.split("<part", 1)[0]
            m = re.search(r'key="extruder" value="(\d+)"', head)
            obj_ext[oid] = max(1, int(m.group(1))) if m else 1
            for pid, sub, pbody in re.findall(r'<part id="(\d+)" subtype="([^"]+)"(.*?)</part>', body, re.S):
                if sub != "normal_part":
                    skip.setdefault(oid, set()).add(pid)
                    continue
                m = re.search(r'key="extruder" value="(\d+)"', pbody)
                if m and int(m.group(1)) > 0:
                    part_ext[(oid, pid)] = int(m.group(1))
        # PrusaSlicer: volumi = intervalli di triangoli di un'unica mesh
        pvol: Dict[str, List[Tuple[int, int, int]]] = {}
        for oid, body in re.findall(r'<object id="(\d+)"[^>]*>(.*?)</object>', prusa, re.S):
            for first, last, vbody in re.findall(r'<volume firstid="(\d+)" lastid="(\d+)"[^>]*>(.*?)</volume>', body, re.S):
                m = re.search(r'key="extruder" value="(\d+)"', vbody)
                pvol.setdefault(oid, []).append((int(first), int(last), max(1, int(m.group(1))) if m else 1))

        reader = oh._Reader3mf(zf)
        root_path = "/" + oh._root_model(zf)
        try:
            reader.objects(root_path)
        except Exception as exc:
            raise ColorSplitError("Progetto 3MF non leggibile.") from exc
        root = reader.docs[root_path + "#root"][""]

        def walk(path: str, oid: str, depth: int, top: Optional[str], ext: int) -> List[Tuple[np.ndarray, int]]:
            obj = reader.objects(path).get(oid)
            if obj is None or depth > 8:
                return []
            out: List[Tuple[np.ndarray, int]] = []
            for child in obj:
                kind = oh._local(child.tag)
                if kind == "mesh":
                    t = reader._mesh(child)
                    if not len(t):
                        continue
                    if depth == 0 and oid in pvol:
                        for first, last, e in pvol[oid]:
                            if last >= first:
                                out.append((t[first:last + 1], e))
                    else:
                        out.append((t, ext))
                elif kind == "components":
                    for comp in child:
                        if oh._local(comp.tag) != "component":
                            continue
                        cid = comp.get("objectid", "")
                        e = ext
                        if top is None:
                            if cid in skip.get(oid, ()):
                                continue
                            e = part_ext.get((oid, cid), ext)
                        sub = oh._attr(comp, "path") or path
                        mtx = oh._matrix(comp.get("transform"))
                        out.extend((sp._world(t, mtx), ee)
                                   for t, ee in walk(sub, cid, depth + 1, top or oid, e))
            return out

        bodies: List[Tuple[trimesh.Trimesh, int]] = []
        for el in root.iter():
            if oh._local(el.tag) != "item" or el.get("printable") == "0":
                continue
            oid = el.get("objectid", "")
            mtx = oh._matrix(el.get("transform"))
            for t, e in walk(root_path, oid, 0, None, obj_ext.get(oid, 1)):
                w = sp._world(t, mtx).reshape(-1, 3)
                mesh = trimesh.Trimesh(vertices=w, faces=np.arange(len(w)).reshape(-1, 3), process=False)
                bodies.append((sp._clean(mesh), e))
    if not bodies:
        raise ColorSplitError("Il progetto non contiene modelli 3D (forse è già preparato per la stampa).")
    for _m, e in bodies:
        colors.setdefault(e, "#F5F5F5" if e == 1 else "#808080")
    return bodies, colors, painted


def _3mf_colors(zf: zipfile.ZipFile, names: set) -> Dict[int, str]:
    import json

    cols: List[str] = []
    if "Metadata/project_settings.config" in names:
        try:
            cfg = json.loads(zf.read("Metadata/project_settings.config"))
            c = cfg.get("filament_colour") if isinstance(cfg, dict) else None
            cols = [str(x) for x in c] if isinstance(c, list) else []
        except ValueError:
            cols = []
    elif "Metadata/Slic3r_PE.config" in names:
        txt = zf.read("Metadata/Slic3r_PE.config").decode("utf-8", "ignore")
        for key in ("extruder_colour", "filament_colour"):
            m = re.search(rf"^; {key} = (.*)$", txt, re.M)
            if m:
                found = [v.strip().strip('"') for v in m.group(1).split(";")]
                if any(re.fullmatch(r"#[0-9A-Fa-f]{6}", v) for v in found):
                    cols = found
                    break
    return {i + 1: c[:7].upper() for i, c in enumerate(cols) if re.fullmatch(r"#[0-9A-Fa-f]{6}.*", c)}


# ------------------------------------------------------------ geometria

def _mf():
    return sp._manifold()


def _union(ms: list):
    mf = _mf()
    ms = [m for m in ms if m is not None and not m.is_empty()]
    if not ms:
        return mf.Manifold()
    return ms[0] if len(ms) == 1 else mf.Manifold.batch_boolean(ms, mf.OpType.Add)


def _solid(mesh: trimesh.Trimesh):
    try:
        return sp._to_manifold(mesh)
    except sp.SplitError as exc:
        raise ColorSplitError(str(exc)) from exc


def _dilate(m, d: float, dirs: str = "xyz"):
    """Ingrandimento approssimato (unione di copie spostate)."""
    vs = []
    if "x" in dirs:
        vs += [(d, 0, 0), (-d, 0, 0)]
    if "y" in dirs:
        vs += [(0, d, 0), (0, -d, 0)]
    if "x" in dirs and "y" in dirs:
        k = d * 0.7071
        vs += [(k, k, 0), (k, -k, 0), (-k, k, 0), (-k, -k, 0)]
    if "z" in dirs:
        vs += [(0, 0, d), (0, 0, -d)]
    return _union([m] + [m.translate(v) for v in vs])


def _contact(a, b, d: float = 0.1) -> float:
    """Area di contatto approssimata fra due solidi (mm2)."""
    if a.is_empty() or b.is_empty() or a.min_gap(b, 0.3) > 0.05:
        return 0.0
    return (_dilate(a, d) ^ b).volume() / d


def _size(m) -> Tuple[float, float, float]:
    b = m.bounding_box()
    return (b[3] - b[0], b[4] - b[1], b[5] - b[2])


def _tiny(m) -> bool:
    s = sorted(_size(m))
    return m.volume() < MIN_VOL or s[1] < MIN_W or s[0] < MIN_T


def _down_levels(m) -> List[float]:
    """Quote delle facce orizzontali rivolte in basso (fondi del pezzo)."""
    t = sp._to_trimesh(m)
    n = t.face_normals
    sel = n[:, 2] < -0.999
    if not sel.any():
        return []
    z = t.triangles[sel][:, :, 2].mean(axis=1)
    area = t.area_faces[sel]
    out: Dict[float, float] = {}
    for zz, aa in zip(np.round(z, 2), area):
        out[float(zz)] = out.get(float(zz), 0.0) + float(aa)
    return [z for z, a in out.items() if a >= MIN_AREA]


def _clean_cs(cs, r: float = 0.3):
    return cs.offset(-r).offset(r)


def _tenon(lower, upper, z: float, clear: float):
    """Tenone fra due pezzi che si toccano sul piano z (upper sopra lower).

    Restituisce (lower, upper, direzione, copertura) modificati, o None se
    non c'e' spazio. direzione: "down" = tenone sotto il pezzo di sopra,
    sede nel pezzo di sotto; "up" = il contrario. copertura: parte del
    contatto occupata dal tenone (pareti sottili: poca, serve colla)."""
    sa = lower.slice(z - 0.05)
    sb = upper.slice(z + 0.05)
    c = sa ^ sb
    if c.area() < MIN_AREA:
        return None
    best = None
    for direction, host, host_sec, sign in (("down", lower, sa, -1), ("up", upper, sb, 1)):
        p = _clean_cs(c ^ host_sec.offset(-WALL))
        if p.area() < MIN_AREA:
            continue
        for d in DEPTHS:
            ok = True
            for k in (0.5, 1.0):
                zz = z + sign * (d * k + (FLOOR if k == 1.0 else 0.0))
                if (p - host.slice(zz)).area() > 0.3:
                    ok = False
                    break
            if ok:
                if best is None or d > best[1]:
                    best = (direction, d, p)
                break
    if best is None:
        return None
    mf = _mf()
    direction, d, p = best
    peg = mf.Manifold.extrude(p.offset(-clear), d)
    hole = mf.Manifold.extrude(p, d + clear)
    if direction == "down":
        upper = upper + peg.translate((0, 0, z - d))
        lower = lower - hole.translate((0, 0, z - d - clear))
    else:
        lower = lower + peg.translate((0, 0, z))
        upper = upper - hole.translate((0, 0, z))
    return lower, upper, direction, p.area() / c.area()


def _insert_dir(piece, host) -> Optional[str]:
    """Da che parte si infila un pezzo incassato nella sua sede."""
    sz = _size(piece)
    for name, v, ext in (("alto", (0, 0, 1), sz[2]), ("basso", (0, 0, -1), sz[2]),
                         ("destra", (1, 0, 0), sz[0]), ("sinistra", (-1, 0, 0), sz[0]),
                         ("dietro", (0, 1, 0), sz[1]), ("davanti", (0, -1, 0), sz[1])):
        steps = min(12, max(3, int(math.ceil(ext / 0.5))))
        tol = max(0.02, 0.002 * piece.volume())
        free = True
        for i in range(1, steps + 1):
            t = (ext + 0.5) * i / steps
            moved = piece.translate((v[0] * t, v[1] * t, v[2] * t))
            if (moved ^ host).volume() > tol:
                free = False
                break
        if free:
            return name
    return None


# ------------------------------------------------------------ orientamento e piatto

_ROTS = [np.identity(3),
         np.diag([1.0, -1.0, -1.0]),                                     # capovolto
         np.array([[1.0, 0, 0], [0, 0, -1.0], [0, 1.0, 0]]),             # su un fianco
         np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]]),
         np.array([[0, 0, -1.0], [0, 1.0, 0], [1.0, 0, 0]]),
         np.array([[0, 0, 1.0], [0, 1.0, 0], [-1.0, 0, 0]])]


def _bed_area(t: trimesh.Trimesh) -> float:
    z0 = t.vertices[:, 2].min()
    tri = t.triangles
    sel = (t.face_normals[:, 2] < -0.999) & (tri[:, :, 2].max(axis=1) < z0 + 0.05)
    return float(t.area_faces[sel].sum())


def _orient(t: trimesh.Trimesh) -> trimesh.Trimesh:
    """Il pezzo appoggiato sulla faccia piatta piu' grande (a parita', come
    nel modello)."""
    best, best_a = t, _bed_area(t) * 1.02
    for r in _ROTS[1:]:
        c = trimesh.Trimesh(vertices=t.vertices @ r.T, faces=t.faces, process=False)
        if c.volume < 0:
            c.invert()
        a = _bed_area(c)
        if a > best_a * 1.05:
            best, best_a = c, a
    best = best.copy()
    best.apply_translation(-best.bounds[0])
    return best


def _plates(pieces: List[trimesh.Trimesh], bed: Tuple[float, float]) -> List[trimesh.Trimesh]:
    """Pezzi disposti a file sul piatto; se non ci stanno, piu' piatti."""
    w, d = bed[0] - 2 * MARGIN, bed[1] - 2 * MARGIN
    for p in pieces:
        e = p.extents
        if (e[0] > w or e[1] > d) and (e[1] > w or e[0] > d):
            raise ColorSplitError(
                f"Un pezzo misura {e[0]:.0f} × {e[1]:.0f} mm e non sta sul piatto: rimpicciolisci il "
                "modello oppure dividilo prima con «Dimensione e divisione».")
    # a file ("scaffali"): ogni pezzo va nel primo posto libero di un piatto
    # gia' aperto, anche girato di 90 gradi; se non c'e' posto, piatto nuovo
    order = sorted(pieces, key=lambda p: -max(p.extents[0], p.extents[1]))
    plates: List[List[trimesh.Trimesh]] = []
    shelves: List[List[List[float]]] = []      # per piatto: [y, altezza, x libero]

    def turned(p: trimesh.Trimesh) -> trimesh.Trimesh:
        q = p.copy()
        q.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (0, 0, 1)))
        q.apply_translation(-q.bounds[0])
        return q

    for p in order:
        done = False
        for cand in (p, turned(p)):
            ex, ey = cand.extents[0], cand.extents[1]
            if ex > w or ey > d:
                continue
            for k, sh in enumerate(shelves):
                for s in sh:
                    if s[2] + ex <= w and ey <= s[1]:
                        pos = (s[2], s[0])
                        s[2] += ex + GAP
                        break
                else:
                    top = (sh[-1][0] + sh[-1][1] + GAP) if sh else 0.0
                    if top + ey > d:
                        continue
                    sh.append([top, ey, ex + GAP])
                    pos = (0.0, top)
                q = cand.copy()
                q.apply_translation((pos[0], pos[1], 0))
                plates[k].append(q)
                done = True
                break
            if done:
                break
        if not done:
            q = p.copy() if (p.extents[0] <= w and p.extents[1] <= d) else turned(p)
            plates.append([q])
            shelves.append([[0.0, q.extents[1], q.extents[0] + GAP]])
    out = []
    for group in plates:
        m = trimesh.util.concatenate(group)
        m.apply_translation((-m.bounds[0][0] - m.extents[0] / 2, -m.bounds[0][1] - m.extents[1] / 2, 0))
        out.append(m)
    return out


def _stl(m: trimesh.Trimesh) -> bytes:
    return m.export(file_type="stl")


# ------------------------------------------------------------ divisione

def build(bodies: List[Tuple[trimesh.Trimesh, int]], colors: Dict[int, str],
          bed: Tuple[float, float, float], clear: float = CLEAR, painted: bool = False) -> Dict[str, object]:
    by: Dict[int, list] = {}
    for mesh, e in bodies:
        by.setdefault(e, []).append(_solid(mesh))
    solids = {e: _union(ms) for e, ms in by.items()}
    solids = {e: s for e, s in solids.items() if not s.is_empty() and s.volume() > 0.01}
    if len(solids) < 2:
        if painted:
            raise ColorSplitError(
                "I colori di questo modello sono dipinti sulla superficie, non sono pezzi separati: "
                "per ora OrcaForge divide solo i modelli con una parte per colore.")
        raise ColorSplitError("Il modello ha un colore solo: non c'è niente da dividere.")
    if len(solids) > MAX_COLORS:
        raise ColorSplitError(f"Il modello ha {len(solids)} colori: al massimo {MAX_COLORS}.")
    notes: List[Dict[str, object]] = []
    if painted:
        notes.append({"code": "painted"})

    # 1. pezzi che non si sovrappongono: dove due colori si compenetrano
    # vince il piu' piccolo (scritte affondate nella base), il grande
    # tiene la sede
    order = sorted(solids, key=lambda e: solids[e].volume())
    embedded: set = set()      # (pezzo, ospite)
    for i, small in enumerate(order):
        for big in order[i + 1:]:
            inter = solids[small] ^ solids[big]
            if not inter.is_empty() and inter.volume() > 0.05:
                solids[big] = solids[big] - solids[small]
                embedded.add((small, big))

    # 2. pezzi troppo piccoli: restano del colore che toccano di piu'
    merged: Dict[Tuple[int, int], int] = {}
    for e in list(order):
        keep = []
        for comp in solids[e].decompose():
            if not _tiny(comp):
                keep.append(comp)
                continue
            host = max((h for h in solids if h != e), key=lambda h: _contact(comp, solids[h]), default=None)
            if host is None or _contact(comp, solids[host]) <= 0:
                keep.append(comp)
                continue
            solids[host] = solids[host] + comp
            merged[(e, host)] = merged.get((e, host), 0) + 1
        solids[e] = _union(keep)
    for (e, host), n in merged.items():
        notes.append({"code": "small", "piece": e, "into": host, "count": n})
    solids = {e: s for e, s in solids.items() if not s.is_empty()}
    embedded = {(a, b) for a, b in embedded if a in solids and b in solids}
    if len(solids) < 2:
        raise ColorSplitError("Dopo aver tolto i dettagli troppo piccoli resta un colore solo.")

    joints: Dict[Tuple[int, int], str] = {}
    # 3. incassati: la sede si allarga del gioco (di lato rispetto a dove si infila)
    for piece, host in sorted(embedded):
        way = _insert_dir(solids[piece], solids[host])
        if way is None:
            notes.append({"code": "blocked", "piece": piece, "into": host})
            joints[(piece, host)] = "glue"
            continue
        dirs = "xy" if way in ("alto", "basso") else ("yz" if way in ("destra", "sinistra") else "xz")
        solids[host] = solids[host] - _dilate(solids[piece], clear, dirs)
        joints[(piece, host)] = "press:" + way

    # 4. appoggiati su un piano orizzontale: tenone e sede
    keys = sorted(solids)
    cover: Dict[Tuple[int, int], List[float]] = {}
    for a in keys:
        for b in keys:
            if a == b or (b, a) in joints or (a, b) in joints:
                continue
            if solids[a].min_gap(solids[b], 0.3) > 0.05:
                continue
            for z in sorted(_down_levels(solids[b])):
                if (solids[a].slice(z - 0.05) ^ solids[b].slice(z + 0.05)).area() < MIN_AREA:
                    continue          # a questa quota i due pezzi non si toccano
                r = _tenon(solids[a], solids[b], z, clear)
                if r is not None:
                    solids[a], solids[b], _way, ratio = r
                    joints[(b, a)] = "tenon"
                    cover.setdefault((b, a), []).append(ratio)
                else:
                    cover.setdefault((b, a), []).append(0.0)
    for (b, a), ratios in sorted(cover.items()):
        if joints.get((b, a)) == "tenon" and min(ratios) < 0.35:
            # tenoni solo in qualche punto (pareti sottili): il resto si incolla
            notes.append({"code": "glue_too", "piece": b, "into": a})

    # 5. tutto il resto che si tocca: colla
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            if (a, b) in joints or (b, a) in joints:
                continue
            if _contact(solids[a], solids[b]) >= MIN_AREA:
                joints[(a, b)] = "glue"
                notes.append({"code": "glue", "piece": a, "into": b})

    # istruzioni: prima il pezzo piu' grande, poi chi si monta su chi c'e' gia'
    placed = [max(solids, key=lambda e: solids[e].volume())]
    steps: List[Dict[str, object]] = [{"piece": placed[0], "how": "base", "into": []}]
    rest = [e for e in solids if e != placed[0]]
    def links_of(e):
        return [(k, v) for k, v in joints.items()
                if e in k and (k[0] if k[1] == e else k[1]) in placed]

    while rest:
        cands = [e for e in rest if links_of(e)]
        e = max(cands or rest, key=lambda x: solids[x].volume())
        links = links_of(e)
        hows = [v for _k, v in links]
        how = ("press" if any(v.startswith("press") for v in hows) else
               "tenon" if "tenon" in hows else "glue" if hows else "loose")
        steps.append({"piece": e, "how": how,
                      "into": sorted({k[1] if k[0] == e else k[0] for k, _v in links}),
                      "from": next((v.split(":")[1] for v in hows if v.startswith("press:")), "")})
        placed.append(e)
        rest.remove(e)

    # 5b. pezzi per colore, orientati e disposti sul piatto
    out_colors = []
    assembled = []
    lo = min(s.bounding_box()[2] for s in solids.values())
    hi = max(s.bounding_box()[5] for s in solids.values())
    # vista esplosa: ogni pezzo sale di un gradino nell'ordine di montaggio
    xy = max(max(sv.bounding_box()[3] for sv in solids.values()) - min(sv.bounding_box()[0] for sv in solids.values()),
             max(sv.bounding_box()[4] for sv in solids.values()) - min(sv.bounding_box()[1] for sv in solids.values()))
    explode = max(10.0, (hi - lo) * 0.6 + xy * 0.25)
    for rank, e in enumerate(placed):
        s = solids[e]
        comps = [sp._to_trimesh(c) for c in s.decompose()]
        plates = _plates([_orient(c) for c in comps], bed)
        vol = s.volume() / 1000.0
        hexc = colors.get(e, "#808080")
        out_colors.append({
            "ext": e, "hex": hexc, "name": color_name(hexc), "pieces": len(comps),
            "volume_cm3": round(vol, 2), "grams": round(vol * DENSITY, 1),
            "plates": [_stl(p) for p in plates],
            "plate_sizes": [[round(float(v), 1) for v in p.extents] for p in plates],
        })
        whole = sp._to_trimesh(s)
        boom = whole.copy()
        boom.apply_translation((0, 0, explode * rank))
        assembled.append({"ext": e, "hex": hexc, "stl": _stl(whole), "exploded": _stl(boom)})
    b = [min(s.bounding_box()[i] for s in solids.values()) for i in range(3)]
    t = [max(s.bounding_box()[i + 3] for s in solids.values()) for i in range(3)]
    return {
        "colors": out_colors, "assembled": assembled, "steps": steps, "notes": notes,
        "size": [round(t[i] - b[i], 1) for i in range(3)],
        "joints": [{"piece": k[0], "into": k[1], "how": v.split(":")[0]} for k, v in sorted(joints.items())],
    }


def scale_bodies(bodies: List[Tuple[trimesh.Trimesh, int]], scale: float) -> None:
    for m, _e in bodies:
        sp.scale_mesh(m, scale)


# ------------------------------------------------------------ esempio

def sample() -> bytes:
    """Targhetta di prova a tre colori (Accademia e chi non ha un modello):
    base bianca, cuore rosso incassato (incastro a pressione) e cornice nera
    appoggiata sopra (dente e incavo)."""
    from . import color_export

    mf = _mf()
    w, d = 70.0, 44.0
    plate_cs = mf.CrossSection.square((w - 8, d - 8)).translate((4, 4)).offset(4, mf.JoinType.Round,
                                                                             circular_segments=48)
    base = mf.Manifold.extrude(plate_cs, 3.0)
    t = np.linspace(0, 2 * np.pi, 96, endpoint=False)
    hx = 16 * np.sin(t) ** 3
    hy = 13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)
    # punti in senso antiorario (in senso orario la sezione resta vuota)
    heart_cs = mf.CrossSection([list(zip(hx * 0.75 + w / 2, hy * 0.75 + d / 2 + 1))[::-1]])
    heart = mf.Manifold.extrude(heart_cs, 2.5).translate((0, 0, 2.0))      # affondato 1 mm
    frame_cs = plate_cs - plate_cs.offset(-5.0, mf.JoinType.Round, circular_segments=48)
    frame = mf.Manifold.extrude(frame_cs, 1.6).translate((0, 0, 3.0))        # appoggiata sopra
    objs = []
    for name, m, mat in (("base", base, 0), ("cuore", heart, 1), ("cornice", frame, 2)):
        tm = sp._to_trimesh(m)
        objs.append((name, mat, tm.vertices.tolist(), tm.faces.tolist()))
    return color_export.write_3mf(objs, {0: "#F5F5F5", 1: "#C8201E", 2: "#1A1A1A"},
                                  assembly_name="targhetta")
