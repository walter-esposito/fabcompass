"""Sessione con un laser galvo JCZ (2026-12-06): un collegamento per
macchina, aperto finche' serve.

Due modi di aprirlo:
- "luce": solo luce rossa e specchi (JczBoard allow_fire=False). E' il
  modo di serie e l'unico usato sul ComMarker B4 dell'utente;
- "lavoro": anche il laser, solo per un lavoro cristallo partito dopo i
  controlli di job_checks() (laser UV o verde, conferme di sicurezza).

sim=True apre la scheda simulata: tutto il percorso si prova senza macchina.
"""

from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional, Tuple

from .. import wavelengths as W
from ..crystal import CrystalJob, focus_mm
from . import jcz as J
from .sim import SimBoard

_LOCK = threading.RLock()
_SESSIONS: Dict[str, "Session"] = {}

# conferme che l'utente deve spuntare prima di un lavoro laser vero
CHECKS = (
    "occhiali",        # occhiali per la lunghezza d'onda del laser (OD 4+)
    "coperchio",       # carter chiuso / nessuno nel raggio
    "fuoco",           # fuoco sulla faccia superiore del blocco
    "centrato",        # blocco centrato con la luce rossa
    "presente",        # resto vicino alla macchina, mano su Stop
)


def galvo_conf(machine: dict) -> dict:
    g = dict(machine.get("galvo") or {})
    g.setdefault("lens_mm", 110.0)
    return g


def is_galvo(machine: dict) -> bool:
    """Galvo con scheda JCZ: FabCompass lo comanda direttamente via USB."""
    return (machine.get("gcode_dialect") or "") == "jcz_galvo"


def is_any_galvo(machine: dict) -> bool:
    """Qualsiasi laser a specchi (anche con schede che FabCompass non
    comanda, come la BSL dei Monport): niente G-code."""
    return (machine.get("gcode_dialect") or "").endswith("_galvo")


def _source(machine: dict) -> str:
    fam = W.family(machine)
    return {"infrarosso": "fiber", "uv": "uv", "verde": "uv", "co2": "co2"}.get(fam, "fiber")


class Session:
    def __init__(self, machine: dict, sim: bool, fire: bool, lens_mm: Optional[float] = None):
        self.machine_id = machine.get("id") or "galvo"
        self.sim = sim
        self.fire = fire
        self.link = SimBoard(source=_source(machine)) if sim else _usb()
        g = galvo_conf(machine)
        self.lens_mm = float(lens_mm or g["lens_mm"])
        self.board = J.JczBoard(self.link, J.Lens(self.lens_mm), _source(machine), allow_fire=fire)
        self.info = self.board.init()
        self.tracing: Optional[threading.Thread] = None
        self.stop_evt = threading.Event()
        self.job: dict = {"phase": "idle"}

    def close(self) -> None:
        self.stop_evt.set()
        try:
            self.board.stop()
        finally:
            if hasattr(self.link, "close"):
                self.link.close()


def _usb():
    from . import usb_link

    return usb_link.UsbLink()


def open_session(machine: dict, sim: bool = False, fire: bool = False,
                 lens_mm: Optional[float] = None) -> Session:
    if not is_galvo(machine):
        raise ValueError("questa macchina non è un laser galvo con scheda JCZ")
    mid = machine.get("id") or "galvo"
    with _LOCK:
        old = _SESSIONS.pop(mid, None)
        if old is not None:
            old.close()
        s = Session(machine, sim, fire, lens_mm)
        _SESSIONS[mid] = s
        return s


def get(mid: str) -> Optional[Session]:
    return _SESSIONS.get(mid)


def close(mid: str) -> None:
    with _LOCK:
        s = _SESSIONS.pop(mid, None)
        if s is not None:
            s.close()


def state(machine: dict) -> dict:
    from . import usb_link

    s = get(machine.get("id") or "")
    out = {"connected": s is not None, "sim": bool(s and s.sim), "fire": bool(s and s.fire),
           "info": s.info if s else None, "tracing": bool(s and s.tracing and s.tracing.is_alive()),
           "job": s.job if s else {"phase": "idle"}, "lens_mm": s.lens_mm if s else None}
    if not (s and s.sim):
        out["driver"] = usb_link.driver_state()
    if s and s.sim:
        out["sim_state"] = {"light": s.link.light_on, "jumps": len(s.link.jumps), "fired": len(s.link.fired),
                            "marked": len(s.link.marked)}
    return out


def rect(x0: float, y0: float, x1: float, y1: float) -> List[Tuple[float, float]]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def frame(mid: str, path: List[Tuple[float, float]], seconds: float = 20.0) -> None:
    """La luce rossa ripassa il contorno per `seconds` (o fino a Stop)."""
    s = get(mid)
    if s is None:
        raise RuntimeError("collega prima il laser")
    if s.tracing and s.tracing.is_alive():
        s.stop_evt.set()
        s.tracing.join(2)
    s.stop_evt = threading.Event()
    for x, y in path:                     # fuori campo: errore subito, non nel thread
        s.board.lens.units(x, y)

    def run(evt=s.stop_evt):
        end = time.monotonic() + max(1.0, float(seconds))
        try:
            while not evt.is_set() and time.monotonic() < end:
                with _LOCK:
                    s.board.trace(path, speed_mm_s=2000.0, repeat=20)
                    s.board.wait(J.BUSY, timeout=10.0)
                if s.sim:
                    evt.wait(0.2)
        finally:
            with _LOCK:
                s.board.light(False)

    s.tracing = threading.Thread(target=run, daemon=True)
    s.tracing.start()


def stop(mid: str) -> None:
    s = get(mid)
    if s is None:
        return
    s.stop_evt.set()
    with _LOCK:
        s.board.stop()
    if s.job.get("phase") in ("running", "layer"):
        s.job.update(phase="stopped")


# --------------------------------------------------------- lavoro cristallo


def job_checks(machine: dict, job: CrystalJob, confirmations: List[str]) -> List[str]:
    """Motivi per cui il lavoro NON puo' partire (lista vuota = si puo')."""
    why = []
    fam = W.family(machine)
    if fam not in ("uv", "verde"):
        name = W.FAMILIES[fam][0]
        why.append(f"{name}: dentro il cristallo servono un laser verde (532 nm) o UV (355 nm). "
                   "La luce di questo laser attraversa il vetro o lo crepa in superficie.")
    miss = [c for c in CHECKS if c not in (confirmations or [])]
    if miss:
        why.append("mancano le conferme di sicurezza: " + ", ".join(miss))
    g = galvo_conf(machine)
    half = float(g["lens_mm"]) / 2
    if job.count and (abs(job.points[:, :2]).max() > half):
        why.append("l'immagine esce dal campo della lente")
    if len(job.layers()) > 1 and not (g.get("z_axis") or {}).get("steps_per_mm"):
        why.append("più strati di profondità richiedono l'asse Z motorizzato collegato alla scheda "
                   "(nel profilo: galvo.z_axis.steps_per_mm). Senza, scegli la foto piatta con un "
                   "solo strato e metti a fuoco a mano.")
    return why


def run_job(machine: dict, job: CrystalJob, dwell_us: int, power: float, freq_khz: float) -> None:
    """Incide strato per strato, dal piu' profondo. Va chiamata su una
    sessione aperta in modo "lavoro" (fire=True)."""
    mid = machine.get("id") or "galvo"
    s = get(mid)
    if s is None or not s.fire:
        raise RuntimeError("collegamento non aperto per il lavoro")
    zax = (galvo_conf(machine).get("z_axis") or {})
    spm = float(zax.get("steps_per_mm") or 0)
    sign = -1 if zax.get("invert") else 1
    layers = job.layers()
    s.job = {"phase": "running", "layer": 0, "layers": len(layers), "points": job.count, "done": 0,
             "started": time.time()}
    s.stop_evt = threading.Event()

    def run(evt=s.stop_evt):
        try:
            base = s.board.axis_pos() if spm else 0
            for i, (depth, xy) in enumerate(layers):
                if evt.is_set():
                    return
                if spm:
                    # il fuoco scende di depth/n sotto la faccia superiore
                    s.board.move_axis(base + sign * int(round(-focus_mm(depth) * spm)))
                for k in range(0, len(xy), 20000):
                    if evt.is_set():
                        return
                    with _LOCK:
                        s.board.mark_points([tuple(p) for p in xy[k:k + 20000]], dwell_us, power, freq_khz)
                        s.board.wait(J.BUSY, timeout=600.0)
                    s.job["done"] += min(20000, len(xy) - k)
                s.job["layer"] = i + 1
            if spm:
                s.board.move_axis(base)
            s.job["phase"] = "done"
        except Exception as exc:
            s.job.update(phase="error", error=str(exc))
            with _LOCK:
                s.board.stop()
        finally:
            s.job["ended"] = time.time()
            # finito il lavoro il collegamento torna "solo luce rossa"
            s.board.allow_fire = False
            s.fire = False

    threading.Thread(target=run, daemon=True).start()


# --------------------------------------------------------- colori sul metallo (2026-12-11)

# la prova della lente: la luce rossa disegna un quadrato di questo lato
LENS_SQUARE = 50.0
LENS_TOL = 1.0
COLOR_CHECKS = (
    "occhiali",        # occhiali per 1064 nm (OD 5+), anche per chi guarda
    "coperchio",       # schermo/carter montato, nessuno nel raggio
    "fuoco",           # fuoco fatto (doppia luce rossa o distanziale)
    "lente",           # lente verificata col quadrato di luce rossa
    "centrato",        # piastrina centrata col contorno di luce rossa
    "presente",        # resto vicino alla macchina, mano su Stop
)


def lens_check(lens_mm: float, measured: float, side: float = LENS_SQUARE) -> dict:
    """Il quadrato di luce rossa doveva essere `side` mm: misurato diverso
    vuol dire che nel profilo c'e' una lente diversa da quella montata."""
    if not 5 <= measured <= 400:
        raise ValueError("misura del quadrato fra 5 e 400 mm")
    diff = measured - side
    ok = abs(diff) <= LENS_TOL
    guess = lens_mm * measured / side
    return {"ok": ok, "diff": round(diff, 2), "lens_mm": lens_mm,
            "suggest": None if ok else round(guess, 0)}


def color_checks(machine: dict, layers: list, confirmations: List[str], lens_ok: bool,
                 lens_mm: float, photo: bool = False) -> List[str]:
    why = []
    src = (machine.get("laser") or {}).get("source")
    if photo:
        if W.family(machine) != "infrarosso":
            why.append("La foto con l'invio diretto si fa con i laser galvo a fibra (MOPA o fibra normale).")
    elif W.family(machine) != "infrarosso" or src != "mopa":
        why.append("I colori sul metallo con l'invio diretto si fanno solo con un laser a fibra MOPA.")
    if not lens_ok:
        why.append("Prima verifica la lente: la luce rossa disegna un quadrato di 50 mm e tu lo misuri.")
    miss = [c for c in COLOR_CHECKS if c not in (confirmations or [])]
    if miss:
        why.append("mancano le conferme di sicurezza: " + ", ".join(miss))
    half = lens_mm / 2 - 1
    for name, _p, segs in layers:
        if any(max(abs(v) for v in sg) > half for sg in segs):
            why.append(f"«{name}» esce dal campo della lente ({lens_mm:g} mm)")
            break
    if not layers:
        why.append("non c'è niente da incidere")
    return why


def run_hatch_job(machine: dict, layers: list) -> None:
    """Un colore alla volta: righe con i suoi parametri (passate comprese).
    Va chiamata su una sessione aperta in modo "lavoro" (fire=True); alla
    fine il collegamento torna solo luce rossa."""
    mid = machine.get("id") or "galvo"
    s = get(mid)
    if s is None or not s.fire:
        raise RuntimeError("collegamento non aperto per il lavoro")
    total = sum(len(segs) * int(p.get("passes", 1)) for _n, p, segs in layers)
    s.job = {"phase": "running", "kind": "colori", "layer": 0, "layers": len(layers), "points": total,
             "done": 0, "current": layers[0][0] if layers else "", "started": time.time()}
    s.stop_evt = threading.Event()

    def run(evt=s.stop_evt):
        try:
            for i, (name, p, segs) in enumerate(layers):
                s.job["current"] = name
                for _ in range(int(p.get("passes", 1))):
                    for k in range(0, len(segs), 4000):
                        if evt.is_set():
                            return
                        chunk = segs[k:k + 4000]
                        with _LOCK:
                            s.board.mark_hatch(chunk, float(p["power"]), float(p["speed"]),
                                               float(p["freq"]), float(p.get("pulse") or 0) or None)
                            s.board.wait(J.BUSY, timeout=900.0)
                        s.job["done"] += len(chunk)
                s.job["layer"] = i + 1
            s.job["phase"] = "done"
        except Exception as exc:
            s.job.update(phase="error", error=str(exc))
            with _LOCK:
                s.board.stop()
        finally:
            s.job["ended"] = time.time()
            s.board.allow_fire = False
            s.fire = False

    threading.Thread(target=run, daemon=True).start()
