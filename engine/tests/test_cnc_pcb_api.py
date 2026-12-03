"""Test API generatore basette PCB (CNC, 2026-11-07): POST /api/cnc/pcb
(anteprima, contratto PcbPreview di pcbgen: svg + dimensioni mm +
filename + holes + traces + warnings) e POST /api/cnc/pcb/job (job CNC
reale col piano fisso profile/drill/engrave_2d su FR4 1.6 mm: job gia'
READY, SVG salvato in DESIGNS_DIR col nome univoco pcb_<job_id>_,
G-code in GCODE_DIR, dettaglio/preview/gcode sugli endpoint esistenti
GET /api/cnc/jobs/{id}).

Offline-safe: TestClient + cartelle tmp (nessun hardware reale); le
macchine CNC sono quelle dei profili spediti (makera_z1pro,
genmitsu_3018_rex). Stile e convenzioni come tests/test_cnc_api.py e
tests/test_cnc_pcbgen.py.

Si esegue da engine/ con:  python -m pytest tests/test_cnc_pcb_api.py -q
"""

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod

# Stesse quote dei test E2E di tests/test_cnc_pcbgen.py: basetta 60x40
# con fori (30,15) e (40,25) d=3 + 1 traccia blu retta.
PCB = {
    "width_mm": 60.0,
    "height_mm": 40.0,
    "corner_radius_mm": 3.0,
    "hole_diameter_mm": 3.0,
    "holes": [[30.0, 15.0], [40.0, 25.0]],
    "trace_svg": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" '
        'viewBox="0 0 60 40">'
        '<line x1="10" y1="10" x2="25" y2="10" stroke="#0000ff" fill="none"/>'
        '</svg>'
    ),
}

# Nota fisica sulle tracce (stesso testo di _NOTE_TRACCE in
# test_cnc_pcbgen.py): compare in warnings quando il disegno ha tracce.
_NOTE_TRACCE = (
    "engrave 0.1 mm con fresa 3 mm: non adatto a tracce reali "
    "(tipicamente 0.1-0.2 mm); per tracce fini usa un utensile "
    "sottile o il laser"
)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con GCODE_DIR/DESIGNS_DIR su cartelle tmp isolate
    (stessa convenzione di test_cnc_api/test_laser_box_api: i test non
    scrivono in ~/.orcaforge)."""
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    with TestClient(main_mod.app) as c:
        yield c


# --- POST /api/cnc/pcb (anteprima) ----------------------------------------


def test_pcb_preview_200_defaults(client):
    """200 con body vuoto: contratto PcbPreview (chiavi esatte, valori
    default del dataclass, filename, solo contorno senza fori/tracce/
    avvisi)."""
    r = client.post("/api/cnc/pcb", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"svg", "width_mm", "height_mm", "filename",
                         "holes", "traces", "warnings"}
    assert body["width_mm"] == 60.0 and body["height_mm"] == 40.0
    assert body["filename"] == "pcb_60x40mm.svg"
    assert body["holes"] == [] and body["traces"] == []
    assert body["warnings"] == []
    # Solo il contorno: 1 elemento rosso, nessuna traccia blu, nessun
    # foro.
    assert body["svg"].count('stroke="#ff0000"') == 1
    assert body["svg"].count('stroke="#0000ff"') == 0
    assert "<circle" not in body["svg"]


def test_pcb_preview_200_holes_traces(client):
    """200 con fori + traccia: contorno e fori rossi (ruolo taglio),
    traccia blu (ruolo incisione); holes/traces riecheggiate nel payload
    (holes (x, y, d), tracce in mm con Y verso l'alto)."""
    r = client.post("/api/cnc/pcb", json=PCB)
    assert r.status_code == 200, r.text
    body = r.json()
    svg = body["svg"]
    # Contorno + 2 fori rossi; 1 traccia blu (linea riusata come <path>).
    assert svg.count('stroke="#ff0000"') == 3
    assert svg.count('stroke="#0000ff"') == 1
    assert svg.count("<circle") == 2
    assert body["filename"] == "pcb_60x40mm.svg"
    # Holes riecheggiate (x, y, diametro); traccia coi punti in mm
    # (Y ribaltata: svg y=10 -> basetta y=30).
    assert body["holes"] == [[30.0, 15.0, 3.0], [40.0, 25.0, 3.0]]
    assert len(body["traces"]) == 1
    assert body["traces"][0]["closed"] is False
    assert body["traces"][0]["points"] == [[10.0, 30.0], [25.0, 30.0]]
    # tracce presenti: l'unico avviso e' la nota fisica sulle tracce
    assert body["warnings"] == [_NOTE_TRACCE]


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"width_mm": 10.0}, "width_mm fuori dall'intervallo 20..300 mm"),
        ({"height_mm": 350.0}, "height_mm fuori dall'intervallo 20..300 mm"),
        ({"corner_radius_mm": 99.0},
         "corner_radius_mm fuori dall'intervallo"),
        ({"hole_diameter_mm": 1.0},
         "hole_diameter_mm fuori dall'intervallo 1.5..8.0 mm"),
        ({"holes": [[0.5, 20.0]]}, "esce oltre il bordo"),
        ({"holes": [[1.6, 1.6]]}, "angolo arrotondato"),
        ({"trace_svg": "x" * 1_000_001}, "trace_svg troppo grande"),
        ({"holes": [[30.0, 20.0], [30.5, 20.0]]}, "sovrapposti"),
        ({"trace_svg": "!!"}, "trace_svg non puo' essere letta"),
        ({"holes": [[30.0]]}, "foro malformato"),
    ],
)
def test_pcb_preview_422_bad_params(client, body, detail):
    """ValueError pcbgen (misure/fori/tracce non valide) -> 422 col
    motivo (mai 500)."""
    r = client.post("/api/cnc/pcb", json=body)
    assert r.status_code == 422
    assert detail in r.json()["detail"]


# --- POST /api/cnc/pcb/job -------------------------------------------------


def test_pcb_job_201_ready_makera(client):
    """201 {job_id} su macchina valida: job gia' READY, piano fisso
    profile/drill/engrave_2d, SVG salvato col nome univoco
    pcb_<job_id>_, G-code Makera (M7, M30, niente G94/M2), M5 tra i
    cambi utensile, rapid del drill sui centri dei fori."""
    r = client.post("/api/cnc/pcb/job",
                    json={**PCB, "machine_id": "makera_z1pro"})
    assert r.status_code == 201, r.text
    job_id = r.json()["job_id"]
    assert job_id

    job = client.get(f"/api/cnc/jobs/{job_id}").json()
    assert job["id"] == job_id
    assert job["process"] == "cnc"
    assert job["machine_id"] == "makera_z1pro"
    assert job["status"] == "ready"
    # Piano fisso: contorno (profile), fori (drill), tracce (engrave_2d)
    # su FR4 1.6 mm.
    assert [o["type"] for o in job["operations"]] == \
        ["profile", "drill", "engrave_2d"]
    assert job["operations"][0]["depth"] == 1.6
    assert job["operations"][0]["stepdown"] == 0.5
    assert job["operations"][2]["depth"] == 0.1
    # L'SVG della basetta e' salvato in DESIGNS_DIR col nome univoco e
    # e' leggibile.
    design = Path(job["design_file"])
    assert design.exists()
    assert design.read_text(encoding="utf-8").startswith("<svg")
    assert design.name.startswith(f"pcb_{job_id}_")
    # G-code: dialetto Makera (air assist M7, fine M30, niente G94),
    # mandrino spento (M5) tra i cambi utensile, rapid del drill sui
    # centri dei fori (spostati di +2.5 mm dal margine di origine in
    # basso a sinistra: raggio max utensile 1.5 + 1.0).
    gc = client.get(f"/api/cnc/jobs/{job_id}/gcode").text
    assert "M331.1 S50" in gc and "M30" in gc
    assert "G94" not in gc and "M2" not in gc
    assert "G0 X32.5 Y17.5 Z5" in gc and "G0 X42.5 Y27.5 Z5" in gc
    assert "G0 X30 Y15 Z5" not in gc
    assert len([l for l in gc.splitlines() if l.strip() == "M5"]) >= 2
    # Preview: work path di contorno (profile) e tracce (engrave_2d),
    # i movimenti del drill sono rapid; origine in basso a sinistra:
    # nessun avviso di coordinate negative, l'unico e' la nota fisica
    # sulle tracce (portata da pcbgen).
    types = {p["type"] for p in job["preview"]["paths"]
             if p.get("rapid") is False}
    assert {"profile", "engrave_2d"} <= types
    assert job["preview"]["warnings"] == [_NOTE_TRACCE]
    # Ingresso del contorno a 1.0 mm dal bordo (margine 2.5 meno
    # offset 1.5 della fresa): niente coordinate negative.
    assert job["preview"]["bounds"]["min_x"] == 1.0
    assert job["preview"]["bounds"]["min_y"] == 1.0
    # Il job e' nella lista CNC, non in quella laser.
    assert any(j["id"] == job_id for j in client.get("/api/cnc/jobs").json())
    assert all(j["id"] != job_id for j in client.get("/api/laser/jobs").json())


def test_pcb_job_201_genmitsu_grbl(client):
    """Macchina Genmitsu: stesso flusso, G-code col dialetto Grbl (G94,
    fine M2, niente M30)."""
    r = client.post("/api/cnc/pcb/job",
                    json={**PCB, "machine_id": "genmitsu_3018_rex"})
    assert r.status_code == 201, r.text
    job_id = r.json()["job_id"]
    gc = client.get(f"/api/cnc/jobs/{job_id}/gcode").text
    assert "G94" in gc and "M2" in gc
    assert "M30" not in gc and "M7" not in gc
    # Origine in basso a sinistra: fori spostati di +2.5 mm
    assert "G0 X32.5 Y17.5 Z5" in gc and "G0 X42.5 Y27.5 Z5" in gc


def test_pcb_job_201_defaults_no_holes(client):
    """201 con body minimale (senza fori/tracce): job READY, G-code non
    vuoto (resta il contorno); il drill vuoto non e' un errore, solo un
    avviso in preview."""
    r = client.post("/api/cnc/pcb/job",
                    json={"machine_id": "makera_z1pro"})
    assert r.status_code == 201, r.text
    job_id = r.json()["job_id"]
    job = client.get(f"/api/cnc/jobs/{job_id}").json()
    assert job["status"] == "ready"
    gc = client.get(f"/api/cnc/jobs/{job_id}/gcode").text
    assert gc.strip() and "M30" in gc
    assert any("drill: nessun cerchio" in w
               for w in job["preview"]["warnings"])


def test_pcb_job_404_unknown_machine(client):
    """Macchina ignota -> 404 (verificata prima di generare qualcosa)."""
    r = client.post("/api/cnc/pcb/job",
                    json={**PCB, "machine_id": "cnc_inesistente"})
    assert r.status_code == 404
    assert "machine not found" in r.json()["detail"]


@pytest.mark.parametrize(
    "body",
    [
        {**PCB, "width_mm": 10.0},
        {**PCB, "corner_radius_mm": 99.0},
        {**PCB, "trace_svg": "!!"},
    ],
)
def test_pcb_job_422_bad_params(client, body):
    """Parametri non validi -> 422 (mai 500), come nell'anteprima."""
    r = client.post("/api/cnc/pcb/job",
                    json={**body, "machine_id": "makera_z1pro"})
    assert r.status_code == 422
    assert r.json()["detail"]


def test_pcb_job_422_board_bigger_than_bed(client):
    # Basetta 250x150 mm fuori dal piano Makera (200x200): 422 col
    # motivo, prima di generare il toolpath.
    r = client.post("/api/cnc/pcb/job",
                    json={"width_mm": 250.0, "height_mm": 150.0,
                          "machine_id": "makera_z1pro"})
    assert r.status_code == 422
    assert ("basetta 250x150 mm esce dall'area di lavoro di makera_z1pro "
            "(200 x 200 mm)") in r.json()["detail"]


def test_pcb_job_201_board_fits_genmitsu_bed(client):
    # La stessa basetta 250x150 mm sta sul piano Genmitsu (300x180):
    # 201 READY, nessun avviso di area di lavoro in preview.
    r = client.post("/api/cnc/pcb/job",
                    json={"width_mm": 250.0, "height_mm": 150.0,
                          "machine_id": "genmitsu_3018_rex"})
    assert r.status_code == 201, r.text
    job_id = r.json()["job_id"]
    job = client.get(f"/api/cnc/jobs/{job_id}").json()
    assert job["status"] == "ready"
    # nessun foro nel disegno: il drill vuoto e' solo un avviso; la
    # basetta sta nel piano: nessun avviso di area di lavoro
    assert any("drill: nessun cerchio" in w
               for w in job["preview"]["warnings"])
    assert not any("area di lavoro" in w
                   for w in job["preview"]["warnings"])
