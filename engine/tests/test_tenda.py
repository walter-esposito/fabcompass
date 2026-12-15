"""Tenda antimosche a piastrine (2026-12-15): le piastrine escono già unite
ma staccate, la fila appesa non si sfila, ogni piatto sta sulla stampante."""

import pytest

from app.services.fdm import signs3d as S
from app.services.fdm import belt3d as C
from app.services.fdm import tenda3d as T

BASE = {"what": "piatto", "material": "petg", "door_w": 90, "door_h": 220, "decor": "rombi",
        "colors": "uno", "hanger": "vite", "bed": "25", "gap": 0}


@pytest.mark.parametrize("mat", list(T.MATERIALS))
@pytest.mark.parametrize("hanger", ["vite", "bastone"])
def test_fila_unita_staccata_e_non_si_sfila(mat, hanger):
    k = T.MATERIALS[mat]
    it = T.chain([("A", T.hanger_cs(hanger, k["c"]), T.HANGER_LEN)] +
                 [(f"P{i}", T.plate_cs("rombi", k["c"]), T.LB) for i in range(3)], k["T"])
    for (_a, a), (_b, b) in zip(it, it[1:]):
        assert (a ^ b).volume() == 0
        assert a.min_gap(b, 2) >= k["c"] - 0.01
        assert (a ^ b.translate((0, -1, 0))).volume() > 0.1     # appesa: la testa regge
        assert (a ^ b.translate((1, 0, 0))).volume() > 0.1
        assert (a ^ b.translate((-1, 0, 0))).volume() > 0.1
    # di taglio (girata di 90°) la testa passa dal foro: è spessa T, il foro è alto HH + 2c
    assert k["T"] < T.HH + 2 * k["c"] - 1


def test_spalle_e_trafori_non_toccano_il_foro():
    for style in ("rombi", "righe", "pieno"):
        cs = T.plate_cs(style, 0.5)
        assert len(cs.decompose()) == 1                 # un pezzo solo
        assert cs.area() > 500


def test_conti_della_porta():
    pl = T.plan(BASE)
    assert pl["strands"] == 36 and pl["per"] * T.PITCH + T.HANGER_LEN >= 2200 - T.PITCH
    assert pl["beds"] * pl["per_bed"] >= pl["total"]


@pytest.mark.parametrize("bed", list(C.BEDS))
@pytest.mark.parametrize("what", ["piatto", "attacchi", "prova"])
def test_sta_sul_piatto(bed, what):
    m = S.build("tenda", dict(BASE, bed=bed, what=what, hanger="bastone"), None, True, False)
    assert m.width <= C.BEDS[bed] - 9 and m.depth <= C.BEDS[bed] - 9
    assert m.height == pytest.approx(T.MATERIALS["petg"]["T"])
    assert m.process_set["enable_support"] == "0"


def test_due_colori():
    for col in ("file", "alterne"):
        m = S.build("tenda", dict(BASE, colors=col), None, True, False)
        assert {pt.color for pt in m.parts} == {0, 1}
