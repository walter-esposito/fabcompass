"""OrcaSlicer 2.5+ ha solo i profili .opc: si usano quelli inclusi (2026-12-28),
e OrcaSlicer.app sul Mac."""

import json

from app import config
from app.services.fdm import catalog, presets, slicer

ITEMS = {"machine": [{"type": "machine", "name": "base", "gcode_flavor": "marlin"},
                     {"type": "machine", "name": "Prova 0.4", "inherits": "base", "printer_model": "Prova",
                      "printable_area": ["0x0", "200x0", "200x180", "0x180"], "printable_height": "150",
                      "nozzle_diameter": ["0.4"]}],
         "process": [{"name": "0.20 Prova", "compatible_printers": ["Prova 0.4"]}],
         "filament": [{"name": "PLA Prova", "compatible_printers": ["Prova 0.4"]}]}


def _bundle(root):
    (root / "Prova").mkdir(parents=True)
    for k, v in ITEMS.items():
        (root / "Prova" / f"{k}.tutti.json").write_text(json.dumps(v), encoding="utf-8")
    (root / "Prova.json").write_text('{"name": "Prova Srl"}', encoding="utf-8")
    (root / "VERSIONE").write_text("v0", encoding="utf-8")


def test_profili_inclusi_se_ci_sono_solo_gli_opc(monkeypatch, tmp_path):
    _bundle(tmp_path / "inclusi")
    monkeypatch.setattr(config, "ORCA_PROFILES_DIR", tmp_path / "inclusi")
    # come sul Mac: OrcaSlicer.app/Contents/{MacOS,Resources}
    own = tmp_path / "OrcaSlicer.app" / "Contents" / "Resources" / "profiles"
    own.mkdir(parents=True)
    exe = tmp_path / "OrcaSlicer.app" / "Contents" / "MacOS" / "OrcaSlicer"
    exe.parent.mkdir()
    exe.write_text("")
    (own / "Prova.opc").write_bytes(b"ZCRO")
    root = presets.resources_dir(str(exe))
    assert root == tmp_path / "inclusi" and presets.packaged_profiles(str(exe))
    flat = presets.flatten(root, "Prova", "machine", "Prova 0.4")
    assert flat["gcode_flavor"] == "marlin" and "inherits" not in flat
    assert presets.list_presets(root, "Prova", "Prova 0.4") == {"process": ["0.20 Prova"], "filament": ["PLA Prova"]}
    cat = catalog.list_catalog(root)
    assert [(v["name"], v["models"][0]["model"]) for v in cat] == [("Prova Srl", "Prova")]
    # se i JSON di OrcaSlicer ci sono, valgono i suoi
    (own / "Prova" / "machine").mkdir(parents=True)
    assert presets.resources_dir(str(exe)) == own


def test_orcaslicer_in_applicazioni(monkeypatch, tmp_path):
    app = tmp_path / "Applications" / "OrcaSlicer.app" / "Contents" / "MacOS" / "OrcaSlicer"
    app.parent.mkdir(parents=True)
    app.write_text("")
    monkeypatch.setattr(slicer.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(slicer.Path, "home", lambda: tmp_path)
    assert str(app) in slicer._mac_candidates("OrcaSlicer")
    assert all("OrcaSlicer.app" not in c for c in slicer._mac_candidates("AnycubicSlicerNext", True))
