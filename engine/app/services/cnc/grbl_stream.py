"""Invio con controllo alle macchine Grbl via USB (2026-11-21): laser
(Mecpow) e CNC (3018).

Prima l'invio reale era "una riga, aspetta ok" dentro la richiesta HTTP:
nessun avanzamento, nessuna pausa. Ora un thread per macchina:

- invio a conteggio dei caratteri (il buffer di ricezione di Grbl e' di
  128 byte: si mandano righe finche' ci stanno, ogni "ok" libera la sua);
- stato ogni 0,25 s con "?" (<Run|MPos:...|FS:...|Ov:feed,rapid,spindle>);
- comandi in tempo reale: "!" pausa, "~" riprendi, Ctrl-X stop (reset:
  ferma motori e laser/mandrino), override di avanzamento 0x90/0x91/0x92 e
  di potenza/mandrino 0x99/0x9A/0x9B.

Codice originale (idee: LaserGRBL GPL-3.0, protocollo documentato nel wiki
di Grbl 1.1).
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any, Dict, List, Optional

RX_BUFFER = 127
_STATUS = re.compile(r"<([^|>]+)\|(.*)>")

CTRL = {
    "pause": b"!", "resume": b"~", "stop": b"\x18",
    "feed0": b"\x90", "feed+": b"\x91", "feed-": b"\x92",
    "power0": b"\x99", "power+": b"\x9a", "power-": b"\x9b",
}


class Streamer(threading.Thread):
    def __init__(self, port: str, baud: int, lines: List[str], opener=None):
        super().__init__(daemon=True)
        self.port, self.baud = port, baud
        self.lines = [ln.split(";")[0].strip() for ln in lines]
        self.lines = [ln for ln in self.lines if ln]
        self.opener = opener
        self.state = "connessione"
        self.sent = 0
        self.acked = 0
        self.grbl = ""
        self.mpos: Optional[List[float]] = None
        self.ov: Optional[List[int]] = None
        self.error: Optional[str] = None
        self.started = time.time()
        self._ser = None
        self._lock = threading.Lock()
        self._halt = False

    # ------------------------------------------------------------ info
    def info(self) -> Dict[str, Any]:
        total = len(self.lines)
        return {"state": self.state, "sent": self.sent, "acked": self.acked, "total": total,
                "progress": round(self.acked / total, 4) if total else 0.0,
                "grbl": self.grbl, "mpos": self.mpos,
                "feed_ov": self.ov[0] if self.ov else None,
                "power_ov": self.ov[2] if self.ov and len(self.ov) > 2 else None,
                "elapsed_s": round(time.time() - self.started), "error": self.error}

    # ------------------------------------------------------------ comandi
    def control(self, cmd: str) -> None:
        if cmd not in CTRL:
            raise ValueError("comando sconosciuto")
        with self._lock:
            if self._ser is None:
                raise RuntimeError("macchina non collegata")
            self._ser.write(CTRL[cmd])
        if cmd == "pause":
            self.state = "in pausa"
        elif cmd == "resume" and self.state == "in pausa":
            self.state = "invio"
        elif cmd == "stop":
            self._halt = True
            self.state = "fermato"

    def _open(self):
        if self.opener is not None:
            return self.opener()
        import serial
        return serial.serial_for_url(self.port, self.baud, timeout=0.05)

    def _parse(self, line: str, pending: List[int]) -> None:
        if line.startswith("ok"):
            if pending:
                pending.pop(0)
            self.acked += 1
        elif line.startswith("error"):
            if pending:
                pending.pop(0)
            self.acked += 1
            self.error = f"Grbl: {line} alla riga {self.acked}"
        elif line.startswith("ALARM"):
            self.error = f"Allarme della macchina: {line}"
            self.state = "errore"
            self._halt = True
        else:
            m = _STATUS.match(line)
            if m:
                self.grbl = m.group(1).split(":")[0]
                for part in m.group(2).split("|"):
                    k, _, v = part.partition(":")
                    try:
                        if k in ("MPos", "WPos"):
                            self.mpos = [float(x) for x in v.split(",")]
                        elif k == "Ov":
                            self.ov = [int(x) for x in v.split(",")]
                    except ValueError:
                        pass

    def run(self) -> None:
        try:
            ser = self._open()
        except Exception as exc:
            self.state, self.error = "errore", f"non riesco ad aprire {self.port}: {exc}"
            return
        with self._lock:
            self._ser = ser
        buf = b""
        pending: List[int] = []
        last_q = 0.0
        self.state = "invio"
        try:
            ser.write(b"\r\n\r\n")
            time.sleep(0.2)
            while not self._halt:
                # manda righe finche' stanno nel buffer di Grbl
                while self.sent < len(self.lines) and self.state != "in pausa":
                    ln = self.lines[self.sent]
                    n = len(ln) + 1
                    if sum(pending) + n > RX_BUFFER:
                        break
                    with self._lock:
                        ser.write((ln + "\n").encode("ascii", "replace"))
                    pending.append(n)
                    self.sent += 1
                now = time.time()
                if now - last_q > 0.25:
                    with self._lock:
                        ser.write(b"?")
                    last_q = now
                data = ser.read(256)
                if data:
                    buf += data
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        line = raw.decode("ascii", "replace").strip()
                        if line:
                            self._parse(line, pending)
                if self.acked >= len(self.lines) and not pending:
                    self.state = "finito"
                    break
                if not data:
                    time.sleep(0.01)
        except Exception as exc:
            self.state, self.error = "errore", str(exc)
        finally:
            with self._lock:
                try:
                    ser.close()
                except Exception:
                    pass
                self._ser = None


_STREAMS: Dict[str, Streamer] = {}


def start(machine_id: str, port: str, baud: int, gcode: str, opener=None) -> Streamer:
    cur = _STREAMS.get(machine_id)
    if cur is not None and cur.is_alive() and cur.state in ("connessione", "invio", "in pausa"):
        raise RuntimeError("la macchina sta gia' lavorando: fermala o aspetta la fine")
    s = Streamer(port, baud, gcode.splitlines(), opener)
    _STREAMS[machine_id] = s
    s.start()
    return s


def get(machine_id: str) -> Optional[Streamer]:
    return _STREAMS.get(machine_id)
