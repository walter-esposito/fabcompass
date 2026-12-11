"""Laser xTool D1 / D1 Pro in rete (2026-12-11, richiesta dell'utente:
«integrare anche i laser xTool», passi 1 e 2: profili e invio in rete).

xTool non pubblica il protocollo. Quello usato qui e' ricostruito da due
progetti indipendenti che dicono le stesse cose:
- xTool-Connect (1RandomDev, GPL-3.0): XTOOL_PROTOCOL.md, device-controller.js
  e il profilo LightBurn xTool-D1-Pro.lbdev;
- raydriver PR #29 (barebaric): sessione xTool per D1 / D1 Pro.
Il codice qui e' scritto da zero dalle loro note. MAI provato su una xTool
vera (l'utente non ne ha una).

HTTP sulla porta 8080 (nessuna password):
  GET  /ping                     {"result":"ok"}
  GET  /getmachinetype           {"result":"ok","type":"xTool D1Pro"}
  POST /upload?filetype=1        multipart, campo "file" -> /tmp.gcode
       (filetype=0 -> /frame.gcode: il riquadro)
  GET  /read?file=/tmp.gcode     avvia il file
  GET  /cnc/data?action=pause|resume|stop
  POST /cmd                      righe di G-code (stop: M108, M112 N0, M9 S0 N0)
  GET  /progress                 {"progress":12.5,"working":..,"line":..}
  GET  /system?action=get_working_sta  {"working":"0"} 0 fermo, 1 lavoro, 2 dal tasto

Il G-code e' quello Grbl con S da 0 a 1000; in testa le righe del profilo
LightBurn (M17 S1, M207 S1, M106 S0, M205 X.. Y.., M101, G92 X0 Y0) e in
fondo M18. G92 X0 Y0 vuol dire: il lavoro parte DA DOVE E' LA TESTA. Le
xTool hanno l'origine in alto a sinistra e la Y che cresce verso di te
(MirrorY nel profilo LightBurn): il lavoro si ribalta in Y e l'angolo in
alto a sinistra del disegno cade sotto la croce rossa.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

PORT = 8080
_XY = re.compile(r"([XY])(-?\d+(?:\.\d+)?)")


def is_xtool(machine: dict) -> bool:
    return (machine.get("gcode_dialect") or "") == "xtool_grbl"


def _conf(machine: dict) -> dict:
    return dict(machine.get("xtool") or {})


def header(machine: dict, cross: bool = False) -> List[str]:
    bed = machine.get("bed") or {}
    w, h = int(round(float(bed.get("x") or 430))), int(round(float(bed.get("y") or 400)))
    return ["M17 S1", "M207 S1", f"M106 S{1 if cross else 0}", f"M205 X{w} Y{h}", "M101", "G92 X0 Y0"]


def _fmt(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _top(lines: List[str]) -> float:
    ys = [float(m.group(2)) for ln in lines if ln[:2] in ("G0", "G1")
          for m in _XY.finditer(ln) if m.group(1) == "Y"]
    return max(ys) if ys else 0.0


def adapt(gcode: str, machine: dict) -> str:
    """G-code Grbl di FabCompass -> G-code per la xTool: righe di testa e
    di coda del profilo, Y ribaltata (angolo in alto a sinistra = 0,0 sotto
    la croce rossa), via M2 e il ritorno a X0 Y0 finale (resta dov'e')."""
    src = [ln.strip() for ln in gcode.splitlines()]
    body = [ln for ln in src if ln and not ln.startswith(";") and ln not in ("M2", "M30", "G0 X0 Y0")]
    top = _top(body)
    out = ["; FabCompass -> xTool (Y ribaltata: l'angolo in alto a sinistra va sotto la croce rossa)"]
    out += header(machine)
    for ln in body:
        if ln[:2] in ("G0", "G1"):
            ln = _XY.sub(lambda m: m.group(0) if m.group(1) == "X" else "Y" + _fmt(top - float(m.group(2))), ln)
        out.append(ln)
    out += ["M5", "G0 X0 Y0", "M18"]
    return "\n".join(out) + "\n"


def bounds(adapted: str) -> Tuple[float, float, float, float]:
    xs, ys = [], []
    for ln in adapted.splitlines():
        if ln[:2] in ("G0", "G1"):
            for m in _XY.finditer(ln):
                (xs if m.group(1) == "X" else ys).append(float(m.group(2)))
    if not xs or not ys:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


def frame(adapted: str, machine: dict, feed: float = 3000.0) -> str:
    """Riquadro con la sola croce rossa (laser spento): la testa gira
    attorno al lavoro partendo da dov'e'."""
    x0, y0, x1, y1 = bounds(adapted)
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0), (0.0, 0.0)]
    out = header(machine, cross=True) + ["G90"]
    out += [f"G0 X{_fmt(x)} Y{_fmt(y)} F{_fmt(feed)}" for x, y in pts]
    out += ["M106 S0", "M18"]
    return "\n".join(out) + "\n"


# ------------------------------------------------------------ HTTP

Opener = Callable[[str, str, Optional[bytes], Dict[str, str]], bytes]


def _urllib(method: str, url: str, data: Optional[bytes], headers: Dict[str, str]) -> bytes:
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=8) as r:   # noqa: S310 (solo rete di casa)
        return r.read()


class XTool:
    """Client HTTP minimo. opener sostituibile (test: SimXTool)."""

    def __init__(self, host: str, opener: Optional[Opener] = None):
        host = (host or "").strip()
        if not host:
            raise ValueError("indirizzo della xTool mancante: scrivilo nella pagina Laser")
        self.base = f"http://{host}:{PORT}"
        self.opener = opener or _urllib

    def _get(self, path: str, **q: Any) -> dict:
        url = self.base + path + ("?" + urllib.parse.urlencode(q) if q else "")
        raw = self.opener("GET", url, None, {})
        try:
            return json.loads(raw.decode("utf-8", "replace") or "{}")
        except ValueError:
            return {"raw": raw.decode("utf-8", "replace")}

    def ping(self) -> bool:
        return self._get("/ping").get("result") == "ok"

    def machine_type(self) -> str:
        return str(self._get("/getmachinetype").get("type") or "")

    def working(self) -> int:
        try:
            return int(self._get("/system", action="get_working_sta").get("working") or 0)
        except (TypeError, ValueError):
            return 0

    def progress(self) -> dict:
        return self._get("/progress")

    def upload(self, gcode: str, filetype: int) -> None:
        b = uuid.uuid4().hex
        body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"export.gcode\"\r\n"
                f"Content-Type: text/plain\r\n\r\n").encode() + gcode.encode() + f"\r\n--{b}--\r\n".encode()
        raw = self.opener("POST", f"{self.base}/upload?filetype={int(filetype)}", body,
                          {"Content-Type": f"multipart/form-data; boundary={b}"})
        if b'"fail"' in raw:
            raise RuntimeError("la xTool ha rifiutato il file")

    def start(self, path: str = "/tmp.gcode") -> None:
        if self._get("/read", file=path).get("result") != "ok":
            raise RuntimeError("la xTool non ha avviato il lavoro (file non trovato?)")

    def action(self, what: str) -> bool:
        return self._get("/cnc/data", action=what).get("result") == "ok"

    def cmd(self, lines: str) -> None:
        self.opener("POST", f"{self.base}/cmd", lines.encode(), {"Content-Type": "text/plain"})

    def stop(self) -> None:
        try:
            self.action("stop")
        finally:
            self.cmd("M108\nM112 N0\nM9 S0 N0\n")


def check(host: str, opener: Optional[Opener] = None) -> dict:
    """Prova di collegamento: risponde? che modello dice di essere?"""
    x = XTool(host, opener)
    try:
        ok = x.ping()
        mt = x.machine_type() if ok else ""
    except Exception as exc:
        return {"ok": False, "type": None,
                "detail": f"nessuna risposta da {host}:{PORT} ({exc}). Controlla l'IP sul display "
                          "o nell'app xTool e che PC e laser siano nella stessa rete."}
    if not ok:
        return {"ok": False, "type": None, "detail": "ha risposto, ma non sembra una xTool D1."}
    d1 = "d1" in mt.lower().replace(" ", "")
    return {"ok": True, "type": mt,
            "detail": None if d1 else f"risponde come «{mt}»: l'invio è pensato per D1 e D1 Pro, gli altri "
                                      "modelli usano un protocollo diverso."}


# ------------------------------------------------------------ lavoro in corso


class XToolJob(threading.Thread):
    """Stesso modo di presentarsi dell'invio Grbl (info/control): la pagina
    mostra avanzamento, Pausa, Riprendi e STOP. Niente override di
    velocita' e potenza (la xTool non li ha in rete)."""

    def __init__(self, x: XTool, gcode: str, poll: float = 1.0):
        super().__init__(daemon=True)
        self.x = x
        self.gcode = gcode
        self.total = sum(1 for ln in gcode.splitlines() if ln.strip() and not ln.startswith(";"))
        self.state = "invio"
        self.pct = 0.0
        self.error: Optional[str] = None
        self.started = time.time()
        self.poll = poll
        self._halt = False

    def info(self) -> Dict[str, Any]:
        acked = int(round(self.total * self.pct / 100.0))
        return {"state": self.state, "sent": acked, "acked": acked, "total": self.total,
                "progress": round(self.pct / 100.0, 4), "grbl": "xTool", "mpos": None,
                "feed_ov": None, "power_ov": None, "overrides": False,
                "elapsed_s": round(time.time() - self.started), "error": self.error}

    def control(self, cmd: str) -> None:
        if cmd == "pause":
            if not self.x.action("pause"):
                raise RuntimeError("la xTool non può mettere in pausa adesso")
            self.state = "in pausa"
        elif cmd == "resume":
            if not self.x.action("resume"):
                raise RuntimeError("la xTool non riprende: premi il tasto sulla macchina")
            self.state = "invio"
        elif cmd == "stop":
            self._halt = True
            self.x.stop()
            self.state = "fermato"
        else:
            raise ValueError("sulla xTool in rete si possono usare solo Pausa, Riprendi e STOP")

    def run(self) -> None:
        try:
            self.x.upload(self.gcode, 1)
            self.x.start("/tmp.gcode")
            seen = False
            while not self._halt:
                time.sleep(self.poll)
                if self._halt:
                    break
                try:
                    p = self.x.progress()
                    self.pct = max(self.pct, float(p.get("progress") or 0.0))
                    w = self.x.working()
                except Exception:
                    continue          # un giro perso in Wi-Fi non ferma niente
                if w:
                    seen = True
                elif seen or self.pct >= 100.0:
                    if self.state != "fermato":
                        self.state = "finito"
                        self.pct = 100.0
                    return
        except Exception as exc:
            self.error = str(exc)
            self.state = "errore"


def send(machine: dict, gcode: str, opener: Optional[Opener] = None, poll: float = 1.0) -> dict:
    from ..cnc import grbl_stream

    host = ((machine.get("connection") or {}).get("host") or "")
    x = XTool(host, opener)
    if not x.ping():
        raise RuntimeError("la xTool non risponde in rete")
    mid = machine.get("id") or "xtool"
    old = grbl_stream.get(mid)
    if old is not None and old.is_alive():
        raise RuntimeError("c'è già un lavoro in corso su questa macchina")
    adapted = adapt(gcode, machine)
    job = XToolJob(x, adapted, poll)
    grbl_stream._STREAMS[mid] = job
    job.start()
    return {"dry_run": False, "machine": mid, "streaming": True, "gcode_lines": job.total,
            "message": "Lavoro mandato alla xTool: segui l'avanzamento e usa pausa/stop qui sotto."}


def send_frame(machine: dict, gcode: str, opener: Optional[Opener] = None) -> dict:
    host = ((machine.get("connection") or {}).get("host") or "")
    x = XTool(host, opener)
    fr = frame(adapt(gcode, machine), machine)
    x.upload(fr, 0)
    return {"dry_run": False, "gcode": fr,
            "message": "Riquadro mandato: la testa gira attorno al lavoro con la croce rossa. "
                       "Se resta ferma, premi il tasto sulla macchina."}


# ------------------------------------------------------------ simulatore (test)


class SimXTool:
    """Una D1 Pro finta: risponde come quella delle note, tiene i file e lo
    stato. Si usa come opener."""

    def __init__(self, type_: str = "xTool D1Pro", steps: int = 3):
        self.type = type_
        self.files: Dict[str, str] = {}
        self.cmds: List[str] = []
        self.calls: List[str] = []
        self.working = 0
        self.pct = 0.0
        self.steps = steps

    def __call__(self, method: str, url: str, data: Optional[bytes], headers: Dict[str, str]) -> bytes:
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        self.calls.append(f"{method} {u.path}")
        ok = b'{"result":"ok"}'
        if u.path == "/ping":
            return ok
        if u.path == "/getmachinetype":
            return json.dumps({"result": "ok", "type": self.type}).encode()
        if u.path == "/upload":
            txt = (data or b"").decode()
            part = txt.split("\r\n\r\n", 1)[1].rsplit("\r\n--", 1)[0]
            self.files["/frame.gcode" if q.get("filetype") == "0" else "/tmp.gcode"] = part
            return ok
        if u.path == "/read":
            if q.get("file") not in self.files:
                return b'{"result":"fail"}'
            self.working, self.pct = 1, 0.0
            return ok
        if u.path == "/cnc/data":
            a = q.get("action")
            if a == "stop":
                self.working = 0
            return ok if self.working else b'{"result":"fail"}'
        if u.path == "/cmd":
            self.cmds.append((data or b"").decode())
            return ok
        if u.path == "/progress":
            if self.working:
                self.pct = min(100.0, self.pct + 100.0 / self.steps)
                if self.pct >= 100.0:
                    self.working = 0
            return json.dumps({"progress": self.pct, "working": 0, "line": 0}).encode()
        if u.path == "/system":
            return json.dumps({"result": "ok", "working": str(self.working)}).encode()
        return b'{"result":"fail"}'
