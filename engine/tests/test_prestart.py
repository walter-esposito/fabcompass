"""Scelte prima della stampa (fdm/prestart.py, 2026-12-14): livellamento,
calibrazione del flusso, vibrazioni. Bambu: campi del comando MQTT
project_file; Snapmaker U1: parametri di SDCARD_PRINT_FILE_WITH_PARAMETERS
(u1-klipper print_task_config.py)."""

import asyncio
import json

import pytest

from app import config
from app.services.connections.bambu_lan import BambuLanClient
from app.services.fdm import prestart

from tests.test_u1_multicolor import _run, _u1_handler


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    p = tmp_path / "fdm_prefs.json"
    monkeypatch.setattr(config, "FDM_PREFS_PATH", p)
    return p


def _bambu_payload(prepare=None):
    c = BambuLanClient("192.168.1.2", "SERIAL", "12345678")
    sent = []
    c._publish_print = lambda fields: sent.append(fields)
    kw = {"prepare": prepare} if prepare is not None else {}
    asyncio.run(c.start("pezzo.gcode.3mf", **kw))
    assert len(sent) == 1
    return sent[0]


def test_bambu_di_serie_come_prima():
    p = _bambu_payload()
    assert (p["bed_leveling"], p["flow_cali"], p["vibration_cali"]) == (True, False, False)
    assert asyncio.run(BambuLanClient("h", "s", "c").prestart_family()) == "bambu"


def test_bambu_scelte_nel_comando():
    p = _bambu_payload({"livellamento": False, "flusso": True, "vibrazioni": True})
    assert (p["bed_leveling"], p["flow_cali"], p["vibration_cali"]) == (False, True, True)
    assert p["command"] == "project_file"


def test_u1_scelte_nel_comando_con_mappa():
    rec = []
    _run(_u1_handler(rec), lambda c: c.start("a.gcode", mapping=[0],
                                             prepare={"livellamento": True, "flusso": False}))
    scripts = [json.loads(b)["script"] for m, p, b, _ in rec if p == "/printer/gcode/script"]
    assert len(scripts) == 1
    assert scripts[0].startswith('SDCARD_PRINT_FILE_WITH_PARAMETERS FILENAME="a.gcode" '
                                 "MAP_TABLE=[[0,0]] BED_LEVEL=1 FLOW_CALIBRATE=0 ")


def test_u1_scelte_senza_mappa_niente_map_table():
    """Senza testina scelta la U1 riceve comunque le scelte (prima partiva con
    /printer/print/start e il firmware saltava il livellamento)."""
    rec = []
    _run(_u1_handler(rec), lambda c: c.start("a.gcode", prepare={"livellamento": False, "flusso": True}))
    scripts = [json.loads(b)["script"] for m, p, b, _ in rec if p == "/printer/gcode/script"]
    assert len(scripts) == 1 and "MAP_TABLE" not in scripts[0]
    assert " BED_LEVEL=0 FLOW_CALIBRATE=1 " in scripts[0]
    assert not any(p == "/printer/print/start" for _, p, _, _ in rec)


def test_klipper_generico_senza_scelte():
    rec = []
    assert _run(_u1_handler(rec, objects=()), lambda c: c.prestart_family()) is None
    assert _run(_u1_handler([]), lambda c: c.prestart_family()) == "u1"
    _run(_u1_handler(rec, objects=()), lambda c: c.start("x.gcode", prepare={"livellamento": True}))
    assert any(p == "/printer/print/start" for _, p, _, _ in rec)


def test_scelte_salvate_per_stampante(prefs):
    assert prestart.get("a1", "bambu") == {"livellamento": True, "flusso": False, "vibrazioni": False}
    assert prestart.get("u1", "u1") == {"livellamento": True, "flusso": False}
    prestart.set_values("a1", "bambu", {"flusso": True})
    assert prestart.get("a1", "bambu")["flusso"] is True
    assert prestart.get("u1", "u1")["flusso"] is False
    with pytest.raises(ValueError, match="vibrazioni"):
        prestart.set_values("u1", "u1", {"vibrazioni": True})
    with pytest.raises(ValueError):
        prestart.set_values("x", None, {"livellamento": True})
    # convive con lo spurgo nello stesso file
    from app.services.fdm import purge
    purge.set_mode("a1", "riempimento")
    assert prestart.get("a1", "bambu")["flusso"] is True
    assert json.loads(prefs.read_text(encoding="utf-8"))["a1"]["purge"] == "riempimento"
    assert all(o["label"] and o["hint"] for f in ("bambu", "u1") for o in prestart.options(f))
    assert prestart.options(None) == []
