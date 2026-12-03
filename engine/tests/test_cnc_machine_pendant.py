"""Controllo manuale Makera Z1 (2026-11-14): jog, vai a, origine pezzo,
alzata fresa, luce/aspirazione, pausa immediata, ricerca in rete.

Spunti dal pendant makera-z1-pendant (MIT), comandi verificati sul
firmware ufficiale MakeraZ1Firmware. Il simulatore e' fedele al firmware:
"model" SENZA ok, limiti di corsa -206..-1 / -102..-1 che mandano in
allarme, M223 limitato a 50..200.
"""

import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.cnc import machine, makera_link, z1proto
from z1_sim import Z1Sim


def _mac(sim):
    return {"id": "makera_z1pro", "gcode_dialect": "smoothieware",
            "connection": {"host": "127.0.0.1", "port": sim.port}}


@pytest.fixture()
def sim():
    s = Z1Sim(soft_limits=True, start_mpos=(-100.0, -100.0, -10.0))
    s.start()
    yield s
    s.stop()


def test_expects_ok_solo_per_gcode_e_dollaro():
    for line in ("G1 X1", "M220 S100", "$H", "$X", "G10 L20 P0 X0", "X5"):
        assert z1proto.expects_ok(line), line
    for line in ("model", "diagnose", "version", "suspend", "resume"):
        assert not z1proto.expects_ok(line), line


def test_handshake_senza_ok_non_blocca(sim):
    """Il firmware reale non manda "ok" dopo la riga model: il
    collegamento deve aprirsi subito (prima: timeout di 8 s)."""
    t0 = time.monotonic()
    link = makera_link.MakeraLink("127.0.0.1", sim.port, timeout=3.0)
    try:
        assert link.model_id == 4
        assert time.monotonic() - t0 < 1.5
        # nessun "ok" orfano: il comando successivo riceve il SUO ok
        link.command("G90")
        assert link.status()["state"] == "Idle"
    finally:
        link.close()


def test_jog_relativo_e_ritorno_g90(sim):
    st = machine.machine_jog(_mac(sim), {"X": 5.0, "Y": -2.5}, 1000)
    assert st["mpos"][0] == pytest.approx(-95.0)
    assert st["mpos"][1] == pytest.approx(-102.5)
    cmds = sim.commands_seen
    assert any(c.startswith("G91 G1") and "F1000" in c for c in cmds)
    assert cmds[-2] == "G90" or "G90" in cmds[-3:]


def test_jog_accorciato_al_limite_niente_allarme(sim):
    """Un passo oltre la corsa viene accorciato: la macchina si ferma al
    limite invece di andare in allarme (come il pendant)."""
    st = machine.machine_jog(_mac(sim), {"Z": 50.0}, 500)
    assert st["state"] == "Idle"
    assert st["mpos"][2] == pytest.approx(-1.0)


def test_goto_fuori_corsa_rifiutato_prima_di_muovere(sim):
    before = list(sim.mpos)
    with pytest.raises(ValueError, match="fuori dalla corsa"):
        machine.machine_goto(_mac(sim), {"X": 500.0})
    assert sim.mpos == before and sim.state == "Idle"


def test_zero_e_annulla(sim):
    mac = _mac(sim)
    st = machine.machine_zero(mac, {"X": 0.0, "Y": 0.0})
    assert st["wpos"][0] == pytest.approx(0.0) and st["wpos"][1] == pytest.approx(0.0)
    st = machine.machine_goto(mac, {"X": 10.0})
    assert st["mpos"][0] == pytest.approx(-90.0)
    # "annulla": ripristina il valore precedente dell'origine
    st = machine.machine_zero(mac, {"X": -90.0})
    assert st["wpos"][0] == pytest.approx(-90.0)


def test_goto_z_sale_prima_di_spostarsi(sim):
    mac = _mac(sim)
    machine.machine_zero(mac, {"X": 0.0, "Y": 0.0, "Z": 0.0})
    machine.machine_goto(mac, {"X": 20.0, "Z": 5.0})
    moves = [c for c in sim.commands_seen if c.startswith("G90 G0")]
    assert moves[-2:] == ["G90 G0 Z5.000", "G90 G0 X20.000"]


def test_safe_z_sotto_la_home(sim):
    st = machine.machine_safe_z(_mac(sim))
    assert st["mpos"][2] == pytest.approx(-2.0)
    assert "G53 G0 Z-2" in sim.commands_seen


def test_luce_e_aspirazione_lette_dalla_macchina(sim):
    mac = _mac(sim)
    st = machine.machine_set_output(mac, "light", True)
    assert sim.light and st["outputs"]["light"] is True
    st = machine.machine_set_output(mac, "vacuum", True)
    assert sim.vacuum and st["outputs"]["vacuum"] is True
    st = machine.machine_set_output(mac, "light", False)
    assert not sim.light and st["outputs"]["light"] is False
    with pytest.raises(ValueError):
        machine.machine_set_output(mac, "laser", True)


def test_soffio_aria_ventola_mandrino_letto_dalla_macchina(sim):
    """Sulla Z1 Pro M7 e' disattivato nel firmware: il soffio sul pezzo
    e' la ventola del mandrino (M811/M812), stato dal campo F di diagnose."""
    mac = _mac(sim)
    st = machine.machine_set_output(mac, "air", True)
    assert "M811" in sim.commands_seen and sim.air and st["outputs"]["air"] is True
    st = machine.machine_set_output(mac, "air", False)
    assert "M812" in sim.commands_seen and not sim.air and st["outputs"]["air"] is False
    assert "M7" not in sim.commands_seen


def test_ionizzatore_letto_dalla_macchina(sim):
    mac = _mac(sim)
    st = machine.machine_set_output(mac, "antistatic", True)
    assert "M331.4" in sim.commands_seen and sim.antistatic
    assert st["outputs"]["antistatic"] is True
    st = machine.machine_set_output(mac, "antistatic", False)
    assert not sim.antistatic and st["outputs"]["antistatic"] is False


def test_ventola_macchina_letta_dalla_macchina(sim):
    mac = _mac(sim)
    st = machine.machine_set_output(mac, "fan", True)
    assert "M801" in sim.commands_seen and sim.fan and st["outputs"]["fan"] is True
    st = machine.machine_set_output(mac, "fan", False)
    assert "M802" in sim.commands_seen and not sim.fan and st["outputs"]["fan"] is False


def test_lavoro_senza_soffio_aria():
    g = b"G21\nG90\nM331.1 S50\nM3 S10000\nG1 X1 F100\nM5\nM332.1\nM30\n"
    out = machine.without_air(g).decode().split("\n")
    assert not any(l.startswith("M331.1") for l in out)
    assert "M332.1" in out and "G1 X1 F100" in out


def test_lavoro_con_ionizzatore():
    g = b"G21\nM3 S10000\nG1 X1 F100\nM5\nM30\n"
    out = machine.with_antistatic(g).decode().split("\n")
    assert out[0] == "M331.4"
    assert out.index("M332.4") == out.index("M30") - 1


def test_post_makera_soffio_automatico_non_m7():
    from app.services.cnc.makera_post import MakeraPost
    from app.services.cnc.postprocessor import Move
    gc = MakeraPost({"air_assist": True}).to_gcode(
        [Move(m="M3", s=10000), Move(g="G1", x=1, f=100), Move(m="M5")]).split("\n")
    assert "M7" not in gc and "M9" not in gc
    assert gc.index("M331.1 S50") < gc.index("M3 S10000")
    assert gc.index("M332.1") < gc.index("M30")


def test_movimenti_solo_a_macchina_ferma(sim):
    sim.force_state("Run")
    with pytest.raises(RuntimeError, match="ferma"):
        machine.machine_jog(_mac(sim), {"X": 1.0}, 1000)


def test_pausa_e_ripresa_immediate(sim):
    sim.force_state("Run")
    assert machine.machine_feed_hold(_mac(sim))["state"] == "Hold"
    assert machine.machine_cycle_resume(_mac(sim))["state"] == "Idle"


def test_spindle_override_limitato_come_il_firmware(sim):
    st = machine.machine_spindle_override(_mac(sim), 300)
    assert st["spindle"][2] == 200.0


def test_parse_announce():
    a = machine.parse_announce("Makera_Z1P_ABC123,192.168.1.50,2222,0,Idle")
    assert a == {"name": "Makera_Z1P_ABC123", "host": "192.168.1.50",
                 "port": 2222, "busy": False, "state": "Idle"}
    assert machine.parse_announce("Z1,,2222", "10.0.0.7")["host"] == "10.0.0.7"
    assert machine.parse_announce("garbage") is None


def test_discover_ascolta_gli_annunci():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    def announce():
        time.sleep(0.3)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for _ in range(3):
                s.sendto(b"Makera_Z1P_T,127.0.0.1,2222,0,Idle", ("127.0.0.1", port))
                time.sleep(0.05)

    threading.Thread(target=announce, daemon=True).start()
    found = machine.discover(1.2, port=port)
    assert found == [{"name": "Makera_Z1P_T", "host": "127.0.0.1",
                      "port": 2222, "busy": False, "state": "Idle"}]


def test_api_jog_e_goto(sim, monkeypatch):
    monkeypatch.setattr(main_mod, "_effective_machine", lambda mid: _mac(sim))
    c = TestClient(main_mod.app)
    r = c.post("/api/cnc/machines/makera_z1pro/jog", json={"x": 1, "feed": 800})
    assert r.status_code == 200 and r.json()["mpos"][0] == pytest.approx(-99.0)
    r = c.post("/api/cnc/machines/makera_z1pro/goto", json={"x": 999})
    assert r.status_code == 422 and "corsa" in r.json()["detail"]
    r = c.post("/api/cnc/machines/makera_z1pro/jog", json={"x": 500})
    assert r.status_code == 422
    r = c.post("/api/cnc/machines/makera_z1pro/output", json={"name": "light", "on": True})
    assert r.status_code == 200 and r.json()["outputs"]["light"] is True


def test_api_connessione_makera_salvata(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "CONNECTIONS_CONFIG_PATH", tmp_path / "connections.json")
    c = TestClient(main_mod.app)
    assert c.get("/api/cnc/machines/makera_z1pro/connection").json()["host"] is None
    r = c.post("/api/cnc/machines/makera_z1pro/connection", json={"host": "192.168.1.50"})
    assert r.status_code == 200
    assert c.get("/api/cnc/machines/makera_z1pro/connection").json() == {
        "host": "192.168.1.50", "port": 2222}
    assert c.post("/api/cnc/machines/makera_z1pro/connection",
                  json={"host": " "}).status_code == 422
    assert c.post("/api/cnc/machines/genmitsu_3018_rex/connection",
                  json={"host": "1.2.3.4"}).status_code == 422


def test_post_makera_righe_entro_63_caratteri():
    """Il firmware Z1 riproducendo un file tiene 63 caratteri per riga."""
    from app.services.cnc.makera_post import MakeraPost, comment
    from app.services.cnc.postprocessor import Move
    moves = [Move(g="G0", x=0, y=0, z=5, comment="x" * 200),
             Move(g="G0", tool="T2"), Move(m="M3", s=10000),
             Move(g="G1", x=10.123456, y=20.5, z=-1.25, f=600)]
    gc = MakeraPost({}).to_gcode(moves)
    assert all(len(line) <= 63 for line in gc.splitlines())
    assert "CAMBIO UTENSILE MANUALE" in gc
    assert comment("  a   b ") == "; a b"


def test_invio_rifiutato_senza_utensile_attivo(sim):
    """M3 senza utensile attivo = allarme sulla Z1: l'invio si ferma prima
    con una spiegazione, e nessuna riga parte."""
    sim._tool = 0
    with pytest.raises(RuntimeError, match="utensile attivo"):
        machine._send_makera(_mac(sim), ["G21", "M3 S10000", "G1 X-90 F500"], "makera_z1pro")
    assert sim.lines_played == 0


def test_invio_con_utensile_attivo_parte(sim):
    out = machine._send_makera(_mac(sim), ["G21", "M3 S10000", "G1 X-90 F500", "M5"], "makera_z1pro")
    assert out["sent_lines"] == 4
