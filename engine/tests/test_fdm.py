"""Test FDM (fase 3): parser G-code, ricerca OrcaSlicer, template CLI.

Si esegue da engine/ con:  python -m pytest tests -q
(Stile e convenzioni come tests/test_pipeline.py - CNC.)

parse_gcode legge il G-code dal PERCORSO del file (in streaming).
Il test E2E (generate con OrcaSlicer reale) gira solo se ORCASLICER_PATH
punta a un eseguibile valido: con lo slicer assente il comportamento e'
job status="error" (path coperta dai test qui sotto, senza skip).
"""

import os
import re
import struct
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod
from app.models import MachineProfile
from app.services.fdm import pipeline, slicer
from app.services.fdm.slicer import FdmSlicerError, find_slicer, run_slicer


def _machine(**kw):
    base = dict(id="fdm_test", name="Test FDM", brand="Test", model="T", process="fdm")
    base.update(kw)
    return MachineProfile(**base)


def _write_gcode(tmp_path, text: str, name: str = "gcode.gcode") -> Path:
    """Scrive il testo G-code in un file (parse_gcode legge da percorso)."""
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# Parser G-code
# ---------------------------------------------------------------------------

SAMPLE_GCODE = """; G-code test stile Marlin, M83 (E relativa)
M83
G21
G90
T0
G28
G1 X0 Y0 Z0.2 F6000
G1 X10 Y0 Z0.2 E0.5 F2000
G0 X20 Y10 Z0.2
G1 X20 Y20 Z0.2 E1.0
G1 X10 Y10 Z0.4 E0.5
G1 X0 Y0 Z0.4 E0.5
M104 S200
M109
"""


def test_parse_gcode_layers_and_travel(tmp_path):
    """Layer da cambio Z, travel (G0) vs estrusione (G1+E), tempo stimo."""
    res = pipeline.parse_gcode(_write_gcode(tmp_path, SAMPLE_GCODE),
                               machine_id="fdm_test")
    assert res["unit"] == "mm"
    assert res["machine_id"] == "fdm_test"
    assert res["layers"] == [0.2, 0.4]
    extr = [p for p in res["paths"] if not p["rapid"]]
    trav = [p for p in res["paths"] if p["rapid"]]
    assert len(extr) >= 2
    assert len(trav) >= 1
    for p in res["paths"]:
        assert p["type"] == "fdm"
        assert p["tool"] == "T0"
        assert len(p["points"]) >= 2
    assert res["est_time_min"] > 0
    # Bounds = footprint dei soli punti di lavoro (stessa forma di
    # cnc/laser): nel sample i travel e l'home (0,0) coincidono col
    # bordo del pezzo, quindi il valore e' identico a prima del fix.
    assert res["bounds"] == {"min_x": 0.0, "min_y": 0.0, "max_x": 20.0,
                             "max_y": 20.0, "width": 20.0, "height": 20.0}


def test_parse_gcode_aux_features_excluded_from_bounds(tmp_path):
    """Torre di spurgo / skirt / linee di avvio (;TYPE: dello slicer) sono
    path aux=True e NON entrano in bounds e layers (il pezzo e' 100..120)."""
    g = tmp_path / "aux.gcode"
    g.write_text("\n".join([
        "G90", "M83",
        ";TYPE:Custom",
        "G1 X5 Y5 Z0.2 F3000", "G1 X60 Y5 E5",       # linea di pulizia
        ";TYPE:Skirt",
        "G1 X95 Y95", "G1 X125 Y95 E1",
        ";TYPE:Outer wall",
        "G1 X100 Y100", "G1 X120 Y100 E1", "G1 X120 Y120 E1",
        ";TYPE:Prime tower",
        "G1 X200 Y200", "G1 X210 Y200 E1",
        "G1 Z15", "G1 X212 Y200 E1",                  # spurgo a quota alta
        ";TYPE:Outer wall",
        "G1 X100 Y100 Z0.4", "G1 X120 Y100 E1",
    ]) + "\n", encoding="utf-8")
    res = pipeline.parse_gcode(g)
    assert res["bounds"] == {"min_x": 100.0, "min_y": 100.0, "max_x": 120.0,
                             "max_y": 120.0, "width": 20.0, "height": 20.0}
    assert res["layers"] == [0.2, 0.4]
    aux = [p for p in res["paths"] if p.get("aux")]
    assert aux and all(not p["rapid"] for p in aux)
    assert all("aux" not in p for p in res["paths"] if p["rapid"])


def test_parse_gcode_only_aux_falls_back(tmp_path):
    g = tmp_path / "onlyaux.gcode"
    g.write_text(";TYPE:Custom\nG1 X0 Y0 Z0.2\nG1 X10 Y0 E1\n", encoding="utf-8")
    res = pipeline.parse_gcode(g)
    assert res["bounds"]["width"] == 10.0 and res["layers"] == [0.2]


def test_parse_gcode_bounds_work_points_only(tmp_path):
    """Bounds = footprint della PARTE (punti di lavoro/deposizione), NON
    la span dall'origine: il pezzo e' piazzato lontano dall'origine
    (105..115) e il G-code parte dall'home (0,0) con un travel verso il
    pezzo. I travel e l'home non entrano nei bounds: il risultato e'
    l'ingombro reale del pezzo (10x10), non 0..115."""
    gcode = """M83
G21
G90
T0
G0 X105 Y105 Z0.2
G1 X115 Y105 Z0.2 E1.0
G1 X115 Y115 Z0.2 E1.0
G0 X105 Y115 Z0.2
G1 X105 Y105 Z0.2 E1.0
"""
    res = pipeline.parse_gcode(_write_gcode(tmp_path, gcode),
                               machine_id="wonly")
    assert res["bounds"] == {"min_x": 105.0, "min_y": 105.0,
                             "max_x": 115.0, "max_y": 115.0,
                             "width": 10.0, "height": 10.0}


def test_parse_gcode_leading_dot_decimals(tmp_path):
    """Regressione leading dot: OrcaSlicer scrive "Z.4"/"E.8" (decimale
    senza cifra intera) per i valori < 1.0; il parser li deve accettare:
    il layer 0.4 compare e il tratto con E.8 e' estrusione (rapid=False).
    """
    gcode = """M83
G21
G90
T0
G1 X0 Y0 Z.4 F6000
G1 X10 Y0 Z.4 E.8 F2000
"""
    res = pipeline.parse_gcode(_write_gcode(tmp_path, gcode), machine_id="dot")
    assert 0.4 in res["layers"]
    extr = [p for p in res["paths"] if not p["rapid"]]
    assert extr, "il tratto con E.8 deve essere estrusione (rapid=False)"
    assert extr[0]["points"][-1] == [10.0, 0.0, 0.4]


def test_parse_gcode_m204_tool_not_contaminated(tmp_path):
    """Regressione: l'header OrcaSlicer "M204 P1500 R1500 T1500" contiene
    il token T1500 (tempi di movimento), ma non e' un cambio utensile: il
    tool resta T0 (cambio utensile vero = riga tipo "T0" da sola, senza
    token G o M); paths e layers restano coerenti.
    """
    gcode = """M83
G21
G90
T0
M204 P1500 R1500 T1500
G1 X0 Y0 Z0.2 F6000
G1 X10 Y0 Z0.2 E1.0 F2000
G0 X20 Y0 Z0.2
G1 X20 Y10 Z0.4 E1.0 F2000
"""
    res = pipeline.parse_gcode(_write_gcode(tmp_path, gcode), machine_id="m204")
    assert res["paths"], "il G-code deve produrre paths"
    tools = {p["tool"] for p in res["paths"]}
    assert tools == {"T0"}, f"tutte le paths devono avere tool T0, trovato {tools}"
    assert res["layers"] == [0.2, 0.4]


def test_parse_gcode_m82_retract_is_travel(tmp_path):
    """M82 (E assoluta): un valore E in calo e' un retract -> travel."""
    gcode = """M82
G21
G90
T0
G1 X0 Y0 Z0.2 E0 F6000
G1 X10 Y0 Z0.2 E1.0 F2000
G1 X15 Y0 Z0.2 E0.5
"""
    res = pipeline.parse_gcode(_write_gcode(tmp_path, gcode), machine_id="m82")
    extr = [p for p in res["paths"] if not p["rapid"]]
    trav = [p for p in res["paths"] if p["rapid"]]
    assert len(extr) == 1
    assert extr[0]["points"] == [[0.0, 0.0, 0.2], [10.0, 0.0, 0.2]]
    assert len(trav) == 2   # spostamento iniziale + retract
    assert trav[1]["points"] == [[10.0, 0.0, 0.2], [15.0, 0.0, 0.2]]


def test_parse_gcode_empty(tmp_path):
    res = pipeline.parse_gcode(_write_gcode(tmp_path, "; nessun movimento"),
                               machine_id="empty")
    assert res["paths"] == []
    assert res["layers"] == []
    assert res["est_time_min"] == 0
    assert res["bounds"] is None   # nessun punto: mai NaN


def test_parse_gcode_g92_e0_between_layers(tmp_path):
    """G92 E0 tra i layer (layer_change_gcode di OrcaSlicer): aggiorna
    e_abs senza essere un movimento, cosi' il primo tratto estruso del
    layer 2 resta estrusione (rapid=False) e non travel."""
    gcode = """M82
G21
G90
T0
G1 X0 Y0 Z0.2 E0 F6000
G1 X10 Y0 Z0.2 E5.0 F2000
G92 E0
G1 X5 Y0 Z0.4 E1.0 F2000
"""
    res = pipeline.parse_gcode(_write_gcode(tmp_path, gcode), machine_id="g92")
    assert res["layers"] == [0.2, 0.4]
    extr = [p for p in res["paths"] if not p["rapid"]]
    assert len(extr) == 2
    # il primo segmento estruso del layer 2 e' presente come estrusione
    assert any([5.0, 0.0, 0.4] in p["points"] for p in extr)


def test_parse_gcode_g91_relative_then_g90(tmp_path):
    """G91 (coordinate relative) + G90: il blocco G91 viene accumulato
    (x=10 -> x=20) e dopo il ritorno in G90 le coordinate sono assolute."""
    gcode = """M82
G21
G90
T0
G1 X0 Y0 Z0.2 F6000
G1 X10 Y0 Z0.2 E1.0 F2000
G91
G1 X10 Y0 Z0
G90
G1 X5 Y0 Z0.4 E2.0 F2000
"""
    res = pipeline.parse_gcode(_write_gcode(tmp_path, gcode), machine_id="g91")
    assert res["layers"] == [0.2, 0.4]
    extr = [p for p in res["paths"] if not p["rapid"]]
    trav = [p for p in res["paths"] if p["rapid"]]
    # estrusione layer 1: (0,0) -> (10,0)
    assert extr[0]["points"] == [[0.0, 0.0, 0.2], [10.0, 0.0, 0.2]]
    # il tratto relativo G91 X10 e' accumulato: il travel arriva a x=20
    assert [20.0, 0.0, 0.2] in trav[1]["points"]
    # dopo G90 le coordinate tornano assolute: layer 2 a (5,0)
    assert extr[1]["points"][-1] == [5.0, 0.0, 0.4]


def test_parse_gcode_g91_missing_axes_no_doubling(tmp_path):
    """Regressione A1 Mini (Bambu): start-gcode reale = home assolute
    (G0 X85 Y185 / G0 Z-1.01) + G91 + 20 move relativi (10 archi G2
    wipe + 10 linee zigzag) che omettono Y e Z. Asse mancante in G91 =
    offset 0, NON la posizione corrente: Y resta esatto 185 (mai
    185*2^n), Z resta -1.01, X avanza solo dei delta dichiarati.
    (Prima del fix: new = cur + cur per ogni asse mancante, composto a
    ogni move -> Y ~ 192M mm e Z ~ -1.059.061, preview sub-pixel.)"""
    gcode = """M83
G21
G90
T0
G0 X85 Y185
G0 Z-1.01
G91
G2 X5 F6000
G1 X-4
G2 X-4 F6000
G1 X4
G2 X5 F6000
G1 X-5
G2 X-5 F6000
G1 X5
G2 X4 F6000
G1 X-4
G2 X-5 F6000
G1 X5
G2 X5 F6000
G1 X-4
G2 X-4 F6000
G1 X4
G2 X5 F6000
G1 X-5
G2 X-5 F6000
G1 X4
"""
    res = pipeline.parse_gcode(_write_gcode(tmp_path, gcode),
                               machine_id="a1mini_g91")
    pts = [pt for p in res["paths"] for pt in p["points"]]
    # Il blocco relativo sta a z = -1.01: G0 Z + 20 move (l'home Y185
    # e il pt0 del path precedente restano a z = 0).
    rel = [pt for pt in pts if pt[2] == -1.01]
    assert len(rel) == 21
    # Y non si muove MAI (ogni move lo omette): esatto 185.0 in ogni
    # punto, mai 185*2^n; Z resta -1.01, mai -1.01*2^n.
    assert all(pt[1] == 185.0 for pt in rel), \
        f"Y deve restare 185.0 (mai 185*2^n): {rel[:4]}"
    assert all(pt[2] == -1.01 for pt in rel)
    # X: home 85 + solo i delta dichiarati; l'arco G2 e' modellato come
    # spostamento al suo estremo (comportamento esistente del parser).
    assert [pt[0] for pt in rel] == [
        85.0,
        90.0, 86.0, 82.0, 86.0, 91.0, 86.0, 81.0, 86.0,
        90.0, 86.0, 81.0, 86.0, 91.0, 87.0, 83.0, 87.0,
        92.0, 87.0, 82.0, 86.0,
    ]
    # Anti-esplosione: nessun punto oltre il bed A1 Mini (180x180); con
    # il bug Y/Z raddoppiavano a ogni move (valori ~ 192.000.000).
    assert max(abs(v) for pt in pts for v in pt) < 200


# ---------------------------------------------------------------------------
# Ricerca OrcaSlicer e template CLI
# ---------------------------------------------------------------------------

def _no_slicer(monkeypatch):
    """Nessuno slicer, nemmeno quello vero in Applicazioni (Mac)."""
    monkeypatch.delenv("ORCASLICER_PATH", raising=False)
    monkeypatch.setattr(slicer, "_mac_candidates", lambda *a: [])


def test_find_slicer_missing(monkeypatch, tmp_path):
    _no_slicer(monkeypatch)
    machine = _machine(slicer={"executable": "FabCompass-Slicer-NonEsistente",
                               "env": "ORCASLICER_PATH",
                               "search_paths": [str(tmp_path / "nessuno")]})
    assert find_slicer(machine) is None


def test_find_slicer_env(monkeypatch, tmp_path):
    fake = tmp_path / "OrcaSlicer"
    fake.write_text("fake", encoding="utf-8")
    monkeypatch.setenv("ORCASLICER_PATH", str(tmp_path))
    machine = _machine(slicer={"executable": "OrcaSlicer"})
    assert find_slicer(machine) == str(fake)


def test_find_slicer_env_points_to_exe(monkeypatch, tmp_path):
    """Regressione: l'env punta direttamente all'eseguibile (path all'exe)."""
    fake = tmp_path / "falso.exe"
    fake.write_text("fake", encoding="utf-8")
    monkeypatch.setenv("ORCASLICER_TEST", str(fake))
    machine = _machine(slicer={"executable": "OrcaSlicer",
                               "env": "ORCASLICER_TEST"})
    assert find_slicer(machine) == str(fake)


def test_run_slicer_missing_raises(monkeypatch, tmp_path):
    """Slicer assente -> FdmSlicerError col messaggio standard (mai 500)."""
    _no_slicer(monkeypatch)
    machine = _machine(slicer={"executable": "FabCompass-Slicer-NonEsistente",
                               "search_paths": [str(tmp_path)]})
    with pytest.raises(FdmSlicerError, match="OrcaSlicer non trovato"):
        run_slicer(machine, tmp_path / "x.stl", tmp_path / "job")


def test_build_cli_args_default():
    machine = _machine()
    args = slicer.build_cli_args(machine, "in.stl", "out", "dat", "mj.json", "pj.json")
    assert args[:5] == ["--datadir", "dat", "--load-settings", "mj.json;pj.json", "--slice"]
    assert args[-3:] == ["--outputdir", "out", "in.stl"]


def test_build_cli_args_input_with_token_not_resubstituted(tmp_path):
    """Single-pass: un path di input che contiene un token placeholder
    (es. x{output}y.stl) resta letterale: il token nel nome NON viene
    ri-sostituito e gli altri argomenti restano intatti."""
    machine = _machine()
    inp = str(tmp_path / "x{output}y.stl")
    args = slicer.build_cli_args(machine, inp, "C:/out", "C:/dat",
                                 "C:/mj.json", "C:/pj.json")
    assert args[-1] == inp
    assert args[:5] == ["--datadir", "C:/dat",
                        "--load-settings", "C:/mj.json;C:/pj.json",
                        "--slice"]
    assert args[-3:-1] == ["--outputdir", "C:/out"]


def test_select_gcode_single(tmp_path):
    """Un solo .gcode -> il path di quel file."""
    f = tmp_path / "plate_1.gcode"
    f.write_text("G1 X0", encoding="utf-8")
    assert slicer._select_gcode(tmp_path) == str(f)


def test_select_gcode_multi_plate_raises(tmp_path):
    """Piu' plates -> FdmSlicerError che elenca i nomi delle plates."""
    (tmp_path / "plate_1.gcode").write_text("x", encoding="utf-8")
    (tmp_path / "plate_2.gcode").write_text("x", encoding="utf-8")
    with pytest.raises(FdmSlicerError,
                       match="plates \\(plate_1.gcode, plate_2.gcode\\)"):
        slicer._select_gcode(tmp_path)


def test_select_gcode_natural_order(tmp_path):
    """Ordine naturale sul numero di plate: plate_2 prima di plate_10
    (l'ordinamento lessicografico farebbe l'opposto)."""
    (tmp_path / "plate_10.gcode").write_text("x", encoding="utf-8")
    (tmp_path / "plate_2.gcode").write_text("x", encoding="utf-8")
    with pytest.raises(FdmSlicerError, match="plate_2.gcode, plate_10.gcode"):
        slicer._select_gcode(tmp_path)


def test_select_gcode_missing_raises(tmp_path):
    """Nessun .gcode -> FdmSlicerError 'non ha prodotto .gcode'."""
    with pytest.raises(FdmSlicerError, match="non ha prodotto"):
        slicer._select_gcode(tmp_path)


def test_machine_preset_from_profile():
    machine = _machine(bed={"x": 235, "y": 235, "z": 300}, nozzle={"diameter": 0.4})
    p = slicer._machine_preset(machine)
    assert p["type"] == "machine"
    assert p["printable_area"] == ["0x0", "235x0", "235x235", "0x235"]
    assert p["printable_height"] == "300"
    assert p["nozzle_diameter"] == ["0.4"]


# ---------------------------------------------------------------------------
# STL binary: rilevazione e conversione in ASCII (OrcaSlicer CLI v2.4.2
# non carica i STL binary: exit -14; molti file 3D reali sono binary)
# ---------------------------------------------------------------------------

def test_is_binary_stl_detection(tmp_path):
    """Rilevazione: il cubo in STL BINARY e' rilevato come binary; lo
    STL ASCII di controllo (stessa geometria) resta ASCII."""
    assert slicer.is_binary_stl(_cube_stl_binary(tmp_path, "c.bin.stl"))
    assert not slicer.is_binary_stl(_cube_stl(tmp_path, "c.ascii.stl"))


def test_is_binary_stl_corrupted_not_detected(tmp_path):
    """File corrotto (troncato: dimensione incoerente con i n_facet
    dichiarati) -> NON binary: passa invariato a OrcaSlicer, come prima
    del fix (niente conversione, nessun crash)."""
    full = _cube_stl_binary(tmp_path, "c.full.stl").read_bytes()
    cut = tmp_path / "c.cut.stl"
    cut.write_bytes(full[: 84 + 50 * 7])  # dichiarate 12 facet, scritte 7
    assert not slicer.is_binary_stl(cut)


def test_convert_binary_stl_to_ascii(tmp_path):
    """Conversione binary -> ASCII: 12 'facet normal', 36 vertici con le
    coordinate attese del cubo (0 o 10 mm, tolerance float32) e
    solid/endsolid coerenti."""
    src = _cube_stl_binary(tmp_path, "c.bin.stl")
    dst = tmp_path / "job" / "c_ascii.stl"
    out = slicer.convert_binary_stl_to_ascii(src, dst)
    assert out == dst
    text = dst.read_text(encoding="utf-8")
    assert text.count("facet normal") == 12
    assert text.count("outer loop") == 12
    assert text.count("endfacet") == 12
    assert text.startswith("solid orcaforge_converted")
    assert text.rstrip().endswith("endsolid orcaforge_converted")
    verts = re.findall(
        r"vertex\s+(-?[\d.]+(?:[eE][+-]?\d+)?)\s+(-?[\d.]+(?:[eE][+-]?\d+)?)\s+(-?[\d.]+(?:[eE][+-]?\d+)?)",
        text,
    )
    assert len(verts) == 36
    # Ogni coordinate del cubo e' 0 o 10 (esatte in float32; tolerance
    # 1e-5 per il percorso float32 -> testo -> float64).
    for x, y, z in verts:
        for c in (float(x), float(y), float(z)):
            assert min(abs(c - 0.0), abs(c - 10.0)) <= 1e-5


def test_signed_return_code_normalization():
    """Exit code unsigned Windows -> firmato 32-bit (rc > 2**31 ->
    rc -= 2**32): cosi' i codici noti trovano la mappa dei messaggi."""
    assert slicer._signed_return_code(4294967282) == -14
    assert slicer._signed_return_code(4294967279) == -17
    assert slicer._signed_return_code(0) == 0
    assert slicer._signed_return_code(-14) == -14


# ---------------------------------------------------------------------------
# E2E (solo se OrcaSlicer e' disponibile via ORCASLICER_PATH)
# ---------------------------------------------------------------------------

ORCA = os.environ.get("ORCASLICER_PATH", "")
needs_slicer = pytest.mark.skipif(
    not (ORCA and os.path.exists(ORCA)),
    reason="OrcaSlicer assente (impostare ORCASLICER_PATH per il test E2E)",
)


# Le 12 facet del cubo 10x10x10 (3 vertici per facet, in mm): condivise
# dal cubo ASCII e da quello binary dei test (stessa geometria).
_CUBE_FACES = [
    ((0, 0, 0), (10, 0, 0), (10, 10, 0)),
    ((0, 0, 0), (10, 10, 0), (0, 10, 0)),
    ((0, 0, 10), (10, 0, 10), (10, 10, 10)),
    ((0, 0, 10), (10, 10, 10), (0, 10, 10)),
    ((0, 0, 0), (10, 0, 0), (10, 0, 10)),
    ((0, 0, 0), (10, 0, 10), (0, 0, 10)),
    ((0, 10, 0), (10, 10, 0), (10, 10, 10)),
    ((0, 10, 0), (10, 10, 10), (0, 10, 10)),
    ((0, 0, 0), (0, 10, 0), (0, 10, 10)),
    ((0, 0, 0), (0, 10, 10), (0, 0, 10)),
    ((10, 0, 0), (10, 10, 0), (10, 10, 10)),
    ((10, 0, 0), (10, 10, 10), (10, 0, 10)),
]


def _cube_stl(tmp_path, name="cube.stl"):
    """Cubo 10x10x10 (ASCII STL), stessa costruzione dei test OrcaSlicer."""
    lines = ["solid box"]
    for a, b, c in _CUBE_FACES:
        lines += [
            "  facet normal 0 0 0",
            "    outer loop",
            f"      vertex {a[0]} {a[1]} {a[2]}",
            f"      vertex {b[0]} {b[1]} {b[2]}",
            f"      vertex {c[0]} {c[1]} {c[2]}",
            "    endloop",
            "  endfacet",
        ]
    lines.append("endsolid box")
    p = tmp_path / name
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def _cube_stl_binary(tmp_path, name="cube_bin.stl"):
    """Cubo 10x10x10 in STL BINARY (stessa geometria del cubo ASCII):
    80-byte header + uint32 LE n_facets + 12 facet da 50 byte (normal
    3*float32 + 3 vertici 3*float32 + attribute uint16)."""
    header = b"FabCompass: STL binary di test".ljust(80, b"\x00")
    facets = bytearray()
    for a, b, c in _CUBE_FACES:
        facets += struct.pack("<3f", 0.0, 0.0, 0.0)  # normal (test)
        for v in (a, b, c):
            facets += struct.pack("<3f", *[float(k) for k in v])  # vertice
        facets += struct.pack("<H", 0)  # attribute byte (scartato)
    p = tmp_path / name
    p.write_bytes(header + struct.pack("<I", len(_CUBE_FACES)) + bytes(facets))
    return p


@needs_slicer
def test_generate_e2e(tmp_path):
    """Generazione completa: STL -> OrcaSlicer CLI -> G-code + preview."""
    stl = _cube_stl(tmp_path)
    machine = _machine(id="fdm_e2e", bed={"x": 220, "y": 220, "z": 250},
                       nozzle={"diameter": 0.4})
    res = pipeline.generate(stl, machine)
    assert Path(res["gcode_path"]).read_text(encoding="utf-8",
                                             errors="replace").strip()
    assert os.path.exists(res["gcode_path"])
    assert res["preview"]["paths"]
    # 50 layer reali del cube 10mm (0.2 -> 10.0, passo 0.2): gli z_hop
    # (Z10.2/Z10.4 sopra il top) e gli M-code di header (M201/M203/M205)
    # non devono comparire nella lista.
    assert res["preview"]["layers"] == [round(0.2 * i, 1)
                                        for i in range(1, 51)]
    # Tempo realistico per il cube 10mm (~5 min dopo i fix; prima del
    # fix l'estimatore restituisce 60x di troppo).
    assert 1 < res["preview"]["est_time_min"] < 60


@needs_slicer
def test_generate_e2e_binary_stl(tmp_path):
    """E2E reale su STL BINARY: il cubo binary e' convertito in ASCII
    nella job dir e OrcaSlicer CLI v2.4.2 produce il G-code (prima del
    fix: errore di caricamento del file binary per ogni STL binary).
    Macchina test come nell'E2E ASCII (fdm, bed 220x220x250)."""
    stl = _cube_stl_binary(tmp_path, "cube_bin.stl")
    machine = _machine(id="fdm_e2e_binary",
                       bed={"x": 220, "y": 220, "z": 250},
                       nozzle={"diameter": 0.4})
    res = pipeline.generate(stl, machine)
    gcode = Path(res["gcode_path"]).read_text(
        encoding="utf-8", errors="replace").strip()
    assert gcode, "il G-code deve essere prodotto (exit code 0)"
    assert res["preview"]["paths"]
    # 50 layer del cubo 10mm (come nel test E2E ASCII)
    assert res["preview"]["layers"] == [round(0.2 * i, 1)
                                        for i in range(1, 51)]


@needs_slicer
def test_generate_e2e_bounds(tmp_path):
    """E2E: bounds = footprint della PARTE (punti di lavoro/deposizione),
    non la span dall'origine bed. Il cube 10x10x10 e' centrato sul bed
    220x220 (105..115): la preview restituisce l'ingombro reale del
    pezzo + skirt (un po' sopra 10 mm), NON ~117 mm (bed-center +
    half-extent, il sovrastima di prima). Invariante: bounds = min/max
    dei soli punti di lavoro (paths rapid=False), forma come cnc/laser."""
    stl = _cube_stl(tmp_path)
    machine = _machine(id="fdm_e2e_bounds", bed={"x": 220, "y": 220, "z": 250},
                       nozzle={"diameter": 0.4})
    res = pipeline.generate(stl, machine)
    b = res["preview"]["bounds"]
    assert isinstance(b, dict)
    # width/height presenti, > 0 e molto piu' piccole del bed 220
    # (footprint del pezzo ~10mm + skirt, non la span 0..117).
    assert b["width"] > 0 and b["height"] > 0
    assert b["width"] < 100 and b["height"] < 100
    # Invariante: bounds = min/max dei punti di LAVORO del PEZZO (paths
    # rapid=False e non ausiliari: skirt/torre/linee di avvio escluse).
    work = [p for p in res["preview"]["paths"]
            if not p["rapid"] and not p.get("aux")]
    xs = [pt[0] for p in work for pt in p["points"]]
    ys = [pt[1] for p in work for pt in p["points"]]
    assert xs, "il G-code reale deve contenere punti di lavoro"
    assert b["min_x"] == min(xs) and b["max_x"] == max(xs)
    assert b["min_y"] == min(ys) and b["max_y"] == max(ys)
    assert b["width"] == round(b["max_x"] - b["min_x"], 3)
    assert b["height"] == round(b["max_y"] - b["min_y"], 3)
    # Senza skirt il cubo da 10 mm misura ~10 mm (estrusione inclusa).
    assert 9.0 < b["width"] < 11.0 and 9.0 < b["height"] < 11.0
    assert any(p.get("aux") for p in res["preview"]["paths"]), \
        "la skirt deve risultare ausiliaria"


@needs_slicer
def test_generate_e2e_coaster_color_3mf_parts_stay_on_base(tmp_path):
    """E2E reale: il 3MF a colori del portachiavi (base + rilievi) va
    affettato con i rilievi SOPRA la base. Prima erano 2 oggetti separati:
    OrcaSlicer appoggiava i rilievi (T1) sul piatto accanto alla base."""
    import base64
    body = main_mod.CoasterPreviewParamsIn(
        text="YOUTUBE", qr="yt.be/x", diameter=80, thickness=3, emboss=1,
        hole=0, text_pos="sotto", font=4, qr_cell=1.5,
        color=True, mode="rilievo", base_color="#e0e0e0",
        feature_color="#cc0000")
    data = base64.b64decode(main_mod.fdm_coaster_preview(body)["color_3mf_b64"])
    f = tmp_path / "coaster.3mf"
    f.write_bytes(data)
    res = pipeline.generate(f, main_mod.MACHINES["snapmaker_u1"])
    pv = res["preview"]
    t1 = [pt for p in pv["paths"] if p["tool"] == "T1" and not p["rapid"]
          and not p.get("aux") for pt in p["points"]]
    assert t1, "i rilievi devono essere stampati col secondo filamento"
    # ancorati 0.6 mm dentro la base da 3 mm, mai piu' in basso
    assert min(pt[2] for pt in t1) > 2.3
    b = pv["bounds"]
    assert 78 < b["width"] < 82 and 78 < b["height"] < 82   # disco da 80
    # Rilievi presenti su OGNI strato sopra la base, non solo sul primo:
    # con la mesh "zuppa di triangoli" OrcaSlicer stampava il primo
    # strato e poi poche schegge (scritte quasi sparite).
    per_z: dict = {}
    for p in pv["paths"]:
        if p["tool"] == "T1" and not p["rapid"] and not p.get("aux"):
            for pt in p["points"]:
                if pt[2] > 3.05:
                    per_z[round(pt[2], 2)] = per_z.get(round(pt[2], 2), 0) + 1
    assert len(per_z) >= 4, per_z
    counts = sorted(per_z.values())
    assert counts[0] > counts[-1] * 0.3, per_z


@needs_slicer
def test_generate_e2e_coaster_inlay_smooth_top(tmp_path):
    """Scritte a filo: nessun rilievo sopra la base e, nell'ultimo strato,
    entrambi i filamenti (colori affiancati, superficie liscia)."""
    import base64
    body = main_mod.CoasterPreviewParamsIn(
        text="LUCA", diameter=50, thickness=3, emboss=1, hole=6,
        hole_auto=True, inlay=True, color=True, mode="rilievo")
    data = base64.b64decode(main_mod.fdm_coaster_preview(body)["color_3mf_b64"])
    f = tmp_path / "coaster.3mf"
    f.write_bytes(data)
    res = pipeline.generate(f, main_mod.MACHINES["snapmaker_u1"])
    pts = [(p["tool"], pt) for p in res["preview"]["paths"]
           if not p["rapid"] and not p.get("aux") for pt in p["points"]]
    top = max(pt[2] for _t, pt in pts)
    assert top < 3.2                       # niente sopra la base
    assert {t for t, pt in pts if abs(pt[2] - top) < 0.01} >= {"T0", "T1"}


@needs_slicer
def test_generate_e2e_a1_mini_start_gcode(tmp_path):
    """E2E A1 Mini (profilo reale con start-gcode Bambu): lo slice del
    cubo 10mm resta realistico. La start-gcode contiene il blocco G91
    con 20 move relativi che omettono Y e Z (archi G2 wipe + zigzag) e
    suoni M1006 "F10": prima del fix il parser produceva
    |x|/|y| ~ 97M mm (asse mancante raddoppiato: preview sub-pixel) e
    il feed F10 dei suoni mandava est_time oltre i 300 min. (Sanita'
    reale: zmin ~ -5, zmax ~ 110 inclusa la post-gcode, ~21.839 mm 3D,
    est ~ 6.1 min, ~651 paths.)"""
    stl = _cube_stl(tmp_path)
    machine = main_mod.MACHINES["bambu_lab_a1_mini"]
    res = pipeline.generate(stl, machine)
    assert Path(res["gcode_path"]).read_text(encoding="utf-8",
                                             errors="replace").strip()
    pv = res["preview"]
    assert pv["paths"]
    b = pv["bounds"]
    assert isinstance(b, dict)
    # Footprint realistico del cubo 10mm + skirt (non la sfera da
    # 97M mm prodotta dal bug G91).
    assert 0 < b["width"] < 100 and 0 < b["height"] < 100
    # zmax della PARTE ~ 10 mm (layers 0.2..10.0 del cubo 10mm). Il
    # profilo BBL A1M aggiunge un layer a z ~ 15: la purge "G1 E50"
    # (senza assi) della start-gcode reale e' una deposizione
    # reale a z 15 (comportamento corretto del parser, non
    # esplosione G91): si considera solo il top layer <= 11.
    part_layers = [lz for lz in pv["layers"] if lz <= 11.0]
    assert part_layers
    assert 9.0 < max(part_layers) < 11.0
    # Feed modale non contaminato dai suoni M1006 "F10" (est ~ 6 min).
    assert 0 < pv["est_time_min"] < 60
    # Nessun punto esploso: il bug G91 produceva |x|/|y| ~ 97.000.000.
    for p in pv["paths"]:
        for pt in p["points"]:
            assert abs(pt[0]) < 500 and abs(pt[1]) < 500, pt


# ---------------------------------------------------------------------------
# Supporti (process_overrides): trasformazione process preset + job API
# ---------------------------------------------------------------------------


def _sup(supports: str, support_type=None) -> dict:
    """process_overrides nella forma esatta del contratto (client wave F1)."""
    return {
        "supports": supports,
        "enable_support": (True if supports == "on"
                           else False if supports == "off" else None),
        "support_type": (support_type or "normal") if supports == "on" else None,
    }


def test_process_preset_supports_on_normal():
    """on + normal: enable_support="1" + support_type="normal" (stringhe,
    formato process preset OrcaSlicer 2.4.2)."""
    m = _machine()
    p = slicer._process_preset(m, _sup("on", "normal"))
    assert p["enable_support"] == "1"
    assert p["support_type"] == "normal(auto)"


def test_process_preset_supports_on_tree():
    """on + tree: support_type="tree" (stringa), enable_support="1"."""
    m = _machine()
    p = slicer._process_preset(m, _sup("on", "tree"))
    assert p["enable_support"] == "1"
    assert p["support_type"] == "tree(auto)"


def test_process_preset_supports_off():
    """off: solo enable_support="0" (niente chiave support_type)."""
    m = _machine()
    p = slicer._process_preset(m, _sup("off"))
    assert p["enable_support"] == "0"
    assert "support_type" not in p


def test_process_preset_supports_auto_or_none_unchanged():
    """auto (e process_overrides=None): nessuna modifica al preset
    (restano i default del profilo)."""
    m = _machine(slicer={"process": {"layer_height": "0.2"}})
    base = slicer._process_preset(m)
    assert base["layer_height"] == "0.2"
    assert "enable_support" not in base and "support_type" not in base
    for ov in (_sup("auto"), None):
        assert slicer._process_preset(m, ov) == base


def test_process_preset_torre_di_spurgo_fitta_di_serie():
    """La griglia della torre di spurgo è fitta (ponte 3 mm, non 10 del
    profilo U1: sulla stampa vera la torre si sfaldava), ma il job può
    cambiarla."""
    m = _machine()
    assert slicer._process_preset(m)["wipe_tower_bridging"] == "3"
    p = slicer._process_preset(m, {"process_set": {"wipe_tower_bridging": "6"}})
    assert p["wipe_tower_bridging"] == "6"


def test_process_preset_support_overrides_beat_profile_extra():
    """Gli override del job hanno priorita' su machine.slicer.process."""
    m = _machine(slicer={"process": {"enable_support": "0",
                                     "support_type": "tree"}})
    p = slicer._process_preset(m, _sup("on", "normal"))
    assert p["enable_support"] == "1"
    assert p["support_type"] == "normal(auto)"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con cartelle job isolate + worker FDM dry-run (stesso
    pattern di test_imports/test_sites: niente OrcaSlicer reale)."""
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    gcode = tmp_path / "gcode" / "fake_fdm.gcode"

    def fake_generate(dest, machine, *args, **kwargs):
        gcode.write_text("G28\nG1 X0.0 Y0.0 Z0.2 F1000\n", encoding="utf-8")
        return {"gcode_path": str(gcode),
                "preview": {"paths": [], "layers": []}}

    monkeypatch.setattr(main_mod.fdm_pipeline, "generate", fake_generate)
    with TestClient(main_mod.app) as c:
        yield c


def test_fdm_job_supports_on_process_overrides(client, tmp_path):
    """POST /api/fdm/jobs?supports=on: job.process_overrides forma esatta
    nel body 202, nel detail e nella list (support_type default normal)."""
    stl = _cube_stl(tmp_path).read_bytes()
    resp = client.post(
        "/api/fdm/jobs",
        params={"supports": "on"},
        files={"file": ("cubo.stl", stl, "model/stl")},
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    ov = body["process_overrides"]
    assert ov == {"supports": "on", "enable_support": True,
                  "support_type": "normal"}
    job_id = body["id"]
    detail = client.get(f"/api/fdm/jobs/{job_id}").json()
    assert detail["process_overrides"] == ov
    lst = client.get("/api/fdm/jobs").json()
    mine = [j for j in lst if j["id"] == job_id]
    assert mine and mine[0]["process_overrides"] == ov


def test_fdm_job_supports_off_auto_tree(client, tmp_path):
    """Forma esatta per on+tree / off / auto (body 202)."""
    stl = _cube_stl(tmp_path).read_bytes()
    up = {"file": ("c.stl", stl, "model/stl")}
    r = client.post("/api/fdm/jobs",
                    params={"supports": "on", "support_type": "tree"},
                    files=up)
    assert r.status_code == 202, r.text
    assert r.json()["process_overrides"] == {
        "supports": "on", "enable_support": True, "support_type": "tree"}
    r = client.post("/api/fdm/jobs", params={"supports": "off"}, files=up)
    assert r.status_code == 202, r.text
    assert r.json()["process_overrides"] == {
        "supports": "off", "enable_support": False, "support_type": None}
    r = client.post("/api/fdm/jobs", params={"supports": "auto"}, files=up)
    assert r.status_code == 202, r.text
    assert r.json()["process_overrides"] == {
        "supports": "auto", "enable_support": None, "support_type": None}


def test_fdm_job_no_supports_field_absent(client, tmp_path):
    """Job nato senza ?supports: process_overrides assente dalle risposte
    (202 e detail), mai "process_overrides": null."""
    stl = _cube_stl(tmp_path).read_bytes()
    resp = client.post("/api/fdm/jobs",
                       files={"file": ("c.stl", stl, "model/stl")})
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert "process_overrides" not in body
    assert "process_overrides" not in \
        client.get(f"/api/fdm/jobs/{body['id']}").json()


def test_fdm_job_supports_invalid_422(client, tmp_path):
    """supports fuori da on|off|auto o support_type fuori da normal|tree
    -> 422 (contratto client wave F1)."""
    stl = _cube_stl(tmp_path).read_bytes()
    up = {"file": ("c.stl", stl, "model/stl")}
    assert client.post("/api/fdm/jobs", params={"supports": "maybe"},
                       files=up).status_code == 422
    assert client.post(
        "/api/fdm/jobs", params={"supports": "on", "support_type": "grid"},
        files=up,
    ).status_code == 422


@needs_slicer
def test_generate_e2e_card_color_scritte_su_ogni_strato(tmp_path):
    """Biglietto a 2 colori: scritte su ogni strato sopra la base (prima
    la mesh "zuppa" faceva sparire tutto dopo il primo strato) e, a filo,
    entrambi i filamenti sull'ultimo strato."""
    import base64
    for inlay in (False, True):
        body = main_mod.CardPreviewParamsIn(name="MARIO", role="TEST",
                                            color=True, inlay=inlay)
        data = base64.b64decode(main_mod.fdm_card_preview(body)["color_3mf_b64"])
        f = tmp_path / f"card_{inlay}.3mf"
        f.write_bytes(data)
        pv = pipeline.generate(f, main_mod.MACHINES["snapmaker_u1"])["preview"]
        pts = [(p["tool"], pt) for p in pv["paths"]
               if not p["rapid"] and not p.get("aux") for pt in p["points"]]
        top = max(pt[2] for _t, pt in pts)
        if inlay:
            assert top < 2.2
            assert {t for t, pt in pts if abs(pt[2] - top) < 0.01} >= {"T0", "T1"}
        else:
            per_z: dict = {}
            for t, pt in pts:
                if t == "T1" and pt[2] > 2.05:
                    per_z[round(pt[2], 2)] = per_z.get(round(pt[2], 2), 0) + 1
            assert len(per_z) >= 4, per_z
            c = sorted(per_z.values())
            assert c[0] > c[-1] * 0.3, per_z
