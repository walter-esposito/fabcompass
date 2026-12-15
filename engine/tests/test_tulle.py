"""Stampa sul tulle (2026-12-15): pezzetti staccati fra loro, pausa dopo i
primi due strati, pausa inserita nel G-code anche con i profili Bambu."""

import numpy as np
import pytest
from scipy import ndimage

from app.services.fdm import color_swaps
from app.services.fdm import signs3d as S
from app.services.fdm import tulle3d as T

BASE = {"what": "tulle", "pattern": "squame", "material": "pla", "shape": "rettangolo",
        "width": 100, "height": 80, "size": "medi", "gap": "medio", "thick": 0}


@pytest.mark.parametrize("pattern", list(T.PATTERNS) + ["esagoni"])
@pytest.mark.parametrize("gap", ["stretto", "largo"])
def test_pezzetti_staccati_e_dentro_l_area(pattern, gap):
    p = dict(BASE, pattern=pattern, gap=gap)
    cv, mask, cs = T.layout(p)
    _lab, n = ndimage.label(mask)
    assert n == len(cs) > 10, (pattern, gap, n, len(cs))
    m = S.build("tulle", p, None, True, False)
    assert m.width <= 100 + 0.5 and m.depth <= 80 + 0.5


def test_cerchio_e_prova():
    m = S.build("tulle", dict(BASE, shape="cerchio", pattern="stelle", width=120, height=120), None, True, False)
    assert m.width <= 120.5 and m.depth <= 120.5
    m = S.build("tulle", dict(BASE, what="prova", width=300), None, True, False)
    assert m.width <= T.TEST_SIDE and "Prova piccola" in m.notes[0]


def test_strati_e_pausa():
    for mat, top in (("pla", 0.8), ("tpu", 1.2)):
        m = S.build("tulle", dict(BASE, material=mat), None, True, False)
        z = {pt.name: (pt.mesh[0][:, 2].min(), pt.mesh[0][:, 2].max()) for pt in m.parts}
        assert z["Sotto il tulle"] == pytest.approx((0.0, 0.4))
        assert z["Sopra il tulle"] == pytest.approx((0.4, 0.4 + top))
        assert m.pauses == [{"z": 0.4, "message": T.PAUSE_MESSAGE}]
        assert m.process_set["layer_height"] == "0.2" and m.process_set["initial_layer_print_height"] == "0.2"
        assert m.process_set["brim_type"] == "no_brim"
    m = S.build("tulle", dict(BASE, thick=1.0), None, True, False)
    assert m.height == pytest.approx(0.4 + 0.8 + 1.0)


def test_limiti():
    assert T.centers("pois", "rettangolo", 10, 10, 16, 2) == []
    with pytest.raises(ValueError, match="troppo piccola"):
        T.layout(dict(BASE, width=10, height=10, size="grandi"))
    m = S.build("tulle", dict(BASE, width=30, height=30, size="grandi", shape="cerchio"), None, True, False)
    assert m.sizes["pezzetti"] >= 1


def test_non_va_sul_piatto_con_altri():
    from app.services.fdm import plate
    with pytest.raises(ValueError, match="da solo"):
        plate.from_idea("tulle", dict(BASE))


BAMBU = """; Z_HEIGHT: 0.2
G1 X1 Y1 E.1
; Z_HEIGHT: 0.4
G1 X2 Y2 E.1
; CHANGE_LAYER
; Z_HEIGHT: 0.6
; LAYER_HEIGHT: 0.2
G1 E-.64127 F1800
; WIPE_START
G1 X3 Y3 E-.1
"""

ORCA = """;Z:0.2
G1 X1 Y1 E.1
;LAYER_CHANGE
;Z:0.6
;HEIGHT:0.2
G1 X5 Y5 F9000
G1 X6 Y6 E.2
"""


def test_pausa_nel_gcode_bambu_dopo_il_ritiro(tmp_path):
    f = tmp_path / "b.gcode"
    f.write_text(BAMBU, encoding="utf-8")
    n = color_swaps.insert_pauses(str(f), [{"z": 0.4, "kind": "pausa"}], "M400 U1", ["Stendi il tulle"])
    assert n == 1
    L = f.read_text(encoding="utf-8").splitlines()
    i = L.index("M400 U1")
    assert L[i - 4:i + 2] == ["G1 E-.64127 F1800", "; ORCAFORGE PAUSA", "M117 Stendi il tulle",
                              "G1 Z10.40 F600", "M400 U1", "G1 Z0.40 F600"]
    assert L[i + 2] == "; WIPE_START"


def test_pausa_senza_ritiro_e_cambio_colore(tmp_path):
    f = tmp_path / "o.gcode"
    f.write_text(ORCA, encoding="utf-8")
    color_swaps.insert_pauses(str(f), [{"z": 0.4, "kind": "pausa"}], "M600", ["Tulle"])
    L = f.read_text(encoding="utf-8").splitlines()
    assert L[L.index(";Z:0.6") + 1] == "; ORCAFORGE PAUSA"
    assert L[L.index("M600") + 1] == "G1 Z0.40 F600"
    # cambio colore: niente alzata, come prima, ma ora anche con i profili Bambu
    g = tmp_path / "c.gcode"
    g.write_text(BAMBU, encoding="utf-8")
    assert color_swaps.insert_pauses(str(g), [{"z": 0.4, "slot": 0}], "M400 U1", ["Cambia"]) == 1
    txt = g.read_text(encoding="utf-8")
    assert "; ORCAFORGE CAMBIO FILAMENTO\nM117 Cambia\nM400 U1\n; LAYER_HEIGHT" in txt and "G1 Z10" not in txt
