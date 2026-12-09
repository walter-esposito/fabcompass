"""Memoria della Makera Z1 (2026-11-22): elenco, invio e eliminazione dei
programmi nella scheda SD della macchina. Nessun movimento.

Elenco: comando "ls -s <cartella>" -> righe "nome dimensione AAAAMMGGhhmmss"
in frame 0x83 (load_info), chiuse da 0x84 (load_finish); errori in 0x85.
Gli spazi nei nomi viaggiano come byte 0x01 (verificato sulla Z1 Pro).

Invio (B0..B6), come Makera Studio: "upload <percorso>" + MD5, la macchina
chiede le dimensioni (B2) e poi i blocchi da 8 KB uno per uno (B3 con il
numero del blocco), fine con B4 "ok". Poi RILETTURA COMPLETA: "download
<percorso>", si richiede ogni blocco e lo si confronta byte per byte con
l'originale; una macchina "di serie" puo' annunciare un MD5 finto, quindi
la rilettura e' sempre obbligatoria. Un dato non si rimanda mai: al primo
dubbio il trasferimento si annulla e il file resta da non usare.

Si lavora SOLO dentro /sd/gcodes (mai config.txt o altri file di sistema).

Protocollo dal concetto di openspindle/openspindle
(src/machine/firmware/makera/transfer.ts, licenza MIT); elenco e comandi
verificati sulla Z1 Pro. Codice scritto da FabCompass.
"""

from __future__ import annotations

import hashlib
import re
import struct
from datetime import datetime
from typing import Callable, List, Optional

from . import z1proto

ROOT = "/sd/gcodes"
BLOCK = 8192
MAX_BYTES = 64 * 1024 * 1024
UPLOAD_EXTS = (".nc", ".gcode", ".cnc", ".ngc", ".tap", ".txt")
STEP_TIMEOUT = 10.0      # risposta a ogni passo dell'invio
READBACK_ASK = 3.0       # rilettura: richiesta ripetuta dopo 3 s (max 2 volte)

F = z1proto.FRAME_TYPES


class FilesError(Exception):
    pass


class PathError(FilesError, ValueError):
    """Percorso/nome non ammesso (-> 422)."""


# -- percorsi -----------------------------------------------------------------

_BAD = re.compile(r"[\x00-\x1f\\]")


def safe_path(rel: str) -> str:
    """Percorso assoluto dentro /sd/gcodes; rifiuta '..', nascosti e controlli."""
    rel = (rel or "").strip().strip("/")
    if rel.startswith("sd/gcodes"):
        rel = rel[len("sd/gcodes"):].strip("/")
    parts = [p for p in rel.split("/") if p]
    for p in parts:
        if p in (".", "..") or p.startswith(".") or _BAD.search(p):
            raise PathError(f"percorso non valido: {rel}")
    return "/".join([ROOT] + parts)


def upload_name(name: str) -> str:
    """Nome sicuro per la SD: niente spazi o caratteri strani, estensione .nc
    se manca una da G-code."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or "lavoro"
    if not base.lower().endswith(UPLOAD_EXTS):
        base += ".nc"
    if len(base) > 60:
        stem, dot, ext = base.rpartition(".")
        base = stem[: 59 - len(ext)] + "." + ext
    return base


def _wire(path: str) -> str:
    return path.replace(" ", "\x01")


# -- elenco -------------------------------------------------------------------

def parse_listing(text: str) -> List[dict]:
    out = []
    for raw in text.replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^(.*?)\s+(\d+)\s+(\d{14})$", line)
        if not m:
            continue
        name, size, stamp = m.group(1).replace("\x01", " "), int(m.group(2)), m.group(3)
        is_dir = name.endswith("/")
        name = name.rstrip("/")
        if name.startswith("."):
            continue  # .md5, .lz: cartelle interne di Makera
        try:
            modified = datetime.strptime(stamp, "%Y%m%d%H%M%S").isoformat()
            if modified.startswith("1980"):
                modified = None
        except ValueError:
            modified = None
        out.append({"name": name, "dir": is_dir, "size": 0 if is_dir else size, "modified": modified})
    out.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return out


def list_dir(link, rel: str = "") -> dict:
    path = safe_path(rel)
    link.send_frame(F["command"], f"ls -s {_wire(path)}".encode("utf-8"))
    text = ""
    while True:
        frames = link.read_frames(STEP_TIMEOUT)
        if not frames:
            raise FilesError("la macchina non ha risposto all'elenco dei file")
        for fr in frames:
            if fr.type == F["load_info"]:
                text += fr.payload.decode("utf-8", "replace")
            elif fr.type == F["load_finish"]:
                return {"path": path, "entries": parse_listing(text)}
            elif fr.type == F["load_error"]:
                msg = fr.payload.decode("utf-8", "replace").strip()
                raise FilesError(f"la macchina non apre la cartella: {msg or path}")


# -- invio con rilettura ------------------------------------------------------

def _u32(n: int) -> bytes:
    return struct.pack(">I", n)


def _is_end(fr) -> bool:
    return fr.type == F["file_end"] and fr.payload in (b"", b"ok\r\n")


def _check_abort(fr) -> None:
    if fr.type == F["file_cancel"]:
        raise FilesError("la macchina ha annullato il trasferimento")
    if fr.type == F["file_retry"]:
        raise FilesError("la macchina ha chiesto di ripetere: trasferimento annullato per sicurezza")
    if fr.type == F["load_error"]:
        raise FilesError("errore della macchina: " + fr.payload.decode("utf-8", "replace").strip())


def _advertised_md5(payload: bytes) -> Optional[str]:
    text = payload.decode("ascii", "replace").strip().lower()
    if re.fullmatch(r"[0-9a-f]{32}", text) and text != "0" * 32:
        return text
    return None


def upload(link, name: str, data: bytes,
           progress: Optional[Callable[[str, int, int], None]] = None) -> dict:
    """Manda `data` in /sd/gcodes/<name> e lo rilegge tutto. Ritorna
    {path, size, md5}. Qualsiasi dubbio -> FilesError (e annullo)."""
    if not data:
        raise FilesError("il file è vuoto")
    if len(data) > MAX_BYTES:
        raise FilesError("file troppo grande (max 64 MB)")
    path = safe_path(upload_name(name))
    md5 = hashlib.md5(data).hexdigest()
    blocks = (len(data) + BLOCK - 1) // BLOCK
    report = progress or (lambda *_: None)
    try:
        _upload(link, path, data, md5, blocks, report)
        _readback(link, path, data, md5, report)
    except FilesError:
        _cancel(link)
        raise
    except Exception as exc:
        _cancel(link)
        raise FilesError(f"trasferimento interrotto: {exc}") from exc
    report("done", len(data), len(data))
    return {"path": path, "size": len(data), "md5": md5}


def _cancel(link) -> None:
    try:
        link.send_frame(F["file_cancel"], b"")
    except Exception:
        pass


def _next(link, what: str) -> list:
    frames = link.read_frames(STEP_TIMEOUT)
    if not frames:
        raise FilesError(f"la macchina non risponde ({what})")
    for fr in frames:
        _check_abort(fr)
    return frames


def _upload(link, path, data, md5, blocks, report) -> None:
    link.send_frame(F["file_start"], f"upload {_wire(path)}\n".encode("utf-8"))
    link.send_frame(F["file_md5"], md5.encode("ascii"))
    challenged = False
    sent = 0
    report("upload", 0, len(data))
    while True:
        for fr in _next(link, "invio"):
            if fr.type == F["file_md5"] and not fr.payload and not challenged:
                challenged = True
                link.send_frame(F["file_md5"], md5.encode("ascii"))
            elif fr.type == F["file_view"] and len(fr.payload) <= 6 and sent == 0:
                link.send_frame(F["file_view"], _u32(blocks) + struct.pack(">H", BLOCK))
            elif fr.type == F["file_data"] and len(fr.payload) == 4:
                seq = struct.unpack(">I", fr.payload)[0]
                if seq != sent + 1 or seq > blocks:
                    raise FilesError("la macchina ha chiesto un blocco fuori ordine")
                chunk = data[(seq - 1) * BLOCK: seq * BLOCK]
                link.send_frame(F["file_data"], fr.payload + chunk)
                sent = seq
                report("upload", min(sent * BLOCK, len(data)), len(data))
            elif _is_end(fr) and sent == blocks:
                return
            elif fr.type == F["normal_info"]:
                continue
            else:
                raise FilesError(f"risposta inattesa durante l'invio (0x{fr.type:02X})")


def _readback(link, path, data, md5, report) -> None:
    link.send_frame(F["file_start"], f"download {_wire(path)}\n".encode("utf-8"))
    stage = "md5"
    pending: Optional[tuple] = None
    asked = 0
    total_blocks = 0
    seq = 0
    verified = 0

    def ask(type_u8: int, payload: bytes) -> None:
        nonlocal pending, asked
        pending = (type_u8, payload)
        asked = 0
        link.send_frame(type_u8, payload)

    report("verify", 0, len(data))
    while True:
        frames = link.read_frames(READBACK_ASK if pending else STEP_TIMEOUT)
        if not frames:
            if pending and asked < 2:
                asked += 1
                link.send_frame(*pending)
                continue
            raise FilesError("la macchina non risponde (verifica del file)")
        for fr in frames:
            _check_abort(fr)
            if fr.type == F["normal_info"]:
                continue
            if stage == "md5" and fr.type == F["file_md5"]:
                adv = _advertised_md5(fr.payload)
                if adv is not None and adv != md5:
                    raise FilesError("il file sulla macchina non corrisponde (MD5 diverso)")
                stage = "view"
                ask(F["file_view"], b"")
            elif stage == "view" and fr.type == F["file_view"] and len(fr.payload) in (4, 6):
                total_blocks = struct.unpack(">I", fr.payload[:4])[0]
                if total_blocks < 1 or total_blocks > len(data):
                    raise FilesError("dimensione del file sulla macchina non valida")
                stage = "data"
                seq = 1
                ask(F["file_data"], _u32(seq))
            elif stage == "data" and fr.type == F["file_data"] and len(fr.payload) > 4:
                got = struct.unpack(">I", fr.payload[:4])[0]
                if got < seq:
                    continue  # risposta doppia a una richiesta ripetuta
                content = fr.payload[4:]
                if got != seq or content != data[verified: verified + len(content)]:
                    raise FilesError("il file riletto dalla macchina è diverso da quello inviato")
                verified += len(content)
                report("verify", verified, len(data))
                if seq < total_blocks:
                    seq += 1
                    ask(F["file_data"], _u32(seq))
                    continue
                if verified != len(data):
                    raise FilesError("il file sulla macchina è incompleto")
                stage = "end"
                pending = None
                link.send_frame(F["file_end"], b"")
            elif stage == "end" and _is_end(fr):
                return
            elif stage in ("view", "end") and fr.type in (F["file_view"], F["file_data"]):
                continue  # doppione di una richiesta ripetuta
            else:
                raise FilesError(f"risposta inattesa durante la verifica (0x{fr.type:02X})")


# -- eliminazione -------------------------------------------------------------

def delete(link, rel: str) -> dict:
    path = safe_path(rel)
    if path == ROOT:
        raise PathError("non si può eliminare la cartella dei programmi")
    link.send_frame(F["command"], f"rm {_wire(path)}".encode("utf-8"))
    msgs = []
    for _ in range(3):
        frames = link.read_frames(2.0)
        if not frames:
            break
        for fr in frames:
            text = fr.payload.decode("utf-8", "replace").strip()
            if text:
                msgs.append(text)
            if fr.type == F["load_error"] or re.search(r"could not|fail|not found|error", text, re.I):
                raise FilesError(f"la macchina non ha eliminato il file: {text}")
    return {"path": path, "deleted": True, "messages": msgs}
