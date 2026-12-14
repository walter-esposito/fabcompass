"""Client PrusaLink (Prusa MK4/MK4S, Core One, XL, Mini, MK3.9) via HTTP.

API ufficiale e documentata (OpenAPI di Prusa-Link-Web, spec/openapi.yaml),
autenticazione HTTP Digest: utente "maker" e la password mostrata dalla
stampante (Impostazioni -> Rete -> PrusaLink).

- GET  /api/v1/status  -> {printer: {state, temp_nozzle, target_nozzle,
  temp_bed, target_bed}, job?: {id, progress (%), time_remaining (s)}}
  state: IDLE | BUSY | PRINTING | PAUSED | FINISHED | STOPPED | ERROR |
  ATTENTION | READY.
- GET  /api/v1/job     -> lavoro corrente (file.display_name), 204 se nessuno.
- GET  /api/v1/storage -> storage_list [{type, path, available, read_only}].
- PUT  /api/v1/files/{storage}/{name}  corpo = G-code (octet-stream),
  header Overwrite: ?1 (upload, senza avviare).
- POST /api/v1/files/{storage}/{name}  -> avvia la stampa (204).
- PUT  /api/v1/job/{id}/pause | /resume ; DELETE /api/v1/job/{id} -> stop.
- GET  /api/v1/cameras/snap -> PNG della fotocamera predefinita (204 se
  non ce n'e').
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional
from urllib.parse import quote

import httpx

from .base import (
    NotConfiguredError,
    PrinterConnection,
    PrinterOfflineError,
    PrinterStatus,
    make_status,
)

DEFAULT_PORT = 80
DEFAULT_USER = "maker"
TIMEOUT_S = 4.0
UPLOAD_TIMEOUT_S = 300.0

_STATE_MAP = {
    "IDLE": "idle",
    "READY": "idle",
    "FINISHED": "idle",
    "STOPPED": "idle",
    "BUSY": "idle",
    "PRINTING": "printing",
    "PAUSED": "paused",
    "ATTENTION": "paused",  # serve un intervento sul display
    "ERROR": "error",
}


def _why(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "nessuna risposta (stampante spenta, IP sbagliato o rete diversa)"
    if isinstance(exc, httpx.ConnectError):
        return "connessione rifiutata o host non trovato"
    return str(exc) or exc.__class__.__name__


class PrusaLinkClient(PrinterConnection):
    """Connessione PrusaLink su host:port (default 80)."""

    DEFAULT_PORT = DEFAULT_PORT

    def __init__(
        self,
        host: str,
        password: str,
        port: int = DEFAULT_PORT,
        username: str = DEFAULT_USER,
        *,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        if not host or not password:
            raise NotConfiguredError("prusalink: servono host e password")
        self._host = host
        self._port = int(port or DEFAULT_PORT)
        self._auth = httpx.DigestAuth(username or DEFAULT_USER, password)
        self._client = client  # iniettabile per test (httpx.MockTransport)
        self._storage: Optional[str] = None

    def _base_url(self) -> str:
        return f"http://{self._host}" + ("" if self._port == 80 else f":{self._port}")

    async def _request(self, method: str, path: str, *, timeout: float = TIMEOUT_S,
                       **kwargs) -> httpx.Response:
        try:
            if self._client is not None:
                return await self._client.request(method, path, auth=self._auth, **kwargs)
            async with httpx.AsyncClient(base_url=self._base_url(), timeout=timeout) as http:
                return await http.request(method, path, auth=self._auth, **kwargs)
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(
                f"PrusaLink {self._host} irraggiungibile: {_why(exc)}"
            ) from exc

    @staticmethod
    def _check_ok(resp: httpx.Response, context: str) -> None:
        if resp.status_code < 400:
            return
        if resp.status_code == 401:
            raise PrinterOfflineError(
                f"{context}: password PrusaLink errata (la trovi sul display: "
                "Impostazioni -> Rete -> PrusaLink)")
        if resp.status_code == 409:
            raise PrinterOfflineError(f"{context}: la stampante è occupata o non pronta (HTTP 409)")
        try:
            msg = resp.json().get("message") or resp.json().get("title")
        except (ValueError, AttributeError):
            msg = (resp.text or "").strip()[:120] or None
        raise PrinterOfflineError(f"{context}: HTTP {resp.status_code}" + (f": {msg}" if msg else ""))

    async def _status(self) -> dict:
        resp = await self._request("GET", "/api/v1/status")
        self._check_ok(resp, "PrusaLink")
        try:
            data = resp.json()
        except ValueError as exc:
            raise PrinterOfflineError("PrusaLink: risposta non valida") from exc
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------- pubblico

    async def health(self) -> bool:
        try:
            await self._status()
            return True
        except Exception:
            return False

    async def check(self) -> None:
        await self._status()

    async def get_status(self) -> PrinterStatus:
        try:
            data = await self._status()
        except PrinterOfflineError as exc:
            return make_status(False, "offline", detail=str(exc))
        printer = data.get("printer") or {}
        job = data.get("job") or {}
        raw = str(printer.get("state") or "").upper()
        state = _STATE_MAP.get(raw, "idle")
        progress = job.get("progress")
        remaining = job.get("time_remaining")
        file_name = None
        if state in ("printing", "paused"):
            try:
                jr = await self._request("GET", "/api/v1/job")
                if jr.status_code == 200:
                    f = (jr.json() or {}).get("file") or {}
                    file_name = f.get("display_name") or f.get("name")
            except (PrinterOfflineError, ValueError):
                pass
        return make_status(
            True,
            state,
            progress=(float(progress) / 100.0) if isinstance(progress, (int, float)) else None,
            file=file_name,
            nozzle_temp=printer.get("temp_nozzle"),
            bed_temp=printer.get("temp_bed"),
            time_remaining_min=(float(remaining) / 60.0) if isinstance(remaining, (int, float)) else None,
            detail="serve un intervento sul display" if raw == "ATTENTION" else None,
        )

    async def _storage_path(self) -> str:
        """Prima memoria scrivibile (MK4/Core One: "usb", Mini: "local")."""
        if self._storage:
            return self._storage
        resp = await self._request("GET", "/api/v1/storage")
        self._check_ok(resp, "PrusaLink storage")
        try:
            items = resp.json().get("storage_list") or []
        except (ValueError, AttributeError):
            items = []
        for it in items:
            if isinstance(it, dict) and it.get("available") and not it.get("read_only") and it.get("path"):
                self._storage = str(it["path"]).strip("/")
                return self._storage
        raise PrinterOfflineError(
            "PrusaLink: nessuna memoria disponibile (inserisci la chiavetta USB nella stampante)")

    def _file_url(self, storage: str, name: str) -> str:
        return f"/api/v1/files/{quote(storage)}/{quote(name)}"

    async def upload_file(self, local_path: str, remote_name: Optional[str] = None) -> str:
        name = remote_name or Path(local_path).name
        storage = await self._storage_path()
        data = Path(local_path).read_bytes()
        resp = await self._request(
            "PUT", self._file_url(storage, name), timeout=UPLOAD_TIMEOUT_S, content=data,
            headers={"Content-Type": "application/octet-stream", "Overwrite": "?1",
                     "Print-After-Upload": "?0"})
        self._check_ok(resp, "PrusaLink upload")
        return name

    async def start(self, file: str, ams_slot: Optional[int] = None,
                    mapping: Optional[List[Optional[int]]] = None,
                    prepare: Optional[dict] = None) -> None:
        storage = await self._storage_path()
        resp = await self._request("POST", self._file_url(storage, file))
        self._check_ok(resp, "PrusaLink avvio")

    async def _job_id(self) -> int:
        data = await self._status()
        job_id = (data.get("job") or {}).get("id")
        if job_id is None:
            raise PrinterOfflineError("PrusaLink: nessuna stampa in corso")
        return int(job_id)

    async def pause(self) -> None:
        resp = await self._request("PUT", f"/api/v1/job/{await self._job_id()}/pause")
        self._check_ok(resp, "PrusaLink pausa")

    async def resume(self) -> None:
        resp = await self._request("PUT", f"/api/v1/job/{await self._job_id()}/resume")
        self._check_ok(resp, "PrusaLink ripresa")

    async def cancel(self) -> None:
        resp = await self._request("DELETE", f"/api/v1/job/{await self._job_id()}")
        self._check_ok(resp, "PrusaLink stop")

    async def camera_snapshot(self, camera: Optional[str] = None) -> bytes:
        resp = await self._request("GET", "/api/v1/cameras/snap")
        if resp.status_code == 204 or resp.status_code == 404:
            raise PrinterOfflineError(
                "nessuna fotocamera collegata a PrusaLink (si configura dal display o da Prusa Connect)")
        self._check_ok(resp, "PrusaLink fotocamera")
        return resp.content
