"""Test del generatore G-code FDM nativo FullControl (fullcontrol_gcode).

Offline e veloci: nessun OrcaSlicer, nessuna rete. Verificano: header
(M-codes estrusione relativa + temperature richieste), geometria del
cubo default (bounds X/Y, Z massima, numero layer, G1 con E),
geometria del cilindro (raggio rispetto al centro), determinismo
byte-a-byte, passo layer e validazione parametri (ValueError).
"""

import math
import re

import pytest

from app.services.fdm.fullcontrol_gcode import GenParams, build_gcode

# Assi delle righe G0/G1: FullControl emette solo gli assi che cambiano
# (gli assenti ereditano il valore della riga precedente).
_RE_ASSE = re.compile(r"([XYZE])([-+]?\d+(?:\.\d+)?)")


def _punti(gcode: str):
    """Sequenza di posizioni (x, y, z, e, tipo) visitate da G0/G1."""
    x = y = z = e = 0.0
    out = []
    for riga in gcode.splitlines():
        tok = riga.split()
        if not tok or tok[0] not in ("G0", "G1"):
            continue
        for m in _RE_ASSE.finditer(riga):
            nome, val = m.group(1), float(m.group(2))
            if nome == "X":
                x = val
            elif nome == "Y":
                y = val
            elif nome == "Z":
                z = val
            else:
                e = val
        out.append((x, y, z, e, tok[0]))
    return out


def _num_layer_da_gcode(gcode: str) -> int:
    """Numero di layer = valori di Z distinti visitati da G0/G1."""
    return len({pt[2] for pt in _punti(gcode)})


def test_output_header():
    p = GenParams()
    gcode = build_gcode(p)
    assert isinstance(gcode, str)
    # estrusione relativa (M83) o assoluta (M82) presente
    assert "M83" in gcode or "M82" in gcode
    # commento FabCompass presente
    assert "FabCompass gcode nativo (FullControl)" in gcode
    # hotend: M104 (set) e/o M109 (attesa) con la temperatura richiesta
    m_hotend = [l for l in gcode.splitlines()
                if l.startswith(("M104", "M109"))]
    assert m_hotend and any("S210" in l for l in m_hotend)
    # bed: M140 (set) e/o M190 (attesa) con la temperatura richiesta
    m_bed = [l for l in gcode.splitlines()
             if l.startswith(("M140", "M190"))]
    assert m_bed and any("S60" in l for l in m_bed)
    # fine sicura: assi liberati (M84) nel footer
    assert "M84" in gcode


def test_cubo_default_bounds_e_layer():
    p = GenParams()
    gcode = build_gcode(p)
    punti = _punti(gcode)
    assert punti, "nessuna riga G0/G1 trovata"
    lo, hi = p.inset - 0.01, 20.0 - p.inset + 0.01
    for x, y, z, e, tipo in punti:
        assert lo <= x <= hi, "X {} fuori bounds [{}]".format(x, [lo, hi])
        assert lo <= y <= hi, "Y {} fuori bounds [{}]".format(y, [lo, hi])
    # Z massima = z richiesta
    assert max(pt[2] for pt in punti) == pytest.approx(20.0, abs=0.001)
    # numero di layer == round(z/layer)
    assert _num_layer_da_gcode(gcode) == round(p.z / p.layer) == 100
    # G1 abbondanti (contorno + infill presenti)
    g1 = [pt for pt in punti if pt[4] == "G1"]
    assert len(g1) > 1000
    # E presente sulle G1 (estrusione relativa per segmento)
    assert any(pt[3] > 0 for pt in g1)


def test_cilindro_raggio_e_z():
    p = GenParams(shape="cilindro")
    gcode = build_gcode(p)
    punti = _punti(gcode)
    assert punti, "nessuna riga G0/G1 trovata"
    centro = p.x / 2.0
    rmax = p.x / 2.0 + 0.5
    for x, y, z, e, tipo in punti:
        if tipo != "G1":
            continue  # gli hop (G0) possono uscire dal raggio
        assert math.hypot(x - centro, y - centro) <= rmax
    # Z massima = z richiesta
    assert max(pt[2] for pt in punti) == pytest.approx(20.0, abs=0.001)
    # layer corretti anche per il cilindro
    assert _num_layer_da_gcode(gcode) == 100


def test_determinismo_e_passo_layer():
    a = build_gcode(GenParams())
    b = build_gcode(GenParams())
    assert a == b
    assert a.encode("utf-8") == b.encode("utf-8")
    # layer=0.4 dimezza il numero di layer rispetto a 0.2
    n02 = _num_layer_da_gcode(build_gcode(GenParams(layer=0.2)))
    n04 = _num_layer_da_gcode(build_gcode(GenParams(layer=0.4)))
    assert n04 == n02 // 2 == 50


@pytest.mark.parametrize(
    "kwargs",
    [
        {"shape": "sfera"},       # shape non permessa
        {"layer": 0.3, "z": 0.2}, # layer > z
        {"inset": 10.0},          # inset >= x/2 (10 >= 10)
        {"inset": 11.0},          # inset > x/2
        {"print_speed": -1000.0}, # velocita' di stampa negativa
        {"travel_speed": 0.0},    # velocita' di travel zero
        {"hotend": 0.0},          # hotend non positivo
        {"bed": -60.0},           # bed non positivo
        {"x": -20.0},             # misura non positiva
        {"infill_spacing": 0.0},  # passo infill zero
    ],
)
def test_parametri_invalidi(kwargs):
    with pytest.raises(ValueError):
        build_gcode(GenParams(**kwargs))