"""I/O macchina CNC (Makera Z1 Pro + Grbl).

`send_gcode(..., dry_run=True)` e' il default sicuro: conta le righe e non
tocca l'hardware.

Fase 1 (2026-11-09) completata per le macchine Makera (dialetto
`smoothieware`): invio e comandi via protocollo framed TCP (magic
8668/55AA + CRC-16/XMODEM, reference OpenSpindle, licenza MIT), porta 2222.
Fuori scope dichiarati: file upload/read-back ESP32 (fase 1b) e stato live
via WebSocket (fase 2). I dialetti Grbl usano il percorso seriale attuale
(pyserial).
"""

from __future__ import annotations

import time
from typing import List

MAKERA_DEFAULT_PORT = 2222


def send_gcode(machine, gcode: str, dry_run: bool = True) -> dict:
    """Invio G-code alla macchina (dry_run=True: nessun I/O, conta righe)."""
    lines = [l for l in gcode.splitlines() if l.strip() and not l.strip().startswith(";")]
    mid = machine.id if hasattr(machine, "id") else (machine or {}).get("id")
    if dry_run:
        return {
            "dry_run": True,
            "machine": mid,
            "gcode_lines": len(lines),
            "message": "Dry-run: nessun comando inviato alla macchina.",
            "hint": "Per l'invio reale: configura la porta USB nel profilo macchina e usa dry_run=false.",
        }
    dialect = _dialect(machine)
    if dialect == "smoothieware":
        return _send_makera(machine, lines, mid)
    # Grbl via USB: invio in background con avanzamento, pausa e stop
    # (grbl_stream.py); la richiesta torna subito.
    conn = machine.connection if hasattr(machine, "connection") else (machine or {}).get("connection", {})
    port = conn.get("port")
    if not port:
        raise RuntimeError("porta USB non configurata nel profilo macchina (connection.port)")
    from . import grbl_stream
    grbl_stream.start(str(mid), str(port), int(conn.get("baud", 115200)), chr(10).join(lines))
    return {"dry_run": False, "machine": mid, "streaming": True, "gcode_lines": len(lines),
            "message": "Invio partito: segui l'avanzamento e usa pausa/stop qui sotto."}


def _dialect(machine) -> str:
    if hasattr(machine, "gcode_dialect"):
        return machine.gcode_dialect or ""
    return (machine or {}).get("gcode_dialect") or ""


def _send_real(machine, lines: List[str], mid) -> dict:
    conn = machine.connection if hasattr(machine, "connection") else (machine or {}).get("connection", {})
    port = conn.get("port")
    if not port:
        raise RuntimeError("porta USB non configurata nel profilo macchina (connection.port)")
    import serial  # pyserial

    baud = int(conn.get("baud", 115200))
    sent = 0
    with serial.Serial(port, baud, timeout=1) as s:
        s.reset_input_buffer()
        for line in lines:
            s.write((line + "\n").encode())
            _read_ack(s)
            sent += 1
    return {"dry_run": False, "machine": mid, "sent_lines": sent}


def _read_ack(s) -> None:
    """Best-effort lettura dell'ack Grbl (ok / ok:N / ALARM)."""
    deadline = time.time() + 1.0
    while time.time() < deadline:
        if s.in_waiting:
            raw = s.readline().decode(errors="ignore").strip()
            if raw.startswith("ALARM"):
                raise RuntimeError(f"ALARM macchina: {raw}")
            if raw.startswith("ok") or raw.startswith("error:"):
                if raw.startswith("error:"):
                    raise RuntimeError(f"errore Grbl: {raw}")
                return
    # timeout: si prosegue (best-effort)
    return None


def _send_makera(machine, lines: List[str], mid) -> dict:
    """Invio reale a macchina Makera (framed TCP, reference OpenSpindle MIT)."""
    link = _link_for(machine)
    try:
        _check_active_tool(link.status(), lines)
        link.send_lines(lines)
        st = link.status()
        return {
            "dry_run": False,
            "machine": mid,
            "sent_lines": len(lines),
            "protocol": "makera-z1",
            "state": st.get("state"),
            "message": "Invio completato: %d righe ackkate." % len(lines),
        }
    finally:
        link.close()


def _check_active_tool(status: dict, lines: List[str]) -> None:
    """Il firmware Z1 rifiuta M3 senza un utensile attivo (T1..999):
    "ERROR: No tool or probe tool!" e allarme (SpindleControl.cpp; z1-macros
    firmware-reference, MIT). Meglio fermarsi PRIMA di inviare, spiegando
    cosa fare, che a meta' lavoro."""
    import re

    if not any(re.match(r"^\s*M0*3(\D|$)", ln, re.I) for ln in lines):
        return
    tool = status.get("tool")
    if tool and len(tool) > 0 and 1 <= tool[0] <= 999:
        return
    raise RuntimeError(
        "la Z1 non ha un utensile attivo e non accenderebbe il mandrino "
        "(andrebbe in allarme \"No tool\"). Monta la fresa e fai il cambio "
        "utensile dalla macchina o da Makera Studio (utensile 1, con la "
        "misura della lunghezza), poi riprova l'invio.")


def _link_for(machine):
    """Nuova connessione a una macchina Makera (dialetto smoothieware)."""
    from . import makera_link

    host, port = _link_target(machine)
    link = makera_link.MakeraLink(host, port)
    try:
        _check_model(machine, link)
    except Exception:
        link.close()
        raise
    return link


def _check_model(machine, link) -> None:
    """Il profilo scelto deve essere quello della macchina collegata: una
    Carvera ha corsa, uscite e soffio diversi dalla Z1 e un programma fatto
    per l'una non va mandato all'altra."""
    from . import makera_models

    m = machine.model_dump() if hasattr(machine, "model_dump") else (machine or {})
    want = makera_models.by_key(m.get("makera_model"))
    got = getattr(link, "model", None)
    if want is None or got is None or makera_models.same_family(want, got):
        return
    raise RuntimeError(
        f"all'indirizzo salvato risponde una {got['name']}, ma il profilo scelto è "
        f"«{m.get('name') or want['name']}»: scegli il profilo {got['name']} (o correggi "
        "l'indirizzo IP) e riprova.")


def _link_target(machine):
    conn = machine.connection if hasattr(machine, "connection") else (machine or {}).get("connection", {})
    host = conn.get("host")
    if not host:
        raise RuntimeError("host non configurato nel profilo macchina (connection.host)")
    port = int(conn.get("port") or MAKERA_DEFAULT_PORT)
    return host, port


def _open_makera(machine):
    """Verifica dialetto Makera e apre la connessione (comandi pubblici)."""
    if _dialect(machine) != "smoothieware":
        raise RuntimeError("funzione riservata alle macchine Makera (dialetto smoothieware)")
    return _link_for(machine)


def machine_status(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.status()
    finally:
        link.close()


def machine_feed_override(machine, pct) -> dict:
    link = _open_makera(machine)
    try:
        return link.feed_override(pct)
    finally:
        link.close()


def machine_spindle_override(machine, pct) -> dict:
    link = _open_makera(machine)
    try:
        return link.spindle_override(pct)
    finally:
        link.close()


def machine_pause(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.pause()
    finally:
        link.close()


def machine_resume(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.resume()
    finally:
        link.close()


def machine_stop(machine) -> dict:
    from . import makera_play

    mid = machine.id if hasattr(machine, "id") else (machine or {}).get("id")
    if mid:
        makera_play.note_stop(str(mid))
    link = _open_makera(machine)
    try:
        return link.stop()
    finally:
        link.close()


def machine_clear_alarm(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.clear_alarm()
    finally:
        link.close()


def machine_home(machine) -> dict:
    link = _open_makera(machine)
    try:
        return link.home()
    finally:
        link.close()


def _with_link(machine, fn):
    link = _open_makera(machine)
    try:
        return fn(link)
    finally:
        link.close()


# --- Memoria della Z1 (2026-11-22): elenco, invio in sottofondo, elimina --
# Nessun movimento. Invio ed eliminazione rifiutati mentre la macchina
# lavora (il lettore dei file usa la stessa scheda SD).

_BUSY_STATES = ("run", "hold", "pause", "home", "jog", "tool")
_TRANSFERS: dict = {}


def _require_not_working(link) -> None:
    st = link.status()
    if (st.get("state") or "").lower() in _BUSY_STATES:
        raise RuntimeError("la macchina sta lavorando: aspetta che finisca prima di cambiare i file")


def _require_no_transfer(mid: str) -> None:
    """Durante un invio la Z1 tiene il file aperto: un "rm" o un "ls" in
    mezzo le fanno annullare il trasferimento (visto sulla Z1 Pro). Lo
    stesso mentre esegue un programma: l'ESP32 le sta passando il file."""
    from . import makera_play

    cur = _TRANSFERS.get(mid)
    if cur and cur.get("phase") in ("start", "upload", "verify"):
        raise RuntimeError("c'è un invio in corso verso questa macchina: aspetta che finisca")
    if mid and makera_play.active(mid):
        raise RuntimeError("c'è un programma in corso sulla macchina: aspetta che finisca")


def machine_files_list(machine, rel: str = "", mid: str = "") -> dict:
    from . import makera_files

    _require_no_transfer(mid)
    return _with_link(machine, lambda link: makera_files.list_dir(link, rel))


def machine_files_delete(machine, rel: str, mid: str = "") -> dict:
    from . import makera_files

    _require_no_transfer(mid)

    def go(link):
        _require_not_working(link)
        return makera_files.delete(link, rel)

    return _with_link(machine, go)


def transfer_state(mid: str) -> dict:
    return dict(_TRANSFERS.get(mid) or {"phase": "none"})


def start_upload(machine, mid: str, name: str, data: bytes) -> dict:
    """Invio in sottofondo (1 MB ~ 30 s con la rilettura): stato in
    transfer_state(mid). Un solo invio per macchina alla volta."""
    import threading

    from . import makera_files

    _require_no_transfer(mid)
    path = makera_files.safe_path(makera_files.upload_name(name))
    state = {"phase": "start", "path": path, "done": 0, "total": len(data),
             "error": None, "result": None, "started": time.time()}
    _TRANSFERS[mid] = state
    # controlli prima di partire, nella richiesta: errori subito visibili
    try:
        link = _open_makera(machine)
    except Exception:
        _TRANSFERS.pop(mid, None)
        raise
    try:
        _require_not_working(link)
    except Exception:
        link.close()
        _TRANSFERS.pop(mid, None)
        raise

    def progress(phase, done, total):
        state.update(phase=phase, done=done, total=total)

    def work():
        from . import makera_play

        try:
            state["result"] = makera_files.upload(link, name, data, progress)
            _KNOWN[(mid, state["result"]["path"])] = makera_play.analyze(data)
            state["phase"] = "done"
        except Exception as exc:
            state.update(phase="error", error=str(exc))
        finally:
            link.close()

    threading.Thread(target=work, name=f"z1-upload-{mid}", daemon=True).start()
    return dict(state)


# --- Avvio dalla memoria (2026-11-23, services/cnc/makera_play) -----------
# La macchina SI MUOVE: l'interfaccia chiede prima le conferme di sicurezza.

_KNOWN: dict = {}  # (mid, percorso) -> analisi dei file mandati da FabCompass


def start_play(machine, mid: str, rel: str) -> dict:
    from . import makera_files, makera_play

    _require_no_transfer(mid)
    path = makera_files.safe_path(rel)
    parent_rel = rel.strip("/").rpartition("/")[0]
    name = path.rsplit("/", 1)[-1]
    link = _open_makera(machine)
    try:
        listing = makera_files.list_dir(link, parent_rel)
    except Exception:
        link.close()
        raise
    entry = next((e for e in listing["entries"] if not e["dir"] and e["name"] == name), None)
    if entry is None:
        link.close()
        raise makera_files.PathError(f"il file {name} non è nella memoria della macchina")
    known = _KNOWN.get((mid, path))
    if known and known.get("size") != entry["size"]:
        known = None  # sostituito da fuori: non sappiamo cosa contiene
    return makera_play.start(link, lambda: _open_makera(machine), mid, path, int(entry["size"]), known)


def play_state(mid: str) -> dict:
    from . import makera_play

    return makera_play.state(mid)


def machine_confirm_tool(machine) -> dict:
    from . import makera_play

    return _with_link(machine, makera_play.confirm_tool)


def machine_jog(machine, deltas: dict, feed: float) -> dict:
    return _with_link(machine, lambda l: l.jog(deltas, feed))


def machine_goto(machine, target: dict) -> dict:
    return _with_link(machine, lambda l: l.goto(target))


def machine_zero(machine, values: dict) -> dict:
    return _with_link(machine, lambda l: l.zero(values))


def machine_safe_z(machine) -> dict:
    return _with_link(machine, lambda l: l.safe_z())


def machine_tool_change(machine, tool: int) -> dict:
    return _with_link(machine, lambda l: l.tool_change(tool))


def machine_probe_z(machine, max_depth: float, feed: float) -> dict:
    return _with_link(machine, lambda l: l.probe_z(max_depth, feed))


def machine_set_output(machine, name: str, on: bool) -> dict:
    return _with_link(machine, lambda l: l.set_output(name, on))


def _is_air_on(line: str) -> bool:
    w = line.strip().upper().split()
    return bool(w) and w[0] in ("M7", "M331.1")


def without_air(data: bytes) -> bytes:
    """G-code senza il soffio d'aria: via le righe che lo accendono
    ("M331.1 S.." soffio automatico col mandrino, o il vecchio "M7");
    lo spegnimento finale resta, spegne e basta."""
    lines = data.decode("utf-8", "replace").splitlines(keepends=True)
    return "".join(ln for ln in lines if not _is_air_on(ln)).encode("utf-8")


def with_antistatic(data: bytes) -> bytes:
    """G-code con lo ionizzatore antistatico acceso per tutto il lavoro:
    "M331.4" in testa e "M332.4" prima della fine programma (M30/M2),
    o in coda se manca."""
    text = data.decode("utf-8", "replace")
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += nl
    end = next((i for i in range(len(lines) - 1, -1, -1)
                if lines[i].strip().upper().split()[:1] in (["M30"], ["M2"])), len(lines))
    lines.insert(end, "M332.4" + nl)
    lines.insert(0, "M331.4" + nl)
    return "".join(lines).encode("utf-8")


def machine_feed_hold(machine) -> dict:
    return _with_link(machine, lambda l: l.feed_hold())


def machine_cycle_resume(machine) -> dict:
    return _with_link(machine, lambda l: l.cycle_resume())


# --- Mappa del piano (autolevel.py) ----------------------------------------


def run_autolevel(machine, xs, ys, safe_z: float, depth: float, feed: float) -> dict:
    """Sonda la griglia sulla macchina vera (Makera via TCP, Grbl via USB)."""
    from . import autolevel

    if _dialect(machine) == "smoothieware":
        def body(link):
            return autolevel.run_probe(lambda ln: link.command(ln, timeout=40.0), xs, ys, safe_z, depth, feed)
        return _with_link(machine, body)
    conn = machine.connection if hasattr(machine, "connection") else (machine or {}).get("connection", {})
    port = conn.get("port")
    if not port:
        raise RuntimeError("la CNC non risulta collegata: collegala con il cavo USB e imposta "
                           "la porta nella pagina Profili, sezione Connessioni")
    import serial  # pyserial

    with serial.Serial(port, int(conn.get("baud", 115200)), timeout=1) as s:
        s.reset_input_buffer()

        def send(line: str):
            s.write((line + chr(10)).encode())
            got = []
            deadline = time.time() + 40.0
            while time.time() < deadline:
                raw = s.readline().decode(errors="ignore").strip()
                if not raw:
                    continue
                if raw.startswith("ALARM"):
                    raise RuntimeError(f"ALARM macchina: {raw}")
                if raw.startswith("error:"):
                    raise RuntimeError(f"errore Grbl: {raw}")
                got.append(raw)
                if raw.startswith("ok"):
                    return got
            raise RuntimeError("la macchina non risponde (40 s)")
        return autolevel.run_probe(send, xs, ys, safe_z, depth, feed)


# --- Ricerca in rete (dal pendant makera-z1-pendant, MIT) ------------------
# L'ESP32 della Z1 annuncia circa una volta al secondo, in broadcast UDP
# sulla porta 3333, la riga "nome,ip,porta,busy,stato" (verificato su Z1
# Pro: "Makera_Z1P_xxxxxx,<ip>,2222,0,Idle"). Basta ascoltare: nessun
# pacchetto viene inviato.
DISCOVERY_PORT = 3333


def parse_announce(text: str, sender_ip: str = "") -> dict | None:
    """Riga di annuncio -> {name, host, port, busy, state} (None se non valida)."""
    p = [x.strip() for x in text.strip().strip("<>\x00").split(",")]
    if len(p) < 2 or not p[0]:
        return None
    host = p[1] or sender_ip
    if not host:
        return None
    try:
        port = int(p[2]) if len(p) > 2 and p[2] else MAKERA_DEFAULT_PORT
    except ValueError:
        port = MAKERA_DEFAULT_PORT
    return {"name": p[0], "host": host, "port": port,
            "busy": len(p) > 3 and p[3] == "1",
            "state": p[4] if len(p) > 4 and p[4] else None}


def discover(seconds: float = 3.0, port: int = DISCOVERY_PORT) -> List[dict]:
    """Ascolta gli annunci per `seconds` e ritorna le macchine trovate."""
    import socket

    found: dict = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.bind(("0.0.0.0", port))
        end = time.monotonic() + seconds
        while True:
            left = end - time.monotonic()
            if left <= 0:
                break
            s.settimeout(min(0.25, left))
            try:
                data, addr = s.recvfrom(512)
            except socket.timeout:
                continue
            item = parse_announce(data.decode("utf-8", "replace"), addr[0])
            if item:
                found[f"{item['host']}:{item['port']}"] = item
    finally:
        s.close()
    return list(found.values())
