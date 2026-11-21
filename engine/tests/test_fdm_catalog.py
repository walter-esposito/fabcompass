"""Catalogo stampanti di OrcaSlicer (services/fdm/catalog.py) e
compatibilita' dei preset (presets.list_presets / condition_ok): albero di
preset finto, non serve OrcaSlicer installato."""

import json

import pytest
from fastapi.testclient import TestClient

from app import config
from app.services.fdm import catalog, presets


def _w(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture()
def root(tmp_path):
    r = tmp_path / "profiles"
    _w(r / "Vend.json", {"name": "Vend Co"})
    _w(r / "Vend/machine/vend_common.json", {
        "type": "machine", "name": "vend_common", "instantiation": "false",
        "gcode_flavor": "klipper", "printable_height": "250",
        "layer_change_gcode": [";AFTER_LAYER_CHANGE\n"]})
    for noz in ("0.4", "0.6"):
        _w(r / f"Vend/machine/Vend P1 {noz} nozzle.json", {
            "type": "machine", "name": f"Vend P1 {noz} nozzle", "inherits": "vend_common",
            "instantiation": "true", "printer_model": "Vend P1", "nozzle_diameter": [noz],
            "printable_area": ["0x0", "230x0", "230x210", "0x210"],
            "printer_notes": "MODEL_P1",
            "default_print_profile": f"0.20mm Standard @P1 {noz}",
            "default_filament_profile": ["Vend PLA @P1"]})
        _w(r / f"Vend/process/0.20mm Standard @P1 {noz}.json", {
            "type": "process", "name": f"0.20mm Standard @P1 {noz}", "instantiation": "true",
            "compatible_printers": [f"Vend P1 {noz} nozzle"]})
    # solo per condizione (come Prusa MK4S): vale per lo 0.4
    _w(r / "Vend/process/0.10mm Fine @P1.json", {
        "type": "process", "name": "0.10mm Fine @P1", "instantiation": "true",
        "compatible_printers": [],
        "compatible_printers_condition": "printer_notes=~/.*MODEL_P1.*/ and nozzle_diameter[0]==0.4"})
    _w(r / "Vend/filament/Vend PLA @P1.json", {
        "type": "filament", "name": "Vend PLA @P1", "instantiation": "true",
        "compatible_printers": ["Vend P1 0.4 nozzle"], "hot_plate_temp": ["60"]})
    _w(r / "OrcaFilamentLibrary/filament/Generic PLA @System.json", {
        "type": "filament", "name": "Generic PLA @System", "instantiation": "true",
        "compatible_printers": [], "hot_plate_temp": ["55"], "textured_plate_temp": ["55"]})
    yield r
    catalog._machines.cache_clear()
    presets._index.cache_clear()
    presets._list_presets.cache_clear()


def test_condizioni_di_compatibilita():
    m = {"printer_notes": "x PRINTER_MODEL_MK4S y", "nozzle_diameter": ["0.4"],
         "single_extruder_multi_material": "1"}
    ok = presets.condition_ok
    assert ok("printer_notes=~/.*PRINTER_MODEL_MK4S.*/ and nozzle_diameter[0]==0.4", m)
    assert not ok("printer_notes=~/.*COREONE.*/ and nozzle_diameter[0]==0.4", m)
    assert not ok("printer_notes=~/.*MK4S.*/ and nozzle_diameter[0]==0.6", m)
    assert ok("printer_notes!~/.*COREONE.*/", m)
    assert ok("printer_notes=~/.*MK4S.*/ and single_extruder_multi_material", m)
    assert not ok("single_extruder_multi_material", {"single_extruder_multi_material": "0"})
    assert not ok("nozzle_diameter[0]>0.3", m)  # forma non riconosciuta: escluso


def test_preset_comuni_e_per_condizione(root):
    l4 = presets.list_presets(root, "Vend", "Vend P1 0.4 nozzle")
    assert l4["process"] == ["0.10mm Fine @P1", "0.20mm Standard @P1 0.4"]
    # quelli del produttore prima, poi i comuni @System
    assert l4["filament"] == ["Vend PLA @P1", "Generic PLA @System"]
    l6 = presets.list_presets(root, "Vend", "Vend P1 0.6 nozzle")
    assert l6["process"] == ["0.20mm Standard @P1 0.6"]
    assert l6["filament"] == ["Generic PLA @System"]


def test_catalogo_e_profilo(root):
    vendors = catalog.list_catalog(root)
    assert [v["name"] for v in vendors] == ["Vend Co"]
    (model,) = vendors[0]["models"]
    assert model["model"] == "Vend P1"
    assert [e["nozzle"] for e in model["variants"]] == [0.4, 0.6]
    assert model["variants"][0]["bed"] == {"x": 230.0, "y": 210.0, "z": 250.0}

    p = catalog.make_profile(root, "Vend", "Vend P1 0.4 nozzle")
    assert p["id"] == "orca_vend_vend_p1_0_4_nozzle"
    assert p["name"] == "Vend P1" and p["brand"] == "Vend Co" and p["process"] == "fdm"
    assert p["slicer"]["system"] == {"vendor": "Vend", "machine": "Vend P1 0.4 nozzle",
                                     "process": "0.20mm Standard @P1 0.4", "filament": "Vend PLA @P1"}
    assert p["connection"]["suggested"] == "moonraker" and p["gcode_dialect"] == "klipper"

    p6 = catalog.make_profile(root, "Vend", "Vend P1 0.6 nozzle")
    assert p6["name"] == "Vend P1 (ugello 0.6 mm)"
    # il filamento del produttore non vale per lo 0.6: si ripiega sul generico
    assert p6["slicer"]["system"]["filament"] == "Generic PLA @System"

    with pytest.raises(catalog.CatalogError):
        catalog.make_profile(root, "Vend", "Non esiste")


def test_preset_per_la_cli(root):
    system = {"vendor": "Vend", "machine": "Vend P1 0.4 nozzle",
              "process": "0.20mm Standard @P1 0.4", "filament": "Vend PLA @P1"}
    m, _p, f = presets.build_system_presets(root, system)
    # G-code in lista -> testo (Prusa: la CLI usciva con -100)
    assert isinstance(m["layer_change_gcode"], str) and "G92 E0" in m["layer_change_gcode"]
    # piatto texturizzato non definito -> temperatura del piatto liscio, non 45 C
    assert f["textured_plate_temp"] == ["60"]


def test_api_catalogo(root, monkeypatch):
    from app import main

    monkeypatch.setattr(main, "_orca_profiles_root", lambda: root)
    c = TestClient(main.app)
    r = c.get("/api/machines/catalog")
    assert r.status_code == 200 and r.json()["available"] and r.json()["count"] == 2
    assert r.json()["vendors"][0]["models"][0]["variants"][0]["added"] is False

    r = c.post("/api/machines/catalog", json={"vendor": "Vend", "preset": "Vend P1 0.4 nozzle"})
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    assert (config.USER_MACHINES_DIR / f"{mid}.json").is_file()
    assert any(m["id"] == mid for m in c.get("/api/machines").json())
    assert c.get("/api/machines/catalog").json()["vendors"][0]["models"][0]["variants"][0]["added"] is True
    assert c.post("/api/machines/catalog", json={"vendor": "Vend", "preset": "Vend P1 0.4 nozzle"}).status_code == 201
    assert c.post("/api/machines/catalog", json={"vendor": "Vend", "preset": "X"}).status_code == 422

    # riletto all'avvio
    main.MACHINES.pop(mid)
    main._load_user_machines()
    assert mid in main.MACHINES

    assert c.delete(f"/api/machines/{mid}").status_code == 200
    assert mid not in main.MACHINES and not (config.USER_MACHINES_DIR / f"{mid}.json").exists()
    assert c.delete("/api/machines/snapmaker_u1").status_code == 409
    assert c.delete("/api/machines/nessuna").status_code == 404


def test_api_cnc_e_laser_a_mano():
    from app import main

    c = TestClient(main.app)
    r = c.post("/api/machines/custom", json={"process": "laser", "name": "Il mio laser",
                                             "x": 400, "y": 400, "max_power_w": 10})
    assert r.status_code == 201, r.text
    las = r.json()
    assert las["id"] == "custom_laser_il_mio_laser" and las["postprocessor"] == "grbl_laser"
    assert las["laser"]["max_power_w"] == 10 and las["laser"]["s_max"] == 1000
    # i preset materiali del laser si adattano alla potenza
    pres = c.get(f"/api/laser/presets?machine_id={las['id']}")
    assert pres.status_code == 200 and pres.json()["materials"]

    r = c.post("/api/machines/custom", json={"process": "cnc", "name": "CNC garage",
                                             "x": 300, "y": 300, "z": 80, "max_rpm": 12000})
    assert r.status_code == 201 and r.json()["spindle"]["max_rpm"] == 12000
    assert r.json()["postprocessor"] == "grbl_generic"

    assert c.post("/api/machines/custom", json={"process": "cnc", "name": "x", "x": 5, "y": 300}).status_code == 422
    assert c.post("/api/machines/custom", json={"process": "fdm", "name": "x", "x": 300, "y": 300}).status_code == 422
    assert c.post("/api/machines/custom", json={"process": "cnc", "name": "", "x": 300, "y": 300}).status_code == 422
