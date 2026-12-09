"""Progetto .3mf preparato per un'altra stampante (2026-11-23): l'engine
dice per quale stampante era il file e a quale stampante di FabCompass
corrisponde. Lo slicing usa sempre i profili della stampante scelta."""

import io
import json
import zipfile

from fastapi.testclient import TestClient

from app.main import app
from app.services.fdm import slicer


def project(settings: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
        z.writestr("Metadata/project_settings.config", json.dumps(settings))
    return buf.getvalue()


KOBRA = {
    "printer_settings_id": "Anycubic Kobra X 0.4 nozzle",
    "printer_model": "Anycubic Kobra X",
    "print_settings_id": "0.20mm Standard @Anycubic Kobra X 0.4 nozzle",
    "layer_height": "0.2",
    "filament_settings_id": ["Anycubic PLA @Anycubic Kobra X 0.4 nozzle"],
}


def post(name: str, data: bytes) -> dict:
    r = TestClient(app).post("/api/fdm/project-info", files={"file": (name, data)})
    assert r.status_code == 200
    return r.json()


def test_progetto_della_kobra_x():
    info = post("cubo.3mf", project(KOBRA))
    assert info["printer"] == "Anycubic Kobra X"
    assert info["machine_id"] == "any_cubic_kobra_x"
    assert info["process_preset"].startswith("0.20mm Standard")


def test_stampante_che_orcaforge_non_ha():
    info = post("cubo.3mf", project({"printer_settings_id": "Stampante Sconosciuta 0.4",
                                     "printer_model": "Stampante Sconosciuta"}))
    assert info["printer"] == "Stampante Sconosciuta" and info["machine_id"] is None


def test_file_senza_stampante():
    assert post("cubo.3mf", project({"filament_colour": ["#FF0000"]}))["printer"] is None
    assert post("cubo.3mf", b"non e' uno zip")["printer"] is None
    assert post("cubo.stl", b"solid x")["printer"] is None
    assert slicer.project_printer(io.BytesIO(b"")) == {}
