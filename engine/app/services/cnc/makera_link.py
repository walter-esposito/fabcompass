"""Sessione TCP sul protocollo Makera Z1 (OrcaForge fase 1, modulo CNC).

MakeraLink: connessione TCP (default host:2222, timeout 8 s), handshake
"model" (riga 0x90 "model = ..."), comandi testuali (frame 0xA2) con
classificazione delle righe di risposta, status (0x81), diagnostics (0x82),
invio righe G-code con backpressure intrinseco (1 ack per riga), override
feed/mandrino (M220/M223) e pause/resume/stop/clear_alarm/home.

POLICY NO-RETRY: a ogni timeout (o dato corrotto) il link viene segnato
.broken = True e chiuso; il chiamante deve creare una nuova MakeraLink.

Implementazione clean-room (nessun codice copiato). Reference concettuale:
openspindle/openspindle (src/machine/core/session.ts,
src/machine/firmware/makera/commands.ts, licenza MIT).

Solo stdlib (socket, time) + z1proto.
"""

from __future__ import annotations

import socket
import time
from typing import Callable, Optional

from . import z1proto

_POLL_INTERVAL = 0.25
_PAUSE_TIMEOUT = 80.0
_STOP_TIMEOUT = 10.0


class MakeraLink:
    """Sessione TCP verso il firmware Makera Z1."""

    class LinkTimeout(Exception):
        """Timeout di attesa della macchina: link non riutilizzabile."""

    def __init__(self, host: str, port: int = 2222, timeout: float = 8.0):
        self.host = host
        self.port = port
        self.timeout = float(timeout)
        self.broken = False
        self.last_status = None
        self.last_diag = None
        self.model_name = None
        self.model_id = None
        self.model_rev = None
        self.model_state = None
        self._sock = None
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect((host, port))
        except Exception:
            sock.close()
            raise
        self._sock = sock
        try:
            self._handshake()
        except Exception:
            self.close()
            raise

    # -- ciclo di vita -----------------------------------------------------

    def close(self) -> None:
        """Chiude il socket (idempotente)."""
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def _sock_or_raise(self) -> socket.socket:
        if self._sock is None:
            raise RuntimeError("collegamento chiuso")
        return self._sock

    def _handshake(self) -> None:
        """Legge la riga "model = ..." (frame 0x90) e salva modello/stato."""
        for line in self.command("model"):
            try:
                name, model_id, model_rev, state = z1proto.parse_model(line)
            except ValueError:
                continue
            if model_id not in (3, 4):
                raise ValueError(f"modello Makera non riconosciuto (id {model_id})")
            self.model_name = name
            self.model_id = model_id
            self.model_rev = model_rev
            self.model_state = state
            return
        raise ValueError("model line non ricevuta durante handshake")

    # -- lettura frame -------------------------------------------------------

    def _break_link(self) -> None:
        self.broken = True
        self.close()

    def _read_frames(self, deadline: float) -> list:
        """Loop read + decode_stream fino al deadline.

        Ritorna un lotto non vuoto di frame; timeout, socket errato o frame
        corrotto -> .broken = True, close() e LinkTimeout/FrameError.
        """
        t0 = time.monotonic()
        budget = deadline - t0
        buf = b""
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self._sock is None:
                self._break_link()
                raise self.LinkTimeout(f"nessuna risposta della macchina entro {budget:.1f} s")
            self._sock.settimeout(remaining)
            try:
                chunk = self._sock.recv(4096)
            except OSError:
                self._break_link()
                raise self.LinkTimeout(f"nessuna risposta della macchina entro {budget:.1f} s")
            if not chunk:
                self._break_link()
                raise self.LinkTimeout(f"nessuna risposta della macchina entro {budget:.1f} s")
            buf += chunk
            try:
                frames, buf = z1proto.decode_stream(buf)
            except z1proto.FrameError:
                self._break_link()
                raise
            if frames:
                return frames

    # -- comandi ---------------------------------------------------------------

    def command(self, text: str, timeout: Optional[float] = None, ack: bool = True) -> list:
        """Invia un comando testuale (frame 0xA2) e ritorna le righe info accumulate.

        timeout: budget di attesa (default self.timeout); ack=False: non attende
        l'ack, ritorna subito dopo il primo lotto di frame ricevuto.
        """
        sock = self._sock_or_raise()
        budget = self.timeout if timeout is None else float(timeout)
        deadline = time.monotonic() + budget
        info: list = []
        try:
            sock.sendall(z1proto.encode_frame(z1proto.FRAME_TYPES["command"], text.encode("ascii")))
            while True:
                for frame in self._read_frames(deadline):
                    ftype = frame.type
                    if ftype == z1proto.FRAME_TYPES["normal_info"]:
                        for line in frame.payload.decode("utf-8", "replace").split("\n"):
                            line = line.strip()
                            if not line:
                                continue
                            kind = z1proto.classify(line)
                            if kind == "ack":
                                return info
                            if kind == "alarm":
                                raise RuntimeError(f"ALARM macchina: {line}")
                            if kind == "error":
                                raise RuntimeError(f"errore macchina: {line}")
                            if kind in ("halt", "abort"):
                                raise RuntimeError(f"esecuzione interrotta: {line}")
                            if kind == "rejection":
                                raise RuntimeError(f"comando rigettato dalla macchina: {line}")
                            if kind == "job_fault":
                                raise RuntimeError(f"guasto job macchina: {line}")
                            info.append(line)
                    elif ftype == z1proto.FRAME_TYPES["status"]:
                        self.last_status = z1proto.parse_status(
                            frame.payload.decode("utf-8", "replace").strip()
                        )
                    elif ftype == z1proto.FRAME_TYPES["diagnostics"]:
                        self.last_diag = frame.payload.decode("utf-8", "replace")
                    # altre classi di frame: ignora
                if not ack:
                    return info
        except self.LinkTimeout:
            raise self.LinkTimeout(f"nessuna risposta della macchina entro {budget:.1f} s")

    def status(self) -> dict:
        """Richiede lo status: "diagnose" + control '?' e attende il frame 0x81."""
        self.command("diagnose", ack=False)
        sock = self._sock_or_raise()
        deadline = time.monotonic() + self.timeout
        try:
            sock.sendall(z1proto.encode_frame(z1proto.FRAME_TYPES["control"], b"?"))
            while True:
                for frame in self._read_frames(deadline):
                    if frame.type == z1proto.FRAME_TYPES["status"]:
                        st = z1proto.parse_status(frame.payload.decode("utf-8", "replace").strip())
                        self.last_status = st
                        return st
        except self.LinkTimeout:
            raise self.LinkTimeout(f"nessuna risposta della macchina entro {self.timeout:.1f} s")

    def _status_tolerant(self, budget: Optional[float] = None) -> Optional[dict]:
        """Legge lo status (0x81) drenando le righe 0x90 (info/alarm/errore).

        Usato da stop() dopo l'halt: la macchina emette una riga 0x90
        'ALARM: ...' che va drenata e NON trattata come errore. Ritorna lo
        status 0x81 letto o None se assente entro il budget.
        """
        sock = self._sock_or_raise()
        if budget is None:
            budget = self.timeout
        deadline = time.monotonic() + budget
        try:
            sock.sendall(z1proto.encode_frame(z1proto.FRAME_TYPES["control"], b"?"))
            while True:
                for frame in self._read_frames(deadline):
                    if frame.type == z1proto.FRAME_TYPES["status"]:
                        st = z1proto.parse_status(frame.payload.decode("utf-8", "replace").strip())
                        self.last_status = st
                        return st
                    if frame.type == z1proto.FRAME_TYPES["diagnostics"]:
                        self.last_diag = frame.payload.decode("utf-8", "replace")
                    # 0x90 e altre classi: drenati, NON sollevati
        except self.LinkTimeout:
            return None

    def send_lines(self, lines: list, on_line: Optional[Callable] = None) -> int:
        """Invia le righe una per una: 1 ack per riga (backpressure intrinseco).

        on_line(i, n) dopo ogni ack; errore -> close() e propagazione.
        Ritorna il numero di righe ackate.
        """
        total = len(lines)
        sent = 0
        try:
            for i, line in enumerate(lines):
                self.command(line)
                sent += 1
                if on_line is not None:
                    on_line(i, total)
        except Exception:
            self.close()
            raise
        return sent

    # -- override e controllo ---------------------------------------------------

    def feed_override(self, pct: float) -> dict:
        """Override feed (M220); il firmware clampa 10..1000: verifica via status."""
        self.command(f"M220 S{pct:.0f}")
        st = self.status()
        clamped = min(1000.0, max(10.0, float(pct)))
        if abs(st["feed"][2] - clamped) > 1e-3:
            raise RuntimeError("override feed non confermato dalla macchina (M220)")
        return st

    def spindle_override(self, pct: float) -> dict:
        """Override mandrino (M223); il firmware clampa 10..1000: verifica via status."""
        self.command(f"M223 S{pct:.0f}")
        st = self.status()
        clamped = min(1000.0, max(10.0, float(pct)))
        if abs(st["spindle"][2] - clamped) > 1e-3:
            raise RuntimeError("override spindle non confermato dalla macchina (M223)")
        return st

    def pause(self) -> dict:
        st0 = self.status()
        if st0.get("state") != "Run" or st0.get("progress") is None:
            raise RuntimeError(
                f"pause richiesta ma la macchina non e' in esecuzione (stato {st0.get('state')})"
            )
        self.command("suspend", ack=False)
        start = time.monotonic()
        state = st0.get("state")
        while True:
            if time.monotonic() - start > _PAUSE_TIMEOUT:
                raise RuntimeError(f"pause non confermata (stato finale {state})")
            time.sleep(_POLL_INTERVAL)
            st = self.status()
            state = st.get("state")
            if state == "Pause":
                return st

    def resume(self) -> dict:
        st0 = self.status()
        if st0.get("state") != "Pause":
            raise RuntimeError(
                f"resume richiesto ma la macchina non e' in pausa (stato {st0.get('state')})"
            )
        self.command("resume", ack=False)
        start = time.monotonic()
        state = st0.get("state")
        while True:
            if time.monotonic() - start > _PAUSE_TIMEOUT:
                raise RuntimeError(f"resume non confermato (stato finale {state})")
            time.sleep(_POLL_INTERVAL)
            st = self.status()
            state = st.get("state")
            if state in ("Run", "Idle"):
                return st

    def stop(self) -> dict:
        """Halt immediato (control 0x18, senza attese) e attesa stato Alarm (max 10 s)."""
        sock = self._sock_or_raise()
        sock.sendall(z1proto.encode_frame(z1proto.FRAME_TYPES["control"], b"\x18"))
        start = time.monotonic()
        state = None
        while True:
            if time.monotonic() - start > _STOP_TIMEOUT:
                raise RuntimeError(f"halt non confermato (stato finale {state})")
            time.sleep(_POLL_INTERVAL)
            st = self._status_tolerant()
            if st is not None:
                state = st.get("state")
                if state == "Alarm":
                    return st

    def clear_alarm(self) -> dict:
        st = self.status()
        if st.get("state") != "Alarm":
            raise RuntimeError(f"nessun alarm da liberare (stato {st.get('state')})")
        self.command("$X")
        st = self.status()
        if st.get("state") == "Alarm":
            raise RuntimeError(f"alarm non liberato (stato {st.get('state')})")
        return st

    def home(self) -> dict:
        self.command("$H", timeout=80.0)
        return self.status()