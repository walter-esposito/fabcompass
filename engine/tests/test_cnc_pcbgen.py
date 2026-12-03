"""Test pcbgen CNC: generazione della basetta PCB in SVG (mm) + E2E pipeline.

Verifica l'API pubblica di app.services.cnc.pcbgen (PcbParams + build_pcb):
forma dell'output (chiavi, filename, misure), contorno rosso chiuso con
misure corrette, fori come <circle> rossi (Y ribaltata), test pattern
(3 elementi blu), ri-serializzazione di trace_svg (la markup utente non
viene mai incorporata), validazione (ValueError con messaggi ASCII),
avvisi e determinismo. Poi E2E: l'SVG prodotto viene scritto su file e
passato a pipeline.generate (macchine reali dai profili JSON, operazioni
engrave_2d -> drill -> profile, materiale FR4 1.6 mm): G-code non vuoto,
toolpath di incisione (tracce blu), foratura (cerchi rossi), contorno
(bordo rosso) e dialetto post-processor corretto (Makera: M30 senza G94;
Grbl: G94 senza M30).

Si esegue da engine/ con:  python -m pytest tests/test_cnc_pcbgen.py -q
"""

import json
import math
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.models import MachineProfile, Operation, OperationType, Tool
from app.services.cnc import pipeline
from app.services.cnc.pcbgen import PcbParams, build_pcb

_PROFILES = os.path.join(os.path.dirname(__file__), "..", "profiles")

# Una trace_svg minimale di riferimento (linea blu da (10,10) a (25,10) svg).
_TRACE_LINE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
    'viewBox="0 0 60 40">'
    '<line x1="10" y1="10" x2="25" y2="10" stroke="#0000ff" fill="none"/>'
    '</svg>'
)

_FR4_16 = {
    "id": "mat_fr4_16",
    "name": "Basetta PCB FR4 1,6mm",
    "thickness": 1.6,
    "safe": True,
    "max_stepdown": 0.5,
    "processes": ["cnc"],
}

# Nota fisica sulle tracce (testo fisso, unica occorrenza in pcbgen):
# compare in warnings ogni volta che il disegno contiene tracce.
_NOTE_TRACCE = (
    "engrave 0.1 mm con fresa 3 mm: non adatto a tracce reali "
    "(tipicamente 0.1-0.2 mm); per tracce fini usa un utensile "
    "sottile o il laser"
)


def _count_stroke(svg: str, stroke: str) -> int:
    return svg.count(f'stroke="{stroke}"')


def _d_attrs(svg: str):
    return re.findall(r'd="([^"]+)"', svg)


def _line_svg(x1, y1, x2, y2) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
        f'viewBox="0 0 60 40"><line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
        'stroke="#0000ff" fill="none"/></svg>'
    )


# ---------------------------------------------------------------------------
# Forma dell'output
# ---------------------------------------------------------------------------

def test_default_output_shape():
    res = build_pcb(PcbParams())
    assert set(res) == {"svg", "width_mm", "height_mm", "filename",
                        "holes", "traces", "warnings"}
    assert res["width_mm"] == 60.0 and res["height_mm"] == 40.0
    assert res["filename"] == "pcb_60x40mm.svg"
    assert res["holes"] == []
    assert res["traces"] == []
    assert res["warnings"] == []
    assert res["svg"].startswith('<svg xmlns="http://www.w3.org/2000/svg"')
    assert 'width="60.000mm"' in res["svg"]
    assert 'height="40.000mm"' in res["svg"]


def test_filename():
    res = build_pcb(PcbParams(width_mm=45.5, height_mm=25.0))
    assert res["filename"] == "pcb_45.5x25mm.svg"


# ---------------------------------------------------------------------------
# Contorno (rosso, ruolo cut)
# ---------------------------------------------------------------------------

def test_default_outline_red_closed_size(tmp_path):
    res = build_pcb(PcbParams())
    svg = res["svg"]
    assert _count_stroke(svg, "#ff0000") == 1   # solo il contorno
    assert _count_stroke(svg, "#0000ff") == 0
    p = tmp_path / "pcb.svg"
    p.write_text(svg, encoding="utf-8")
    (shape,) = pipeline.load_shapes(p)
    assert shape[1] is True                     # chiuso
    assert pipeline.role_of(shape) == "cut"     # rosso
    xs = [x for x, _y in shape[0]]
    ys = [y for _x, y in shape[0]]
    assert max(xs) - min(xs) == pytest.approx(60.0, abs=0.05)
    assert max(ys) - min(ys) == pytest.approx(40.0, abs=0.05)


def test_outline_corner_radius_zero(tmp_path):
    res = build_pcb(PcbParams(corner_radius_mm=0.0))
    d = _d_attrs(res["svg"])[0]
    assert "A " not in d                        # nessun arco con raggio 0
    p = tmp_path / "r0.svg"
    p.write_text(res["svg"], encoding="utf-8")
    (shape,) = pipeline.load_shapes(p)
    assert shape[1] is True
    xs = [x for x, _y in shape[0]]
    ys = [y for _x, y in shape[0]]
    assert (min(xs), max(xs)) == (0.0, 60.0)
    assert (min(ys), max(ys)) == (0.0, 40.0)


def test_corner_radius_max_ok():
    # limite incluso (min(w, h)/2 = 20)
    res = build_pcb(PcbParams(corner_radius_mm=20.0))
    assert _count_stroke(res["svg"], "#ff0000") == 1


# ---------------------------------------------------------------------------
# Fori (cerchi rossi)
# ---------------------------------------------------------------------------

def test_holes_rendered_as_red_circles():
    res = build_pcb(PcbParams(holes=((10.0, 10.0), (40.0, 30.0))))
    svg = res["svg"]
    assert svg.count("<circle") == 2
    # rosso, raggio 1.5 (diametro 3), Y ribaltata (cy = height - y_mm)
    assert 'cx="10.000" cy="30.000" r="1.500"' in svg
    assert 'cx="40.000" cy="10.000" r="1.500"' in svg
    assert _count_stroke(svg, "#ff0000") == 3    # contorno + 2 fori
    assert res["holes"] == [(10.0, 10.0, 3.0), (40.0, 30.0, 3.0)]


# ---------------------------------------------------------------------------
# Test pattern (3 elementi blu)
# ---------------------------------------------------------------------------

def test_test_pattern_three_blue():
    res = build_pcb(PcbParams(test_pattern=True))
    # con le tracce presenti l'unico avviso e' la nota fisica
    assert res["warnings"] == [_NOTE_TRACCE]
    assert _count_stroke(res["svg"], "#0000ff") == 3
    tr = res["traces"]
    assert len(tr) == 3
    # linea retta lunga 15 mm
    assert tr[0]["closed"] is False and len(tr[0]["points"]) == 2
    a, b = tr[0]["points"]
    assert math.hypot(b[0] - a[0], b[1] - a[1]) == pytest.approx(15.0)
    # L di due gambe da 8 mm
    assert tr[1]["closed"] is False and len(tr[1]["points"]) == 3
    p0, p1, p2 = tr[1]["points"]
    assert math.hypot(p1[0] - p0[0], p1[1] - p0[1]) == pytest.approx(8.0)
    assert math.hypot(p2[0] - p1[0], p2[1] - p1[1]) == pytest.approx(8.0)
    # cerchio raggio 4 mm, chiuso
    assert tr[2]["closed"] is True and len(tr[2]["points"]) == 20
    cx = sum(p[0] for p in tr[2]["points"]) / len(tr[2]["points"])
    cy = sum(p[1] for p in tr[2]["points"]) / len(tr[2]["points"])
    rs = [math.hypot(p[0] - cx, p[1] - cy) for p in tr[2]["points"]]
    assert all(r == pytest.approx(4.0, abs=0.01) for r in rs)


def test_test_pattern_ignored_with_trace_svg():
    res = build_pcb(PcbParams(trace_svg=_TRACE_LINE, test_pattern=True))
    assert _count_stroke(res["svg"], "#0000ff") == 1
    assert len(res["traces"]) == 1
    assert any("test_pattern" in w for w in res["warnings"])


# ---------------------------------------------------------------------------
# trace_svg: ri-serializzazione (la markup utente non viene incorporata)
# ---------------------------------------------------------------------------

def test_trace_svg_reserialized_as_blue_paths():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
        'viewBox="0 0 60 40">'
        '<line x1="10" y1="10" x2="25" y2="10" stroke="#0000ff" fill="none"/>'
        '<circle cx="35" cy="12" r="4" stroke="#0000ff" fill="none"/>'
        '</svg>'
    )
    res = build_pcb(PcbParams(trace_svg=svg))
    out = res["svg"]
    # 2 tracce -> 2 path blu, nessun <circle> o attributi utente
    assert _count_stroke(out, "#0000ff") == 2
    assert "x1=" not in out and "x2=" not in out
    assert "<circle" not in out
    tr = res["traces"]
    assert len(tr) == 2
    # linea: punti in mm con Y verso l'alto (y_mm = 40 - 10 = 30)
    assert tr[0]["closed"] is False
    assert tr[0]["points"] == [[10.0, 30.0], [25.0, 30.0]]
    # d in coordinate SVG (Y verso il basso: y_svg = 40 - 30 = 10)
    assert tr[0]["d"] == "M 10.000 10.000 L 25.000 10.000"
    # cerchio: chiuso, 20 punti, centro mm (35, 28), raggio 4
    assert tr[1]["closed"] is True and len(tr[1]["points"]) == 20
    xs = [p[0] for p in tr[1]["points"]]
    ys = [p[1] for p in tr[1]["points"]]
    assert (min(xs), max(xs)) == (31.0, 39.0)
    assert (min(ys), max(ys)) == (24.0, 32.0)


def test_trace_svg_no_traces_warning():
    res = build_pcb(PcbParams(trace_svg=(
        '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
        'viewBox="0 0 60 40"></svg>'
    )))
    assert res["traces"] == []
    assert any("nessun elemento di traccia" in w for w in res["warnings"])


def test_trace_svg_non_blue_warning():
    # colore non blu (rosso): la traccia viene comunque incisa, ma c'e'
    # un avviso esplicito oltre alla nota fisica
    res = build_pcb(PcbParams(trace_svg=(
        '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
        'viewBox="0 0 60 40">'
        '<line x1="10" y1="10" x2="25" y2="10" stroke="red" fill="none"/>'
        '</svg>'
    )))
    assert len(res["traces"]) == 1
    assert any("colore non blu" in w for w in res["warnings"])
    assert _NOTE_TRACCE in res["warnings"]


def test_trace_svg_silent_scale_warning():
    # width/height senza unita' mm (px) + viewBox: la scala 96 DPI e'
    # applicata (sx = sy = 6.35) e segnalata con un avviso esplicito
    res = build_pcb(PcbParams(trace_svg=(
        '<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="960" '
        'viewBox="0 0 60 40">'
        '<line x1="2" y1="35" x2="4" y2="35" stroke="#0000ff" fill="none"/>'
        '</svg>'
    )))
    assert len(res["traces"]) == 1
    assert any("scala" in w for w in res["warnings"])


# ---------------------------------------------------------------------------
# Validazione (ValueError con messaggi ASCII)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad, match", [
    # XML non chiuso (minidom/E: ParseError)
    ("<svg xmlns='http://www.w3.org/2000/svg'><line x1='0'",
     "trace_svg non puo' essere letta"),
    # XML valido ma nessun elemento <svg> radice
    ("<html><body>nessun svg</body></html>",
     "elemento <svg> radice"),
])
def test_trace_svg_unparseable(bad, match):
    with pytest.raises(ValueError, match=match):
        build_pcb(PcbParams(trace_svg=bad))


@pytest.mark.parametrize("line", [
    (5, 5, 65, 5),      # x oltre il bordo destro
    (5, 5, 5, 45),      # y oltre il bordo alto
])
def test_trace_outside_bounds(line):
    with pytest.raises(ValueError, match="traccia 1 fuori dai limiti"):
        build_pcb(PcbParams(trace_svg=_line_svg(*line)))


@pytest.mark.parametrize("over, field", [
    (dict(width_mm=19.9), "width_mm"),
    (dict(width_mm=300.1), "width_mm"),
    (dict(height_mm=19.9), "height_mm"),
    (dict(height_mm=300.1), "height_mm"),
])
def test_validation_sizes(over, field):
    with pytest.raises(ValueError, match=f"{field} fuori dall'intervallo"):
        build_pcb(PcbParams(**over))


@pytest.mark.parametrize("r", [-0.1, 20.1, 30.0])
def test_validation_corner_radius(r):
    with pytest.raises(ValueError,
                       match="corner_radius_mm fuori dall'intervallo"):
        build_pcb(PcbParams(corner_radius_mm=r))


@pytest.mark.parametrize("d", [1.4, 8.1])
def test_validation_hole_diameter(d):
    with pytest.raises(ValueError,
                       match="hole_diameter_mm fuori dall'intervallo"):
        build_pcb(PcbParams(hole_diameter_mm=d))


@pytest.mark.parametrize("hole", [
    (0.5, 20.0),    # sinistra
    (59.5, 20.0),   # destra
    (30.0, 0.5),    # basso
    (30.0, 39.5),   # alto
])
def test_hole_too_close_to_edge(hole):
    # il disco del foro (raggio d/2 = 1.5) esce oltre il bordo dritto
    with pytest.raises(ValueError, match="esce oltre il bordo"):
        build_pcb(PcbParams(holes=(hole,)))


def test_hole_half_diameter_from_edge_ok():
    # limite incluso: bordo del disco tangente al bordo (centro a d/2)
    res = build_pcb(PcbParams(holes=((1.5, 20.0),)))
    assert res["warnings"] == []


@pytest.mark.parametrize("hole", [
    (1.6, 1.6),     # angolo in basso a sinistra
    (58.4, 1.6),    # angolo in basso a destra
    (1.6, 38.4),    # angolo in alto a sinistra
    (58.4, 38.4),   # angolo in alto a destra
])
def test_hole_in_air_rounded_corner(hole):
    # bordo dritto ok (1.6 > d/2 = 1.5) ma il foro sporge nel vuoto
    # dell'angolo arrotondato (r_c = 3): dist(centro foro, centro arco)
    # = 1.98 > r_c - r_h = 1.5
    with pytest.raises(ValueError, match="angolo arrotondato"):
        build_pcb(PcbParams(holes=(hole,)))


def test_hole_in_air_corner_1_2():
    # (1.2, 1.2): il disco esce anche dal bordo dritto (1.2 < d/2 = 1.5):
    # il controllo del bordo dritto scatta prima di quello dell'angolo
    with pytest.raises(ValueError, match="esce oltre il bordo"):
        build_pcb(PcbParams(holes=((1.2, 1.2),)))


def test_hole_at_arc_center_ok():
    # (2.0, 2.0): a dist 1.41 <= r_c - r_h = 1.5 dal centro dell'arco,
    # il disco e' tutto dentro al materiale dell'angolo arrotondato
    res = build_pcb(PcbParams(holes=((2.0, 2.0),)))
    assert res["warnings"] == []


def test_holes_overlapping():
    with pytest.raises(ValueError, match="sovrapposti"):
        build_pcb(PcbParams(holes=((30.0, 20.0), (32.0, 20.0))))


def test_holes_tangent_ok():
    # distanza == diametro (tangenti) e' ammessa
    res = build_pcb(PcbParams(holes=((30.0, 20.0), (33.0, 20.0))))
    assert res["warnings"] == []


@pytest.mark.parametrize("bad_holes", [((30.0,),), (30.0, 20.0)])
def test_hole_malformed(bad_holes):
    # 1-tupla o coordinate piatte (errore tipico) -> ValueError pulito
    with pytest.raises(ValueError, match="malformato"):
        build_pcb(PcbParams(holes=bad_holes))


# ---------------------------------------------------------------------------
# Avvisi e determinismo
# ---------------------------------------------------------------------------

def test_warnings_default_empty():
    assert build_pcb(PcbParams())["warnings"] == []


@pytest.mark.parametrize("params, frag", [
    (PcbParams(trace_svg=_TRACE_LINE, test_pattern=True),
     "test_pattern: ignorato"),
    (PcbParams(trace_svg=(
        '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
        'viewBox="0 0 60 40"></svg>')),
     "nessun elemento di traccia"),
    (PcbParams(hole_diameter_mm=2.0), "trapano di riferimento"),
])
def test_warnings_cases(params, frag):
    assert any(frag in w for w in build_pcb(params)["warnings"])


def test_determinism():
    p1 = PcbParams(holes=((30.0, 15.0), (40.0, 25.0)),
                   trace_svg=_TRACE_LINE, corner_radius_mm=3.0)
    a = build_pcb(p1)
    b = build_pcb(p1)
    assert a["svg"] == b["svg"]
    assert a["traces"] == b["traces"]
    c = build_pcb(PcbParams(holes=((30.0, 15.0),), trace_svg=_TRACE_LINE))
    assert c["svg"] != a["svg"]


# ---------------------------------------------------------------------------
# E2E: SVG prodotto -> pipeline.generate (macchine reali dai profili JSON)
# ---------------------------------------------------------------------------

def _e2e_design(tmp_path, name="pcb_e2e.svg"):
    """Basetta 60x40 con 2 fori (30,15) e (40,25) d=3 + una traccia lineare."""
    params = PcbParams(
        holes=((30.0, 15.0), (40.0, 25.0)),
        hole_diameter_mm=3.0,
        trace_svg=_TRACE_LINE,
    )
    pcb = build_pcb(params)
    path = tmp_path / name
    path.write_text(pcb["svg"], encoding="utf-8")
    return pcb, path


def _e2e_ops_and_tools():
    tools = {
        "tool_endmill_3": Tool(
            id="tool_endmill_3", name="Endmill 3mm", type="endmill",
            diameter=3.0, max_rpm=10000,
            feeds={"profile": 300, "engrave": 1500, "plunge": 300}),
        "tool_drill_3": Tool(
            id="tool_drill_3", name="Trapano 3mm", type="drill",
            diameter=3.0, max_rpm=8000, feeds={"drill": 300}),
    }
    # stepdown 0.5 = max_stepdown FR4: passate multiple, nessun passo > 0.5 mm
    ops = [
        Operation(type=OperationType.ENGRAVE_2D, tool_id="tool_endmill_3",
                  depth=0.1, stepdown=0.5),
        Operation(type=OperationType.DRILL, tool_id="tool_drill_3", depth=1.6,
                  stepdown=0.5),
        Operation(type=OperationType.PROFILE, tool_id="tool_endmill_3",
                  depth=1.6, stepdown=0.5),
    ]
    return ops, tools


def _e2e_machine(mid: str) -> MachineProfile:
    data = json.loads(open(os.path.join(_PROFILES, "machines", f"{mid}.json"), encoding="utf-8").read())
    return MachineProfile(**data)


def _assert_e2e_paths(res, hole_gcodes):
    """Toolpath di incisione (blu), foratura (cerchi rossi), contorno."""
    assert res["gcode"].strip()
    assert "G21" in res["gcode"]
    paths = res["preview"]["paths"]
    # Incisione: la traccia blu -> toolpath engrave_2d a z = -0.1
    engr = [p for p in paths if p.get("rapid") is False and
            p["type"] == "engrave_2d"]
    assert engr, "manca il toolpath di incisione (tracce blu)"
    assert all(z == -0.1 for p in engr for _x, _y, z in p["points"])
    # Foratura: i cerchi rossi -> G0 di posizionamento a Z chiaro sui centri
    for code in hole_gcodes:
        assert code in res["gcode"], f"manca la foratura {code}"
    # Contorno: il bordo rosso (senza i fori) -> toolpath profile per passata
    prof = [p for p in paths if p.get("rapid") is False and p["type"] == "profile"]
    assert prof, "manca il toolpath di contorno (profile)"
    # raggiunge la profondita' completa (1.6 mm) con passate <= 0.5 mm
    zs = [z for p in prof for _x, _y, z in p["points"]]
    assert min(zs) == pytest.approx(-1.6, abs=1e-6)
    assert max(zs) >= -0.501
    # offset esterno del raggio fresa (1.5 mm) -> coordinate negative
    xs = [p[0] for p in prof[0]["points"]]
    assert min(xs) < -1.0


def test_e2e_makera_z1pro(tmp_path):
    _pcb, path = _e2e_design(tmp_path)
    ops, tools = _e2e_ops_and_tools()
    res = pipeline.generate(path, _e2e_machine("makera_z1pro"), ops, tools,
                            material=_FR4_16)
    gc = res["gcode"]
    # Dialetto Makera (MakeraPost): M30 finale, senza G94, soffio M331.1
    assert "M30" in gc
    assert "G94" not in gc
    assert "M331.1 S50" in gc
    _assert_e2e_paths(res, ["G0 X30 Y15 Z5", "G0 X40 Y25 Z5"])


def test_e2e_genmitsu_3018_rex(tmp_path):
    _pcb, path = _e2e_design(tmp_path, "pcb_e2e_genmitsu.svg")
    ops, tools = _e2e_ops_and_tools()
    res = pipeline.generate(path, _e2e_machine("genmitsu_3018_rex"), ops,
                            tools, material=_FR4_16)
    gc = res["gcode"]
    # Dialetto Grbl (GrblPost): G94 presente, M2 finale, senza M30
    assert "G94" in gc
    assert "M30" not in gc
    assert "M2" in gc
    _assert_e2e_paths(res, ["G0 X30 Y15 Z5", "G0 X40 Y25 Z5"])


def test_e2e_material_feeds_beat_tool_feeds(tmp_path):
    # Feed del materiale (chiavi profile/engrave) usato quando
    # l'operazione non ha un feed proprio: batte il feed dell'utensile.
    _pcb, path = _e2e_design(tmp_path, "pcb_e2e_feeds.svg")
    ops, tools = _e2e_ops_and_tools()
    material = dict(_FR4_16, feeds={"profile": 500, "engrave": 2000,
                                    "drill": 400})
    res = pipeline.generate(path, _e2e_machine("makera_z1pro"), ops, tools,
                            material=material)
    gc = res["gcode"]
    # contorno F500 e incisione F2000 (dal materiale, non 300/1500
    # dell'utensile); la plunge resta al feed dell'utensile (F300)
    assert "F500" in gc
    assert "F2000" in gc
    assert "F1500" not in gc


def test_e2e_drill_round_board_without_holes(tmp_path):
    # Basetta rotonda senza fori: il contorno esterno NON viene forato:
    # il drill non produce rapid, il profilo resta intatto.
    params = PcbParams(width_mm=20.0, height_mm=20.0,
                       corner_radius_mm=10.0)
    pcb = build_pcb(params)
    path = tmp_path / "pcb_round.svg"
    path.write_text(pcb["svg"], encoding="utf-8")
    ops, tools = _e2e_ops_and_tools()
    res = pipeline.generate(path, _e2e_machine("makera_z1pro"), ops, tools,
                            material=_FR4_16)
    # nessun rapid di foratura al centro (10,10) del contorno
    assert "G0 X10 Y10 Z5" not in res["gcode"]
    assert any("drill: nessun cerchio" in w
               for w in res["preview"]["warnings"])
    assert [p for p in res["preview"]["paths"]
            if p["type"] == "profile" and p.get("rapid") is False], \
        "manca il toolpath di contorno"


def test_e2e_drill_diameter_mismatch_warning(tmp_path):
    # Foro d=3.4 con punta da 3.0: il mismatch (soglia 0.001) e'
    # segnalato in preview.warnings; il foro viene comunque forato.
    params = PcbParams(holes=((30.0, 20.0),), hole_diameter_mm=3.4)
    pcb = build_pcb(params)
    path = tmp_path / "pcb_mismatch.svg"
    path.write_text(pcb["svg"], encoding="utf-8")
    ops, tools = _e2e_ops_and_tools()
    res = pipeline.generate(path, _e2e_machine("makera_z1pro"), ops, tools,
                            material=_FR4_16)
    assert any("diametro diverso dalla punta" in w
               for w in res["preview"]["warnings"])
    assert "G0 X30 Y20 Z5" in res["gcode"]
