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

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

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


# ---------------------------------------------------------------------------
# Ricerca OrcaSlicer e template CLI
# ---------------------------------------------------------------------------

def test_find_slicer_missing(monkeypatch, tmp_path):
    monkeypatch.delenv("ORCASLICER_PATH", raising=False)
    machine = _machine(slicer={"executable": "OrcaForge-Slicer-NonEsistente",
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
    monkeypatch.delenv("ORCASLICER_PATH", raising=False)
    machine = _machine(slicer={"executable": "OrcaForge-Slicer-NonEsistente",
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
    header = b"OrcaForge: STL binary di test".ljust(80, b"\x00")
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
