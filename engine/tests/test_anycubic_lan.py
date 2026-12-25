"""Kobra X in LAN contro una stampante simulata: HTTP, AES, MQTT su TLS con
certificato client e video FLV sono veri; la stampante e' finta (2026-12-24)."""

import asyncio
import base64
import datetime
import hashlib
import io
import json
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, padding, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from app import main
from app.services.connections import PrinterOfflineError
from app.services.connections import anycubic_lan as A
from app.services.connections import discovery

TOKEN, IV, DEVICE = "0123456789abcdefFEDCBA9876543210", "iv0123456789abcd", "d" * 32


def _pem():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "kobra")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    return (cert.public_bytes(serialization.Encoding.PEM).decode(),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()).decode())


def _flv() -> bytes:
    import av
    from PIL import Image
    buf = io.BytesIO()
    out = av.open(buf, "w", format="flv")
    st = out.add_stream("flv1", rate=5)
    st.width, st.height, st.pix_fmt = 160, 120, "yuv420p"
    for i in range(10):
        for pkt in st.encode(av.VideoFrame.from_image(Image.new("RGB", (160, 120), (200, i * 20, 0)))):
            out.mux(pkt)
    for pkt in st.encode():
        out.mux(pkt)
    out.close()
    return buf.getvalue()


class FakeKobra:
    """La Kobra X vista dalla rete."""

    def __init__(self, tmp):
        self.mode, self.uploads, self.commands, self.start_state = "lan", {}, [], "preheating"
        self.info = {"state": "free", "project": None, "last_project": None,
                     "temp": {"curr_nozzle_temp": 25, "curr_hotbed_temp": 24},
                     # come la Kobra X vera: gli indirizzi arrivano con lo stato
                     "urls": {"fileUploadurl": "http://10.255.255.1:18910/gcode_upload?s=segreto"}}
        self.boxes = [{"id": -1, "loaded_slot": -1, "slots": [
            {"index": 0, "type": "PLA", "color": [255, 0, 0], "status": 5},
            {"index": 1, "type": "", "color": [0, 0, 0], "status": 0},
            {"index": 2, "type": "PETG", "color": [0, 0, 255], "status": 5}]}]
        self.light = 0
        self.crt, self.key = _pem()
        (tmp / "c.pem").write_text(self.crt)
        (tmp / "k.pem").write_text(self.key)
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(tmp / "c.pem", tmp / "k.pem")
        self.ctx.load_verify_locations(tmp / "c.pem")
        self.ctx.verify_mode = ssl.CERT_REQUIRED       # vuole il certificato che ha consegnato
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.mqtt_port = self.sock.getsockname()[1]
        self.conns = []
        threading.Thread(target=self._accept, daemon=True).start()
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, body, ctype="text/plain"):
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/live/abc":
                    return self._send(fake.flv, "video/x-flv")
                if self.path == "/flv":                 # la Kobra X vera risponde così
                    return self.send_error(404)
                self._send({"ctrlType": fake.mode, "token": TOKEN, "modelId": "20030",
                            "modelName": "Anycubic Kobra X", "cn": "SN1",
                            # l'indirizzo dato dalla stampante non va seguito alla cieca
                            "ctrlInfoUrl": "http://10.255.255.1:18910/ctrl"})

            def do_POST(self):
                u = urlsplit(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                if u.path == "/ctrl":
                    assert q["sign"] == A.sign(TOKEN, q["ts"], q["nonce"]) and len(q["did"]) == 32
                    return self._send({"code": 200, "data": {"info": fake.secret(), "token": IV}})
                assert u.path == "/gcode_upload" and q == {"s": "segreto"}
                head, _, rest = raw.partition(b'name="gcode"')
                name = head.split(b'name="filename"')[1].split(b"\r\n\r\n")[1].split(b"\r\n")[0].decode()
                body = rest.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0]
                assert int(self.headers["X-File-Length"]) == len(body)
                fake.uploads[name] = body
                self._send({"code": 200})

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.http_port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def secret(self):
        plain = json.dumps({"broker": f"mqtts://10.255.255.1:{self.mqtt_port}", "username": "u", "password": "p",
                            "deviceId": DEVICE, "devicecrt": self.crt, "devicepk": self.key}).encode()
        pad = padding.PKCS7(128).padder()
        enc = Cipher(algorithms.AES(TOKEN[16:].encode()), modes.CBC(IV.encode())).encryptor()
        return base64.b64encode(enc.update(pad.update(plain) + pad.finalize()) + enc.finalize()).decode()

    # --- broker MQTT ridotto all'osso
    def _accept(self):
        while True:
            try:
                raw, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(raw,), daemon=True).start()

    @staticmethod
    def _packet(kind, body):
        n, size = len(body), b""
        while True:
            n, b = n >> 7, n & 127
            size += bytes([b | (128 if n else 0)])
            if not n:
                return bytes([kind]) + size + body

    def _serve(self, raw):
        try:
            c = self.ctx.wrap_socket(raw, server_side=True)
            self.conns.append(c)
            f = c.makefile("rb")
            while True:
                kind = f.read(1)
                if not kind:
                    return
                n = shift = 0
                while True:
                    b = f.read(1)[0]
                    n |= (b & 127) << shift
                    shift += 7
                    if not b & 128:
                        break
                body = f.read(n)
                t = kind[0] >> 4
                if t == 1:
                    assert body.endswith(b"\x00\x01u\x00\x01p")
                    c.sendall(b"\x20\x02\x00\x00")
                elif t == 8:
                    assert f"/printer/public/20030/{DEVICE}/#".encode() in body
                    c.sendall(b"\x90\x03" + body[:2] + b"\x00")
                elif t == 3:
                    tl = int.from_bytes(body[:2], "big")
                    self._on(c, body[2:2 + tl].decode(), json.loads(body[2 + tl:]))
                elif t == 14:
                    return
        except (OSError, ssl.SSLError, IndexError):
            return

    def say(self, c, kind, action, data, state="done", code=200, msgid="x"):
        topic = f"{A.TOPIC}/printer/public/20030/{DEVICE}/{kind}/report".encode()
        p = json.dumps({"type": kind, "action": action, "state": state, "code": code, "msgid": msgid,
                        "msg": "", "data": data}).encode()
        c.sendall(self._packet(0x30, len(topic).to_bytes(2, "big") + topic + p))

    def _on(self, c, topic, m):
        kind, action, d, mid = m["type"], m["action"], m["data"], m["msgid"]
        channel = topic.split("/")[3]
        if kind == "info":
            self.say(c, "", "", None)               # il rumore della Kobra X
            self.say(c, "info", "query", self.info, msgid=mid)
        elif kind == "multiColorBox":
            self.say(c, kind, action, {"multi_color_box": self.boxes}, "success", msgid=mid)
        elif kind == "light" and action == "query":
            self.say(c, kind, action, {"lights": [{"type": 3, "status": self.light, "brightness": 0}]}, msgid=mid)
        elif kind in ("print", "light", "video"):
            self.commands.append((channel, kind, action, d))
            if kind == "light":
                self.light = d["status"]
                self.say(c, kind, action, d, msgid=mid)
            elif action == "start":
                if self.start_state is None:
                    return
                self.say(c, kind, "start", {"taskid": "-1"}, "checking", msgid=mid)
                if self.start_state == "failed":
                    return self.say(c, kind, "stop", {}, "stoped", 10111, "y")
                self.info = {**self.info, "state": "busy", "project": {
                    "task_id": -1, "filename": d["filename"], "progress": 40, "remain_time": 12,
                    "state": "printing", "pause": 0}}
                self.say(c, kind, "start", {"taskid": "-1"}, self.start_state, msgid=mid)
            elif action == "pause":
                self.info["project"]["state"] = "paused"
                self.say(c, kind, action, {}, "pausing", 10401, mid)
            elif action == "resume":
                self.info["project"]["state"] = "printing"
                self.say(c, kind, action, {}, "resuming", 200, mid)
            elif action == "stop":
                self.info = {**self.info, "state": "free", "project": None}
                self.say(c, kind, action, {}, "stoped", 10601, mid)

    def close(self):
        self.http.shutdown()
        self.http.server_close()
        self.sock.close()
        for c in self.conns:
            try:
                c.close()
            except OSError:
                pass


@pytest.fixture
def kobra(tmp_path, monkeypatch):
    k = FakeKobra(tmp_path)
    monkeypatch.setattr(A, "HTTP_PORT", k.http_port)
    monkeypatch.setattr(A, "CAMERA_PORT", k.http_port)
    yield k
    k.close()


@pytest.fixture
def client(kobra):
    c = A.AnycubicLanClient("127.0.0.1")
    yield c
    c.close()


def _gcode(tmp_path):
    g = tmp_path / "pezzo.gcode"
    g.write_text("G28\nT0\nG1 X1\n; filament_type = PLA;PETG\n; filament_colour = #FF0000;#0000FF\n"
                 "; filament used [g] = 1.0, 2.0\n", encoding="utf-8", newline="\n")
    return g


def test_whole_print(client, kobra, tmp_path):
    async def go():
        st = await client.get_status()
        assert (st["online"], st["state"], st["nozzle_temp"]) == (True, "idle", 25)
        fil = await client.filaments()
        assert [(f["slot"], f["type"], f["color"]) for f in fil] == [(0, "PLA", "#FF0000"), (2, "PETG", "#0000FF")]
        g = _gcode(tmp_path)
        name = await client.upload_file(str(g), "pezzo_1.gcode")
        assert kobra.uploads[name] == g.read_bytes()
        await client.start(name, mapping=[2, 0])
        ch, _, _, d = kobra.commands[-1]
        assert ch == "slicer" and d["md5"] == hashlib.md5(g.read_bytes()).hexdigest()
        assert d["filename"] == name and d["filepath"] == "/" and d["filesize"] == g.stat().st_size
        assert [(m["paint_index"], m["ams_index"], m["material_type"]) for m in d["ams_settings"]["ams_box_mapping"]] == [
            (0, 2, "PETG"), (1, 0, "PLA")]
        st = await client.get_status()
        assert (st["state"], st["progress"], st["file"], st["time_remaining_min"]) == ("printing", 0.4, name, 12)
        with pytest.raises(PrinterOfflineError, match="non è libera"):
            await client.start(name, mapping=[0])
        await client.pause()
        assert (await client.get_status())["state"] == "paused"
        await client.resume()
        assert (await client.get_status())["state"] == "printing"
        await client.cancel()
        assert kobra.commands[-1] == ("slicer", "print", "stop", {"taskid": "-1"})
        assert (await client.get_status())["state"] == "idle"
        with pytest.raises(PrinterOfflineError, match="nessuna stampa"):
            await client.pause()
    asyncio.run(go())


def test_refusals_are_readable(client, kobra, tmp_path, monkeypatch):
    monkeypatch.setattr(A, "START_WAIT_S", 0.5)

    async def go():
        with pytest.raises(PrinterOfflineError, match="manda di nuovo"):
            await client.start("mai_caricato.gcode", mapping=[0])
        name = await client.upload_file(str(_gcode(tmp_path)), "p.gcode")
        with pytest.raises(PrinterOfflineError, match="scegli lo slot"):
            await client.start(name)
        with pytest.raises(PrinterOfflineError, match="slot 2 è vuoto"):
            await client.start(name, mapping=[1])
        assert not kobra.commands                    # niente e' partito
        kobra.start_state = "failed"
        with pytest.raises(PrinterOfflineError, match="non trova il file"):
            await client.start(name, mapping=[0])
        kobra.start_state = None
        with pytest.raises(PrinterOfflineError, match="guarda il display"):
            await client.start(name, mapping=[0])
        kobra.boxes = [*kobra.boxes, {"id": 0, "slots": [{"index": 0, "type": "PLA", "status": 5}]}]
        with pytest.raises(PrinterOfflineError, match="più portabobine"):
            await client.start(name, mapping=[0])
        assert await client.filaments() == []
    asyncio.run(go())


def test_light_and_camera(client, kobra):
    kobra.flv = _flv()

    async def go():
        assert await client.has_light() and await client.light_is_on() is False
        await client.set_light(True)
        assert await client.light_is_on() is True and kobra.light == 1
        assert kobra.commands[-1][0] == "web"
        # la stampante l'ha spenta da sola: si vede alla lettura dopo
        kobra.light, client._light_seen = 0, 0.0
        assert await client.light_is_on() is False
        kobra.info["urls"] = {**kobra.info["urls"], "rtspUrl": f"http://127.0.0.1:{kobra.http_port}/live/abc"}
        client._seen = 0.0
        await client.check()
        assert (await client.camera_snapshot())[:2] == b"\xff\xd8"
        # un altro indirizzo non si segue: si torna a quello della stampante
        client._state["info"]["urls"] = {"rtspUrl": "http://10.255.255.1:18088/live/abc"}
        assert client._video_url() == f"http://127.0.0.1:{A.CAMERA_PORT}/flv"
    asyncio.run(go())


def test_camera_skips_bad_packets_and_switches_off(monkeypatch):
    import av

    class Packet:
        def __init__(self, frames):
            self.frames = frames

        def decode(self):
            if self.frames is None:
                raise av.error.InvalidDataError(1094995529, "Invalid data")
            return self.frames

    class Video:
        def demux(self, video=0):
            return iter([Packet(None), Packet(["a"]), Packet(None), Packet(["b", "c"])])

    assert list(A._good_frames(Video())) == ["a", "b", "c"]
    off = threading.Event()
    monkeypatch.setattr(A._Camera, "IDLE_S", -1.0)
    A._Camera("x", opener=lambda _u: av.open(io.BytesIO(_flv())), on_idle=off.set)
    assert off.wait(5)


def test_lan_mode_off_and_reconnection(client, kobra):
    async def go():
        kobra.mode = "cloud"
        st = await client.get_status()
        assert st["state"] == "offline" and "Modalità LAN" in st["detail"]
        kobra.mode = "lan"
        assert (await client.get_status())["state"] == "idle"
        for c in list(kobra.conns):                   # la stampante si riavvia
            c.shutdown(socket.SHUT_RDWR)
        end = time.monotonic() + 3
        while client._mqtt.is_connected() and time.monotonic() < end:
            await asyncio.sleep(0.02)
        assert (await client.get_status())["state"] == "idle"
    asyncio.run(go())


def test_api_configuration_and_test(kobra, monkeypatch, tmp_path):
    mid = "any_cubic_kobra_x"
    monkeypatch.setattr(main.conn_store.config, "CONNECTIONS_CONFIG_PATH", tmp_path / "c.json")
    monkeypatch.setattr(main, "_mine_add", lambda m: None)
    with TestClient(main.app) as c:
        assert next(m for m in c.get("/api/machines").json() if m["id"] == mid)["connection"]["type"] == "handoff"
        r = c.post("/api/connections/test", json={"type": "anycubic_lan", "host": "127.0.0.1"})
        assert r.json() == {"ok": True, "detail": None}
        assert c.post(f"/api/connections/{mid}/config", json={"type": "anycubic_lan", "host": "127.0.0.1"}).status_code == 200
        row = next(x for x in c.get("/api/connections").json()["connections"] if x["machine_id"] == mid)
        assert row["type"] == "anycubic_lan" and row["configured"]
        assert next(m for m in c.get("/api/machines").json() if m["id"] == mid)["connection"]["type"] == "anycubic_lan"
        assert c.get(f"/api/printers/{mid}/status").json()["state"] == "idle"
        assert len(c.get(f"/api/printers/{mid}/filaments").json()["filaments"]) == 2
        # su disco solo l'indirizzo, mai credenziali
        assert json.loads((tmp_path / "c.json").read_text("utf-8"))[mid] == {"type": "anycubic_lan", "host": "127.0.0.1"}
    main._close_conn_client(main._BAMBU_CLIENTS.pop(mid)[1])


def test_discovery_keeps_secrets_out():
    d = discovery.parse_anycubic({"ctrlType": "cloud", "modelName": "Anycubic Kobra X", "token": TOKEN,
                                  "fileUploadurl": "http://x/gcode_upload?s=segreto"})
    assert d["model"] == "Kobra X" and d["mode"] == "cloud"
    assert TOKEN not in str(d) and "segreto" not in str(d)
    kobra_x = {"id": "k", "brand": "Anycubic", "model": "Kobra X", "process": "fdm",
               "connection": {"type": "handoff"}}
    assert discovery.compatible(kobra_x, "anycubic_lan") and not discovery.compatible(kobra_x, "moonraker")
    assert not discovery.compatible({**kobra_x, "brand": "Prusa"}, "anycubic_lan")
    assert discovery.match({"ip": "1.2.3.4", **d}, [kobra_x], {})["best"] == "k"


def test_states():
    n = lambda **k: A.normalize({"state": "busy", **k})["state"]  # noqa: E731
    assert n(project=None) == "printing"          # occupata: non si avvia niente
    assert n(project={"state": "auto_leveling"}) == "printing"
    assert n(project={"state": "printing", "pause": 1}) == "paused"
    assert n(project={"state": "stopping"}) == "cancelling"
    assert n(project={"state": "failed"}) == "error"
    # valori presi da una Kobra X vera
    lev = A.normalize({"state": "busy", "project": {"state": "auto_leveling", "progress": 10, "remain_time": 0}})
    assert (lev["state"], lev["progress"], lev["time_remaining_min"], lev["detail"]) == (
        "printing", None, None, "livella il piatto")
    done = A.normalize({"state": "free", "project": None, "last_project": {"state": "finished"}})
    assert (done["state"], done["detail"]) == ("idle", "stampa completata")
