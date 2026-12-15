"""Ciabatte, infradito e sandali (2026-12-15): sagoma del piede, attacchi
delle fasce dentro la suola, fori delle fasce sui pioli, ogni piatto sta
sulla stampante, le due metà si incastrano."""

import itertools

import numpy as np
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


# ---------------------------------------------------------------- scarpa chiusa (2026-12-15)

CLOSED = {"style": "chiusa", "size": 42, "fit": "normale", "tread": "rombi", "bed": "35", "plate": 1}


@pytest.mark.parametrize("size", [30, 42, 47])
def test_chiusa_tomaia_sulla_suola_senza_sbalzi(size):
    from app.services.fdm.parametric3d import _mf
    mf = _mf()
    sole, poly = Z.sole_solid(size, False, False, "chiusa", "rombi")
    up = Z.upper_solid(poly, size)
    assert (sole ^ up).volume() < 1e-3
    assert up.bounding_box()[2] == pytest.approx(Z.SOLE_T, abs=0.01)
    assert (up + sole).genus() <= 1                       # un pezzo solo, un'apertura
    # ogni strato non sporge oltre il precedente più di 55° (stampabile senza supporti)
    z, step = Z.SOLE_T + 0.5, 1.0
    top = up.bounding_box()[5]
    while z + step < top:
        lo, hi = up.slice(z), up.slice(z + step)
        over = hi - lo.offset(Z.ROOF_K * step + 0.15, mf.JoinType.Round)
        assert over.area() < 0.5, (size, z, over.area())
        z += step


def test_chiusa_dentro_c_e_posto_per_il_piede():
    from app.services.fdm.parametric3d import _mf
    mf = _mf()
    sole, poly = Z.sole_solid(42, False, False, "chiusa", "rombi")
    up = Z.upper_solid(poly, 42)
    FL = Z.foot_length(42)
    inner = up.slice(Z.SOLE_T + 1.0)
    b = mf.CrossSection([poly]).bounds()
    hole = [pg for pg in inner.to_polygons()]
    ys = [p[1] for pg in hole for p in pg]
    assert max(ys) - min(ys) >= FL               # lunga almeno quanto il piede (contorno esterno)
    # sopra le dita (a 3/4 della lunghezza, al centro) c'è almeno 3 cm d'aria
    y = b[1] + 0.85 * (b[3] - b[1])
    x = (b[0] + b[2]) / 2
    probe = mf.Manifold.cylinder(30.0, 2.0, 2.0, 12).translate((x, y, Z.SOLE_T + 0.5))
    assert (probe ^ up).volume() == 0


@pytest.mark.parametrize("bed", ["18", "25", "35"])
def test_chiusa_sta_sul_piatto(bed):
    m = S.build("scarpa", dict(CLOSED, bed=bed), None, True, False)
    assert m.width <= Z.BEDS[bed] - 9 and m.depth <= Z.BEDS[bed] - 9
    assert {pt.color for pt in m.parts} == {0, 1}
    assert m.sizes["piatti"] in (2.0, 4.0)


# ---------------------------------------------------------------- sneaker (2026-12-15)

@pytest.mark.parametrize("size,laces,mesh", [(32, True, True), (42, True, False), (42, False, True), (47, False, False)])
def test_sneaker_stampabile_senza_supporti(size, laces, mesh):
    mf = _mf()
    sole, poly = Z.sole_solid(size, False, False, "chiusa", "rombi")
    up = Z.sneaker_upper(poly, size, laces, mesh)
    assert (sole ^ up).volume() < 1e-3
    if laces:
        assert up.genus() >= 2 * Z.EYELETS                 # gli occhielli passano
    if mesh:
        assert up.genus() > 200                           # la rete di rombi
    z, step = Z.SOLE_T + 0.5, 1.0
    top = up.bounding_box()[5]
    worst = 0.0
    while z + step < top:
        lo, hi = up.slice(z), up.slice(z + step)
        over = hi - lo.offset(Z.ROOF_K * step + 2 * Z.SNK_CELL, mf.JoinType.Round)
        worst = max(worst, over.area())
        z += step
    assert worst < 3.0, worst


@pytest.mark.parametrize("laces", [True, False])
def test_sneaker_segue_il_piede(laces):
    """Dentro c'è posto per la forma del piede (che sta sempre sotto il soffitto)
    e la tomaia non è una scatola: a metà piede i fianchi rientrano."""
    mf = _mf()
    sole, poly = Z.sole_solid(42, False, False, "chiusa", "rombi")
    up = Z.sneaker_upper(poly, 42, laces, False)
    F = Z.sneaker_fields(poly, 42)
    SL = F["SL"]
    for t, H_min in ((0.5, 50.0), (0.75, 32.0), (0.9, 22.0)):
        y = F["ymin"] + t * SL
        r = int(round((F["Y"][0] - y) / Z.SNK_CELL))
        cols = np.nonzero(F["omega"][r])[0]
        cx = F["X"][cols].mean()
        probe = mf.Manifold.cylinder(H_min, 1.5, 1.5, 12).translate((cx, y, Z.SOLE_T + 0.5))
        assert (probe ^ up).volume() == 0, t
    # in alto (a 30 mm) la tomaia a metà piede è più stretta che in basso
    y = F["ymin"] + 0.6 * SL
    lo = up.slice(Z.SOLE_T + 3.0).project() if False else up.slice(Z.SOLE_T + 3.0)
    hi = up.slice(Z.SOLE_T + 30.0)
    def width(cs):
        xs = [p[0] for pg in cs.to_polygons() for p in pg if abs(p[1] - y) < 3]
        return max(xs) - min(xs)
    assert width(hi) < width(lo) - 8


def test_sneaker_piatti_e_linguette():
    m = S.build("scarpa", dict(CLOSED, style="sneaker", bed="25", plate=0), None, True, False)
    assert m.sizes["piatti"] == 3
    assert any("Lacci" in n for n in m.notes)
    m3 = S.build("scarpa", dict(CLOSED, style="sneaker", bed="25", plate=3), None, True, False)
    assert {pt.name for pt in m3.parts} == {"Linguetta destra", "Linguetta sinistra"}
    assert m3.height == pytest.approx(1.6)
    m = S.build("scarpa", dict(CLOSED, style="calzino", bed="25", plate=0), None, True, False)
    assert m.sizes["piatti"] == 2
    assert not any("Linguetta" in pt.name for pt in m.parts)
