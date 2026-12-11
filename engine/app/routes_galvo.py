"""API del cristallo K9 e dei laser galvo JCZ collegati via USB (2026-12-06)."""

from __future__ import annotations

import base64
import io
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel, Field

from .services.laser import crystal as C
from .services.laser import wavelengths as W
from .services.laser.galvo import session as S

router = APIRouter()


class CrystalIn(BaseModel):
    photo_b64: str
    machine_id: Optional[str] = None
    block: List[float] = Field(default_factory=lambda: [50.0, 80.0, 50.0])
    mode: str = "2d"
    width: Optional[float] = None
    pitch: float = 0.1
    layers: int = 1
    layer_gap: float = 0.3
    relief: float = 12.0
    subject: bool = True
    gamma: float = 1.0


class CrystalStartIn(CrystalIn):
    dwell_us: int = 80
    power: float = 60.0
    freq_khz: float = 30.0
    confirmations: List[str] = Field(default_factory=list)
    sim: bool = False


class FrameIn(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float
    seconds: float = 20.0


class ConnectIn(BaseModel):
    sim: bool = False


def _machine(mid: str) -> dict:
    from . import main as M

    if mid not in M.MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    m = M._effective_machine(mid)
    if not S.is_galvo(m):
        raise HTTPException(status_code=422, detail=f"{m['name']} non è un laser galvo con scheda JCZ")
    return m


def _job(body: CrystalIn) -> C.CrystalJob:
    raw = body.photo_b64.split(",", 1)[-1]
    try:
        img = Image.open(io.BytesIO(base64.b64decode(raw)))
        img.load()
    except Exception as exc:
        raise HTTPException(status_code=422, detail="foto non leggibile (serve PNG o JPEG)") from exc
    try:
        return C.build(img, tuple(body.block), mode=body.mode, width=body.width, pitch=body.pitch,
                       layers=body.layers, layer_gap=body.layer_gap, relief=body.relief,
                       subject=body.subject, gamma=body.gamma)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/laser/crystal/preview")
def crystal_preview(body: CrystalIn) -> dict:
    job = _job(body)
    out = {"summary": job.summary(),
           "front_png_b64": base64.b64encode(C.preview_png(job, "front")).decode("ascii"),
           "side_png_b64": base64.b64encode(C.preview_png(job, "side")).decode("ascii")}
    lay = job.layers()
    if len(lay) == 1:
        # messa a fuoco a mano: quanto abbassare la lente dalla faccia superiore
        out["manual_focus_mm"] = round(C.focus_mm(lay[0][0]), 2)
    if body.machine_id:
        from . import main as M

        if body.machine_id in M.MACHINES:
            m = M._effective_machine(body.machine_id)
            verdict, note = W.check("vetro", m)
            out["laser"] = {"family": W.family(m), "verdict": verdict,
                            "inside_ok": W.family(m) in ("uv", "verde"), "note": note}
            if S.is_galvo(m):
                out["blocked"] = S.job_checks(m, job, list(S.CHECKS))
    return out


@router.post("/api/laser/crystal/ply")
def crystal_ply(body: CrystalIn) -> Response:
    job = _job(body)
    return Response(content=C.to_ply(job), media_type="application/octet-stream", headers={
        "Content-Disposition": 'attachment; filename="orcaforge_cristallo.ply"'})


@router.get("/api/galvo/{machine_id}/state")
def galvo_state(machine_id: str) -> dict:
    return S.state(_machine(machine_id))


@router.post("/api/galvo/{machine_id}/connect")
def galvo_connect(machine_id: str, body: ConnectIn) -> dict:
    m = _machine(machine_id)
    try:
        from .services.laser import metal_color as MC   # lente verificata col quadrato di luce rossa

        S.open_session(m, sim=body.sim, fire=False, lens_mm=MC.get_lens(machine_id)["lens_mm"])
    except ImportError as exc:
        raise HTTPException(status_code=500, detail="manca il supporto USB (pyusb)") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"collegamento non riuscito: {exc}") from exc
    return S.state(m)


@router.post("/api/galvo/{machine_id}/disconnect")
def galvo_disconnect(machine_id: str) -> dict:
    m = _machine(machine_id)
    S.close(machine_id)
    return S.state(m)


@router.post("/api/galvo/{machine_id}/frame")
def galvo_frame(machine_id: str, body: FrameIn) -> dict:
    m = _machine(machine_id)
    try:
        S.frame(machine_id, S.rect(body.x0, body.y0, body.x1, body.y1), body.seconds)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return S.state(m)


@router.post("/api/galvo/{machine_id}/stop")
def galvo_stop(machine_id: str) -> dict:
    m = _machine(machine_id)
    S.stop(machine_id)
    return S.state(m)


@router.post("/api/galvo/{machine_id}/crystal/start")
def galvo_crystal_start(machine_id: str, body: CrystalStartIn) -> dict:
    m = _machine(machine_id)
    job = _job(body)
    why = S.job_checks(m, job, body.confirmations)
    if why:
        raise HTTPException(status_code=422, detail=" ".join(why))
    try:
        S.open_session(m, sim=body.sim, fire=True)
        S.run_job(m, job, body.dwell_us, body.power, body.freq_khz)
    except Exception as exc:
        S.close(machine_id)
        raise HTTPException(status_code=502, detail=f"lavoro non partito: {exc}") from exc
    return S.state(m)
