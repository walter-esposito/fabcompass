"""API di «Copia un oggetto» (2026-12-26): video del telefono -> pezzo 3D."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .config import MAX_VIDEO_MB
from .services.scan3d import sheet as SH
from .services.scan3d import store as ST

router = APIRouter()


class SizeIn(BaseModel):
    height_mm: float = Field(ge=3, le=2000)


class NameIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class RetryIn(BaseModel):
    quality: Optional[str] = None


def _get(fn, *args):
    try:
        return fn(*args)
    except ST.Missing:
        raise HTTPException(status_code=404, detail="Scansione non trovata.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/scan/sheet.pdf")
async def scan_sheet(size: str = "a4", lang: str = "it") -> Response:
    if size not in SH.SIZES:
        raise HTTPException(status_code=422, detail="Formato del foglio sconosciuto.")
    data = await asyncio.to_thread(SH.pdf, size, lang)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="FabCompass-{size.upper()}.pdf"'})


@router.get("/api/scan/sheet.png")
async def scan_sheet_image(size: str = "a4", lang: str = "it") -> Response:
    if size not in SH.SIZES:
        raise HTTPException(status_code=422, detail="Formato del foglio sconosciuto.")
    return Response(await asyncio.to_thread(SH.image, size, lang), media_type="image/png")


@router.get("/api/scan")
def scan_list() -> dict:
    return {"scans": ST.listing()}


@router.post("/api/scan", status_code=202)
def scan_add(file: UploadFile = File(...), name: str = Form("", max_length=60), sheet: str = Form("auto"),
             ruler_mm: float = Form(100.0, ge=80, le=120), height_mm: Optional[float] = Form(None, ge=3, le=2000),
             quality: str = Form("veloce")) -> dict:
    if not ST.ready():
        raise HTTPException(status_code=409, detail="Prima scarica i programmi per la ricostruzione.")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ST.VIDEO:
        raise HTTPException(status_code=422, detail="Serve un video: MP4 o MOV vanno bene.")
    # "no" = senza foglio (un campo vuoto prenderebbe il valore di serie)
    if sheet not in ("auto", "no", *SH.SIZES) or quality not in ST.QUALITIES:
        raise HTTPException(status_code=422, detail="Scelta sconosciuta.")
    folder = ST.new_folder()
    limit, n = MAX_VIDEO_MB * 1024 * 1024, 0
    try:
        with (folder / f"video{ext}").open("wb") as out:
            while chunk := file.file.read(1 << 20):
                n += len(chunk)
                if n > limit:
                    raise HTTPException(status_code=413, detail="Video troppo grande: riprendi in 1080p a 30 "
                                                                "fotogrammi, un minuto circa.")
                out.write(chunk)
        return ST.add(folder, name.strip() or "Oggetto copiato",
                      {"sheet": "" if sheet == "no" else sheet, "sheet_scale": ruler_mm / 100.0, "height_mm": height_mm, "quality": quality})
    except OSError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status_code=507, detail="Spazio su disco insufficiente per il video.") from exc
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


@router.get("/api/scan/{sid}")
def scan_get(sid: str) -> dict:
    ST.resume()
    return _get(ST.get, sid)


@router.delete("/api/scan/{sid}")
def scan_delete(sid: str) -> dict:
    _get(ST.delete, sid)
    return {"ok": True}


@router.post("/api/scan/{sid}/retry", status_code=202)
def scan_retry(sid: str, body: RetryIn) -> dict:
    return _get(ST.retry, sid, body.quality)


@router.post("/api/scan/{sid}/size")
def scan_size(sid: str, body: SizeIn) -> dict:
    return _get(ST.resize, sid, body.height_mm)


@router.post("/api/scan/{sid}/name")
def scan_name(sid: str, body: NameIn) -> dict:
    return _get(ST.rename, sid, body.name.strip() or "Oggetto copiato")


@router.get("/api/scan/{sid}/photo")
def scan_photo(sid: str) -> FileResponse:
    p = _get(ST._dir, sid) / "foto.jpg"
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Scansione non trovata.")
    return FileResponse(p, media_type="image/jpeg")


@router.get("/api/scan/{sid}/stl")
def scan_stl(sid: str) -> FileResponse:
    d = _get(ST._dir, sid)
    if not (d / "pezzo.stl").is_file():
        raise HTTPException(status_code=409, detail="La scansione non è ancora pronta.")
    name = quote(ST.get(sid)["name"] + ".stl")
    return FileResponse(d / "pezzo.stl", media_type="model/stl",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}",
                                 "Cache-Control": "no-cache"})
