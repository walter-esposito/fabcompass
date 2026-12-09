"""Protocollo Makera Z1: framing binario, classificazione righe e parsing
status/model (FabCompass fase 1, modulo CNC).

Implementazione clean-room della codec del firmware Makera (nessun codice
copiato). Reference concettuale: openspindle/openspindle
(src/machine/firmware/makera/codec.ts, licenza MIT).

Formato frame (big-endian):
    86 68 | LEN u16 | TYPE u8 | PAYLOAD | CRC u16 | 55 AA
- LEN = 1 + len(PAYLOAD) + 2 (conta TYPE + PAYLOAD + CRC).
- CRC-16/XMODEM (init 0x0000, polinomio 0x1021, MSB-first, no reflection)
  calcolato sui LEN byte dopo il marker: [LEN hi, LEN lo, TYPE, PAYLOAD...].
- Lunghezza frame totale = LEN + 6.

Solo stdlib (struct, re).
"""

from __future__ import annotations

import re
import struct

MARKER = b"\x86\x68"
FOOTER = b"\x55\xaa"
_MAX_STRAY = 1024

FRAME_TYPES = {
    "control": 0xA1,
    "command": 0xA2,
    "file_start": 0xB0,
    "file_md5": 0xB1,
    "file_view": 0xB2,
    "file_data": 0xB3,
    "file_end": 0xB4,
    "file_cancel": 0xB5,
    "file_retry": 0xB6,
    "status": 0x81,
    "diagnostics": 0x82,
    "load_info": 0x83,
    "load_finish": 0x84,
    "load_error": 0x85,
    "normal_info": 0x90,
}


class FrameError(Exception):
    """Errore di decodifica del flusso Makera."""


class Frame:
    """Frame Makera decodificato (.type int, .payload bytes)."""

    __slots__ = ("type", "payload")

    def __init__(self, type_u8: int, payload: bytes):
        self.type = type_u8
        self.payload = payload

    def __repr__(self) -> str:
        return f"Frame(type=0x{self.type:02X}, payload={self.payload!r})"


def crc16(data: bytes) -> int:
    """CRC-16/XMODEM: init 0x0000, polinomio 0x1021, MSB-first, no reflection.

    Check value: crc16(b"123456789") == 0x31C3.
    """
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode_frame(type_u8: int, payload: bytes) -> bytes:
    """Codifica un frame Makera (big-endian): marker, LEN, TYPE, payload, CRC, footer."""
    length = 1 + len(payload) + 2
    body = struct.pack(">HB", length, type_u8) + bytes(payload)
    return MARKER + body + struct.pack(">H", crc16(body)) + FOOTER


def decode_stream(buf: bytes) -> tuple[list[Frame], bytes]:
    """Scompone progressivamente un flusso byte in frame Makera.

    Cerca il marker 0x8668; byte spurii fino a 1024 vengono scartati, oltre
    1024 -> FrameError. Per ogni frame valida LEN, CRC e footer 0x55AA.
    Ritorna (frame completi, residuo da ri-elaborare col prossimo read).
    """
    frames: list[Frame] = []
    idx = 0
    n = len(buf)
    while idx < n:
        m = buf.find(MARKER, idx)
        if m == -1:
            if n - idx > _MAX_STRAY:
                raise FrameError("nessun frame Makera valido nel flusso")
            break
        if m - idx > _MAX_STRAY:
            raise FrameError("nessun frame Makera valido nel flusso")
        if n - m < 4:
            break
        (flen,) = struct.unpack_from(">H", buf, m + 2)
        if flen < 3 or flen > 8202:  # 3 = frame senza payload (es. B1 vuoto)
            raise FrameError(f"lunghezza frame non valida: {flen}")
        total = flen + 6
        if n - m < total:
            break
        region = buf[m + 2 : m + 2 + flen]
        (crc_stored,) = struct.unpack_from(">H", buf, m + 2 + flen)
        if crc16(region) != crc_stored:
            raise FrameError("CRC frame non valido")
        if buf[m + 2 + flen + 2 : m + 2 + flen + 4] != FOOTER:
            raise FrameError("footer frame non valido (0x55AA atteso)")
        frames.append(Frame(region[2], region[3:]))
        idx = m + total
    return frames, buf[idx:]


_CLASSIFY_RULES = (
    ("rejection", r"^ok\b.*\binvalid\b"),
    ("ack", r"^ok(?:\s|$)"),
    ("halt", r"^(halted\b|!!|.*\baborted by (?:halt|kill)\b)"),
    ("abort", r"^aborted playing\b"),
    ("alarm", r"^alarm[:\s]"),
    ("error", r"^error[:\s]"),
    ("rejection",
     r"^(can not\b|not suspended\b|already suspended\b|unknown command\b"
     r"|unsupported command\b|invalid command\b|currently printing\b"
     r"|can only jump\b|not currently playing\b)"),
    ("job_fault",
     r"^(probe failed to complete\b|finding bed failed\b"
     r"|calibration failed to complete\b|scan failed to complete\b"
     r"|file not found\b|file\.open failed\b"
     r"|.*\b(?:upload|download)\b.*\bfailed\b)"),
    ("done_atc", r"^done atc\b"),
)
_COMPILED = tuple((name, re.compile(pat, re.I)) for name, pat in _CLASSIFY_RULES)


def classify(line: str) -> str:
    """Classifica una riga testo della macchina (re.I, prima regola che matcha vince)."""
    for name, rx in _COMPILED:
        if rx.search(line):
            return name
    return "info"


def parse_status(text: str) -> dict:
    """Parsa lo status (frame 0x81): testo '<state|Key:v1,v2,...>' separato da '|'.

    Campi opzionali P/H/O/T (e MPos/WPos/F/S/C) assenti -> default senza
    errore; eventuali newline interne ai campi vengono rimosse (toleranza).
    """
    t = text.strip()
    if not t.startswith("<") or not t.endswith(">"):
        raise ValueError("status non valido: testo non compreso tra < e >")
    parts = [p.strip() for p in t[1:-1].split("|")]
    if not parts:
        raise ValueError("status non valido: testo non compreso tra < e >")
    fields: dict[str, str] = {}
    for part in parts[1:]:
        if not part or ":" not in part:
            continue
        key, _, vals = part.partition(":")
        fields[key.strip()] = vals.strip()

    def fvals(key: str) -> list[str]:
        return [v.strip() for v in fields.get(key, "").split(",") if v.strip()]

    def ffloats(key: str) -> list[float]:
        return [float(v) for v in fvals(key)]

    result = {
        "state": parts[0],
        "mpos": ffloats("MPos"),
        "wpos": ffloats("WPos"),
        "feed": (0.0, 0.0, 0.0),
        "spindle": (0.0,) * 10,
        "tool": None,
        "progress": None,
        "model": None,
        "absolute": False,
        "halt_reason": None,
        "compensation": None,
    }
    if "F" in fields:
        result["feed"] = tuple((ffloats("F") + [0.0, 0.0, 0.0])[:3])
    if "S" in fields:
        result["spindle"] = tuple((ffloats("S") + [0.0] * 10)[:10])
    if "T" in fields:
        result["tool"] = tuple(ffloats("T"))
    if "P" in fields:
        result["progress"] = tuple((ffloats("P") + [0.0] * 3)[:3])
    if "C" in fields:
        c = fvals("C")
        if c:
            result["model"] = int(float(c[0]))
        if len(c) > 3:
            result["absolute"] = int(float(c[3])) == 1
    if "H" in fields:
        h = fvals("H")
        if h:
            result["halt_reason"] = int(float(h[0]))
    if "O" in fields:
        o = fvals("O")
        if o:
            result["compensation"] = float(o[0])
    return result


# Righe che il firmware conferma con "ok": G-code, M-code, parole d'asse e
# comandi "$" (es. $H, $X). I comandi di shell (model, version, diagnose,
# suspend, resume...) rispondono SOLO con testo, senza "ok" (firmware
# ufficiale MakeraZ1Firmware SimpleShell.cpp; confermato su Z1 Pro reale
# da makera-z1-pendant, MIT). Aspettare un "ok" per loro = timeout.
_EXPECTS_OK = re.compile(r"^\s*(\$|[GMTFSXYZABN]\s*[-+.\d])", re.I)


def expects_ok(line: str) -> bool:
    """True se il firmware risponde "ok" a questa riga (G/M-code, $...)."""
    return bool(_EXPECTS_OK.match(line))


# Limiti di corsa in coordinate MACCHINA (mm): il firmware Z1 (configZ1Pro
# soft_endstop.*_min) arriva a -206/-206/-102; il massimo e' la posizione
# di home (0): oltre -1 la macchina va in allarme "Soft Endstop exceeded"
# (makera-z1-pendant DEVELOPMENT.md, verificato su Z1 Pro). Per questo
# "alza la fresa" e' G53 G0 Z-2 e non Z0.
SOFT_LIMITS = {"X": (-206.0, -1.0), "Y": (-206.0, -1.0), "Z": (-102.0, -1.0)}
SAFE_Z_MACHINE = -2.0


def parse_diag(text: str, diag_map: dict | None = None) -> dict:
    """Uscite dalla risposta "diagnose" (frame 0x82):
    '{S:...|F:stato,valore|G:light,beep,extendin,extendout,pwm|...}'.
    G[0] = luce (M821/M822), G[3] = aspirazione / uscita extendout
    (M851/M852), F[0] = ventola mandrino = soffio d'aria (M811/M812).
    Campi assenti -> chiave assente (stato non noto)."""
    body = text.strip()
    if "{" in body:
        body = body[body.index("{") + 1:]
    if "}" in body:
        body = body[:body.index("}")]
    fields: dict[str, list[str]] = {}
    for part in body.split("|"):
        if ":" in part:
            k, _, v = part.partition(":")
            fields[k.strip()] = [x.strip() for x in v.split(",")]
    # campo -> uscita; default Z1 / Z1 Pro: V = ventola macchina (powerfan
    # M801/M802), F = ventola mandrino (soffio), G[3] = extendout.
    # Carvera: V = aspiratore, R = aria; Carvera Air: V = powerfan
    # (makera_models). Sulla Carvera G[3] e' sempre 0 (firmware), non si usa.
    dm = diag_map if diag_map is not None else {"V": "fan", "F": "air", "G3": "vacuum"}
    out: dict = {}
    g = fields.get("G")
    if g:
        if len(g) > 0 and g[0] != "":
            out["light"] = g[0] == "1"
        if "G3" in dm and len(g) > 3 and g[3] != "":
            out[dm["G3"]] = g[3] == "1"
    for key in ("V", "F", "R"):
        val = fields.get(key)
        if key not in dm or not val or val[0] == "":
            continue
        # acceso con valore 0 = spento (il modo automatico a M5 lo azzera)
        out[dm[key]] = val[0] == "1" and (len(val) < 2 or val[1] not in ("0", ""))
    return out


# Z1: "model = Z1 Pro, 4, 4, 0, Idle"; Carvera: "model = C1, 1, 5, 0"
# (nome, id, FuncSetting, indirizzo sonda: CarveraFirmware SimpleShell)
_MODEL_RE = re.compile(
    r"^model\s*=\s*([^,]+),\s*(\d+),\s*(\d+)(?:,\s*\d+(?:,\s*([A-Za-z]+))?)?$"
)


def parse_model(line: str) -> tuple:
    """Parsa la riga model dell'handshake: (nome, id, revisione, stato|None).

    Esempi: "model = Z1 Pro, 4, 4, 0, Idle" -> ("Z1 Pro", 4, 4, "Idle");
    "model = C1, 1, 5, 0" (Carvera) -> ("C1", 1, 5, None).
    """
    m = _MODEL_RE.match(line.strip())
    if not m:
        raise ValueError(f"model line non valida: {line!r}")
    return m.group(1).strip(), int(m.group(2)), int(m.group(3)), m.group(4)