"""Kobra X: slicing con lo slicer del produttore (Anycubic Slicer Next) e
consegna del file (apri nello slicer / cartella per la chiavetta USB)."""

import subprocess

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.fdm import slicer
from app.services.fdm.slicer import FdmSlicerError

KOBRA = {"name": "Anycubic Kobra X", "slicer": {
    "executable": "AnycubicSlicerNext", "env": "ANYCUBIC_SLICER_PATH_TEST",
    "search_paths": [], "required": True, "app": "Anycubic Slicer Next",
    "download_url": "https://example.invalid/asn"}}


def test_slicer_obbligatorio_non_ripiega_su_orcaslicer(monkeypatch, tmp_path):
    monkeypatch.delenv("ANYCUBIC_SLICER_PATH_TEST", raising=False)
    monkeypatch.setattr(slicer.shutil, "which",
                        lambda n: r"C:\OrcaSlicer\orca-slicer.exe" if "orca" in n.lower() else None)
    assert slicer.find_slicer(KOBRA) is None
    with pytest.raises(FdmSlicerError, match="Anycubic Slicer Next"):
        slicer.run_slicer(KOBRA, tmp_path / "a.stl", tmp_path / "job")


def _capture_cmd(monkeypatch, tmp_path):
    exe = tmp_path / "AnycubicSlicerNext.exe"
    exe.write_text("")
    monkeypatch.setenv("ANYCUBIC_SLICER_PATH_TEST", str(exe))
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 1, "", "stop")

    monkeypatch.setattr(slicer.subprocess, "run", fake_run)
    return seen


@pytest.mark.parametrize("name,arrange", [("cubo.stl", True), ("progetto.3mf", False)])
def test_stl_al_centro_3mf_dove_sta(monkeypatch, tmp_path, name, arrange):
    seen = _capture_cmd(monkeypatch, tmp_path)
    model = tmp_path / name
    model.write_bytes(b"solid x\nendsolid x\n")
    with pytest.raises(FdmSlicerError):
        slicer.run_slicer(KOBRA, model, tmp_path / "job")
    cmd = seen["cmd"]
    assert ("--arrange" in cmd) is arrange
    if arrange:
        assert cmd[cmd.index("--arrange") + 2] == str(model)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    monkeypatch.setattr(main_mod, "EXPORT_DIR", tmp_path / "Documents" / "FabCompass")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    gcode = tmp_path / "gcode" / "plate_1.gcode"

    def fake_generate(dest, machine, *args, **kwargs):
        gcode.write_text("G28\n", encoding="utf-8")
        return {"gcode_path": str(gcode), "preview": {"paths": [], "layers": []}}

    monkeypatch.setattr(main_mod.fdm_pipeline, "generate", fake_generate)
    launched = []
    monkeypatch.setattr(main_mod, "_launch", lambda cmd: launched.append(cmd))
    exe = tmp_path / "AnycubicSlicerNext.exe"
    exe.write_text("")
    monkeypatch.setenv("ANYCUBIC_SLICER_PATH", str(exe))
    with TestClient(main_mod.app) as c:
        c.launched = launched
        c.exe = exe
        yield c


def _job(client, machine_id):
    job = client.post("/api/fdm/jobs", data={"machine_id": machine_id},
                      files={"file": ("cubo.stl", b"solid x\nendsolid x\n", "model/stl")}).json()
    # la preparazione gira in background (202): con la suite lenta l'handoff
    # partiva prima del G-code e rispondeva 404 (test intermittente)
    import time
    for _ in range(100):
        if client.get(f"/api/fdm/jobs/{job['id']}").json().get("status") != "draft":
            break
        time.sleep(0.05)
    return job


def test_apri_in_anycubic_slicer_next(client, tmp_path):
    job = _job(client, "any_cubic_kobra_x")
    r = client.post(f"/api/fdm/jobs/{job['id']}/handoff", params={"action": "slicer"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["app"] == "Anycubic Slicer Next"
    assert body["file"] == f"cubo_{job['id']}.gcode"
    assert (tmp_path / "Documents" / "FabCompass" / body["file"]).read_text() == "G28\n"
    assert client.launched == [[str(client.exe), body["path"]]]


def test_slicer_del_produttore_solo_dove_serve(client):
    job = _job(client, "snapmaker_u1")
    r = client.post(f"/api/fdm/jobs/{job['id']}/handoff", params={"action": "slicer"})
    assert r.status_code == 409
    assert client.launched == []
    assert client.post(f"/api/fdm/jobs/{job['id']}/handoff",
                       params={"action": "altro"}).status_code == 422
