"""Cintura arrotolata stampata in un pezzo (print-in-place), 2026-12-15.

Richiesta dell'utente: la cintura a maglie con i perni di filamento (belt3d)
resta; in più una versione che esce dalla stampante già unita, senza pezzi da
montare, e più forte a trazione.

Come è fatta: la cintura è stampata IN PIEDI (l'altezza della cintura è l'asse
Z) e arrotolata a spirale come la molla di un orologio. Ogni maglia è una
lastra verticale; due maglie vicine sono unite da una cerniera con l'asse
verticale:
  - la maglia «A» ha il perno (pieno, dal piatto alla cima) e tre dischi
    (sotto, in mezzo, sopra);
  - la maglia «B» ha due anelli col foro che girano attorno al perno, fra i
    dischi di A.
Fra le parti c'è sempre aria (gioco radiale «c» fra perno e foro, «g» in
verticale). Le superfici fra un disco e un anello sono coni a 45°: il fondo di
ogni disco di A cresce dal perno verso fuori e il fondo di ogni anello di B
scende verso il bordo, così niente stampa nel vuoto su una superficie piatta
(che si incollerebbe alla parte sotto).

Trazione: le lastre tirano lungo le linee di stampa (il verso più forte) e il
perno da 5 mm lavora a taglio su quattro piani, sostenuto da tre dischi.
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import numpy as np

from .parametric3d import _mf

# per filamento: spessore lastra, raggio rulli, raggio perno, gioco radiale, gioco verticale
MATERIALS: Dict[str, Dict[str, float]] = {
    "pla": {"t": 3.0, "R": 5.5, "rp": 2.5, "c": 0.45, "g": 0.6},
    "petg": {"t": 3.0, "R": 5.5, "rp": 2.5, "c": 0.5, "g": 0.6},
    "tpu": {"t": 3.6, "R": 5.8, "rp": 2.6, "c": 0.6, "g": 0.7},
}
PITCH = 25.0             # distanza fra gli assi di due cerniere
BUCKLE_LEN = 50.0        # fibbia: dall'asse della sua cerniera alla punta
PEG_FROM_END = 14.0
PEG_D, HOLE_D = 6.0, 6.8
TAIL_HOLES = 6
OVERLAP = 110.0
R0 = 28.0                # raggio del primo giro (al centro della spirale)
SEGS = 5                 # dischi e anelli: A B A B A
FOOT = 0.45              # primo strato: gioco in più contro il piede d'elefante
PROCESS = {"enable_support": "0", "elefant_foot_compensation": "0.15", "brim_type": "no_brim",
           "layer_height": "0.2", "initial_layer_print_height": "0.2", "wall_loops": "3",
           "sparse_infill_density": "100%"}


def roll_k(mat: str, gap: float = 0.0) -> Dict[str, float]:
    k = dict(MATERIALS[mat])
    if gap > 0:
        k["c"] = gap
    k["Rk"] = k["R"] + k["c"]
    k["s"] = 2 * k["R"] + 2.0          # passo della spirale (da un giro al successivo)
    return k


# ------------------------------------------------------------------ cerniera

def _profiles(H: float, k: Dict[str, float]):
    """Sezioni (r, z) della parte A (perno + dischi) e B (anelli col foro),
    fino al raggio Rk + 0.3 (la striscia che le unisce alla loro lastra)."""
    mf = _mf()
    R, rp, c, g = k["R"], k["rp"], k["c"], k["g"]
    rb, rm, rk = rp + c, rp + (R - rp) / 2, k["Rk"] + 0.3

    def clamp(r):
        return min(max(r, rp), R)

    def iface(i, r):
        """Superficie fra il segmento i-1 e il segmento i."""
        z = i * H / SEGS
        if (i - 1) % 2 == 0:            # sotto A, sopra B: cima di A a punta (alta sul perno)
            return z - (clamp(r) - rm)
        return z + (clamp(r) - rm)      # sotto B, sopra A: fondo di A che cresce dal perno

    def seg(i, r_in):
        rs = [r_in] + [r for r in (rp, R) if r > r_in] + [rk]
        bot = [(r, 0.0 if i == 0 else iface(i, r) + g / 2) for r in rs]
        top = [(r, H if i == SEGS - 1 else iface(i + 1, r) - g / 2) for r in reversed(rs)]
        return bot + top

    a = [seg(i, 0.0) for i in range(0, SEGS, 2)] + [[(0, 0), (rp, 0), (rp, H), (0, H)]]
    b = [seg(i, rb) for i in range(1, SEGS, 2)]
    A = mf.CrossSection.batch_boolean([mf.CrossSection([p]) for p in a], mf.OpType.Add)
    B = mf.CrossSection.batch_boolean([mf.CrossSection([p]) for p in b], mf.OpType.Add)
    return A, B


class Kit:
    """Pezzi già pronti nel sistema locale di una maglia: x lungo la maglia."""

    def __init__(self, H: float, k: Dict[str, float]):
        mf = _mf()
        self.mf, self.H, self.k = mf, H, k
        A, B = _profiles(H, k)
        R, t, rk = k["R"], k["t"], k["Rk"]
        keep = (mf.Manifold.cylinder(H + 2, R, R, 72).translate((0, 0, -1)) +
                mf.Manifold.cube((rk + 1, t, H + 2)).translate((0, -t / 2, -1)))
        self.hA = mf.Manifold.revolve(A, 72) ^ keep      # rulli verso +x
        self.hB = mf.Manifold.revolve(B, 72) ^ keep
        self.cut = mf.Manifold.cylinder(H + 2, rk, rk, 72).translate((0, 0, -1))
        self.foot = mf.Manifold.cylinder(FOOT, rk + 0.3, rk + 0.3, 72)

    def plate(self, L: float, start: str, end: str, hole: bool = False, peg: int = 0):
        """Lastra lunga L da x=0 a x=L. start/end: "B", "A" o "" (punta tonda)."""
        mf, H, t = self.mf, self.H, self.k["t"]
        m = mf.Manifold.cube((L, t, H)).translate((0, -t / 2, 0))
        for x, role, ang in ((0.0, start, 0.0), (L, end, 180.0)):
            if role:
                m = m - self.cut.translate((x, 0, 0))
            else:
                m = m + mf.Manifold.cylinder(H, t / 2, t / 2, 32).translate((x, 0, 0))
        for x, role, ang in ((0.0, start, 0.0), (L, end, 180.0)):
            if role == "A":
                m = m + self.hA.rotate((0, 0, ang)).translate((x, 0, 0))
            elif role == "B":
                m = m - self.foot.translate((x, 0, 0)) + self.hB.rotate((0, 0, ang)).translate((x, 0, 0))
        if hole:
            m = m - self._hole(L / 2)
        if peg:
            m = m + self._peg(PEG_FROM_END, peg)
        return m

    def _hole(self, x):
        mf, t = self.mf, self.k["t"]
        cs = _teardrop(HOLE_D / 2, up=True)
        # profilo nel piano (x, z), estruso lungo y attraverso la lastra
        return cs.extrude(t + 2).rotate((90, 0, 0)).translate((x, t / 2 + 1, self.H / 2))

    def _peg(self, x, side: int):
        """Piolo orizzontale sulla faccia y = side·t/2, a goccia (punta in basso
        tagliata) per stamparlo senza supporti."""
        t, R = self.k["t"], self.k["R"]
        length = (R - t / 2) + t + 1.5
        cs = _teardrop(PEG_D / 2, up=False, flat=HOLE_D / 2 - 0.2)
        peg = cs.extrude(length).rotate((90, 0, 0))          # da y=0 a y=-length
        if side > 0:
            peg = peg.mirror((0, 1, 0))
        return peg.translate((x, side * (t / 2 - 0.2), self.H / 2))


def _teardrop(r: float, up: bool, flat: float = 0.0):
    """Cerchio con la punta a 45° (in alto per un foro, in basso per un piolo),
    tagliata a «flat» (o poco oltre il cerchio)."""
    mf = _mf()
    tip = r * math.sqrt(2)
    cut = flat or r + 0.6
    sgn = 1 if up else -1
    cs = mf.CrossSection.batch_hull([mf.CrossSection.circle(r, 48),
                                     mf.CrossSection.square((0.01, 0.01), True).translate((0, sgn * tip))])
    box = mf.CrossSection.square((4 * r, 2 * cut), True)
    return cs ^ box


# ------------------------------------------------------------------ spirale

def spiral_points(n: int, k: Dict[str, float]) -> List[np.ndarray]:
    """n+1 punti sulla spirale (dal centro verso fuori), a distanza PITCH."""
    s = k["s"] + PITCH ** 2 / (8 * R0)

    def at(phi):
        r = R0 + s * phi / (2 * math.pi)
        return np.array([r * math.cos(phi), r * math.sin(phi)])

    pts, phi = [at(0.0)], 0.0
    for _ in range(n):
        lo, hi = phi, phi + 2.0
        for _ in range(60):
            mid = (lo + hi) / 2
            if np.linalg.norm(at(mid) - pts[-1]) < PITCH:
                lo = mid
            else:
                hi = mid
        phi = hi
        pts.append(at(phi))
    return pts


def _place(m, a: np.ndarray, b: np.ndarray):
    d = b - a
    ang = math.degrees(math.atan2(d[1], d[0]))
    return m.rotate((0, 0, ang)).translate((float(a[0]), float(a[1]), 0))


def chain(p: dict) -> Tuple[List[Tuple[str, object]], int, float]:
    """Pezzi già al loro posto: [(nome, solido)], numero di maglie, lunghezza."""
    H = float(p["width"])
    k = roll_k(p["material"], float(p.get("gap") or 0))
    kit = Kit(H, k)
    total = float(p["waist"]) * 10 + OVERLAP
    n = max(TAIL_HOLES + 2, int(math.ceil((total - BUCKLE_LEN) / PITCH)))
    pts = spiral_points(n, k)          # pts[0] = punta, pts[n] = cerniera della fibbia
    plain = kit.plate(PITCH, "B", "A")
    holed = kit.plate(PITCH, "B", "A", hole=True)
    tip = kit.plate(PITCH, "B", "", hole=True)
    out: List[Tuple[str, object]] = []
    # fibbia: dalla cerniera esterna lungo la tangente, verso fuori
    q0, q1 = pts[n], pts[n - 1]
    d = (q0 - q1) / np.linalg.norm(q0 - q1)
    # la faccia verso fuori della fibbia: +y locale se la normale sinistra guarda lontano dal centro
    left = np.array([-d[1], d[0]])
    side = 1 if float(np.dot(left, q0)) > 0 else -1
    # nel sistema locale la fibbia va da x=0 (punta libera) a x=BUCKLE_LEN (cerniera A)
    bk = kit.plate(BUCKLE_LEN, "", "A", peg=0)
    bk = bk + kit._peg(PEG_FROM_END, -side)
    far = q0 + d * BUCKLE_LEN
    out.append(("Fibbia", _place(bk, far, q0)))
    for i in range(1, n + 1):
        a, b = pts[n - i + 1], pts[n - i]
        if i == n:
            out.append((f"Maglia {i} (punta)", _place(tip, a, b)))
        elif i > n - TAIL_HOLES:
            out.append((f"Maglia {i} (con foro)", _place(holed, a, b)))
        else:
            out.append((f"Maglia {i}", _place(plain, a, b)))
    return out, n, BUCKLE_LEN + n * PITCH


def straight_test(p: dict) -> List[Tuple[str, object]]:
    """Prova: tre maglie dritte con due cerniere (pochi minuti di stampa)."""
    H = float(p["width"])
    kit = Kit(H, roll_k(p["material"], float(p.get("gap") or 0)))
    first = kit.plate(PITCH, "", "A")
    mid = kit.plate(PITCH, "B", "A")
    last = kit.plate(PITCH, "B", "", hole=True)
    return [("Prova 1", first), ("Prova 2", mid.translate((PITCH, 0, 0))),
            ("Prova 3", last.translate((2 * PITCH, 0, 0)))]


def fit(items: List[Tuple[str, object]], side: float):
    """Gira tutta la spirale finché sta nel piatto; None se non ci sta."""
    mf = _mf()
    allm = mf.Manifold.batch_boolean([m for _n, m in items], mf.OpType.Add) if len(items) > 1 else items[0][1]
    hull = allm.hull()
    for ang in range(0, 180, 3):
        b = hull.rotate((0, 0, ang)).bounding_box()
        if b[3] - b[0] <= side and b[4] - b[1] <= side:
            cx, cy = (b[0] + b[3]) / 2, (b[1] + b[4]) / 2
            return [(nm, m.rotate((0, 0, ang)).translate((-cx, -cy, -b[2]))) for nm, m in items]
    return None
