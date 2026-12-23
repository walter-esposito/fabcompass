"""API della modalita' server e dell'accesso dal telefono (2026-12-23)."""

from __future__ import annotations

import io
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from .services import server_mode as S

router = APIRouter()


class SwitchIn(BaseModel):
    on: bool


def _remote(request: Request) -> bool:
    return S.is_remote(dict(request.scope.get("headers") or []))


def local_only(request: Request) -> None:
    """Solo dalla pagina aperta su questo PC: dal telefono non ci si puo'
    chiudere fuori, e un sito qualsiasi non puo' aprire l'accesso."""
    origin = request.headers.get("origin") or ""
    if _remote(request) or (origin and not re.match(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$", origin)):
        raise HTTPException(status_code=403, detail="Si può cambiare solo dal PC dove gira FabCompass.")


def require_presence(request: Request) -> None:
    """Per le rotte in cui il percorso non basta a capire se una macchina si
    muove: dal telefono serve la conferma (vedi server_mode.needs_presence)."""
    if S.presence_missing(dict(request.scope.get("headers") or [])):
        raise HTTPException(status_code=428, detail=S.PRESENCE_TEXT)


def _payload(request: Request) -> dict:
    remote = _remote(request)
    return {"supported": S.supported(), "enabled": bool(S.load().get("enabled")),
            "remote": remote, "tailscale": S.tailscale_status()}


def _http(exc: S.ServerError) -> HTTPException:
    return HTTPException(status_code=409, detail={"text": str(exc), "url": exc.url})


@router.get("/api/server")
def server_status(request: Request) -> dict:
    return _payload(request)


@router.post("/api/server/mode")
def server_mode(body: SwitchIn, request: Request) -> dict:
    local_only(request)
    try:
        S.set_enabled(body.on)
    except S.ServerError as exc:
        raise _http(exc) from exc
    return _payload(request)


@router.post("/api/server/phone")
def server_phone(body: SwitchIn, request: Request) -> dict:
    local_only(request)
    try:
        S.remote_on() if body.on else S.remote_off()
    except S.ServerError as exc:
        raise _http(exc) from exc
    return _payload(request)


@router.get("/api/server/qr.svg")
def server_qr() -> Response:
    url = S.tailscale_status()["url"]
    if not url:
        raise HTTPException(status_code=404, detail="accesso dal telefono non attivo")
    import segno
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=6, border=3, dark="#000", light="#fff")
    return Response(content=buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})
