"""Lavori salvati su disco (2026-11-21): le stampe preparate non si perdono
quando il motore si riavvia."""

import gzip
import json

from fastapi.testclient import TestClient

from app import config
from app import main as main_mod
from app.models import Job, JobStatus, Process
from app.services.jobstore import INTERRUPTED, JobStore


def _job(tmp_path, jid="a1", status=JobStatus.DRAFT, process=Process.FDM, gcode=True):
    g = None
    if gcode:
        g = tmp_path / f"{jid}.gcode"
        g.write_text("G1 X1\n", encoding="utf-8")
    return Job(id=jid, name="gatto.3mf", process=process, design_file="x.3mf",
               machine_id="snapmaker_u1", status=status, created="2026-11-21T10:00:00+00:00",
               gcode_path=str(g) if g else None)


def test_salva_rilegge_e_aggiorna(tmp_path):
    d = tmp_path / "jobs"
    s = JobStore(lambda: d)
    job = _job(tmp_path)
    s[job.id] = job
    assert (d / "a1.json.gz").exists()
    # il worker finisce: stato e anteprima cambiano DENTRO il job
    job.status = JobStatus.READY
    job.preview = {"paths": [{"points": [[0, 0, 0.2], [10, 0, 0.2]]}], "warnings": []}
    assert s.flush() == 1 and s.flush() == 0          # solo se cambiato
    job.preview["warnings"].append("attento")          # avviso aggiunto dopo
    assert s.flush() == 1

    s2 = JobStore(lambda: d)                           # "riavvio"
    assert s2.load() == 1
    back = s2["a1"]
    assert back.status == JobStatus.READY and back.preview == job.preview
    assert back.name == "gatto.3mf" and back.gcode_path == job.gcode_path


def test_job_a_meta_diventa_errore_e_quelli_senza_file_spariscono(tmp_path):
    d = tmp_path / "jobs"
    s = JobStore(lambda: d)
    s["a1"] = _job(tmp_path, "a1", JobStatus.DRAFT)
    s["c1"] = _job(tmp_path, "c1", JobStatus.DRAFT, Process.CNC)
    gone = _job(tmp_path, "g1", JobStatus.READY)
    s["g1"] = gone
    (tmp_path / "g1.gcode").unlink()                   # G-code cancellato a mano
    (d / "rotto.json.gz").write_bytes(b"non gzip")

    s2 = JobStore(lambda: d)
    assert s2.load() == 2
    assert s2["a1"].status == JobStatus.ERROR and s2["a1"].error == INTERRUPTED
    assert s2["c1"].status == JobStatus.FAILED
    assert "g1" not in s2 and not (d / "g1.json.gz").exists()
    # lo stato "interrotto" e' gia' su disco
    raw = json.loads(gzip.open(d / "a1.json.gz").read())
    assert raw["status"] == "error"


def test_pop_cancella_il_file(tmp_path):
    d = tmp_path / "jobs"
    s = JobStore(lambda: d)
    s["a1"] = _job(tmp_path)
    assert s.pop("a1").id == "a1" and not (d / "a1.json.gz").exists()
    assert s.pop("nessuno", None) is None


def test_api_riavvio_elenco_e_elimina(tmp_path):
    # i lavori in memoria lasciati dagli altri test (massimo 50 tenuti)
    # farebbero scartare questo come il piu' vecchio
    dict.clear(main_mod._JOBS)
    job = _job(tmp_path, "zz9", JobStatus.READY)
    job.preview = {"paths": [], "layers": [0.2]}
    s = JobStore(lambda: config.JOBS_DIR)
    s[job.id] = job                                    # salvato da un motore "di prima"
    assert job.id not in main_mod._JOBS
    with TestClient(main_mod.app) as c:                # l'avvio lo rilegge
        ids = [j["id"] for j in c.get("/api/fdm/jobs").json()]
        assert "zz9" in ids
        assert c.get("/api/fdm/jobs/zz9/preview").json()["layers"] == [0.2]
        assert c.get("/api/fdm/jobs/zz9/gcode").text.startswith("G1")
        assert c.delete("/api/fdm/jobs/zz9").json() == {"deleted": "zz9"}
        assert c.get("/api/fdm/jobs/zz9").status_code == 404
        assert c.delete("/api/fdm/jobs/zz9").status_code == 404
    assert not (config.JOBS_DIR / "zz9.json.gz").exists()
