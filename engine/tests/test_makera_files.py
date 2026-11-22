"""Memoria della Makera Z1 (2026-11-22): elenco, invio con rilettura,
eliminazione. Una Z1 finta che parla il protocollo dei file."""

import struct

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.cnc import makera_files as mf
from app.services.cnc import z1proto

F = z1proto.FRAME_TYPES


class Fr:
    def __init__(self, t, p=b""):
        self.type, self.payload = t, p


class FakeZ1:
    """Simula la scheda SD: upload guidato dalla macchina, poi download."""

    def __init__(self, corrupt=False, challenge=True, listing=b"", rm_error=False):
        self.files = {}
        self.out = []
        self.sent = []
        self.corrupt = corrupt
        self.challenge = challenge
        self.listing = listing
        self.rm_error = rm_error
        self.mode = None
        self.path = None
        self.buf = b""
        self.blocks = 0
        self.dl = b""

    def send_frame(self, t, p):
        p = p.encode() if isinstance(p, str) else bytes(p)
        self.sent.append((t, p))
        if t == F["command"]:
            cmd = p.decode()
            if cmd.startswith("ls"):
                self.out += [Fr(F["load_info"], self.listing), Fr(F["load_finish"], b"Load directory finished.\r\n")]
            elif cmd.startswith("rm"):
                self.out.append(Fr(F["load_error"], b"Could not delete x\r\n") if self.rm_error else Fr(F["normal_info"], b"ok\r\n"))
        elif t == F["file_start"]:
            verb, path = p.decode().strip().split(" ", 1)
            self.mode, self.path = verb, path
            if verb == "download":
                self.dl = self.files[path]
                if self.corrupt:
                    self.dl = self.dl[:-1] + b"X"
                self.out.append(Fr(F["file_md5"], b"0" * 32))  # MD5 finto, come una Z1 di serie
        elif t == F["file_md5"] and self.mode == "upload":
            if self.challenge:
                self.challenge = False
                self.out.append(Fr(F["file_md5"], b""))
            else:
                self.out.append(Fr(F["file_view"], b""))
        elif t == F["file_view"] and self.mode == "upload":
            self.blocks = struct.unpack(">I", p[:4])[0]
            self.out.append(Fr(F["file_data"], struct.pack(">I", 1)))
        elif t == F["file_data"] and self.mode == "upload":
            seq = struct.unpack(">I", p[:4])[0]
            self.buf += p[4:]
            if seq < self.blocks:
                self.out.append(Fr(F["file_data"], struct.pack(">I", seq + 1)))
            else:
                self.files[self.path] = self.buf
                self.buf = b""
                self.out.append(Fr(F["file_end"], b"ok\r\n"))
        elif t == F["file_view"] and self.mode == "download":
            n = (len(self.dl) + mf.BLOCK - 1) // mf.BLOCK
            self.out.append(Fr(F["file_view"], struct.pack(">IH", n, mf.BLOCK)))
        elif t == F["file_data"] and self.mode == "download":
            seq = struct.unpack(">I", p)[0]
            self.out.append(Fr(F["file_data"], p + self.dl[(seq - 1) * mf.BLOCK: seq * mf.BLOCK]))
        elif t == F["file_end"]:
            self.out.append(Fr(F["file_end"], b"ok\r\n"))

    def read_frames(self, timeout):
        out, self.out = self.out, []
        return out


def test_elenco():
    txt = (b"System\x01Volume/ 0 20260505190850\r\n.md5/ 0 19800101000032\r\n"
           b"Pezzo\x01uno.nc  1234 20261122101500\r\nA.nc  5 19800101000000\r\n")
    r = mf.list_dir(FakeZ1(listing=txt), "")
    assert r["path"] == "/sd/gcodes"
    assert [e["name"] for e in r["entries"]] == ["System Volume", "A.nc", "Pezzo uno.nc"]
    assert r["entries"][0]["dir"] and r["entries"][2]["size"] == 1234
    assert r["entries"][2]["modified"] == "2026-11-22T10:15:00" and r["entries"][1]["modified"] is None


def test_percorsi_e_nomi():
    assert mf.safe_path("Examples/Tests") == "/sd/gcodes/Examples/Tests"
    assert mf.safe_path("/sd/gcodes/a.nc") == "/sd/gcodes/a.nc"
    for bad in ("../config.txt", ".md5", "a/../../x"):
        with pytest.raises(mf.PathError):
            mf.safe_path(bad)
    assert mf.upload_name("Il mio lavoro (v2)") == "Il_mio_lavoro_v2.nc"
    assert mf.upload_name("C:\\x\\targa.gcode") == "targa.gcode"


def test_invio_con_rilettura_completa():
    z = FakeZ1()
    data = bytes(range(256)) * 100  # 25.6 KB -> 4 blocchi
    steps = []
    r = mf.upload(z, "prova.nc", data, lambda ph, d, n: steps.append(ph))
    assert r["path"] == "/sd/gcodes/prova.nc" and r["size"] == len(data)
    assert z.files["/sd/gcodes/prova.nc"] == data
    assert steps[0] == "upload" and "verify" in steps and steps[-1] == "done"
    # rilettura di tutti i blocchi
    asked = [p for t, p in z.sent if t == F["file_data"] and len(p) == 4]
    assert len(asked) == 4


def test_rilettura_diversa_annulla():
    z = FakeZ1(corrupt=True)
    with pytest.raises(mf.FilesError, match="diverso"):
        mf.upload(z, "prova.nc", b"G0 X0\n" * 10)
    assert z.sent[-1][0] == F["file_cancel"]


def test_file_vuoto_o_macchina_muta():
    with pytest.raises(mf.FilesError):
        mf.upload(FakeZ1(), "x.nc", b"")

    class Muta(FakeZ1):
        def read_frames(self, timeout):
            return []

    with pytest.raises(mf.FilesError, match="non risponde"):
        mf.upload(Muta(), "x.nc", b"G0\n")


def test_elimina():
    assert mf.delete(FakeZ1(), "a.nc")["deleted"] is True
    with pytest.raises(mf.FilesError):
        mf.delete(FakeZ1(rm_error=True), "a.nc")
    with pytest.raises(mf.PathError):
        mf.delete(FakeZ1(), "")


def test_endpoint_solo_makera_collegata():
    c = TestClient(app)
    assert c.get("/api/cnc/machines/genmitsu_3018_rex/files").status_code == 422
    assert c.get("/api/cnc/machines/makera_z1pro/files").status_code == 409
    assert c.get("/api/cnc/machines/makera_z1pro/files/transfer").json() == {"phase": "none"}


def test_frame_senza_payload():
    # la Z1 manda B1 vuoto per chiedere di ripetere l'MD5 (LEN = 3)
    frames, rest = z1proto.decode_stream(z1proto.encode_frame(F["file_md5"], b""))
    assert len(frames) == 1 and frames[0].payload == b"" and rest == b""
