"""Simulatore Z1 in Python (test-double) - FabCompass fase 1, protocollo Makera.

Server TCP (127.0.0.1, porta effimera) con thread acceptor (1 client alla
volta; un secondo client -> destroy) che implementa il sottoinsieme
comandi/stati del protocollo Makera Z1 richiesto dai test (spec
engine/tests/_spec_z1_4.md):

- handshake "model" (frame 0x90: SOLO la riga model, SENZA ok, come il
  firmware reale MakeraZ1Firmware SimpleShell::model_command)
- diagnostics "diagnose" (frame 0x82)
- status "?" (frame 0x81, statusText in formato esatto per
  z1proto.parse_status)
- comandi 0xA2: $H, $X, $J, suspend/resume, M220/M223 (override clampati
  10..1000), M3/M5, righe G-code (X/Y/Z in mm, coordinate assolute)
- halt: control 0x18 -> halt(1, ...); iniezione guasti: estop (boot Alarm,
  halt_reason 2), fail_at_line (N-esima riga G-code eseguita -> halt(3,
  "ALARM: Probe failed to complete")), drop_acks (regex: la riga viene
  eseguita ma la "ok" non viene inviata).

Solo stdlib (socket, threading, re, time) + codec engine
("from app.services.cnc import z1proto"). Reference concettuale:
openspindle/openspindle tools/z1-simulator (device.ts, transfer.ts - MIT).
"""

from __future__ import annotations

import re
import socket
import threading
import time

from app.services.cnc import z1proto

_MAX_DELAY = 0.05      # sleep massimo tra un frame e l'altro (spec: <= 0.05)
_SUSPEND_LAG = 0.05    # ritardo Wait -> Pause durante "suspend"
_RECV_TIMEOUT = 0.25   # timeout accept/recv: permette lo stop senza deadlock
_MODEL_LINE = "model = Z1 Pro, 4, 4, 0, {state}"
# Carvera (CarveraFirmware SimpleShell::model_command): niente stato in coda
_MODEL_LINES = {"Z1P": _MODEL_LINE, "C1": "model = C1, 1, 5, 0", "CA1": "model = CA1, 2, 0, 0"}
# soft endstop per modello (config.default / config2.default della Carvera)
_LIMITS = {"Z1P": ((-206.0, -1.0), (-206.0, -1.0), (-102.0, -1.0)),
           "C1": ((-371.0, -1.0), (-250.0, -1.0), (-135.0, -1.0)),
           "CA1": ((-302.0, -1.0), (-212.0, -1.0), (-121.0, -1.0))}

# Classificazione dei comandi testuali (frame 0xA2)
_RE_M220 = re.compile(r"^M220\s+S\s*(\d+(?:\.\d+)?)", re.I)
_RE_M223 = re.compile(r"^M223\s+S\s*(\d+(?:\.\d+)?)", re.I)
_RE_M3 = re.compile(r"^M3\b", re.I)
_RE_M5 = re.compile(r"^M5\b", re.I)
_RE_GCODE = re.compile(r"^[GFM]\d")
_RE_OUTPUT = re.compile(r"^M(821|822|851|852|811|812|801|802|331\.4|332\.4|331\.1|332\.1|7|9)(?![\d.])", re.I)
_RE_GWORD = re.compile(r"\bG(\d+)\b", re.I)
_RE_AXIS = re.compile(r"([XYZ])([-+]?(?:\d+(?:\.\d+)?|\.\d+))", re.I)


def _clamp_pct(value: float) -> float:
    """Applica il clamp firmware 10..1000 a un override percentuale."""
    return min(1000.0, max(10.0, float(value)))


class Z1Sim:
    """Simulatore Z1 (test-double): stato interno + server TCP 1-client."""

    def __init__(
        self,
        estop: bool = False,
        drop_acks: str | None = None,
        fail_at_line: int | None = None,
        delay: float = 0.001,
        soft_limits: bool = False,
        start_mpos: tuple | None = None,
        model: str = "Z1P",
    ) -> None:
        # modello simulato: "Z1P" (default), "C1" Carvera, "CA1" Carvera Air
        self.model = model
        # Iniezione guasti e ritardi (delay clampato a 0..0.05)
        self._estop = bool(estop)
        self._drop_acks = drop_acks
        self._fail_at_line = fail_at_line
        self._delay = min(max(float(delay), 0.0), _MAX_DELAY)
        # Stato interno (spec 4)
        self._state = "Alarm" if self._estop else "Idle"
        self._halt_reason: int | None = 2 if self._estop else None
        self._mpos = [0.0] * 5
        if start_mpos is not None:
            for i, v in enumerate(start_mpos[:3]):
                self._mpos[i] = float(v)
        self._offset = [0.0, 0.0, 0.0]   # origine pezzo (G10 L20): wpos = mpos - offset
        self._wpos = list(self._mpos)
        self._relative = False            # G91
        self._light = False               # M821/M822
        self._vacuum = False              # M851/M852
        self._air = False                 # M811/M812 ventola mandrino
        self._fan = False                 # M801/M802 ventola macchina
        self._antistatic = False          # M331.4/M332.4
        self._blowing = False             # M331.1/M332.1
        # limiti di corsa reali Z1 (coordinate macchina): oltre -> allarme
        self._soft_limits = bool(soft_limits)
        self._feed_override = 100.0
        self._spindle_override = 100.0
        self._tool = 1
        self._tool_target = 0
        # lavoro guidato: quota MACCHINA della superficie del pezzo per G38.2
        # (None = niente sotto: la sonda non tocca e va in allarme)
        self.probe_surface_mz: float | None = None
        self._spindle_on = False
        self._lines_played = 0
        self._commands_seen: list[str] = []
        # Server TCP (avviato da start())
        self._port: int | None = None
        self._server: socket.socket | None = None
        self._client: socket.socket | None = None
        self._acceptor_thread: threading.Thread | None = None
        self._client_thread: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self._stopped = False
        self._lock = threading.Lock()

    # -- ciclo di vita ---------------------------------------------------------

    def start(self) -> None:
        """Avvia il server su 127.0.0.1:0 (porta effimera, letta da .port)."""
        with self._lock:
            if self._server is not None:
                return  # gia' avviato: no-op
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            sock.settimeout(_RECV_TIMEOUT)  # accept a timeout: stop senza hang
            self._port = sock.getsockname()[1]
            self._server = sock
            self._stopped = False
            self._stop_evt.clear()
            self._acceptor_thread = threading.Thread(
                target=self._acceptor, name="z1sim-acceptor", daemon=True
            )
            self._acceptor_thread.start()

    def stop(self) -> None:
        """Chiude server e client e aspetta i thread (idempotente)."""
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            server, self._server = self._server, None
            client, self._client = self._client, None
            acceptor, self._acceptor_thread = self._acceptor_thread, None
            client_t, self._client_thread = self._client_thread, None
        self._stop_evt.set()
        for s in (server, client):
            if s is not None:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    s.close()
                except OSError:
                    pass
        # aspetta i thread (mai quello corrente: evita self-join)
        for t in (acceptor, client_t):
            if t is not None and t is not threading.current_thread():
                t.join(timeout=2.0)

    # -- acceptor e serve --------------------------------------------------------

    def _acceptor(self) -> None:
        """Accetta 1 client alla volta (come OpenSpindle).

        Un secondo client concorrente (slot ancora occupato dopo una breve
        attesa) -> destroy (stop); un ri-collegamento dopo la disconnessione
        del primo client viene servito normalmente.
        """
        server = self._server
        try:
            while server is not None and not self._stop_evt.is_set():
                try:
                    conn, _addr = server.accept()
                except socket.timeout:
                    continue  # ri-controlla la condizione di stop
                except OSError:
                    break  # server chiuso da stop()
                if self._client is not None:
                    # Slot occupato: attendi che l'eventuale vecchio client
                    # disconnesso lo liberi (il suo thread serve). Se resta
                    # occupato, e' un secondo client concorrente -> destroy.
                    deadline = time.monotonic() + 0.3
                    while (self._client is not None
                           and not self._stop_evt.is_set()
                           and time.monotonic() < deadline):
                        time.sleep(0.01)
                    if self._client is not None:
                        # secondo client in parallelo: distruggi la sessione
                        try:
                            conn.close()
                        except OSError:
                            pass
                        self.stop()
                        return
                self._client = conn
                self._client_thread = threading.Thread(
                    target=self._serve, args=(conn,),
                    name="z1sim-client", daemon=True,
                )
                self._client_thread.start()
        except Exception:
            pass  # thread daemon: la sessione termina senza traceback
        # sicurezza: chiude un eventuale client ancora aperto
        client = self._client
        self._client = None
        if client is not None:
            try:
                client.close()
            except OSError:
                pass

    def _serve(self, conn: socket.socket) -> None:
        """Loop read + decode_stream sul client, fino a stop o chiusura."""
        try:
            conn.settimeout(_RECV_TIMEOUT)
            buf = b""
            while not self._stop_evt.is_set():
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    continue  # ri-controlla la condizione di stop
                except OSError:
                    break  # client chiuso (anche da stop())
                if not chunk:
                    break  # chiusura lato client
                buf += chunk
                try:
                    frames, buf = z1proto.decode_stream(buf)
                except z1proto.FrameError:
                    break  # flusso corrotto: termina la sessione
                for frame in frames:
                    try:
                        self._handle_frame(frame)
                    except OSError:
                        return  # client perso durante la risposta
                    if self._stop_evt.is_set():
                        return
        finally:
            # libera il slot client (solo se e' ancora il nostro conn)
            if self._client is conn:
                self._client = None
            try:
                conn.close()
            except OSError:
                pass

    # -- gestione frame ------------------------------------------------------------

    def _handle_frame(self, frame: z1proto.Frame) -> None:
        """Smista un frame in ingresso: 0xA2 (comando) o 0xA1 (control)."""
        if frame.type == z1proto.FRAME_TYPES["command"]:
            self._handle_command(frame.payload.decode("ascii", "replace"))
        elif frame.type == z1proto.FRAME_TYPES["control"]:
            if frame.payload == b"?":
                # richiesta status: frame 0x81 con statusText (spec 4)
                self._send(
                    z1proto.FRAME_TYPES["status"],
                    self._status_text().encode("ascii"),
                )
            elif frame.payload == b"\x18":
                # halt immediato (stesso byte di controllo del firmware)
                self.halt(1, "ALARM: Halted - reset or $X to clear")
            elif frame.payload == b"!":
                # feed hold realtime: ferma il movimento in corso
                if self._state == "Run":
                    self._state = "Hold"
            elif frame.payload == b"~":
                # cycle resume realtime
                if self._state == "Hold":
                    self._state = "Idle"

    def _handle_command(self, raw: str) -> None:
        """Interpreta il payload testuale di un frame 0xA2 (spec 4)."""
        cmd = raw.rstrip("\r\n")
        self._commands_seen.append(cmd)
        if cmd == "model":
            # handshake: SOLO la riga model (comando di shell: il firmware
            # reale non manda "ok")
            self._send_info([_MODEL_LINES[self.model].format(state=self._state)])
        elif cmd == "diagnose":
            # diagnostics 0x82: I=1 se boot estop, 0 altrimenti
            payload = (f"{{S:0,0|V:{int(self._fan)},{30 if self._fan else 0}|F:{int(self._air)},{50 if self._air else 0}|G:{int(self._light)},0,0,"
                       f"{int(self._vacuum)},80|I:{1 if self._estop else 0}}}")
            if self.model == "C1":
                # Kernel::get_diagnose_string: V = aspiratore, R = aria;
                # G[3] (extendout) sempre 0 per un errore del firmware
                payload = (f"{{S:0,0|V:{int(self._vacuum)},{80 if self._vacuum else 0}|F:0,0"
                           f"|G:{int(self._light)},0,0,0,0|T:0|R:{int(self._air)}|C:0}}")
            elif self.model == "CA1":
                payload = (f"{{S:0,0|V:{int(self._fan)},{100 if self._fan else 0}|F:0,0"
                           f"|G:{int(self._light)},0,0,0,0|T:0}}")
            self._send(z1proto.FRAME_TYPES["diagnostics"],
                       payload.encode("ascii"))
        elif cmd == "$H":
            if self._estop:
                self.halt(2, "ALARM: Homing failed")
            else:
                # Home -> Idle subito, poi ok
                self._state = "Home"
                self._state = "Idle"
                self._send_info(["ok"])
        elif cmd == "$X":
            if self._state == "Alarm":
                self._state = "Idle"
                self._halt_reason = None
                self._send_info(["[Caution: Unlocked]", "ok"])
            else:
                self._send_info(["ok"])
        elif cmd.startswith("$J"):
            self._send_info(["ok"])
        elif re.match(r"^M0*6\s+T(-?\d+)$", cmd, re.I):
            # cambio utensile: va al cambio e aspetta "Continua" (niente ok
            # finche' non si conferma, come la Z1)
            self._tool_target = int(re.match(r"^M0*6\s+T(-?\d+)$", cmd, re.I).group(1))
            self._tool = -1
            self._state = "Tool"
        elif cmd == "M490.2":
            if self._state == "Tool":
                self._tool = self._tool_target
                self._state = "Idle"
            self._send_info(["ok"])
        elif re.match(r"^M493\.2\s+T(-?\d+)$", cmd, re.I):
            self._tool = int(re.match(r"^M493\.2\s+T(-?\d+)$", cmd, re.I).group(1))
            self._send_info(["ok"])
        elif re.match(r"^G90 G38\.2 Z(-?[\d.]+) F", cmd):
            target_w = float(re.match(r"^G90 G38\.2 Z(-?[\d.]+) F", cmd).group(1))
            target_m = target_w + self._offset[2]
            surf = self.probe_surface_mz
            if surf is None or surf < target_m:
                self._mpos[2] = target_m
                self._wpos[2] = target_m - self._offset[2]
                self.halt(3, "ALARM: Probe fail")
                return
            self._mpos[2] = surf + 0.02          # si ferma un filo dopo il contatto
            self._wpos[2] = self._mpos[2] - self._offset[2]
            m = self._mpos
            self._send_info([f"[PRB:{m[0]:.3f},{m[1]:.3f},{surf:.3f}:1]", "ok"])
        elif cmd == "suspend":
            self._do_suspend()
        elif cmd == "resume":
            self._do_resume()
        else:
            m = _RE_M220.match(cmd)
            if m is not None:
                # override feed, clampato come il firmware
                self._feed_override = _clamp_pct(float(m.group(1)))
                self._send_info(["ok"])
                return
            m = _RE_M223.match(cmd)
            if m is not None:
                # override mandrino, clampato come il firmware
                self._spindle_override = min(200.0, max(50.0, float(m.group(1))))  # SpindleControl.cpp: 50..200
                self._send_info(["ok"])
                return
            m_out = _RE_OUTPUT.match(cmd)
            if m_out is not None:
                code = m_out.group(1)
                if self.model != "Z1P":
                    # Carvera: M801/M802 = aspiratore (C1) o ventola (CA1),
                    # M7/M9 = aria (solo C1); M331.x/M851/M811 non toccano
                    # le uscite simulate
                    if code in ("821", "822"):
                        self._light = code == "821"
                    elif code in ("801", "802") and self.model == "C1":
                        self._vacuum = code == "801"
                    elif code in ("801", "802"):
                        self._fan = code == "801"
                    elif code in ("7", "9") and self.model == "C1":
                        self._air = code == "7"
                    self._send_info(["ok"])
                    return
                if code in ("7", "9"):
                    pass                      # Z1 Pro: M7/M9 disattivati
                elif code in ("821", "822"):
                    self._light = code == "821"
                elif code in ("801", "802"):
                    self._fan = code == "801"
                elif code in ("811", "812"):
                    self._air = code == "811"
                elif code in ("331.4", "332.4"):
                    self._antistatic = code == "331.4"
                elif code in ("331.1", "332.1"):
                    self._blowing = code == "331.1"
                else:
                    self._vacuum = code == "851"
                self._send_info(["ok"])
                return
            m3 = _RE_M3.match(cmd)
            m5 = _RE_M5.match(cmd)
            if m3 is not None or m5 is not None:
                # M3 (anche "M3 S<...>") = mandrino on; M5 = off (interno)
                self._spindle_on = m3 is not None
                self._send_info(["ok"])
                return
            if _RE_GCODE.match(cmd) is not None:
                self._do_gcode(cmd)
                return
            # comando non riconosciuto: rifiuto come il firmware (senza ok)
            self._send_info(["unknown command"])

    def _do_suspend(self) -> None:
        """suspend: Run -> Wait -> (0.05 s) -> Pause; righe info, senza ok."""
        if self._state in ("Pause", "Wait"):
            self._send_info(["Already suspended!"])
            return
        if self._state != "Run":
            self._send_info(["Can not suspend when not playing file!"])
            return
        self._state = "Wait"
        self._send_info(["Suspending , waiting for queue to empty..."])
        time.sleep(_SUSPEND_LAG)
        self._state = "Pause"
        self._send_info(["now save current pos...",
                         "Suspended, resume to continue playing"])

    def _do_resume(self) -> None:
        """resume: solo da Pause; state Run + righe info (senza ok)."""
        if self._state != "Pause":
            self._send_info(["Not suspended"])
            return
        self._send_info(["Resuming playing..."])
        self._state = "Run"
        self._send_info(["Playing file resumed"])

    def _do_gcode(self, line: str) -> None:
        """Esegue una riga G-code: mpos/wpos, lines_played, guasti iniettivi."""
        gw = {int(g) for g in _RE_GWORD.findall(line)}
        if 91 in gw:
            self._relative = True
        if 90 in gw:
            self._relative = False
        axes = [("XYZ".index(m.group(1).upper()), float(m.group(2)))
                for m in _RE_AXIS.finditer(line)]
        if 10 in gw and re.search(r"\bL20\b", line, re.I):
            # origine pezzo: la posizione attuale vale v in coordinate pezzo
            for axis, v in axes:
                self._offset[axis] = self._mpos[axis] - v
                self._wpos[axis] = v
            self._send_info(["ok"])
            return
        # movimento: G53 = coordinate macchina (one-shot), G91 relativo,
        # altrimenti coordinate pezzo (con offset 0 = comportamento storico)
        new = list(self._mpos)
        for axis, v in axes:
            if 53 in gw:
                new[axis] = v
            elif self._relative:
                new[axis] = self._mpos[axis] + v
            else:
                new[axis] = v + self._offset[axis]
        if self._soft_limits:
            for axis in range(3):
                lo, hi = _LIMITS[self.model][axis]
                if not lo - 1e-6 <= new[axis] <= hi + 1e-6:
                    self.halt(4, f"ALARM: Soft Endstop {'XYZ'[axis]} was exceeded")
                    return
        self._mpos = new
        for axis in range(3):
            self._wpos[axis] = self._mpos[axis] - self._offset[axis]
        self._lines_played += 1
        # guasto iniettivo: N-esima riga eseguita -> halt probe (senza ok)
        if (self._fail_at_line is not None
                and self._lines_played == self._fail_at_line):
            self.halt(3, "ALARM: Probe failed to complete")
            return
        # Alarm lock: in Alarm (e non $H/$X) -> errore (senza ok)
        if self._state == "Alarm":
            self._send_info(["error:Alarm lock"])
            return
        # drop_acks: la riga e' eseguita (mpos aggiornato) ma senza "ok"
        if self._drop_acks is not None and re.search(self._drop_acks, line):
            return
        self._send_info(["ok"])

    # -- status e halt --------------------------------------------------------------

    def _status_text(self) -> str:
        """Costruisce lo statusText del frame 0x81 (formato esatto spec 4)."""
        m, w = self._mpos, self._wpos
        t = (
            f"<{self._state}"
            f"|MPos:{m[0]:.4f},{m[1]:.4f},{m[2]:.4f},0.0000,0.0000"
            f"|WPos:{w[0]:.4f},{w[1]:.4f},{w[2]:.4f},0.0000,0.0000"
            f"|F:0.0,6000.0,{self._feed_override:.1f}"
            + (f"|S:0.0,0.0,{self._spindle_override:.1f},0,32.5,38.1,{int(self._blowing)},0,0,{int(self._antistatic)}"
               if self.model == "Z1P" else
               # Carvera: 9 valori (niente ionizzatore)
               f"|S:0.0,0.0,{self._spindle_override:.1f},0,32.5,38.1,0,0,0")
            + f"|T:{self._tool},0.000,{self._tool_target}|L:0, 0, 0, 0.0, 100.0"
        )
        # campi opzionali: P solo in Run/Pause, H solo in Alarm (poi C)
        if self._state in ("Run", "Pause"):
            t += f"|P:{self._lines_played},0,0"
        if self._state == "Alarm":
            t += f"|H:{self._halt_reason}"
        t += "|C:4,0,0,1>"
        return t

    def halt(self, reason: int, msg: str) -> None:
        """Mette lo stato in Alarm e notifica con 0x90 (senza ok)."""
        self._state = "Alarm"
        self._halt_reason = reason
        self._send_info([msg])

    def force_state(self, state: str) -> None:
        """Setter di stato per i test (es. "Run"): non invia nulla."""
        self._state = state

    # -- invio frame --------------------------------------------------------------------

    def _send(self, ftype: int, payload: bytes) -> None:
        """Invia un frame al client (se aperto) e applica sleep(self.delay)."""
        conn = self._client
        if conn is not None:
            try:
                conn.sendall(z1proto.encode_frame(ftype, payload))
            except OSError:
                self._client = None  # client perso: smette di rispondere
        if self._delay > 0.0:
            time.sleep(self._delay)

    def _send_info(self, lines: list) -> None:
        """Invia righe testo come frame 0x90 (una riga per frame, +\\n)."""
        for line in lines:
            self._send(z1proto.FRAME_TYPES["normal_info"],
                       line.encode("ascii") + b"\n")

    # -- proprieta' in sola lettura (per gli assert dei test) -------------------------------

    @property
    def state(self) -> str:
        return self._state

    @property
    def mpos(self) -> list:
        return list(self._mpos)

    @property
    def wpos(self) -> list:
        return list(self._wpos)

    @property
    def feed_override(self) -> float:
        return self._feed_override

    @property
    def spindle_override(self) -> float:
        return self._spindle_override

    @property
    def halt_reason(self):
        return self._halt_reason

    @property
    def lines_played(self) -> int:
        return self._lines_played

    @property
    def commands_seen(self) -> list:
        return list(self._commands_seen)

    @property
    def light(self) -> bool:
        return self._light

    @property
    def vacuum(self) -> bool:
        return self._vacuum

    @property
    def air(self) -> bool:
        return self._air

    @property
    def fan(self) -> bool:
        return self._fan

    @property
    def antistatic(self) -> bool:
        return self._antistatic

    @property
    def port(self):
        return self._port