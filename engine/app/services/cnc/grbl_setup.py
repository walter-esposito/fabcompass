"""Collegare un laser o una CNC Grbl via USB (2026-12-12).

Fino alla 0.6 la porta USB (COM3…) non si poteva scegliere dall'app: l'invio
vero si fermava con «porta USB non configurata». Qui:

- ports(): le porte seriali del PC (pyserial), con la descrizione del driver
  (CH340, CP210x…) per riconoscere la macchina;
- probe(): apre la porta, aspetta il saluto di Grbl («Grbl 1.1h ['$' for
  help]»), legge $I e $$ (impostazioni) e chiude;
- checks(): confronta le impostazioni con il profilo e spiega cosa non va,
  con la correzione proposta: per $32 (modalità laser) si cambia la
  macchina, per area/velocità/potenza massima si corregge il profilo di
  FabCompass (services/machine_tweaks.py), che è più sicuro;
- write_setting(): scrive SOLO $32 e $30, su richiesta dell'utente.

I valori di Grbl 1.1 sono quelli del wiki ufficiale (gnea/grbl, «Grbl v1.1
Configuration»): $22 homing, $30 velocità mandrino max (= potenza laser
max), $32 modalità laser, $110-$112 velocità max mm/min, $130-$132 corsa mm.
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, List, Optional

_SETTING = re.compile(r"^\$(\d+)=([-0-9.]+)")
_BANNER = re.compile(r"Grbl\s*([0-9][0-9A-Za-z.]*)", re.I)
PORT_RE = re.compile(r"^(COM\d{1,3}|/dev/[A-Za-z0-9._/-]+)$")

# chi si può scrivere sulla macchina e con quali valori
WRITABLE = {32: (0, 1), 30: (1, 100000)}

USB_HINTS = ("CH340", "CH341", "CP210", "FTDI", "USB", "Arduino", "STM", "Silicon Labs")


def ports() -> List[Dict[str, Any]]:
    try:
        from serial.tools import list_ports
    except ImportError:  # pragma: no cover
        return []
    out = []
    for p in list_ports.comports():
        desc = f"{p.description or ''} {p.manufacturer or ''}".strip()
        out.append({"device": p.device, "description": desc or p.device,
                    "usb": bool(p.vid) or any(h.lower() in desc.lower() for h in USB_HINTS)})
    out.sort(key=lambda d: (not d["usb"], d["device"]))
    return out


def _open(port: str, baud: int, opener: Optional[Callable] = None):
    if opener is not None:
        return opener()
    import serial
    return serial.serial_for_url(port, baud, timeout=0.1)


def _read_until(ser, done: Callable[[List[str]], bool], timeout: float) -> List[str]:
    lines: List[str] = []
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        chunk = ser.read(256)
        if chunk:
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                s = raw.decode("ascii", "replace").strip()
                if s:
                    lines.append(s)
            if done(lines):
                break
        else:
            time.sleep(0.02)
    return lines


def _ok(lines: List[str]) -> bool:
    return any(ln == "ok" or ln.startswith("error") for ln in lines)


def probe(port: str, baud: int = 115200, opener: Optional[Callable] = None,
          wait_banner: float = 2.5) -> Dict[str, Any]:
    """Legge saluto, $I e $$. Non muove niente e non accende il laser."""
    ser = _open(port, baud, opener)
    try:
        # molte schede si riavviano quando si apre la porta: aspetta il saluto
        first = _read_until(ser, lambda ls: any(_BANNER.search(x) for x in ls), wait_banner)
        ser.write(b"\r\n\r\n")
        first += _read_until(ser, lambda ls: False, 0.3)
        ser.write(b"$I\n")
        info = _read_until(ser, _ok, 2.0)
        ser.write(b"$$\n")
        sets = _read_until(ser, _ok, 3.0)
    finally:
        try:
            ser.close()
        except Exception:  # noqa: BLE001
            pass
    version = None
    for ln in first + info:
        m = _BANNER.search(ln)
        if m:
            version = m.group(1)
            break
        if ln.startswith("[VER:"):
            version = ln[5:].split(":")[0].rstrip("]")
    settings: Dict[str, float] = {}
    for ln in sets:
        m = _SETTING.match(ln)
        if m:
            try:
                settings[m.group(1)] = float(m.group(2))
            except ValueError:
                pass
    build = next((ln for ln in info if ln.startswith("[VER:") or ln.startswith("[OPT:")), None)
    alarm = next((ln for ln in first + info + sets if ln.startswith("ALARM")), None)
    locked = any("$X" in ln or "unlock" in ln.lower() for ln in first + info + sets)
    return {"grbl": bool(version or settings), "version": version, "build": build,
            "settings": settings, "alarm": alarm, "locked": locked,
            "raw": (first + info + sets)[:80]}


def write_setting(port: str, baud: int, key: int, value: float,
                  opener: Optional[Callable] = None) -> Dict[str, Any]:
    if key not in WRITABLE:
        raise ValueError(f"FabCompass non cambia ${key} dalla pagina: fallo dal programma del produttore")
    lo, hi = WRITABLE[key]
    if not lo <= value <= hi or (key == 32 and value not in (0, 1)):
        raise ValueError(f"${key}: valore {value:g} non valido")
    ser = _open(port, baud, opener)
    try:
        _read_until(ser, lambda ls: any(_BANNER.search(x) for x in ls), 2.5)
        ser.write(f"${key}={value:g}\n".encode("ascii"))
        lines = _read_until(ser, _ok, 2.0)
    finally:
        try:
            ser.close()
        except Exception:  # noqa: BLE001
            pass
    if not any(ln == "ok" for ln in lines):
        err = next((ln for ln in lines if ln.startswith("error")), "nessuna risposta")
        raise RuntimeError(f"la macchina non ha accettato ${key}={value:g} ({err})")
    return {"ok": True, "key": key, "value": value}


def _g(settings: Dict[str, float], k: int) -> Optional[float]:
    v = settings.get(str(k))
    return float(v) if v is not None else None


def _fmt(v: float) -> str:
    return f"{v:g}"


def checks(settings: Dict[str, float], machine: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Controlli in ordine di importanza. Ognuno: id, level (ok/warn/info),
    title, text e, se serve, fix = {"kind": "machine", "key", "value"} oppure
    {"kind": "adopt", "patch": {...}}."""
    out: List[Dict[str, Any]] = []
    is_laser = machine.get("process") == "laser"
    bed = machine.get("bed") or {}
    laser = machine.get("laser") or {}

    if is_laser:
        v32 = _g(settings, 32)
        if v32 is None:
            out.append({"id": "laser_mode", "level": "info", "title": "Modalità laser ($32)",
                        "text": "La macchina non dice se la modalità laser è accesa: forse non è Grbl 1.1."})
        elif v32 == 1:
            out.append({"id": "laser_mode", "level": "ok", "title": "Modalità laser accesa ($32=1)",
                        "text": "Il laser si spegne nei movimenti veloci e la potenza segue la velocità."})
        else:
            out.append({"id": "laser_mode", "level": "warn", "title": "Modalità laser spenta ($32=0)",
                        "text": "Così il laser resta acceso anche mentre la testa rallenta negli angoli e fra "
                                "un segno e l'altro: punti bruciati e linee che non dovevano esserci. "
                                "Per un laser va messa a 1.",
                        "fix": {"kind": "machine", "key": 32, "value": 1,
                                "label": "Metti $32=1 sulla macchina"}})

        v30 = _g(settings, 30)
        s_max = float(laser.get("s_max") or 1000)
        if v30 is not None and v30 > 0:
            if abs(v30 - s_max) < 0.5:
                out.append({"id": "s_max", "level": "ok", "title": f"Potenza massima giusta ($30={_fmt(v30)})",
                            "text": f"FabCompass e la macchina chiamano piena potenza lo stesso valore, S{_fmt(v30)}."})
            else:
                why = (f"tutti i valori sopra S{_fmt(v30)} diventano piena potenza: le incisioni vengono troppo scure"
                       if v30 < s_max else
                       f"il 100% di FabCompass arriva solo al {100 * s_max / v30:.0f}% della potenza vera: "
                       "incisioni chiare e tagli che non passano")
                out.append({"id": "s_max", "level": "warn",
                            "title": f"Potenza massima diversa: macchina S{_fmt(v30)}, FabCompass S{_fmt(s_max)}",
                            "text": f"Così {why}. Conviene far usare a FabCompass il valore della macchina "
                                    "(la macchina non si tocca).",
                            "fix": {"kind": "adopt", "patch": {"laser": {"s_max": v30}},
                                    "label": f"Usa S{_fmt(v30)} in FabCompass"}})

    vx, vy = _g(settings, 130), _g(settings, 131)
    if vx and vy:
        bx, by = float(bed.get("x") or 0), float(bed.get("y") or 0)
        if abs(vx - bx) <= 1 and abs(vy - by) <= 1:
            out.append({"id": "area", "level": "ok", "title": f"Area di lavoro giusta ({_fmt(vx)} x {_fmt(vy)} mm)",
                        "text": "Le misure del profilo sono quelle della macchina."})
        else:
            out.append({"id": "area", "level": "info",
                        "title": f"Area diversa: macchina {_fmt(vx)} x {_fmt(vy)} mm, profilo {_fmt(bx)} x {_fmt(by)} mm",
                        "text": "La macchina dice quanto si possono muovere gli assi ($130 e $131). "
                                "Se le hai misurate e sono giuste, fai usare queste misure a FabCompass: "
                                "così ti avvisa quando un lavoro non ci sta.",
                        "fix": {"kind": "adopt", "patch": {"bed": {"x": vx, "y": vy}},
                                "label": f"Usa {_fmt(vx)} x {_fmt(vy)} mm"}})

    fx, fy = _g(settings, 110), _g(settings, 111)
    if is_laser and fx and fy:
        fmax = min(fx, fy)
        cur = float(laser.get("max_speed") or 0)
        if cur and abs(fmax - cur) / cur <= 0.05:
            out.append({"id": "speed", "level": "ok", "title": f"Velocità massima giusta ({_fmt(fmax)} mm/min)",
                        "text": "FabCompass non chiederà velocità che la macchina non sa fare."})
        else:
            out.append({"id": "speed", "level": "info",
                        "title": f"Velocità massima: macchina {_fmt(fmax)} mm/min, profilo {_fmt(cur)} mm/min",
                        "text": "Sopra la velocità massima ($110 e $111) la macchina rallenta da sola e "
                                "l'incisione viene più scura del previsto.",
                        "fix": {"kind": "adopt", "patch": {"laser": {"max_speed": fmax}},
                                "label": f"Usa {_fmt(fmax)} mm/min"}})

    v22 = _g(settings, 22)
    if v22 is not None:
        if v22 >= 1:
            out.append({"id": "homing", "level": "info", "title": "Ha i finecorsa ($22=1)",
                        "text": "All'accensione fai l'homing (il tasto con la casetta, o $H): la testa va "
                                "nell'angolo e la macchina sa dove si trova."})
        else:
            out.append({"id": "homing", "level": "info", "title": "Niente homing ($22=0)",
                        "text": "Lo zero è dove lasci la testa: prima di ogni lavoro portala sull'angolo "
                                "del pezzo, poi fai la prova del riquadro."})
    return out
