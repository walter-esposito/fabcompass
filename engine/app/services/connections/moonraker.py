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
  (lista vuota, /webcam/ -> 502).
- POST /printer/print/{pause|resume|cancel|start}: API printer di
  Moonraker; start accetta body JSON {"filename": ...}.
- POST /server/files/upload: rotta di upload dell'API *server* di
  Moonraker — l'API printer (/printer/*) non espone upload; i file
  vivono nel namespace /server/files/* (fonte: webapi di Moonraker).
  Multipart con campo "file" (contenuto) + campo form "filepath"
  (cartella di destinazione, "/" = root della stampante).
"""

from __future__ import annotations

from typing import Optional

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

# Stati print_stats di Klipper -> stato OrcaForge.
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
        self._snapshot_url: Optional[str] = None  # cache dopo la discovery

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
            msg = resp.json().get("message")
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
            return make_status(False, "offline", detail=self._not_ready_detail(data))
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

    async def _discover_snapshot_url(self) -> str:
        """URL assoluto dello snapshot della prima webcam abilitata."""
        try:
            resp = await self._request("GET", "/server/webcams/list")
            webcams = (resp.json().get("result") or {}).get("webcams") or []
        except (httpx.HTTPError, ValueError, AttributeError):
            webcams = []
        path = DEFAULT_SNAPSHOT_PATH
        for cam in webcams:
            if isinstance(cam, dict) and cam.get("enabled", True):
                path = cam.get("snapshot_url") or path
                break
        if path.startswith(("http://", "https://")):
            return path
        # relativo al web server della stampante (porta 80), non a Moonraker
        return f"http://{self._host}{path if path.startswith('/') else '/' + path}"

    async def camera_snapshot(self) -> bytes:
        if self._snapshot_url is None:
            self._snapshot_url = await self._discover_snapshot_url()
        url = self._snapshot_url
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
            )
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(f"upload_file: errore di rete: {exc}") from exc
        self._check_ok(resp, "upload_file")
        return name

    async def start(self, file: str, ams_slot: Optional[int] = None) -> None:
        await self._ensure_ready("start")
        try:
            resp = await self._request(
                "POST", "/printer/print/start", json={"filename": file}
            )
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