"""Ciabatte, infradito e sandali (2026-12-15): sagoma del piede, attacchi
delle fasce dentro la suola, fori delle fasce sui pioli, ogni piatto sta
sulla stampante, le due metà si incastrano."""

import itertools

import pytest

from app.services.fdm import shoe3d as Z
from app.services.fdm import signs3d as S
from app.services.fdm.garment3d import inside
from app.services.fdm.parametric3d import _mf

BASE = {"style": "ciabatta", "size": 40, "fit": "normale", "tread": "rombi", "bed": "25", "plate": 0}


def test_taglia_e_sagoma():
    assert Z.foot_length(42) == pytest.approx(265, abs=0.5)
    r = Z.outline(42, False)
    lft = Z.outline(42, False, left=True)
    ys = [p[1] for p in r]
    assert max(ys) == pytest.approx(277, abs=3) and min(ys) == pytest.approx(0, abs=3)
    # il sinistro è lo specchio del destro
    assert sorted(round(-x, 3) for x, _ in r) == sorted(round(x, 3) for x, _ in lft)
    x0, x1 = Z.edge_x(r, 0.72 * 277)
    assert 95 < x1 - x0 < 125


def _rect_inside(poly, x0, y0, x1, y1, m=1.5):
    return all(inside(poly, x, y) for x in (x0 - m, x1 + m) for y in (y0 - m, y1 + m))


@pytest.mark.parametrize("style", ["ciabatta", "infradito", "sandalo"])
@pytest.mark.parametrize("size,left", [(30, False), (40, True), (47, False)])
def test_attacchi_dentro_la_suola(style, size, left):
    poly = Z.outline(size, False, left)
    ans, straps = Z.anchors(style, poly, size, left)
    boxes = []
    for an in ans:
        slot_recess, pillars = Z._anchor_cuts(an)
        b = slot_recess.bounding_box()
        assert _rect_inside(poly, b[0], b[1], b[3], b[4]), (style, size, an.x, an.y)
        boxes.append(b)
        # i pioli stanno nell'incavo
        for p in pillars:
            pb = p.bounding_box()
            assert b[0] <= pb[0] and pb[3] <= b[3] and b[1] <= pb[1] and pb[4] <= b[4]
    for a, b in itertools.combinations(boxes, 2):
        assert a[3] < b[0] or b[3] < a[0] or a[4] < b[1] or b[4] < a[1]
    for st in straps:
        assert (st.get("arms") or [Z.strap_length(st)])[0] > 0


def test_fori_delle_fasce_sui_pioli():
    holes = Z._end_holes()
    assert sorted(Z.RECESS - h for h in holes) == sorted(Z.PEGS)
    assert Z.STRAP_HOLE - Z.PEG_D >= 0.4
    sole, _poly = Z.sole_solid(40, False, False, "ciabatta", "rombi")
    an = Z.anchors("ciabatta", Z.outline(40, False), 40, False)[0][0]
    _c, pillars = Z._anchor_cuts(an)
    for p in pillars:
        assert (sole ^ p).volume() == pytest.approx(p.volume(), rel=0.05)


@pytest.mark.parametrize("bed", ["18", "25", "35"])
@pytest.mark.parametrize("style,size", [("ciabatta", 36), ("sandalo", 46), ("infradito", 42)])
def test_ogni_piatto_sta_sulla_stampante(bed, style, size):
    p = dict(BASE, style=style, size=size, bed=bed)
    items, _ = Z.build_parts(p)
    plates = Z.plates_of(items, Z.BEDS[bed] - 10)
    side = Z.BEDS[bed] - 10 + 0.5
    for pl in plates:
        for _n, _c, m in pl:
            b = m.bounding_box()
            assert b[3] - b[0] <= side and b[4] - b[1] <= side
    m = S.build("scarpa", dict(p, plate=1), None, True, False)
    assert m.width <= side and m.depth <= side
    names = [n for pl in plates for n, _c, _m in pl]
    assert sum(n.startswith("Suola") for n in names) in (2, 4)


def test_meta_che_si_incastrano():
    sole, poly = Z.sole_solid(46, False, False, "sandalo", "liscio")
    back, front = Z.split_halves(sole, poly)
    assert (back ^ front).volume() == 0
    assert back.volume() + front.volume() == pytest.approx(sole.volume(), rel=0.02)
    m = S.build("scarpa", dict(BASE, style="sandalo", size=46, bed="18"), None, True, False)
    assert any("code di rondine" in n for n in m.notes)


def test_impostazioni_e_errori():
    m = S.build("scarpa", dict(BASE, plate=1), None, True, False)
    assert m.process_set["sparse_infill_pattern"] == "gyroid" and m.height == pytest.approx(Z.SOLE_T)
    assert "25,2 cm" in m.notes[0]
    with pytest.raises(ValueError, match="piatti"):
        S.build("scarpa", dict(BASE, plate=19), None, True, False)
