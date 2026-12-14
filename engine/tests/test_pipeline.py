"""Test di base per pipeline + post-processor CNC (MVP profile).

Si esegue da engine/ con:  python -m pytest tests -q
(oppure smoke-test manuale senza pytest).
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.cnc import pipeline
from app.services.cnc.makera_post import MakeraPost
from app.services.cnc.postprocessor import GrblPost, Move


def test_offset_contour_square_is_outward_by_radius():
    """Ogni LATO si sposta esattamente del raggio (spigoli a spigolo vivo):
    prima si spostava il vertice di r, cioe' i lati solo di r*cos45 = 0.7r
    e la fresa entrava nel pezzo."""
    square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]  # winding CCW
    out = pipeline.offset_contour(square, 1.0)
    assert len(out) == 4
    expect = [(-1.0, -1.0), (11.0, -1.0), (11.0, 11.0), (-1.0, 11.0)]
    for (x, y), (ex, ey) in zip(out, expect):
        assert math.isclose(x, ex, abs_tol=1e-9) and math.isclose(y, ey, abs_tol=1e-9)
    # anche con winding orario e punto di chiusura duplicato
    cw = list(reversed(square)) + [square[-1]]
    assert sorted(pipeline.offset_contour(cw, 1.0)) == sorted(expect)
    # verso l'interno (fori)
    inner = pipeline.offset_contour(square, 1.0, direction=-1.0)
    assert sorted(inner) == sorted([(1.0, 1.0), (9.0, 1.0), (9.0, 9.0), (1.0, 9.0)])


def test_gcode_emits_core_gcode():
    post = GrblPost({"units": "mm"})
    moves = [
        Move(m="M3", s=10000),
        Move(g="G0", x=0.0, y=0.0, z=5.0),
        Move(g="G1", z=-3.0, f=500.0),
        Move(g="G1", x=10.0, y=0.0, f=800.0),
        Move(g="G0", z=5.0),
        Move(m="M5"),
    ]
    gc = post.to_gcode(moves)
    assert "G21" in gc
    assert "M3 S10000" in gc
    assert "G0 X0 Y0 Z5" in gc
    assert "G1 Z-3 F500" in gc
    assert "M5" in gc
    assert "M2" in gc


def test_makera_post_dialect_differs_from_grbl():
    post = MakeraPost({"air_assist": True})
    moves = [
        Move(m="M3", s=12000),
        Move(g="G0", x=0.0, y=0.0, z=5.0),
        Move(dwell_ms=1000),
        Move(m="M5"),
    ]
    gc = post.to_gcode(moves)
    assert "G94" not in gc            # code Grbl, non supportato da Makera
    assert "G4 P1" in gc              # dwell in SECONDI (1000 ms -> 1 s)
    assert "M30" in gc                # fine programma Makera
    assert "M2" not in gc
    assert "M331.1 S50" in gc         # soffio automatico on
    assert "M3 S12000" in gc
    assert "G28" not in gc            # G28 su Makera = clearance position, non homing


def test_generate_selects_makera_postprocessor(tmp_path):
    """Il dialetto scelto dipende dal profilo macchina (postprocessor)."""
    import ezdxf

    from app.models import MachineProfile, Operation, OperationType, Tool

    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 10), (0, 10)], close=True)
    dxf_path = tmp_path / "rect_lw.dxf"
    doc.saveas(str(dxf_path))

    machine = MachineProfile(
        id="mk", name="Makera", brand="Makera", model="Z1 Pro", process="cnc",
        gcode_dialect="smoothieware", postprocessor="makera_smoothieware",
        air_assist=True, spindle={"max_rpm": 12000},
    )
    tool = Tool(id="t1", name="e3", diameter=3.0, max_rpm=12000, feeds={"profile": 1000})
    op = Operation(type=OperationType.PROFILE, tool_id="t1", depth=3.0)
    res = pipeline.generate(dxf_path, machine, [op], {tool.id: tool})

    gc = res["gcode"]
    assert "M30" in gc and "G94" not in gc
    assert "M3 S12000" in gc
    assert "M331.1 S50" in gc


def test_profile_generate_on_synthetic_dxf(tmp_path):
    """Costruisce un DXF 2D (rettangolo) e genera G-code per operazione profile."""
    import ezdxf

    doc = ezdxf.new()
    msp = doc.modelspace()
    for (a, b) in [((0, 0), (20, 0)), ((20, 0), (20, 10)), ((20, 10), (0, 10)), ((0, 10), (0, 0))]:
        msp.add_line(a, b)
    dxf_path = tmp_path / "rect.dxf"
    doc.saveas(str(dxf_path))

    machine = {
        "id": "t", "name": "T", "brand": "T", "model": "T", "process": "cnc",
        "gcode_dialect": "grbl", "spindle": {"max_rpm": 10000},
        "bed": {"x": 300, "y": 300, "z": 50},
    }
    from app.models import MachineProfile, Operation, OperationType, Tool

    m = MachineProfile(**machine)
    tool = Tool(id="tool_endmill_3", name="e3", diameter=3.0, max_rpm=10000, feeds={"profile": 800})
    op = Operation(type=OperationType.PROFILE, tool_id="tool_endmill_3", depth=3.0)
    res = pipeline.generate(dxf_path, m, [op], {tool.id: tool})

    assert "G21" in res["gcode"]
    assert "M3" in res["gcode"]
    assert res["preview"]["paths"], "nessun path generato"
    # il toolpath tagliato ha z negativa (taglio)
    pts = res["preview"]["paths"][0]["points"]
    assert any(p[2] < 0 for p in pts)


def test_preview_rapid_paths_consistent_with_gcode(tmp_path):
    """Preview dry run: ogni G0 emesso nel G-code ha il suo bordo nei rapid
    paths (single source of truth); i work paths conservano i punti precedenti
    con rapid: False esplicito; nessun laser_on nei job CNC."""
    import ezdxf

    from app.models import MachineProfile, Operation, OperationType, Tool

    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 10), (0, 10)], close=True)
    msp.add_lwpolyline([(20, 0), (30, 0), (30, 10), (20, 10)], close=True)
    dxf_path = tmp_path / "two_rects.dxf"
    doc.saveas(str(dxf_path))

    machine = MachineProfile(
        id="grbl", name="Grbl", brand="T", model="T", process="cnc",
        gcode_dialect="grbl", postprocessor="grbl_generic",
        spindle={"max_rpm": 10000},
    )
    tool = Tool(id="t1", name="e3", diameter=3.0, max_rpm=10000, feeds={"profile": 800})
    op = Operation(type=OperationType.PROFILE, tool_id="t1", depth=3.0)
    res = pipeline.generate(dxf_path, machine, [op], {tool.id: tool})

    paths = res["preview"]["paths"]
    work = [p for p in paths if p.get("rapid") is False]
    rapid = [p for p in paths if p.get("rapid") is True]
    assert len(work) == 2, "un work path per contorno"
    assert rapid, "almeno un path a vuoto (G0)"
    for p in work:
        assert p["type"] == "profile"
        assert "laser_on" not in p, "CNC: campo laser_on non emesso"
        assert all(z < 0 for (_x, _y, z) in p["points"]), "lavoro a z di taglio"
    for p in rapid:
        assert p["type"] == "rapid"
    # Punti del contorno di lavoro invariati (offset raggio 1.5 + closing).
    contour1 = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    offset1 = pipeline.offset_contour(contour1, 1.5)
    expect = [[round(x, 3), round(y, 3), -3.0] for (x, y) in offset1 + [offset1[0]]]
    assert work[0]["points"] == expect
    # Coerenza: numero di G0 nel G-code == numero di bordi nei rapid paths.
    n_g0 = sum(1 for l in res["gcode"].splitlines() if l.split() and l.split()[0] == "G0")
    assert n_g0 == 4, "attesi 4 G0 (2x entry+retract), trovati %d" % n_g0
    assert sum(len(p["points"]) - 1 for p in rapid) == n_g0, "ogni G0 deve avere il suo bordo"


def test_polyline_classica_equivalente_a_lwpolyline(tmp_path):
    """Regressione barrante: una POLYLINE classica (pre-R2000) chiusa deve
    produrre i medesimi contorni (stessi punti, stesso ordine, stessa
    chiusura) di un LWPOLYLINE equivalente, quindi anche lo stesso G-code.
    Prima della fix: AttributeError "'Polyline' object has no attribute
    'get_points'".
    """
    import ezdxf

    from app.models import MachineProfile, Operation, OperationType, Tool

    # Rettangolo 10x5 come LWPOLYLINE (4 punti, chiuso via flag).
    doc_lw = ezdxf.new()
    msp = doc_lw.modelspace()
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 5), (0, 5)], close=True)
    p_lw = tmp_path / "rect_lw.dxf"
    doc_lw.saveas(str(p_lw))

    # Geometria identica come POLYLINE classica (4 VERTEX, chiuso via flag 70).
    doc_pl = ezdxf.new()
    msp = doc_pl.modelspace()
    msp.add_polyline2d([(0, 0), (10, 0), (10, 5), (0, 5)], close=True)
    p_pl = tmp_path / "rect_pl.dxf"
    doc_pl.saveas(str(p_pl))

    c_lw = pipeline.load_contours(p_lw)
    c_pl = pipeline.load_contours(p_pl)
    assert c_pl == [[(0.0, 0.0), (10.0, 0.0), (10.0, 5.0), (0.0, 5.0)]], c_pl
    assert c_pl == c_lw, "POLYLINE classica deve essere identica a LWPOLYLINE"

    # Equivalenza completa: stesso toolpath -> stesso G-code.
    machine = MachineProfile(
        id="mk", name="Makera", brand="Makera", model="Z1 Pro", process="cnc",
        gcode_dialect="smoothieware", postprocessor="makera_smoothieware",
        air_assist=True, spindle={"max_rpm": 12000},
    )
    tool = Tool(id="t1", name="e3", diameter=3.0, max_rpm=12000, feeds={"profile": 1000})
    op = Operation(type=OperationType.PROFILE, tool_id="t1", depth=3.0)
    g_lw = pipeline.generate(p_lw, machine, [op], {tool.id: tool})["gcode"]
    g_pl = pipeline.generate(p_pl, machine, [op], {tool.id: tool})["gcode"]
    assert g_pl == g_lw, "stesso G-code per geometria identica"
    assert g_pl.count("M30") == 1


def test_polyline_classica_aperta_coerente_comportamento(tmp_path):
    """POLYLINE classica NON chiusa: l'estrazione restituisce i vertici in
    ordine grezzo (come per LWPOLYLINE aperte). Una linea aperta non e' una
    forma da ritagliare: viene seguita sulla linea (niente chiusura forzata,
    niente offset) e la preview avvisa.
    """
    import ezdxf

    from app.models import MachineProfile, Operation, OperationType, Tool

    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_polyline2d([(0, 0), (5, 0), (5, 5)], close=False)
    p_pl = tmp_path / "open_pl.dxf"
    doc.saveas(str(p_pl))

    c = pipeline.load_contours(p_pl)
    assert c == [[(0.0, 0.0), (5.0, 0.0), (5.0, 5.0)]], c

    machine = MachineProfile(
        id="grbl", name="Grbl", brand="T", model="T", process="cnc",
        gcode_dialect="grbl", postprocessor="grbl_generic",
        spindle={"max_rpm": 10000},
    )
    tool = Tool(id="t1", name="e3", diameter=3.0, max_rpm=10000, feeds={"profile": 800})
    op = Operation(type=OperationType.PROFILE, tool_id="t1", depth=3.0)
    res = pipeline.generate(p_pl, machine, [op], {tool.id: tool})
    work = [p for p in res["preview"]["paths"] if p.get("rapid") is False]
    assert len(work) == 1, "un work path per contorno"
    pts = work[0]["points"]
    assert [p[:2] for p in pts] == [[0.0, 0.0], [5.0, 0.0], [5.0, 5.0]], "sulla linea"
    assert any("aperta" in w for w in res["preview"]["warnings"])


def test_polyline_bulge_stessa_semantica_di_lwp(tmp_path):
    """Bulge: stessa semantica su LWPOLYLINE e POLYLINE classica. Dal
    2026-12-14 l'arco diventa una curva vera (prima era ignorato e i vertici
    erano uniti a corde). Nota DXF: bulge=1 e' un semicerchio, qui da
    (10,10) a (0,10) che sporge in alto fino a y=15.
    """
    import ezdxf

    # LWP con bulge sul 3o vertice (format xyb: x, y, bulge).
    doc_lw = ezdxf.new()
    msp = doc_lw.modelspace()
    msp.add_lwpolyline([(0, 0, 0), (10, 0, 0), (10, 10, 1.0), (0, 10, 0)],
                       format="xyb", close=True)
    p_lw = tmp_path / "arc_lw.dxf"
    doc_lw.saveas(str(p_lw))

    # POLYLINE classica identica con bulge=1 sul medesimo vertice.
    doc_pl = ezdxf.new()
    msp = doc_pl.modelspace()
    pl = msp.add_polyline2d([(0, 0), (10, 0), (10, 10), (0, 10)], close=True)
    list(pl.vertices)[2].dxf.bulge = 1.0
    p_pl = tmp_path / "arc_pl.dxf"
    doc_pl.saveas(str(p_pl))

    c_lw = pipeline.load_contours(p_lw)
    c_pl = pipeline.load_contours(p_pl)
    assert len(c_lw) == 1 and len(c_pl) == 1
    assert len(c_pl[0]) == len(c_lw[0]) > 10
    assert all(math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-6 for a, b in zip(c_pl[0], c_lw[0]))
    assert abs(max(y for _, y in c_lw[0]) - 15.0) < 0.06
    assert abs(abs(pipeline._signed_area(c_lw[0])) - (100 + math.pi * 25 / 2)) < 0.5


# ---------------------------------------------------------------------------
# CNC guidata (2026-11-01): fori, linee unite, passate, incisione, fori a
# punta, origine, avvisi.
# ---------------------------------------------------------------------------


def _grbl_machine(**over):
    from app.models import MachineProfile

    data = dict(
        id="grbl", name="Grbl", brand="T", model="T", process="cnc",
        gcode_dialect="grbl", postprocessor="grbl_generic",
        spindle={"max_rpm": 10000}, bed={"x": 300, "y": 180, "z": 60},
        limits={"max_feed": 3000},
    )
    data.update(over)
    return MachineProfile(**data)


def _plate_dxf(tmp_path, hole_r=5.0, origin=(0, 0)):
    """Piastra 60x40 con un foro tondo al centro."""
    import ezdxf

    ox, oy = origin
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(ox, oy), (ox + 60, oy), (ox + 60, oy + 40), (ox, oy + 40)], close=True)
    msp.add_circle((ox + 30, oy + 20), hole_r)
    p = tmp_path / "piastra.dxf"
    doc.saveas(str(p))
    return p


def _work_xy(res, kind="profile"):
    return [p["points"] for p in res["preview"]["paths"]
            if p.get("rapid") is False and p["type"] == kind]


def test_profile_piastra_esterno_fuori_foro_dentro(tmp_path):
    from app.models import Operation, OperationType, Tool

    tool = Tool(id="e3", name="Fresa 3", diameter=3.0, feeds={"profile": 800})
    op = Operation(type=OperationType.PROFILE, tool_id="e3", depth=3.0)
    res = pipeline.generate(_plate_dxf(tmp_path), _grbl_machine(), [op], {"e3": tool})
    outer, hole = _work_xy(res)
    xs = [p[0] for p in outer]
    ys = [p[1] for p in outer]
    # contorno esterno: a 1.5 mm FUORI dal pezzo su tutti i lati
    assert (min(xs), max(xs), min(ys), max(ys)) == (-1.5, 61.5, -1.5, 41.5)
    # foro r=5: il centro fresa gira a r=3.5 (DENTRO), il foro resta 10 mm
    radii = [math.hypot(p[0] - 30, p[1] - 20) for p in hole]
    assert all(math.isclose(r, 3.5, abs_tol=0.05) for r in radii)
    # disegno appoggiato a X0/Y0: la fresa esterna va a -1.5 -> avviso
    assert [w for w in res["preview"]["warnings"] if "coordinate negative" not in w] == []
    assert any("coordinate negative" in w for w in res["preview"]["warnings"])


def test_foro_piu_piccolo_della_fresa_saltato(tmp_path):
    from app.models import Operation, OperationType, Tool

    tool = Tool(id="e3", name="Fresa 3", diameter=3.0)
    op = Operation(type=OperationType.PROFILE, tool_id="e3", depth=3.0)
    res = pipeline.generate(_plate_dxf(tmp_path, hole_r=1.0), _grbl_machine(), [op], {"e3": tool})
    assert len(_work_xy(res)) == 1, "solo il contorno esterno"
    assert any("più piccoli della fresa" in w for w in res["preview"]["warnings"])


def test_linee_separate_unite_in_forma_chiusa(tmp_path):
    import ezdxf

    from app.models import Operation, OperationType, Tool

    doc = ezdxf.new()
    msp = doc.modelspace()
    # ordine e verso sparsi, come capita negli export CAD
    msp.add_line((20, 10), (20, 0))
    msp.add_line((0, 0), (20, 0))
    msp.add_line((0, 10), (0, 0))
    msp.add_line((20, 10), (0, 10))
    p = tmp_path / "linee.dxf"
    doc.saveas(str(p))
    shapes = pipeline.load_shapes(p)
    assert len(shapes) == 1 and shapes[0][1] is True
    tool = Tool(id="e3", name="Fresa 3", diameter=3.0)
    res = pipeline.generate(p, _grbl_machine(), [Operation(tool_id="e3", depth=2)], {"e3": tool})
    (outer,) = _work_xy(res)
    xs = [q[0] for q in outer]
    assert (min(xs), max(xs)) == (-1.5, 21.5)
    assert not any("aperta" in w for w in res["preview"]["warnings"])


def test_passate_multiple(tmp_path):
    from app.models import Operation, OperationType, Tool

    assert pipeline.depth_levels(3.0, 0) == [3.0]
    assert pipeline.depth_levels(3.0, 1.0) == [1.0, 2.0, 3.0]
    assert pipeline.depth_levels(3.2, 1.0) == [0.8, 1.6, 2.4, 3.2]
    tool = Tool(id="e3", name="Fresa 3", diameter=3.0)
    op = Operation(type=OperationType.PROFILE, tool_id="e3", depth=3.0, stepdown=1.0)
    res = pipeline.generate(_plate_dxf(tmp_path), _grbl_machine(), [op], {"e3": tool})
    plunges = [l for l in res["gcode"].splitlines() if l.startswith("G1 Z")]
    assert [l.split()[1] for l in plunges] == ["Z-1", "Z-2", "Z-3"] * 2


def test_incisione_e_fori(tmp_path):
    from app.models import Operation, OperationType, Tool

    tools = {
        "v": Tool(id="v", name="V-bit", type="vbit", diameter=1.0, feeds={"engrave": 1200}),
        "d": Tool(id="d", name="Punta 10", type="drill", diameter=10.0, feeds={"drill": 200}),
    }
    ops = [
        Operation(type=OperationType.ENGRAVE_2D, tool_id="v", depth=0.5),
        Operation(type=OperationType.DRILL, tool_id="d", depth=4.0, stepdown=2.0),
    ]
    res = pipeline.generate(_plate_dxf(tmp_path), _grbl_machine(), ops, tools)
    engr = _work_xy(res, "engrave_2d")
    assert len(engr) == 2 and all(p[2] == -0.5 for path in engr for p in path)
    gc = res["gcode"]
    assert "G0 X30 Y20 Z5" in gc                    # foro al centro del cerchio
    assert "G1 Z-2 F200" in gc and "G1 Z-4 F200" in gc   # beccate
    assert "CAMBIO UTENSILE MANUALE" in gc           # seconda operazione
    assert res["preview"]["warnings"] == []


def test_origine_angolo_e_avvisi(tmp_path):
    from app.models import Operation, OperationType, Tool

    tool = Tool(id="e3", name="Fresa 3", diameter=3.0, feeds={"profile": 5000})
    op = Operation(type=OperationType.PROFILE, tool_id="e3", depth=3.0)
    dxf = _plate_dxf(tmp_path, origin=(-100, -50))      # disegno in coordinate negative
    res = pipeline.generate(dxf, _grbl_machine(), [op], {"e3": tool})
    w = " | ".join(res["preview"]["warnings"])
    assert "coordinate negative" in w
    assert "ridotto a 3000" in w and "F5000" not in res["gcode"]

    res = pipeline.generate(dxf, _grbl_machine(), [op], {"e3": tool}, origin="bottom_left")
    b = res["preview"]["bounds"]
    assert (b["min_x"], b["min_y"]) == (1.0, 1.0)      # 1 mm dentro l'angolo
    assert res["preview"]["design_size"] == {"width": 60.0, "height": 40.0}
    assert not any("negative" in x for x in res["preview"]["warnings"])

    res = pipeline.generate(dxf, _grbl_machine(bed={"x": 50, "y": 50, "z": 60}), [op],
                            {"e3": tool}, origin="bottom_left",
                            material={"name": "PVC 3mm", "thickness": 1.0, "safe": False,
                                      "notes": "vietato laser"})
    w = " | ".join(res["preview"]["warnings"])
    assert "esce dall'area" in w and "NON sicuro" in w and "fresare il piano" in w


def test_svg_in_millimetri_con_y_in_alto(tmp_path):
    svg = tmp_path / "q.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" '
        'viewBox="0 0 200 100"><path d="M 20 20 L 60 20 L 60 40 L 20 40 Z"/></svg>',
        encoding="utf-8",
    )
    (pts, closed), = pipeline.load_shapes(svg)
    assert closed
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    # viewBox 200 unita' = 100 mm -> scala 0.5; Y ribaltata (altezza 50 mm)
    assert math.isclose(min(xs), 10) and math.isclose(max(xs), 30)
    assert math.isclose(min(ys), 30) and math.isclose(max(ys), 40)


def test_colori_linee_separano_taglio_e_incisione(tmp_path):
    """Convenzione dei software laser: rosso = taglio, blu = incisione,
    altri colori = tutte le operazioni (SVG stroke/style, DXF colore o
    nome del layer)."""
    import ezdxf

    from app.models import Operation, OperationType, Tool

    svg = tmp_path / "c.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="30mm" viewBox="0 0 60 30">'
        '<path d="M 0 0 L 60 0 L 60 30 L 0 30 Z" stroke="#ff0000" fill="none"/>'
        '<path d="M 30 5 L 40 25 L 20 25 Z" style="fill:none;stroke:rgb(0,0,255)"/>'
        '<path d="M 5 5 L 10 5 L 10 10 L 5 10 Z" stroke="black" fill="none"/>'
        '</svg>', encoding="utf-8")
    assert [pipeline.role_of(s) for s in pipeline.load_shapes(svg)] == ["cut", "engrave", None]

    tools = {"e": Tool(id="e", name="Fresa", diameter=1.0), "v": Tool(id="v", name="V", type="vbit", diameter=1.0)}
    ops = [Operation(type=OperationType.ENGRAVE_2D, tool_id="v", depth=0.5),
           Operation(type=OperationType.PROFILE, tool_id="e", depth=3)]
    res = pipeline.generate(svg, _grbl_machine(), ops, tools, origin="bottom_left")
    assert len(_work_xy(res, "engrave_2d")) == 2     # triangolo blu + quadratino nero
    assert len(_work_xy(res, "profile")) == 2        # contorno rosso + quadratino nero
    assert res["preview"]["warnings"] == []

    doc = ezdxf.new()
    doc.layers.add("TAGLIO")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 10)], close=True, dxfattribs={"layer": "TAGLIO"})
    msp.add_lwpolyline([(20, 0), (30, 0), (30, 10)], close=True, dxfattribs={"color": 5})
    msp.add_lwpolyline([(40, 0), (50, 0), (50, 10)], close=True)
    p = tmp_path / "c.dxf"
    doc.saveas(str(p))
    assert [pipeline.role_of(s) for s in pipeline.load_shapes(p)] == ["cut", "engrave", None]


def test_svg_silent_scale_warning(tmp_path):
    # SVG senza unita' mm (width/height in px) + viewBox: la scala
    # implicita 96 DPI e' applicata in load_shapes e segnalata in
    # preview.warnings da generate (prima era un silenzio totale).
    from app.models import Operation, OperationType, Tool

    svg = tmp_path / "no_mm.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="2400" height="1440" '
        'viewBox="0 0 100 60">'
        '<path d="M 10 10 L 40 10 L 40 30 L 10 30 Z" fill="none" '
        'stroke="black"/></svg>',
        encoding="utf-8",
    )
    tools = {"e": Tool(id="e", name="Fresa", diameter=1.0)}
    ops = [Operation(type=OperationType.PROFILE, tool_id="e", depth=3.0)]
    res = pipeline.generate(svg, _grbl_machine(), ops, tools)
    assert any("scala" in w for w in res["preview"]["warnings"])


def test_dxf_polilinea_con_archi_diventa_curva(tmp_path):
    """Rettangolo 40x20 con gli angoli arrotondati (raggio 5) come
    polilinea con bulge, sia LWPOLYLINE sia POLYLINE classica: gli archi
    diventano curve vere (prima erano tratti dritti di sbieco)."""
    import ezdxf

    r = 5.0
    b = math.tan(math.radians(90) / 4)  # bulge di un quarto di cerchio
    # (x, y, start_width, end_width, bulge): l'arco parte dal vertice col bulge
    pts = [(r, 0, 0, 0, 0), (40 - r, 0, 0, 0, b), (40, r, 0, 0, 0), (40, 20 - r, 0, 0, b),
           (40 - r, 20, 0, 0, 0), (r, 20, 0, 0, b), (0, 20 - r, 0, 0, 0), (0, r, 0, 0, b)]
    doc = ezdxf.new()
    doc.modelspace().add_lwpolyline(pts, format="xyseb", close=True)
    p_lw = tmp_path / "tondo_lw.dxf"
    doc.saveas(str(p_lw))
    doc = ezdxf.new()
    pl = doc.modelspace().add_polyline2d([(x, y) for x, y, *_ in pts], close=True)
    for v, (*_, bb) in zip(pl.vertices, pts):
        v.dxf.bulge = bb
    p_pl = tmp_path / "tondo_pl.dxf"
    doc.saveas(str(p_pl))

    area_vera = 40 * 20 - (4 - math.pi) * r * r
    for p in (p_lw, p_pl):
        shapes = pipeline.load_shapes(p)
        assert len(shapes) == 1 and shapes[0][1], p.name
        poly = shapes[0][0]
        assert len(poly) > 20  # gli angoli hanno tanti punti
        assert abs(abs(pipeline._signed_area(poly)) - area_vera) < 0.5, p.name
        # ogni punto d'angolo sta sul cerchio di raggio 5 (entro 0.05 mm)
        for cx, cy in ((r, r), (40 - r, r), (40 - r, 20 - r), (r, 20 - r)):
            near = [q for q in poly if abs(q[0] - cx) < r and abs(q[1] - cy) < r
                    and (q[0] - cx) * (cx - 20) >= 0 and (q[1] - cy) * (cy - 10) >= 0]
            assert near and all(abs(math.hypot(q[0] - cx, q[1] - cy) - r) < 0.06 for q in near)

    # senza bulge resta tutto come prima (stessi vertici)
    doc = ezdxf.new()
    doc.modelspace().add_lwpolyline([(0, 0), (10, 0), (10, 5)], close=True)
    p = tmp_path / "tri.dxf"
    doc.saveas(str(p))
    assert pipeline.load_contours(p) == [[(0.0, 0.0), (10.0, 0.0), (10.0, 5.0)]]
