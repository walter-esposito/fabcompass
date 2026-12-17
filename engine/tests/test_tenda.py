"""Tenda antimosche a piastrine (2026-12-15, rifatta il 2026-12-17 come le
vere): ogni piastrina è una striscia che si piega in due; una metà passa di
taglio dalla fessura a buco di serratura di quella sopra e la cerniera resta
nel foro tondo."""

import pytest

from app.services.fdm import signs3d as S
from app.services.fdm import belt3d as C
from app.services.fdm import tenda3d as T
from app.services.fdm.parametric3d import _mf

BASE = {"what": "piatto", "material": "petg", "door_w": 90, "door_h": 220, "decor": "rombi",
        "colors": "uno", "hanger": "vite", "bed": "25"}


@pytest.mark.parametrize("mat", list(T.MATERIALS))
@pytest.mark.parametrize("style", ["rombi", "righe", "pieno"])
def test_striscia_sola_e_fessure_che_combaciano(mat, style):
    k = T.MATERIALS[mat]
    m = T.strip(style, k)
    assert len(m.decompose()) == 1
    a, b = T.strip_cs(style, k["T"])
    assert len(a.decompose()) == 1
    assert (a.mirror((0, 1)) ^ b).area() == pytest.approx(b.area(), rel=1e-6)   # piegata combacia
    key = T.keyhole_cs(k["T"])
    assert (a ^ key).area() < 1e-6


@pytest.mark.parametrize("mat", list(T.MATERIALS))
def test_una_meta_passa_di_taglio(mat):
    k = T.MATERIALS[mat]
    a, _b = T.strip_cs("rombi", k["T"])
    x0, _y0, x1, _y1 = a.bounds()
    assert x1 - x0 <= T.opening() - 0.8          # larga meno della fessura lunga
    assert k["T"] <= T.slit_w(k["T"]) - 0.8      # spessa meno del taglio stretto


@pytest.mark.parametrize("mat", list(T.MATERIALS))
def test_la_cerniera_resta_nel_foro(mat):
    k = T.MATERIALS[mat]
    mf = _mf()
    a, _b = T.strip_cs("pieno", k["T"])
    sl = mf.CrossSection.square((T.HWID, k["H"]), True)        # la cerniera vista dentro la fessura
    lo = None
    for i in range(200):
        y = T.HOLE_S - T.HOLE_R + i * 0.05
        if (a ^ sl.translate((0, y))).area() < 1e-6:
            lo = y if lo is None else lo
            hi = y
    assert lo is not None                       # piatta ci sta nel foro
    assert hi - lo < 2 * T.HOLE_R - 4           # ma solo in basso nel foro: non risale nel taglio
    assert (a ^ sl.translate((0, lo - 0.3))).area() > 0
    assert T.HWID > T.slit_w(k["T"]) + 4
    # la piega abbraccia le due metà della piastrina sopra
    assert T.HL / 3.1416 * 2 - k["H"] > 2 * k["T"] + 1


@pytest.mark.parametrize("hanger", ["vite", "bastone"])
def test_attacco_con_la_stessa_fessura(hanger):
    cs = T.hanger_cs(hanger, 1.2)
    assert len(cs.decompose()) == 1
    key = T.keyhole_cs(1.2, 0.0).mirror((0, 1)).translate((0, -T.HANGER_LEN + T.HALF - T.HOLE_S))
    assert (cs ^ key).area() < 1e-6                      # la fessura c'è tutta
    x0, y0, x1, _y1 = key.bounds()
    assert y0 - (-T.HANGER_LEN) >= 3 and x1 - x0 < T.HANGER_W - 10   # con la traversina sotto e ai lati


def test_fianchi_dritti_e_file_accostate():
    a, _b = T.strip_cs("rombi", 1.2)
    mf = _mf()
    for s in (T.NECK + 0.1, 20.0, T.HOLE_S, T.HALF - 1.1):
        row = a ^ mf.CrossSection.square((40, 0.2), True).translate((0, s))
        x0, _y0, x1, _y1 = row.bounds()
        assert x1 - x0 == pytest.approx(T.WIDE, abs=0.05)
    assert T.STRAND - T.WIDE <= 1.0
    # il collo stretto della piastrina sotto resta dietro la punta di quella sopra
    assert T.HOLE_S + T.HOLE_R + (T.NECK - T.HL / 2) <= T.HALF


def test_conti_della_porta():
    pl = T.plan(BASE)
    assert pl["strands"] == 34 and pl["per"] * T.PITCH + T.HANGER_LEN >= 2200
    assert pl["beds"] * pl["per_bed"] >= pl["total"]


@pytest.mark.parametrize("bed", list(C.BEDS))
@pytest.mark.parametrize("what", ["piatto", "attacchi", "prova"])
def test_sta_sul_piatto(bed, what):
    m = S.build("tenda", dict(BASE, bed=bed, what=what, hanger="bastone"), None, True, False)
    assert m.width <= C.BEDS[bed] - 9 and m.depth <= C.BEDS[bed] - 9
    assert m.height <= 2 * T.MATERIALS["petg"]["T"] + 0.01
    assert m.process_set["enable_support"] == "0"


def test_due_colori():
    for col in ("file", "alterne"):
        m = S.build("tenda", dict(BASE, colors=col), None, True, False)
        assert {pt.color for pt in m.parts} == {0, 1}
