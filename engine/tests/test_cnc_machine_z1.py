"""Suite test fase 1 protocollo Makera Z1 (FabCompass, modulo CNC).

Copre il codec binario (z1proto), la sessione TCP (makera_link) e i comandi
macchina (machine) usando il simulatore Z1Sim come test-double (spec
engine/tests/_spec_z1_5.md, sezione "Test").
"""

import struct

import pytest

from app.services.cnc import machine
from app.services.cnc import makera_link
from app.services.cnc import z1proto
from z1_sim import Z1Sim


def _macchina(sim: Z1Sim) -> dict:
    """Profilo macchina di test puntante al simulatore locale."""
    return {
        "id": "makera_z1pro",
        "gcode_dialect": "smoothieware",
        "connection": {"host": "127.0.0.1", "port": sim.port},
    }


@pytest.fixture()
def z1sim():
    """Simulatore Z1 fresco per ogni test (start prima, stop dopo)."""
    sim = Z1Sim()
    sim.start()
    yield sim
    sim.stop()


# -- Codec (unitari, senza simulatore) --------------------------------------


def test_crc16_check_value():
    """Valore di controllo CRC-16/XMODEM."""
    assert z1proto.crc16(b"123456789") == 0x31C3


def test_codec_roundtrip():
    """Roundtrip encode/decode: frame 0xA2 con payload b'G1 X10'."""
    payload = b"G1 X10"
    raw = z1proto.encode_frame(z1proto.FRAME_TYPES["command"], payload)
    # header e footer fissi
    assert raw[:2] == b"\x86\x68"
    assert raw[-2:] == b"\x55\xaa"
    # LEN big-endian = 1 + len(payload) + 2 (TYPE + PAYLOAD + CRC)
    assert raw[2:4] == struct.pack(">H", 1 + len(payload) + 2)
    frames, res = z1proto.decode_stream(raw)
    assert len(frames) == 1
    assert frames[0].type == z1proto.FRAME_TYPES["command"]
    assert frames[0].payload == payload
    assert res == b""


def test_decode_stream_due_frame_consecutivi():
    """Due frame consecutivi si decodificano entrambi, in ordine."""
    raw = (
        z1proto.encode_frame(z1proto.FRAME_TYPES["command"], b"G1 X10")
        + z1proto.encode_frame(z1proto.FRAME_TYPES["command"], b"G1 Y20")
    )
    frames, res = z1proto.decode_stream(raw)
    assert [f.payload for f in frames] == [b"G1 X10", b"G1 Y20"]
    assert res == b""


def test_decode_stream_byte_spuri_scartati():
    """Byte spurii davanti al marker vengono scartati (residuo b'')."""
    raw = b"XXXXgarbage" + z1proto.encode_frame(
        z1proto.FRAME_TYPES["command"], b"G1 X10"
    )
    frames, res = z1proto.decode_stream(raw)
    assert len(frames) == 1
    assert frames[0].payload == b"G1 X10"
    assert res == b""


def test_decode_stream_crc_errato():
    """Byte CRC corrotto -> FrameError."""
    raw = bytearray(z1proto.encode_frame(z1proto.FRAME_TYPES["command"], b"G1 X10"))
    # il campo CRC sta a 2 + 2 + 1 + len(payload) byte dall'inizio del frame
    raw[2 + 2 + 1 + 5] ^= 0xFF
    with pytest.raises(z1proto.FrameError):
        z1proto.decode_stream(bytes(raw))


def test_decode_stream_footer_errato():
    """Byte footer corrotto -> FrameError."""
    raw = bytearray(z1proto.encode_frame(z1proto.FRAME_TYPES["command"], b"G1 X10"))
    raw[-2] ^= 0x01  # 0x55 -> 0x56
    with pytest.raises(z1proto.FrameError):
        z1proto.decode_stream(bytes(raw))


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("ok", "ack"),
        ("ok 123", "ack"),
        ("ok: invalid", "rejection"),
        ("alarm:push queue error at line 42", "alarm"),
        ("error:Alarm lock", "error"),
        ("Already suspended!", "rejection"),
        ("Suspended, resume to continue playing", "info"),
        ("!! halted", "halt"),
    ],
)
def test_classify_righe(line, expected):
    """Classificazione righe macchina: vince la prima regola che matcha."""
    assert z1proto.classify(line) == expected


def test_parse_status_completo():
    """Status completo nel formato esatto della spec 4."""
    text = (
        "<Idle|MPos:1.0000,2.0000,3.0000,0.0000,0.0000"
        "|WPos:0.0000,0.0000,0.0000,0.0000,0.0000"
        "|F:0.0,6000.0,100.0"
        "|S:0.0,0.0,100.0,0,32.5,38.1,0,0,0,0"
        "|T:1,0.000,0|L:0, 0, 0, 0.0, 100.0|C:4,0,0,1>"
    )
    st = z1proto.parse_status(text)
    assert st["state"] == "Idle"
    assert isinstance(st["mpos"], list)
    assert st["mpos"] == [1.0, 2.0, 3.0, 0.0, 0.0]
    assert isinstance(st["feed"], tuple)
    assert len(st["feed"]) == 3
    assert st["feed"][2] == 100.0
    assert isinstance(st["spindle"], tuple)
    assert len(st["spindle"]) == 10
    assert st["model"] == 4
    assert st["absolute"] is True
    assert st["progress"] is None


def test_parse_status_con_progress():
    """Variante con |P:120,45,120 -> progress (120.0, 45.0, 120.0)."""
    text = (
        "<Run|MPos:1.0000,2.0000,3.0000,0.0000,0.0000"
        "|F:0.0,6000.0,100.0"
        "|P:120,45,120|C:4,0,0,1>"
    )
    st = z1proto.parse_status(text)
    assert st["progress"] == (120.0, 45.0, 120.0)


def test_parse_status_con_halt_reason():
    """Variante con |H:13 -> halt_reason 13."""
    text = "<Alarm|MPos:0.0000,0.0000,0.0000,0.0000,0.0000|H:13|C:4,0,0,1>"
    st = z1proto.parse_status(text)
    assert st["halt_reason"] == 13


def test_parse_status_senza_chiusura():
    """Testo senza '>' finale -> ValueError."""
    with pytest.raises(ValueError):
        z1proto.parse_status("<x")


# -- Link diretto (con simulatore) -------------------------------------------


def test_handshake_e_status(z1sim):
    """Handshake (model_id), status e close() idempotente."""
    link = makera_link.MakeraLink("127.0.0.1", z1sim.port, timeout=2.0)
    try:
        assert link.model_id == 4
        st = link.status()
        assert st["state"] == "Idle"
        assert isinstance(st["mpos"], list)
        assert len(st["mpos"]) == 5
    finally:
        link.close()
    # close() idempotente: un secondo close senza errore
    link.close()


def test_send_lines_diretto(z1sim):
    """Invio 5 righe G-code con 1 ack per riga (backpressure)."""
    link = makera_link.MakeraLink("127.0.0.1", z1sim.port, timeout=2.0)
    lines = [f"G1 X{i}.0" for i in range(1, 6)]
    try:
        n = link.send_lines(lines)
    finally:
        link.close()
    assert n == 5
    assert z1sim.lines_played == 5
    assert z1sim.mpos[0] == 5.0  # coordinate dell'ultima riga
    # il simulatore registra anche il comando di handshake "model"
    assert z1sim.commands_seen == ["model"] + lines


def test_drop_acks_link_timeout():
    """drop_acks: la riga matchata e' eseguita ma senza ok -> LinkTimeout."""
    sim = Z1Sim(drop_acks="X99")
    sim.start()
    try:
        link = makera_link.MakeraLink("127.0.0.1", sim.port, timeout=1.0)
        with pytest.raises(makera_link.MakeraLink.LinkTimeout):
            link.send_lines(["G1 X1.0", "G1 X99", "G1 X2.0"])
        # link segnato rotto dopo il timeout
        assert link.broken is True
        # la riga dropata e' stata eseguita (mpos aggiornato) ma le righe
        # successive non sono arrivate
        assert "G1 X99" in sim.commands_seen
        assert "G1 X2.0" not in sim.commands_seen
        assert sim.mpos[0] == 99.0
    finally:
        sim.stop()


def test_fail_at_line_alarm():
    """fail_at_line=3: halt alla terza riga -> RuntimeError con ALARM."""
    sim = Z1Sim(fail_at_line=3)
    sim.start()
    try:
        link = makera_link.MakeraLink("127.0.0.1", sim.port, timeout=2.0)
        with pytest.raises(RuntimeError, match="ALARM"):
            link.send_lines([f"G1 X{i}.0" for i in range(1, 6)])
        assert sim.state == "Alarm"
        assert sim.halt_reason == 3
    finally:
        sim.stop()


def test_recovery_clear_alarm_home():
    """Dopo l'alarm: clear_alarm -> Idle; home -> dict senza errore."""
    sim = Z1Sim(fail_at_line=3)
    sim.start()
    try:
        mac = _macchina(sim)
        link = makera_link.MakeraLink("127.0.0.1", sim.port, timeout=2.0)
        with pytest.raises(RuntimeError, match="ALARM"):
            link.send_lines([f"G1 X{i}.0" for i in range(1, 6)])
        st = machine.machine_clear_alarm(mac)
        assert st["state"] == "Idle"
        assert sim.state == "Idle"
        st = machine.machine_home(mac)
        assert isinstance(st, dict)
        assert "error" not in st
        assert st["state"] == "Idle"
    finally:
        sim.stop()


# -- Comandi macchina (via machine.py, con simulatore) -----------------------


def test_machine_status(z1sim):
    """machine_status: dict con state, mpos, feed, spindle, model."""
    st = machine.machine_status(_macchina(z1sim))
    assert st["state"] == "Idle"
    assert isinstance(st["mpos"], list)
    assert len(st["mpos"]) == 5
    assert isinstance(st["feed"], tuple)
    assert len(st["feed"]) == 3
    assert isinstance(st["spindle"], tuple)
    assert len(st["spindle"]) == 10
    assert st["model"] == 4


def test_machine_feed_override(z1sim):
    """Override feed M220, incluso clamp firmware al minimo 10."""
    mac = _macchina(z1sim)
    st = machine.machine_feed_override(mac, 50)
    assert z1sim.feed_override == 50.0
    assert st["feed"][2] == 50.0
    # clamp firmware: sotto 10 -> 10
    st = machine.machine_feed_override(mac, 5)
    assert z1sim.feed_override == 10.0
    assert st["feed"][2] == 10.0


def test_machine_spindle_override(z1sim):
    """Override mandrino M223."""
    mac = _macchina(z1sim)
    st = machine.machine_spindle_override(mac, 150)
    assert z1sim.spindle_override == 150.0
    assert st["spindle"][2] == 150.0


def test_machine_pause_resume(z1sim):
    """pause da Idle -> errore; da Run -> Pause; resume -> Run."""
    mac = _macchina(z1sim)
    # simulatore fresco (Idle, senza progress): pause non possibile
    with pytest.raises(RuntimeError, match="non e' in esecuzione"):
        machine.machine_pause(mac)
    # il sim in stato Run emette il campo P (progress non None)
    z1sim.force_state("Run")
    st = machine.machine_pause(mac)
    assert st["state"] == "Pause"
    assert z1sim.state == "Pause"
    st = machine.machine_resume(mac)
    assert st["state"] == "Run"
    assert z1sim.state == "Run"


def test_machine_stop_e_clear_alarm(z1sim):
    """stop da Run -> Alarm (halt_reason 1); poi clear_alarm -> Idle."""
    mac = _macchina(z1sim)
    z1sim.force_state("Run")
    st = machine.machine_stop(mac)
    assert st["state"] == "Alarm"
    assert z1sim.state == "Alarm"
    assert z1sim.halt_reason == 1
    st = machine.machine_clear_alarm(mac)
    assert st["state"] == "Idle"
    assert z1sim.state == "Idle"


# -- Guardie e contratto dry-run ---------------------------------------------


def test_host_non_configurato():
    """host assente/None -> RuntimeError 'host non configurato'."""
    for conn in ({}, {"host": None}):
        mac = {
            "id": "makera_z1pro",
            "gcode_dialect": "smoothieware",
            "connection": conn,
        }
        with pytest.raises(RuntimeError, match="host non configurato"):
            machine.machine_status(mac)
        with pytest.raises(RuntimeError, match="host non configurato"):
            machine.machine_pause(mac)


def test_grbl_porta_usb_non_configurata():
    """Grbl senza porta USB: il controllo precede l'import serial."""
    mac = {
        "id": "genmitsu_3018_rex",
        "gcode_dialect": "grbl",
        "connection": {"port": None},
    }
    with pytest.raises(RuntimeError, match="porta USB non configurata"):
        machine.send_gcode(mac, "G1 X1", dry_run=False)


def test_dry_run_contratto_invariato(z1sim):
    """Contratto dry_run invariato: conta righe, nessun I/O."""
    res = machine.send_gcode(_macchina(z1sim), "G1 X1\nG1 X2\n;com", dry_run=True)
    assert res["dry_run"] is True
    assert res["gcode_lines"] == 2
    assert res["machine"] == "makera_z1pro"


def test_pause_riservata_makera():
    """macchina Grbl + pause -> RuntimeError 'riservata alle macchine Makera'."""
    mac = {"id": "genmitsu_3018_rex", "gcode_dialect": "grbl", "connection": {}}
    with pytest.raises(RuntimeError, match="riservata alle macchine Makera"):
        machine.machine_pause(mac)


def test_determinismo_due_sim():
    """Stesso invio su 2 sim nuove -> stessi risultati."""
    gcode = "G1 X10.0 Y5.0\nG1 X20.0 Y10.0\nG1 X30.0"
    sims = []
    try:
        for _ in range(2):
            sim = Z1Sim()
            sim.start()
            sims.append(sim)
        for sim in sims:
            res = machine.send_gcode(_macchina(sim), gcode, dry_run=False)
            assert res["dry_run"] is False
            assert res["sent_lines"] == 3
        sim1, sim2 = sims
        assert sim1.lines_played == sim2.lines_played == 3
        assert sim1.mpos == sim2.mpos
        assert sim1.commands_seen == sim2.commands_seen
    finally:
        for sim in sims:
            sim.stop()