"""Package connections (stampanti reali): Moonraker + Bambu LAN + registry.

Test offline: nessuna rete.
- Moonraker: httpx.MockTransport iniettato nel client (stesso pattern dei
  test sites);
- BambuLanClient: factory MQTT iniettata (fake, nessun paho reale);
  normalizzazione PrinterStatus con payload "fitti" dei docs
  (Doridian/OpenBambuAPI: mqtt.md/ftp.md).
Copro:
- PrinterStatus completo nei casi printing/standby/offline;
- controlli Moonraker (pause/resume/cancel/start) sugli endpoint corretti;
- upload Moonraker (/server/files/upload multipart, campi file + filepath);
- controlli Moonraker offline -> PrinterOfflineError;
- normalizzazione report Bambu (campi X1 e nomi alternativi);
- controlli Bambu (topic device/{uuid}/request, cmd pause/resume/stop/
  gcode_file, QoS 1, sequence_id incrementale);
- Bambu offline -> PrinterStatus offline + health False;
- registry: moonraker/bambu_lan -> client, usb/assente/network -> None,
  campi mancanti -> NotConfiguredError.
"""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app.services.connections import (
    BambuLanClient,
    MoonrakerClient,
    NotConfiguredError,
    PrinterOfflineError,
    connection_from_profile,
    normalize_report,
)

MOON_HOST = "192.168.1.50"
BAMBU_HOST = "192.168.1.77"
BAMBU_UUID = "8A2B4C6D"


# --------------------------------------------------------- Moonraker (mock)


def _moon_objects_response(state="printing"):
    # Formato reale di /printer/objects/query (verificato su Snapmaker U1):
    # oggetti sotto result.status.
    printing = state == "printing"
    return httpx.Response(
        200,
        json={
            "result": {
                "eventtime": 96804.5,
                "status": {
                    "extruder": {"temperature": 211.4, "target": 220.0},
                    "heater_bed": {"temperature": 59.8, "target": 60.0},
                    "print_stats": {
                        "state": state,
                        "filename": "cubetto.gcode",
                        "print_duration": 1600.0 if printing else 0.0,
                        "total_duration": 1700.0 if printing else 0.0,
                        "message": "",
                    },
                    "virtual_sdcard": {"progress": 0.4 if printing else 0.0},
                },
            }
        },
    )


def _make_moon_handler(ready=True, objects=None, record=None):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/printer":
            # endpoint inesistente in Moonraker reale
            return httpx.Response(404, json={"message": "Not Found"})
        if path == "/printer/info":
            if ready:
                return httpx.Response(
                    200,
                    json={"result": {"state": "ready", "state_message": "Printer is ready"}},
                )
            return httpx.Response(
                200,
                json={"result": {"state": "error", "state_message": "Klipper non partito"}},
            )
        if path == "/printer/objects/query":
            return objects if objects is not None else _moon_objects_response()
        if path == "/server/files/upload":
            body = request.content
            assert b'name="file"' in body
            assert b'name="filepath"' in body
            assert b"cubetto.gcode" in body
            assert b"G1 ; probe" in body
            if record is not None:
                record.append(("UPLOAD", path, body))
            return httpx.Response(200, json={"result": "success"})
        if path.startswith("/printer/print/"):
            if record is not None:
                record.append((request.method, path, request.content))
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404, json={"message": "non trovato"})

    return handler


def _moon_http(handler):
    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url=f"http://{MOON_HOST}:7125",
        timeout=2.0,
    )


def test_moonraker_status_printing():
    async def main():
        http = _moon_http(_make_moon_handler())
        async with http:
            client = MoonrakerClient(MOON_HOST, client=http)
            return await client.get_status()

    status = asyncio.run(main())
    assert set(status) == {
        "online",
        "state",
        "progress",
        "file",
        "nozzle_temp",
        "bed_temp",
        "time_remaining_min",
        "detail",
    }
    assert status["online"] is True
    assert status["state"] == "printing"
    assert status["progress"] == pytest.approx(0.4)
    assert status["file"] == "cubetto.gcode"
    assert status["nozzle_temp"] == pytest.approx(211.4)
    assert status["bed_temp"] == pytest.approx(59.8)
    assert status["time_remaining_min"] == pytest.approx(40.0)
    assert status["detail"] is None


def test_moonraker_status_standby_e_offline():
    async def main():
        out = {}
        http = _moon_http(_make_moon_handler(ready=True, objects=_moon_objects_response("standby")))
        async with http:
            out["standby"] = await MoonrakerClient(MOON_HOST, client=http).get_status()
        http = _moon_http(_make_moon_handler(ready=False))
        async with http:
            out["offline"] = await MoonrakerClient(MOON_HOST, client=http).get_status()
        return out

    out = asyncio.run(main())
    assert out["standby"]["online"] is True
    assert out["standby"]["state"] == "idle"
    assert out["standby"]["progress"] == pytest.approx(0.0)
    assert out["standby"]["time_remaining_min"] is None
    assert out["offline"]["online"] is False
    assert out["offline"]["state"] == "offline"
    assert "Klipper non partito" in (out["offline"]["detail"] or "")


def test_moonraker_health():
    async def main():
        http = _moon_http(_make_moon_handler(ready=True))
        ok = None
        async with http:
            ok = await MoonrakerClient(MOON_HOST, client=http).health()

        def boom(_request):
            raise httpx.ConnectError("host irraggiungibile")

        http = _moon_http(boom)
        dead = None
        async with http:
            dead = await MoonrakerClient(MOON_HOST, client=http).health()
        return ok, dead

    ok, dead = asyncio.run(main())
    assert ok is True
    assert dead is False


def test_moonraker_controls_e_upload(tmp_path):
    record = []
    gcode = tmp_path / "cubetto.gcode"
    gcode.write_bytes(b"G1 ; probe\nG1 X10\n")

    async def main():
        http = _moon_http(_make_moon_handler(record=record))
        async with http:
            client = MoonrakerClient(MOON_HOST, client=http)
            await client.pause()
            await client.resume()
            await client.cancel()
            await client.start("cubetto.gcode")
            return await client.upload_file(str(gcode))

    name = asyncio.run(main())
    assert name == "cubetto.gcode"
    posts = [r for r in record if r[1].startswith("/printer/print/")]
    assert [r[1] for r in posts] == [
        "/printer/print/pause",
        "/printer/print/resume",
        "/printer/print/cancel",
        "/printer/print/start",
    ]
    assert all(r[0] == "POST" for r in posts)
    assert json.loads(posts[3][2]) == {"filename": "cubetto.gcode"}
    uploads = [r for r in record if r[0] == "UPLOAD"]
    assert len(uploads) == 1
    assert uploads[0][1] == "/server/files/upload"


def test_moonraker_upload_tempo_lungo_e_messaggio_chiaro(tmp_path):
    """BUG reale (biglietto da 2,6 MB sulla U1): l'upload usava il timeout
    di 2 s delle richieste brevi e via Wi-Fi finiva in "errore di rete".
    Ora: caricamento fino a 300 s, collegamento sempre 2 s; se scade, un
    messaggio che dice cosa e' successo."""
    gcode = tmp_path / "biglietto.gcode"
    gcode.write_bytes(b"G1 X10\n" * 1000)
    seen = {}

    def handler(request):
        if request.url.path == "/server/files/upload":
            seen["timeout"] = request.extensions["timeout"]
            if seen.get("fail"):
                raise httpx.WriteTimeout("scaduto", request=request)
            return httpx.Response(200, json={"result": "success"})
        return _make_moon_handler()(request)

    async def main():
        async with _moon_http(handler) as http:
            client = MoonrakerClient(MOON_HOST, client=http)
            await client.upload_file(str(gcode))
            t_ok = dict(seen["timeout"])
            seen["fail"] = True
            with pytest.raises(PrinterOfflineError) as err:
                await client.upload_file(str(gcode))
            return t_ok, str(err.value)

    t, msg = asyncio.run(main())
    assert t["write"] >= 300 and t["read"] >= 300
    assert t["connect"] == pytest.approx(2.0)
    assert "in tempo" in msg


def test_moonraker_controlli_offline_sollevano():
    async def main():
        http = _moon_http(_make_moon_handler(ready=False))
        async with http:
            client = MoonrakerClient(MOON_HOST, client=http)
            with pytest.raises(PrinterOfflineError):
                await client.pause()
            with pytest.raises(PrinterOfflineError):
                await client.start("cubetto.gcode")
            with pytest.raises(PrinterOfflineError):
                await client.upload_file("nessuno.gcode")

    asyncio.run(main())


# ---------------------------------------------------------- Bambu (fake MQTT)


class FakeMqtt:
    """Client MQTT fake per i test (nessun paho, nessuna rete)."""

    def __init__(self, connected=True):
        self._connected = connected
        self.published = []

    def is_connected(self):
        return self._connected

    def publish(self, topic, payload, qos=0):
        self.published.append(
            (topic, json.loads(payload.decode("utf-8")), qos)
        )

        class Info:
            rc = 0
            mid = len(self.published)

        return Info()

    def disconnect(self):
        pass

    def loop_stop(self):
        pass


def _bambu_client(fake):
    return BambuLanClient(
        BAMBU_HOST,
        BAMBU_UUID,
        "abc123",
        mqtt_factory=lambda _owner: fake,
    )


def _x1_report(**over):
    """Payload "print" di report in stile X1 (docs/mqtt.md)."""
    print_payload = {
        "gcode_state": "RUNNING",
        "gcode_file": "happy_shark.gcode",
        "mc_percent": 62.5,
        "mc_remaining_time": 1800,
        "nozzle_temper": 214.1,
        "bed_temper": 55.0,
    }
    print_payload.update(over)
    return {"print": print_payload}


def test_bambu_normalize_x1():
    status = normalize_report(_x1_report())
    assert status["online"] is True
    assert status["state"] == "printing"
    assert status["progress"] == pytest.approx(0.625)
    assert status["file"] == "happy_shark.gcode"
    assert status["nozzle_temp"] == pytest.approx(214.1)
    assert status["bed_temp"] == pytest.approx(55.0)
    assert status["time_remaining_min"] == pytest.approx(30.0)


def test_bambu_normalize_campi_alternativi():
    status = normalize_report(
        {
            "print": {
                "print_state": "PAUSED",
                "print_percent": 10.0,
                "v_temperature_actual_0": 205.0,
                "v_temperature_actual_1": 60.0,
                "gcode_file_name": "pallina.gcode",
                "remain_time": 180,
            }
        }
    )
    assert status["state"] == "paused"
    assert status["progress"] == pytest.approx(0.10)
    assert status["file"] == "pallina.gcode"
    assert status["nozzle_temp"] == pytest.approx(205.0)
    assert status["bed_temp"] == pytest.approx(60.0)
    assert status["time_remaining_min"] == pytest.approx(3.0)


def test_bambu_client_status_e_controlli():
    fake = FakeMqtt()
    client = _bambu_client(fake)

    async def main():
        primo = await client.get_status()
        client.handle_report(_x1_report())
        secondo = await client.get_status()
        await client.pause()
        await client.resume()
        await client.cancel()
        await client.start("happy_shark.gcode")
        return primo, secondo

    primo, secondo = asyncio.run(main())
    assert primo["online"] is True
    assert primo["state"] == "idle"
    assert secondo["state"] == "printing"
    assert secondo["progress"] == pytest.approx(0.625)

    topic = f"device/{BAMBU_UUID}/request"
    assert [t for t, _p, _q in fake.published] == [topic] * 4
    assert [p["print"]["command"] for _t, p, _q in fake.published] == [
        "pause",
        "resume",
        "stop",
        "gcode_file",
    ]
    assert all(q == 1 for _t, _p, q in fake.published)
    assert [p["print"]["sequence_id"] for _t, p, _q in fake.published] == [
        "0",
        "1",
        "2",
        "3",
    ]
    assert fake.published[0][1]["print"]["param"] == ""
    assert fake.published[3][1]["print"]["param"] == "/sdcard/happy_shark.gcode"


def test_bambu_on_message_report():
    fake = FakeMqtt()
    client = _bambu_client(fake)
    report = json.dumps(_x1_report()).encode("utf-8")

    # topic non report -> ignorato
    client._on_message(
        None,
        None,
        SimpleNamespace(topic=f"device/{BAMBU_UUID}/request", payload=report),
    )
    assert client._report == {}

    # report valido -> memorizzato
    client._on_message(
        None,
        None,
        SimpleNamespace(topic=f"device/{BAMBU_UUID}/report", payload=report),
    )

    async def main():
        return await client.get_status()

    status = asyncio.run(main())
    assert status["state"] == "printing"
    assert status["file"] == "happy_shark.gcode"


def test_bambu_report_incrementali_fusi():
    # A1/P1: dopo il pushall arrivano solo i campi cambiati -> merge
    client = _bambu_client(FakeMqtt())
    client.handle_report(_x1_report())
    client.handle_report({"print": {"mc_percent": 80, "nozzle_temper": 219.5}})

    status = asyncio.run(client.get_status())
    assert status["state"] == "printing"            # dal primo report
    assert status["file"] == "happy_shark.gcode"    # dal primo report
    assert status["progress"] == pytest.approx(0.80)
    assert status["nozzle_temp"] == pytest.approx(219.5)


def test_bambu_tls_usa_ca_bambu():
    import ssl
    from app.services.connections import bambu_lan

    client = BambuLanClient(BAMBU_HOST, BAMBU_UUID, "12345678")
    assert client._ca_cert == bambu_lan.BAMBU_CA_CERT
    ctx = bambu_lan._build_tls_context(client._ca_cert)
    assert ctx.verify_mode == ssl.CERT_REQUIRED   # verifica attiva
    assert any(
        dict(x[0] for x in ca["subject"]).get("commonName") == "BBL CA"
        for ca in ctx.get_ca_certs()
    )


def test_bambu_camera_auth_e_frame(monkeypatch):
    import struct
    from app.services.connections import bambu_lan

    jpeg = b"\xff\xd8fake-jpeg\xff\xd9"
    written = []

    class FakeWriter:
        def write(self, data):
            written.append(data)

        async def drain(self):
            pass

        def close(self):
            written.append(b"<closed>")

    async def fake_open(host, port, **kwargs):
        assert (host, port) == (BAMBU_HOST, bambu_lan.CAMERA_PORT)
        assert kwargs["ssl"].verify_mode.name == "CERT_REQUIRED"
        reader = asyncio.StreamReader()
        for _ in range(2):
            reader.feed_data(struct.pack("<IIII", len(jpeg), 0, 1, 0) + jpeg)
        reader.feed_eof()
        return reader, FakeWriter()

    monkeypatch.setattr(bambu_lan.asyncio, "open_connection", fake_open)
    client = BambuLanClient(BAMBU_HOST, BAMBU_UUID, "12345678")

    async def main():
        frames = []
        try:
            async for f in client.camera_frames():
                frames.append(f)
        except PrinterOfflineError as exc:
            return frames, str(exc)
        return frames, None

    frames, err = asyncio.run(main())
    assert frames == [jpeg, jpeg]
    assert "access code" in err  # EOF dopo i frame -> errore leggibile
    auth = written[0]
    assert len(auth) == 80
    assert struct.unpack_from("<IIII", auth) == (0x40, 0x3000, 0, 0)
    assert auth[16:48].rstrip(b"\0") == b"bblp"
    assert auth[48:80].rstrip(b"\0") == b"12345678"
    assert written[-1] == b"<closed>"


def test_moonraker_camera_snapshot():
    jpeg = b"\xff\xd8img\xff\xd9"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/server/webcams/list":
            return httpx.Response(
                200,
                json={"result": {"webcams": [
                    {"name": "off", "enabled": False, "snapshot_url": "/no"},
                    {"name": "cam", "enabled": True,
                     "snapshot_url": "/webcam/?action=snapshot"},
                ]}},
            )
        if request.url.host == MOON_HOST and request.url.port in (None, 80):
            assert request.url.path == "/webcam/"
            return httpx.Response(200, content=jpeg, headers={"content-type": "image/jpeg"})
        return httpx.Response(404)

    async def main():
        async with _moon_http(handler) as http:
            return await MoonrakerClient(MOON_HOST, client=http).camera_snapshot()

    assert asyncio.run(main()) == jpeg


def test_moonraker_camera_assente():
    # come la U1 di serie: nessuna webcam e /webcam/ -> 502
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/server/webcams/list":
            return httpx.Response(200, json={"result": {"webcams": []}})
        return httpx.Response(502, text="Bad Gateway")

    async def main():
        async with _moon_http(handler) as http:
            await MoonrakerClient(MOON_HOST, client=http).camera_snapshot()

    with pytest.raises(PrinterOfflineError, match="nessuna fotocamera"):
        asyncio.run(main())


def test_bambu_client_offline():
    async def main():
        client = _bambu_client(FakeMqtt(connected=False))
        status = await client.get_status()
        ok = await client.health()
        try:
            await client.pause()
            raised = False
        except PrinterOfflineError:
            raised = True
        return status, ok, raised

    status, ok, raised = asyncio.run(main())
    assert status["online"] is False
    assert status["state"] == "offline"
    assert "non connesso" in (status["detail"] or "")
    assert ok is False
    assert raised is True


# ------------------------------------------------------------------- registry


def test_registry_da_profilo():
    moon = connection_from_profile(
        {"id": "m1", "connection": {"type": "moonraker", "host": "10.0.0.5", "port": 7125}}
    )
    assert isinstance(moon, MoonrakerClient)
    assert moon._host == "10.0.0.5"
    assert moon._port == 7125

    # porta omessa -> default 7125
    moon_default = connection_from_profile(
        {"id": "m2", "connection": {"type": "moonraker", "host": "10.0.0.6"}}
    )
    assert moon_default._port == 7125

    bambu = connection_from_profile(
        {
            "id": "m3",
            "connection": {
                "type": "bambu_lan",
                "host": "10.0.0.7",
                "uuid": BAMBU_UUID,
                "access_code": "abc123",
            },
        }
    )
    assert isinstance(bambu, BambuLanClient)
    assert bambu._uuid == BAMBU_UUID


def test_registry_none_per_macchine_locali():
    # type "usb" -> None (macchina locale OrcaSlicer/seriale)
    assert connection_from_profile({"id": "u1", "connection": {"type": "usb"}}) is None
    # "connection" assente -> None
    assert connection_from_profile({"id": "u2"}) is None
    # type non gestita (es. "network" nei profili esistenti) -> None
    assert connection_from_profile(
        {"id": "u3", "connection": {"type": "network", "host": "10.0.0.8"}}
    ) is None
    # connection non dict -> None
    assert connection_from_profile({"id": "u4", "connection": None}) is None
    assert connection_from_profile({}) is None


def test_registry_config_incompleta():
    with pytest.raises(NotConfiguredError):
        connection_from_profile({"id": "x", "connection": {"type": "moonraker"}})
    with pytest.raises(NotConfiguredError):
        connection_from_profile(
            {"id": "y", "connection": {"type": "bambu_lan", "host": "10.0.0.9"}}
        )
    with pytest.raises(NotConfiguredError):
        MoonrakerClient("")
    with pytest.raises(NotConfiguredError):
        BambuLanClient("10.0.0.10", "", "")

def test_bambu_close_non_blocca_mai(monkeypatch):
    """Regressione 2026-11-01: dopo "Prova connessione" con access code
    errato, close() -> loop_stop() di paho restava in attesa del thread di
    rete e bloccava l'event loop: l'intero engine smetteva di rispondere
    (pagina Profili vuota). close() deve tornare subito."""
    import threading
    import time

    never = threading.Event()
    calls = []

    class StuckMqtt:
        def is_connected(self):
            return True

        def disconnect(self):
            calls.append("disconnect")

        def loop_stop(self):
            calls.append("loop_stop")
            never.wait(30)          # simula il thread di rete appeso

    client = BambuLanClient(BAMBU_HOST, BAMBU_UUID, "12345678",
                            mqtt_factory=lambda owner: StuckMqtt())
    client._ensure_connected()
    t0 = time.monotonic()
    client.close()
    assert time.monotonic() - t0 < 0.5
    time.sleep(0.2)
    assert calls[:2] == ["disconnect", "loop_stop"]   # eseguiti in background
    never.set()



def test_bambu_comando_rifiutato_spiega_la_modalita_sviluppatore():
    """Firmware con controllo di autorizzazione: la risposta al comando
    porta err_code 84033543 -> errore chiaro, non un finto "ok"."""
    from app.services.connections import bambu_lan as bl

    class ReplyingMqtt:
        def __init__(self, owner):
            self.owner = owner

        def is_connected(self):
            return True

        def publish(self, topic, data, qos=0):
            req = json.loads(data)["print"]
            self.owner.handle_report({"print": {**req, "err_code": 84033543}})
            return type("Info", (), {"rc": 0})()

        def disconnect(self):
            pass

        def loop_stop(self):
            pass

    client = bl.BambuLanClient("10.0.0.2", "SERIALE", "codice", mqtt_factory=ReplyingMqtt)
    client._reply_wait_s = 2.0
    with pytest.raises(bl.PrinterOfflineError, match="Modalità sviluppatore"):
        asyncio.run(client.start("pezzo.gcode.3mf", ams_slot=1))
    # la risposta al comando non sporca lo stato della stampante
    assert "err_code" not in client._report


def test_gcode_to_3mf_miniatura_vera_del_pezzo(tmp_path):
    """La A1 mini e Bambu Handy mostrano Metadata/plate_1.png: dev'essere il
    pezzo disegnato dal G-code, non un quadrato grigio (2026-12-10)."""
    import io
    import zipfile

    from PIL import Image

    from app.services.connections.bambu_lan import gcode_to_3mf, plate_thumbnails

    lines = ["; filament_colour = #FF0000", "G90", "M82", "G1 Z0.2", "G1 X10 Y10"]
    e = 0.0
    for z in (0.2, 0.4, 0.6):
        lines.append(f"G1 Z{z}")
        for x, y in ((30, 10), (30, 30), (10, 30), (10, 10)):
            e += 1
            lines.append(f"G1 X{x} Y{y} E{e:.2f}")
    path = tmp_path / "pezzo.gcode"
    path.write_text("\n".join(lines) + "\n")
    thumbs = plate_thumbnails(path)
    assert thumbs is not None
    z = zipfile.ZipFile(io.BytesIO(gcode_to_3mf(path.read_bytes(), thumbs=thumbs)))
    big = Image.open(io.BytesIO(z.read("Metadata/plate_1.png"))).convert("RGBA")
    small = Image.open(io.BytesIO(z.read("Metadata/plate_1_small.png")))
    assert big.size == (512, 512) and small.size == (128, 128)
    reds = [p for p in big.getdata() if p[3] > 0 and p[0] > 120 and p[1] < 90]
    assert len(reds) > 1000
    assert plate_thumbnails(tmp_path / "manca.gcode") is None


def test_gcode_to_3mf_contiene_gcode_e_md5():
    import hashlib
    import io
    import zipfile
    from app.services.connections.bambu_lan import gcode_to_3mf

    data = gcode_to_3mf(b"G28\nG1 X1\n")
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.read("Metadata/plate_1.gcode") == b"G28\nG1 X1\n"
    assert z.read("Metadata/plate_1.gcode.md5").decode() == hashlib.md5(b"G28\nG1 X1\n").hexdigest().upper()


def test_bambu_prepare_is_printing():
    # nei primi minuti (riscaldamento) la stampa deve risultare avviata,
    # altrimenti Pausa/Ferma restano spenti proprio quando servono
    from app.services.connections.bambu_lan import _state_from

    assert _state_from({"gcode_state": "PREPARE"})[0] == "printing"
    assert _state_from({"gcode_state": "SLICING"})[0] == "printing"
    assert _state_from({"gcode_state": "FAILED"})[0] == "error"
    assert _state_from({"gcode_state": "RUNNING"}) == ("printing", None)
