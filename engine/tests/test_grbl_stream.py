"""Invio Grbl con controllo (services/cnc/grbl_stream.py), con un Grbl finto."""

import threading
import time

import pytest

from app.services.cnc import grbl_stream as G


class FakeGrbl:
    """Porta seriale finta: risponde ok a ogni riga, stato a '?', gestisce ! ~ e Ctrl-X."""

    def __init__(self, slow: float = 0.0):
        self.out = bytearray()
        self.got = []
        self.realtime = []
        self.slow = slow
        self.lock = threading.Lock()
        self.part = b""
        self.held = False

    def write(self, data: bytes):
        for b in data:
            ch = bytes([b])
            if ch in (b"?", b"!", b"~", b"\x18") or b >= 0x80:
                self.realtime.append(ch)
                with self.lock:
                    if ch == b"?":
                        st = "Hold" if self.held else "Run"
                        self.out += f"<{st}|MPos:1.000,2.000,0.000|FS:1000,500|Ov:100,100,100>\r\n".encode()
                    elif ch == b"!":
                        self.held = True
                    elif ch == b"~":
                        self.held = False
                continue
            self.part += ch
            if ch == b"\n":
                line = self.part.decode().strip()
                self.part = b""
                if line:
                    self.got.append(line)
                    if self.slow:
                        time.sleep(self.slow)
                    with self.lock:
                        self.out += b"ok\r\n"

    def read(self, n):
        with self.lock:
            if self.held:
                d = bytes(self.out[:n]) if self.out.startswith(b"<") else b""
            else:
                d = bytes(self.out[:n])
            del self.out[:len(d)]
        if not d:
            time.sleep(0.005)
        return d

    def close(self):
        pass


def _wait(s, states, timeout=20.0):
    t = time.time()
    while time.time() - t < timeout:
        if s.state in states:
            return
        time.sleep(0.02)
    raise AssertionError(f"stato {s.state}")


def test_streams_all_lines_with_progress():
    fake = FakeGrbl()
    s = G.start("m1", "fake", 115200, "G21\nG90\n; commento\n" + "\n".join(f"G1 X{i} Y{i} S100" for i in range(200)),
                opener=lambda: fake)
    _wait(s, ("finito",))
    assert s.info()["acked"] == 202 and s.info()["progress"] == 1.0
    assert fake.got[:2] == ["G21", "G90"] and len(fake.got) == 202
    assert s.info()["mpos"] == [1.0, 2.0, 0.0] and s.info()["feed_ov"] == 100


def test_pause_resume_and_overrides():
    fake = FakeGrbl(slow=0.003)
    s = G.start("m2", "fake", 115200, "\n".join(f"G1 X{i}" for i in range(400)), opener=lambda: fake)
    time.sleep(0.1)
    s.control("pause")
    assert s.state == "in pausa" and b"!" in fake.realtime
    s.control("feed+")
    s.control("power-")
    assert b"\x91" in fake.realtime and b"\x9b" in fake.realtime
    s.control("resume")
    _wait(s, ("finito",))
    with pytest.raises(ValueError):
        s.control("boh")


def test_stop_and_busy_guard():
    fake = FakeGrbl(slow=0.01)
    s = G.start("m3", "fake", 115200, "\n".join(f"G1 X{i}" for i in range(500)), opener=lambda: fake)
    time.sleep(0.05)
    with pytest.raises(RuntimeError):
        G.start("m3", "fake", 115200, "G1 X1", opener=lambda: FakeGrbl())
    s.control("stop")
    s.join(2)
    assert s.state == "fermato" and b"\x18" in fake.realtime and s.acked < 500


def test_alarm_stops_stream():
    class Alarm(FakeGrbl):
        def write(self, data):
            super().write(data)
            if len(self.got) == 3:
                with self.lock:
                    self.out += b"ALARM:2\r\n"
    s = G.start("m4", "fake", 115200, "\n".join(f"G1 X{i}" for i in range(50)), opener=lambda: Alarm())
    _wait(s, ("errore",))
    assert "Allarme" in s.info()["error"]
