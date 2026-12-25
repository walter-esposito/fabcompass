"""Client Anycubic in modalita' LAN (Kobra X), senza cloud e senza plugin.

Si attiva dal display: Impostazioni -> Rete -> modalita' LAN. Da quel momento
la stampante consegna lei stessa le credenziali a chi sta nella rete di casa:

1. GET  http://<ip>:18910/info  -> {ctrlType, token, modelId, modelName, ...}
   (ctrlType "cloud" = modalita' LAN spenta).
2. POST http://<ip>:18910/ctrl firmato col token -> blocco AES-128-CBC con
   utente, password, deviceId e, sulla Kobra X, certificato e chiave.
3. MQTT su TLS (porta 9883): si chiede lo stato e si danno i comandi.
4. Il G-code si carica via HTTP all'indirizzo firmato dato da /info.

Le credenziali cambiano: stanno solo in memoria, mai su disco, nei log o
nelle risposte delle API. Il certificato della stampante e' firmato da lei
stessa: non c'e' una CA con cui verificarlo.

Implementazione nostra, dai fatti documentati da progetti della community
(licenza MIT): anycubic-lan (docs/PROTOCOL.md, Nino6689), kobra-x-mcp
(fralapo), kobrax_plugin (NokoLiko). Non e' un prodotto Anycubic.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import ssl
import string
import tempfile
import threading
import time
import uuid as uuid_mod
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import httpx
import paho.mqtt.client as mqtt

from .base import NotConfiguredError, PrinterConnection, PrinterOfflineError, PrinterStatus, make_status

HTTP_PORT = 18910
MQTT_PORT = 9883
CAMERA_PORT = 18088
TOPIC = "anycubic/anycubicCloud/v1"
MODEL_KOBRA_X = "20030"
SLOT_READY = 5            # stato di uno slot con filamento caricato
LIGHT_TYPE = 3            # l'unica luce che la Kobra X riporta
CONNECT_TIMEOUT_S = 8.0
REPLY_WAIT_S = 6.0
START_WAIT_S = 20.0
FRESH_S = 2.0             # stato piu' giovane: non si richiede
LIGHT_FRESH_S = 3.0
STALE_S = 20.0            # nessuna risposta da tanto: non e' piu' in linea

_LAN_OFF = ("la modalità LAN è spenta: sul display della stampante apri Impostazioni → Rete → "
            "Modalità LAN e accendila (l'app Anycubic smette di vederla finché è accesa)")
# risposte "fatto su richiesta dell'utente": sono conferme, non errori
_USER_CODES = {"pause": 10401, "stop": 10601}
_ERRORS = {
    10107: "problema col filamento",
    10110: "comando non capito da questo firmware",
    10111: "la stampante non trova il file",
    10113: "file arrivato rovinato: riprova",
    10115: "la stampante non riesce a leggere il file",
    10116: "file affettato non valido",
    10133: "al file mancano comandi necessari",
    10403: "filamento finito o spezzato",
}
_STARTED = ("preheating", "auto_leveling", "heating", "cooling", "purging", "wiping", "sweeping",
            "calibrating", "feeding", "printing")

# cosa fa prima di stampare (visti sulla Kobra X vera: auto_leveling, preheating)
_PREPARING = {
    "preheating": "la stampante si scalda", "heating": "la stampante si scalda",
    "auto_leveling": "livella il piatto", "calibrating": "si calibra", "cooling": "si raffredda",
    "purging": "pulisce l'ugello", "wiping": "pulisce l'ugello", "sweeping": "pulisce l'ugello",
    "feeding": "carica il filamento",
}


# ---------------------------------------------------------------- funzioni pure

def sign(token: str, ts: str, nonce: str) -> str:
    inner = hashlib.md5(token[:16].encode()).hexdigest()
    return hashlib.md5((inner + ts + nonce).encode()).hexdigest()


def decrypt(token: str, info_b64: str, iv: str) -> dict:
    """Credenziali da /ctrl: AES-128-CBC, chiave = seconda meta' del token."""
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    dec = Cipher(algorithms.AES(token[16:32].encode()),
                 modes.CBC(iv.encode()[:16].ljust(16, b"\0"))).decryptor()
    raw = dec.update(base64.b64decode(info_b64)) + dec.finalize()
    unpad = padding.PKCS7(128).unpadder()
    out = json.loads(unpad.update(raw) + unpad.finalize())
    if not isinstance(out, dict):
        raise ValueError("credenziali non valide")
    return out


def hex_color(c: Any) -> Optional[str]:
    try:
        return "#%02X%02X%02X" % tuple(int(v) & 255 for v in list(c)[:3])
    except (TypeError, ValueError):
        return None


def rgba(color: Optional[str]) -> Optional[List[int]]:
    m = re.fullmatch(r"#?([0-9A-Fa-f]{6}).*", color or "")
    return [int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)] + [255] if m else None


def error_text(code: Any, msg: Any = None) -> str:
    known = _ERRORS.get(code) if isinstance(code, int) else None
    return known or f"errore {code}" + (f": {msg}" if msg else "")


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def normalize(info: Dict[str, Any]) -> PrinterStatus:
    """Ultimo «info» -> PrinterStatus."""
    temp = info.get("temp") if isinstance(info.get("temp"), dict) else {}
    job = info.get("project") if isinstance(info.get("project"), dict) else None
    raw = str((job or {}).get("state") or "").lower()
    free = str(info.get("state") or "").lower() == "free"
    detail = None
    if job is None:
        state = "idle" if free else "printing"
        if free:
            last = info.get("last_project")
            if isinstance(last, dict) and str(last.get("state") or "").lower() == "finished":
                detail = "stampa completata"
        else:
            detail = "occupata"
    elif raw in ("finished", "complete", "completed"):
        state, detail = ("idle" if free else "printing"), "stampa completata"
    elif raw in ("stoped", "stopped", "cancelled", "canceled"):
        state = "idle" if free else "cancelling"
    elif raw in ("stopping", "canceling", "cancelling"):
        state = "cancelling"
    elif raw in ("failed", "error"):
        state, detail = "error", "la stampa si è interrotta: guarda il display"
    elif "paus" in raw or job.get("pause") == 1:
        state = "paused"
    else:
        state, detail = "printing", _PREPARING.get(raw)
    # prima del primo strato la stampante manda percentuali e tempi finti
    preparing = state == "printing" and raw in _PREPARING
    live = job is not None and state in ("printing", "paused", "cancelling")
    pct = _num((job or {}).get("progress"))
    name = str((job or {}).get("filename") or "").replace("\\", "/").rsplit("/", 1)[-1]
    return make_status(
        True, state,
        progress=min(1.0, max(0.0, pct / 100)) if live and pct is not None and not preparing else None,
        file=name or None if live else None,
        nozzle_temp=_num(temp.get("curr_nozzle_temp")), bed_temp=_num(temp.get("curr_hotbed_temp")),
        time_remaining_min=_num((job or {}).get("remain_time")) if live and not preparing else None,
        detail=detail)


def slots(boxes: Any) -> List[Dict[str, Any]]:
    """Slot dell'unico portabobine. Con piu' unita' la numerazione non e'
    documentata: meglio nessuna scelta che il filamento sbagliato."""
    if not isinstance(boxes, list) or len(boxes) != 1 or not isinstance(boxes[0], dict):
        return []
    return [s for s in boxes[0].get("slots") or [] if isinstance(s, dict) and isinstance(s.get("index"), int)]


def start_payload(model: str, name: str, size: int, md5: str, mapping: List[dict]) -> dict:
    """Dati di print/start per un file gia' nella memoria della stampante."""
    base = {"taskid": "-1", "filename": name, "filepath": "/", "filetype": 1, "project_type": 1,
            "ams_settings": {"use_ams": bool(mapping), "ams_box_mapping": mapping}}
    if model != MODEL_KOBRA_X:   # forma ridotta (Kobra S1 / Kobra 4): la completa viene rifiutata
        return {**base, "file_key": "", "file_name": "",
                "task_settings": {"ai_detect": 0, "camera_timelapse": 0, "auto_leveling": 1}}
    return {**base, "url": "", "md5": md5, "filesize": size, "task_settings": {
        "auto_leveling": 1, "vibration_compensation": 0, "flow_calibration": 0, "dry_mode": 0,
        "ai_settings": {"status": 0, "count": 0, "type": 1},
        "timelapse": {"status": 0, "count": 0, "type": 64},
        "drying_settings": {"status": 0, "target_temp": 0, "duration": 0, "remain_time": 0},
        "model_objects_skip_parts": []}}


# ----------------------------------------------------------------------- client

class AnycubicLanClient(PrinterConnection):
    """Una sessione MQTT persistente (come la Bambu: si riusa fra i polling)."""

    def __init__(self, host: str, *, http: Optional[httpx.Client] = None,
                 mqtt_factory: Optional[Callable[["AnycubicLanClient", dict], Any]] = None) -> None:
        if not host:
            raise NotConfiguredError("anycubic_lan: serve l'indirizzo IP")
        self._host = host
        self._http_client = http
        self._mqtt_factory = mqtt_factory or _create_mqtt
        self._mqtt: Any = None
        self._lock = threading.RLock()
        self._cond = threading.Condition()
        self._reports: List[Tuple[int, dict]] = []   # ultime risposte, numerate
        self._n = 0
        self._state: Dict[str, Any] = {}             # tipo -> ultimi dati
        self._seen = 0.0                             # ultimo «info» ricevuto
        self._light_seen = 0.0                       # ultimo stato della luce
        self._model = MODEL_KOBRA_X
        self._device = ""
        self._files: Dict[str, dict] = {}            # caricati: misura, md5, filamenti
        self._cam: Optional[_Camera] = None

    # ------------------------------------------------------------ HTTP

    def _request(self, method: str, path: str, timeout: float = 5.0, **kw) -> httpx.Response:
        url = f"http://{self._host}:{HTTP_PORT}{path}"
        try:
            if self._http_client is not None:
                r = self._http_client.request(method, url, **kw)
            else:
                # niente proxy di sistema: la stampante e' nella rete di casa
                with httpx.Client(timeout=timeout, trust_env=False) as c:
                    r = c.request(method, url, **kw)
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(
                f"Anycubic {self._host} non risponde: è accesa, nella stessa rete e con la modalità LAN attiva?"
            ) from exc
        if r.status_code >= 400:
            raise PrinterOfflineError(f"Anycubic {self._host}: HTTP {r.status_code}")
        return r

    @staticmethod
    def _json(r: httpx.Response) -> dict:
        try:
            d = r.json()
        except ValueError:
            d = None
        if not isinstance(d, dict):
            raise PrinterOfflineError("risposta non riconosciuta: è una stampante Anycubic recente?")
        return d

    def _info(self) -> dict:
        d = self._json(self._request("GET", "/info"))
        if d.get("ctrlType") == "cloud":
            raise PrinterOfflineError(_LAN_OFF)
        if len(str(d.get("token") or "")) != 32 or not d.get("modelId"):
            raise PrinterOfflineError("questo modello Anycubic non ha il collegamento LAN che serve")
        return d

    def _credentials(self) -> dict:
        info = self._info()
        token = str(info["token"])
        ts = str(int(time.time() * 1000))
        nonce = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(6))
        # solo il percorso: l'indirizzo resta quello scelto dall'utente
        path = urlsplit(str(info.get("ctrlInfoUrl") or "")).path or "/ctrl"
        d = self._json(self._request("POST", path, params={
            "ts": ts, "nonce": nonce, "sign": sign(token, ts, nonce), "did": uuid_mod.uuid4().hex.upper()}))
        data = d.get("data")
        if d.get("code") != 200 or not isinstance(data, dict):
            raise PrinterOfflineError("la stampante ha rifiutato il collegamento: spegni e riaccendi la modalità LAN")
        try:
            cred = decrypt(token, str(data["info"]), str(data["token"]))
            cred["deviceId"], cred["username"], cred["password"]
        except (KeyError, ValueError) as exc:
            raise PrinterOfflineError("credenziali della stampante non leggibili: riprova") from exc
        self._model = str(info["modelId"])
        self._device = str(cred["deviceId"])
        if re.search(r"[/+#\0]", self._model + self._device):
            raise PrinterOfflineError("risposta della stampante non valida")
        return cred

    # ------------------------------------------------------------ MQTT

    @property
    def report_topic(self) -> str:
        return f"{TOPIC}/printer/public/{self._model}/{self._device}/#"

    def _connect(self) -> None:
        with self._lock:
            if self._mqtt is not None and self._mqtt.is_connected():
                return
            self._drop()
            cred = self._credentials()
            self._mqtt = self._mqtt_factory(self, cred)
            self._seen = 0.0
            for kind, action in (("multiColorBox", "getInfo"), ("light", "query"), ("peripherie", "query")):
                self._publish(kind, action, {})

    def _publish(self, kind: str, action: str, data: Any, channel: str = "web") -> str:
        msgid = str(uuid_mod.uuid4())
        body = {"type": kind, "action": action, "timestamp": int(time.time() * 1000),
                "msgid": msgid, "data": data}
        info = self._mqtt.publish(f"{TOPIC}/{channel}/printer/{self._model}/{self._device}/{kind}",
                                  json.dumps(body, separators=(",", ":")).encode(), qos=0)
        if getattr(info, "rc", 1) != 0:
            raise PrinterOfflineError(f"Anycubic {self._host}: comando non inviato")
        return msgid

    def on_message(self, _client, _userdata, message) -> None:
        try:
            p = json.loads(message.payload)
        except (ValueError, UnicodeDecodeError):
            return
        if isinstance(p, dict):
            self.handle_report(p)

    def handle_report(self, p: dict) -> None:
        kind, data = p.get("type"), p.get("data")
        if not kind:
            return      # la Kobra X manda molti messaggi vuoti
        with self._cond:
            if isinstance(data, dict):
                if kind == "info":
                    # features & co. possono mancare; project null = lavoro finito
                    self._state["info"] = {**self._state.get("info", {}), **data}
                    self._seen = time.monotonic()
                elif kind == "tempature":
                    info = self._state.setdefault("info", {})
                    old = info.get("temp") if isinstance(info.get("temp"), dict) else {}
                    info["temp"] = {**old, **data}
                elif kind == "light":
                    for x in data.get("lights") or [data]:
                        if isinstance(x, dict) and "status" in x:
                            self._state["light"] = x
                            self._light_seen = time.monotonic()
                elif kind == "multiColorBox" and isinstance(data.get("multi_color_box"), list):
                    self._merge_boxes(data["multi_color_box"])
                elif kind == "peripherie":
                    self._state["peripherie"] = data
            self._n += 1
            self._reports = [*self._reports[-60:], (self._n, p)]
            self._cond.notify_all()

    def _merge_boxes(self, boxes: List[Any]) -> None:
        """Gli aggiornamenti possono portare solo una parte: si uniscono."""
        old = {b.get("id"): b for b in self._state.get("boxes") or []}
        for b in boxes:
            if not isinstance(b, dict):
                continue
            prev = old.get(b.get("id"), {})
            merged = {**prev, **b}
            by_index = {s.get("index"): s for s in prev.get("slots") or [] if isinstance(s, dict)}
            for s in b.get("slots") or []:
                if isinstance(s, dict):
                    by_index[s.get("index")] = {**by_index.get(s.get("index"), {}), **s}
            merged["slots"] = [by_index[i] for i in sorted(k for k in by_index if isinstance(k, int))]
            old[b.get("id")] = merged
        self._state["boxes"] = list(old.values())

    def _wait(self, since: int, pick: Callable[[dict], Any], timeout: float) -> Any:
        """Primo valore non None di pick fra i messaggi arrivati dopo since."""
        end = time.monotonic() + timeout
        with self._cond:
            while True:
                for n, p in self._reports:
                    if n > since:
                        got = pick(p)
                        if got is not None:
                            return got
                    since = max(since, n)
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self._cond.wait(left)

    def _ask(self, kind: str, action: str = "query", timeout: float = 3.0) -> bool:
        since = self._n
        self._publish(kind, action, {})
        return self._wait(since, lambda p: True if p.get("type") == kind else None, timeout) is not None

    def _refresh(self) -> Dict[str, Any]:
        self._connect()
        with self._lock:
            if time.monotonic() - self._seen > FRESH_S and not self._ask("info"):
                if time.monotonic() - self._seen > STALE_S:
                    self._drop()
                    raise PrinterOfflineError(f"Anycubic {self._host} non risponde")
        return self._state.get("info") or {}

    def _command(self, kind: str, action: str, data: Any, channel: str = "slicer") -> None:
        """Comando + risposta: un rifiuto diventa un errore leggibile."""
        self._connect()
        since = self._n
        msgid = self._publish(kind, action, data, channel)

        def pick(p: dict):
            if p.get("type") != kind or (p.get("msgid") != msgid and p.get("action") != action):
                return None
            code = p.get("code")
            if p.get("state") == "failed" or code not in (None, 0, 200, _USER_CODES.get(action)):
                return error_text(code, p.get("msg"))
            return ""
        err = self._wait(since, pick, REPLY_WAIT_S)
        if err:
            raise PrinterOfflineError(f"la stampante ha rifiutato il comando: {err}")
        if err is None:
            raise PrinterOfflineError("la stampante non ha confermato il comando: controlla il display")
        self._reread()

    def _reread(self) -> None:
        """La prossima lettura richiede lo stato, senza darlo per perso."""
        self._seen = min(self._seen, time.monotonic() - FRESH_S - 0.1)

    def _drop(self) -> None:
        client, self._mqtt = self._mqtt, None
        if client is not None:
            from .bambu_lan import _stop_mqtt
            _stop_mqtt(client)

    # --------------------------------------------------------- pubblico

    async def check(self) -> None:
        await asyncio.to_thread(self._refresh)

    async def health(self) -> bool:
        try:
            await self.check()
            return True
        except Exception:
            return False

    async def get_status(self) -> PrinterStatus:
        try:
            return normalize(await asyncio.to_thread(self._refresh))
        except PrinterOfflineError as exc:
            return make_status(False, "offline", detail=str(exc))
        except Exception as exc:
            return make_status(False, "offline", detail=f"non raggiungibile: {exc}")

    def close(self) -> None:
        if self._cam is not None:
            self._cam.stop()
        self._drop()

    async def filaments(self) -> List[dict]:
        def run() -> List[dict]:
            self._connect()
            self._ask("multiColorBox", "getInfo")
            return [{"slot": s["index"], "label": f"Slot {s['index'] + 1}", "type": s.get("type"),
                     "color": hex_color(s.get("color")), "external": False}
                    for s in slots(self._state.get("boxes"))
                    if s.get("status") == SLOT_READY and s.get("type")]
        return await asyncio.to_thread(run)

    async def upload_file(self, local_path: str, remote_name: Optional[str] = None) -> str:
        return await asyncio.to_thread(self._upload, local_path, remote_name or Path(local_path).name)

    def _upload(self, local_path: str, name: str) -> str:
        from ..fdm.slicer import gcode_filaments

        # la Kobra X vera (firmware 1.2.0.2) lo dice nei messaggi di stato;
        # altre fonti lo riportano in /info. Il codice «s» cambia: si rilegge.
        self._connect()
        self._ask("info")
        said = (self._state.get("info", {}).get("urls") or {}).get("fileUploadurl")
        url = urlsplit(str(said or self._info().get("fileUploadurl") or ""))
        if not url.path or not url.query:
            raise PrinterOfflineError("la stampante non accetta file adesso: riprova fra poco")
        size = os.path.getsize(local_path)
        md5 = hashlib.md5()
        with open(local_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                md5.update(chunk)
            fh.seek(0)
            r = self._request("POST", f"{url.path}?{url.query}", timeout=max(300.0, size / 250_000),
                              data={"filename": name}, headers={"X-File-Length": str(size)},
                              files={"gcode": (name, fh, "application/octet-stream")})
        d = self._json(r)
        if d.get("code") != 200:
            raise PrinterOfflineError(f"file non accettato: {error_text(d.get('code'), d.get('message'))}")
        try:
            fil = gcode_filaments(local_path)
        except Exception:  # noqa: BLE001 - servono solo i colori
            fil = []
        self._files[name] = {"size": size, "md5": md5.hexdigest(), "filaments": fil}
        return name

    def _mapping(self, meta: dict, mapping: List[Optional[int]]) -> List[dict]:
        self._ask("multiColorBox", "getInfo")
        boxes = self._state.get("boxes")
        if isinstance(boxes, list) and len(boxes) > 1:
            raise PrinterOfflineError(
                "con più portabobine collegati non so ancora scegliere quello giusto: "
                "avvia il file dal display della stampante")
        by_index = {s["index"]: s for s in slots(boxes)}
        out = []
        for i, slot in enumerate(mapping):
            if slot is None:
                continue
            s = by_index.get(slot)
            if s is None or s.get("status") != SLOT_READY:
                raise PrinterOfflineError(f"lo slot {slot + 1} è vuoto: carica il filamento o scegline un altro")
            fil = meta["filaments"][i] if i < len(meta["filaments"]) else {}
            color = rgba(hex_color(s.get("color"))) or [255, 255, 255, 255]
            out.append({"paint_index": i, "ams_index": slot, "paint_color": rgba(fil.get("color")) or color,
                        "ams_color": color, "material_type": s.get("type") or fil.get("type") or "PLA"})
        return out

    async def start(self, file: str, ams_slot: Optional[int] = None,
                    mapping: Optional[List[Optional[int]]] = None, prepare: Optional[dict] = None) -> None:
        if mapping is None and ams_slot is not None:
            mapping = [ams_slot]
        await asyncio.to_thread(self._start, file, mapping)

    def _start(self, file: str, mapping: Optional[List[Optional[int]]]) -> None:
        if normalize(self._refresh())["state"] != "idle":
            raise PrinterOfflineError("la stampante non è libera")
        meta = self._files.get(file)
        if meta is None:
            raise PrinterOfflineError("manda di nuovo il file alla stampante, poi avvia")
        if not mapping or all(m is None for m in mapping):
            raise PrinterOfflineError("scegli lo slot del filamento da usare")
        data = start_payload(self._model, file, meta["size"], meta["md5"], self._mapping(meta, mapping))
        since = self._n
        self._publish("print", "start", data, "slicer")
        taken = []

        def pick(p: dict):
            if p.get("type") != "print" or p.get("action") not in ("start", "stop"):
                return None
            st, code = str(p.get("state") or ""), p.get("code")
            if st in ("failed", "stoped") or code not in (None, 0, 200):
                return error_text(code, p.get("msg"))
            taken.append(st)
            return "" if any(x in st for x in _STARTED) else None
        err = self._wait(since, pick, START_WAIT_S)
        self._reread()
        if err:
            raise PrinterOfflineError(f"la stampante non ha avviato il file: {err}")
        if err is None and not taken:
            raise PrinterOfflineError(
                "la stampante non ha confermato l'avvio: guarda il display prima di riprovare")

    async def _job(self, action: str) -> None:
        def run() -> None:
            job = self._refresh().get("project")
            if not isinstance(job, dict):
                raise PrinterOfflineError("nessuna stampa in corso")
            task = job.get("task_id")
            self._command("print", action, {"taskid": str(-1 if task is None else task)})
        await asyncio.to_thread(run)

    async def pause(self) -> None:
        await self._job("pause")

    async def resume(self) -> None:
        await self._job("resume")

    async def cancel(self) -> None:
        await self._job("stop")

    # ------------------------------------------------------------- luce

    async def light_is_on(self) -> Optional[bool]:
        try:
            await asyncio.to_thread(self._connect)
            # la luce cambia anche da sola (si accende col video): si richiede
            if "light" not in self._state or time.monotonic() - self._light_seen > LIGHT_FRESH_S:
                await asyncio.to_thread(self._ask, "light")
        except Exception:
            return None
        light = self._state.get("light")
        return None if light is None else light.get("status") == 1

    async def has_light(self) -> bool:
        return await self.light_is_on() is not None

    async def set_light(self, on: bool) -> None:
        kind = (self._state.get("light") or {}).get("type", LIGHT_TYPE)
        await asyncio.to_thread(self._command, "light", "control",
                                {"type": kind, "status": int(on), "brightness": 100 if on else 0}, "web")
        self._state["light"] = {"type": kind, "status": int(on)}
        self._light_seen = time.monotonic()

    # ------------------------------------------------------- fotocamera

    async def camera_snapshot(self, camera: Optional[str] = None) -> bytes:
        def run() -> bytes:
            self._connect()
            if self._cam is None or not self._cam.alive():
                self._publish("video", "startCapture", {})
                self._cam = _Camera(self._video_url(), on_idle=self._camera_off)
            return self._cam.latest()
        return await asyncio.to_thread(run)

    def _camera_off(self) -> None:
        """Nessuno guarda più: si spegne il video, e con lui la luce che la
        stampante accende da sola quando il video parte."""
        try:
            self._publish("video", "stopCapture", {})
        except Exception:  # noqa: BLE001 - stampante già spenta
            pass

    def _video_url(self) -> str:
        """L'indirizzo del video lo dà la stampante (Kobra X vera, firmware
        1.2.0.2: «rtspUrl» = http://IP:18088/live/…, con /flv risponde 404)."""
        if "urls" not in self._state.get("info", {}):
            self._refresh()
        url = str((self._state.get("info", {}).get("urls") or {}).get("rtspUrl") or "")
        try:
            parts = urlsplit(url)
            # solo la stampante stessa, mai un altro indirizzo
            if parts.scheme == "http" and parts.hostname == self._host:
                return url
        except ValueError:
            pass
        return f"http://{self._host}:{CAMERA_PORT}/flv"


class _Camera:
    """Legge il video HTTP-FLV in un thread e tiene l'ultima immagine; si
    ferma da sola quando nessuno guarda da IDLE_S secondi."""

    IDLE_S = 15.0
    EVERY_S = 0.4

    def __init__(self, url: str, opener: Optional[Callable[[str], Any]] = None,
                 on_idle: Optional[Callable[[], None]] = None) -> None:
        self._url, self._open, self._on_idle = url, opener or _open_video, on_idle
        self._cond = threading.Condition()
        self._jpeg, self._n, self._error = b"", 0, ""
        self._wanted = time.monotonic()
        self._halt = False
        self._thread = threading.Thread(target=self._run, name="anycubic-camera", daemon=True)
        self._thread.start()

    def alive(self) -> bool:
        return self._thread.is_alive() and not self._halt

    def stop(self) -> None:
        self._halt = True

    def latest(self, timeout: float = 12.0) -> bytes:
        end = time.monotonic() + timeout
        with self._cond:
            self._wanted = time.monotonic()
            while not self._jpeg and not self._error:
                left = end - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(left)
            if self._error or not self._jpeg:
                raise PrinterOfflineError(f"fotocamera non disponibile{': ' + self._error if self._error else ''}")
            return self._jpeg

    def _run(self) -> None:
        error, idle = "video interrotto", False
        try:
            with self._open(self._url) as video:
                last = 0.0
                for frame in _good_frames(video):
                    now = time.monotonic()
                    idle = now - self._wanted > self.IDLE_S
                    if self._halt or idle:
                        break
                    if now - last < self.EVERY_S:
                        continue
                    last = now
                    buf = io.BytesIO()
                    frame.to_image().save(buf, "JPEG", quality=80)
                    with self._cond:
                        self._jpeg = buf.getvalue()
                        self._cond.notify_all()
        except Exception as exc:  # noqa: BLE001 - il motivo va a chi guarda
            error = str(exc)[:120] or exc.__class__.__name__
        with self._cond:
            self._halt = True
            self._error = error
            self._cond.notify_all()
        if idle and self._on_idle:
            self._on_idle()


def _open_video(url: str):
    import av
    # la Kobra X vera ci mette 8 s ad aprirsi con l'analisi normale del flusso
    return av.open(url, format="flv", timeout=(8.0, 8.0),
                   options={"seekable": "0", "fflags": "nobuffer", "analyzeduration": "500000", "probesize": "100000"})


def _good_frames(video: Any):
    """Immagini del video saltando i pacchetti rovinati (la Kobra X ne manda)."""
    import av
    bad = 0
    for packet in video.demux(video=0):
        try:
            frames = packet.decode()
        except av.error.InvalidDataError:
            bad += 1
            if bad > 200:       # nessuna immagine buona da un pezzo
                raise
            continue
        for frame in frames:
            bad = 0
            yield frame


def _tls(cred: dict) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE      # autofirmato, nessuna CA da verificare
    if cred.get("devicecrt") and cred.get("devicepk"):
        # ssl legge certificato e chiave solo da file: esistono per un attimo
        tmp = tempfile.mkdtemp(prefix="fabcompass-")
        try:
            crt, key = os.path.join(tmp, "c.pem"), os.path.join(tmp, "k.pem")
            for path, text in ((crt, cred["devicecrt"]), (key, cred["devicepk"])):
                with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as fh:
                    fh.write(str(text))
            ctx.load_cert_chain(crt, key)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return ctx


def _create_mqtt(owner: AnycubicLanClient, cred: dict) -> "mqtt.Client":
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f"fabcompass-{uuid_mod.uuid4().hex[:12]}", protocol=mqtt.MQTTv311,
                         reconnect_on_failure=False)   # le credenziali ruotano: si rifa' tutto
    client.username_pw_set(str(cred["username"]), str(cred["password"]))
    client.tls_set_context(_tls(cred))
    client.on_message = owner.on_message
    done, outcome = threading.Event(), {}

    def on_connect(c, _ud, _flags, reason, _props=None):
        outcome["reason"] = reason
        if not reason.is_failure:
            c.subscribe(owner.report_topic, qos=0)
        else:
            done.set()

    client.on_connect = on_connect
    # si comincia solo a iscrizione avvenuta, o la prima risposta va persa
    client.on_subscribe = lambda *_a, **_k: done.set()
    broker = str(cred.get("broker") or "")
    try:
        port = urlsplit(broker).port or MQTT_PORT
    except ValueError:
        port = MQTT_PORT
    client.connect_timeout = CONNECT_TIMEOUT_S
    try:
        client.connect(owner._host, port, keepalive=60)
    except (OSError, ValueError) as exc:
        raise PrinterOfflineError(f"Anycubic {owner._host}: collegamento MQTT non riuscito: {exc}") from exc
    client.loop_start()
    ok = done.wait(CONNECT_TIMEOUT_S)
    reason = outcome.get("reason")
    if not ok or reason is None or reason.is_failure:
        from .bambu_lan import _stop_mqtt
        _stop_mqtt(client)
        raise PrinterOfflineError(f"Anycubic {owner._host}: collegamento MQTT rifiutato"
                                  + (f" ({reason})" if reason is not None else ""))
    return client
