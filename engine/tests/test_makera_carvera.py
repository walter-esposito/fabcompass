"""Makera Carvera e Carvera Air (2026-12-06), senza macchina vera.

Ogni valore e' preso dal firmware ufficiale MakeraInc/CarveraFirmware
v1.0.9: riga "model = C1, 1, ..." / "model = CA1, 2, ..."
(SimpleShell::model_command), uscite e soft endstop da config.default (C1)
e config2.default (CA1), campi della risposta "diagnose" da
Kernel::get_diagnose_string. Il simulatore z1_sim fa la parte della
macchina con model="C1" / "CA1".
"""

import json
from pathlib import Path

import pytest

from app.services.cnc import machine, makera_link, makera_models, z1proto
from app.services.cnc.makera_post import MakeraPost
from app.services.cnc.postprocessor import Move
from z1_sim import Z1Sim

PROFILES = Path(__file__).resolve().parents[1] / "profiles/machines"


def _profile(pid: str) -> dict:
    return json.loads((PROFILES / f"{pid}.json").read_text(encoding="utf-8"))


def _mac(sim, pid="makera_carvera"):
    p = _profile(pid)
    p["connection"] = {"type": "tcp", "host": "127.0.0.1", "port": sim.port}
    return p


@pytest.fixture()
def c1():
    s = Z1Sim(model="C1", soft_limits=True, start_mpos=(-200.0, -120.0, -10.0))
    s.start()
    yield s
    s.stop()


@pytest.fixture()
def ca1():
    s = Z1Sim(model="CA1", soft_limits=True, start_mpos=(-150.0, -100.0, -10.0))
    s.start()
    yield s
    s.stop()


# ------------------------------------------------------------ riga model

def test_riga_model_carvera():
    assert z1proto.parse_model("model = C1, 1, 5, 0") == ("C1", 1, 5, None)
    assert z1proto.parse_model("model = CA1, 2, 0, 0") == ("CA1", 2, 0, None)
    # la Z1 resta com'era
    assert z1proto.parse_model("model = Z1 Pro, 4, 4, 0, Idle") == ("Z1 Pro", 4, 4, "Idle")
    assert makera_models.get(1)["key"] == "C1" and makera_models.get(2)["key"] == "CA1"
    assert makera_models.get(None, "CA1")["key"] == "CA1"
    assert makera_models.get(99, "boh") is None


def test_handshake_carvera(c1):
    link = makera_link.MakeraLink("127.0.0.1", c1.port, timeout=3.0)
    try:
        assert link.model_id == 1 and link.model["key"] == "C1"
        assert link.status()["state"] == "Idle"
    finally:
        link.close()


# -------------------------------------------------------------- corsa

def test_corsa_carvera_piu_lunga_della_z1(c1):
    # -300 in X e' fuori dalla Z1 (-206) ma dentro la Carvera (-371)
    st = machine.machine_goto(_mac(c1), {"X": -300.0})
    assert st["mpos"][0] == pytest.approx(-300.0)
    with pytest.raises(ValueError, match="fuori dalla corsa"):
        machine.machine_goto(_mac(c1), {"X": -380.0})


def test_jog_carvera_air_fermato_al_suo_limite(ca1):
    st = machine.machine_jog(_mac(ca1, "makera_carvera_air"), {"X": -500.0}, 1000)
    assert st["mpos"][0] == pytest.approx(-302.0)
    assert st["state"] == "Idle"


def test_safe_z_carvera_alla_quota_di_sgombero(c1):
    st = machine.machine_safe_z(_mac(c1))
    assert st["mpos"][2] == pytest.approx(-3.0)
    assert "G53 G0 Z-3" in c1.commands_seen


# -------------------------------------------------------------- uscite

def test_uscite_carvera(c1):
    m = _mac(c1)
    st = machine.machine_set_output(m, "vacuum", True)
    assert "M801" in c1.commands_seen and st["outputs"]["vacuum"] is True
    st = machine.machine_set_output(m, "air", True)
    assert "M7" in c1.commands_seen and st["outputs"]["air"] is True
    st = machine.machine_set_output(m, "light", True)
    assert st["outputs"]["light"] is True
    st = machine.machine_set_output(m, "air", False)
    assert "M9" in c1.commands_seen and st["outputs"]["air"] is False
    # niente ionizzatore ne' ventola sulla Carvera
    assert "antistatic" not in st["outputs"] and "fan" not in st["outputs"]
    with pytest.raises(ValueError, match="non ha questa uscita"):
        machine.machine_set_output(m, "antistatic", True)


def test_uscite_carvera_air(ca1):
    m = _mac(ca1, "makera_carvera_air")
    st = machine.machine_set_output(m, "fan", True)
    assert "M801" in ca1.commands_seen and st["outputs"]["fan"] is True
    for name in ("air", "vacuum", "antistatic"):
        with pytest.raises(ValueError, match="non ha questa uscita"):
            machine.machine_set_output(m, name, True)


def test_diagnose_per_modello():
    z1 = "{S:0,0|V:1,30|F:1,50|G:1,0,0,1,80}"
    assert z1proto.parse_diag(z1) == {"light": True, "vacuum": True, "fan": True, "air": True}
    c1 = "{S:0,0|V:1,80|F:1,50|G:1,0,0,0,0|T:0|R:0|C:0}"
    assert z1proto.parse_diag(c1, makera_models.MODELS[1]["diag"]) == {
        "light": True, "vacuum": True, "air": False}
    ca1 = "{S:0,0|V:1,100|F:0,0|G:0,0,0,0,0|T:0}"
    assert z1proto.parse_diag(ca1, makera_models.MODELS[2]["diag"]) == {"light": False, "fan": True}


# ---------------------------------------------------- profilo sbagliato

def test_profilo_z1_su_una_carvera_rifiutato(c1):
    z1 = _mac(c1, "makera_z1pro")
    with pytest.raises(RuntimeError, match="risponde una Makera Carvera"):
        machine.machine_status(z1)


def test_profilo_carvera_air_su_una_carvera_rifiutato(c1):
    with pytest.raises(RuntimeError, match="scegli il profilo Makera Carvera"):
        machine.machine_status(_mac(c1, "makera_carvera_air"))


# ------------------------------------------------------ post-processor

def _gcode(pid: str) -> list:
    moves = [Move(m="M3", s=12000), Move(g="G1", x=1.0, y=2.0, z=-0.5, f=500.0)]
    return MakeraPost(_profile(pid)).to_gcode(moves).splitlines()


def test_post_carvera_aria_m7_m9():
    lines = _gcode("makera_carvera")
    assert "M7" in lines and "M9" in lines
    assert not any(ln.startswith(("M331", "M332")) for ln in lines)
    assert lines.index("M9") < lines.index("M30")


def test_post_carvera_air_senza_aria():
    lines = _gcode("makera_carvera_air")
    assert not any(ln.split()[0] in ("M7", "M9", "M331.1", "M332.1") for ln in lines)


def test_post_z1_invariato():
    lines = _gcode("makera_z1pro")
    assert "M331.1 S50" in lines and "M332.1" in lines and "M7" not in lines


def test_lavoro_senza_aria_toglie_m7():
    data = "\n".join(_gcode("makera_carvera")).encode()
    assert b"M7\n" not in machine.without_air(data)


# ------------------------------------------------------------- profili

@pytest.mark.parametrize("pid,key,bed", [
    ("makera_carvera", "C1", (360.0, 240.0)), ("makera_carvera_air", "CA1", (300.0, 200.0)),
])
def test_profili_carvera(pid, key, bed):
    p = _profile(pid)
    model = makera_models.by_key(key)
    assert p["makera_model"] == key and p["makera"]["model"] == key
    assert set(p["makera"]["outputs"]) == set(model["outputs"])
    assert p["makera"]["camera"] is False
    assert p["spindle"]["max_rpm"] == model["max_rpm"]
    # l'area dichiarata sta dentro la corsa del firmware
    for ax, size in zip("XY", bed):
        lo, hi = model["limits"][ax]
        assert (p["bed"]["x"], p["bed"]["y"])["XY".index(ax)] == size <= hi - lo + 1
    laser = _profile(pid + "_laser")
    assert laser["makera_model"] == key and laser["postprocessor"] == "makera_laser"
    assert laser["laser"]["wavelength_nm"] == 450


def test_z1pro_profilo_tutte_le_uscite():
    p = _profile("makera_z1pro")
    assert set(p["makera"]["outputs"]) == set(makera_models.MODELS[4]["outputs"])
    assert p["makera"]["camera"] is True
