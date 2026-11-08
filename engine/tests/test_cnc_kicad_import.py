"""Test import basette KiCad .kicad_pcb (CNC, 2026-11-08):
kicad_import.parse_kicad_pcb (contorno/fori/tracce -> PcbParams +
avvisi) e POST /api/cnc/pcb/kicad (200 {params, preview} / 422 con
dettaglio italiano, mai 500) + round-trip file -> POST /api/cnc/pcb/job.

Fixture sintetico (stringa, formato S-expr 20221017): basetta 60x40 mm
con raggio angoli 2 mm, piazzata a (100, 50) per verificare la
traslazione sull'origine (0,0): 4 gr_line + 4 gr_arc su Edge.Cuts,
2 pad su Edge.Cuts con drill 3.2 (-> fori (5,5) e (55,35)), F.Cu:
2 segment + 1 arc + 1 via (size 1.2, drill 0.8) + 1 pad escluso +
1 zone, B.Cu: 1 segment.

Offline-safe: TestClient + cartelle tmp (stessa convenzione di
test_cnc_pcb_api.py). Si esegue da engine/ con:
python -m pytest tests/test_cnc_kicad_import.py -q
"""

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod
from app.services.cnc.kicad_import import (KicadImportError,
                                           parse_kicad_pcb)

# --- Fixture sintetico (formato 20221017, basetta a (100, 50)) ----------

_BOARD = [
    '  (gr_line (start 102 90) (end 158 90) (layer "Edge.Cuts") (width 0))',
    '  (gr_line (start 102 50) (end 158 50) (layer "Edge.Cuts") (width 0))',
    '  (gr_line (start 100 52) (end 100 88) (layer "Edge.Cuts") (width 0))',
    '  (gr_line (start 160 52) (end 160 88) (layer "Edge.Cuts") (width 0))',
]
_ARCS = [
    '  (gr_arc (start 100 88) (mid 100.5857864376 89.4142135624) (end 102 90) (layer "Edge.Cuts") (width 0))',
    '  (gr_arc (start 158 90) (mid 159.4142135624 89.4142135624) (end 160 88) (layer "Edge.Cuts") (width 0))',
    '  (gr_arc (start 160 52) (mid 159.4142135624 50.5857864376) (end 158 50) (layer "Edge.Cuts") (width 0))',
    '  (gr_arc (start 102 50) (mid 100.5857864376 50.5857864376) (end 100 52) (layer "Edge.Cuts") (width 0))',
]
_PADS_EDGE = [
    '  (pad "4" (at 105 55) (size 3.2 3.2) (layers "Edge.Cuts") (drill 3.2))',
    '  (pad "5" (at 155 85) (size 3.2 3.2) (layers "Edge.Cuts") (drill 3.2))',
]
_FCU = [
    '  (segment (start 110 55) (end 130 60) (layer "F.Cu") (width 0.25) (net 1))',
    '  (segment (start 140 80) (end 150 80) (layer "F.Cu") (width 0.25) (net 2))',
    '  (arc (start 110 70) (middle 115 75) (end 120 70) (layer "F.Cu") (width 0.25) (net 1))',
    '  (via (at 125 65) (size 1.2) (drill 0.8) (layers "F.Cu" "B.Cu") (net 1))',
    '  (pad "1" (at 130 60) (size 2 2) (layers "F.Cu") (drill 0.8))',
    '  (zone (net 1) (net_name "GND") (layer "F.Cu") (connects_to_copperlayer))',
]
_BCU = [
    '  (segment (start 110 55) (end 120 55) (layer "B.Cu") (width 0.25) (net 3))',
]


def _build(version="20221017", outline=None, pads=None, copper=None):
    """Assembla il fixture S-expr (basetta 60x40 raggio 2 a (100, 50))."""
    outline = _BOARD + _ARCS if outline is None else outline
    pads = _PADS_EDGE if pads is None else pads
    copper = _FCU + _BCU if copper is None else copper
    return "\n".join(
        ['(kicad_pcb (version ' + version + ') (generator "pcbnew")',
         '  (general (version 1) (thickness 1.6) (legacy_axis_props no))',
         '  (paper "A4" (size 297 210) (units mm))',
         '  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (45 "Edge.Cuts" user))']
        + outline + pads + copper + [")"])


_BASE = _build()
_BASE_V2025 = _build(version="20250907")
_BASE_V2017 = _build(version="20170608")
# Caso 3: 5 gr_line su Edge.Cuts (contorno non valido, != 4 lati).
_BASE_5LINES = _build(outline=_BOARD + _ARCS + [
    '  (gr_line (start 102 50) (end 158 50) (layer "Edge.Cuts") (width 0))'])
# Caso 4: angolo in alto a sinistra con raggio 3 (gli altri restano 2).
_ARC_TL_R3 = ('  (gr_arc (start 100 87) (mid 100.8786796564 89.1213203436) '
              '(end 103 90) (layer "Edge.Cuts") (width 0))')
_BASE_R3 = _build(outline=_BOARD + [_ARC_TL_R3] + _ARCS[1:])
# Caso 5: due fori con diametri diversi (drill 3.2 e 4.0).
_BASE_DRILL_MIX = _build(pads=[
    '  (pad "4" (at 105 55) (size 3.2 3.2) (layers "Edge.Cuts") (drill 3.2))',
    '  (pad "5" (at 155 85) (size 4.0 4.0) (layers "Edge.Cuts") (drill 4.0))'])
# Caso 5: foro d=1.0 fuori dall'intervallo 1.5..8.0.
_BASE_DRILL_1 = _build(pads=[
    '  (pad "4" (at 105 55) (size 1.0 1.0) (layers "Edge.Cuts") (drill 1.0))'])
# Caso 6: foro obround 2.4x3.0 -> diametro max 3.0 + warning.
_BASE_OBROUND = _build(pads=[
    '  (pad "4" (at 105 55) (size 3.0 3.0) (layers "Edge.Cuts") (drill oval 2.4 3.0))'])
# Caso 7: nessun pad su Edge.Cuts.
_BASE_NO_PADS = _build(pads=[])
# Caso 9: segment F.Cu fuori dalla basetta (x = 500).
_BASE_OUT = _build(copper=_FCU + _BCU + [
    '  (segment (start 500 70) (end 520 70) (layer "F.Cu") (width 0.25) (net 9))'])

# --- Fixtures / helper ----------------------------------------------------


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con GCODE_DIR/DESIGNS_DIR su cartelle tmp isolate
    (stessa convenzione di test_cnc_pcb_api: i test non scrivono in
    ~/.orcaforge)."""
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    with TestClient(main_mod.app) as c:
        yield c


def _upload(client, data, name="basetta.kicad_pcb", layer="F.Cu"):
    """POST /api/cnc/pcb/kicad multipart (file + layer)."""
    return client.post("/api/cnc/pcb/kicad",
                       files={"file": (name, data)}, data={"layer": layer})


# --- parse_kicad_pcb (unita') ----------------------------------------------


def test_parse_base_fixture_mapping():
    """Caso 1: mapping del fixture 60x40 raggio 2 traslato di (100, 50):
    w/h/r corretti, fori traslati (5,5) e (55,35) d=3.2, trace_svg con i
    segmenti/arco/via traslati (coordinate esatte), warning pad escluso
    e zone (testo italiano)."""
    params, warnings = parse_kicad_pcb(_BASE)
    assert params.width_mm == 60.0
    assert params.height_mm == 40.0
    assert params.corner_radius_mm == pytest.approx(2.0, abs=0.01)
    assert params.holes == ((5.0, 5.0), (55.0, 35.0))
    assert params.hole_diameter_mm == 3.2
    assert params.test_pattern is False
    svg = params.trace_svg
    assert svg.startswith(
        '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" '
        'height="40mm" viewBox="0 0 60 40">')
    # I segmenti F.Cu traslati sull'origine (coordinate esatte).
    assert ('<path d="M 10.000 5.000 L 30.000 10.000" stroke="#0000ff" '
            'fill="none"/>') in svg
    assert ('<path d="M 40.000 30.000 L 50.000 30.000" stroke="#0000ff" '
            'fill="none"/>') in svg
    # L'arco F.Cu traslato (primo punto = start (10, 20)).
    assert '<path d="M 10.000 20.000' in svg
    # Il via (size 1.2 -> r 0.6) traslato a (25, 15).
    assert ('<circle cx="25.000" cy="15.000" r="0.600" stroke="#0000ff" '
            'fill="none"/>') in svg
    # Warning pad esclusi + zone (ordine e testo come da docstring).
    assert ("1 pad su F.Cu non inclusi (importa segmenti, archi e vias; "
            "per i pad usa l'export SVG manuale)") in warnings
    assert "zone (copper pour) non incluse nell'import" in warnings


def test_parse_version_20250907_ok():
    """Caso 2 (parte a): versione 20250907 (KiCad 10) -> parse ok, stessi
    valori del fixture 20221017."""
    params, warnings = parse_kicad_pcb(_BASE_V2025)
    assert params.width_mm == 60.0 and params.height_mm == 40.0
    assert params.corner_radius_mm == pytest.approx(2.0, abs=0.01)
    assert params.holes == ((5.0, 5.0), (55.0, 35.0))
    assert params.hole_diameter_mm == 3.2


def test_parse_5_lines_rejected():
    """Caso 3: 5 gr_line su Edge.Cuts -> KicadImportError 'contorno non
    supportato' (ammesso solo un rettangolo: 4 lati + 0/4 angoli)."""
    with pytest.raises(KicadImportError) as ei:
        parse_kicad_pcb(_BASE_5LINES)
    assert "contorno non supportato" in str(ei.value)


def test_parse_non_uniform_corner_radii_rejected():
    """Caso 4: un gr_arc con raggio 3 (gli altri 2) -> 'raggi degli
    angoli non uniformi'."""
    with pytest.raises(KicadImportError) as ei:
        parse_kicad_pcb(_BASE_R3)
    assert "raggi degli angoli non uniformi" == str(ei.value)


def test_parse_hole_diameters_mismatch_rejected():
    """Caso 5 (parte a): drill 3.2 e 4.0 -> 2 diametri distinti -> errore
    'un solo trapano'."""
    with pytest.raises(KicadImportError) as ei:
        parse_kicad_pcb(_BASE_DRILL_MIX)
    msg = str(ei.value)
    assert "i fori hanno 2 diametri" in msg
    assert "un solo trapano" in msg


def test_parse_hole_diameter_out_of_range_rejected():
    """Caso 5 (parte b): drill 1.0 -> fuori dall'intervallo 1.5..8.0."""
    with pytest.raises(KicadImportError) as ei:
        parse_kicad_pcb(_BASE_DRILL_1)
    assert "fuori dall'intervallo 1.5..8.0" in str(ei.value)


def test_parse_obround_drill_max_diameter_warning():
    """Caso 6: drill oval 2.4x3.0 -> d = max = 3.0 + warning obround."""
    params, warnings = parse_kicad_pcb(_BASE_OBROUND)
    assert params.hole_diameter_mm == 3.0
    assert params.holes == ((5.0, 5.0),)
    assert any("drill obround 2.4x3" in w for w in warnings)


def test_parse_no_edge_pads_no_holes_default_diameter():
    """Caso 7: nessun pad su Edge.Cuts -> holes vuoto e
    hole_diameter_mm coerente (default 3.0, in intervallo)."""
    params, _warnings = parse_kicad_pcb(_BASE_NO_PADS)
    assert params.holes == ()
    assert params.hole_diameter_mm == 3.0


def test_parse_layer_b_cu_only_bcu_traces():
    """Caso 8: layer='B.Cu' -> tracce solo da B.Cu (segmenti e arco F.Cu
    esclusi; il via F.Cu+B.Cu resta incluso, i fori sono invariati)."""
    params, warnings = parse_kicad_pcb(_BASE, layer="B.Cu")
    svg = params.trace_svg
    assert ('<path d="M 10.000 5.000 L 20.000 5.000" stroke="#0000ff" '
            'fill="none"/>') in svg
    assert "M 10.000 5.000 L 30.000 10.000" not in svg
    assert "M 40.000 30.000 L 50.000 30.000" not in svg
    assert "M 10.000 20.000" not in svg
    assert '<circle cx="25.000" cy="15.000" r="0.600"' in svg
    assert not any("pad su B.Cu" in w for w in warnings)
    assert params.holes == ((5.0, 5.0), (55.0, 35.0))

# --- POST /api/cnc/pcb/kicad (API E2E) -------------------------------------


def test_kicad_api_e2e_file_to_job(client):
    """Caso 10: round-trip completo file -> job: upload .kicad_pcb (bytes)
    -> 200 con params (valori numerici) + preview asseriti; poi i params
    a POST /api/cnc/pcb/job (makera_z1pro) -> 201 READY col piano fisso
    profile/drill/engrave_2d."""
    r = _upload(client, _BASE.encode("utf-8"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"params", "preview"}
    p = body["params"]
    assert p["width_mm"] == 60.0 and p["height_mm"] == 40.0
    assert p["corner_radius_mm"] == pytest.approx(2.0, abs=0.01)
    assert p["hole_diameter_mm"] == 3.2
    assert p["holes"] == [[5.0, 5.0], [55.0, 35.0]]
    prev = body["preview"]
    assert prev["width_mm"] == 60.0 and prev["height_mm"] == 40.0
    assert prev["filename"] == "pcb_60x40mm.svg"
    assert prev["holes"] == [[5.0, 5.0, 3.2], [55.0, 35.0, 3.2]]
    # 4 tracce F.Cu nel preview (2 segment + 1 arc + 1 via).
    assert len(prev["traces"]) >= 4
    assert prev["svg"].count('stroke="#0000ff"') >= 4
    # I warning di import sono aggregati in preview.warnings.
    assert any("1 pad su F.Cu non inclusi" in w for w in prev["warnings"])
    assert any("zone (copper pour)" in w for w in prev["warnings"])
    # Round-trip: i params dello upload avviano il job CNC reale.
    r2 = client.post("/api/cnc/pcb/job",
                     json={**p, "machine_id": "makera_z1pro"})
    assert r2.status_code == 201, r2.text
    job_id = r2.json()["job_id"]
    assert job_id
    job = client.get(f"/api/cnc/jobs/{job_id}").json()
    assert job["status"] == "ready"
    assert [o["type"] for o in job["operations"]] == \
        ["profile", "drill", "engrave_2d"]


def test_kicad_api_200_with_utf8_bom(client):
    """Caso 13: fixture con BOM UTF-8 in testa (tooling Windows) -> 200
    con i params corretti (il BOM non e' contenuto KiCad: va scartato)."""
    r = _upload(client, b"\xef\xbb\xbf" + _BASE.encode("utf-8"))
    assert r.status_code == 200, r.text
    p = r.json()["params"]
    assert p["width_mm"] == 60.0 and p["height_mm"] == 40.0
    assert p["corner_radius_mm"] == pytest.approx(2.0, abs=0.01)
    assert p["hole_diameter_mm"] == 3.2
    assert p["holes"] == [[5.0, 5.0], [55.0, 35.0]]


def test_kicad_api_422_unsupported_version(client):
    """Caso 2 (parte b): versione 20170608 -> 422 con invito all'upgrade."""
    r = _upload(client, _BASE_V2017.encode("utf-8"))
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert "versione del file KiCad non supportata (20170608)" in detail
    assert "upgrade" in detail


def test_kicad_api_422_trace_outside_board(client):
    """Caso 9: segment fuori dalla basetta (x = 500) -> 422 con la
    validazione condivisa di pcbgen (traccia fuori dai limiti)."""
    r = _upload(client, _BASE_OUT.encode("utf-8"))
    assert r.status_code == 422
    assert "fuori dai limiti della basetta" in r.json()["detail"]


def test_kicad_api_422_bad_extension_layer_empty_encoding_size(client):
    """Caso 11: 422 per estensione .svg, layer F.SilkS, file vuoto, byte
    non-UTF8 e file > 5 MB (verifiche in ordine, mai 500)."""
    good = _BASE.encode("utf-8")
    r = _upload(client, good, name="board.svg")
    assert r.status_code == 422
    assert r.json()["detail"] == "il file deve essere .kicad_pcb"
    r = _upload(client, good, layer="F.SilkS")
    assert r.status_code == 422
    assert r.json()["detail"] == "layer non valido: usa F.Cu o B.Cu"
    r = _upload(client, b"")
    assert r.status_code == 422
    assert r.json()["detail"] == "file vuoto"
    r = _upload(client, b"\xff\xfe\x00\x01kicad")
    assert r.status_code == 422
    assert r.json()["detail"] == "file non valido (encoding)"
    r = _upload(client, b"a" * (5 * 1024 * 1024 + 1))
    assert r.status_code == 422
    assert r.json()["detail"] == "file troppo grande (max 5 MB)"


def test_kicad_api_422_real_fixture_non_rectangular(client):
    """Caso 12: fixture REALE fixtures/stickhub.kicad_pcb (KiCad 10,
    ~1 MB, mai letta per intero qui: solo upload dei byte): contorno
    Edge.Cuts complesso (20 gr_line/gr_arc, non rettangolare) -> 422
    'contorno non supportato' (comportamento corretto e documentato:
    e' ammesso solo un rettangolo con angoli arrotondati)."""
    path = Path(__file__).resolve().parent / "fixtures" / "stickhub.kicad_pcb"
    data = path.read_bytes()
    r = _upload(client, data, name="stickhub.kicad_pcb")
    assert r.status_code == 422, r.text
    assert "contorno non supportato" in r.json()["detail"]
