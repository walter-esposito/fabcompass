"""Tenda antimosche a piastrine (2026-12-15, rifatta il 2026-12-17): ogni
piastrina è una striscia sola che si piega in due attorno alla traversina di
quella sopra e si chiude con due perni a scatto."""

import pytest

from app.services.fdm import signs3d as S
from app.services.fdm import belt3d as C
from app.services.fdm import tenda3d as T
from app.services.fdm.parametric3d import _mf

BASE = {"what": "piatto", "material": "petg", "door_w": 90, "door_h": 220, "decor": "rombi",
        "colors": "uno", "hanger": "vite", "bed": "25"}


def _halves(m):
    mf = _mf()
    big = mf.Manifold.cube((100, 100, 20)).translate((-50, 0, -5))
    a = m ^ big.translate((0, T.HL / 2 + 0.5, 0))
    b = m ^ big.translate((0, -100 - T.HL / 2 - 0.5, 0))
    return a, b


@pytest.mark.parametrize("mat", list(T.MATERIALS))
@pytest.mark.parametrize("style", ["rombi", "righe", "pieno"])
def test_piegata_i_perni_entrano_e_scattano(mat, style):
    k = T.MATERIALS[mat]
    m = T.strip(style, k)
    assert len(m.decompose()) == 1                       # una striscia sola
    a, b = _halves(m)
    folded = a.mirror((0, 1, 0)).mirror((0, 0, 1)).translate((0, 0, 2 * k["T"]))
    assert (folded ^ b).volume() == 0                    # piegata: nulla si tocca
    assert (folded.translate((0, 0, 0.3)) ^ b).volume() > 0.1   # tirata: la testa del perno fa presa


def test_fessure_allineate_e_cerniera_ci_passa():
    a, b = T.strip_cs("rombi")
    assert (b ^ T.slot_cs().mirror((0, 1))).area() == 0      # piegata, la fessura passa da parte a parte
    assert T.HWID < T.SLOT_W - 2
    # la cerniera abbraccia la traversina doppia (due strati) della piastrina sopra
    for k in T.MATERIALS.values():
        assert T.HL / 3.1416 * 2 - k["H"] > 2 * k["T"] + 1


def test_conti_della_porta():
    pl = T.plan(BASE)
    assert pl["strands"] == 33 and pl["per"] * T.PITCH + T.HANGER_LEN >= 2200
    assert pl["beds"] * pl["per_bed"] >= pl["total"]


@pytest.mark.parametrize("bed", list(C.BEDS))
@pytest.mark.parametrize("what", ["piatto", "attacchi", "prova"])
def test_sta_sul_piatto(bed, what):
    m = S.build("tenda", dict(BASE, bed=bed, what=what, hanger="bastone"), None, True, False)
    assert m.width <= C.BEDS[bed] - 9 and m.depth <= C.BEDS[bed] - 9
    assert m.height < 4.5
    assert m.process_set["enable_support"] == "0"


def test_due_colori():
    for col in ("file", "alterne"):
        m = S.build("tenda", dict(BASE, colors=col), None, True, False)
        assert {pt.color for pt in m.parts} == {0, 1}
