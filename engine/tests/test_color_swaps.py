"""Più colori che testine (services/fdm/color_swaps.py)."""

import pytest

from app.services.fdm import color_swaps as CS


def test_bastano_le_testine():
    slot, swaps = CS.plan({0: (0, 80), 1: (0, 30), 2: (40, 80)}, 4)
    assert swaps == [] and sorted(slot.values()) == [0, 1, 2]


def test_scarpe_e_capelli_sulla_stessa_testina():
    # 0 pelle (tutta), 1 maglia, 2 pantaloni, 3 scarpe (in basso), 4 capelli (in alto)
    r = {0: (0, 80), 1: (25, 50), 2: (4, 30), 3: (0, 5), 4: (55, 82)}
    slot, swaps = CS.plan(r, 4)
    assert len(set(slot.values())) == 4
    assert len(swaps) == 1
    s = swaps[0]
    assert s["color_to"] == 4 and s["z"] == 55
    assert slot[4] == slot[s["color_from"]]
    assert r[s["color_from"]][1] + CS.GAP_MM <= 55


def test_troppi_colori_alla_stessa_altezza():
    with pytest.raises(ValueError):
        CS.plan({i: (0, 80) for i in range(5)}, 4)


def test_pausa_nel_gcode(tmp_path):
    g = tmp_path / "p.gcode"
    g.write_text("".join(f";Z:{z:.2f}\nG1 X1 E1\n" for z in (0.2, 0.4, 0.6, 0.8)), encoding="utf-8")
    n = CS.insert_pauses(str(g), [{"z": 0.45, "slot": 1}], "M600", ["Cambia filamento 2: rosso"])
    txt = g.read_text(encoding="utf-8")
    assert n == 1
    i = txt.index(";Z:0.60")
    assert txt.index("M600") > i and txt.index("M600") < txt.index(";Z:0.80")
    assert "M117 Cambia filamento 2: rosso" in txt


def test_lavoro_con_piu_colori_delle_testine(monkeypatch):
    from app import main as M
    from app.services.fdm import signs3d as S
    import numpy as np
    monkeypatch.setattr(M, "_mixing_info", lambda m: {"available": True, "tools": 2})

    def box(z0, z1):
        v = np.array([[0, 0, z0], [1, 0, z0], [0, 1, z0], [0, 0, z1]], np.float32)
        return (v, np.array([[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]], np.int32))
    m = S.Model([S.Part("a", 0, box(0, 80)), S.Part("b", 1, box(0, 10)), S.Part("c", 2, box(20, 80))],
                ["#ffffff", "#000000", "#ff0000"], ["1", "2", "3"], 1, 1, 80, [])
    body = M.RetroIn(kind="neon", params={}, multicolor=True)
    m2, swaps = M._retro_swaps(body, m, M.MACHINES["snapmaker_u1"])
    assert len(m2.colors) == 2 and {pt.color for pt in m2.parts} == {0, 1}
    assert len(swaps) == 1 and swaps[0]["z"] == 20 and "Cambia filamento 2" in swaps[0]["message"]
