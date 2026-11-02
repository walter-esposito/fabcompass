"""Snapmaker U1 (Moonraker) multicolore + fotocamera interna, slicing e
pacchetto Bambu multicolore. Formati verificati su U1 reale e su
u1-klipper (print_task_config.py, virtual_sdcard.py, timelapse.py)."""

import asyncio
import io
import json
import zipfile

import httpx
import pytest

from app.services.connections import MoonrakerClient, PrinterOfflineError
from app.services.connections import moonraker as mr
from app.services.fdm import slicer

HOST = "192.168.1.107"

PRINT_TASK_CONFIG = {
    "filament_vendor": ["Generic", "Generic", "NONE", "Generic"],
    "filament_type": ["PLA", "PLA", "PLA", "PETG"],
    "filament_color_rgba": ["FFFFFFFF", "E65100FF", "000000FF", "2D9E59FF"],
    "filament_exist": [True, True, False, True],
}


def _u1_handler(record, objects=("print_task_config", "timelapse"), photo=None):
    state = {"photo_version": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        record.append((request.method, path, request.content, dict(request.url.params)))
        if path == "/printer/info":
            return httpx.Response(200, json={"result": {"state": "ready"}})
        if path == "/printer/objects/list":
            return httpx.Response(200, json={"result": {"objects": list(objects)}})
        if path == "/printer/objects/query":
            return httpx.Response(200, json={"result": {"status": {"print_task_config": PRINT_TASK_CONFIG}}})
        if path == "/server/files/metadata":
            return httpx.Response(200, json={"result": {"filament_weight": [1.5, 0.0, 2.25],
                                                        "filament_used_mm": [500, 0, 750],
                                                        "nozzle_diameter_list": [0.4, 0.4, 0.4, 0.4]}})
        if path == "/printer/print/start":
            return httpx.Response(200, json={"result": "ok"})
        if path == "/printer/gcode/script":
            return httpx.Response(200, json={"result": "ok"})
        if path == "/server/webcams/list":
            return httpx.Response(200, json={"result": {"webcams": [
                {"name": "usb", "enabled": True, "snapshot_url": "/webcam2/?action=snapshot"}]}})
        if path == "/server/files/roots":
            return httpx.Response(200, json={"result": [
                {"name": "gcodes", "path": "/userdata/gcodes"},
                {"name": "camera", "path": "/oem/printer_data/camera"}]})
        if path == "/server/mqtt/publish":
            state["photo_version"] += 1
            return httpx.Response(200, json={"result": {"topic": "camera/request"}})
        if path == f"/server/files/camera/{mr.INTERNAL_SNAPSHOT_NAME}":
            v = state["photo_version"]
            headers = {"last-modified": f"v{v}", "content-length": "4", "content-type": "image/jpeg"}
            return httpx.Response(200, headers=headers, content=b"" if request.method == "HEAD" else (photo or b"jpg%d" % v))
        return httpx.Response(404, json={"message": "non trovato"})

    return handler


def _run(handler, fn):
    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler),
                                     base_url=f"http://{HOST}:7125", timeout=2.0) as http:
            return await fn(MoonrakerClient(HOST, client=http))
    return asyncio.run(main())


def test_u1_testine_dal_print_task_config():
    rec = []
    out = _run(_u1_handler(rec), lambda c: c.filaments())
    assert [f["slot"] for f in out] == [0, 1, 3]  # testina 3 vuota
    assert out[0] == {"slot": 0, "label": "Testina 1 · Generic", "type": "PLA",
                      "color": "#FFFFFF", "external": False}
    assert out[2]["type"] == "PETG" and out[2]["color"] == "#2D9E59"


def test_u1_avvio_con_mappa_testine():
    """T0 -> testina 4, T2 -> testina 2, T1 non usato: MAP_TABLE + grammi."""
    rec = []
    _run(_u1_handler(rec), lambda c: c.start("pezzo_ab12.gcode", mapping=[3, None, 1]))
    scripts = [json.loads(body)["script"] for m, p, body, _ in rec if p == "/printer/gcode/script"]
    assert scripts == [
        'SDCARD_PRINT_FILE_WITH_PARAMETERS FILENAME="pezzo_ab12.gcode" MAP_TABLE=[[0,3],[2,1]] '
        "FILAMENT_USED_G=[1.5,0.0,2.25] FILAMENT_USED_MM=[500.0,0.0,750.0] "
        "NOZZLE_DIAMETER_LIST=[0.4,0.4,0.4,0.4]"
    ]
    assert not any(p == "/printer/print/start" for _, p, _, _ in rec)


def test_u1_testina_inesistente():
    with pytest.raises(PrinterOfflineError, match="testina 5"):
        _run(_u1_handler([]), lambda c: c.start("x.gcode", mapping=[4]))


def test_klipper_senza_print_task_config_avvio_normale():
    rec = []
    _run(_u1_handler(rec, objects=()), lambda c: c.start("x.gcode", mapping=[2]))
    assert any(p == "/printer/print/start" for _, p, _, _ in rec)


def test_u1_tutte_le_fotocamere_e_scatto_interno(monkeypatch):
    monkeypatch.setattr(mr, "INTERNAL_MIN_INTERVAL_S", 0.0)
    rec = []

    async def fn(c):
        cams = await c.cameras()
        frame = await c.camera_snapshot("internal")
        return cams, frame

    cams, frame = _run(_u1_handler(rec), fn)
    assert cams == [{"id": "internal", "name": "Fotocamera interna"},
                    {"id": "webcam:usb", "name": "Webcam usb"}]
    assert frame == b"jpg1"
    pub = [json.loads(body) for m, p, body, _ in rec if p == "/server/mqtt/publish"]
    assert pub[0]["topic"] == "camera/request"
    assert pub[0]["payload"]["method"] == "camera.take_a_photo"
    assert pub[0]["payload"]["params"]["filepath"] == "/oem/printer_data/camera/orcaforge_live.jpg"


def test_klipper_senza_fotocamere_usa_il_default():
    def handler(request):
        if request.url.path == "/printer/objects/list":
            return httpx.Response(200, json={"result": {"objects": []}})
        if request.url.path == "/server/webcams/list":
            return httpx.Response(200, json={"result": {"webcams": []}})
        return httpx.Response(404)

    cams = _run(handler, lambda c: c.cameras())
    assert cams == [{"id": "default", "name": "Fotocamera"}]


# ------------------------------------------------------------ slicing


def _mc_project(path, extruders=(1, 2), colors=("#FF0000", "#0000FF")):
    objs = "".join(
        f'<object id="{i + 1}"><metadata key="extruder" value="{e}"/></object>'
        for i, e in enumerate(extruders))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Metadata/model_settings.config", f"<config>{objs}</config>")
        z.writestr("Metadata/project_settings.config",
                   json.dumps({"filament_colour": list(colors), "filament_type": ["PLA"] * len(colors)}))


def test_project_filaments_multicolore(tmp_path):
    p = tmp_path / "due.3mf"
    _mc_project(p)
    assert slicer.project_filaments(p) == [{"color": "#FF0000", "type": "PLA"},
                                           {"color": "#0000FF", "type": "PLA"}]
    # oggetto su un filamento oltre la lista colori: conta comunque
    _mc_project(p, extruders=(1, 3), colors=("#FF0000",))
    assert len(slicer.project_filaments(p)) == 3
    assert slicer.project_filaments(tmp_path / "x.stl") == []


def test_gcode_filaments_segna_quelli_usati(tmp_path):
    g = tmp_path / "p.gcode"
    g.write_text(
        "G1 X1\n; filament used [g] = 1.20, 0.00, 3.40\n"
        "; filament_type = PLA;PLA;PETG\n"
        "; filament_colour = #FF0000FF;#00FF00;#0000FF\n"
        '; filament_settings_id = "Snapmaker PLA @U1";"Snapmaker PLA @U1";"Generic PETG"\n',
        encoding="utf-8")
    out = slicer.gcode_filaments(g)
    assert [f["used"] for f in out] == [True, False, True]
    assert out[0] == {"index": 0, "type": "PLA", "color": "#FF0000",
                      "preset": "Snapmaker PLA @U1", "grams": 1.2, "used": True}
    assert out[2]["type"] == "PETG"


def test_gcode_to_3mf_multicolore_elenca_i_filamenti_usati():
    from app.services.connections.bambu_lan import gcode_to_3mf

    gcode = (b"G28\n; filament used [mm] = 400.0, 0.0, 900.0\n"
             b"; filament used [g] = 1.20, 0.00, 2.70\n"
             b"; filament_type = PLA;PLA;PETG\n; filament_colour = #FF0000;#00FF00;#0000FF\n"
             b"; filament_ids = GFA00;GFA00;GFG99\n")
    info = zipfile.ZipFile(io.BytesIO(gcode_to_3mf(gcode))).read("Metadata/slice_info.config").decode()
    assert '<filament id="1" tray_info_idx="GFA00" type="PLA" color="#FF0000" used_m="0.40" used_g="1.20"/>' in info
    assert '<filament id="3" tray_info_idx="GFG99" type="PETG"' in info
    assert 'id="2"' not in info  # non usato
    assert '<metadata key="weight" value="3.90"/>' in info
