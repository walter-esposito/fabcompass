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

Fase 1: colori come volumi separati.
Fase 2a (2026-12-09): colori DIPINTI (pittura di Bambu Studio / OrcaSlicer /
PrusaSlicer, attributi paint_color / mmu_segmentation dei triangoli). Dove
la pittura sta su una faccia piatta, la zona dipinta diventa una piastrina
(1-2 mm) che entra a pressione in una sede nel pezzo: si aggiunge come corpo
in piu' del suo colore e il resto lo fa la fase 1. La pittura su superfici
curve resta del colore del pezzo e una nota lo dice.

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
INLAY_DEPTHS = (2.0, 1.6, 1.2)   # spessore delle piastrine dipinte, il primo che ci sta
INLAY_FLOOR = 0.6     # fondo lasciato sotto la sede di una piastrina
LAYER_MIN = 0.6      # strato di una faccia dipinta tutta: spessore fra questi due
LAYER_MAX = 2.0
BAND_BIN = 0.3        # mm: fette per cercare le fasce di colore
BAND_FILL = 0.7       # parte del fianco dipinta perche' sia una fascia
BAND_MIN_H = 1.0      # fasce piu' basse: restano dipinte
THROUGH_MAX = 4.0     # pezzi piu' sottili di cosi': la zona dipinta passa da parte a parte
THROUGH_MIN = 1.0     # ...ma deve avere almeno questo spessore per tenere
EDGE_OPEN = 0.5       # parte del bordo di una zona dipinta che puo' uscire dalla faccia

_NAMES = [
    ("bianco", (245, 245, 245)), ("nero", (20, 20, 20)), ("grigio", (128, 128, 128)),
    ("rosso", (200, 30, 30)), ("arancione", (240, 120, 20)), ("giallo", (245, 210, 30)),
    ("verde", (40, 150, 60)), ("verde chiaro", (140, 210, 90)), ("blu", (30, 70, 180)),
    ("azzurro", (90, 170, 230)), ("viola", (120, 60, 160)), ("rosa", (240, 140, 180)),
    ("marrone", (120, 75, 40)), ("beige", (225, 200, 160)), ("oro", (200, 160, 60)),
]


class ColorSplitError(ValueError):
    pass


def fit_clear(dovetail_fix: float) -> float:
    """Gioco degli incastri corretto dalla prova degli incastri: segue in
    proporzione il gioco della coda di rondine (split.DT_CLEAR)."""
    k = max(0.0, sp.DT_CLEAR + float(dovetail_fix or 0.0)) / sp.DT_CLEAR
    return round(max(0.05, CLEAR * k), 3)


def color_name(hex_color: str) -> str:
    """Nome italiano del colore piu' vicino (per le istruzioni)."""
    try:
        c = tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    except (ValueError, TypeError):
        return "colore"
    return min(_NAMES, key=lambda nc: sum((a - b) ** 2 for a, b in zip(nc[1], c)))[0]


# ------------------------------------------------------------ lettura

def no_paint() -> Dict[str, object]:
    return {"any": False, "inlays": set(), "left": {}, "layers": False}


def load(files: List[Tuple[bytes, str]]) -> Tuple[List[Tuple[trimesh.Trimesh, int]], Dict[int, str], Dict[str, object]]:
    """(corpi con il loro filamento 1-based, colori dei filamenti, pittura).

    pittura: {"any": c'e' pittura, "inlays": filamenti diventati piastrine,
    "left": {filamento: mm2 dipinti rimasti del colore del pezzo}}.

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
    return bodies, colors, no_paint()


# ------------------------------------------------------------ pittura
#
# Formato (TriangleSelector di PrusaSlicer, uguale in Bambu Studio e
# OrcaSlicer): per ogni triangolo dipinto una stringa esadecimale letta
# dall'ULTIMO carattere al primo, un nibble per carattere. Nibble: 2 bit
# bassi = lati divisi (0 = foglia), 2 alti = stato della foglia (3 = segue
# un nibble con stato-3; 15 in quel nibble = segue stato-18) oppure lato
# speciale. Un triangolo diviso ha 2, 3 o 4 figli, letti dall'ultimo al
# primo; i nuovi vertici sono punti medi dei lati. Stato 0 = colore della
# parte, n = filamento n.

def _children(t: np.ndarray, nss: int, ss: int) -> List[np.ndarray]:
    a = [t[ss % 3], t[(ss + 1) % 3], t[(ss + 2) % 3]]
    if nss == 1:
        m = (a[2] + a[1]) / 2
        return [np.array([a[0], a[1], m]), np.array([m, a[2], a[0]])]
    if nss == 2:
        m01 = (a[1] + a[0]) / 2
        m02 = (a[0] + a[2]) / 2
        return [np.array([a[0], m01, m02]), np.array([m01, a[1], m02]), np.array([a[1], a[2], m02])]
    m01 = (a[1] + a[0]) / 2
    m12 = (a[2] + a[1]) / 2
    m20 = (a[0] + a[2]) / 2
    return [np.array([a[0], m01, m20]), np.array([m01, a[1], m12]),
            np.array([m12, a[2], m20]), np.array([m01, m12, m20])]


def decode_paint(tri: np.ndarray, code: str) -> List[Tuple[np.ndarray, int]]:
    """Triangolo + stringa della pittura -> foglie [(triangolo 3x3, stato)]."""
    nib = [int(c, 16) for c in reversed(code.strip())]
    pos = [0]

    def nxt() -> int:
        if pos[0] >= len(nib):
            raise ValueError("pittura troncata")
        pos[0] += 1
        return nib[pos[0] - 1]

    out: List[Tuple[np.ndarray, int]] = []

    def rec(t: np.ndarray, depth: int) -> None:
        c = nxt()
        nss = c & 3
        if nss == 0:
            if (c & 12) == 12:
                n = nxt()
                state = nxt() + 18 if n == 15 else n + 3
            else:
                state = c >> 2
            out.append((t, state))
            return
        if depth > 24:
            raise ValueError("pittura troppo profonda")
        kids = _children(t, nss, 0 if nss == 3 else c >> 2)
        for k in reversed(kids):
            rec(k, depth + 1)

    try:
        rec(np.asarray(tri, dtype=float), 0)
    except (ValueError, IndexError):
        return []          # pittura rovinata: come PrusaSlicer, il triangolo resta senza colore
    return out


def _leaf_state(code: str) -> Optional[int]:
    """Stato di un triangolo dipinto tutto di un colore (il caso comune), o None."""
    code = code.strip()
    if len(code) == 1:
        c = int(code, 16)
        return c >> 2 if (c & 3) == 0 and (c & 12) != 12 else None
    if len(code) == 2 and code[1] in "Cc":
        n = int(code[0], 16)
        return None if n == 15 else n + 3
    return None


def _painted_leaves(tris: np.ndarray, paint: List[Optional[str]]) -> Tuple[np.ndarray, np.ndarray]:
    out_t: List[np.ndarray] = []
    out_s: List[int] = []
    for t, code in zip(tris, paint):
        if not code:
            continue
        s = _leaf_state(code)
        if s is not None:
            if s:
                out_t.append(t)
                out_s.append(s)
            continue
        for leaf, st in decode_paint(t, code):
            if st:
                out_t.append(leaf)
                out_s.append(st)
    if not out_t:
        return np.zeros((0, 3, 3)), np.zeros(0, dtype=int)
    return np.array(out_t, dtype=float), np.array(out_s, dtype=int)


def _frame(n: np.ndarray) -> np.ndarray:
    """Base destrorsa (u, v, n) con n normale della faccia."""
    a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    u = np.cross(a, n)
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    return np.array([u, v, n])


def _cs_of(tris: np.ndarray, frame: np.ndarray, origin: np.ndarray):
    mf = _mf()
    p2 = (tris - origin) @ frame[:2].T                    # (n, 3, 2)
    a = ((p2[:, 1, 0] - p2[:, 0, 0]) * (p2[:, 2, 1] - p2[:, 0, 1])
         - (p2[:, 2, 0] - p2[:, 0, 0]) * (p2[:, 1, 1] - p2[:, 0, 1]))
    p2 = p2[np.abs(a) > 1e-9]
    a = a[np.abs(a) > 1e-9]
    p2[a < 0] = p2[a < 0][:, ::-1]
    if not len(p2):
        return mf.CrossSection()
    return mf.CrossSection([q for q in p2], mf.FillRule.Positive)


def _prism(cs, frame: np.ndarray, origin: np.ndarray, z0: float, z1: float):
    """Prisma della sezione cs fra z0 e z1 lungo la normale della faccia."""
    mf = _mf()
    m = mf.Manifold.extrude(cs, z1 - z0).translate((0, 0, z0))
    mtx = np.zeros((3, 4))
    mtx[:, :3] = frame.T
    mtx[:, 3] = origin
    return m.transform(mtx)


def paint_inlays(mesh: trimesh.Trimesh, ext: int, leaves: np.ndarray, states: np.ndarray,
                 why: Optional[list] = None) -> Tuple[List[tuple], Dict[int, float]]:
    """Zone dipinte di un corpo -> pezzi del loro colore.

    - zona su una faccia piatta, dentro la faccia: piastrina a incastro
      (si sovrappone al corpo: la sede la fa build);
    - faccia dipinta tutta (fondo, piano di un sottobicchiere): strato
      tagliato dal corpo, poi dente e incavo come due pezzi appoggiati;
    - fascia orizzontale tutt'attorno (coni, vasi): fetta tagliata alle
      quote dove cambia colore.

    Ritorna ([(pezzo, filamento, forma da togliere dal corpo o None)], {filamento: mm2
    dipinti rimasti}). why: se data, riceve (filamento, mm2, motivo) per
    ogni zona (diagnosi)."""
    sel = (states > 0) & (states != ext)
    leaves, states = leaves[sel], states[sel]
    left: Dict[int, float] = {}
    if not len(leaves):
        return [], left
    cr = np.cross(leaves[:, 1] - leaves[:, 0], leaves[:, 2] - leaves[:, 0])
    area = np.linalg.norm(cr, axis=1) / 2
    ok = area > 1e-9
    leaves, states, cr, area = leaves[ok], states[ok], cr[ok], area[ok]
    nrm = cr / (2 * area[:, None])
    off = np.einsum("ij,ij->i", nrm, leaves[:, 0])
    # facce del corpo, per sapere fin dove arriva la faccia piatta
    bt = mesh.triangles
    bn = mesh.face_normals
    boff = np.einsum("ij,ij->i", bn, bt[:, 0])

    host = None
    out: List[tuple] = []
    made = []                  # pezzi gia' fatti (un pezzo passante copre anche il retro)
    # fasce orizzontali tutt'attorno (coni, vasi): prima di tutto, e la
    # pittura che prendono non fa piu' piastrine o strati
    free = np.ones(len(leaves), dtype=bool)
    bands = _bands(mesh, leaves, states, nrm)
    if bands:
        host = _solid(mesh)
        n_host = len(host.decompose())
        mf = _mf()
        zc = leaves[:, :, 2].mean(axis=1)
        for st, z0, z1 in bands:
            b = host.bounding_box()
            slab = mf.Manifold.cube((b[3] - b[0] + 2, b[4] - b[1] + 2, z1 - z0)).translate((b[0] - 1, b[1] - 1, z0))
            piece = host ^ slab
            if piece.is_empty() or piece.volume() < 0.5:
                continue
            out.append((sp._to_trimesh(piece), st, slab))
            made.append(piece)
            inside = (states == st) & (zc >= z0 - 0.3) & (zc <= z1 + 0.3)
            if why is not None:
                why.append((st, round(float(area[inside & free].sum()), 1), f"band {z0:.1f}-{z1:.1f}"))
            free &= ~inside

    groups: Dict[Tuple[int, int, int, int, int], List[int]] = {}
    keys = np.column_stack([states, np.round(nrm * 50).astype(int), np.round(off / 0.1).astype(int)])
    for i, k in enumerate(map(tuple, keys)):
        if free[i]:
            groups.setdefault(k, []).append(i)

    left_idx: List[np.ndarray] = []
    holes = []                 # e le loro sedi allargate del gioco
    for k, idx in sorted(groups.items(), key=lambda kv: -float(area[kv[1]].sum())):
        idx = np.array(idx)
        st = int(k[0])
        a_tot = float(area[idx].sum())

        def leftover(reason: str) -> None:
            left_idx.append(idx)
            if why is not None:
                why.append((st, round(a_tot, 1), reason))

        if a_tot < MIN_AREA:
            leftover("small")
            continue
        n = nrm[idx].mean(axis=0)
        n /= np.linalg.norm(n)
        o = n * float(np.median(off[idx]))
        fr = _frame(n)
        pcs = _cs_of(leaves[idx], fr, o)
        pcs = pcs.offset(0.02).offset(-0.02)
        if pcs.area() < MIN_AREA or pcs.offset(-0.4).is_empty():
            leftover("thin")
            continue
        if host is None:
            host = _solid(mesh)
            n_host = len(host.decompose())
        # dove la zona esce dalla faccia piatta: se li' finisce il pezzo
        # (spigolo: cima di una scritta in rilievo, fondo) va bene; se il
        # solido continua appena sotto il piano, la superficie e' curva o
        # sfaccettata (coni, scafi) e una piastrina non ci sta
        on_face = (np.einsum("ij,j->i", bn, n) > 0.999) & (np.abs(boff - float(np.dot(n, o))) < 0.05)
        fcs = _cs_of(bt[on_face], fr, o).offset(0.02).offset(-0.02)
        opened = (pcs.offset(0.4) - pcs.offset(0.1)) - fcs.offset(0.1)
        if opened.area() > 0.05:
            cont = (host ^ _prism(opened, fr, o, -0.3, 0.0)).volume() / (0.3 * opened.area())
            if cont > EDGE_OPEN:
                leftover(f"curved {cont:.2f}")
                continue
        skin = host ^ _prism(pcs, fr, o, -0.2, 0.0)
        surf = skin.volume() / 0.2
        if made and surf > 0 and (_union(made) ^ skin).volume() / 0.2 >= 0.9 * surf:
            if why is not None:
                why.append((st, round(a_tot, 1), "covered"))
            continue
        depth = None
        for d in INLAY_DEPTHS:
            z = d + CLEAR + 0.05
            under = (host ^ _prism(pcs, fr, o, -(z + INLAY_FLOOR), -z)).volume() / INLAY_FLOOR
            if surf > 0 and under >= 0.95 * surf:
                depth = d
                break
        top = 1.0
        layer = False
        whole = pcs.area() > 0.85 * max(fcs.area(), 1e-9)
        if whole and depth is not None:
            # faccia dipinta tutta: e' una piastrina solo se il pezzo la
            # tiene di lato (cima di una scritta in rilievo che affonda
            # nella base); il piano di una scatola dipinto tutto no
            ring = pcs.offset(0.6) - pcs.offset(0.1)
            held = ((host ^ _prism(ring, fr, o, -depth, -0.2)).volume()
                    / max(ring.area() * (depth - 0.2), 1e-9))
            if held < 0.3:
                depth = None
        if depth is None and whole and abs(n[2]) > 0.99:
            total = (host ^ _prism(pcs, fr, o, -50.0, 0.0)).volume() / max(surf, 1e-9)
            t = min(LAYER_MAX, max(LAYER_MIN, 0.4 * total))
            if total - t < LAYER_MIN:
                leftover(f"layer-thin t={total:.1f}")
                continue
            depth, layer = t, True
        if depth is None and whole:
            # faccia laterale dipinta tutta (faccette di un cono, fianco di
            # una scatola): una pelle da incollare non serve, si ritocca
            leftover("whole-side")
            continue
        if depth is None:
            # pezzo sottile (sottobicchieri, biglietti): niente fondo sotto la
            # sede, la zona passa da parte a parte e tiene per i fianchi
            # (intarsio "a puzzle"). Non se e' quasi tutta la faccia: li'
            # resterebbe poco o niente del pezzo che la ospita.
            thick = (host ^ _prism(pcs, fr, o, -THROUGH_MAX, 0.0)).volume() / max(surf, 1e-9)
            deeper = (host ^ _prism(pcs, fr, o, -2 * THROUGH_MAX, -THROUGH_MAX)).volume()
            if (surf > 0 and THROUGH_MIN <= thick and deeper < 0.02 * surf
                    and pcs.area() <= 0.85 * max(fcs.area(), 1e-9)):
                depth, top = THROUGH_MAX + 0.5, 1.0
            else:
                leftover(f"shallow {surf:.0f}/{under:.0f} t={thick:.1f}")   # parete troppo sottile per una sede
                continue
        # oltre il bordo della faccia c'e' aria: il taglio va un po' piu' in
        # la' (i fianchi del prisma non coincidono con le pareti del pezzo,
        # che lascerebbero schegge)
        cut = pcs + (pcs.offset(0.3) - fcs)
        tool = _prism(cut, fr, o, -depth, top)
        piece = host ^ tool
        if piece.is_empty() or piece.volume() < 0.5:
            leftover("empty")
            continue
        # la piastrina non deve staccare parti del pezzo (l'interno delle
        # "o" con un pezzo passante, un rilievo dipinto sui due lati)
        # (con la sede gia' allargata del gioco, come fara' build: e' il
        # prisma del contorno allargato, fatto in 2D perche' costa poco)
        hole = piece if layer else host ^ _prism(cut.offset(CLEAR + 0.1), fr, o, -(depth + CLEAR + 0.1), top)
        rest = host - _union(holes + [hole])
        if len([c for c in rest.decompose() if c.volume() >= 0.5]) > n_host:
            leftover("islands")
            continue
        holes.append(hole)
        out.append((sp._to_trimesh(piece), st, tool if layer else None))
        made.append(piece)
        if why is not None:
            why.append((st, round(a_tot, 1), f"{'layer' if layer else 'inlay'} d={depth:.2f}"))
    # pittura rimasta: non conta quella che sta gia' su una piastrina (i
    # fianchi di una scritta in rilievo dipinta sono dentro la piastrina)
    if left_idx:
        rest = np.concatenate(left_idx)
        if made and len(rest):
            from scipy.spatial import cKDTree

            pts = []
            for t, _e, _c in out:
                n_pts = int(min(200000, max(500, t.area / 0.05)))
                pts.append(trimesh.sample.sample_surface(t, n_pts, seed=1)[0])
            d, _i = cKDTree(np.concatenate(pts)).query(leaves[rest].mean(axis=1))
            rest = rest[d > 0.4]
        for st in np.unique(states[rest]):
            left[int(st)] = float(area[rest][states[rest] == st].sum())
    return out, left


def _bands(mesh: trimesh.Trimesh, leaves: np.ndarray, states: np.ndarray, nrm: np.ndarray
           ) -> List[Tuple[int, float, float]]:
    """Fasce orizzontali dipinte tutt'attorno al corpo: [(filamento, z0, z1)].

    Per ogni fetta alta BAND_BIN: area dei fianchi del corpo e area dei
    fianchi dipinti di ogni colore (triangoli spezzettati a 0,6 mm, cosi' il
    centro dice bene a che quota stanno)."""
    side = np.abs(mesh.face_normals[:, 2]) < 0.9
    if not side.any() or not len(leaves) or mesh.area_faces[side].sum() > 150000:
        return []           # (corpi enormi: spezzettare i fianchi costerebbe troppo)
    lo, hi = float(mesh.bounds[0][2]), float(mesh.bounds[1][2])
    nb = int(math.ceil((hi - lo) / BAND_BIN)) + 1
    if nb < 3 or nb > 4000:
        return []

    def per_bin(tris: np.ndarray) -> np.ndarray:
        v = tris.reshape(-1, 3)
        f = np.arange(len(v)).reshape(-1, 3)
        try:
            v, f = trimesh.remesh.subdivide_to_size(v, f, max_edge=0.6, max_iter=12)
        except ValueError:
            pass
        t = v[f]
        a = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / 2
        k = np.clip(((t[:, :, 2].mean(axis=1) - lo) / BAND_BIN).astype(int), 0, nb - 1)
        return np.bincount(k, weights=a, minlength=nb)

    body = per_bin(mesh.triangles[side])
    out: List[Tuple[int, float, float]] = []
    lat = np.abs(nrm[:, 2]) < 0.9
    for st in np.unique(states[lat]):
        sel = lat & (states == st)
        if sel.sum() < 3:
            continue
        ratio = per_bin(leaves[sel]) / np.maximum(body, 1e-9)
        full = (ratio >= BAND_FILL) & (body > 1e-6)
        # fasce: fette piene consecutive (un buco di una fetta si chiude)
        k = 0
        while k < nb:
            if not full[k]:
                k += 1
                continue
            j = k
            while j + 1 < nb and (full[j + 1] or (j + 2 < nb and full[j + 2])):
                j += 1
            z0, z1 = lo + k * BAND_BIN, lo + (j + 1) * BAND_BIN
            # quote vere: dove sta la pittura (non il bordo della fetta)
            zs = leaves[sel][:, :, 2]
            inb = (zs.mean(axis=1) >= z0 - BAND_BIN) & (zs.mean(axis=1) <= z1 + BAND_BIN)
            if inb.any():
                z0, z1 = max(lo, float(zs[inb].min())), min(hi, float(zs[inb].max()))
            if z1 - z0 >= BAND_MIN_H:
                out.append((int(st), z0, z1))
            k = j + 1
    return out


def _load_3mf(data: bytes) -> Tuple[List[Tuple[trimesh.Trimesh, int]], Dict[int, str], Dict[str, object]]:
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

        def walk(path: str, oid: str, depth: int, top: Optional[str], ext: int) -> list:
            obj = reader.objects(path).get(oid)
            if obj is None or depth > 8:
                return []
            out: list = []
            for child in obj:
                kind = oh._local(child.tag)
                if kind == "mesh":
                    t, paint = _mesh_paint(child)
                    if not len(t):
                        continue
                    if depth == 0 and oid in pvol:
                        for first, last, e in pvol[oid]:
                            if last >= first:
                                out.append((t[first:last + 1], e, paint and paint[first:last + 1]))
                    else:
                        out.append((t, ext, paint))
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
                        out.extend((sp._world(t, mtx), ee, pp)
                                   for t, ee, pp in walk(sub, cid, depth + 1, top or oid, e))
            return out

        bodies: List[Tuple[trimesh.Trimesh, int]] = []
        info = no_paint()
        inlays: List[Tuple[trimesh.Trimesh, int]] = []
        kinds: set = set()
        for el in root.iter():
            if oh._local(el.tag) != "item" or el.get("printable") == "0":
                continue
            oid = el.get("objectid", "")
            mtx = oh._matrix(el.get("transform"))
            for t, e, paint in walk(root_path, oid, 0, None, obj_ext.get(oid, 1)):
                wt = sp._world(t, mtx)
                w = wt.reshape(-1, 3)
                mesh = sp._clean(trimesh.Trimesh(vertices=w, faces=np.arange(len(w)).reshape(-1, 3), process=False))
                bodies.append((mesh, e))
                if paint and any(paint):
                    info["any"] = True
                    leaves, states = _painted_leaves(wt, paint)
                    got, left = paint_inlays(mesh, e, leaves, states)
                    inlays.extend((m, ee) for m, ee, _c in got if _c is None)
                    carves = [(m, ee, _c) for m, ee, _c in got if _c is not None]
                    if carves:
                        # strati e fasce: tolti dal corpo, diventano pezzi
                        # appoggiati (dente e incavo li fa build)
                        # si toglie la forma del taglio, esatta (il pezzo
                        # riletto da STL lascerebbe schegge sottili)
                        cut = _solid(mesh) - _union([tool for _m, _ee, tool in carves])
                        bodies[-1] = (sp._to_trimesh(cut), e)
                        bodies.extend((m, ee) for m, ee, _t in carves)
                        kinds.add("layers")
                    for k, v in left.items():
                        info["left"][k] = info["left"].get(k, 0.0) + v
        bodies.extend(inlays)
        info["inlays"] = {e for _m, e in inlays}
        info["layers"] = "layers" in kinds
    if not bodies:
        raise ColorSplitError("Il progetto non contiene modelli 3D (forse è già preparato per la stampa).")
    for _m, e in bodies:
        colors.setdefault(e, "#F5F5F5" if e == 1 else "#808080")
    return bodies, colors, info


def _mesh_paint(mesh) -> Tuple[np.ndarray, Optional[List[Optional[str]]]]:
    """Triangoli di un <mesh> con la loro pittura (None se non e' dipinto)."""
    from . import overhangs as oh

    vs = ts = None
    for child in mesh:
        name = oh._local(child.tag)
        if name == "vertices":
            vs = child
        elif name == "triangles":
            ts = child
    if vs is None or ts is None or len(vs) == 0 or len(ts) == 0:
        return np.zeros((0, 3, 3)), None
    verts = np.array([(e.get("x"), e.get("y"), e.get("z")) for e in vs], dtype=float)
    faces = np.array([(e.get("v1"), e.get("v2"), e.get("v3")) for e in ts], dtype=np.int64)
    paint: List[Optional[str]] = []
    found = False
    for e in ts:
        code = e.get("paint_color")
        if code is None:
            for k, v in e.attrib.items():
                if k.endswith("mmu_segmentation"):
                    code = v
                    break
        if code:
            found = True
        paint.append(code or None)
    return verts[faces], (paint if found else None)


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


def _no_slivers(m):
    """Toglie le schegge di volume quasi nullo che lasciano le booleane."""
    comps = m.decompose()
    keep = [c for c in comps if c.volume() >= 0.5]
    return m if len(keep) == len(comps) else _union(keep)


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


def _near(host, piece, pad: float):
    """La parte dell'ospite attorno al pezzo (le prove costano meno)."""
    mf = _mf()
    b = piece.bounding_box()
    box = mf.Manifold.cube((b[3] - b[0] + 2 * pad, b[4] - b[1] + 2 * pad, b[5] - b[2] + 2 * pad)
                           ).translate((b[0] - pad, b[1] - pad, b[2] - pad))
    return host ^ box


def _insert_dir(piece, host) -> Optional[str]:
    """Da che parte si infila un pezzo incassato nella sua sede."""
    sz = _size(piece)
    host = _near(host, piece, max(sz) + 1.0)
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


# ------------------------------------------------- piatti con più colori
# (2026-12-10, richiesta dell'utente) Sulle stampanti multicolore i pezzi
# di colori diversi possono andare sullo stesso piatto:
# - "oggetti": OrcaSlicer stampa un oggetto alla volta (print_sequence
#   "by object"); ogni colore e' UN gruppo di pezzi vicini, cosi' si cambia
#   filamento una volta per colore. Fra i gruppi serve lo spazio della
#   testina (extruder_clearance del profilo) e solo l'ultimo gruppo puo'
#   superare l'altezza della barra (extruder_clearance_height_to_rod).
# - "strati": stampa normale strato per strato, solo per le stampanti a
#   cambio testina (con un ugello solo, AMS, sarebbe un cambio per strato).

MIXED_MODES = ("oggetti", "strati")


def _clusters(pieces: List[trimesh.Trimesh], bed: Tuple[float, float]) -> List[trimesh.Trimesh]:
    """I pezzi di un colore in gruppi compatti (quasi quadrati), il meno
    possibile: piu' gruppi solo se non stanno in uno grande come il piatto."""
    full = (bed[0] - 2 * MARGIN, bed[1] - 2 * MARGIN)
    big = max(max(min(p.extents[0], p.extents[1]), 1.0) for p in pieces)
    area = sum((p.extents[0] + GAP) * (p.extents[1] + GAP) for p in pieces)
    side = max(big, math.sqrt(area * 1.25))
    while side < min(full):
        try:
            out = _plates(pieces, (side + 2 * MARGIN, side + 2 * MARGIN))
        except ColorSplitError:
            out = []
        if len(out) == 1:
            return out
        side *= 1.15
    return _plates(pieces, bed)


def mixed_plates(res: Dict[str, object], bed: Tuple[float, float], mode: str, tools: int,
                 clearance: float, rod: float) -> List[Dict[str, object]]:
    """Piatti misti: [{"groups": [(ext, mesh gia' al suo posto)], "colors":
    [ext nell'ordine di stampa], "size": [w, d]}]. Ogni piatto ha al massimo
    `tools` colori; in "oggetti" i gruppi sono distanziati di `clearance` e
    al massimo uno e' piu' alto di `rod`."""
    from .plate import _maxrects

    if mode not in MIXED_MODES:
        raise ColorSplitError("Modo di stampa sconosciuto.")
    tools = max(1, int(tools))
    space = clearance + 2.0 if mode == "oggetti" else GAP
    W, D = bed[0] - 2 * MARGIN + space, bed[1] - 2 * MARGIN + space
    groups: List[Tuple[int, trimesh.Trimesh]] = []
    for c in res["colors"]:  # type: ignore[union-attr]
        for g in _clusters(c["parts"], bed):
            groups.append((c["ext"], g))
    tall = lambda g: mode == "oggetti" and g.extents[2] > rod - 0.5  # noqa: E731
    plates: List[List[Tuple[int, trimesh.Trimesh]]] = []

    def fits(pl) -> Optional[list]:
        if len({e for e, _ in pl}) > tools or sum(tall(g) for _, g in pl) > 1:
            return None
        pos = _maxrects([(g.extents[0] + space, g.extents[1] + space) for _, g in pl], W, D)
        return None if any(p is None for p in pos) else pos

    # i gruppi piu' grandi per primi, ognuno nel primo piatto dove sta
    for e, g in sorted(groups, key=lambda x: -x[1].extents[0] * x[1].extents[1]):
        for pl in plates:
            if fits(pl + [(e, g)]) is not None:
                pl.append((e, g))
                break
        else:
            plates.append([(e, g)])
    out = []
    order = [c["ext"] for c in res["colors"]]  # type: ignore[union-attr]
    for pl in plates:
        # ordine di stampa: un colore dopo l'altro, il gruppo alto per ultimo
        last = next((e for e, g in pl if tall(g)), None)
        cols = sorted({e for e, _ in pl}, key=lambda e: (e == last, order.index(e)))
        pl.sort(key=lambda x: (cols.index(x[0]), tall(x[1])))
        pos = fits(pl)
        placed = []
        for (e, g), (x, y, rot) in zip(pl, pos):
            q = g.copy()
            if rot:
                q.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (0, 0, 1)))
            q.apply_translation((x - q.bounds[0][0], y - q.bounds[0][1], -q.bounds[0][2]))
            placed.append((e, q))
        allm = trimesh.util.concatenate([q for _, q in placed])
        cx, cy = allm.bounds[0][:2] + allm.extents[:2] / 2
        for _, q in placed:
            q.apply_translation((-cx, -cy, 0))
        out.append({"groups": placed, "colors": cols,
                    "size": [round(float(allm.extents[0]), 1), round(float(allm.extents[1]), 1)],
                    "tall": last is not None})
    return out


def mixed_3mf(plate: Dict[str, object], colors: Dict[int, str]) -> bytes:
    """3MF del piatto misto: un oggetto per gruppo, un filamento per colore
    (1 = primo colore stampato)."""
    from .color_export import write_3mf_plate

    cols: List[int] = plate["colors"]  # type: ignore[assignment]
    groups = []
    for k, (e, m) in enumerate(plate["groups"]):  # type: ignore[union-attr]
        name = f"{color_name(colors.get(e, '#808080'))} {k + 1}"
        c = m.bounds[0][:2] + m.extents[:2] / 2
        v = (m.vertices - [c[0], c[1], 0]).tolist()
        groups.append((name, [(name, cols.index(e), v, m.faces.tolist())], (float(c[0]), float(c[1]))))
    return write_3mf_plate(groups, {i: colors.get(e, "#808080") for i, e in enumerate(cols)})


# ------------------------------------------------------------ divisione

def build(bodies: List[Tuple[trimesh.Trimesh, int]], colors: Dict[int, str],
          bed: Tuple[float, float, float], clear: float = CLEAR,
          painted: Optional[Dict[str, object]] = None) -> Dict[str, object]:
    paint = painted or no_paint()
    inlay_exts = set(paint.get("inlays") or ())
    by: Dict[int, list] = {}
    for mesh, e in bodies:
        by.setdefault(e, []).append(_solid(mesh))
    solids = {e: _union(ms) for e, ms in by.items()}
    solids = {e: s for e, s in solids.items() if not s.is_empty() and s.volume() > 0.01}
    if len(solids) < 2:
        if paint.get("any"):
            raise ColorSplitError(
                "I colori di questo modello sono dipinti su superfici curve (o in zone troppo sottili): "
                "per ora FabCompass trasforma in pezzi solo i colori dipinti sulle facce piatte.")
        raise ColorSplitError("Il modello ha un colore solo: non c'è niente da dividere.")
    if len(solids) > MAX_COLORS:
        raise ColorSplitError(f"Il modello ha {len(solids)} colori: al massimo {MAX_COLORS}.")
    notes: List[Dict[str, object]] = []
    for e, a in sorted((paint.get("left") or {}).items()):
        if a >= 1.0:
            notes.append({"code": "painted", "piece": e, "area": round(a)})
    if inlay_exts:
        notes.append({"code": "inlay", "pieces": sorted(inlay_exts)})
    if paint.get("layers"):
        notes.append({"code": "layers"})

    # 1. pezzi che non si sovrappongono: dove due colori si compenetrano
    # vince il piu' piccolo (scritte affondate nella base), il grande
    # tiene la sede. Le piastrine dei colori dipinti vincono sempre.
    order = sorted(solids, key=lambda e: (e not in inlay_exts, solids[e].volume()))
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
            if comp.volume() < 0.5:
                continue          # schegge delle booleane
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
    # 3. incassati: la sede si allarga del gioco (di lato rispetto a dove si
    # infila), pezzo per pezzo: ognuno ha la sua direzione
    for piece, host in sorted(embedded):
        ways: Dict[str, int] = {}
        blocked = 0
        holes = []
        for comp in solids[piece].decompose():
            if comp.min_gap(solids[host], 0.3) > 0.05:
                continue
            way = _insert_dir(comp, solids[host])
            if way is None:
                blocked += 1
                continue
            ways[way] = ways.get(way, 0) + 1
            dirs = "xy" if way in ("alto", "basso") else ("yz" if way in ("destra", "sinistra") else "xz")
            holes.append(_dilate(comp, clear, dirs))
        if holes:
            solids[host] = solids[host] - _union(holes)
        if blocked:
            notes.append({"code": "blocked", "piece": piece, "into": host})
        if ways:
            joints[(piece, host)] = "press:" + max(ways, key=lambda w: ways[w])
        elif blocked:
            joints[(piece, host)] = "glue"

    solids = {e: _no_slivers(s) for e, s in solids.items()}

    # 4. appoggiati su un piano orizzontale: tenone e sede
    keys = sorted(solids)
    cover: Dict[Tuple[int, int], List[float]] = {}
    for a in keys:
        for b in keys:
            # incassati e incollati: gia' fatti; con i denti invece servono
            # tutte e due le direzioni (fascia in mezzo: sotto e sopra)
            if a == b or (b, a) in joints or joints.get((a, b), "tenon") != "tenon":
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
    solids = {e: _no_slivers(s) for e, s in solids.items()}
    out_colors = []
    assembled = []
    lo = min(s.bounding_box()[2] for s in solids.values())
    hi = max(s.bounding_box()[5] for s in solids.values())
    # vista esplosa: ogni pezzo sale di un gradino nell'ordine di montaggio
    xy = max(max(sv.bounding_box()[3] for sv in solids.values()) - min(sv.bounding_box()[0] for sv in solids.values()),
             max(sv.bounding_box()[4] for sv in solids.values()) - min(sv.bounding_box()[1] for sv in solids.values()))
    explode = max(10.0, (hi - lo) * 0.6 + xy * 0.25)
    base_box = solids[placed[0]].bounding_box()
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
            "parts": [_orient(c) for c in comps],     # per i piatti misti (non va nell'API)
        })
        whole = sp._to_trimesh(s)
        boom = whole.copy()
        # i pezzi che stanno sotto la base (strato dipinto del fondo) scendono
        bb = s.bounding_box()
        down = rank > 0 and (bb[2] + bb[5]) / 2 < (base_box[2] + base_box[5]) / 2 - 0.01
        boom.apply_translation((0, 0, -explode * rank if down else explode * rank))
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
