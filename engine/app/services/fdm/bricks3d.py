"""Mattoncini a incastro da stampare (2026-12-04), fra le «Idee da stampare».

Passo 8 mm, altezza 9,6 mm (piastrina 3,2), bottoncini da 4,8 mm: le misure
dei mattoncini da costruzione più diffusi, il cui brevetto è scaduto. Giochi
come in LEGO.scad di Christopher Finke (MIT, consultato, nessun codice
copiato): 0,1 mm fra mattoncini, 0,03 mm fra bottoncino e parete o tubo;
le pareti sono piene da 1,47 mm (là 1,2 mm + nervature da 0,27). Nessun marchio né scritta sui
bottoncini. Il gioco si regola dal campo «Incastro»: ogni stampante esce un
po' diversa. Geometria con manifold3d (Apache-2.0). Codice originale.
"""

from __future__ import annotations

from typing import Dict, List

import numpy as np

from . import signs3d as S
from .ideas3d import _model
from .parametric3d import _from_mf, _mf, _view
from .signs3d import Model, Part, _choice, _Ctx, _f

PITCH = 8.0          # passo fra i bottoncini
GAP = 0.1            # gioco per lato fra due mattoncini affiancati
STUD_PLAY = 0.03     # gioco fra bottoncino e parete o tubo
WALL = 1.47          # pareti laterali piene: il bottoncino resta a STUD_PLAY
TOP = 1.0            # spessore del tetto
STUD_D = 4.8
STUD_H = 1.8
TUBE_OD = 2 * (PITCH / 2 ** 0.5 - STUD_D / 2 - STUD_PLAY)   # 6,45: i 4 bottoncini attorno
TUBE_ID = 4.8
PIN_D = 3.14         # perno sotto i mattoncini larghi 1
HEIGHTS = {"mattoncino": 9.6, "piastrina": 3.2, "liscia": 3.2}
# correzione del diametro dei bottoncini (mm): più grande = incastro più duro
FIT = {"stretto": 0.1, "normale": 0.0, "morbido": -0.1, "molto_morbido": -0.2}


def stud_centers(nx: int, ny: int) -> List[tuple]:
    """Centri dei bottoncini, con l'origine nello spigolo del mattoncino."""
    return [(i * PITCH + PITCH / 2 - GAP, j * PITCH + PITCH / 2 - GAP)
            for i in range(nx) for j in range(ny)]


def brick_solid(nx: int, ny: int, kind: str, fit: str, seg: int = 48):
    """Il mattoncino come solido manifold3d, spigolo in (0, 0, 0)."""
    mf = _mf()
    H = HEIGHTS[kind]
    d = FIT[fit]
    W, L = nx * PITCH - 2 * GAP, ny * PITCH - 2 * GAP
    body = mf.Manifold.cube((W, L, H))
    cav_h = H - TOP
    body = body - mf.Manifold.cube((W - 2 * WALL, L - 2 * WALL, cav_h + 1)).translate((WALL, WALL, -1))
    under = []
    if nx >= 2 and ny >= 2:
        for i in range(nx - 1):
            for j in range(ny - 1):
                cx, cy = (i + 1) * PITCH - GAP, (j + 1) * PITCH - GAP
                tube = (mf.Manifold.cylinder(cav_h, TUBE_OD / 2, TUBE_OD / 2, seg)
                        - mf.Manifold.cylinder(cav_h + 2, TUBE_ID / 2, TUBE_ID / 2, seg).translate((0, 0, -1)))
                under.append(tube.translate((cx, cy, 0)))
    elif max(nx, ny) >= 2:
        # largo 1: perni pieni fra un bottoncino e l'altro, lungo il lato lungo
        for k in range(max(nx, ny) - 1):
            c = (k + 1) * PITCH - GAP
            cx, cy = (W / 2, c) if nx == 1 else (c, L / 2)
            under.append(mf.Manifold.cylinder(cav_h, PIN_D / 2, PIN_D / 2, seg).translate((cx, cy, 0)))
    if under:
        body = body + mf.Manifold.batch_boolean(under, mf.OpType.Add)
    if kind != "liscia":
        r = (STUD_D + d) / 2
        studs = [mf.Manifold.cylinder(STUD_H, r, r, seg).translate((x, y, H))
                 for x, y in stud_centers(nx, ny)]
        body = body + mf.Manifold.batch_boolean(studs, mf.OpType.Add)
    return body


def build_mattoncino(p: dict, colors: List[str], preview: bool) -> Model:
    ctx = _Ctx(0)
    nx, ny = int(p["studs_x"]), int(p["studs_y"])
    kind, fit = p["kind"], p["fit"]
    solid = brick_solid(nx, ny, kind, fit, 24 if preview else 48)
    W, L = nx * PITCH - 2 * GAP, ny * PITCH - 2 * GAP
    v, f = _from_mf(solid)
    v = v - np.array([W / 2, L / 2, 0.0])
    parts = [Part("Mattoncino", 0, (v, f))]
    ctx.notes.append("Si stampa così com'è, con la parte aperta sul piatto: niente supporti. "
                     "Strati da 0,12-0,16 mm per bottoncini più precisi.")
    ctx.notes.append("Prima stampane due piccoli (2x2) e prova l'incastro: se è troppo duro scegli "
                     "«Morbido», se si staccano da soli «Stretto».")
    if kind == "liscia":
        ctx.notes.append("Piastra liscia: niente bottoncini sopra, si incastra solo sopra gli altri.")
    view = _view([(0, parts[0].mesh)], max(W, L) * 1.3 + 10)
    model = _model(parts, colors, ["Mattoncino"], ctx.notes, view)
    # il tetto e' un ponte corto fra pareti e tubi: con i supporti si
    # riempirebbero i tubi, impossibili da pulire
    model.bridges_only = True
    return model


NEW_KINDS: Dict[str, dict] = {
    "mattoncino": {
        "label": "Mattoncini a incastro", "group": "Giochi",
        "desc": "Mattoncini da costruzione delle misure più diffuse (passo 8 mm): si incastrano con "
                "quelli che hai già. Mattoncino, piastrina o piastra liscia, con l'incastro regolabile.",
        "colors": [("Mattoncino", "#d62828")],
        "fields": [
            _f("studs_x", "Bottoncini in larghezza", "number", 2, min=1, max=8, step=1),
            _f("studs_y", "Bottoncini in lunghezza", "number", 4, min=1, max=16, step=1),
            _choice("kind", "Tipo", "mattoncino", [("mattoncino", "Mattoncino (alto 9,6 mm)"),
                                                   ("piastrina", "Piastrina (alta 3,2 mm)"),
                                                   ("liscia", "Piastra liscia (senza bottoncini)")]),
            _choice("fit", "Incastro", "normale", [("stretto", "Stretto"), ("normale", "Normale"),
                                                   ("morbido", "Morbido"),
                                                   ("molto_morbido", "Molto morbido")]),
        ],
    },
}

S.KINDS.update(NEW_KINDS)
S.BUILDERS.update({"mattoncino": build_mattoncino})
