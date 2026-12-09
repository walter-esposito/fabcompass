"""Avvio di un programma dalla memoria della Makera Z1 (2026-11-23).

Come fa Makera Studio, e come documenta OpenSpindle (docs/device-jobs.md,
firmware/makera/completion.ts, licenza MIT): un solo `play <percorso>`
SENZA -v (con -v sulla Z1 Pro non parte). Il controllore chiede il file
all'ESP32 tramite un CRC-16 del nome e risponde `File size <byte>`: la
dimensione deve essere quella del file scelto (un altro file con lo stesso
CRC potrebbe rispondere al suo posto), altrimenti la macchina si ferma
subito. Il programma e' partito solo quando lo stato riporta P
(riga, percentuale, secondi).

Fine lavoro: la percentuale arrotondata arriva a 100 mentre gli ultimi
blocchi girano ancora, quindi il lavoro e' finito solo quando P sparisce
DOPO averla vista a 100, con la macchina ferma (Idle) e il mandrino fermo.
P che sparisce prima -> "non verificato"; allarme -> "fermato" se l'ha
chiesto l'utente, altrimenti "errore".

Nessun nuovo tentativo: un comando di movimento non si ripete mai.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Callable, Optional

from . import z1proto

F = z1proto.FRAME_TYPES

START_LIMIT = 30.0     # s senza P dopo il play -> non verificato
STEP_TIMEOUT = 10.0    # s per ogni risposta in partenza
FINISH_LIMIT = 180.0   # s di pulizia piano / fermata dopo la fine
LOST_LIMIT = 30.0      # s senza collegamento -> perso
POLL = 0.5             # s fra due letture dello stato
MAX_FAULTS = 20

TERMINAL = ("completed", "stopped", "failed", "unverified", "lost")

_HOMED_RX = re.compile(r"^((?:[XYZABC]:[01]\s*){3,6})(?:\s*ok)?\s*$", re.I)
_SIZE_RX = re.compile(r"^File size (-?\d+)$", re.I)
_DROP_RX = re.compile(r"^alarm:\s*push queue error at line (\d+)$", re.I)

_PLAYS: dict = {}
_STOP_REQ: dict = {}


class PlayError(RuntimeError):
    """La macchina non ha avviato il programma (nessun movimento iniziato,
    salvo dove il messaggio dice che e' stata fermata)."""


# -- analisi del programma (solo per i file mandati da FabCompass) ------------

def analyze(data: bytes) -> dict:
    """Cambio utensile e mandrino nel programma, nell'ordine in cui arrivano."""
    first_tool = first_spindle = None
    lines = 0
    for i, raw in enumerate(data.decode("ascii", "replace").splitlines()):
        lines += 1
        code = re.sub(r"\(.*?\)|;.*$", "", raw).upper()
        if first_tool is None and re.search(r"(^|[^0-9.])M0*6(?![0-9.])", code):
            first_tool = i
        if first_spindle is None and re.search(r"(^|[^0-9.])M0*[34](?![0-9.])", code):
            first_spindle = i
    return {
        "lines": lines,
        "size": len(data),
        "uses_spindle": first_spindle is not None,
        # il firmware salta M6 per l'utensile che crede gia' montato: niente
        # fermata e niente misura. Se il programma cambia utensile prima di
        # accendere il mandrino, si "dimentica" l'utensile (M493.2 T-1).
        "tool_before_spindle": first_tool is not None and (first_spindle is None or first_tool < first_spindle),
        "spindle_before_tool": first_spindle is not None and (first_tool is None or first_spindle < first_tool),
    }


# -- stato condiviso ----------------------------------------------------------

def state(mid: str) -> dict:
    cur = _PLAYS.get(mid)
    return dict(cur) if cur else {"phase": "none"}


def active(mid: str) -> bool:
    cur = _PLAYS.get(mid)
    return bool(cur) and cur.get("phase") not in TERMINAL


def note_stop(mid: str) -> None:
    """STOP chiesto dall'utente: l'allarme che segue e' "fermato", non errore."""
    if active(mid):
        _STOP_REQ[mid] = time.time()


# -- partenza (nella richiesta: gli errori si vedono subito) -----------------

class Lines:
    """Righe di testo della macchina: la Z1 le manda anche a pezzi (G28.6
    arriva come "X:1 ", "Y:1 ", ..., "\r\n" in frame separati, visto sulla
    Z1 Pro), quindi si ricompongono fino all'a capo."""

    def __init__(self):
        self.buf = ""

    def feed(self, frame) -> list:
        self.buf += frame.payload.decode("utf-8", "replace")
        *done, self.buf = self.buf.split("\n")
        return [l.strip() for l in done if l.strip()]


def _homed(link) -> bool:
    link.send_frame(F["command"], b"G28.6")
    deadline = time.monotonic() + STEP_TIMEOUT
    asm = Lines()
    while time.monotonic() < deadline:
        for fr in link.read_frames(max(0.05, deadline - time.monotonic())):
            if fr.type != F["normal_info"]:
                continue
            for line in asm.feed(fr):
                m = _HOMED_RX.match(line)
                if m:
                    homed = all(v == "1" for v in re.findall(r"[XYZABC]:([01])", m.group(1)))
                    if not re.search(r"ok\s*$", line, re.I):
                        link.read_frames(0.4)  # l'"ok" che segue, per non confonderlo dopo
                    return homed
                if z1proto.classify(line) in ("error", "alarm", "rejection"):
                    raise PlayError(f"la macchina non dice se ha fatto l'homing: {line}")
    raise PlayError("la macchina non ha risposto alla domanda sull'homing")


def preflight(link, known: Optional[dict]) -> dict:
    st = link.status()
    s = (st.get("state") or "")
    if s == "Alarm":
        raise PlayError("la macchina è in allarme: sbloccala prima (Sblocca) e controlla cosa è successo")
    if s != "Idle":
        raise PlayError(f"la macchina deve essere ferma prima di avviare un programma (ora: {s})")
    if st.get("progress") is not None:
        raise PlayError("la macchina sta già eseguendo un programma")
    if (st.get("spindle") or (0.0,))[0] > 0:
        raise PlayError("il mandrino gira: fermalo prima di avviare un programma")
    if not _homed(link):
        raise PlayError("la macchina non ha fatto l'homing: premi «Home» (la macchina si muove) e poi riprova")
    tool = (st.get("tool") or (None,))[0]
    if known and known.get("spindle_before_tool") and not (tool is not None and 1 <= tool <= 999):
        raise PlayError(
            "il programma accende il mandrino ma la Z1 non ha un utensile attivo: andrebbe in allarme. "
            "Monta la fresa e fai il cambio utensile (con la misura), poi riprova")
    if known and known.get("tool_before_spindle") and tool is not None and tool != -1:
        # come OpenSpindle: cosi' il primo M6 del programma si ferma per l'utensile e lo misura
        link.command("M493.2 T-1")
        after = link.status()
        if (after.get("tool") or (None,))[0] != -1:
            raise PlayError("la macchina non ha confermato l'azzeramento dell'utensile (M493.2)")
        st = after
    return st


def _halt(link) -> None:
    try:
        link.send_frame(F["control"], b"\x18")
    except Exception:
        pass


def play(link, path: str, expected_size: int) -> None:
    """`play` e attesa di `File size`: dimensione diversa -> macchina ferma."""
    link.send_frame(F["command"], f"play {path.replace(' ', chr(1))}".encode("utf-8"))
    deadline = time.monotonic() + STEP_TIMEOUT
    asm = Lines()
    while time.monotonic() < deadline:
        for fr in link.read_frames(max(0.05, deadline - time.monotonic())):
            if fr.type != F["normal_info"]:
                continue
            for line in asm.feed(fr):
                m = _SIZE_RX.match(line)
                if m:
                    size = int(m.group(1))
                    if size != expected_size:
                        _halt(link)
                        raise PlayError(
                            f"la macchina ha aperto un file di {size} byte invece di {expected_size}: "
                            "l'ho fermata subito. Rinomina il file e riprova")
                    return
                kind = z1proto.classify(line)
                if kind in ("rejection", "error", "alarm", "halt", "abort", "job_fault"):
                    raise PlayError(f"la macchina non ha avviato il programma: {line}")
    raise PlayError("la macchina non ha aperto il file (nessuna risposta): nessun movimento è partito")


# -- inseguimento del lavoro (in un thread) ----------------------------------

class Tracker:
    """Fasi: starting, running, paused, tool, finishing + finali TERMINAL."""

    def __init__(self, st: dict, mid: str, now: Callable[[], float] = time.monotonic):
        self.st = st
        self.mid = mid
        self.now = now
        self.t0 = now()
        self.stream_seen = False
        self.done_seen = False
        self.abort_evidence: Optional[str] = None
        self.finish_since: Optional[float] = None

    def _finish(self, phase: str, error: Optional[str] = None) -> None:
        self.st.update(phase=phase, error=error, wait_tool=None, ended=time.time())

    def line(self, text: str) -> Optional[str]:
        """Riga dalla macchina; ritorna "halt" se bisogna fermarla."""
        if self.st["phase"] in TERMINAL:
            return None
        kind = z1proto.classify(text)
        if kind in ("halt", "abort"):
            self.abort_evidence = self.abort_evidence or text
        elif kind in ("error", "alarm", "job_fault"):
            if len(self.st["faults"]) < MAX_FAULTS:
                self.st["faults"].append(text)
            if _DROP_RX.match(text):
                # una riga saltata: quello che segue partirebbe dal punto sbagliato
                self.abort_evidence = text
                return "halt"
        return None

    def status(self, s: dict) -> None:
        if self.st["phase"] in TERMINAL:
            return
        state = s.get("state") or ""
        self.st["state"] = state
        if state in ("Alarm", "Sleep"):
            self._aborted(state, s.get("halt_reason"))
            return
        p = s.get("progress")
        if p is not None:
            self.stream_seen = True
            line, pct, elapsed = (list(p) + [0, 0, 0])[:3]
            self.st.update(line=int(line), percent=float(pct), elapsed=float(elapsed))
            if pct >= 100:
                self.done_seen = True
            if state == "Tool":
                req = (s.get("tool") or (None, None, None))
                want = req[2] if len(req) > 2 and req[2] is not None and req[2] >= 0 else None
                self.st.update(phase="tool", wait_tool=int(want) if want is not None else None)
            elif state in ("Pause", "Hold"):
                self.st.update(phase="paused", wait_tool=None)
            elif state == "Wait":
                pass  # si sta fermando per la pausa
            else:
                self.st.update(phase="finishing" if self.done_seen else "running", wait_tool=None)
            return
        if not self.stream_seen:
            if self.now() - self.t0 > START_LIMIT:
                self._finish("unverified", "la macchina non ha mai detto di aver iniziato il programma: controllala prima di riprovare")
            return
        # P sparito dopo l'inizio
        if self.abort_evidence:
            self._aborted(state, None)
            return
        if not self.done_seen:
            self._finish("unverified", "l'avanzamento è sparito senza che la macchina dicesse di aver finito: controllala")
            return
        rpm = (s.get("spindle") or (0.0,))[0]
        if state != "Idle" or rpm > 0:
            # pulizia del piano o ultimi movimenti
            self.finish_since = self.finish_since or self.now()
            self.st["phase"] = "finishing"
            if self.now() - self.finish_since > FINISH_LIMIT:
                self.st["overdue"] = True
            return
        if self.st["faults"]:
            self._finish("failed", f"la macchina ha segnalato un errore durante il programma: {self.st['faults'][0]}")
        else:
            self._finish("completed")
        self.st["percent"] = 100.0

    def _aborted(self, state: str, halt_reason) -> None:
        req = _STOP_REQ.get(self.mid)
        if req is not None and req >= self.st["started"]:
            self._finish("stopped")
            return
        if self.st["phase"] == "paused" and not self.st["faults"]:
            # un arresto mentre era in pausa ("Suspend aborted by halt", visto
            # sulla Z1 Pro col pulsante della macchina): gesto dell'utente
            self._finish("stopped")
            return
        detail = (self.st["faults"][0] if self.st["faults"] else None) or self.abort_evidence \
            or (f"la macchina è andata in {state}" + (f" (motivo {halt_reason})" if halt_reason is not None else ""))
        self._finish("failed", f"programma interrotto dalla macchina: {detail}")

    def lost(self) -> None:
        if self.st["phase"] not in TERMINAL:
            self._finish("lost", "collegamento perso: il programma potrebbe essere ancora in corso, guarda la macchina")


def _poll(link, asm: Lines) -> tuple:
    """Una lettura dello stato e le righe (complete) arrivate nel frattempo."""
    link.send_frame(F["control"], b"?")
    deadline = time.monotonic() + STEP_TIMEOUT
    lines: list = []
    while time.monotonic() < deadline:
        frames = link.read_frames(max(0.05, deadline - time.monotonic()), keep_status=True)
        if not frames:
            break
        status = None
        for fr in frames:
            if fr.type == F["normal_info"]:
                lines.extend(asm.feed(fr))
            elif fr.type == F["status"]:
                status = z1proto.parse_status(fr.payload.decode("utf-8", "replace").strip())
        if status is not None:
            return status, lines
    raise TimeoutError("nessuno stato dalla macchina")


def follow(link, connect: Callable, tracker: Tracker, poll: float = POLL,
           sleep: Callable[[float], None] = time.sleep) -> None:
    """Legge lo stato finche' il lavoro non finisce; riconnette se cade."""
    lost_since = None
    asm = Lines()
    try:
        while tracker.st["phase"] not in TERMINAL:
            try:
                if link is None:
                    link = connect()
                    asm = Lines()
                status, lines = _poll(link, asm)
                lost_since = None
            except Exception:
                if link is not None:
                    try:
                        link.close()
                    except Exception:
                        pass
                link = None
                lost_since = lost_since or tracker.now()
                if tracker.now() - lost_since > LOST_LIMIT:
                    tracker.lost()
                    return
                sleep(1.0)
                continue
            for text in lines:
                if tracker.line(text) == "halt":
                    _halt(link)
            tracker.status(status)
            if tracker.st["phase"] not in TERMINAL:
                sleep(poll)
    finally:
        if link is not None:
            try:
                link.close()
            except Exception:
                pass


def start(link, connect: Callable, mid: str, path: str, expected_size: int,
          known: Optional[dict]) -> dict:
    """Controlli, play e inseguimento in sottofondo. `link` aperto; la
    funzione lo prende in carico (lo chiude il thread o l'errore)."""
    if active(mid):
        link.close()
        raise PlayError("c'è già un programma in corso su questa macchina")
    try:
        preflight(link, known)
        play(link, path, expected_size)
    except Exception:
        link.close()
        raise
    st = {"phase": "starting", "path": path, "name": path.rsplit("/", 1)[-1], "size": expected_size,
          "line": 0, "percent": 0.0, "elapsed": 0.0, "state": "Idle", "wait_tool": None,
          "faults": [], "error": None, "overdue": False, "started": time.time(), "ended": None,
          "checked": bool(known)}
    _PLAYS[mid] = st
    _STOP_REQ.pop(mid, None)
    tracker = Tracker(st, mid)
    threading.Thread(target=follow, args=(link, connect, tracker),
                     name=f"z1-play-{mid}", daemon=True).start()
    return dict(st)


def confirm_tool(link) -> dict:
    """Utensile montato durante una fermata per il cambio (M490.2)."""
    st = link.status()
    if st.get("state") != "Tool":
        raise PlayError("la macchina non sta aspettando un utensile")
    if (st.get("spindle") or (0.0,))[0] > 0:
        raise PlayError("il mandrino deve essere fermo")
    link.command("M490.2", ack=False)
    t0 = time.monotonic()
    while time.monotonic() - t0 < STEP_TIMEOUT:
        time.sleep(0.5)
        st = link.status()
        if st.get("state") in ("Idle", "Run", "Home"):
            return st
    raise PlayError(f"la macchina non ha confermato il cambio utensile (stato {st.get('state')})")
