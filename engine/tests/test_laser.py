"""Test laser (fase 2) + 2a macchina CNC Genmitsu (dialetto Grbl).

Si esegue da engine/ con:  python -m pytest tests -q
(Stile e convenzioni come tests/test_pipeline.py - CNC.)
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.models import MachineProfile, Operation, OperationType, Tool
from app.services.cnc import pipeline as cnc_pipeline
from app.services.cnc.postprocessor import Move
from app.services.laser import pipeline as laser_pipeline
from app.services.laser.laser_post import GrblLaserPost


def _rect_dxf(tmp_path, name="rect_laser.dxf"):
    """Rettangolo 20x10 (LWPOLYLINE chiusa), stessa costruzione dei test CNC."""
    import ezdxf

    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (20, 0), (20, 10), (0, 10)], close=True)
    dxf_path = tmp_path / name
    doc.saveas(str(dxf_path))
    return dxf_path


def _laser_machine():
    """Profilo laser tipo mecpow_x5pro (dialetto Grbl laser)."""
    return MachineProfile(
        id="mecpow_x5pro", name="Mecpow X5 Pro", brand="Mecpow", model="X5 Pro",
        process="laser", gcode_dialect="grbl_laser", postprocessor="grbl_laser",
        laser={"max_power_w": 10, "wavelength_nm": 550, "power_unit": "percent",
               "default_power": 60, "laser_on": "M3", "laser_off": "M5"},
    )


def test_grbl_laser_post_dialect():
    """Dialetto Grbl laser: S = potenza %, dwell in ms, fine M2, niente G94."""
    post = GrblLaserPost({"postprocessor": "grbl_laser"})
    moves = [
        Move(m="M3", s=60),
        Move(g="G0", x=0.0, y=0.0),
        Move(g="G1", x=10.0, y=0.0, f=1500.0),
        Move(dwell_ms=500),
        Move(m="M5"),
    ]
    gc = post.to_gcode(moves)
    assert "G21" in gc
    assert "G90" in gc
    assert "G17" in gc
    assert "G94" not in gc            # niente code feed (il laser non ha mandrino)
    assert "M3 S600" in gc             # laser on a 60% di potenza
    assert "G4 P0.5" in gc            # Grbl 1.1: dwell in SECONDI (500 ms -> 0.5 s)
    assert "M5" in gc                 # laser off
    assert "M2" in gc                 # fine programma (Grbl)
    # S = potenza % x s_max/100 ($30 di Grbl, default 1000): mai oltre s_max.
    for line in gc.splitlines():
        line = line.strip()
        if line.startswith(";"):
            continue
        for tok in line.split():
            if tok.startswith("S"):
                assert float(tok[1:]) <= 1000.0, f"S oltre $30: {line}"
    # Nessun duplicato nel tail: l'ultima op e' gia' chiusa con M5.
    assert "M5\nM2" in gc


def test_laser_generate_engrave_no_offset(tmp_path):
    """engrave_2d: contorno TALE E QUALE (nessun offset), laser on con op.power,
    preview a z=0."""
    dxf_path = _rect_dxf(tmp_path)
    machine = _laser_machine()
    tool = Tool(id="laser_mecpow", name="Laser head Mecpow X5 Pro (kerf)", type="laser",
                diameter=0.15, feeds={"engrave": 1500, "profile": 200})
    op = Operation(type=OperationType.ENGRAVE_2D, tool_id="laser_mecpow", power=60)
    res = laser_pipeline.generate(dxf_path, machine, [op], {tool.id: tool})

    assert "M3 S600" in res["gcode"]          # laser on alla potenza di op
    assert "G94" not in res["gcode"]
    pts = res["preview"]["paths"][0]["points"]
    # Path COINCIDENTE col contorno: esiste un punto con x~20...
    assert any(math.isclose(x, 20.0, abs_tol=1e-3) for (x, y, z) in pts)
    # ...e nessun offset: il max x e' proprio 20 (non 20+kerf).
    assert max(x for (x, y, z) in pts) <= 20.0 + 1e-3
    # Preview a z=0 (laser lavora nel piano).
    assert all(z == 0.0 for (x, y, z) in pts)


def test_laser_generate_profile_kerf_offset(tmp_path):
    """profile (taglio laser): offset ESTERNO del contorno di kerf/2
    (tool laser diameter 0.2 -> offset 0.1)."""
    dxf_path = _rect_dxf(tmp_path)
    machine = _laser_machine()
    tool = Tool(id="laser_test", name="Laser test", type="laser", diameter=0.2,
                feeds={"engrave": 1500, "profile": 200})
    op = Operation(type=OperationType.PROFILE, tool_id="laser_test")  # power None -> default profilo (60)
    res = laser_pipeline.generate(dxf_path, machine, [op], {tool.id: tool})

    assert "M3 S600" in res["gcode"]          # default_power dal profilo
    pts = res["preview"]["paths"][0]["points"]
    assert all(z == 0.0 for (x, y, z) in pts)
    # I punti sono OFFSETTATI verso l'esterno (piu' lontani dal centro) e
    # spostati di una grandezza nella scala del kerf/2. offset_contour usa
    # l'approssimazione a vertice (miter): il vertice x=20 passa a ~20.045
    # (non il 20.10 del miter ideale) -> si verifica direzione e scala.
    contour = [(0.0, 0.0), (20.0, 0.0), (20.0, 10.0), (0.0, 10.0)]
    for (x, y, z), (ox, oy) in zip(pts[:-1], contour):   # ultimo punto = closing
        assert math.hypot(x - 10.0, y - 5.0) > math.hypot(ox - 10.0, oy - 5.0), "offset non esterno"
        assert math.hypot(x - ox, y - oy) <= 0.15, "spostamento oltre la scala del kerf"
    assert max(x for (x, y, z) in pts) > 20.0    # ~20.05: sposta verso l'esterno


def test_makera_laser_dialect(tmp_path):
    """Dialetto Makera laser (fase 2b, implementato 2026-10-31): sequenza
    G21/G90/G17 -> M321 -> M3 S<potenza> -> G0 -> G1... -> M5 -> M322 -> M30
    (mai M2), S % 0-100 clamped, niente nota di fallback Grbl-laser."""
    machine = MachineProfile(
        id="makera_z1pro_laser", name="Makera Z1 Pro - modulo laser", brand="Makera",
        model="Z1 Pro (modulo laser)", process="laser",
        gcode_dialect="makera_laser", postprocessor="makera_laser",
        laser={"max_power_w": 5, "power_unit": "percent", "default_power": 50},
    )
    dxf_path = _rect_dxf(tmp_path, "rect_makera.dxf")
    tool = Tool(id="laser_makera", name="Modulo laser Makera (kerf)", type="laser",
                diameter=0.15, feeds={"engrave": 1000, "profile": 150})
    op = Operation(type=OperationType.ENGRAVE_2D, tool_id="laser_makera", power=50)
    res = laser_pipeline.generate(dxf_path, machine, [op], {tool.id: tool})

    gc = res["gcode"]
    assert "M321" in gc                     # ENTRA in laser mode
    assert "M322" in gc                     # USCITA da laser mode
    assert "M30" in gc                      # fine programma (Smoothieware)
    assert "M2" not in gc                   # mai M2 (convenzione Makera)
    # Ordine del job: entry laser mode -> on a potenza op -> off -> exit -> end.
    assert (gc.index("M321") < gc.index("M3 S50") < gc.index("M5")
            < gc.index("M322") < gc.index("M30"))
    assert "M3 S50" in gc                    # potenza 50% (op.power)
    # Fallback Grbl-laser rimosso: la nota di fase 2b non deve piu' esserci.
    assert "; NOTE: dialetto Makera laser" not in gc
    # S e' usato solo come potenza %: ogni valore emesso <= 100 (clamp 0-100).
    for line in gc.splitlines():
        line = line.strip()
        if line.startswith(";"):
            continue
        for tok in line.split():
            if tok.startswith("S"):
                assert float(tok[1:]) <= 100.0, f"S non valida: {line}"


def test_genmitsu_grbl_dialect(tmp_path):
    """2a macchina CNC (Genmitsu 3018-REX, dialetto Grbl): generate() CNC emette
    G94 e M2 (a contrasto col Makera, che usa M30 e non G94)."""
    dxf_path = _rect_dxf(tmp_path, "rect_cnc.dxf")
    machine = MachineProfile(
        id="genmitsu_3018_rex", name="Genmitsu 3018-REX-CNC", brand="Genmitsu",
        model="3018-REX", process="cnc", gcode_dialect="grbl",
        postprocessor="grbl_generic", spindle={"max_rpm": 25000},
        bed={"x": 300, "y": 150, "z": 45},
    )
    tool = Tool(id="tool_endmill_3", name="e3", diameter=3.0, max_rpm=10000,
                feeds={"profile": 800})
    op = Operation(type=OperationType.PROFILE, tool_id="tool_endmill_3", depth=3.0)
    res = cnc_pipeline.generate(dxf_path, machine, [op], {tool.id: tool})

    gc = res["gcode"]
    assert "G94" in gc              # Grbl: feed per minuto (assente su Makera)
    assert "M2" in gc               # fine programma Grbl (Makera usa M30)
    assert "M30" not in gc
    assert res["preview"]["paths"], "nessun path generato"


def test_preview_laser_rapid_and_laser_on(tmp_path):
    """Preview dry run laser: i work paths hanno laser_on True; i rapid (G0)
    hanno rapid True e laser_on False; ogni G0 ha il suo bordo."""
    import ezdxf

    doc = ezdxf.new()
    msp = doc.modelspace()
    # Il contorno NON parte dall'origine (0,0): il G0 iniziale e' reale.
    msp.add_lwpolyline([(5, 5), (25, 5), (25, 15), (5, 15)], close=True)
    dxf_path = tmp_path / "rect_entry.dxf"
    doc.saveas(str(dxf_path))

    machine = _laser_machine()
    tool = Tool(id="laser_t", name="Laser (kerf)", type="laser", diameter=0.15,
                feeds={"engrave": 1500, "profile": 200})
    op = Operation(type=OperationType.ENGRAVE_2D, tool_id="laser_t", power=60)
    res = laser_pipeline.generate(dxf_path, machine, [op], {tool.id: tool})

    paths = res["preview"]["paths"]
    work = [p for p in paths if p.get("rapid") is False]
    rapid = [p for p in paths if p.get("rapid") is True]
    assert len(work) == 1
    assert work[0]["type"] == "engrave_2d"
    assert work[0]["laser_on"] is True, "lavoro = laser acceso"
    assert all(z == 0.0 for (_x, _y, z) in work[0]["points"])
    assert rapid, "almeno un path a vuoto"
    for p in rapid:
        assert p["type"] == "rapid"
        assert p["laser_on"] is False, "a vuoto = laser spento"
    # Coerenza: numero di G0 == numero di bordi nei rapid paths.
    n_g0 = sum(1 for l in res["gcode"].splitlines() if l.split() and l.split()[0] == "G0")
    assert n_g0 == 1, "atteso 1 G0 (entry iniziale), trovati %d" % n_g0
    assert sum(len(p["points"]) - 1 for p in rapid) == n_g0
    # Incisione coincide col contorno (nessun offset): max x == 25.
    assert max(x for (x, _y, _z) in work[0]["points"]) == 25.0
