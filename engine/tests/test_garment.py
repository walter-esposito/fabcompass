"""Pannelli per vestiti (2026-12-15): maglie dentro la sagoma, ogni piatto
entra sulla stampante scelta, teli uguali stampati più volte."""

import pytest

from app.services.fdm import fabric3d as F
from app.services.fdm import garment3d as G
from app.services.fdm import signs3d as S

SKIRT = {"what": "pannelli", "garment": "gonna", "material": "tpu", "waist": 72, "length": 45,
         "flare": "svasata", "bed": "25", "plate": 0, "mesh": "media", "gap": 0}


def test_dentro_il_poligono():
    sq = [(0, 0), (10, 0), (10, 10), (0, 10)]
    assert G.inside(sq, 5, 5) and not G.inside(sq, 11, 5) and not G.inside(sq, -1, -1)


@pytest.mark.parametrize("garment,bed", [("gonna", "18"), ("gonna", "25"), ("top", "22"), ("top", "35"),
                                         ("pannello", "18")])
def test_ogni_piatto_sta_sulla_stampante(garment, bed):
    p = dict(SKIRT, garment=garment, bed=bed, bust=90, pw=40, ph=30)
    k, plates, _what = G.plan(p)
    ext = k["d"] + k["p"] / 2
    for t in plates:
        xs = [c[0] for c in t["centers"]]
        ys = [c[1] for c in t["centers"]]
        assert max(xs) - min(xs) + 2 * ext <= G.BEDS[bed] - G.EDGE + 1e-6
        assert max(ys) - min(ys) + 2 * ext <= G.BEDS[bed] - G.EDGE + 1e-6
        # ogni maglia sta tutta dentro la sagoma
        for x, y, _f in t["centers"][::7]:
            for a in (-ext, ext):
                for b in (-ext, ext):
                    assert G.inside(t["poly"], x + a, y + b)
    for sel in (1, len(plates)):
        m = S.build("vestito", dict(p, plate=sel), None, True, False)
        assert m.width <= G.BEDS[bed] - G.EDGE + 1 and m.depth <= G.BEDS[bed] - G.EDGE + 1


def test_maglie_divise_senza_perderne():
    p = dict(SKIRT, garment="pannello", pw=50, ph=40, bed="18")
    k, plates, _ = G.plan(p)
    poly = plates[0]["poly"]
    tot = sum(len(t["centers"]) for t in plates)
    assert tot == len(G.link_centers(poly, k)) and len(plates) >= 4


def test_gonna_teli_uguali_e_note():
    k, plates, what = G.plan(SKIRT)
    assert plates[0]["count"] >= 4 and plates[0]["count"] % 2 == 0
    assert "teli" in what
    m = S.build("vestito", SKIRT, None, True, False)
    assert "volte" in m.notes[1] and m.sizes["anellini"] > 50
    assert any("nastro" in n for n in m.notes)
    with pytest.raises(ValueError, match="piatti"):
        S.build("vestito", dict(SKIRT, plate=99), None, True, False)


def test_top_con_scollo_e_incavi():
    k, plates, _ = G.plan(dict(SKIRT, garment="top", bust=88, length=45, bed="35"))
    front = [t for t in plates if t["piece"] == "Davanti"]
    poly = front[0]["poly"]
    W = 88 * 10 / 2 * 1.06
    assert not G.inside(poly, 0, 450 - 20)            # scollo
    assert not G.inside(poly, W / 2 - 5, 450 - 5)     # incavo del braccio
    assert G.inside(poly, W / 2 - 5, 100)             # fianco


def test_anellini():
    m = S.build("vestito", {"what": "anellini", "rings": 30}, None, True, False)
    assert m.sizes["anellini"] == 30 and m.height == pytest.approx(G.RING["t"])
    assert (m.view >= 0).sum() > 0


def test_troppo_grande_per_il_piatto_dice_quale_numero():
    from fastapi.testclient import TestClient

    from app import main
    r = TestClient(main.app).post("/api/fdm/retro/job", json={
        "kind": "vestito", "machine_id": "bambu_lab_a1_mini", "params": dict(SKIRT, bed="25")})
    assert r.status_code == 422 and "Piatto da stampare" in r.json()["detail"]


def test_stesso_reticolo_del_tessuto():
    k = F.dims("tpu", "media", F.MATERIALS["tpu"]["gap"])
    cs = G.link_centers([(-30, -30), (30, -30), (30, 30), (-30, 30)], k)
    ref = F.centers("rettangolo", 60, 60, k)
    assert sorted((round(x, 3), round(y, 3)) for x, y, _ in cs) == \
        sorted((round(x, 3), round(y, 3)) for x, y, _ in ref)
