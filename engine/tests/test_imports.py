"""Import progetto (wave 1A): POST /api/imports/prepare + allegati.

Copre:
- import CNC NC (primario .nc + allegato): 201 ready, preview dry-run da
  parse_nc, metadati (source/notes/dimensions/tools), file in
  DESIGNS_DIR/imp_<job_id>/, mai il path assoluto dell'allegato in risposta;
- import LASER NC (.gcode con M3/M5): 201 ready, laser_on sui work paths;
- import CNC DXF: 201 ready via pipeline esistente (gcode in GCODE_DIR);
- import FDM STL: 202 draft + worker E2E (OrcaSlicer, se disponibile),
  metadati intatti dopo READY;
- errori 400 (no files / nessun primario), 404 (macchina ignota);
- download allegato (200 contenuto + nome, 404 fuori range, 400 negativo);
- unit test parse_nc (G91, G0/G1 modali, tools, laser M3/M5, commenti).
"""

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.imports import parse_nc


# E2E FDM solo se OrcaSlicer e' disponibile (stesso marker dei test FDM).
ORCA = os.environ.get("ORCASLICER_PATH", "")
needs_slicer = pytest.mark.skipif(
    not (ORCA and os.path.exists(ORCA)),
    reason="OrcaSlicer assente (impostare ORCASLICER_PATH per il test E2E)",
)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con cartelle job isolate (DESIGNS_DIR/GCODE_DIR patchati)."""
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    with TestClient(main_mod.app) as c:
        yield c


def _post_import(client, machine_id, files, **fields):
    data = {"machine_id": machine_id}
    data.update(fields)
    return client.post("/api/imports/prepare", data=data, files=files)


# ---------------------------------------------------------------------------
# Import CNC / LASER / DXF / FDM
# ---------------------------------------------------------------------------


def test_import_cnc_nc_primary_and_attachment(client):
    """CNC: .nc primario + allegato .pdf -> 201 ready, NC resta design+gcode,
    metadati makerables, dimensioni dal bbox, allegato senza path assoluto."""
    nc = ("G21\nG90\nG17\nT1\nG0 X0 Y0 Z5\nG1 Z-1 F200\nG1 X50 Y0 F600\n"
          "G1 X50 Y30\nG1 X0 Y30\nG1 X0 Y0\nG0 Z5\nT2\nG0 X100 Y0\n"
          "G1 X150 Y0 F800\nG1 X150 Y40\nG0 Z5\nM30\n").encode()
    pdf = b"%PDF-1.4 nota di lavorazione"
    files = [("files", ("vise.nc", nc, "text/plain")),
             ("files", ("note.pdf", pdf, "application/pdf"))]
    resp = _post_import(
        client, "makera_z1pro", files,
        source_url="https://makerables.com/projects/vise",
        title="Vise in legno", author="Mario",
        license="CC BY-SA 4.0", tags="clamping, legno, v1",
        instructions="Tornire prima l'asse",
        finishing="Carteggiare e olio di lino",
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    job_id = body["id"]
    assert body["process"] == "cnc" and body["machine_id"] == "makera_z1pro"
    assert body["name"] == "Vise in legno"
    assert body["status"] == "ready"
    assert "preview" not in body  # la preview e' dell'endpoint dedicato
    # Il file NC resta il design E il G-code del job (nessuna rigenerazione).
    assert body["design_file"].endswith("vise.nc")
    assert body["gcode_path"] == body["design_file"]
    # File streamato in DESIGNS_DIR/imp_<job_id>/ con contenuto integro.
    p = Path(body["design_file"])
    assert p.parent.name.startswith("imp_")
    assert p.read_bytes() == nc
    # Metadati "fonte" (makerables).
    assert body["source"]["url"] == "https://makerables.com/projects/vise"
    assert body["source"]["title"] == "Vise in legno"
    assert body["source"]["author"] == "Mario"
    assert body["source"]["license"] == "CC BY-SA 4.0"
    assert body["source"]["tags"] == ["clamping", "legno", "v1"]
    assert body["source"]["imported_at"]
    assert body["notes"] == {
        "instructions": "Tornire prima l'asse",
        "finishing": "Carteggiare e olio di lino",
    }
    # Dimensioni dal bbox del NC: 150 x 40, Z max 5 -> dentro il bed 200x200x100.
    d = body["dimensions"]
    assert d["width_mm"] == 150.0 and d["depth_mm"] == 40.0
    assert d["height_mm"] == 5.0 and d["fits_bed"] is True
    assert d["bed"] == {"x": 200, "y": 200, "z": 100}
    assert body["tools"] == ["T1", "T2"]
    # Allegato: solo nome/dimensione/indice (mai il path assoluto).
    assert body["attachments"] == [
        {"name": "note.pdf", "size": len(pdf), "index": 0}
    ]
    raw = resp.text
    pdf_path = p.parent / "note.pdf"
    assert str(pdf_path) not in raw
    assert str(pdf_path).replace("\\", "\\\\") not in raw


def test_import_laser_gcode(client):
    """LASER: .gcode con M3/M5 -> 201 ready, laser_on sui work paths,
    bed laser senza vincolo in Z (z=0)."""
    gcode = ("G21\nG90\nM3\nG0 X0 Y0\nG1 X100 Y0 F1500\nG1 X100 Y50\n"
             "G1 X0 Y50\nM5\nG0 X0 Y0\nM2\n").encode()
    resp = _post_import(
        client, "mecpow_x5pro",
        [("files", ("taglio.gcode", gcode, "text/plain"))],
        title="Taglio MDF",
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["process"] == "laser" and body["status"] == "ready"
    assert body["gcode_path"] == body["design_file"]
    d = body["dimensions"]
    assert d["width_mm"] == 100.0 and d["depth_mm"] == 50.0
    assert d["height_mm"] == 0.0 and d["fits_bed"] is True
    assert d["bed"] == {"x": 600, "y": 600, "z": 0}
    assert body["tools"] is None  # nessun T-code nel G-code laser
    assert body["notes"] is None
    assert body["attachments"] is None
    assert body["source"]["title"] == "Taglio MDF"
    assert body["source"]["tags"] == []
    assert "imported_at" in body["source"]
    # Preview del job: work paths col laser acceso, rapid spenti.
    prev = client.get(f"/api/laser/jobs/{body['id']}/preview").json()
    work = [p for p in prev["paths"] if not p["rapid"]]
    rapids = [p for p in prev["paths"] if p["rapid"]]
    assert work and all(p["laser_on"] for p in work)
    assert rapids and all(not p["laser_on"] for p in rapids)


def test_import_cnc_dxf_via_pipeline(client, tmp_path):
    """CNC + DXF: 201 ready via la pipeline esistente (stesso flusso di
    create_cnc_job); gcode in GCODE_DIR, dialetto Makera; da DXF le
    dimensioni non sono derivabili (la pipeline non espone il bbox)."""
    import ezdxf

    doc = ezdxf.new()
    doc.modelspace().add_lwpolyline(
        [(0, 0), (10, 0), (10, 10), (0, 10)], close=True)
    dxf_path = tmp_path / "rettangolo.dxf"
    doc.saveas(str(dxf_path))
    resp = _post_import(
        client, "makera_z1pro",
        [("files", ("rettangolo.dxf", dxf_path.read_bytes(),
                    "image/vnd.dxf"))],
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    job_id = body["id"]
    assert body["status"] == "ready"
    assert body["name"] == "rettangolo.dxf"  # senza title: basename primario
    assert body["design_file"].endswith("rettangolo.dxf")
    # G-code scritto in GCODE_DIR (patchato a tmp) dalla pipeline.
    assert body["gcode_path"].endswith(f"{job_id}.nc")
    gcode = Path(body["gcode_path"]).read_text(encoding="utf-8")
    assert "M331.1 S50" in gcode and "M30" in gcode  # dialetto Makera
    assert body["dimensions"] is None
    assert body["source"] is None
    assert body["notes"] is None
    # Preview del job coerente: ci sono work paths (non rapid).
    prev = client.get(f"/api/cnc/jobs/{job_id}/preview").json()
    assert any(not p.get("rapid") for p in prev["paths"])


def _cube_stl_bytes() -> bytes:
    """Cubo 10x10x10 (ASCII STL): stessa tabella facet di test_fdm
    (_CUBE_FACES), validata E2E con lo slicer reale."""
    faces = [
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
    lines = ["solid box"]
    for a, b, c in faces:
        lines += ["  facet normal 0 0 0", "    outer loop"]
        for pt in (a, b, c):
            lines.append("      vertex %d %d %d" % pt)
        lines += ["    endloop", "  endfacet"]
    lines.append("endsolid box")
    return "\n".join(lines).encode()


@needs_slicer
def test_import_fdm_stl_e2e(client):
    """FDM + STL: 202 draft + worker (slicer reale) fino a READY; i
    metadati impostati all'import restano intatti dopo il worker."""
    stl = _cube_stl_bytes()
    txt = b"manuale di montaggio"
    resp = _post_import(
        client, "bambu_lab_a1_mini",
        [("files", ("cubo.stl", stl, "model/stl")),
         ("files", ("manuale.txt", txt, "text/plain"))],
        title="Cubo di prova", tags="test",
        finishing="Rimovere supporti",
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    job_id = body["id"]
    assert body["process"] == "fdm" and body["status"] == "draft"
    assert "preview" not in body and "error" not in body
    assert body["name"] == "Cubo di prova"
    d = body["dimensions"]
    assert d["width_mm"] == 10.0 and d["depth_mm"] == 10.0
    assert d["height_mm"] == 10.0
    assert d["fits_bed"] is True and d["bed"] == {"x": 180, "y": 180, "z": 180}
    assert body["attachments"] == [
        {"name": "manuale.txt", "size": len(txt), "index": 0}
    ]
    assert body["source"]["title"] == "Cubo di prova"

    # Il worker porta il job a READY (slicer reale; polling sul detail).
    deadline = time.monotonic() + 180
    last = None
    while time.monotonic() < deadline:
        last = client.get(f"/api/fdm/jobs/{job_id}").json()
        if last["status"] in ("ready", "error"):
            break
        time.sleep(2)
    assert last is not None and last["status"] == "ready", last
    assert Path(last["gcode_path"]).exists()
    # Metadati intatti anche dopo che il worker ha completato.
    assert last["dimensions"]["fits_bed"] is True
    assert last["source"]["title"] == "Cubo di prova"
    assert last["notes"]["finishing"] == "Rimovere supporti"
    # Allegato scaricabile anche dopo READY.
    dl = client.get(f"/api/imports/{job_id}/attachments/0")
    assert dl.status_code == 200 and dl.content == txt


# ---------------------------------------------------------------------------
# Errori e download allegati
# ---------------------------------------------------------------------------


def test_import_no_files_400(client):
    """Nessun file (campo 'files' assente) -> 400 con messaggio italiano."""
    resp = client.post(
        "/api/imports/prepare", data={"machine_id": "makera_z1pro"})
    assert resp.status_code == 400
    assert "Almeno un file" in resp.json()["detail"]


def test_import_no_primary_400(client):
    """File senza estensioni riconosciute -> 400 (nessun primario)."""
    files = [("files", ("nota.txt", b"nessun file riconosciuto",
                        "text/plain")),
             ("files", ("foto.jpg", b"\xff\xd8fake", "image/jpeg"))]
    resp = _post_import(client, "makera_z1pro", files)
    assert resp.status_code == 400
    assert "Nessun file primario" in resp.json()["detail"]


def test_import_unknown_machine_404(client):
    """Macchina ignota -> 404 (come i POST esistenti)."""
    files = [("files", ("x.nc", b"G21\n", "text/plain"))]
    resp = _post_import(client, "no_such_machine", files)
    assert resp.status_code == 404


def test_import_attachment_download(client):
    """GET allegato: 200 con contenuto + nome originale; 404 fuori range o
    job ignoto; 400 indice negativo."""
    nc = b"G21\nG90\nT1\nG0 X10 Y0\nG1 X20 Y0\nM30\n"
    pdf = b"%PDF-1.4 allegato"
    resp = _post_import(
        client, "makera_z1pro",
        [("files", ("piano.nc", nc, "text/plain")),
         ("files", ("plan.pdf", pdf, "application/pdf"))],
    )
    assert resp.status_code == 201, resp.text
    job_id = resp.json()["id"]
    dl = client.get(f"/api/imports/{job_id}/attachments/0")
    assert dl.status_code == 200
    assert dl.content == pdf
    cd = dl.headers.get("content-disposition", "")
    assert 'filename="plan.pdf"' in cd
    assert dl.headers["content-type"].startswith("application/pdf")
    assert client.get(f"/api/imports/{job_id}/attachments/1").status_code == 404
    assert client.get(f"/api/imports/{job_id}/attachments/-1").status_code == 400
    assert client.get("/api/imports/00000000/attachments/0").status_code == 404


# ---------------------------------------------------------------------------
# Unit test parse_nc
# ---------------------------------------------------------------------------


def _write_nc(tmp_path, text: str, name: str = "unit.nc") -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_parse_nc_g91_incremental(tmp_path):
    """G91 (incrementale): i movimenti si sommano alla posizione corrente."""
    nc = _write_nc(tmp_path, "G21\nG91\nG1 X10 Y0 F1000\nG1 X10\nG1 Y5\n")
    r = parse_nc(nc, is_laser=False)
    # X 0..20 (due incrementi di 10), Y 0..5.
    assert r["dimensions"]["width_mm"] == 20.0
    assert r["dimensions"]["depth_mm"] == 5.0
    assert r["tools"] == []
    assert r["est_time_min"] > 0


def test_parse_nc_modal_g0_g1_and_tools(tmp_path):
    """G0/G1 modali: le righe senza G ripetono l'ultimo comando; gli
    utensili in ordine di apparizione; layers dai Z distinti."""
    nc = _write_nc(
        tmp_path,
        "G90\nT1\nG0 X0 Y0\nX10 Y0\nX10 Y10\nT2\nG1 Z-2\nX0 Y10\nT3\nX0 Y0\n",
    )
    r = parse_nc(nc, is_laser=False)
    assert r["tools"] == ["T1", "T2", "T3"]
    assert r["layers"] == [-2.0, 0.0]
    assert r["dimensions"]["width_mm"] == 10.0
    assert r["dimensions"]["depth_mm"] == 10.0
    assert r["dimensions"]["height_mm"] == 0.0  # massimo Z (0, mai il -2)
    # Primo path rapid (modalita' G0), poi due work path (T2 e T3).
    assert [p["rapid"] for p in r["paths"]] == [True, False, False]
    assert [p["tool"] for p in r["paths"]] == ["T1", "T2", "T3"]


def test_parse_nc_laser_on_off(tmp_path):
    """M3/M5 (solo laser): laser_on=True sui work path, False sui rapid;
    su CNC il campo laser_on non e' presente."""
    nc = _write_nc(tmp_path, "G90\nM3\nG1 X50 Y0 F1200\nM5\nG0 X0 Y0\n")
    r = parse_nc(nc, is_laser=True)
    work = [p for p in r["paths"] if not p["rapid"]]
    rapids = [p for p in r["paths"] if p["rapid"]]
    assert work and all(p["laser_on"] for p in work)
    assert rapids and all(not p["laser_on"] for p in rapids)
    r2 = parse_nc(nc, is_laser=False)
    assert all("laser_on" not in p for p in r2["paths"])


def test_parse_nc_comments_ignored(tmp_path):
    """Commenti ';' e '(...)' ignorati: non contano parole spazzatura."""
    nc = _write_nc(
        tmp_path,
        "G90 ; posizionamento\nT1 (utensile piana)\nG0 X0 Y0\n"
        "G1 X10 Y0 F800 ; taglio\n",
    )
    r = parse_nc(nc, is_laser=False)
    assert r["tools"] == ["T1"]
    assert r["dimensions"]["width_mm"] == 10.0
    assert r["est_time_min"] > 0


# ---------------------------------------------------------------------------
# Supporti FDM (query ?supports): process_overrides nel job (wave F1)
# ---------------------------------------------------------------------------


def test_import_fdm_supports_on_process_overrides(client, monkeypatch,
                                                  tmp_path):
    """importPrepare FDM con ?supports=on: job.process_overrides forma
    esatta; il worker (dry-run) lo porta a READY senza mutare il campo."""
    gcode = tmp_path / "gcode" / "imp_fake.gcode"

    def fake_generate(dest, machine, *args, **kwargs):
        gcode.write_text("G28\nG1 X0.0 Y0.0 Z0.2 F1000\n", encoding="utf-8")
        return {"gcode_path": str(gcode),
                "preview": {"paths": [], "layers": []}}

    monkeypatch.setattr(main_mod.fdm_pipeline, "generate", fake_generate)
    resp = client.post(
        "/api/imports/prepare",
        params={"supports": "on"},
        data={"machine_id": "bambu_lab_a1_mini", "title": "Cubo supporti"},
        files=[("files", ("cubo.stl", _cube_stl_bytes(), "model/stl"))],
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    ov = body["process_overrides"]
    assert ov == {"supports": "on", "enable_support": True,
                  "support_type": "normal"}
    deadline = time.monotonic() + 10
    last = {}
    while time.monotonic() < deadline:
        last = client.get(f"/api/fdm/jobs/{body['id']}").json()
        if last.get("status") in ("ready", "error"):
            break
        time.sleep(0.2)
    assert last.get("status") == "ready", last
    assert last["process_overrides"] == ov


def test_import_fdm_supports_invalid_422(client):
    """?supports fuori da on|off|auto su macchina FDM -> 422 (validazione
    prima dello streaming: nessuna cartella staging lasciata indietro)."""
    resp = client.post(
        "/api/imports/prepare",
        params={"supports": "sconosciuto"},
        data={"machine_id": "bambu_lab_a1_mini"},
        files=[("files", ("cubo.stl", _cube_stl_bytes(), "model/stl"))],
    )
    assert resp.status_code == 422, resp.text


def test_import_cnc_supports_ignored(client):
    """CNC: ?supports e' ignorato (cnc/laser non gestiscono i supporti):
    nessun campo process_overrides nella risposta, nemmeno con un valore
    fuori dominio (mai 422)."""
    nc = b"G90\nT1\nG0 X0 Y0\nG1 X10 Y0\nM30\n"
    for params in ({"supports": "on"}, {"supports": "sconosciuto"}):
        resp = client.post("/api/imports/prepare", params=params,
                           data={"machine_id": "makera_z1pro"},
                           files=[("files", ("piano.nc", nc, "text/plain"))])
        assert resp.status_code == 201, resp.text
        assert "process_overrides" not in resp.json()
