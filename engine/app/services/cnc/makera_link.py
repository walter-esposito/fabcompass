"""Sessione TCP sul protocollo Makera Z1 (FabCompass fase 1, modulo CNC).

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

from . import makera_models, z1proto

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
        self.model = None          # makera_models.MODELS[...] dopo l'handshake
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
        """Legge la riga "model = ..." (frame 0x90) e salva modello/stato.

        "model" e' un comando di shell: il firmware risponde con la sola
        riga, SENZA "ok" (MakeraZ1Firmware SimpleShell::model_command):
        si legge fino alla riga model, senza aspettare un ack."""
        lines = self.command("model", until=lambda ln: ln.lower().startswith("model"))
        for line in lines:
            try:
                name, model_id, model_rev, state = z1proto.parse_model(line)
            except ValueError:
                continue
            model = makera_models.get(model_id, name)
            if model is None:
                raise ValueError(f"modello Makera non riconosciuto ({name}, id {model_id})")
            self.model = model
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

    # -- frame grezzi (trasferimento file, makera_files) ---------------------

    def send_frame(self, type_u8: int, payload: bytes) -> None:
        self._sock_or_raise().sendall(z1proto.encode_frame(type_u8, payload))

    def read_frames(self, timeout: float, keep_status: bool = False) -> list:
        """Frame arrivati entro timeout, status/diagnostica esclusi
        (keep_status=True: i frame di stato restano, per chi segue un
        programma in esecuzione); [] se
        non arriva nulla (il link resta aperto: il trasferimento file
        decide se richiedere). I byte di un frame a meta' restano nel
        buffer per la lettura successiva (i blocchi file sono da 8 KB).
        Socket chiuso o dati corrotti -> link chiuso ed eccezione."""
        deadline = time.monotonic() + timeout
        buf = getattr(self, "_rx", b"")
        while True:
            frames, buf = z1proto.decode_stream(buf) if buf else ([], b"")
            out = []
            for frame in frames:
                if frame.type == z1proto.FRAME_TYPES["status"] and not keep_status:
                    continue
                if frame.type == z1proto.FRAME_TYPES["diagnostics"]:
                    self.last_diag = frame.payload.decode("utf-8", "replace")
                    continue
                out.append(frame)
            if out:
                self._rx = buf
                return out
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._rx = buf
                return []
            sock = self._sock_or_raise()
            sock.settimeout(remaining)
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                self._rx = buf
                return []
            except OSError:
                self._break_link()
                raise self.LinkTimeout("collegamento con la macchina interrotto")
            if not chunk:
                self._break_link()
                raise self.LinkTimeout("la macchina ha chiuso il collegamento")
            buf += chunk

    # -- comandi ---------------------------------------------------------------

    def command(self, text: str, timeout: Optional[float] = None, ack: bool = True,
                until: Optional[Callable[[str], bool]] = None) -> list:
        """Invia un comando testuale (frame 0xA2) e ritorna le righe info accumulate.

        timeout: budget di attesa (default self.timeout); ack=False: non attende
        l'ack, ritorna subito dopo il primo lotto di frame ricevuto.
        until: per i comandi di shell (senza "ok"): ritorna appena una riga
        info soddisfa il predicato. Un comando di shell senza until e con
        ack=True non attende un "ok" che il firmware non manda: si comporta
        come ack=False.
        """
        if until is None and ack and not z1proto.expects_ok(text):
            ack = False
        if until is not None:
            ack = True  # si legge finche' until non trova la riga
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
                            if until is not None and until(line):
                                return info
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
                    if frame.type == z1proto.FRAME_TYPES["diagnostics"]:
                        self.last_diag = frame.payload.decode("utf-8", "replace")
                    if frame.type == z1proto.FRAME_TYPES["status"]:
                        st = z1proto.parse_status(frame.payload.decode("utf-8", "replace").strip())
                        st["outputs"] = (z1proto.parse_diag(self.last_diag, self._model()["diag"])
                                         if self.last_diag else {})
                        sp = st.get("spindle") or ()
                        if len(sp) > 9 and "antistatic" in self._model()["outputs"]:
                            # S[9] = ionizzatore antistatico (M331.4)
                            st["outputs"]["antistatic"] = sp[9] >= 0.5
                        self.last_status = st
                        return st
        except self.LinkTimeout:
            raise self.LinkTimeout(f"nessuna risposta della macchina entro {self.timeout:.1f} s")

    # -- movimenti manuali e uscite (dal pendant makera-z1-pendant, MIT) ------

    def _model(self) -> dict:
        """Modello collegato (Z1 Pro se manca: comportamento di sempre)."""
        return self.model or makera_models.MODELS[4]

    def _limits(self) -> dict:
        return self._model()["limits"]

    def _require_idle(self, what: str) -> dict:
        st = self.status()
        if st.get("state") != "Idle":
            raise RuntimeError(
                f"{what}: la macchina deve essere ferma (stato {st.get('state')})")
        return st

    def _check_limits(self, target_m: dict) -> None:
        """target_m: asse -> quota MACCHINA; ValueError se fuori corsa."""
        for ax, v in target_m.items():
            lo, hi = self._limits()[ax]
            if v < lo - 1e-6 or v > hi + 1e-6:
                raise ValueError(
                    f"movimento {ax} fuori dalla corsa della macchina "
                    f"(arriverebbe a {v:.3f}, limiti {lo:g}..{hi:g} in coordinate macchina)")

    def jog(self, deltas: dict, feed: float) -> dict:
        """Spostamento relativo (mm) a macchina ferma: G91 G1 ... F, poi
        G90. Il passo viene ACCORCIATO per restare dentro la corsa (come
        il pendant): un jog non manda mai la macchina in allarme."""
        st = self._require_idle("spostamento")
        mpos = st.get("mpos") or []
        words = []
        for i, ax in enumerate("XYZ"):
            d = float(deltas.get(ax, 0.0) or 0.0)
            if d == 0.0:
                continue
            if i < len(mpos):
                lo, hi = self._limits()[ax]
                d = min(max(mpos[i] + d, lo), hi) - mpos[i]
            if abs(d) >= 0.0005:
                words.append(f"{ax}{d:.3f}")
        if not words:
            return st  # gia' al limite: niente da fare
        try:
            self.command(f"G91 G1 {' '.join(words)} F{float(feed):.0f}", timeout=60.0)
        finally:
            self.command("G90")
        return self.status()

    def goto(self, target_w: dict) -> dict:
        """Vai a una posizione LAVORO (G90 G0), rifiutata se fuori corsa."""
        st = self._require_idle("posizionamento")
        mpos, wpos = st.get("mpos") or [], st.get("wpos") or []
        target_m, words = {}, []
        for i, ax in enumerate("XYZ"):
            if ax not in target_w or target_w[ax] is None:
                continue
            v = float(target_w[ax])
            if i < len(mpos) and i < len(wpos):
                target_m[ax] = mpos[i] + (v - wpos[i])
            words.append(f"{ax}{v:.3f}")
        if not words:
            raise ValueError("nessuna quota indicata")
        self._check_limits(target_m)
        # La fresa non deve strisciare sul pezzo: se Z sale si alza PRIMA
        # di spostarsi in XY, se scende si abbassa DOPO.
        z_words = [w for w in words if w[0] == "Z"]
        xy_words = [w for w in words if w[0] != "Z"]
        z_up = "Z" in target_m and len(mpos) > 2 and target_m["Z"] > mpos[2]
        steps = ([z_words, xy_words] if z_up else [xy_words, z_words])
        for part in steps:
            if part:
                self.command(f"G90 G0 {' '.join(part)}", timeout=60.0)
        return self.status()

    def zero(self, values: dict) -> dict:
        """Imposta l'origine pezzo: G10 L20 P0 X<v> (v=0 azzera; un altro
        valore ripristina un'origine precedente = "annulla")."""
        self._require_idle("azzeramento")
        words = [f"{ax}{float(v):.3f}" for ax, v in values.items()
                 if ax in ("X", "Y", "Z") and v is not None]
        if not words:
            raise ValueError("nessun asse da azzerare")
        self.command(f"G10 L20 P0 {' '.join(words)}")
        return self.status()

    def safe_z(self) -> dict:
        """Alza la fresa alla quota sicura: G53 G0 Z-2 sulla Z1, Z-3 sulle
        Carvera (coordinate.clearance_z), subito sotto la home: Z0 andrebbe
        oltre il limite e darebbe allarme."""
        self._require_idle("alzata fresa")
        self.command(f"G53 G0 Z{self._model()['safe_z']:g}", timeout=60.0)
        return self.status()

    # -- lavoro guidato (2026-11-27): cambio utensile e zero Z con la sonda --
    # M6 T<n>: la Z1 va alla posizione di cambio, si ferma nello stato "Tool"
    # e aspetta "Continua" (M490.2); poi misura l'utensile col tastatore (e
    # calibra la sonda se T0). Fonti: openspindle docs/touch-off.md ("M6 T0
    # changes to the probe and calibrates it"), makera-z1-pendant (MIT,
    # stato Tool e |T:| verificati sulla Z1), firmware MakeraZ1Firmware
    # ATCHandler (M490.1/M493.2). Il firmware salta M6 per l'utensile che
    # crede gia' montato: prima lo si "dimentica" (M493.2 T-1), come fa
    # makera_play.

    def tool_change(self, tool: int) -> dict:
        st = self._require_idle("cambio utensile")
        cur = (st.get("tool") or [None])[0]
        if cur is not None and int(cur) == int(tool):
            self.command("M493.2 T-1")
        # la Z1 risponde solo a cambio finito: si manda senza aspettare
        self.send_frame(z1proto.FRAME_TYPES["command"], f"M6 T{int(tool)}".encode("ascii"))
        time.sleep(0.3)
        return self.status()

    def probe_z(self, max_depth: float = 30.0, feed: float = 150.0, retract: float = 5.0) -> dict:
        """Zero Z del pezzo con la sonda montata: scende piano (G38.2) finche'
        tocca, poi l'origine Z = il punto toccato, e risale. Se non tocca
        entro max_depth l'origine NON cambia."""
        from .autolevel import parse_prb

        st = self._require_idle("tastatura")
        tool = (st.get("tool") or [None])[0]
        if tool is None or not (tool == 0 or tool == 9999 or tool >= 999990):
            raise RuntimeError("nel mandrino non c'e' la sonda: montala prima (passo «Monta la sonda»)")
        mpos, wpos = st.get("mpos") or [], st.get("wpos") or []
        if len(mpos) < 3 or len(wpos) < 3:
            raise RuntimeError("la macchina non dice dove si trova: riprova")
        lo, _hi = self._limits()["Z"]
        d = min(float(max_depth), mpos[2] - lo - 0.5)
        if d < 1.0:
            raise ValueError("la sonda e' gia' in fondo alla corsa: alzala prima di tastare")
        try:
            lines = self.command(f"G90 G38.2 Z{wpos[2] - d:.3f} F{float(feed):.0f}", timeout=120.0)
        except RuntimeError as exc:
            if "ALARM" in str(exc).upper():
                raise RuntimeError(
                    f"la sonda non ha toccato niente scendendo di {d:.0f} mm e la macchina e' andata "
                    "in allarme: premi «Sblocca dopo l'allarme», avvicina la sonda al pezzo (5-10 mm "
                    "sopra) e riprova. L'origine non e' cambiata.") from exc
            raise
        prb = None
        for ln in lines:
            prb = parse_prb(ln) or prb
        if prb is None or not prb[3]:
            raise RuntimeError(
                f"la sonda non ha toccato niente scendendo di {d:.0f} mm: avvicinala al pezzo "
                "(5-10 mm sopra) e controlla che il cavo sia collegato. L'origine non e' cambiata.")
        now = self.status()
        # quota attuale rispetto al punto toccato (la sonda puo' essersi
        # fermata un filo dopo il contatto)
        above = float((now.get("mpos") or mpos)[2]) - float(prb[2])
        self.command(f"G10 L20 P0 Z{above:.3f}")
        self.command(f"G91 G0 Z{float(retract):.3f}", timeout=30.0)
        self.command("G90")
        out = self.status()
        out["probe_mz"] = float(prb[2])
        return out

    def set_output(self, name: str, on: bool) -> dict:
        """Accende/spegne un'uscita con i codici del modello collegato
        (makera_models): sulla Z1 luce M821/M822, aspirazione = extendout
        M851/M852, soffio = ventola mandrino M811/M812 (M7/M9 disattivati),
        ionizzatore M331.4/M332.4, ventola macchina M801/M802; sulla Carvera
        aspiratore M801/M802 e aria M7/M9; sulla Carvera Air ventola M801/M802."""
        model = self._model()
        codes = model["outputs"]
        if name not in codes:
            raise ValueError(f"la {model['name']} non ha questa uscita: {name}")
        self.command(codes[name][0] if on else codes[name][1])
        return self.status()

    def feed_hold(self) -> dict:
        """Pausa immediata del movimento (realtime '!'): ferma anche un
        movimento manuale, non solo un file in esecuzione."""
        sock = self._sock_or_raise()
        sock.sendall(z1proto.encode_frame(z1proto.FRAME_TYPES["control"], b"!"))
        time.sleep(_POLL_INTERVAL)
        return self.status()

    def cycle_resume(self) -> dict:
        """Riprende dopo la pausa immediata (realtime '~')."""
        sock = self._sock_or_raise()
        sock.sendall(z1proto.encode_frame(z1proto.FRAME_TYPES["control"], b"~"))
        time.sleep(_POLL_INTERVAL)
        return self.status()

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
        """Override mandrino (M223); il firmware Z1 clampa 50..200
        (SpindleControl.cpp): verifica via status."""
        self.command(f"M223 S{pct:.0f}")
        st = self.status()
        clamped = min(200.0, max(50.0, float(pct)))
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
        # la Z1 Pro aggiorna lo stato con un attimo di ritardo: subito dopo
        # "$X" puo' ancora dire Alarm anche se lo sblocco e' riuscito
        deadline = time.monotonic() + 3.0
        st = self.status()
        while st.get("state") == "Alarm" and time.monotonic() < deadline:
            time.sleep(_POLL_INTERVAL)
            st = self.status()
        if st.get("state") == "Alarm":
            raise RuntimeError(f"alarm non liberato (stato {st.get('state')})")
        return st

    def home(self) -> dict:
        self.command("$H", timeout=80.0)
        return self.status()