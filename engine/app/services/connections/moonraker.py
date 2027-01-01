"""Client Moonraker (Klipper) via HTTP.

Endpoint Moonraker (API HTTP, porta default 7125):
- GET  /printer/info -> {"result": {"state": "ready", "state_message": ...}}
  quando Klipper e' pronto; state = startup/shutdown/error altrimenti
  (o HTTP 503 se Klippy e' disconnesso). NB: GET /printer NON esiste (404).
- GET  /printer/objects/query?extruder&heater_bed&print_stats&virtual_sdcard
  -> {"result": {"eventtime": ..., "status": {...}}}: extruder/heater_bed
  (temperature, target), print_stats (state standby/printing/paused/...,
  filename, print_duration in secondi, message), virtual_sdcard
  (progress 0..1). Verificato su Snapmaker U1 reale.
- GET  /server/webcams/list -> {"result": {"webcams": [{name, enabled,
  snapshot_url, stream_url, ...}]}}: gli URL sono relativi al web server
  della stampante (porta 80, nginx davanti a crowsnest/ustreamer) o
  assoluti. Senza webcam configurate si prova il default
  /webcam/?action=snapshot. NB: la U1 di serie non dichiara webcam
  (lista vuota, /webcam/ -> 502): la sua fotocamera interna si legge
  con camera.take_a_photo via MQTT (vedi _internal_snapshot).
- GET  /printer/objects/query?print_task_config (Snapmaker U1): filamento
  per testina (filament_type, filament_color_rgba, filament_exist).
- POST /printer/print/{pause|resume|cancel|start}: API printer di
  Moonraker; start accetta body JSON {"filename": ...}.
- POST /server/files/upload: rotta di upload dell'API *server* di
  Moonraker — l'API printer (/printer/*) non espone upload; i file
  vivono nel namespace /server/files/* (fonte: webapi di Moonraker).
  Multipart con campo "file" (contenuto) + campo form "filepath"
  (cartella di destinazione, "/" = root della stampante).
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Dict, List, Optional

import httpx

from .base import (
    NotConfiguredError,
    PrinterConnection,
    PrinterOfflineError,
    PrinterStatus,
    make_status,
)

DEFAULT_PORT = 7125
TIMEOUT_S = 2.0
DEFAULT_SNAPSHOT_PATH = "/webcam/?action=snapshot"  # crowsnest/ustreamer
START_TIMEOUT_S = 30.0  # SDCARD_PRINT_FILE_WITH_PARAMETERS fa i controlli pre-stampa
# Caricamento del G-code: con TIMEOUT_S (2 s) un file di qualche MB via
# Wi-Fi non arrivava in tempo ("errore di rete" sul biglietto da 2,6 MB).
# Il collegamento resta veloce: se la stampante e' spenta lo si sa in 2 s.
UPLOAD_TIMEOUT = httpx.Timeout(300.0, connect=TIMEOUT_S)
U1_EXTRUDERS = 4
INTERNAL_CAMERA = "internal"
INTERNAL_SNAPSHOT_NAME = "orcaforge_live.jpg"
INTERNAL_MIN_INTERVAL_S = 1.1
INTERNAL_SNAPSHOT_TIMEOUT_S = 6.0

# Stati print_stats di Klipper -> stato FabCompass.
_STATE_MAP = {
    "standby": "idle",
    "heating": "idle",
    "printing": "printing",
    "paused": "paused",
    "paused_manual_pause": "paused",
    "cancelling": "cancelling",
    "complete": "idle",
    "error": "error",
}


class MoonrakerClient(PrinterConnection):
    """Connessione Moonraker (Klipper) su host:port (default 7125)."""

    DEFAULT_PORT = DEFAULT_PORT

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        *,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        if not host:
            raise NotConfiguredError("moonraker: manca 'host' nel blocco connection")
        self._host = host
        self._port = int(port)
        self._client = client  # iniettabile per test (httpx.MockTransport)
        self._webcam_urls: Dict[str, str] = {}  # id fotocamera -> URL snapshot
        self._objects: Optional[set] = None  # oggetti Klipper (cache)
        self._camera_dir: Optional[str] = None  # cartella "camera" (U1)
        self._snap_lock: Optional[asyncio.Lock] = None
        self._last_snap = 0.0

    # ------------------------------------------------------------ HTTP

    def _base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        if self._client is not None:
            # client iniettato: deve avere base_url e timeout gia' impostati
            return await self._client.request(method, path, **kwargs)
        async with httpx.AsyncClient(
            base_url=self._base_url(), timeout=TIMEOUT_S
        ) as http:
            return await http.request(method, path, **kwargs)

    async def _printer_info(self) -> dict:
        """GET /printer/info -> dict "result" ({state, state_message, ...});
        solleva PrinterOfflineError se irraggiungibile."""
        try:
            resp = await self._request("GET", "/printer/info")
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise PrinterOfflineError(
                f"moonraker {self._host}:{self._port} irraggiungibile: {exc}"
            ) from exc
        if resp.status_code >= 400:
            raise PrinterOfflineError(
                f"moonraker /printer/info: HTTP {resp.status_code}"
            )
        result = data.get("result") if isinstance(data, dict) else None
        return result if isinstance(result, dict) else {}

    @staticmethod
    def _not_ready_detail(info: dict) -> str:
        return (
            info.get("state_message")
            or str(info.get("state") or "non pronto")
        )

    @staticmethod
    def _check_ok(resp: httpx.Response, context: str) -> None:
        if resp.status_code < 400:
            return
        try:
            data = resp.json()
            # Moonraker: {"error": {"code", "message"}}; altri: {"message"}
            err = data.get("error")
            msg = (err.get("message") if isinstance(err, dict) else None) or data.get("message")
        except (ValueError, AttributeError):
            msg = None
        detail = f"HTTP {resp.status_code}" + (f": {msg}" if msg else "")
        raise PrinterOfflineError(f"{context}: {detail}")

    async def _ensure_ready(self, context: str) -> None:
        try:
            data = await self._printer_info()
        except PrinterOfflineError as exc:
            raise PrinterOfflineError(f"{context}: {exc}") from exc
        if data.get("state") != "ready":
            detail = self._not_ready_detail(data)
            raise PrinterOfflineError(f"{context}: stampante non pronta ({detail})")

    # ------------------------------------------------------------- pubblico

    async def health(self) -> bool:
        try:
            data = await self._printer_info()
            return data.get("state") == "ready"
        except Exception:
            return False

    async def check(self) -> None:
        await self._ensure_ready("moonraker")

    async def get_status(self) -> PrinterStatus:
        try:
            data = await self._printer_info()
        except PrinterOfflineError as exc:
            return make_status(False, "offline", detail=str(exc))
        if data.get("state") != "ready":
            st = make_status(False, "offline", detail=self._not_ready_detail(data))
            if data.get("state") in ("error", "shutdown"):
                # Klipper si e' bloccato (es. temperatura fuori controllo)
                st["alert"] = {"it": st["detail"], "en": st["detail"], "kind": "problem"}
            return st
        try:
            resp = await self._request(
                "GET",
                "/printer/objects/query",
                params={
                    "extruder": "",
                    "heater_bed": "",
                    "print_stats": "",
                    "virtual_sdcard": "",
                },
            )
            result = resp.json().get("result", {}) or {}
            objects = result.get("status", {}) or {}
        except (httpx.HTTPError, ValueError) as exc:
            return make_status(False, "offline", detail=f"moonraker irraggiungibile: {exc}")
        if resp.status_code >= 400:
            return make_status(
                False, "offline", detail=f"objects/query: HTTP {resp.status_code}"
            )
        return _status_from_objects(objects)

    # ----------------------------------------------------------- camera

    def _abs_url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        # relativo al web server della stampante (porta 80), non a Moonraker
        return f"http://{self._host}{path if path.startswith('/') else '/' + path}"

    async def _webcams(self) -> List[dict]:
        try:
            resp = await self._request("GET", "/server/webcams/list")
            webcams = (resp.json().get("result") or {}).get("webcams") or []
        except (httpx.HTTPError, ValueError, AttributeError):
            webcams = []
        return [c for c in webcams if isinstance(c, dict) and c.get("enabled", True)]

    async def cameras(self) -> List[dict]:
        """Tutte le fotocamere: interna Snapmaker (se c'e') + webcam
        configurate in Moonraker; nessuna -> il default crowsnest."""
        out: List[dict] = []
        if await self._has_object("timelapse") and await self._camera_root():
            out.append({"id": INTERNAL_CAMERA, "name": "Fotocamera interna"})
        for cam in await self._webcams():
            name = str(cam.get("name") or "webcam")
            self._webcam_urls[f"webcam:{name}"] = self._abs_url(
                cam.get("snapshot_url") or DEFAULT_SNAPSHOT_PATH)
            out.append({"id": f"webcam:{name}", "name": f"Webcam {name}"})
        if not out:
            self._webcam_urls["default"] = self._abs_url(DEFAULT_SNAPSHOT_PATH)
            out.append({"id": "default", "name": "Fotocamera"})
        return out

    # ---- fotocamera interna Snapmaker U1
    # Nessuno stream HTTP di serie (/webcam/ -> 502): il servizio camera
    # della stampante riceve JSON-RPC su MQTT locale (topic camera/request,
    # come TIMELAPSE_TAKE_FRAME in u1-klipper timelapse.py). Lo scatto si
    # chiede via API Moonraker /server/mqtt/publish salvandolo nella
    # cartella "camera" che Moonraker serve in /server/files/camera/.
    # Verificato su U1 reale (JPEG 1920x1080).

    async def _camera_root(self) -> Optional[str]:
        if self._camera_dir is None:
            try:
                resp = await self._request("GET", "/server/files/roots")
                roots = resp.json().get("result") or []
            except (httpx.HTTPError, ValueError, AttributeError):
                return None
            self._camera_dir = next(
                (str(r.get("path")) for r in roots
                 if isinstance(r, dict) and r.get("name") == "camera" and r.get("path")), "")
        return self._camera_dir or None

    async def _snap_version(self, path: str):
        try:
            resp = await self._request("HEAD", path)
        except httpx.HTTPError:
            return None
        if resp.status_code >= 400:
            return None
        return (resp.headers.get("last-modified"), resp.headers.get("content-length"))

    async def _internal_snapshot(self) -> bytes:
        root = await self._camera_root()
        if not root:
            raise PrinterOfflineError("fotocamera interna non disponibile")
        if self._snap_lock is None:
            self._snap_lock = asyncio.Lock()
        async with self._snap_lock:
            path = f"/server/files/camera/{INTERNAL_SNAPSHOT_NAME}"
            # Last-Modified ha risoluzione di 1 s: scatti piu' distanziati
            wait = self._last_snap + INTERNAL_MIN_INTERVAL_S - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            before = await self._snap_version(path)
            request = {
                "jsonrpc": "2.0",
                "method": "camera.take_a_photo",
                "params": {"reason": "debug", "timestamp": False,
                           "filepath": f"{root.rstrip('/')}/{INTERNAL_SNAPSHOT_NAME}"},
                "id": int(time.time() * 1000) % 1_000_000_000,
            }
            try:
                resp = await self._request(
                    "POST", "/server/mqtt/publish",
                    json={"topic": "camera/request", "qos": 0, "payload": request})
            except httpx.HTTPError as exc:
                raise PrinterOfflineError(f"fotocamera interna: errore di rete: {exc}") from exc
            self._check_ok(resp, "fotocamera interna")
            self._last_snap = time.monotonic()
            deadline = time.monotonic() + INTERNAL_SNAPSHOT_TIMEOUT_S
            while time.monotonic() < deadline:
                await asyncio.sleep(0.25)
                now = await self._snap_version(path)
                if now is not None and now != before:
                    break
            else:
                raise PrinterOfflineError(
                    "la fotocamera interna non ha risposto (riprova tra poco)")
            try:
                resp = await self._request("GET", path)
            except httpx.HTTPError as exc:
                raise PrinterOfflineError(f"fotocamera interna: {exc}") from exc
            if resp.status_code >= 400:
                raise PrinterOfflineError(f"fotocamera interna: HTTP {resp.status_code}")
            return resp.content

    async def camera_frames(self, camera: Optional[str] = None):
        if camera is None:
            camera = (await self.cameras())[0]["id"]
        # l'interna si autoregola (_internal_snapshot attende l'intervallo)
        poll = 0.0 if camera == INTERNAL_CAMERA else self.CAMERA_POLL_S
        while True:
            yield await self.camera_snapshot(camera)
            await asyncio.sleep(poll)

    async def camera_snapshot(self, camera: Optional[str] = None) -> bytes:
        if camera is None:
            camera = (await self.cameras())[0]["id"]
        if camera == INTERNAL_CAMERA:
            return await self._internal_snapshot()
        if camera not in self._webcam_urls:
            await self.cameras()
        url = self._webcam_urls.get(camera)
        if url is None:
            raise PrinterOfflineError(f"fotocamera sconosciuta: {camera}")
        try:
            if self._client is not None:
                resp = await self._client.get(url)
            else:
                async with httpx.AsyncClient(timeout=TIMEOUT_S * 2) as http:
                    resp = await http.get(url)
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(
                f"fotocamera non raggiungibile ({url}): {exc}"
            ) from exc
        ctype = resp.headers.get("content-type", "")
        if resp.status_code >= 400 or not ctype.startswith("image/"):
            raise PrinterOfflineError(
                "nessuna fotocamera disponibile su questa stampante "
                f"({url} -> HTTP {resp.status_code}): configura una webcam "
                "in Moonraker/Fluidd (sezione webcams)"
            )
        return resp.content

    async def upload_file(self, local_path: str, remote_name: Optional[str] = None) -> str:
        name = remote_name or _basename(local_path)
        await self._ensure_ready("upload_file")
        try:
            with open(local_path, "rb") as fh:
                payload = fh.read()
        except OSError as exc:
            raise PrinterOfflineError(
                f"upload_file: file locale non leggibile: {exc}"
            ) from exc
        # /server/files/upload = API *server* di Moonraker (vedi docstring
        # di modulo): campo multipart "file" + campo form "filepath".
        try:
            resp = await self._request(
                "POST",
                "/server/files/upload",
                data={"filepath": "/"},
                files={"file": (name, payload, "application/octet-stream")},
                timeout=UPLOAD_TIMEOUT,
            )
        except httpx.TimeoutException as exc:
            raise PrinterOfflineError(
                "upload_file: la stampante non ha finito di ricevere il file in tempo "
                "(rete Wi-Fi lenta o stampante occupata): riprova"
            ) from exc
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(f"upload_file: errore di rete: {exc}") from exc
        self._check_ok(resp, "upload_file")
        return name

    async def _has_object(self, name: str) -> bool:
        if self._objects is None:
            try:
                resp = await self._request("GET", "/printer/objects/list")
                self._objects = set((resp.json().get("result") or {}).get("objects") or [])
            except (httpx.HTTPError, ValueError, AttributeError):
                return False
        return name in self._objects

    async def _light_led(self) -> Optional[str]:
        """Nome dell'oggetto [led] che fa da luce (Snapmaker U1:
        "cavity_led"); None se la stampante non ne ha. Preferisce i nomi
        che richiamano camera/cassa/luce, altrimenti il primo [led]."""
        if self._objects is None:
            await self._has_object("")  # popola la cache
        leds = [o[4:] for o in (self._objects or set()) if o.startswith("led ")]
        if not leds:
            return None
        pref = ("cavity", "chamber", "case", "light", "frame", "box")
        for name in sorted(leds):
            if any(k in name.lower() for k in pref):
                return name
        return sorted(leds)[0]

    async def has_light(self) -> bool:
        try:
            return await self._light_led() is not None
        except Exception:
            return False

    async def set_light(self, on: bool) -> None:
        led = await self._light_led()
        if led is None:
            raise PrinterOfflineError("questa stampante non ha una luce comandabile")
        v = 1 if on else 0
        script = f"SET_LED LED={led} RED={v} GREEN={v} BLUE={v} WHITE={v} SYNC=0 TRANSMIT=1"
        resp = await self._request("POST", "/printer/gcode/script", json={"script": script})
        self._check_ok(resp, "luce")

    async def light_is_on(self) -> Optional[bool]:
        try:
            led = await self._light_led()
            if led is None:
                return None
            status = await self._query(f"led {led}")
            data = (status.get(f"led {led}") or {}).get("color_data") or []
            # color_data = [[R,G,B,W]]: accesa se un canale e' > 0
            return any(ch > 0 for row in data for ch in row)
        except Exception:
            return None

    async def _query(self, *objects: str) -> dict:
        try:
            resp = await self._request(
                "GET", "/printer/objects/query", params={o: "" for o in objects})
            return (resp.json().get("result") or {}).get("status") or {}
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            raise PrinterOfflineError(f"moonraker irraggiungibile: {exc}") from exc

    async def usage_totals(self) -> Optional[Dict[str, float]]:
        """Ore e kg di tutta la vita, dalla cronologia di Moonraker."""
        from ..usage import moonraker_totals
        try:
            tot = await self._request("GET", "/server/history/totals")
            if tot.status_code != 200:
                return None      # cronologia non attiva
            rec = await self._request("GET", "/server/history/list", params={"limit": 50, "order": "desc"})
            jobs = (rec.json().get("result") or {}).get("jobs") if rec.status_code == 200 else None
            return moonraker_totals((tot.json().get("result") or {}).get("job_totals"), jobs)
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            raise PrinterOfflineError(f"moonraker irraggiungibile: {exc}") from exc

    async def filaments(self) -> list:
        """Bobine sulle testine (Snapmaker U1: print_task_config):
        [{slot, label, type, color, external}], slot = indice testina 0..3.
        Klipper senza print_task_config -> []."""
        if not await self._has_object("print_task_config"):
            return []
        cfg = (await self._query("print_task_config")).get("print_task_config") or {}
        types = cfg.get("filament_type") or []
        colors = cfg.get("filament_color_rgba") or []
        exist = cfg.get("filament_exist") or []
        vendors = cfg.get("filament_vendor") or []
        out = []
        for i, ftype in enumerate(types):
            if i < len(exist) and not exist[i]:
                continue  # testina senza filamento
            rgba = str(colors[i]) if i < len(colors) else ""
            vendor = str(vendors[i]) if i < len(vendors) and vendors[i] not in ("", "NONE") else ""
            out.append({
                "slot": i,
                "label": f"Testina {i + 1}" + (f" · {vendor}" if vendor else ""),
                "type": ftype,
                "color": f"#{rgba[:6]}" if len(rgba) >= 6 else None,
                "external": False,
            })
        return out

    async def start(
        self,
        file: str,
        ams_slot: Optional[int] = None,
        mapping: Optional[List[Optional[int]]] = None,
        prepare: Optional[Dict[str, bool]] = None,
    ) -> None:
        """Avvia un file. mapping[i] = testina fisica per il filamento i del
        file (T<i> nel G-code); None = filamento non usato. Sulla Snapmaker
        U1 va con SDCARD_PRINT_FILE_WITH_PARAMETERS MAP_TABLE=[[i, testina]]:
        lo stesso comando dell'app Snapmaker (u1-klipper,
        virtual_sdcard.py / print_task_config.py); la mappa si azzera a
        fine stampa, quindi si passa a ogni avvio. ams_slot (un solo
        colore) equivale a mapping=[ams_slot].
        prepare (fdm/prestart.py, solo U1): livellamento / flusso prima della
        stampa -> BED_LEVEL= FLOW_CALIBRATE= dello stesso comando; il
        firmware le azzera a fine stampa, quindi vanno passate ogni volta."""
        await self._ensure_ready("start")
        if mapping is None and ams_slot is not None:
            mapping = [ams_slot]
        if (mapping or prepare) and await self._has_object("print_task_config"):
            await self._start_with_map(file, mapping, prepare)
            return
        try:
            resp = await self._request(
                "POST", "/printer/print/start", json={"filename": file}
            )
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(f"start: errore di rete: {exc}") from exc
        self._check_ok(resp, "start")

    async def prestart_family(self) -> Optional[str]:
        """Scelte prima della stampa (fdm/prestart.py): solo la Snapmaker U1
        (oggetto print_task_config), non i Klipper generici."""
        return "u1" if await self._has_object("print_task_config") else None

    async def _start_with_map(self, file: str, mapping: Optional[List[Optional[int]]],
                              prepare: Optional[Dict[str, bool]] = None) -> None:
        pairs = []
        for logical, physical in enumerate(mapping or []):
            if physical is None:
                continue
            if not 0 <= int(physical) < U1_EXTRUDERS:
                raise PrinterOfflineError(f"start: testina {int(physical) + 1} inesistente")
            pairs.append([logical, int(physical)])
        if mapping is not None and not pairs:
            raise PrinterOfflineError("start: nessuna testina scelta")
        # " chiude la stringa, # ; * aprono un commento G-code (gcode.py)
        if any(c in file for c in '"\r\n#;*'):
            raise PrinterOfflineError("start: nome file non valido")
        name = file.lstrip("/")
        compact = {"separators": (",", ":")}
        script = f'SDCARD_PRINT_FILE_WITH_PARAMETERS FILENAME="{name}"'
        if pairs:  # senza: testina i per il filamento i (mappa di serie)
            script += f" MAP_TABLE={json.dumps(pairs, **compact)}"
        for key, param in (("livellamento", "BED_LEVEL"), ("flusso", "FLOW_CALIBRATE")):
            if prepare and key in prepare:
                script += f" {param}={1 if prepare[key] else 0}"
        # quantita' per filamento: la stampante ne ricava le testine usate
        # (senza, extruders_used resta tutto False)
        try:
            resp = await self._request(
                "GET", "/server/files/metadata", params={"filename": name})
            meta = resp.json().get("result") or {}
        except (httpx.HTTPError, ValueError, AttributeError):
            meta = {}
        for key, param in (("filament_weight", "FILAMENT_USED_G"), ("filament_used_mm", "FILAMENT_USED_MM")):
            vals = meta.get(key)
            if isinstance(vals, list) and vals and all(isinstance(v, (int, float)) for v in vals):
                script += f" {param}={json.dumps([float(v) for v in vals[:32]], **compact)}"
        # Il firmware U1 installato confronta sempre il diametro ugello
        # delle testine usate col file: senza -> "nozzle diameter
        # mismatch: f_0 != e_0.4" (U1 reale; il sorgente pubblico lo
        # controlla solo se passato).
        nozzles = meta.get("nozzle_diameter_list")
        if not (isinstance(nozzles, list) and nozzles):
            nozzles = [meta.get("nozzle_diameter") or 0.4]
        if all(isinstance(v, (int, float)) for v in nozzles):
            script += f" NOZZLE_DIAMETER_LIST={json.dumps([float(v) for v in nozzles[:32]], **compact)}"
        try:
            resp = await self._request(
                "POST", "/printer/gcode/script", json={"script": script},
                timeout=START_TIMEOUT_S)
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(f"start: errore di rete: {exc}") from exc
        self._check_ok(resp, "start")

    async def pause(self) -> None:
        await self._ensure_ready("pause")
        try:
            resp = await self._request("POST", "/printer/print/pause")
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(f"pause: errore di rete: {exc}") from exc
        self._check_ok(resp, "pause")

    async def resume(self) -> None:
        await self._ensure_ready("resume")
        try:
            resp = await self._request("POST", "/printer/print/resume")
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(f"resume: errore di rete: {exc}") from exc
        self._check_ok(resp, "resume")

    async def cancel(self) -> None:
        await self._ensure_ready("cancel")
        try:
            resp = await self._request("POST", "/printer/print/cancel")
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(f"cancel: errore di rete: {exc}") from exc
        self._check_ok(resp, "cancel")


def _status_from_objects(objects: dict) -> PrinterStatus:
    """Mappa result.status di /printer/objects/query (extruder, heater_bed,
    print_stats, virtual_sdcard)."""
    extruder = objects.get("extruder") or {}
    bed = objects.get("heater_bed") or {}
    stats = objects.get("print_stats") or {}
    sdcard = objects.get("virtual_sdcard") or {}
    raw_state = stats.get("state") or "standby"
    state = _STATE_MAP.get(raw_state, "idle")
    detail = stats.get("message") or None
    if state == "idle" and raw_state == "complete":
        detail = detail or "stampa completata"
    elif state == "idle" and raw_state == "heating":
        detail = detail or "riscaldamento in corso"
    elif state == "idle" and raw_state not in _STATE_MAP:
        detail = detail or f"stato non riconosciuto: {raw_state}"
    progress = sdcard.get("progress")
    progress = max(0.0, min(1.0, float(progress))) if progress is not None else None
    # Klipper non espone il tempo residuo: stima lineare da print_duration
    # e progress (come fanno Mainsail/Fluidd in modalita' "file").
    try:
        elapsed = float(stats.get("print_duration") or 0.0)
        remaining = (
            (elapsed / progress - elapsed) / 60.0
            if progress and elapsed > 0
            else None
        )
    except (TypeError, ValueError, ZeroDivisionError):
        remaining = None
    return make_status(
        True,
        state,
        progress=progress,
        file=stats.get("filename") or None,
        nozzle_temp=_first_temp(extruder.get("temperature")),
        bed_temp=_first_temp(bed.get("temperature")),
        time_remaining_min=remaining,
        detail=detail,
    )


def _first_temp(value) -> Optional[float]:
    """toolhead.nozzle_temp/bed_temp = [attuale, target]; accetta anche float."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, (list, tuple)) and value:
        try:
            return float(value[0])
        except (TypeError, ValueError):
            return None
    return None


def _basename(local_path: str) -> str:
    stripped = local_path.rstrip("/\\")
    name = stripped.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return name or local_path