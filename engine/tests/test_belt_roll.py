"""Cintura arrotolata stampata in un pezzo (2026-12-15): le maglie escono
staccate fra loro ma incastrate, le cerniere girano, la spirale sta sul piatto."""

import numpy as np
import pytest

from app.services.fdm import signs3d as S
from app.services.fdm import belt3d as C
from app.services.fdm import beltroll3d as RB

BASE = {"tipo": "arrotolata", "what": "cintura", "material": "petg", "waist": 90, "width": "35",
        "colors": "uno", "bed": "25", "plate": 0, "hole": 0, "gap": 0}


@pytest.mark.parametrize("mat", list(RB.MATERIALS))
@pytest.mark.parametrize("w", ["30", "40"])
def test_cerniera_staccata_incastrata_e_gira(mat, w):
    a, b = [m for _n, m in RB.straight_test({"width": w, "material": mat})][:2]
    k = RB.roll_k(mat)
    assert (a ^ b).volume() == 0
    assert a.min_gap(b, 3) >= min(k["c"], k["g"] / 2 ** 0.5) - 0.01
    for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
        assert (a ^ b.translate(d)).volume() > 0.01, d          # incastrate: non si sfilano
    for ang in (-90, -45, 45, 90):
        br = b.translate((-RB.PITCH, 0, 0)).rotate((0, 0, ang)).translate((RB.PITCH, 0, 0))
        assert (a ^ br).volume() < 1e-4, ang


def test_niente_sbalzi_piatti_fra_le_parti():
    """Fra un disco e un anello le facce sono a 45°: una fetta appena sopra un
    disco della parte A non deve trovare l'anello B a sbalzo piatto."""
    H = 35.0
    k = RB.roll_k("petg")
    A, B = RB._profiles(H, k)
    for poly in B.to_polygons():
        p = np.asarray(poly)
        for i in range(len(p)):
            (x0, z0), (x1, z1) = p[i], p[(i + 1) % len(p)]
            if abs(z1 - z0) < 1e-6 and min(x0, x1) < k["R"] - 1e-6 and 0 < z0 < H:
                # unico tratto piatto ammesso: la striscia verso la lastra (r ≥ R)
                pytest.fail(f"tratto piatto in B a z={z0}")


def test_spirale_nessun_urto_e_maglie_vicine_staccate():
    items, n, length = RB.chain(BASE)
    assert length >= 90 * 10 + 100 and len(items) == n + 1
    ms = [m for _n, m in items]
    for i in range(len(ms) - 1):
        assert (ms[i] ^ ms[i + 1]).volume() == 0
    bbs = [np.array(m.bounding_box()) for m in ms]
    for i in range(len(ms)):
        for j in range(i + 2, len(ms)):
            if (bbs[i][0] - 2 > bbs[j][3] or bbs[j][0] - 2 > bbs[i][3] or
                    bbs[i][1] - 2 > bbs[j][4] or bbs[j][1] - 2 > bbs[i][4]):
                continue
            assert ms[i].min_gap(ms[j], 3) >= 2.0, (i, j)
    holed = [nm for nm, _m in items if "foro" in nm or "punta" in nm]
    assert len(holed) == RB.TAIL_HOLES


def test_il_piolo_esce_verso_fuori_ed_entra_nel_foro():
    items, n, _l = RB.chain(BASE)
    k = RB.roll_k("petg")
    pts = RB.spiral_points(n, k)
    q0, q1 = pts[n], pts[n - 1]
    d = (q0 - q1) / np.linalg.norm(q0 - q1)
    nrm = np.array([-d[1], d[0]])
    if np.dot(nrm, q0) < 0:
        nrm = -nrm                                   # verso fuori dalla spirale
    v = items[0][1].to_mesh().vert_properties[:, :2]
    out = (v - q0) @ nrm
    peg_len = (k["R"] - k["t"] / 2) + k["t"] + 1.5
    assert out.max() == pytest.approx(k["t"] / 2 - 0.2 + peg_len, abs=0.05)
    assert -out.min() <= k["R"] + 0.01               # verso il centro solo il rullo della cerniera
    assert peg_len >= k["t"] + (k["R"] - k["t"] / 2) + 1   # passa la coda anche coi rulli in mezzo
    assert RB.HOLE_D - RB.PEG_D >= 0.6


@pytest.mark.parametrize("waist,bed", [(90, "18"), (120, "22"), (160, "25")])
def test_sta_sul_piatto(waist, bed):
    m = S.build("cintura", dict(BASE, waist=waist, bed=bed), None, True, False)
    assert m.width <= C.BEDS[bed] - 9 and m.depth <= C.BEDS[bed] - 9
    assert m.height == pytest.approx(35.0)
    assert m.process_set["enable_support"] == "0"
    assert m.sizes["piatti"] == 1


def test_troppo_grande_messaggio_chiaro():
    with pytest.raises(ValueError, match="piatto più grande"):
        S.build("cintura", dict(BASE, waist=160, bed="18"), None, True, False)


def test_prova_e_due_colori():
    m = S.build("cintura", dict(BASE, what="prova"), None, True, False)
    assert len(m.parts) == 3
    m = S.build("cintura", dict(BASE, colors="due"), None, True, False)
    assert {pt.color for pt in m.parts} == {0, 1}


def test_quella_con_i_perni_resta_di_serie():
    m = S.build("cintura", {k: v for k, v in BASE.items() if k not in ("tipo", "gap")} | {"plate": 1},
                None, True, False)
    assert m.sizes["piatti"] > 1
