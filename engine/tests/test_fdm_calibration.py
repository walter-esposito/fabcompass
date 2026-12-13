"""Calibrazioni guidate FDM (services/fdm/calibration.py)."""

import pytest
import trimesh
from fastapi.testclient import TestClient

from app import main
from app.services.fdm import calibration as c


def test_spec_ranges():
    t = c.spec("temperatura", "PLA")
    assert t["values"][0] == 230 and t["values"][-1] == 190 and len(t["values"]) == 9
    assert c.spec("temperatura", "PETG")["values"][0] == 260
    assert c.spec("flusso")["values"] == [0.90, 0.95, 1.00, 1.05, 1.10]
    assert c.spec("pa")["end"] == 0.1 and c.spec("pa", bowden=True)["end"] == 1.0
    assert c.spec("retrazione")["values"][0] == 0.2
    with pytest.raises(c.CalibrationError):
        c.spec("boh")


@pytest.mark.parametrize("test", c.TESTS)
def test_models_sit_on_bed(test):
    m = c.build_model(c.spec(test))
    assert abs(m.bounds[0][2]) < 1e-6
    # STL valida, rileggibile
    again = trimesh.load(trimesh.util.wrap_as_stream(c.model_stl(c.spec(test))), file_type="stl")
    assert len(again.faces) > 0


GCODE = """; HEADER
M83
G1 E5 F300 ; spurgo
;LAYER_CHANGE
;Z:0.2
;TYPE:Outer wall
G1 X10 Y10 E0.5
G1 E-0.8 F2400
G1 X20 Y10
G1 E0.8
;LAYER_CHANGE
;Z:9.4
G1 X10 Y20 E0.5
G1 E-0.8
G1 E0.8
;LAYER_CHANGE
;Z:17.4
G1 X10 Y30 E0.5
; retraction_length = 0.8
"""


def _run(tmp_path, test, dialect="klipper"):
    p = tmp_path / "g.gcode"
    p.write_text(GCODE, encoding="utf-8")
    c.postprocess(str(p), c.spec(test), dialect)
    return p.read_text(encoding="utf-8")


def test_temperature_changes_per_segment(tmp_path):
    out = _run(tmp_path, "temperatura")
    temps = [ln for ln in out.splitlines() if ln.startswith("M104")]
    # z 0.2 (base) e 9.4 -> segmento 0 e 1, 17.4 -> segmento 2
    assert [t.split()[1] for t in temps] == ["S230", "S225", "S220"]


def test_pa_commands_by_dialect(tmp_path):
    k = _run(tmp_path, "pa", "klipper")
    assert "SET_PRESSURE_ADVANCE ADVANCE=0.0000" in k
    m = _run(tmp_path, "pa", "bambu")
    assert "M900 K0.0210" in m  # (9.4 - 1) * 0.1 / 40


def test_retraction_scaled_in_relative_mode(tmp_path):
    out = _run(tmp_path, "retrazione").splitlines()
    retr = [ln for ln in out if ln.startswith("G1 E-")]
    # z 0.2 -> 0.2 mm, z 9.4 -> segmento 2 = 0.6 mm
    assert retr == ["G1 E-0.2 F2400", "G1 E-0.6"]
    # lo spurgo prima del primo strato non cambia
    assert "G1 E5 F300 ; spurgo" in out


def test_flow_clusters():
    xs = [float(v) for a in (0, 25, 50) for v in range(a, a + 21)]
    assert c.flow_clusters(xs, 3) == [(0.0, 20.0), (25.0, 45.0), (50.0, 70.0)]


def test_result_values():
    assert c.result_value(c.spec("temperatura"), 2, {}) == {"temperature": 220.0}
    assert c.result_value(c.spec("flusso"), 3, {"flow_ratio": 0.98}) == {"flow_ratio": 1.029}
    assert c.result_value(c.spec("pa"), 12, {}) == {"pressure_advance": 0.03}
    assert c.result_value(c.spec("retrazione"), 4, {}) == {"retraction_length": 1.0}
    with pytest.raises(c.CalibrationError):
        c.result_value(c.spec("temperatura"), 99, {})


def test_store_and_overrides():
    c.save("u1", "PLA X", {"temperature": 215.0})
    c.save("u1", "PLA X", {"pressure_advance": 0.035})
    saved = c.get_saved("u1", "PLA X")
    assert saved["temperature"] == 215.0 and saved["pressure_advance"] == 0.035
    ov = c.filament_overrides(saved)
    assert ov["nozzle_temperature"] == ["215"]
    assert ov["pressure_advance"] == ["0.035"] and ov["enable_pressure_advance"] == ["1"]
    c.reset("u1", "PLA X")
    assert c.get_saved("u1", "PLA X") == {}


def test_api_rejects_machines_without_official_profile():
    with TestClient(main.app) as client:
        r = client.get("/api/fdm/calibration/fdm_generic")
        assert r.status_code == 422
        assert client.get("/api/fdm/calibration/nope").status_code == 404


def test_api_save_and_reset():
    with TestClient(main.app) as client:
        r = client.post("/api/fdm/calibration/save",
                        json={"machine_id": "snapmaker_u1", "test": "temperatura", "choice": 3})
        assert r.status_code == 200
        assert r.json()["value"] == {"temperature": 215.0}
        info = client.get("/api/fdm/calibration/snapmaker_u1").json()
        assert info["saved"]["temperature"] == 215.0
        assert info["effective"]["temperature"] == 215.0
        assert client.delete("/api/fdm/calibration/snapmaker_u1").json() == {"ok": True}
        assert client.get("/api/fdm/calibration/snapmaker_u1").json()["saved"] == {}


def test_pipeline_reads_slicer_summary(tmp_path):
    """Grammi per filamento e tempo stimato dal riepilogo di OrcaSlicer."""
    from app.services.fdm.pipeline import _duration_min, parse_gcode
    assert _duration_min(" 1h 2m 30s") == 62.5
    assert _duration_min(" 1d 0h 1m") == 1441.0
    g = tmp_path / "x.gcode"
    g.write_text("; model printing time: 6m 37s; total estimated time: 12m 11s\nG1 X1 Y1 E1\n"
                 "; filament used [g] = 1.50, 0.25\n", encoding="utf-8")
    p = parse_gcode(g)
    assert p["filament_g"] == [1.5, 0.25]
    assert p["est_time_min"] == 12.18


# ---------------------------------------- prova dei supporti (2026-12-10)

def test_prova_supporti_una_distanza_per_mensolina():
    import io
    import zipfile

    sp = c.spec("supporti")
    assert sp["values"] == list(c.SUPPORT_GAPS) and len(sp["values"]) == 5
    z = zipfile.ZipFile(io.BytesIO(c.support_3mf(sp)))
    ms = z.read("Metadata/model_settings.config").decode()
    for g in sp["values"]:
        assert f'key="support_top_z_distance" value="{g:.2f}"' in ms
    # i puntini dicono il numero: la mensolina 3 ha 3 puntini in cima
    m = c.support_ledge(3)
    top = m.vertices[m.vertices[:, 2] > 16.5]
    assert len(top) == 3 * 4 and m.bounds[0][2] == 0
    assert c.result_value(sp, 2, {}) == {"support_top_z": 0.18}
    assert c.process_overrides_saved({"support_top_z": 0.18}) == {"support_top_z_distance": "0.18"}
    assert c.process_overrides_saved({"temperature": 210.0}) == {}
    ps = c.process_set(sp)
    assert ps["enable_support"] == "1" and ps["support_type"] == "normal(auto)"


def test_api_supporto_in_un_altro_filamento(monkeypatch, tmp_path):
    import io
    import zipfile

    stl = c.support_ledge(1).export(file_type="stl")
    started = []

    async def fake_run(job_id, dest, machine, overrides=None):
        started.append((dest, overrides))

    monkeypatch.setattr(main, "_run_fdm_job", fake_run)
    monkeypatch.setattr(main, "DESIGNS_DIR", tmp_path)
    with TestClient(main.app) as client:
        def post(q, name="m.stl", data=stl, machine="bambu_lab_a1_mini"):
            return client.post(f"/api/fdm/jobs?{q}", data={"machine_id": machine},
                               files={"file": (name, data, "model/stl")})
        names = main._fdm_presets(main.MACHINES["bambu_lab_a1_mini"])["filament"]
        sup = next(n for n in names if "Support For PLA" in n)
        # servono i supporti accesi, un STL e una stampante con più filamenti
        assert post(f"supports=off&support_filament={sup}").status_code == 422
        assert post(f"supports=on&support_filament={sup}", name="m.3mf").status_code == 422
        assert post("supports=on&support_filament=Non esiste").status_code == 422
        monkeypatch.setattr(main, "_mixing_info", lambda m: {"available": False, "tools": 1})
        assert post(f"supports=on&support_filament={sup}").status_code == 422
        monkeypatch.setattr(main, "_mixing_info", lambda m: {"available": True, "tools": 4})
        r = post(f"supports=on&support_type=tree&support_filament={sup}")
        assert r.status_code == 202, r.text
    dest, ov = started[-1]
    assert dest.name.endswith("_supporto.3mf") and ov["support_filament"] == sup
    assert ov["process_set"]["support_interface_filament"] == "2"
    assert ov["process_set"]["support_top_z_distance"] == "0"
    z = zipfile.ZipFile(io.BytesIO(dest.read_bytes()))
    assert "#5B8DEF" in z.read("Metadata/project_settings.config").decode()


# ------------------- serie fine, interfaccia in un altro filamento (2026-12-13)

def test_supporti_serie_fine_altro_e_interfaccia():
    import io
    import zipfile

    fine = c.spec("supporti", variant="fine")
    assert fine["values"] == [0.0, 0.04, 0.08, 0.12, 0.16] and fine["variant"] == "fine"
    assert c.spec("supporti")["variant"] == "normale"
    with pytest.raises(c.CalibrationError):
        c.spec("supporti", variant="boh")
    # 0 è un valore valido: si salva e si applica
    assert c.result_value(fine, 0, {}) == {"support_top_z": 0.0}
    assert c.process_overrides_saved({"support_top_z": 0.0}) == {"support_top_z_distance": "0"}

    # altro: due filamenti nel progetto, interfaccia sul secondo a distanza 0,
    # ogni mensolina con la sua spaziatura; il valore va a parte
    other = c.spec("supporti", variant="altro")
    z = zipfile.ZipFile(io.BytesIO(c.support_3mf(other)))
    ms = z.read("Metadata/model_settings.config").decode()
    assert 'key="support_interface_spacing" value="0.30"' in ms and "support_top_z_distance" not in ms
    assert "#5B8DEF" in z.read("Metadata/project_settings.config").decode()
    ps = c.process_set(other)
    assert ps["support_interface_filament"] == "2" and ps["support_top_z_distance"] == "0"
    assert c.result_value(other, 2, {}) == {"support_interface_spacing_other": 0.3}
    # nelle stampe con un filamento solo il valore «altro» non conta
    assert c.process_overrides_saved({"support_interface_spacing_other": 0.3}) == {}
    assert c.support_other_set({"support_interface_spacing_other": 0.3})["support_interface_spacing"] == "0.3"
    assert c.support_other_set({})["support_interface_spacing"] == "0"

    # prova della spaziatura dell'interfaccia (un filamento)
    sp = c.spec("interfaccia")
    assert sp["values"] == [0.5, 0.3, 0.2, 0.0] and c.is_plate_test(sp)
    ms = zipfile.ZipFile(io.BytesIO(c.support_3mf(sp))).read("Metadata/model_settings.config").decode()
    assert 'key="support_interface_spacing" value="0.00"' in ms
    assert c.result_value(sp, 3, {}) == {"support_interface_spacing": 0.0}
    assert c.process_overrides_saved({"support_interface_spacing": 0.2}) == {"support_interface_spacing": "0.2"}


def test_api_prova_altro_filamento(monkeypatch, tmp_path):
    started = []

    async def fake_run(job_id, dest, machine, overrides=None):
        started.append((dest, overrides))

    monkeypatch.setattr(main, "_run_fdm_job", fake_run)
    monkeypatch.setattr(main, "DESIGNS_DIR", tmp_path)
    mid = "bambu_lab_a1_mini"
    names = main._fdm_presets(main.MACHINES[mid])["filament"]
    sup = next(n for n in names if "Support For PLA" in n)
    with TestClient(main.app) as client:
        body = {"machine_id": mid, "test": "supporti", "variant": "altro"}
        assert client.post("/api/fdm/calibration/job", json=body).status_code == 422   # manca il filamento
        monkeypatch.setattr(main, "_mixing_info", lambda m: {"available": False, "tools": 1})
        assert client.post("/api/fdm/calibration/job", json={**body, "support_filament": sup}).status_code == 422
        monkeypatch.setattr(main, "_mixing_info", lambda m: {"available": True, "tools": 4})
        assert client.post("/api/fdm/calibration/job", json={**body, "support_filament": "Non esiste"}).status_code == 422
        r = client.post("/api/fdm/calibration/job", json={**body, "support_filament": sup})
        assert r.status_code == 202, r.text
        dest, ov = started[-1]
        assert dest.suffix == ".3mf" and ov["support_filament"] == sup
        assert ov["process_set"]["support_interface_filament"] == "2"
        # salva a parte, e la stampa con il supporto in un altro filamento lo usa
        r = client.post("/api/fdm/calibration/save", json={**body, "choice": 1})
        assert r.status_code == 200 and r.json()["value"] == {"support_interface_spacing_other": 0.2}
        r = client.post("/api/fdm/calibration/save", json={"machine_id": mid, "test": "interfaccia", "choice": 1})
        assert r.json()["value"] == {"support_interface_spacing": 0.3}
        stl = c.support_ledge(1).export(file_type="stl")
        r = client.post(f"/api/fdm/jobs?supports=on&support_filament={sup}", data={"machine_id": mid},
                        files={"file": ("m.stl", stl, "model/stl")})
        assert r.status_code == 202, r.text
        ps = started[-1][1]["process_set"]
        assert ps["support_interface_spacing"] == "0.2" and ps["support_top_z_distance"] == "0"
        info = client.get(f"/api/fdm/calibration/{mid}").json()
        assert info["saved"]["support_interface_spacing_other"] == 0.2
        assert info["saved"]["support_interface_spacing"] == 0.3


def test_filamento_vero_e_magazzino():
    """Dopo il salvataggio si lega la prova a marca/tipo/colore; il Magazzino
    vede le bobine calibrate; due marche sullo stesso profilo non si
    sovrascrivono («Usa queste calibrazioni»)."""
    mid = "bambu_lab_a1_mini"
    with TestClient(main.app) as client:
        client.post("/api/my-machines", json={"machine_id": mid})
        rosso = client.post("/api/spools", json={"name": "Sunlu PLA+ rosso", "vendor": "Sunlu", "material": "PLA+",
                                                 "color": "#d01010", "initial_g": 1000}).json()["spool"]
        blu = client.post("/api/spools", json={"name": "Sunlu PLA+ blu", "vendor": "sunlu ", "material": "pla+",
                                               "color": "#1030d0", "initial_g": 1000}).json()["spool"]
        esun = client.post("/api/spools", json={"name": "eSun PLA", "vendor": "eSun", "material": "PLA",
                                                "color": "#ffffff", "initial_g": 1000}).json()["spool"]
        st = client.get("/api/spools/calibration").json()
        assert any(m["id"] == mid for m in st["machines"])
        row = next(r for r in st["spools"][rosso["id"]] if r["machine_id"] == mid)
        assert row["done"] == 0 and row["total"] == 3

        link = {"machine_id": mid, "vendor": "Sunlu", "material": "PLA+", "color": "#d01010", "color_name": "rosso"}
        for test, choice in (("temperatura", 1), ("flusso", 2), ("supporti", 0)):
            assert client.post("/api/fdm/calibration/save", json={"machine_id": mid, "test": test, "choice": choice}).status_code == 200
            r = client.post("/api/fdm/calibration/link", json={**link, "test": test})
            assert r.status_code == 200, r.text
        sunlu_temp = r.json()["linked"]["values"]["temperature"]
        st = client.get("/api/spools/calibration").json()
        r_rosso = next(r for r in st["spools"][rosso["id"]] if r["machine_id"] == mid)
        r_blu = next(r for r in st["spools"][blu["id"]] if r["machine_id"] == mid)
        r_esun = next(r for r in st["spools"][esun["id"]] if r["machine_id"] == mid)
        assert r_rosso["done"] == 3 and r_rosso["same_color"] and r_rosso["active"]
        assert r_blu["done"] == 3 and not r_blu["same_color"]          # stessa marca e tipo, altro colore
        assert r_esun["done"] == 0

        # eSun sullo stesso profilo: il profilo passa a eSun, Sunlu resta salvato
        assert client.post("/api/fdm/calibration/save", json={"machine_id": mid, "test": "temperatura", "choice": 3}).status_code == 200
        client.post("/api/fdm/calibration/link", json={"machine_id": mid, "test": "temperatura", "vendor": "eSun", "material": "PLA"})
        info = client.get(f"/api/fdm/calibration/{mid}").json()
        assert info["saved"]["filamento"] == "esun|pla" and "flow_ratio" not in info["saved"]
        st = client.get("/api/spools/calibration").json()
        assert not next(r for r in st["spools"][rosso["id"]] if r["machine_id"] == mid)["active"]
        r = client.post("/api/fdm/calibration/apply", json={"machine_id": mid, "key": "sunlu|pla+"})
        assert r.status_code == 200
        info = client.get(f"/api/fdm/calibration/{mid}").json()
        assert info["saved"]["temperature"] == sunlu_temp and info["saved"]["filamento"] == "sunlu|pla+"
        assert client.post("/api/fdm/calibration/apply", json={"machine_id": mid, "key": "x|y"}).status_code == 422
        assert client.post("/api/fdm/calibration/link", json={**link, "vendor": " ", "test": "flusso"}).status_code == 422


def test_calibrazione_rapida():
    """Un piatto con flusso (per oggetto), mensoline e torre della retrazione;
    salva i tre valori insieme e li lega al filamento."""
    import io as _io
    import zipfile
    sp = c.spec("rapida", "PLA", False)
    assert sp["flow"] == list(c.FLOW_FACTORS) and sp["support"] == list(c.SUPPORT_GAPS)
    assert c.is_plate_test(sp)
    ps = c.process_set(sp)
    assert ps["enable_support"] == "1" and ps["top_shell_layers"] == "5"
    data = c.plate_3mf(sp)
    with zipfile.ZipFile(_io.BytesIO(data)) as z:
        cfg = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".config"))
    assert cfg.count("print_flow_ratio") == 5 and cfg.count("support_top_z_distance") == 5
    vals = c.result_rapid(sp, {"flusso": 4, "supporti": 1, "retrazione": None}, {"flow_ratio": 0.98})
    assert vals == {"flow_ratio": round(0.98 * 1.10, 4), "support_top_z": 0.14}
    with pytest.raises(c.CalibrationError):
        c.result_rapid(sp, {}, {})
    mid = "bambu_lab_a1_mini"
    with TestClient(main.app) as client:
        r = client.post("/api/fdm/calibration/save-rapida",
                        json={"machine_id": mid, "flusso": 2, "supporti": 0, "retrazione": 3})
        assert r.status_code == 200, r.text
        v = r.json()["value"]
        assert v["support_top_z"] == 0.10 and v["retraction_length"] == 0.8 and "flow_ratio" in v
        assert client.post("/api/fdm/calibration/save-rapida", json={"machine_id": mid}).status_code == 422
        assert client.post("/api/fdm/calibration/save-rapida", json={"machine_id": mid, "flusso": 9}).status_code == 422
        r = client.post("/api/fdm/calibration/link", json={"machine_id": mid, "test": "rapida",
                                                           "vendor": "Sunlu", "material": "PLA"})
        tests = r.json()["linked"]["tests"]
        assert {"flusso", "supporti", "retrazione"} <= set(tests)
