"""API dei colori sul metallo (2026-12-11, laser/metal_color.py).

- laser a fibra MOPA (B4): file per LightBurn/EZCAD oppure invio diretto
  via USB dopo la verifica della lente con la luce rossa;
- laser a diodo potenti (da 20 W): colori per ricottura dell'inox, lavoro
  G-code normale. Le macchine che cambiano modulo dicono la testa montata;
- prova del fuoco «a rampa» per tutti i laser (anche quelli che non
  colorano il metallo).
"""

from __future__ import annotations

import asyncio
import base64
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .services.laser import galvo_photo as GP
from .services.laser import metal_color as MC
from .services.laser.galvo import session as S

router = APIRouter()


def _any_laser(mid: str) -> dict:
    from . import main as M

    if mid not in M.MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    m = M._effective_machine(mid)
    if m.get("process") != "laser":
        raise HTTPException(status_code=404, detail=f"{m['name']} non è un laser")
    return m


def _machine(mid: str, head: Optional[str] = None):
    """(macchina, testa) per i colori: rifiuta chi non colora il metallo."""
    m = _any_laser(mid)
    try:
        h = MC.head_of(m, head)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not h["kind"]:
        why = h["why"] or ""
        raise HTTPException(status_code=422, detail=f"{m['name']} ({h['name']}) non colora i metalli. {why}")
    return m, h


class GridIn(BaseModel):
    machine_id: str
    head: Optional[str] = None
    grid: Dict[str, Any] = Field(default_factory=dict)


class PaletteIn(BaseModel):
    machine_id: str
    head: Optional[str] = None
    grid: Optional[Dict[str, Any]] = None
    colors: List[Dict[str, Any]] = Field(default_factory=list)


class ImageIn(BaseModel):
    machine_id: str
    head: Optional[str] = None
    image_b64: str
    width: float = 40.0
    colors: List[Dict[str, Any]]
    clean: float = 0.3


class WorkIn(BaseModel):
    """Un lavoro: la griglia di prova, l'immagine o la prova del fuoco."""
    machine_id: str
    head: Optional[str] = None
    what: str = "grid"                 # grid | image | fuoco | photo (foto sul galvo)
    grid: Dict[str, Any] = Field(default_factory=dict)
    image_b64: str = ""
    width: float = 40.0
    colors: List[Dict[str, Any]] = Field(default_factory=list)
    clean: float = 0.3
    length: float = 100.0              # prova del fuoco
    # foto incisa sul galvo a fibra (galvo_photo)
    material: str = "inox"
    dither: str = "puntini"
    detail: str = "normale"
    brightness: float = 0.0
    contrast: float = 10.0
    negative: bool = False
    background: str = "tieni"
    params: Dict[str, Any] = Field(default_factory=dict)


class GalvoStartIn(WorkIn):
    confirmations: List[str] = Field(default_factory=list)
    sim: bool = False


class LensIn(BaseModel):
    machine_id: str
    measured: float = 0.0
    lens_mm: float = 0.0


def _err(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


def _kind(m: dict, h: dict) -> str:
    return h["kind"] or ("mopa" if MC.mopa_machine(m) else "diodo")


@router.get("/api/laser/metalcolor/machines")
async def mc_machines() -> dict:
    """Tutti i laser, con le teste e se colorano il metallo: chi non lo fa
    vede il perche' (e puo' comunque usare la prova del fuoco)."""
    from . import main as M
    out = []
    for mid in M._machine_ids_mine_first():
        m = M._effective_machine(mid)
        if m.get("process") != "laser":
            continue
        g = S.is_galvo(m)
        # galvo: niente G-code; direct: FabCompass lo comanda (scheda JCZ)
        out.append({"id": mid, "name": m["name"], "galvo": S.is_any_galvo(m), "direct": g,
                    "heads": MC.heads(m),
                    "can_color": MC.can_color(m), "lens": MC.get_lens(mid) if g else None,
                    "lens_profile": S.galvo_conf(m)["lens_mm"] if g else None})
    return {"machines": out, "materials": MC.MATERIALS, "default_grid": MC.DEFAULT_GRID,
            "default_diode_grid": MC.DEFAULT_DIODE_GRID, "min_diode_w": MC.MIN_DIODE_W,
            "checks": list(S.COLOR_CHECKS), "lens_square": S.LENS_SQUARE}


@router.get("/api/laser/metalcolor/palette")
async def mc_palette(machine_id: str = Query(...), head: Optional[str] = None) -> dict:
    m, h = _machine(machine_id, head)
    return MC.get_palette(MC.key(m, h["id"]), h["kind"])


@router.put("/api/laser/metalcolor/palette")
async def mc_palette_save(body: PaletteIn) -> dict:
    m, h = _machine(body.machine_id, body.head)
    try:
        return MC.save_palette(MC.key(m, h["id"]), body.grid, body.colors, h["kind"])
    except ValueError as exc:
        raise _err(exc) from exc


def _grid(grid: Dict[str, Any], kind: str):
    g = MC.check_grid(grid, kind)
    cv, layers = MC.grid_layers(g)
    return g, cv, layers


@router.post("/api/laser/metalcolor/grid")
async def mc_grid(body: GridIn) -> dict:
    _m, h = _machine(body.machine_id, body.head)
    try:
        g, cv, layers = await asyncio.to_thread(_grid, body.grid, h["kind"])
    except ValueError as exc:
        raise _err(exc) from exc
    return {"grid": g, "cells": MC.grid_cells(g), "size": [round(cv.w, 1), round(cv.h, 1)],
            "seconds": round(MC.seconds(layers)), "time": MC.fmt_time(MC.seconds(layers)),
            "preview_png": MC.png_b64(MC.grid_preview(cv, layers))}


@router.post("/api/laser/metalcolor/grid.zip")
async def mc_grid_zip(body: GridIn) -> Response:
    _m, h = _machine(body.machine_id, body.head)
    try:
        g, cv, layers = await asyncio.to_thread(_grid, body.grid, h["kind"])
        data = await asyncio.to_thread(MC.build_zip, cv, layers, MC.grid_preview(cv, layers), "griglia di prova")
    except ValueError as exc:
        raise _err(exc) from exc
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="griglia_colori_metallo.zip"'})


def _image(image_b64: str, width: float, colors, clean: float, kind: str):
    raw = image_b64.split(",", 1)[-1]
    try:
        data = base64.b64decode(raw)
    except ValueError as exc:
        raise ValueError("immagine non leggibile") from exc
    return MC.image_layers(data, float(width), colors, clean=float(clean), kind=kind)


@router.post("/api/laser/metalcolor/preview")
async def mc_preview(body: ImageIn) -> dict:
    _m, h = _machine(body.machine_id, body.head)
    try:
        cv, layers, prev = await asyncio.to_thread(_image, body.image_b64, body.width, body.colors,
                                                   body.clean, h["kind"])
    except ValueError as exc:
        raise _err(exc) from exc
    s = MC.seconds(layers)
    return {"size": [round(cv.w, 1), round(cv.h, 1)], "layers": MC.table(layers),
            "seconds": round(s), "time": MC.fmt_time(s), "preview_png": MC.png_b64(prev)}


@router.post("/api/laser/metalcolor/image.zip")
async def mc_image_zip(body: ImageIn) -> Response:
    _m, h = _machine(body.machine_id, body.head)
    try:
        cv, layers, prev = await asyncio.to_thread(_image, body.image_b64, body.width, body.colors,
                                                   body.clean, h["kind"])
        data = await asyncio.to_thread(MC.build_zip, cv, layers, prev, "immagine a colori")
    except ValueError as exc:
        raise _err(exc) from exc
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="colori_metallo.zip"'})


# ---------------------------------------------------------------- lavori

def _work(body: WorkIn, m: dict):
    """(tela, livelli, nome) del lavoro chiesto."""
    if body.what == "photo":
        cv, layers, _p, _n = _photo(body, m)
        return cv, layers, "foto_galvo"
    if body.what == "fuoco":
        h = MC.head_of(m, body.head)
        cv, layers = MC.focus_ramp(float(body.length), _kind(m, h))
        return cv, layers, "prova_fuoco"
    _m, h = _machine(m["id"], body.head)
    if body.what == "grid":
        _g, cv, layers = _grid(body.grid, h["kind"])
        return cv, layers, "griglia_colori"
    if body.what == "image":
        cv, layers, _p = _image(body.image_b64, body.width, body.colors, body.clean, h["kind"])
        return cv, layers, "colori_metallo"
    raise ValueError("lavoro: grid, image, fuoco o photo")


def _photo(body: WorkIn, m: dict):
    try:
        data = base64.b64decode(body.image_b64 or "", validate=False)
    except Exception:
        raise ValueError("Foto non leggibile.") from None
    if not data:
        raise ValueError("Carica una foto.")
    return GP.photo_layers(data, float(body.width), body.material, GP.source_of(m) or "",
                           body.dither, body.detail, float(body.brightness), float(body.contrast),
                           bool(body.negative), body.background, body.params)


@router.get("/api/laser/galvophoto/info")
async def gp_info() -> dict:
    """Laser galvo per la foto: quelli a fibra con scheda JCZ si comandano
    da FabCompass; gli altri (UV, schede BSL) hanno il loro perche'."""
    from . import main as M
    out = []
    for mid in M._machine_ids_mine_first():
        m = M._effective_machine(mid)
        if m.get("process") != "laser" or not S.is_any_galvo(m):
            continue
        src = GP.source_of(m)
        why = None
        if src is None:
            why = ("Questo laser non è a fibra: le foto sui metalli e sull'ardesia si fanno con i galvo "
                   "a fibra. Per il cristallo usa la scheda «Cristallo».")
        elif not S.is_galvo(m):
            why = "Questo laser ha una scheda che FabCompass non comanda: usa il suo programma."
        out.append({"id": mid, "name": m["name"], "galvo": True, "direct": S.is_galvo(m),
                    "source": src, "why": why, "heads": MC.heads(m), "can_color": MC.can_color(m),
                    "lens": MC.get_lens(mid) if S.is_galvo(m) else None,
                    "lens_profile": S.galvo_conf(m)["lens_mm"]})
    return {"machines": out, "materials": {s: GP.materials(s) for s in ("mopa", "fiber")},
            "details": GP.DETAILS}


@router.post("/api/laser/galvophoto/preview")
async def gp_preview(body: WorkIn) -> dict:
    m = _any_laser(body.machine_id)
    try:
        cv, layers, rgb, notes = await asyncio.to_thread(_photo, body, m)
        secs = await asyncio.to_thread(GP.seconds, cv, layers)
        png = await asyncio.to_thread(GP.preview_png, rgb)
    except ValueError as exc:
        raise _err(exc) from exc
    p = layers[0][2]
    return {"preview_png": png, "size": [round(cv.w, 1), round(cv.h, 1)], "time": MC.fmt_time(secs),
            "seconds": round(secs), "params": p, "notes": notes}


@router.post("/api/laser/metalcolor/focus.zip")
async def mc_focus_zip(body: WorkIn) -> Response:
    """La prova del fuoco come file (SVG per LightBurn/EZCAD)."""
    m = _any_laser(body.machine_id)
    try:
        cv, layers, _n = await asyncio.to_thread(_work, body.model_copy(update={"what": "fuoco"}), m)
        data = await asyncio.to_thread(MC.build_zip, cv, layers, None, "prova del fuoco")
    except ValueError as exc:
        raise _err(exc) from exc
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="prova_fuoco.zip"'})


@router.post("/api/laser/metalcolor/job")
async def mc_job(body: WorkIn) -> dict:
    """Laser a diodo (G-code): crea un lavoro pronto da mandare come gli
    altri (riquadro, invio; pausa e stop li fa l'utente)."""
    from . import main as M
    from .services.laser import raster as laser_raster

    m = _any_laser(body.machine_id)
    if S.is_galvo(m):
        raise HTTPException(status_code=422, detail="Il laser galvo non usa il G-code: usa l'invio diretto.")
    machine = M._laser_machine(body.machine_id)
    try:
        cv, layers, name = await asyncio.to_thread(_work, body, m)
        prog = await asyncio.to_thread(MC.diode_program, cv, layers)
        gcode, minutes = await asyncio.to_thread(laser_raster.program_gcode, prog, machine.model_dump())
    except ValueError as exc:
        raise _err(exc) from exc
    job_id = uuid.uuid4().hex[:8]
    png = M.DESIGNS_DIR / f"laser_{name}_{job_id}.png"
    await asyncio.to_thread(png.write_bytes, laser_raster.program_png(prog))
    gfile = M.GCODE_DIR / f"{job_id}.nc"
    await asyncio.to_thread(gfile.write_text, gcode, "utf-8")
    preview = laser_raster.program_preview(prog, machine.id)
    preview["est_time_min"] = round(minutes, 1)
    job = M.Job(id=job_id, name=f"{name}_{job_id}", process=M.Process.LASER, design_file=str(png),
                machine_id=machine.id, status=M.JobStatus.READY, created=M._now(),
                gcode_path=str(gfile), preview=preview)
    M._JOBS[job_id] = job
    M._prune_jobs()
    return M._job_payload(job, include_preview=True)


# ---------------------------------------------------------------- B4: invio diretto

def _galvo(mid: str) -> dict:
    m = _any_laser(mid)
    if not S.is_galvo(m):
        raise HTTPException(status_code=422, detail=f"{m['name']} non è un laser galvo.")
    return m


def _session(mid: str):
    s = S.get(mid)
    if s is None:
        raise HTTPException(status_code=409, detail="Collega prima il laser (luce rossa).")
    return s


@router.post("/api/laser/metalcolor/lens/square")
def mc_lens_square(body: LensIn) -> dict:
    """La luce rossa disegna un quadrato di 50 mm per 30 s: l'utente lo misura."""
    m = _galvo(body.machine_id)
    _session(body.machine_id)
    h = S.LENS_SQUARE / 2
    try:
        S.frame(body.machine_id, S.rect(-h, -h, h, h), 30.0)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return S.state(m)


@router.post("/api/laser/metalcolor/lens/check")
def mc_lens_check(body: LensIn) -> dict:
    m = _galvo(body.machine_id)
    s = _session(body.machine_id)
    try:
        r = S.lens_check(s.lens_mm, float(body.measured))
    except ValueError as exc:
        raise _err(exc) from exc
    MC.set_lens(body.machine_id, s.lens_mm, time.strftime("%Y-%m-%d") if r["ok"] else None)
    return {**r, "state": S.state(m)}


@router.post("/api/laser/metalcolor/lens/use")
def mc_lens_use(body: LensIn) -> dict:
    """Usa un'altra lente (quella suggerita o scelta): si ricollega con
    quella, da verificare di nuovo col quadrato."""
    m = _galvo(body.machine_id)
    if not 50 <= body.lens_mm <= 600:
        raise HTTPException(status_code=422, detail="lente fra 50 e 600 mm")
    old = S.get(body.machine_id)
    sim = bool(old and old.sim)
    MC.set_lens(body.machine_id, float(body.lens_mm), None)
    try:
        S.open_session(m, sim=sim, fire=False, lens_mm=float(body.lens_mm))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"collegamento non riuscito: {exc}") from exc
    return S.state(m)


def _galvo_layers(body: WorkIn, m: dict):
    cv, layers, _n = _work(body, m)
    return MC.galvo_layers(cv, layers), (-cv.w / 2, -cv.h / 2, cv.w / 2, cv.h / 2)


@router.post("/api/laser/metalcolor/galvo/frame")
async def mc_galvo_frame(body: WorkIn) -> dict:
    """La luce rossa ripassa il contorno del lavoro (centrato nella lente)."""
    m = _galvo(body.machine_id)
    _session(body.machine_id)
    try:
        _l, (x0, y0, x1, y1) = await asyncio.to_thread(_galvo_layers, body, m)
        S.frame(body.machine_id, S.rect(x0, y0, x1, y1), 20.0)
    except ValueError as exc:
        raise _err(exc) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {**S.state(m), "bounds": [round(v, 1) for v in (x0, y0, x1, y1)]}


@router.post("/api/laser/metalcolor/galvo/start")
async def mc_galvo_start(body: GalvoStartIn) -> dict:
    """Invio diretto al B4: solo con la lente verificata e tutte le
    conferme; alla fine il collegamento torna solo luce rossa."""
    m = _galvo(body.machine_id)
    try:
        layers, _b = await asyncio.to_thread(_galvo_layers, body, m)
    except ValueError as exc:
        raise _err(exc) from exc
    lens = MC.get_lens(body.machine_id)
    lens_mm = float(lens["lens_mm"] or S.galvo_conf(m)["lens_mm"])
    conf = list(body.confirmations)
    if body.what == "fuoco":
        conf.append("fuoco")                   # la prova serve proprio a trovarlo
    why = S.color_checks(m, layers, conf, bool(lens["lens_checked"]), lens_mm, photo=body.what == "photo")
    if why:
        raise HTTPException(status_code=422, detail=" ".join(why))
    try:
        S.open_session(m, sim=body.sim, fire=True, lens_mm=lens_mm)
        S.run_hatch_job(m, layers)
    except Exception as exc:
        S.close(body.machine_id)
        raise HTTPException(status_code=502, detail=f"lavoro non partito: {exc}") from exc
    return S.state(m)
