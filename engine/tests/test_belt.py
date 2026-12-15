"""Cintura a maglie (2026-12-15): le maglie si piegano verso il corpo senza
urti, il piolo entra nei fori, ogni piatto sta sulla stampante."""

import pytest

from app.services.fdm import belt3d as C
from app.services.fdm import signs3d as S
from app.services.fdm.bag3d import Panel, panel_solid, segments
from app.services.fdm.parametric3d import _mf

BASE = {"what": "cintura", "material": "petg", "waist": 90, "width": "35", "colors": "uno", "bed": "25",
        "plate": 0, "hole": 0}


@pytest.mark.parametrize("mat", list(C.MATERIALS))
def test_due_maglie_si_piegano_solo_verso_il_corpo(mat):
    mf = _mf()
    k = C.MATERIALS[mat]
    R, L, w = k["R"], C.LINK_LEN, 35.0
    a, b = Panel("a", L, w), Panel("b", L, w)
    a.edges["right"] = segments(w, False)
    b.edges["left"] = segments(w, True)
    A = panel_solid(a, k)
    B = panel_solid(b, k).translate((L, 0, 0))
    pin = mf.Manifold.cylinder(80, 0.85, 0.85, 24).rotate((-90, 0, 0)).translate((L, -20, R))
    assert (A ^ pin).volume() == 0 and (B ^ pin).volume() == 0
    for th in range(0, 121, 20):
        Br = B.translate((-L, 0, -R)).rotate((0, -th, 0)).translate((L, 0, R))
        assert (A ^ Br).volume() < 1e-3, (mat, th)
    Br = B.translate((-L, 0, -R)).rotate((0, 20, 0)).translate((L, 0, R))
    assert (A ^ Br).volume() > 1


def test_il_piolo_entra_nei_fori():
    assert C.HOLE_D - C.PEG_D >= 0.6
    items, n, length = C.pieces(BASE)
    buckle = items[0][2].bounding_box()
    k = C.MATERIALS["petg"]
    assert buckle[5] >= 2 * k["t"] + 1.4               # piolo più alto di fibbia + coda
    holed = [nm for nm, _c, _m in items if "foro" in nm or "punta" in nm]
    assert len(holed) == C.TAIL_HOLES
    assert length >= 90 * 10 + 100


@pytest.mark.parametrize("bed", list(C.BEDS))
def test_ogni_piatto_sta_sulla_stampante_e_alla_pari(bed):
    items, _n, _l = C.pieces(dict(BASE, bed=bed))
    plates = C.pack(items, C.BEDS[bed] - 10)
    sizes = [len(p) for p in plates]
    assert sum(sizes) == len(items) and max(sizes) - min(sizes) <= max(2, max(sizes) // 3)
    for pl in plates:
        m = S.build("cintura", dict(BASE, bed=bed, plate=plates.index(pl) + 1), None, True, False)
        assert m.width <= C.BEDS[bed] - 9 and m.depth <= C.BEDS[bed] - 9


def test_due_colori_e_prova():
    m = S.build("cintura", dict(BASE, colors="due", plate=1), None, True, False)
    assert {pt.color for pt in m.parts} == {0, 1}
    m = S.build("cintura", dict(BASE, what="prova"), None, True, False)
    assert len(m.parts) == 2
    with pytest.raises(ValueError, match="piatti"):
        S.build("cintura", dict(BASE, plate=40), None, True, False)
