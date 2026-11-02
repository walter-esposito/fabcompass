import json

from app.services.fdm import presets


def _write(root, vendor, kind, data):
    d = root / vendor / kind
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{data['name']}.json").write_text(json.dumps(data), encoding="utf-8")


def test_piatto_texturizzato_a_zero_prende_la_temperatura_del_liscio(tmp_path):
    """Profili Snapmaker U1: solo hot_plate_temp, textured a 0 dalla base
    generica -> il G-code usciva con il piatto a 0 gradi."""
    presets._index.cache_clear()
    _write(tmp_path, "V", "machine", {"name": "M", "layer_change_gcode": "G92 E0"})
    _write(tmp_path, "V", "process", {"name": "P"})
    _write(tmp_path, "V", "filament", {
        "name": "base", "textured_plate_temp": ["0"], "textured_plate_temp_initial_layer": ["0"],
        "hot_plate_temp": ["60"], "hot_plate_temp_initial_layer": ["60"],
    })
    _write(tmp_path, "V", "filament", {
        "name": "PLA", "inherits": "base",
        "hot_plate_temp": ["55"], "hot_plate_temp_initial_layer": ["55"],
    })
    _write(tmp_path, "V", "filament", {
        "name": "PETG", "inherits": "base", "textured_plate_temp": ["70"],
        "textured_plate_temp_initial_layer": ["70"],
    })
    system = {"vendor": "V", "machine": "M", "process": "P", "filament": "PLA"}

    _, _, f = presets.build_system_presets(tmp_path, system)
    assert f["textured_plate_temp"] == ["55"]
    assert f["textured_plate_temp_initial_layer"] == ["55"]

    # un valore gia' definito non si tocca
    _, _, f = presets.build_system_presets(tmp_path, system, filament_name="PETG")
    assert f["textured_plate_temp"] == ["70"]
    presets._index.cache_clear()


def test_cornice_di_esclusione_kobra_3_rimossa():
    from app.services.fdm.presets import _drop_border_exclusion

    m = {"printable_area": ["0x0", "255x0", "255x255", "0x255"],
         "bed_exclude_area": ["0x0", "255x0", "255x255", "0x255", "0x0",
                              "2x2", "2x253", "253x253", "253x2", "2x2"]}
    _drop_border_exclusion(m)
    assert m["bed_exclude_area"] == []
    # zona vera (es. angolo del cestino) resta
    m = {"printable_area": ["0x0", "255x0", "255x255", "0x255"],
         "bed_exclude_area": ["0x0", "20x0", "20x20", "0x20"]}
    _drop_border_exclusion(m)
    assert m["bed_exclude_area"] == ["0x0", "20x0", "20x20", "0x20"]


def test_piatto_di_serie_nel_process():
    import inspect
    from app.services.fdm import presets

    src = inspect.getsource(presets.build_system_presets)
    assert 'p["curr_bed_type"]' in src and presets.DEFAULT_BED_TYPE == "Textured PEI Plate"
