"""Client OctoPrint via REST API (documentata: docs.octoprint.org/en/master/api).

Autenticazione: header X-Api-Key con una chiave creata dall'utente in
OctoPrint (Impostazioni -> Application Keys, oppure la chiave globale).

- GET  /api/printer -> {temperature: {tool0: {actual, target}, bed: {...}},
  state: {text, flags: {operational, printing, paused, pausing,
  cancelling, error, ready}}}; 409 se la stampante non e' collegata.
- GET  /api/job -> {job: {file: {name}}, progress: {completion (%),
  printTimeLeft (s)}, state}.
- POST /api/files/local  multipart "file" (+ select/print false): upload.
- POST /api/files/local/{name}  {"command": "select", "print": true}.
- POST /api/job  {"command": "pause", "action": "pause"|"resume"} |
  {"command": "cancel"}.
- GET  /api/settings -> webcam.snapshotUrl (relativo o assoluto; default
  /webcam/?action=snapshot di OctoPi).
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
TIMEOUT_S = 4.0
UPLOAD_TIMEOUT_S = 300.0
DEFAULT_SNAPSHOT = "/webcam/?action=snapshot"


def _why(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "nessuna risposta (OctoPrint spento, IP sbagliato o rete diversa)"
    if isinstance(exc, httpx.ConnectError):
        return "connessione rifiutata o host non trovato"
    return str(exc) or exc.__class__.__name__


class OctoPrintClient(PrinterConnection):
    """Connessione OctoPrint su host:port (default 80, OctoPi)."""

    DEFAULT_PORT = DEFAULT_PORT

    def __init__(
        self,
        host: str,
        api_key: str,
        port: int = DEFAULT_PORT,
        *,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        if not host or not api_key:
            raise NotConfiguredError("octoprint: servono host e chiave API")
        self._host = host
        self._port = int(port or DEFAULT_PORT)
        self._headers = {"X-Api-Key": api_key}
        self._client = client
        self._snapshot_url: Optional[str] = None

    def _base_url(self) -> str:
        return f"http://{self._host}" + ("" if self._port == 80 else f":{self._port}")

    async def _request(self, method: str, path: str, *, timeout: float = TIMEOUT_S,
                       **kwargs) -> httpx.Response:
        headers = {**self._headers, **kwargs.pop("headers", {})}
        try:
            if self._client is not None:
                return await self._client.request(method, path, headers=headers, **kwargs)
            async with httpx.AsyncClient(base_url=self._base_url(), timeout=timeout) as http:
                return await http.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(
                f"OctoPrint {self._host} irraggiungibile: {_why(exc)}"
            ) from exc

    @staticmethod
    def _check_ok(resp: httpx.Response, context: str) -> None:
        if resp.status_code < 400:
            return
        if resp.status_code in (401, 403):
            raise PrinterOfflineError(
                f"{context}: chiave API OctoPrint non valida (creala in OctoPrint: "
                "Impostazioni -> Application Keys)")
        try:
            msg = resp.json().get("error")
        except (ValueError, AttributeError):
            msg = (resp.text or "").strip()[:120] or None
        if resp.status_code == 409:
            msg = msg or "stampante non collegata a OctoPrint o occupata"
        raise PrinterOfflineError(f"{context}: HTTP {resp.status_code}" + (f": {msg}" if msg else ""))

    async def _printer(self) -> dict:
        resp = await self._request("GET", "/api/printer")
        self._check_ok(resp, "OctoPrint")
        try:
            return resp.json() or {}
        except ValueError as exc:
            raise PrinterOfflineError("OctoPrint: risposta non valida") from exc

    # ------------------------------------------------------------- pubblico

    async def health(self) -> bool:
        try:
            await self._printer()
            return True
        except Exception:
            return False

    async def check(self) -> None:
        await self._printer()

    async def get_status(self) -> PrinterStatus:
        try:
            printer = await self._printer()
        except PrinterOfflineError as exc:
            return make_status(False, "offline", detail=str(exc))
        flags = ((printer.get("state") or {}).get("flags")) or {}
        temps = printer.get("temperature") or {}
        if flags.get("error"):
            state = "error"
        elif flags.get("cancelling"):
            state = "cancelling"
        elif flags.get("paused") or flags.get("pausing"):
            state = "paused"
        elif flags.get("printing"):
            state = "printing"
        else:
            state = "idle"
        progress = remaining = file_name = None
        try:
            jr = await self._request("GET", "/api/job")
            if jr.status_code == 200:
                job = jr.json() or {}
                prog = job.get("progress") or {}
                if isinstance(prog.get("completion"), (int, float)):
                    progress = float(prog["completion"]) / 100.0
                if isinstance(prog.get("printTimeLeft"), (int, float)):
                    remaining = float(prog["printTimeLeft"]) / 60.0
                file_name = ((job.get("job") or {}).get("file") or {}).get("name")
        except (PrinterOfflineError, ValueError):
            pass
        return make_status(
            True, state,
            progress=progress if state in ("printing", "paused") else None,
            file=file_name if state in ("printing", "paused") else None,
            nozzle_temp=(temps.get("tool0") or {}).get("actual"),
            bed_temp=(temps.get("bed") or {}).get("actual"),
            time_remaining_min=remaining if state in ("printing", "paused") else None,
            detail=(printer.get("state") or {}).get("text") if state == "error" else None,
        )

    async def upload_file(self, local_path: str, remote_name: Optional[str] = None) -> str:
        name = remote_name or Path(local_path).name
        with open(local_path, "rb") as fh:
            resp = await self._request(
                "POST", "/api/files/local", timeout=UPLOAD_TIMEOUT_S,
                files={"file": (name, fh, "application/octet-stream")},
                data={"select": "false", "print": "false"})
        self._check_ok(resp, "OctoPrint upload")
        return name

    async def start(self, file: str, ams_slot: Optional[int] = None,
                    mapping: Optional[List[Optional[int]]] = None,
                    prepare: Optional[dict] = None) -> None:
        resp = await self._request("POST", f"/api/files/local/{quote(file)}",
                                   json={"command": "select", "print": True})
        self._check_ok(resp, "OctoPrint avvio")

    async def _job(self, body: dict, context: str) -> None:
        resp = await self._request("POST", "/api/job", json=body)
        self._check_ok(resp, context)

    async def pause(self) -> None:
        await self._job({"command": "pause", "action": "pause"}, "OctoPrint pausa")

    async def resume(self) -> None:
        await self._job({"command": "pause", "action": "resume"}, "OctoPrint ripresa")

    async def cancel(self) -> None:
        await self._job({"command": "cancel"}, "OctoPrint annullamento")

    async def _snapshot(self) -> str:
        if self._snapshot_url is None:
            url = DEFAULT_SNAPSHOT
            try:
                resp = await self._request("GET", "/api/settings")
                if resp.status_code == 200:
                    url = ((resp.json() or {}).get("webcam") or {}).get("snapshotUrl") or url
            except (PrinterOfflineError, ValueError):
                pass
            self._snapshot_url = url
        url = self._snapshot_url
        if url.startswith(("http://", "https://")):
            return url
        return f"http://{self._host}{url if url.startswith('/') else '/' + url}"

    async def camera_snapshot(self, camera: Optional[str] = None) -> bytes:
        url = await self._snapshot()
        try:
            if self._client is not None:
                resp = await self._client.get(url)
            else:
                async with httpx.AsyncClient(timeout=TIMEOUT_S) as http:
                    resp = await http.get(url)
        except httpx.HTTPError as exc:
            raise PrinterOfflineError(f"webcam OctoPrint irraggiungibile: {exc}") from exc
        if resp.status_code >= 400 or not resp.content:
            raise PrinterOfflineError(
                f"webcam OctoPrint: HTTP {resp.status_code} (è collegata e attiva in OctoPrint?)")
        return resp.content
