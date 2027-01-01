"""API degli avvisi e delle notifiche sul telefono (2027-01-01)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .services import failure_watch as fwatch, notify as N

router = APIRouter()


def _same_page(request: Request) -> None:
    """Solo dalla pagina di FabCompass: un sito qualsiasi aperto sul PC non
    deve poter registrare un suo telefono e leggere gli avvisi."""
    origin = request.headers.get("origin")
    if not origin:
        return
    host = (urlsplit(origin).hostname or "").lower()
    asked = {(urlsplit("//" + (request.headers.get(h) or "")).hostname or "").lower() for h in ("host", "x-forwarded-host")}
    if host not in asked and host not in ("127.0.0.1", "localhost", "tauri.localhost"):
        raise HTTPException(status_code=403, detail="Si può fare solo dalla pagina di FabCompass.")


def _device_name(ua: str) -> str:
    for pat, name in ((r"iPhone", "iPhone"), (r"iPad", "iPad"), (r"Android", "Android"), (r"Windows", "PC Windows"),
                      (r"Macintosh", "Mac"), (r"Linux", "PC Linux")):
        if re.search(pat, ua):
            return name
    return "Browser"


class _Keys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=60)


class _Sub(BaseModel):
    endpoint: str = Field(max_length=2000)
    keys: _Keys
    lang: str = "it"


class _Kind(BaseModel):
    kind: str
    on: bool


class _Watch(BaseModel):
    on: bool
    pause: bool = False


def _info() -> dict:
    watching = {}
    for mid in N.info()["watch"]:
        w = fwatch.current(mid)
        if w:
            watching[mid] = w.info()
    return {**N.info(), "model": fwatch.download_state(), "watching": watching}


@router.get("/api/notify")
def notify_info() -> dict:
    return _info()


@router.post("/api/notify/devices")
def notify_subscribe(body: _Sub, request: Request) -> dict:
    _same_page(request)
    try:
        did = N.subscribe(body.endpoint, body.keys.p256dh, body.keys.auth,
                          _device_name(request.headers.get("user-agent") or ""), "en" if body.lang == "en" else "it")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"id": did}


@router.delete("/api/notify/devices/{device_id}")
def notify_unsubscribe(device_id: str, request: Request) -> dict:
    _same_page(request)
    N.unsubscribe(device_id)
    return _info()


@router.post("/api/notify/devices/{device_id}/test")
def notify_test(device_id: str, request: Request) -> dict:
    _same_page(request)
    return {"error": N.test(device_id)}


@router.post("/api/notify/kinds")
def notify_kind(body: _Kind, request: Request) -> dict:
    _same_page(request)
    if body.kind not in N.KINDS:
        raise HTTPException(status_code=422, detail="tipo di avviso sconosciuto")
    N.set_kind(body.kind, body.on)
    return _info()


@router.post("/api/notify/watch/{machine_id}")
def notify_watch(machine_id: str, body: _Watch, request: Request) -> dict:
    _same_page(request)
    N.set_watch(machine_id, body.on, body.pause)
    return _info()


@router.delete("/api/notify/events")
def notify_clear(request: Request) -> dict:
    _same_page(request)
    N.clear_events()
    return _info()
