"""API dei colori sul metallo con il laser MOPA (2026-12-11, laser/metal_color.py)."""

from __future__ import annotations

import asyncio
import base64
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .services.laser import metal_color as MC

router = APIRouter()


def _machine(mid: str) -> dict:
    from . import main as M

    if mid not in M.MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    m = M._effective_machine(mid)
    if not MC.mopa_machine(m):
        raise HTTPException(status_code=422, detail=(
            f"{m['name']} non colora i metalli: servono i laser a fibra MOPA (per esempio il ComMarker B4 "
            "MOPA). I laser a diodo e quelli a fibra normale incidono il metallo solo grigio o nero."))
    return m


class GridIn(BaseModel):
    machine_id: str
    grid: Dict[str, Any] = Field(default_factory=dict)


class PaletteIn(BaseModel):
    machine_id: str
    grid: Optional[Dict[str, Any]] = None
    colors: List[Dict[str, Any]] = Field(default_factory=list)


class ImageIn(BaseModel):
    machine_id: str
    image_b64: str
    width: float = 40.0
    colors: List[Dict[str, Any]]
    clean: float = 0.3


def _err(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/api/laser/metalcolor/machines")
async def mc_machines() -> dict:
    from . import main as M
    out = []
    for mid in M.MACHINES:
        m = M._effective_machine(mid)
        if m.get("process") == "laser" and MC.mopa_machine(m):
            out.append({"id": mid, "name": m["name"]})
    return {"machines": out, "materials": MC.MATERIALS, "default_grid": MC.DEFAULT_GRID}


@router.get("/api/laser/metalcolor/palette")
async def mc_palette(machine_id: str = Query(...)) -> dict:
    _machine(machine_id)
    return MC.get_palette(machine_id)


@router.put("/api/laser/metalcolor/palette")
async def mc_palette_save(body: PaletteIn) -> dict:
    _machine(body.machine_id)
    try:
        return MC.save_palette(body.machine_id, body.grid, body.colors)
    except ValueError as exc:
        raise _err(exc) from exc


def _grid(body: GridIn):
    g = MC.check_grid(body.grid)
    cv, layers = MC.grid_layers(g)
    return g, cv, layers


@router.post("/api/laser/metalcolor/grid")
async def mc_grid(body: GridIn) -> dict:
    _machine(body.machine_id)
    try:
        g, cv, layers = await asyncio.to_thread(_grid, body)
    except ValueError as exc:
        raise _err(exc) from exc
    return {"grid": g, "cells": MC.grid_cells(g), "size": [round(cv.w, 1), round(cv.h, 1)],
            "seconds": round(MC.seconds(layers)), "time": MC.fmt_time(MC.seconds(layers)),
            "preview_png": MC.png_b64(MC.grid_preview(cv, layers))}


@router.post("/api/laser/metalcolor/grid.zip")
async def mc_grid_zip(body: GridIn) -> Response:
    _machine(body.machine_id)
    try:
        g, cv, layers = await asyncio.to_thread(_grid, body)
        data = await asyncio.to_thread(MC.build_zip, cv, layers, MC.grid_preview(cv, layers), "griglia di prova")
    except ValueError as exc:
        raise _err(exc) from exc
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="griglia_colori_metallo.zip"'})


def _image(body: ImageIn):
    raw = body.image_b64.split(",", 1)[-1]
    try:
        data = base64.b64decode(raw)
    except ValueError as exc:
        raise ValueError("immagine non leggibile") from exc
    return MC.image_layers(data, float(body.width), body.colors, clean=float(body.clean))


@router.post("/api/laser/metalcolor/preview")
async def mc_preview(body: ImageIn) -> dict:
    _machine(body.machine_id)
    try:
        cv, layers, prev = await asyncio.to_thread(_image, body)
    except ValueError as exc:
        raise _err(exc) from exc
    s = MC.seconds(layers)
    return {"size": [round(cv.w, 1), round(cv.h, 1)], "layers": MC.table(layers),
            "seconds": round(s), "time": MC.fmt_time(s), "preview_png": MC.png_b64(prev)}


@router.post("/api/laser/metalcolor/image.zip")
async def mc_image_zip(body: ImageIn) -> Response:
    _machine(body.machine_id)
    try:
        cv, layers, prev = await asyncio.to_thread(_image, body)
        data = await asyncio.to_thread(MC.build_zip, cv, layers, prev, "immagine a colori")
    except ValueError as exc:
        raise _err(exc) from exc
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="colori_metallo.zip"'})
