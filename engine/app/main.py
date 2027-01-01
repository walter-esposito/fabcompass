"""FabCompass Engine - API REST (MVP: CNC; fase 2: laser).

Esecuzione:  python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import inspect
import io
import math
import re

import json
import logging
import mimetypes
import os
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel, Field

from .config import DESIGNS_DIR, EXPORT_DIR, GCODE_DIR, JOB_DIR_MAX_AGE_DAYS, MAX_JOBS, MAX_UPLOAD_MB, PROFILES_DIR
from .models import Job, JobStatus, MachineProfile, Material, Operation, OperationType, Process, Tool
from .services.cnc import kicad_import
from .services.cnc import machine as cnc_machine
from .services.cnc import pcbgen
from .services.cnc import pipeline as cnc_pipeline
from .services.laser import boxgen
from .services.laser import machine as laser_machine
from .services.laser import xtool as laser_xtool
from .services.laser import pipeline as laser_pipeline
from .services.laser import ideas as laser_ideas
from .services.laser import raster as laser_raster
from .services.fdm import pipeline as fdm_pipeline
from .services.fdm import presets as fdm_presets
from .services.fdm import catalog as fdm_catalog
from .services.fdm import mixcolor
from .services.fdm import calibration as fdm_calib
from .services.fdm import brickart as fdm_brickart
from .services import trace as img_trace
from .services.fdm import split as fdm_split
from .services.fdm import kitcard as fdm_kitcard
from .services.fdm import kitcard_custom as fdm_kitcard_custom
from .services.fdm import layered as fdm_layered
from .services.fdm import colorsplit as fdm_colorsplit
from .services.cnc import autolevel as cnc_autolevel
from .services.cnc import simulate as cnc_simulate
from .services.cnc import gerber_import
from .services.cnc import wrap as cnc_wrap
from .services import nest_shapes
from .services.laser import rotary as laser_rotary
from .services import timelapse as tl
from .services import failure_watch as fwatch
from .services import usage as usage_svc
from .services import overview as overview_svc
from .services import print_queue as pqueue
from .services.fdm import overhangs as fdm_overhangs
from .services.fdm import bumpmesh
from .services.fdm import card3d
from .services.fdm import card_icons
from .services.fdm import coaster3d
from .services.fdm import color_export
from .services.fdm import signs3d
from .services.fdm import fullcontrol_gcode
from .services.fdm import qr3d
from .services.fdm import photo3d
from .services.fdm import photo_color
from .services.fdm import fonts3d
from .services.fdm import slicer as fdm_slicer
from .services.imports import parse_nc, stl_bbox
from .services.sites import base as sites_base
from .services.sites import vinish as sites_vinish
from .services.sites import filamentcolors as sites_filamentcolors
from .services.sites import makeronline as sites_makeronline
from .services.sites import makerworld as sites_makerworld
from .services.sites import snapmaker as sites_snapmaker
from .services.sites import svgrepo as sites_svgrepo
from .services.sites import thingiverse as sites_thingiverse
from .services.sites import wikimedia as sites_wikimedia
from .services.sites import SiteError, combined_search
from .services.sites.search import paged_search
from . import config as _config
from .services import credentials as creds
from .services.jobstore import JobStore
from .services import inventory as inventory_svc
from .services import spools as spools_svc
from .services import spoolman as spoolman_svc
from .services import academy
from .services import my_machines
from .services.sites.search import SOURCE_NAMES
from .services.connections import (
    AnycubicLanClient,
    BambuLanClient,
    MoonrakerClient,
    NotConfiguredError,
    OctoPrintClient,
    PrusaLinkClient,
    PrinterOfflineError,
    connection_from_profile,
    make_status,
)
from .services.connections import store as conn_store
from .services import readiness as _readiness
from .services.connections import network as net_diag
from .services.connections import discovery as net_discovery

log = logging.getLogger(__name__)

# I job CNC, laser e FDM convivono nello stesso dict (distinguono per
# process). Salvati su disco (services/jobstore.py, config.JOBS_DIR): si
# rileggono all'avvio, cosi' le stampe preparate non si perdono al riavvio.
_JOBS: dict[str, Job] = JobStore(lambda: _config.JOBS_DIR)
JOB_FLUSH_S = 3.0


def _remove_job_files(job: Job) -> None:
    # Pulizia best-effort di un job evitto: cartella/file G-code (solo se
    # sotto GCODE_DIR) e design file (solo se sotto DESIGNS_DIR).
    if job.gcode_path:
        try:
            rel = Path(job.gcode_path).resolve().relative_to(GCODE_DIR.resolve())
        except (ValueError, OSError):
            rel = None
        if rel is not None:
            # Sottocartella di primo livello (es. fdm_<id>/) o file diretto (.nc).
            target = GCODE_DIR.resolve() / rel.parts[0]
            try:
                if target.is_dir():
                    shutil.rmtree(target, ignore_errors=True)
                else:
                    target.unlink(missing_ok=True)
            except OSError:
                pass
    if job.design_file:
        try:
            p = Path(job.design_file).resolve()
            p.relative_to(DESIGNS_DIR.resolve())
            # lo stesso file puo' essere di un job ancora in elenco: i
            # caricamenti tengono il nome del file, e ricaricando "logo.svg"
            # la pulizia del job vecchio cancellava il file appena caricato
            # (il lavoro nuovo falliva: "No such file") (2026-12-03)
            in_use = any(j.id != job.id and j.design_file
                         and Path(j.design_file).resolve() == p
                         for j in _JOBS.values())
            if not in_use:
                p.unlink(missing_ok=True)
        except (ValueError, OSError):
            pass


def _prune_jobs() -> None:
    # Retention best-effort (mai eccezione verso l'utente).
    # (a) Evict: se _JOBS supera MAX_JOBS, rimuovi i job piu' vecchi (per
    #     created) con pulizia di cartella G-code e design file.
    # (b) Orphan: elimina le sottocartelle G-code con mtime piu' vecchio di
    #     JOB_DIR_MAX_AGE_DAYS e non referenziate da job live (confronto per
    #     path, non per nome: la sottocartella e' fdm_<uuid> e non job_id).
    try:
        overflow = len(_JOBS) - MAX_JOBS
        if overflow > 0:
            # le stampe in coda aspettano il loro turno: non si buttano mai
            queued = pqueue.job_ids()
            oldest = sorted((j for j in _JOBS.values() if j.id not in queued),
                            key=lambda j: (j.created, j.id))[:overflow]
            for job in oldest:
                _JOBS.pop(job.id, None)
                _remove_job_files(job)
        cutoff = time.time() - JOB_DIR_MAX_AGE_DAYS * 86400
        live_dirs = set()
        for j in _JOBS.values():
            if j.gcode_path:
                try:
                    rel = Path(j.gcode_path).resolve().relative_to(GCODE_DIR.resolve())
                except (ValueError, OSError):
                    continue
                live_dirs.add(GCODE_DIR.resolve() / rel.parts[0])
        for d in GCODE_DIR.iterdir():
            if not d.is_dir():
                continue
            if d.stat().st_mtime < cutoff and d.resolve() not in live_dirs:
                shutil.rmtree(d, ignore_errors=True)
    except Exception:
        log.warning("prune job: errore ignorato", exc_info=True)


async def _flush_jobs_loop() -> None:
    # Salva i cambi fatti dentro i job (stato, G-code, anteprima) dai worker.
    while True:
        await asyncio.sleep(JOB_FLUSH_S)
        try:
            await asyncio.to_thread(_JOBS.flush)
        except Exception:
            log.warning("salvataggio job: errore ignorato", exc_info=True)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # Avvio: rilegge i job salvati, poi retention (evict + cartelle G-code
    # orfane: quelle dei job riletti restano).
    try:
        n = _JOBS.load()
        if n:
            log.info("job riletti dal disco: %d", n)
    except Exception:
        log.warning("rilettura job: errore ignorato", exc_info=True)
    _prune_jobs()
    flusher = asyncio.create_task(_flush_jobs_loop())
    counter = asyncio.create_task(_usage_loop())
    try:
        yield
    finally:
        counter.cancel()
        flusher.cancel()
        try:
            await flusher
        except (asyncio.CancelledError, Exception):
            pass
        _JOBS.flush()


app = FastAPI(title="FabCompass Engine", version="0.0.1", lifespan=_lifespan)

# cristallo K9 e laser galvo JCZ via USB (2026-12-06)
from .routes_galvo import router as _galvo_router  # noqa: E402

app.include_router(_galvo_router)

# modalita' server e accesso dal telefono con Tailscale (2026-12-23)
from .routes_server import local_only as _local_only, require_presence as _require_presence, router as _server_router  # noqa: E402
from .services.server_mode import RemoteGuard as _RemoteGuard  # noqa: E402

app.include_router(_server_router)
app.add_middleware(_RemoteGuard)

# avvisi e notifiche sul telefono (2027-01-01)
from .routes_notify import router as _notify_router  # noqa: E402
from .services import notify as notify_svc  # noqa: E402

app.include_router(_notify_router)

# colori sul metallo con il laser MOPA (2026-12-11)
from .routes_metalcolor import router as _metalcolor_router  # noqa: E402

app.include_router(_metalcolor_router)

# «Copia un oggetto»: dal video del telefono al pezzo 3D (2026-12-26)
from .routes_scan import router as _scan_router  # noqa: E402

app.include_router(_scan_router)

# Colore misto o sfumato per ogni pezzo (2026-12-11, fdm/partmix.py): i
# generatori a colori hanno ognuno il suo endpoint .../job; la scelta dei
# colori misti arriva a tutti nello stesso modo, nell'intestazione
# X-Color-Mix (JSON), e la usa _run_fdm_job prima dello slicing. Il task
# di slicing nasce dentro la richiesta e ne eredita il contesto.
import contextvars  # noqa: E402

_COLOR_MIX: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("color_mix", default=None)


@app.middleware("http")
async def _color_mix_header(request: Request, call_next):
    raw = request.headers.get("x-color-mix")
    if raw and request.method == "POST" and request.url.path.startswith("/api/fdm/"):
        token = _COLOR_MIX.set(raw)
        try:
            return await call_next(request)
        finally:
            _COLOR_MIX.reset(token)
    return await call_next(request)


def _load_profiles(kind: str) -> dict:
    out: dict = {}
    d = PROFILES_DIR / kind
    if not d.exists():
        return out
    for f in sorted(d.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else [data]
        for item in items:
            out[item["id"]] = item
    return out


# I profili laser sono nel medesimo file "machines" (process "laser").
MACHINES: dict[str, MachineProfile] = {k: MachineProfile(**v) for k, v in _load_profiles("machines").items()}
# id delle macchine di engine/profiles: non si cancellano dall'interfaccia
_BUILTIN_MACHINES = frozenset(MACHINES)


def _load_user_machines() -> None:
    """Macchine aggiunte dall'utente (config.USER_MACHINES_DIR): quelle di
    engine/profiles vincono sugli id uguali; file illeggibili ignorati."""
    d = _config.USER_MACHINES_DIR
    if not d.is_dir():
        return
    for f in sorted(d.glob("*.json")):
        try:
            m = MachineProfile(**json.loads(f.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001 - un file rotto non blocca il motore
            logging.getLogger(__name__).warning("profilo macchina illeggibile: %s", f)
            continue
        if m.id not in _BUILTIN_MACHINES:
            MACHINES[m.id] = m


_load_user_machines()


# Correzioni dell'utente (2026-12-12, services/machine_tweaks.py): area,
# velocita' e potenza massima lette dalla macchina vera. _PROFILE_ORIGINALS
# tiene i profili come sono nei file, per poter togliere la correzione.
from .services import machine_tweaks as _tweaks  # noqa: E402

_PROFILE_ORIGINALS: dict[str, MachineProfile] = dict(MACHINES)


def _apply_tweak(machine_id: str) -> None:
    base = _PROFILE_ORIGINALS.get(machine_id) or MACHINES.get(machine_id)
    if base is None:
        return
    _PROFILE_ORIGINALS.setdefault(machine_id, base)
    tw = _tweaks.get(machine_id)
    MACHINES[machine_id] = MachineProfile(**_tweaks.apply(base.model_dump(), tw)) if tw else base


for _mid in list(_tweaks.load()):
    if _mid in MACHINES:
        _apply_tweak(_mid)
TOOLS: dict[str, Tool] = {k: Tool(**v) for k, v in _load_profiles("tools").items()}
MATERIALS: dict[str, Material] = {k: Material(**v) for k, v in _load_profiles("materials").items()}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _job_payload(job: Job, include_preview: bool = False) -> dict:
    """Dict di risposta job (model_dump).

    "preview" esclusa dai payload job (endpoint dedicati), tranne i 201
    cnc/laser che la includono (include_preview=True). process_overrides e'
    assente quando None: il campo e' opzionale per contratto (client wave
    F1) e compare solo nei job nati con ?supports (POST /api/fdm/jobs,
    /api/imports/prepare) o "supports" nel body (POST /api/sites/{source}/
    {id}/load); forma esatta: vedi _process_overrides.
    """
    payload = job.model_dump(exclude=None if include_preview else {"preview"})
    if payload.get("process_overrides") is None:
        payload.pop("process_overrides")
    return payload


@app.get("/health")
def health() -> dict:
    from . import __version__
    return {"ok": True, "service": "orcaforge-engine", "version": __version__, "machines": list(MACHINES),
            "desktop": bool(getattr(sys, "frozen", False))}


@app.get("/api/update")
def update_check(force: bool = False) -> dict:
    """C'e' una versione nuova? (2026-12-12, services/updates.py). L'aggiornamento
    vero lo fa la finestra di FabCompass all'avvio."""
    from . import __version__
    from .services import updates
    return updates.check(__version__, force=force)


@app.get("/health/video")
def health_video() -> dict:
    """Il motore sa fare un MP4 H.264? (controllo della build: le DLL di
    FFmpeg devono essere dentro l'installatore)."""
    import tempfile
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "prova.mp4"
        n = tl.write_mp4((Image.new("RGB", (64, 48), (i * 60, 0, 0)) for i in range(3)), out)
        return {"ok": n == 3 and out.stat().st_size > 0, "frames": n}


class OpenUrlIn(BaseModel):
    url: str


@app.post("/api/open-url")
def open_url(body: OpenUrlIn, request: Request) -> dict:
    """Programma installato (beta, 2026-12-01): i link esterni (scaricare
    OrcaSlicer, YouTube...) si aprono nel browser di sistema, non in una
    finestrella dentro FabCompass. Solo http/https e solo dalla pagina di
    FabCompass stessa."""
    _local_only(request)
    if not re.match(r"^https?://[^\s]+$", body.url) or len(body.url) > 2000:
        raise HTTPException(status_code=422, detail="indirizzo non valido")
    if sys.platform == "win32":
        os.startfile(body.url)  # type: ignore[attr-defined]
    else:
        import webbrowser
        webbrowser.open(body.url)
    return {"ok": True}


def _machine_ids_mine_first() -> List[str]:
    """Prima le macchine dell'utente, poi le altre: con tanti profili (i
    laser piu' diffusi, 2026-12-11) le schede scelgono di serie la SUA."""
    try:
        mine = [i for i in (my_machines.load() or []) if i in MACHINES]
    except OSError:
        mine = []
    return mine + [i for i in MACHINES if i not in mine]


@app.get("/api/machines")
def list_machines() -> List[dict]:
    out = []
    for i in _machine_ids_mine_first():
        m = MACHINES[i].model_dump()
        conn = m.get("connection") or {}
        # Kobra X collegata in LAN: non passa piu' dallo slicer del produttore
        if conn.get("type") == "handoff":
            eff = conn_store.effective_connection(m)
            if conn_store.is_network_configured(eff):
                m["connection"] = {**conn, "type": eff["type"]}
        out.append(m)
    return out


@app.get("/api/tools")
def list_tools() -> List[dict]:
    return [t.model_dump() for t in TOOLS.values()]


@app.get("/api/materials")
def list_materials() -> List[dict]:
    return [m.model_dump() for m in MATERIALS.values()]


def _default_tool(machine: MachineProfile) -> str:
    # Prima operazione senza tool_id esplicito: usa il primo utensile disponibile.
    return next(iter(TOOLS), "tool_default")


def _default_laser_tool(machine: MachineProfile) -> str:
    # Tool laser di default: primo tool di tipo "laser" (diameter = kerf),
    # altrimenti il primo tool disponibile.
    for t in TOOLS.values():
        if t.type == "laser":
            return t.id
    return next(iter(TOOLS), "laser_default")


_PLAN_ORIGINS = ("design", "bottom_left")


def _parse_plan(plan: str, default_tool: str, laser: bool = False):
    """Piano di lavoro guidato (campo form/query "plan", JSON):
    {"operations": [{"type", "tool_id"?, "depth"?, "stepdown"?, "feed"?,
    "power"? (laser)}], "material_id"?, "origin"? ("design"|"bottom_left")}.
    Ritorna (operations, material dict | None, origin); 422 leggibile se il
    piano non e' valido."""
    try:
        data = json.loads(plan)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"plan non e' JSON valido: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("operations"), list) \
            or not data["operations"]:
        raise HTTPException(status_code=422, detail="plan.operations deve essere una lista non vuota")
    ops: List[Operation] = []
    for raw in data["operations"]:
        if not isinstance(raw, dict):
            raise HTTPException(status_code=422, detail="ogni operazione del plan deve essere un oggetto")
        try:
            op_type = OperationType(raw.get("type"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"operazione sconosciuta: {raw.get('type')}") from exc
        tool_id = raw.get("tool_id") or default_tool
        if tool_id not in TOOLS:
            raise HTTPException(status_code=422, detail=f"utensile sconosciuto: {tool_id}")
        try:
            ops.append(Operation(
                type=op_type,
                tool_id=tool_id,
                depth=float(raw.get("depth") or 0),
                stepdown=float(raw.get("stepdown") or 0),
                feed=float(raw["feed"]) if raw.get("feed") else None,
                power=(float(raw["power"]) if (laser and raw.get("power")) else None),
                tabs=bool(raw.get("tabs")) and not laser,
                dogbone=bool(raw.get("dogbone")) and not laser,
                # tasca: passo laterale (sgrossatura leggera), 5..90% della fresa
                stepover=(min(max(float(raw["stepover"]), 0.05 * TOOLS[tool_id].diameter),
                              0.9 * TOOLS[tool_id].diameter)
                          if raw.get("stepover") and not laser else None),
            ))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"valori non validi nel plan: {exc}") from exc
    material = None
    material_id = data.get("material_id")
    if material_id:
        if material_id not in MATERIALS:
            raise HTTPException(status_code=422, detail=f"materiale sconosciuto: {material_id}")
        material = MATERIALS[material_id].model_dump()
        process = "laser" if laser else "cnc"
        if material.get("processes") and process not in material["processes"]:
            raise HTTPException(
                status_code=422,
                detail=(f"{material['name']} non si lavora con {'il laser' if laser else 'la CNC'}: "
                        f"{material.get('notes') or 'scegli un altro materiale'}"),
            )
    origin = data.get("origin") or "design"
    if origin not in _PLAN_ORIGINS:
        raise HTTPException(status_code=422, detail=f"origin deve essere uno di: {', '.join(_PLAN_ORIGINS)}")
    return ops, material, origin


def _simple_ops(operations: str, default_tool: str, fallback: OperationType,
                power: Optional[float] = None) -> List[Operation]:
    """Operazioni dalla lista "a,b,c" (vecchio contratto); 422 se sconosciute."""
    try:
        types = [OperationType(o.strip()) for o in operations.split(",") if o.strip()]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"operazione sconosciuta: {exc}") from exc
    return [Operation(type=t, tool_id=default_tool, power=power) for t in types] or \
        [Operation(type=fallback, tool_id=default_tool, power=power)]


@app.post("/api/cnc/jobs", status_code=201)
def create_cnc_job(
    file: UploadFile = File(...),
    machine_id: Optional[str] = Query(None),
    operations: Optional[str] = Query(None),
    plan: Optional[str] = Query(None),
    machine_id_form: Optional[str] = Form(None, alias="machine_id"),
    operations_form: Optional[str] = Form(None, alias="operations"),
    plan_form: Optional[str] = Form(None, alias="plan"),
) -> dict:
    """Parametri accettati sia in query sia come campi del form multipart
    (il frontend li manda nel form: prima venivano ignorati e si generava
    sempre per la Makera con il solo contorno). "plan" (JSON, vedi
    _parse_plan) ha la precedenza su "operations"."""
    machine_id = machine_id_form or machine_id or "makera_z1pro"
    operations = operations_form or operations or "profile"
    plan = plan_form or plan
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[machine_id]
    material, origin = None, "design"
    if plan:
        ops, material, origin = _parse_plan(plan, _default_tool(machine))
    else:
        ops = _simple_ops(operations, _default_tool(machine), OperationType.PROFILE)

    design_name = Path(file.filename or "design.dxf").name
    dest = DESIGNS_DIR / design_name
    dest.write_bytes(file.file.read())

    job_id = uuid.uuid4().hex[:8]
    job = Job(
        id=job_id,
        name=design_name,
        process=Process.CNC,
        design_file=str(dest),
        machine_id=machine_id,
        operations=ops,
        status=JobStatus.DRAFT,
        created=_now(),
    )
    _JOBS[job_id] = job
    _prune_jobs()

    try:
        result = cnc_pipeline.generate(dest, machine, ops, TOOLS,
                                       material=material, origin=origin)
    except Exception as exc:  # pragma: no cover
        job.status = JobStatus.FAILED
        raise HTTPException(status_code=422, detail=f"toolpath failed: {exc}") from exc

    gcode_file = GCODE_DIR / f"{job_id}.nc"
    gcode_file.write_text(result["gcode"], encoding="utf-8")
    job.gcode_path = str(gcode_file)
    job.preview = result["preview"]
    job.status = JobStatus.READY
    return _job_payload(job, include_preview=True)


@app.get("/api/cnc/jobs")
def list_jobs() -> List[dict]:
    # CNC e laser condividono _JOBS: filtro per processo per non mescolare.
    return [_job_payload(j, include_preview=True)
            for j in _JOBS.values() if j.process == Process.CNC]


@app.get("/api/cnc/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    return _job_payload(job, include_preview=True)


@app.get("/api/cnc/jobs/{job_id}/gcode", response_class=PlainTextResponse)
def get_gcode(job_id: str) -> str:
    job = _JOBS.get(job_id)
    if not job or not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="gcode not available")
    # read_bytes+decode (non read_text): nessun universal-newline CRLF->LF
    # cosi' il G-code resta byte-identico al file (import as-is).
    return Path(job.gcode_path).read_bytes().decode("utf-8")


@app.get("/api/cnc/jobs/{job_id}/preview")
def get_preview(job_id: str) -> dict:
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    return job.preview or {}


# ---------------------------------------------------------------------------
# Controllo macchina CNC (fase 1 Makera, 2026-11-09): status, pause/resume,
# stop, clear-alarm, home e feed/spindle override via cnc_machine (nessuna
# reimplementazione del layer). Macchina risolta con _effective_machine
# (connection store sul profilo; 404 se sconosciuta); errori del layer -> 502.
# ---------------------------------------------------------------------------
@app.get("/api/cnc/machines/{machine_id}/status")
def cnc_machine_status(machine_id: str) -> dict:
    """Stato macchina (state, MPos, feed, spindle, model, progress)."""
    machine = _effective_machine(machine_id)
    try:
        return cnc_machine.machine_status(machine)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"comando macchina fallito: {exc}") from exc


def _z1_camera_host(machine_id: str) -> str:
    machine = _effective_machine(machine_id)
    if (machine.get("gcode_dialect") or "") != "smoothieware" or not (machine.get("makera") or {}).get("camera", True):
        raise HTTPException(status_code=422, detail="telecamera disponibile solo sulle Makera Z1")
    host = ((machine.get("connection") or {}).get("host") or "").strip()
    if not host:
        raise HTTPException(status_code=409, detail="collega prima la macchina (indirizzo IP)")
    return host


@app.get("/api/cnc/machines/{machine_id}/camera/snapshot")
async def cnc_camera_snapshot(machine_id: str) -> Response:
    """Una foto dalla telecamera integrata della Z1 (JPEG)."""
    from .services.cnc import z1_camera

    try:
        jpg = await z1_camera.snapshot(_z1_camera_host(machine_id))
    except z1_camera.CameraError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return Response(content=jpg, media_type="image/jpeg",
                    headers={"Cache-Control": "no-store"})


@app.get("/api/cnc/machines/{machine_id}/camera/stream")
async def cnc_camera_stream(machine_id: str, fps: float = 10.0) -> StreamingResponse:
    """Video dal vivo (MJPEG, per un <img>): un solo collegamento alla
    telecamera condiviso da tutte le finestre (services/cnc/z1_camera)."""
    from .services.cnc import z1_camera

    host = _z1_camera_host(machine_id)
    return StreamingResponse(z1_camera.mjpeg(host, fps),
                             media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


# --- Memoria della Z1 (2026-11-22): file nella scheda SD -------------------
# Solo dentro /sd/gcodes; nessun movimento. Invio in sottofondo con
# rilettura completa (services/cnc/makera_files); stato in /files/transfer.
# 422 macchina non Makera o nome/percorso non valido, 409 senza IP o invio
# gia' in corso / macchina al lavoro, 502 macchina non raggiungibile.


def _z1_files_call(machine_id: str, fn):
    from .services.cnc import makera_files, makera_play

    _z1_camera_host(machine_id)  # stessi controlli: Makera + IP salvato
    machine = _effective_machine(machine_id)
    try:
        return fn(machine)
    except makera_files.PathError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except makera_play.PlayError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except RuntimeError as exc:
        msg = str(exc)
        code = 409 if ("in corso" in msg or "sta lavorando" in msg) else 502
        raise HTTPException(status_code=code, detail=msg) from None
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"memoria della macchina: {exc}") from None


@app.get("/api/cnc/machines/{machine_id}/files")
def cnc_files_list(machine_id: str, path: str = "") -> dict:
    """Programmi nella memoria della Z1 (cartelle prima, nascosti esclusi)."""
    return _z1_files_call(machine_id, lambda m: cnc_machine.machine_files_list(m, path, machine_id))


@app.delete("/api/cnc/machines/{machine_id}/files")
def cnc_files_delete(machine_id: str, path: str) -> dict:
    return _z1_files_call(machine_id, lambda m: cnc_machine.machine_files_delete(m, path, machine_id))


class CncUploadJobIn(BaseModel):
    job_id: str
    name: Optional[str] = None
    # soffio d'aria sul pezzo durante il lavoro ("M331.1" all'inizio):
    # False lo toglie dal file mandato (2026-12-03)
    air: Optional[bool] = None
    # ionizzatore antistatico per tutto il lavoro (M331.4 / M332.4)
    antistatic: Optional[bool] = None


@app.post("/api/cnc/machines/{machine_id}/files/upload-job")
def cnc_files_upload_job(machine_id: str, body: CncUploadJobIn) -> dict:
    """Manda il G-code di un lavoro FabCompass (CNC o laser) alla Z1."""
    job = _JOBS.get(body.job_id)
    if not job or not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="G-code del lavoro non disponibile")
    data = Path(job.gcode_path).read_bytes()
    if body.air is False:
        data = cnc_machine.without_air(data)
    if body.antistatic:
        data = cnc_machine.with_antistatic(data)
    name = body.name or f"orcaforge-{job.name or job.id}"
    return _z1_files_call(machine_id, lambda m: cnc_machine.start_upload(m, machine_id, name, data))


@app.post("/api/cnc/machines/{machine_id}/files/upload")
async def cnc_files_upload(machine_id: str, file: UploadFile = File(...)) -> dict:
    """Manda un file G-code dal PC alla Z1."""
    from .services.cnc import makera_files

    data = await file.read(makera_files.MAX_BYTES + 1)
    name = file.filename or "lavoro.nc"
    return await asyncio.to_thread(
        _z1_files_call, machine_id, lambda m: cnc_machine.start_upload(m, machine_id, name, data))


@app.get("/api/cnc/machines/{machine_id}/files/transfer")
def cnc_files_transfer(machine_id: str) -> dict:
    """Stato dell'ultimo invio: phase none|start|upload|verify|done|error."""
    return cnc_machine.transfer_state(machine_id)


# --- Avvio di un programma dalla memoria (2026-11-23) ----------------------
# LA MACCHINA SI MUOVE. Controlli prima (ferma, homing fatto, mandrino
# fermo, utensile), un solo "play", dimensione del file verificata;
# avanzamento in /files/play. Pausa, ripresa e STOP: endpoint esistenti.


class CncPlayIn(BaseModel):
    path: str


@app.post("/api/cnc/machines/{machine_id}/files/play")
def cnc_files_play(machine_id: str, body: CncPlayIn) -> dict:
    """Avvia un programma della memoria della Z1."""
    return _z1_files_call(machine_id, lambda m: cnc_machine.start_play(m, machine_id, body.path))


@app.get("/api/cnc/machines/{machine_id}/files/play")
def cnc_files_play_state(machine_id: str) -> dict:
    """phase none|starting|running|paused|tool|finishing|completed|stopped|failed|unverified|lost."""
    return cnc_machine.play_state(machine_id)


@app.post("/api/cnc/machines/{machine_id}/tool-confirm")
def cnc_tool_confirm(machine_id: str) -> dict:
    """Utensile montato: la Z1 riprende (lo misura e prosegue)."""
    return _z1_files_call(machine_id, cnc_machine.machine_confirm_tool)


@app.post("/api/cnc/machines/{machine_id}/pause")
def cnc_machine_pause(machine_id: str) -> dict:
    """Mette in pausa il G-code in esecuzione."""
    machine = _effective_machine(machine_id)
    try:
        return cnc_machine.machine_pause(machine)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"comando macchina fallito: {exc}") from exc


@app.post("/api/cnc/machines/{machine_id}/resume")
def cnc_machine_resume(machine_id: str) -> dict:
    """Riprende l'esecuzione del G-code in pausa."""
    machine = _effective_machine(machine_id)
    try:
        return cnc_machine.machine_resume(machine)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"comando macchina fallito: {exc}") from exc


@app.post("/api/cnc/machines/{machine_id}/stop")
def cnc_machine_stop(machine_id: str) -> dict:
    """Ferma la macchina (halt)."""
    machine = _effective_machine(machine_id)
    try:
        return cnc_machine.machine_stop(machine)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"comando macchina fallito: {exc}") from exc


@app.post("/api/cnc/machines/{machine_id}/clear-alarm")
def cnc_machine_clear_alarm(machine_id: str) -> dict:
    """Risolleva l'allarme corrente (clear alarm)."""
    machine = _effective_machine(machine_id)
    try:
        return cnc_machine.machine_clear_alarm(machine)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"comando macchina fallito: {exc}") from exc


@app.post("/api/cnc/machines/{machine_id}/home")
def cnc_machine_home(machine_id: str) -> dict:
    """Riporta la macchina all'origine (home)."""
    machine = _effective_machine(machine_id)
    try:
        return cnc_machine.machine_home(machine)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"comando macchina fallito: {exc}") from exc


@app.post("/api/cnc/machines/{machine_id}/overrides")
def cnc_machine_overrides(machine_id: str, feed: int | None = None,
                          spindle: int | None = None) -> dict:
    """Feed e/o spindle override (M220/M222): almeno uno dei due."""
    if feed is None and spindle is None:
        raise HTTPException(status_code=400, detail="feed o spindle richiesto")
    machine = _effective_machine(machine_id)
    try:
        if feed is not None:
            out = cnc_machine.machine_feed_override(machine, feed)
        if spindle is not None:
            out = cnc_machine.machine_spindle_override(machine, spindle)
        return out
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"comando macchina fallito: {exc}") from exc


# --- Movimenti manuali, origine, uscite, ricerca in rete (2026-11-14) ------
# Spunti dal pendant makera-z1-pendant (MIT) verificati sul firmware
# ufficiale MakeraZ1Firmware: jog a passi con limiti di corsa, "vai a",
# azzeramento G10 L20 (+ annulla), alzata fresa G53 G0 Z-2, luce
# M821/M822, aspirazione M851/M852, pausa/ripresa immediate ! e ~,
# annunci UDP 3333. Fuori corsa / parametri non validi -> 422; macchina
# non ferma o non raggiungibile -> 502 col motivo.


class CncJogIn(BaseModel):
    x: Optional[float] = None
    y: Optional[float] = None
    z: Optional[float] = None
    feed: float = 1000.0       # mm/min


class CncAxesIn(BaseModel):
    x: Optional[float] = None
    y: Optional[float] = None
    z: Optional[float] = None


class CncOutputIn(BaseModel):
    name: str                  # "light" | "vacuum" | "air" | "antistatic" | "fan"
    on: bool


def _axes(body) -> dict:
    return {ax: v for ax, v in (("X", body.x), ("Y", body.y), ("Z", body.z))
            if v is not None}


def _machine_call(machine_id: str, fn):
    machine = _effective_machine(machine_id)
    try:
        return fn(machine)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"comando macchina fallito: {exc}") from exc


@app.post("/api/cnc/machines/{machine_id}/jog")
def cnc_machine_jog(machine_id: str, body: CncJogIn) -> dict:
    """Spostamento relativo in mm (passo accorciato ai limiti di corsa)."""
    if not 10.0 <= body.feed <= 3000.0:
        raise HTTPException(status_code=422, detail="velocita' di spostamento fuori range (10..3000 mm/min)")
    deltas = _axes(body)
    if not deltas or any(abs(v) > 100.0 for v in deltas.values()):
        raise HTTPException(status_code=422, detail="passo mancante o troppo grande (max 100 mm)")
    return _machine_call(machine_id, lambda m: cnc_machine.machine_jog(m, deltas, body.feed))


@app.post("/api/cnc/machines/{machine_id}/goto")
def cnc_machine_goto(machine_id: str, body: CncAxesIn) -> dict:
    """Vai a una posizione in coordinate pezzo (rifiutata se fuori corsa)."""
    return _machine_call(machine_id, lambda m: cnc_machine.machine_goto(m, _axes(body)))


@app.post("/api/cnc/machines/{machine_id}/zero")
def cnc_machine_zero(machine_id: str, body: CncAxesIn) -> dict:
    """Origine pezzo: valore 0 = azzera l'asse; altro valore = ripristina."""
    return _machine_call(machine_id, lambda m: cnc_machine.machine_zero(m, _axes(body)))


@app.post("/api/cnc/machines/{machine_id}/safe-z")
def cnc_machine_safe_z(machine_id: str) -> dict:
    """Alza la fresa alla quota sicura (G53 G0 Z-2)."""
    return _machine_call(machine_id, cnc_machine.machine_safe_z)


class CncToolIn(BaseModel):
    tool: int                  # 0 = sonda cablata, 1..99 = fresa


class CncProbeIn(BaseModel):
    max_depth: float = 30.0    # mm al massimo verso il basso
    feed: float = 150.0        # mm/min


@app.post("/api/cnc/machines/{machine_id}/tool-change")
def cnc_machine_tool_change(machine_id: str, body: CncToolIn) -> dict:
    """LA MACCHINA SI MUOVE: M6 T<n>, va al cambio utensile e aspetta
    «Continua» (tool-confirm)."""
    if not 0 <= body.tool <= 99:
        raise HTTPException(status_code=422, detail="utensile da 0 (sonda) a 99")
    return _machine_call(machine_id, lambda m: cnc_machine.machine_tool_change(m, body.tool))


@app.post("/api/cnc/machines/{machine_id}/probe-z")
def cnc_machine_probe_z(machine_id: str, body: CncProbeIn) -> dict:
    """LA MACCHINA SI MUOVE: la sonda scende finche' tocca il pezzo e lo
    zero Z del lavoro diventa quel punto."""
    if not 1.0 <= body.max_depth <= 60.0 or not 20.0 <= body.feed <= 400.0:
        raise HTTPException(status_code=422, detail="profondita' 1-60 mm, velocita' 20-400 mm/min")
    return _machine_call(machine_id, lambda m: cnc_machine.machine_probe_z(m, body.max_depth, body.feed))


@app.post("/api/cnc/jobs/{job_id}/aircut", status_code=201)
def cnc_job_aircut(job_id: str, lift: float = 10.0) -> dict:
    """Prova in aria: lo stesso lavoro alzato di `lift` mm e senza mandrino,
    per vedere il percorso sopra il pezzo prima di lavorarlo davvero."""
    from .services.cnc import aircut

    job = _JOBS.get(job_id)
    if not job or job.process != Process.CNC or not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="lavoro CNC non trovato")
    if not 3.0 <= lift <= 50.0:
        raise HTTPException(status_code=422, detail="alzata da 3 a 50 mm")
    gcode = aircut.air_gcode(Path(job.gcode_path).read_text(encoding="utf-8"), lift)
    new_id = uuid.uuid4().hex[:8]
    gfile = GCODE_DIR / f"{new_id}.nc"
    gfile.write_text(gcode, encoding="utf-8")
    air = job.model_copy(deep=True)
    air.id = new_id
    air.name = f"aria-{job.name}"
    air.gcode_path = str(gfile)
    air.created = _now()
    air.status = JobStatus.READY
    _JOBS[new_id] = air
    _prune_jobs()
    return _job_payload(air, include_preview=False)


@app.post("/api/cnc/machines/{machine_id}/output")
def cnc_machine_output(machine_id: str, body: CncOutputIn) -> dict:
    """Accende/spegne luce o aspirazione."""
    return _machine_call(machine_id, lambda m: cnc_machine.machine_set_output(m, body.name, body.on))


@app.post("/api/cnc/machines/{machine_id}/hold")
def cnc_machine_hold(machine_id: str) -> dict:
    """Pausa immediata del movimento (anche manuale)."""
    return _machine_call(machine_id, cnc_machine.machine_feed_hold)


@app.post("/api/cnc/machines/{machine_id}/unhold")
def cnc_machine_unhold(machine_id: str) -> dict:
    """Riprende dopo la pausa immediata."""
    return _machine_call(machine_id, cnc_machine.machine_cycle_resume)


@app.get("/api/cnc/discover")
def cnc_discover(seconds: float = 3.0) -> dict:
    """Macchine Makera annunciate in rete (UDP 3333), senza digitare l'IP."""
    seconds = min(max(seconds, 0.5), 10.0)
    try:
        return {"machines": cnc_machine.discover(seconds)}
    except OSError as exc:
        raise HTTPException(
            status_code=502,
            detail=("non riesco ad ascoltare la rete (porta UDP 3333 occupata o "
                    f"bloccata dal firewall di Windows): {exc}")) from exc


class CncConnectionIn(BaseModel):
    host: str
    port: int = 2222


@app.get("/api/cnc/machines/{machine_id}/connection")
def cnc_machine_connection(machine_id: str) -> dict:
    """IP/porta della macchina Makera (null = non ancora collegata)."""
    conn = _effective_machine(machine_id).get("connection") or {}
    return {"host": conn.get("host") or None, "port": int(conn.get("port") or 2222)}


@app.post("/api/cnc/machines/{machine_id}/connection")
def cnc_machine_set_connection(machine_id: str, body: CncConnectionIn) -> dict:
    """Salva IP/porta della Makera (dalla ricerca in rete o a mano): prima
    l'unico modo era modificare il profilo JSON."""
    machine = _effective_machine(machine_id)
    if (machine.get("gcode_dialect") or "") != "smoothieware":
        raise HTTPException(status_code=422, detail="funzione riservata alle macchine Makera")
    host = body.host.strip()
    if not host or " " in host or len(host) > 253:
        raise HTTPException(status_code=422, detail="indirizzo IP non valido")
    if not 1 <= body.port <= 65535:
        raise HTTPException(status_code=422, detail="porta non valida (1..65535)")
    stored = conn_store.get_stored(machine_id) or {}
    stored.update({"host": host, "port": body.port})
    conn_store.save_config(machine_id, stored)
    _mine_add(machine_id)
    return {"host": host, "port": body.port}


@app.post("/api/cnc/machines/{machine_id}/send")
def send_machine(machine_id: str, job_id: str = "", dry_run: bool = True) -> dict:
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[machine_id]
    if not job_id:
        raise HTTPException(status_code=400, detail="job_id required")
    job = _JOBS.get(job_id)
    if not job or not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="job gcode not available")
    gcode = Path(job.gcode_path).read_text(encoding="utf-8")
    try:
        target = _effective_machine(machine_id) if _is_grbl_usb(machine) else machine
        out = cnc_machine.send_gcode(target, gcode, dry_run=dry_run)
    except Exception as exc:  # pragma: no cover
        job.status = JobStatus.FAILED
        raise HTTPException(status_code=502, detail=f"send failed: {exc}") from exc
    if dry_run:
        return out
    job.status = JobStatus.SENT
    return out


# ---------------------------------------------------------------------------
# Generatore basette PCB (CNC, 2026-11-07): pcbgen.build_pcb produce la
# basetta in SVG (unita' mm, Y verso l'alto) da misure + fori + tracce.
# POST /api/cnc/pcb: anteprima 200 {svg, width_mm, height_mm, filename,
# holes, traces, warnings} (contratto PcbPreview di pcbgen). POST
# /api/cnc/pcb/kicad: import di una basetta da file .kicad_pcb
# (multipart: file + layer F.Cu|B.Cu) via kicad_import: 200
# {params, preview} con preview della stessa forma di
# POST /api/cnc/pcb (i warning di import sono aggregati in
# preview.warnings) e params pronto per POST /api/cnc/pcb/job
# (nessun endpoint job nuovo). Verifiche in ordine: estensione,
# layer, dimensione (max 5 MB), encoding UTF-8, file non vuoto,
# poi KicadImportError (parser/mapping) e ValueError (pcbgen)
# (tutte 422, mai 500). POST
# /api/cnc/pcb/job: 201 {job_id} con job CNC gia' READY (stesso flusso di
# create_laser_box_job: SVG salvato in DESIGNS_DIR con nome univoco
# pcb_<job_id>_<filename>, G-code in GCODE_DIR, piano CNC fisso su FR4
# 1.6 mm). Errori: 404 macchina ignota, 422 parametri non validi
# (ValueError pcbgen) o toolpath fallito (mai 500 su input non validi).
#
# Piano CNC fisso (materiale mat_fr4_16, max_stepdown 0.5; utensili di
# default):
#   1. profile    tool_endmill_3  depth 1.6 stepdown 0.5  (contorno rosso;
#      col drill presente il profile salta i cerchi rossi <= punta + 0.5)
#   2. drill      tool_drill_3    depth 1.6 stepdown 0.5  (fori: cerchi
#      rossi del disegno)
#   3. engrave_2d tool_endmill_3  depth 0.1 stepdown 0.5  (tracce blu)
# depth 1.6 = spessore FR4 (profilo mat_fr4_16); stepdown 0.5 =
# max_stepdown del materiale (nessun passo piu' profondo).
# ---------------------------------------------------------------------------


class PcbParamsIn(BaseModel):
    """Misure e contenuto della basetta (contratto PcbParams di pcbgen):
    i campi assenti (None) lasciano i default del dataclass (60.0 x 40.0
    mm, raggio angoli 2.0, fori d=3.0, nessun foro/traccia, nessun test
    pattern). holes: lista di [x_mm, y_mm] (Y verso l'alto); trace_svg:
    markup SVG delle tracce (solo elementi blu di incisione)."""
    width_mm: Optional[float] = None
    height_mm: Optional[float] = None
    corner_radius_mm: Optional[float] = None
    hole_diameter_mm: Optional[float] = None
    holes: Optional[List[List[float]]] = None
    trace_svg: Optional[str] = None
    test_pattern: Optional[bool] = None


class PcbJobParamsIn(PcbParamsIn):
    """Body di POST /api/cnc/pcb/job: contratto PcbParams + machine_id
    (default "makera_z1pro", come per POST /api/cnc/jobs)."""
    machine_id: str = "makera_z1pro"


# Costanti del piano CNC fisso della basetta (vedi sezione qui sopra):
# FR4 1.6 mm (profilo mat_fr4_16) con gli utensili di default.
_PCB_MATERIAL_ID = "mat_fr4_16"
_PCB_PROFILE_TOOL = "tool_endmill_3"
_PCB_DRILL_TOOL = "tool_drill_3"
_PCB_DEPTH_MM = 1.6
_PCB_ENGRAVE_DEPTH_MM = 0.1
_PCB_STEPDOWN_MM = 0.5
_KICAD_MAX_MB = 5  # cap import .kicad_pcb (POST /api/cnc/pcb/kicad)


def _pcb_params(body: PcbParamsIn) -> pcbgen.PcbParams:
    """PcbParams dal body: i campi assenti (None) lasciano i default del
    dataclass pcbgen (stesso pattern di _box_params/_coaster_params)."""
    kwargs: dict = {}
    if body.width_mm is not None:
        kwargs["width_mm"] = body.width_mm
    if body.height_mm is not None:
        kwargs["height_mm"] = body.height_mm
    if body.corner_radius_mm is not None:
        kwargs["corner_radius_mm"] = body.corner_radius_mm
    if body.hole_diameter_mm is not None:
        kwargs["hole_diameter_mm"] = body.hole_diameter_mm
    if body.holes is not None:
        kwargs["holes"] = tuple(tuple(h) for h in body.holes)
    if body.trace_svg is not None:
        kwargs["trace_svg"] = body.trace_svg
    if body.test_pattern is not None:
        kwargs["test_pattern"] = body.test_pattern
    return pcbgen.PcbParams(**kwargs)


def _pcb_ops() -> List[Operation]:
    """Piano CNC fisso della basetta: contorno (profile), fori (drill),
    tracce (engrave_2d) su FR4 1.6 mm."""
    return [
        Operation(type=OperationType.PROFILE, tool_id=_PCB_PROFILE_TOOL,
                  depth=_PCB_DEPTH_MM, stepdown=_PCB_STEPDOWN_MM),
        Operation(type=OperationType.DRILL, tool_id=_PCB_DRILL_TOOL,
                  depth=_PCB_DEPTH_MM, stepdown=_PCB_STEPDOWN_MM),
        Operation(type=OperationType.ENGRAVE_2D, tool_id=_PCB_PROFILE_TOOL,
                  depth=_PCB_ENGRAVE_DEPTH_MM, stepdown=_PCB_STEPDOWN_MM),
    ]


def _pcb_preview_from_params(params: pcbgen.PcbParams) -> dict:
    """build_pcb -> dict di anteprima (stessa semantica 422 di POST
    /api/cnc/pcb): ValueError di pcbgen (misure/raggio/diametro foro
    fuori intervallo, foro che esce dal contorno (bordo dritto o angolo
    arrotondato), fori sovrapposti, trace_svg troppo grande/non valida o
    fuori dai limiti) -> 422 col motivo (mai 500)."""
    try:
        return pcbgen.build_pcb(params)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/cnc/pcb")
def cnc_pcb_preview(body: PcbParamsIn) -> dict:
    """Anteprima della basetta: SVG (unita' mm, Y verso l'alto) +
    dimensioni + filename + fori/tracce/avvisi (contratto PcbPreview di
    pcbgen). ValueError di pcbgen (misure/raggio/diametro foro fuori
    intervallo, foro che esce dal contorno (bordo dritto o angolo
    arrotondato), fori sovrapposti, trace_svg troppo grande/non valida o
    fuori dai limiti) -> 422 col
    motivo (mai 500)."""
    return _pcb_preview_from_params(_pcb_params(body))


@app.post("/api/cnc/pcb/kicad")
def cnc_pcb_kicad(file: UploadFile = File(...),
                  layer: str = Form("F.Cu")) -> dict:
    """Import di una basetta da file KiCad .kicad_pcb (multipart:
    file + layer F.Cu|B.Cu): kicad_import.parse_kicad_pcb converte
    contorno/fori/tracce in PcbParams (basetta traslata sull'origine)
    e l'anteprima usa lo stesso helper di POST /api/cnc/pcb. 200
    {params, preview}: preview della stessa forma di POST /api/cnc/pcb
    con i warning di import aggregati in preview.warnings; params nel
    contratto PcbParams (body di POST /api/cnc/pcb/job, nessun endpoint
    job nuovo). Verifiche in ordine: estensione .kicad_pcb, layer,
    dimensione (max 5 MB), encoding UTF-8, file non vuoto, poi
    KicadImportError (parser/mapping) e ValueError (pcbgen) - tutte 422
    con dettaglio italiano (mai 500)."""
    filename = file.filename or ""
    if not filename.lower().endswith(".kicad_pcb"):
        raise HTTPException(
            status_code=422, detail="il file deve essere .kicad_pcb")
    if layer not in ("F.Cu", "B.Cu"):
        raise HTTPException(
            status_code=422, detail="layer non valido: usa F.Cu o B.Cu")
    data = file.file.read()
    if len(data) > _KICAD_MAX_MB * 1024 * 1024:
        raise HTTPException(
            status_code=422, detail="file troppo grande (max 5 MB)")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=422, detail="file non valido (encoding)") from exc
    if not text.strip():
        raise HTTPException(status_code=422, detail="file vuoto")
    try:
        params, import_warnings = kicad_import.parse_kicad_pcb(
            text, layer=layer)
    except kicad_import.KicadImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    preview = _pcb_preview_from_params(params)
    # I warning di import (foro obround / pad esclusi / zone) vanno in
    # preview.warnings dopo quelli di pcbgen (contratto frontend).
    preview["warnings"] = list(preview.get("warnings", [])) \
        + list(import_warnings)
    return {
        "params": {
            "width_mm": params.width_mm,
            "height_mm": params.height_mm,
            "corner_radius_mm": params.corner_radius_mm,
            "hole_diameter_mm": params.hole_diameter_mm,
            "holes": [[x, y] for (x, y) in params.holes],
            "trace_svg": params.trace_svg,
            "test_pattern": params.test_pattern,
        },
        "preview": preview,
    }


@app.post("/api/cnc/pcb/gerber")
async def cnc_pcb_gerber(copper: UploadFile = File(...), outline: Optional[UploadFile] = File(None),
                         drill: Optional[UploadFile] = File(None), tool_d: float = Form(0.2),
                         side: str = Form("sopra")) -> dict:
    """Basetta da Gerber (rame) + contorno + Excellon (fori), da qualsiasi
    programma: stessa risposta {params, preview} dell'import KiCad."""
    if not 0.05 <= tool_d <= 1.0:
        raise HTTPException(status_code=422, detail="incisore fra 0,05 e 1 mm")

    async def text_of(f: Optional[UploadFile]) -> Optional[str]:
        if f is None:
            return None
        data = await f.read()
        if len(data) > _KICAD_MAX_MB * 1024 * 1024:
            raise HTTPException(status_code=422, detail="file troppo grande (max 5 MB)")
        return data.decode("utf-8", errors="replace")

    try:
        params, warns = await asyncio.to_thread(
            gerber_import.import_gerber, await text_of(copper), await text_of(outline),
            await text_of(drill), tool_d, side == "sotto")
    except gerber_import.GerberError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    preview = _pcb_preview_from_params(params)
    preview["warnings"] = list(preview.get("warnings", [])) + list(warns)
    return {
        "params": {
            "width_mm": params.width_mm,
            "height_mm": params.height_mm,
            "corner_radius_mm": params.corner_radius_mm,
            "hole_diameter_mm": params.hole_diameter_mm,
            "holes": [[x, y] for (x, y) in params.holes],
            "trace_svg": params.trace_svg,
            "test_pattern": params.test_pattern,
        },
        "preview": preview,
    }


# ---------------------------------------------------------------------------
# Spianatura (cnc/facing, 2026-11-14): pezzo grezzo o piano di sacrificio a
# spessore preciso, senza CAM. POST /api/cnc/facing/preview -> {summary,
# warnings, preview} (nessun job); POST /api/cnc/facing/job -> {job_id}
# READY (G-code col post della macchina, preview dalla stessa sequenza di
# moves). 404 macchina ignota/non CNC, 422 parametri non validi.
# ---------------------------------------------------------------------------


class FacingIn(BaseModel):
    machine_id: str
    width: float
    length: float
    stock_height: float
    final_height: float
    tool_dia: float = 3.175
    stepover_pct: float = 60.0
    pass_depth: float = 0.5
    feed: float = 800.0
    plunge_feed: float = 200.0
    rpm: int = 10000
    safe_z: float = 5.0


def _facing_build(body: FacingIn):
    from .services.cnc import facing as cnc_facing

    machine = MACHINES.get(body.machine_id)
    if machine is None or machine.process != Process.CNC:
        raise HTTPException(status_code=404, detail="macchina CNC non trovata")
    m = machine.model_dump()
    p = cnc_facing.FacingParams(**body.model_dump(exclude={"machine_id"}))
    max_rpm = ((m.get("spindle") or {}).get("max_rpm") or 0)
    warnings: List[str] = []
    if max_rpm and p.rpm > max_rpm:
        warnings.append(f"Giri ridotti a {max_rpm} (massimo del mandrino di {machine.name}).")
        p.rpm = int(max_rpm)
    try:
        moves, info = cnc_facing.build_moves(p)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    warnings = cnc_facing.warnings_for(p, info, m.get("bed") or {}) + warnings
    gcode = cnc_pipeline._select_postprocessor(m).to_gcode(moves)
    work, rapid, _pos = cnc_pipeline._preview_paths(moves, "facing", "T1")
    preview = {
        "unit": "mm",
        "machine_id": machine.id,
        "paths": work + rapid,
        "est_time_min": info["est_time_min"],
        "bounds": {"min_x": 0.0, "min_y": 0.0, "max_x": round(p.width, 3),
                   "max_y": round(p.length, 3), "width": round(p.width, 3),
                   "height": round(p.length, 3)},
        "design_size": {"width": round(p.width, 3), "height": round(p.length, 3)},
        "warnings": warnings,
    }
    return machine, p, info, gcode, preview


# ---------------------------------------------------------------------------
# CNC idee pronte + velocita' e avanzamenti (2026-11-21, services/cnc/ideas,
# cam, feeds): un passo = una fresa = un file G-code (fra un passo e l'altro
# si cambia fresa e si rifa' lo zero Z).
# ---------------------------------------------------------------------------


def _cnc_machine(machine_id: str) -> MachineProfile:
    machine = MACHINES.get(machine_id)
    if machine is None or machine.process != Process.CNC:
        raise HTTPException(status_code=404, detail="macchina CNC non trovata")
    return machine


@app.get("/api/cnc/feeds/materials")
def cnc_feed_materials() -> dict:
    from .services.cnc import feeds as cnc_feeds
    return {"materials": cnc_feeds.materials()}


@app.get("/api/cnc/feeds")
def cnc_feeds_recommend(machine_id: str, material: str, tool_d: float = 3.175, flutes: int = 2,
                        tool_type: str = "endmill") -> dict:
    from .services.cnc import feeds as cnc_feeds
    machine = _cnc_machine(machine_id)
    try:
        return cnc_feeds.recommend(machine.model_dump(), material, tool_d, flutes, tool_type)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class CncIdeaIn(BaseModel):
    kind: str
    params: dict = {}
    machine_id: str
    material: str = "legno_duro"
    tool_d: float = 3.175
    v_angle: float = 60.0
    flutes: int = 2


@app.get("/api/cnc/ideas/kinds")
def cnc_idea_kinds() -> dict:
    from .services.cnc import ideas as cnc_ideas
    return {"kinds": cnc_ideas.kinds()}


def _cnc_idea_build(body: CncIdeaIn) -> tuple:
    from .services.cnc import ideas as cnc_ideas
    machine = _cnc_machine(body.machine_id)
    if not 0.3 <= body.tool_d <= 12.7:
        raise HTTPException(status_code=422, detail="Diametro della fresa fra 0,3 e 12,7 mm.")
    try:
        res = cnc_ideas.build(body.kind, body.params, machine.model_dump(), body.material,
                              body.tool_d, body.v_angle, body.flutes)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return machine, res


def _cnc_idea_summary(res: dict) -> dict:
    steps = []
    for i, s in enumerate(res["steps"]):
        rec = s["rec"]
        steps.append({"index": i, "sheet": s["sheet"], "title": s["title"], "tool": s["tool"],
                      "tool_name": s["tool_name"], "what": s["what"],
                      "est_time_min": s["est_time_min"], "stock": list(s["stock"]),
                      "rpm": rec["rpm"], "feed": rec["feed"], "stepdown": rec["stepdown"]})
    return {"pngs": [base64.b64encode(b).decode() for b in res["pngs"]], "steps": steps,
            "notes": res["notes"], "thickness": res["thickness"], "sheets": res["sheets"],
            "total_min": round(sum(s["est_time_min"] for s in res["steps"]), 1)}


@app.post("/api/cnc/ideas/preview")
def cnc_idea_preview(body: CncIdeaIn) -> dict:
    _machine, res = _cnc_idea_build(body)
    return _cnc_idea_summary(res)


@app.post("/api/cnc/ideas/job", status_code=201)
def cnc_idea_job(body: CncIdeaIn) -> dict:
    machine, res = _cnc_idea_build(body)
    out = _cnc_idea_summary(res)
    base = f"{body.kind}_{uuid.uuid4().hex[:4]}"
    dest = DESIGNS_DIR / f"cncidea_{base}.json"
    dest.write_text(json.dumps({k: v for k, v in body.model_dump().items() if k != "params"}
                               | {"params": {k: v for k, v in body.params.items()
                                             if not (isinstance(v, str) and len(v) > 2000)}},
                               indent=2), encoding="utf-8")
    multi = len(res["steps"]) > 1
    for i, s in enumerate(res["steps"]):
        job_id = uuid.uuid4().hex[:8]
        tool_tag = "V" if s["tool"] == "v" else f"fresa{body.tool_d:g}"
        name = f"{base}_passo{i + 1}_{tool_tag}" if multi else f"{base}_{tool_tag}"
        gcode_file = GCODE_DIR / f"{job_id}.nc"
        gcode_file.write_text(s["gcode"], encoding="utf-8")
        work, rapid, _pos = cnc_pipeline._preview_paths(s["moves"], "cnc", s["tool"])
        w, h = s["stock"]
        preview = {"unit": "mm", "machine_id": machine.id, "paths": work + rapid,
                   "est_time_min": s["est_time_min"],
                   "bounds": {"min_x": 0.0, "min_y": 0.0, "max_x": w, "max_y": h,
                              "width": w, "height": h},
                   "design_size": {"width": w, "height": h}, "warnings": res["notes"]}
        job = Job(id=job_id, name=name, process=Process.CNC, design_file=str(dest),
                  machine_id=machine.id, status=JobStatus.READY, created=_now(),
                  gcode_path=str(gcode_file), preview=preview)
        _JOBS[job_id] = job
        out["steps"][i]["job_id"] = job_id
        out["steps"][i]["name"] = name
    _prune_jobs()
    return out


@app.post("/api/cnc/facing/preview")
def cnc_facing_preview(body: FacingIn) -> dict:
    _machine, _p, info, _gcode, preview = _facing_build(body)
    return {"summary": info, "warnings": preview["warnings"], "preview": preview}


@app.post("/api/cnc/facing/job", status_code=201)
def cnc_facing_job(body: FacingIn) -> dict:
    machine, p, info, gcode, preview = _facing_build(body)
    job_id = uuid.uuid4().hex[:8]
    name = f"spianatura_{p.width:g}x{p.length:g}_a_{p.final_height:g}mm"
    dest = DESIGNS_DIR / f"facing_{job_id}.json"
    dest.write_text(json.dumps(body.model_dump(), indent=2), encoding="utf-8")
    gcode_file = GCODE_DIR / f"{job_id}.nc"
    gcode_file.write_text(gcode, encoding="utf-8")
    job = Job(id=job_id, name=name, process=Process.CNC, design_file=str(dest),
              machine_id=machine.id, status=JobStatus.READY, created=_now(),
              gcode_path=str(gcode_file), preview=preview)
    _JOBS[job_id] = job
    _prune_jobs()
    return {"job_id": job_id, "summary": info}


@app.post("/api/cnc/pcb/job", status_code=201)
def create_cnc_pcb_job(body: PcbJobParamsIn) -> dict:
    """Job CNC reale dalla basetta generata (stesso flusso di
    create_laser_box_job): l'SVG e' salvato in DESIGNS_DIR con nome
    univoco (pcb_<job_id>...), il G-code in GCODE_DIR e il job nasce
    subito READY col piano CNC fisso profile/drill/engrave_2d sul FR4
    1.6 mm (materiale mat_fr4_16, utensili tool_endmill_3 +
    tool_drill_3). Risponde {job_id} (contratto frontend): dettaglio,
    preview e G-code sugli endpoint esistenti GET /api/cnc/jobs/{id}
    [/preview|/gcode]; invio su POST /api/cnc/machines/{id}/send.
    Errori: 404 macchina ignota, 422 parametri non validi (ValueError
    pcbgen) o basetta fuori dall'area di lavoro, o toolpath fallito
    (mai 500 su input non validi)."""
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[body.machine_id]
    try:
        pcb = pcbgen.build_pcb(_pcb_params(body))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # La basetta deve stare dentro il piano di lavoro della macchina.
    bed = machine.bed or {}
    bed_x, bed_y = float(bed.get("x") or 0), float(bed.get("y") or 0)
    if (bed_x and bed_y
            and (pcb["width_mm"] > bed_x or pcb["height_mm"] > bed_y)):
        raise HTTPException(
            status_code=422,
            detail=(f"basetta {pcb['width_mm']:g}x{pcb['height_mm']:g} mm esce "
                    f"dall'area di lavoro di {machine.id} "
                    f"({bed_x:g} x {bed_y:g} mm)"),
        )

    ops = _pcb_ops()
    material = MATERIALS.get(_PCB_MATERIAL_ID)
    material = material.model_dump() if material is not None else None
    job_id = uuid.uuid4().hex[:8]
    # Nome design univoco: prefisso pcb_<job_id> anti-sovrascrittura,
    # suffisso leggibile (stesso pattern di box_<id>_ / fdm_<id>_).
    design_name = f"pcb_{job_id}_{pcb['filename']}"
    dest = DESIGNS_DIR / design_name
    dest.write_text(pcb["svg"], encoding="utf-8")

    job = Job(
        id=job_id,
        name=pcb["filename"].removesuffix(".svg"),
        process=Process.CNC,
        design_file=str(dest),
        machine_id=body.machine_id,
        operations=ops,
        status=JobStatus.DRAFT,
        created=_now(),
    )
    _JOBS[job_id] = job
    _prune_jobs()

    try:
        result = cnc_pipeline.generate(dest, machine, ops, TOOLS,
                                       material=material,
                                       origin="bottom_left")
    except Exception as exc:
        job.status = JobStatus.FAILED
        raise HTTPException(
            status_code=422, detail=f"toolpath failed: {exc}") from exc

    gcode_file = GCODE_DIR / f"{job_id}.nc"
    gcode_file.write_text(result["gcode"], encoding="utf-8")
    job.gcode_path = str(gcode_file)
    job.preview = result["preview"]
    # Avvisi di progetto (pcbgen: es. nota fisica sulle tracce) prima di
    # quelli del toolpath (pipeline).
    job.preview["warnings"] = (list(pcb["warnings"])
                               + list(job.preview["warnings"]))
    job.status = JobStatus.READY
    return {"job_id": job_id}

# ---------------------------------------------------------------------------
# Laser (fase 2): endpoint speculare al CNC, prefisso /api/laser.
# I job laser vivono nello stesso _JOBS (process=Process.LASER); il G-code e'
# in GCODE_DIR con estensione .nc.
# ---------------------------------------------------------------------------


@app.post("/api/laser/jobs", status_code=201)
def create_laser_job(
    file: UploadFile = File(...),
    machine_id: Optional[str] = Query(None),
    operations: Optional[str] = Query(None),
    power: float = Query(0),
    plan: Optional[str] = Query(None),
    machine_id_form: Optional[str] = Form(None, alias="machine_id"),
    operations_form: Optional[str] = Form(None, alias="operations"),
    plan_form: Optional[str] = Form(None, alias="plan"),
) -> dict:
    """Come /api/cnc/jobs: parametri in query o nel form multipart (prima
    quelli del form venivano ignorati: sempre Mecpow + sola incisione)."""
    machine_id = machine_id_form or machine_id or "mecpow_x5pro"
    operations = operations_form or operations or "engrave_2d"
    plan = plan_form or plan
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[machine_id]
    material, origin = None, "design"
    if plan:
        ops, material, origin = _parse_plan(plan, _default_laser_tool(machine), laser=True)
    else:
        # power (query, %): se >0 imposta Operation.power su ogni op; altrimenti
        # ogni op cade sul default_power del profilo (laser.default_power).
        ops = _simple_ops(operations, _default_laser_tool(machine), OperationType.ENGRAVE_2D,
                          power=power if power > 0 else None)

    design_name = Path(file.filename or "design.dxf").name
    dest = DESIGNS_DIR / design_name
    dest.write_bytes(file.file.read())

    job_id = uuid.uuid4().hex[:8]
    job = Job(
        id=job_id,
        name=design_name,
        process=Process.LASER,
        design_file=str(dest),
        machine_id=machine_id,
        operations=ops,
        status=JobStatus.DRAFT,
        created=_now(),
    )
    _JOBS[job_id] = job
    _prune_jobs()

    try:
        result = laser_pipeline.generate(dest, machine, ops, TOOLS,
                                         material=material, origin=origin)
    except Exception as exc:  # pragma: no cover
        job.status = JobStatus.FAILED
        raise HTTPException(status_code=422, detail=f"toolpath failed: {exc}") from exc

    gcode_file = GCODE_DIR / f"{job_id}.nc"
    gcode_file.write_text(result["gcode"], encoding="utf-8")
    job.gcode_path = str(gcode_file)
    job.preview = result["preview"]
    job.status = JobStatus.READY
    return _job_payload(job, include_preview=True)


def _get_laser_job(job_id: str) -> Job:
    job = _JOBS.get(job_id)
    if not job or job.process != Process.LASER:
        raise HTTPException(status_code=404, detail="laser job not found")
    return job


@app.get("/api/laser/jobs")
def list_laser_jobs() -> List[dict]:
    # CNC e laser condividono _JOBS: filtro per processo per non mescolare.
    return [_job_payload(j, include_preview=True)
            for j in _JOBS.values() if j.process == Process.LASER]


@app.get("/api/laser/jobs/{job_id}")
def get_laser_job(job_id: str) -> dict:
    return _job_payload(_get_laser_job(job_id), include_preview=True)


@app.get("/api/laser/jobs/{job_id}/gcode", response_class=PlainTextResponse)
def get_laser_gcode(job_id: str) -> str:
    job = _get_laser_job(job_id)
    if not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="gcode not available")
    # read_bytes+decode (non read_text): nessun universal-newline CRLF->LF
    # cosi' il G-code resta byte-identico al file (import as-is).
    return Path(job.gcode_path).read_bytes().decode("utf-8")


@app.get("/api/laser/jobs/{job_id}/preview")
def get_laser_preview(job_id: str) -> dict:
    return _get_laser_job(job_id).preview or {}


# ------------------------------------------------ invio Grbl con controllo (2026-11-21)


@app.get("/api/grbl/{machine_id}/stream")
def grbl_stream_status(machine_id: str) -> dict:
    """Avanzamento dell'invio in corso (null se nessuno)."""
    from .services.cnc import grbl_stream
    s = grbl_stream.get(machine_id)
    return {"stream": s.info() if s else None}


class _GrblCtrl(BaseModel):
    cmd: str


@app.post("/api/grbl/{machine_id}/control")
def grbl_stream_control(machine_id: str, body: _GrblCtrl, request: Request) -> dict:
    """pause | resume | stop | feed+ | feed- | feed0 | power+ | power- | power0"""
    if body.cmd not in ("pause", "stop"):
        _require_presence(request)
    from .services.cnc import grbl_stream
    s = grbl_stream.get(machine_id)
    if s is None:
        raise HTTPException(status_code=404, detail="nessun invio in corso")
    try:
        s.control(body.cmd)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"stream": s.info()}


@app.post("/api/laser/machines/{machine_id}/send")
def send_laser_machine(machine_id: str, job_id: str = "", dry_run: bool = True) -> dict:
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[machine_id]
    if not job_id:
        raise HTTPException(status_code=400, detail="job_id required")
    job = _get_laser_job(job_id)
    if not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="job gcode not available")
    gcode = Path(job.gcode_path).read_text(encoding="utf-8")
    if machine.gcode_dialect in _FILE_ONLY_DIALECTS and not dry_run:
        raise HTTPException(status_code=422, detail=_file_only_detail(machine))
    try:
        if laser_xtool.is_xtool(machine.model_dump()) and not dry_run:
            # xTool D1 / D1 Pro in rete (2026-12-11, services/laser/xtool.py)
            out = laser_xtool.send(_effective_machine(machine_id), gcode)
        else:
            target = _effective_machine(machine_id) if _is_grbl_usb(machine) else machine
            out = laser_machine.send_gcode(target, gcode, dry_run=dry_run)
    except Exception as exc:  # pragma: no cover
        job.status = JobStatus.FAILED
        raise HTTPException(status_code=502, detail=f"send failed: {exc}") from exc
    if dry_run:
        return out
    job.status = JobStatus.SENT
    return out

# ---------------------------------------------------------------------------
# Laser: idee, foto incise, griglia di prova, copie/incastro, prova del
# riquadro (2026-11-21, services/laser/ideas.py + raster.py).
#   GET  /api/laser/ideas/kinds          tipi e campi
#   GET  /api/laser/presets?machine_id=  materiali con potenza/velocita'
#   POST /api/laser/ideas/preview        vista dall'alto + misure + avvisi
#   POST /api/laser/ideas/job            201 job laser READY
#   POST /api/laser/jobs/{id}/frame      prova del riquadro (anche per i
#                                        job del flusso "Disegno")
# ---------------------------------------------------------------------------

class LaserIdeaIn(BaseModel):
    kind: str
    params: Dict[str, Any] = {}
    machine_id: str = "mecpow_x5pro"
    material: str = "compensato_3"
    quality: str = "normale"
    overrides: Dict[str, Any] = {}
    copies: int = 1
    sheet_w: Optional[float] = None
    sheet_h: Optional[float] = None
    spacing: float = 3.0
    nesting: bool = True
    rotate90: bool = False
    cut: bool = True


def _laser_machine(machine_id: str) -> MachineProfile:
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    m = MACHINES[machine_id]
    if m.process != Process.LASER:
        raise HTTPException(status_code=404, detail=f"{m.name} non e' un laser")
    if m.gcode_dialect.endswith("_galvo"):
        # i galvo non leggono G-code: si comandano dalla scheda Cristallo
        raise HTTPException(status_code=422, detail=f"{m.name} è un laser galvo e non usa il G-code: "
                            "usalo dalla scheda «Cristallo» della pagina Laser")
    return m


def _laser_idea_program(body: LaserIdeaIn, machine: MachineProfile, for_export: bool = False):
    md = machine.model_dump()
    if not 1 <= body.copies <= 200:
        raise ValueError("Copie: da 1 a 200.")
    if not 0 <= body.spacing <= 50:
        raise ValueError("Distanza fra i pezzi: da 0 a 50 mm.")
    bed = md.get("bed") or {}
    sw = float(body.sheet_w or bed.get("x") or 300)
    sh = float(body.sheet_h or bed.get("y") or 300)
    if sw <= 0 or sh <= 0:
        raise ValueError("Misure del foglio non valide.")
    # le idee a più pezzi si dispongono sul foglio scelto, non su tutto il piano
    md["bed"] = {**bed, "x": sw, "y": sh}
    prog = laser_ideas.build(body.kind, body.params, md, body.material, body.overrides, body.quality,
                             body.cut, for_export=for_export)
    notes = list(prog.notes)
    x0, y0, x1, y1 = prog.bounds()
    if body.copies > 1:
        prog, placed, more = laser_raster.nest(prog, body.copies, sw, sh, body.spacing, 2.0,
                                               body.nesting, body.rotate90)
        notes += more
    else:
        prog = prog.moved_to_origin(2.0)
        placed = 1
        if x1 - x0 + 4 > sw or y1 - y0 + 4 > sh:
            notes.append(f"Il pezzo ({x1 - x0:.0f} x {y1 - y0:.0f} mm) è più grande del foglio "
                         f"({sw:.0f} x {sh:.0f} mm).")
    prog.notes = notes
    return prog, placed, (sw, sh)


@app.get("/api/laser/ideas/kinds")
def laser_ideas_kinds() -> dict:
    return {"kinds": laser_ideas.kinds()}


@app.get("/api/laser/presets")
def laser_presets(machine_id: str = "mecpow_x5pro") -> dict:
    m = _laser_machine(machine_id)
    md = m.model_dump()
    return {"materials": laser_ideas.presets(md),
            "s_max": (md.get("laser") or {}).get("s_max")}


@app.post("/api/laser/ideas/preview")
def laser_ideas_preview(body: LaserIdeaIn) -> dict:
    machine = _laser_machine(body.machine_id)
    try:
        prog, placed, sheet = _laser_idea_program(body, machine)
        _g, minutes = laser_raster.program_gcode(prog, machine.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    x0, y0, x1, y1 = prog.bounds()
    return {"png_b64": base64.b64encode(laser_raster.program_png(
                prog, sheet if body.copies > 1 else None)).decode("ascii"),
            "width_mm": round(x1 - x0, 1), "height_mm": round(y1 - y0, 1),
            "placed": placed, "copies": body.copies, "sheet": list(sheet),
            "est_time_min": round(minutes, 1), "notes": prog.notes}


@app.post("/api/laser/ideas/svg")
def laser_ideas_svg(body: LaserIdeaIn) -> Response:
    """Lo stesso lavoro come SVG (mm) da aprire in Bambu Suite, salvare come
    .lac e caricare su MakerWorld (o in LightBurn / xTool): colori per
    lavorazione, vedi laser_raster.program_svg."""
    machine = _laser_machine(body.machine_id)
    try:
        prog, _placed, _sheet = _laser_idea_program(body, machine, for_export=True)
        svg = laser_raster.program_svg(prog, f"FabCompass - {body.kind}")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    name = re.sub(r"[^a-z0-9_-]+", "_", body.kind.lower()) or "laser"
    return Response(content=svg, media_type="image/svg+xml", headers={
        "Content-Disposition": f'attachment; filename="orcaforge_{name}.svg"'})


@app.post("/api/laser/ideas/job", status_code=201)
async def create_laser_idea_job(body: LaserIdeaIn) -> dict:
    machine = _laser_machine(body.machine_id)
    try:
        prog, placed, sheet = await asyncio.to_thread(_laser_idea_program, body, machine)
        gcode, minutes = await asyncio.to_thread(laser_raster.program_gcode, prog, machine.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    job_id = uuid.uuid4().hex[:8]
    name = f"{body.kind}_{job_id}"
    png = DESIGNS_DIR / f"laser_{name}.png"
    await asyncio.to_thread(png.write_bytes,
                            laser_raster.program_png(prog, sheet if body.copies > 1 else None))
    gfile = GCODE_DIR / f"{job_id}.nc"
    await asyncio.to_thread(gfile.write_text, gcode, "utf-8")
    preview = laser_raster.program_preview(prog, machine.id)
    preview["est_time_min"] = round(minutes, 1)
    job = Job(id=job_id, name=name, process=Process.LASER, design_file=str(png),
              machine_id=machine.id, status=JobStatus.READY, created=_now(),
              gcode_path=str(gfile), preview=preview)
    _JOBS[job_id] = job
    _prune_jobs()
    return _job_payload(job, include_preview=True)


# laser che da FabCompass ricevono solo il file (xTool S1/F1/P2, CO2 Ruida, K40)
_FILE_ONLY_DIALECTS = ("xtool_xcs", "file_only")


def _file_only_detail(machine: MachineProfile) -> str:
    app_name = (machine.connection or {}).get("app") or "il programma della macchina"
    return (f"{machine.name}: da FabCompass non si manda (la sua scheda non legge questo G-code o il "
            f"protocollo è poco conosciuto). Scarica il disegno (SVG) e aprilo in {app_name}.")


class _XToolHost(BaseModel):
    host: str


@app.get("/api/laser/xtool/{machine_id}")
def xtool_info(machine_id: str) -> dict:
    """Indirizzo salvato della xTool (D1 / D1 Pro)."""
    m = _effective_machine(machine_id)
    if not laser_xtool.is_xtool(m):
        raise HTTPException(status_code=422, detail="non è una xTool che si comanda in rete")
    return {"host": (m.get("connection") or {}).get("host") or None}


@app.post("/api/laser/xtool/{machine_id}/host")
def xtool_host(machine_id: str, body: _XToolHost) -> dict:
    """Salva l'indirizzo e prova se risponde (anche se non risponde si
    salva: magari il laser e' spento)."""
    m = _effective_machine(machine_id)
    if not laser_xtool.is_xtool(m):
        raise HTTPException(status_code=422, detail="non è una xTool che si comanda in rete")
    host = body.host.strip()
    if not re.fullmatch(r"[A-Za-z0-9.\-]{1,253}", host):
        raise HTTPException(status_code=422, detail="indirizzo non valido (per esempio 192.168.1.50)")
    conn_store.save_config(machine_id, {"type": "xtool", "host": host, "port": laser_xtool.PORT})
    _mine_add(machine_id)
    return {"host": host, **laser_xtool.check(host)}


@app.post("/api/laser/jobs/{job_id}/frame")
def laser_frame(job_id: str, machine_id: str = "", mode: str = "spento",
                dry_run: bool = True) -> dict:
    """Prova del riquadro: la testa gira attorno al lavoro ("spento") o
    con il raggio all'1% ("luce") per vedere dove incidera', prima di
    iniziare. Default dry_run (niente macchina)."""
    job = _get_laser_job(job_id)
    machine = _laser_machine(machine_id or job.machine_id)
    if mode not in ("spento", "luce"):
        raise HTTPException(status_code=422, detail="mode: spento o luce")
    b = (job.preview or {}).get("bounds") or {}
    if not b or b.get("max_x") is None:
        raise HTTPException(status_code=422, detail="il lavoro non ha un ingombro")
    if machine.gcode_dialect in _FILE_ONLY_DIALECTS and not dry_run:
        raise HTTPException(status_code=422, detail=_file_only_detail(machine))
    if laser_xtool.is_xtool(machine.model_dump()):
        # xTool: riquadro con la croce rossa, da dove e' la testa
        jg = Path(job.gcode_path).read_text(encoding="utf-8") if job.gcode_path else ""
        if dry_run:
            fr = laser_xtool.frame(laser_xtool.adapt(jg, machine.model_dump()), machine.model_dump())
            return {"dry_run": True, "gcode": fr, "bounds": b,
                    "message": "Dry-run: nessun comando inviato alla macchina."}
        try:
            out = laser_xtool.send_frame(_effective_machine(machine.id), jg)
        except Exception as exc:  # pragma: no cover
            raise HTTPException(status_code=502, detail=f"invio non riuscito: {exc}") from exc
        out["bounds"] = b
        return out
    gcode = laser_raster.frame_gcode((b["min_x"], b["min_y"], b["max_x"], b["max_y"]),
                                     machine.model_dump(), mode)
    try:
        out = laser_machine.send_gcode(machine, gcode, dry_run=dry_run)
    except Exception as exc:  # pragma: no cover
        raise HTTPException(status_code=502, detail=f"invio non riuscito: {exc}") from exc
    out = dict(out) if isinstance(out, dict) else {"result": out}
    out["gcode"] = gcode
    out["bounds"] = b
    return out


# ---------------------------------------------------------------------------
# Generatore di casse (laser, 2026-11-05): piattina 2D dalle misure
# (boxgen.build_box: spalle angolari + linguette sul fondo) + job laser
# reale attraverso la pipeline esistente. L'SVG e' di taglio (stroke rosso)
# e la pipeline laser lo legge come "cut": l'operazione e' `profile` con
# offset esterno kerf/2 (diameter del tool = kerf della cassa), cosi'
# sommato al pannello gia' ridotto del kerf la geometria resta quella
# progettata.
# POST /api/laser/box: 200 con la preview {svg, width_mm, height_mm,
# filename} (contratto BoxFlatPreview, frontend/src/api/client.ts).
# POST /api/laser/box/job: 201 {job_id} con job gia' READY (il frontend
# fa polling su GET /api/laser/jobs/{id}); 404 macchina ignota, 422 misure
# non valide (ValueError boxgen) o toolpath fallito (mai 500).
# ---------------------------------------------------------------------------


class BoxParamsIn(BaseModel):
    """Misure della cassa in mm (contratto BoxParams di client.ts):
    kerf/finger_size assenti o None = default del dataclass BoxParams
    (0.2 / 10.0); il frontend manda finger_size=null per "vuoto = auto".
    lid=True aggiunge il pannello piatto del coperchio; dividers
    (assente/None = default 0 del dataclass) aggiunge i pannelli
    divisori interni che attraversano la depth."""
    width: float
    depth: float
    height: float
    thickness: float
    kerf: Optional[float] = None
    finger_size: Optional[float] = None
    lid: bool = False
    dividers: Optional[int] = None
    dividers_horiz: int = 0
    # con la macchina i pannelli si incastrano sul suo piano (anche girati)
    # e, se non ci stanno tutti, si dividono in piu' fogli
    machine_id: Optional[str] = None


class BoxJobParamsIn(BoxParamsIn):
    machine_id: str


def _box_sheets(p: boxgen.BoxParams, machine_id: Optional[str]) -> Optional[list]:
    if not machine_id:
        return None
    m = MACHINES.get(machine_id)
    if m is None:
        raise HTTPException(status_code=404, detail="machine not found")
    bx, by = float(m.bed.get("x") or 0), float(m.bed.get("y") or 0)
    if bx <= 0 or by <= 0:
        return None
    return boxgen.layout_sheets(p, bx, by)


def _box_params(body: BoxParamsIn) -> boxgen.BoxParams:
    """BoxParams dal body: i campi assenti (None) lasciano i default del
    dataclass (kerf 0.2, finger_size 10.0)."""
    kwargs: dict = {
        "width": body.width,
        "depth": body.depth,
        "height": body.height,
        "thickness": body.thickness,
        "lid": body.lid,
        "dividers_horiz": body.dividers_horiz,
    }
    if body.kerf is not None:
        kwargs["kerf"] = body.kerf
    if body.finger_size is not None:
        kwargs["finger_size"] = body.finger_size
    if body.dividers is not None:
        kwargs["dividers"] = body.dividers
    return boxgen.BoxParams(**kwargs)


def _box_flat_size(svg: str) -> tuple:
    """(width_mm, height_mm) della piattina dal <svg> root (convenzione
    boxgen: width/height in mm)."""
    m = re.search(r'width="([0-9.]+)mm" height="([0-9.]+)mm"', svg)
    if not m:
        raise ValueError("SVG boxgen senza dimensioni mm valide")
    return float(m.group(1)), float(m.group(2))


def _box_name(dims: tuple, lid: bool) -> str:
    """Nome leggibile della cassa (name del job e base del filename):
    es. box_120_90_50mm (con _lid se c'e' il coperchio)."""
    s = "_".join(f"{v:g}" for v in dims)
    return f"box_{s}mm" + ("_lid" if lid else "")


def _box_laser_tool(machine: MachineProfile, kerf: float) -> Tool:
    """Tool laser per il taglio della cassa: lo stesso tool di default
    della macchina (feeds inclusi) ma con diameter = kerf della cassa,
    cosi' l'offset esterno profile (kerf/2) coincide con la geometria
    gia' ridotta del kerf (giunzioni a quota)."""
    base = TOOLS.get(_default_laser_tool(machine))
    feeds = dict(base.feeds) if base is not None else {}
    feeds.setdefault("profile", 200.0)
    feeds.setdefault("engrave", 1500.0)
    return Tool(
        id=base.id if base is not None else "laser_default",
        name=f"{base.name} (kerf cassa {kerf:g}mm)" if base is not None
        else f"Laser (kerf cassa {kerf:g}mm)",
        type="laser",
        diameter=kerf,
        feeds=feeds,
    )


@app.post("/api/laser/box")
def laser_box_preview(body: BoxParamsIn) -> dict:
    """Anteprima della piattina: SVG di taglio (unita' mm) + dimensioni
    complessive in mm + filename. ValueError di boxgen (misure non
    valide) -> 422 col motivo (mai 500)."""
    try:
        p = _box_params(body)
        sheets = _box_sheets(p, body.machine_id)
        svg = sheets[0]["svg"] if sheets else boxgen.build_box(p)
        w_mm, h_mm = _box_flat_size(svg)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out = {
        "svg": svg,
        "width_mm": round(w_mm, 3),
        "height_mm": round(h_mm, 3),
        "filename": _box_name((p.width, p.depth, p.height), p.lid) + ".svg",
    }
    if sheets:
        out["sheets"] = [{**sh, "labels": [boxgen.panel_label(n) for n in sh["panels"]]}
                         for sh in sheets]
    return out


@app.post("/api/laser/box/job", status_code=201)
def create_laser_box_job(body: BoxJobParamsIn) -> dict:
    """Job laser reale dalla piattina generata (stesso flusso di
    create_laser_job): l'SVG e' salvato in DESIGNS_DIR con nome unico
    (box_<job_id>_...), il G-code in GCODE_DIR e il job nasce subito
    READY. Risponde {job_id} (contratto frontend): dettaglio, preview e
    G-code sugli endpoint esistenti GET /api/laser/jobs/{id}
    [/preview|/gcode]; invio su POST /api/laser/machines/{id}/send.
    Errori: 404 macchina ignota, 422 misure non valide o toolpath
    fallito (mai 500 su input non validi)."""
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[body.machine_id]
    try:
        p = _box_params(body)
        sheets = _box_sheets(p, body.machine_id)
        svgs = [sh["svg"] for sh in sheets] if sheets else [boxgen.build_box(p)]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    base = _box_name((p.width, p.depth, p.height), p.lid)
    ids = [_box_sheet_job(machine, body.machine_id, p, svg,
                          base if len(svgs) == 1 else f"{base}_foglio{i + 1}di{len(svgs)}")
           for i, svg in enumerate(svgs)]
    return {"job_id": ids[0], "job_ids": ids}


def _box_sheet_job(machine: MachineProfile, machine_id: str, p: boxgen.BoxParams,
                   svg: str, name: str) -> str:
    tool = _box_laser_tool(machine, p.kerf)
    ops = [Operation(type=OperationType.PROFILE, tool_id=tool.id)]
    job_id = uuid.uuid4().hex[:8]
    # Nome design univoco: prefisso box_<job_id> anti-sovrascrittura,
    # suffisso leggibile (stesso pattern di fdm_<id>_ / imp_<id>/).
    design_name = f"box_{job_id}_{name}.svg"
    dest = DESIGNS_DIR / design_name
    dest.write_text(svg, encoding="utf-8")

    job = Job(
        id=job_id,
        name=name,
        process=Process.LASER,
        design_file=str(dest),
        machine_id=machine_id,
        operations=ops,
        status=JobStatus.DRAFT,
        created=_now(),
    )
    _JOBS[job_id] = job
    _prune_jobs()

    try:
        result = laser_pipeline.generate(dest, machine, ops, {tool.id: tool})
    except Exception as exc:
        job.status = JobStatus.FAILED
        raise HTTPException(status_code=422, detail=f"toolpath failed: {exc}") from exc

    gcode_file = GCODE_DIR / f"{job_id}.nc"
    gcode_file.write_text(result["gcode"], encoding="utf-8")
    job.gcode_path = str(gcode_file)
    job.preview = result["preview"]
    job.status = JobStatus.READY
    return job_id


# ---------------------------------------------------------------------------
# FDM (fase 3): OrcaSlicer CLI come motore di slicing in headless.
# Endpoint speculari al laser con prefisso /api/fdm; i job vivono nello
# stesso _JOBS (process=Process.FDM). Il G-code resta nella sottocartella
# GCODE_DIR/fdm_<id>/ prodotta da OrcaSlicer (plate_N.gcode).
#
# Il POST risponde subito 202 con job DRAFT: lo slicing e' in background
# (worker + semaphore, 2 concorrenti) e porta lo stato a READY (gcode_path
# + preview) o ERROR (job.error con il messaggio; mai HTTP 500). I payload
# GET non includono "preview" (endpoint dedicato /preview); un upload sopra
# MAX_UPLOAD_MB e' rifiutato con 413.
# ---------------------------------------------------------------------------


def _get_fdm_job(job_id: str) -> Job:
    job = _JOBS.get(job_id)
    if not job or job.process != Process.FDM:
        raise HTTPException(status_code=404, detail="fdm job not found")
    return job


# Copia a blocchi (1 MB) con cap MAX_UPLOAD_MB: evita di tenere l'intero
# file in RAM e rifiuta con 413 gli upload troppo grandi.
_UPLOAD_CHUNK = 1024 * 1024


def _stream_upload(src, dest: Path) -> None:
    max_bytes = MAX_UPLOAD_MB * 1024 * 1024
    written = 0
    with open(dest, "wb") as out:
        while True:
            chunk = src.read(_UPLOAD_CHUNK)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                break  # sopra il cap: non scrivere oltre
            out.write(chunk)
    if written > max_bytes:
        # Sopra il cap: elimina il file parziale e rifiuta con 413.
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(
            status_code=413, detail=f"file troppo grande (max {MAX_UPLOAD_MB} MB)"
        )


# Semaphore lazy (valore 2): creato al primo uso, cosi' non viene legato
# al loop di eventi al momento dell'import del modulo.
_SLICE_SEM: Optional[asyncio.Semaphore] = None


def _get_slice_sem() -> asyncio.Semaphore:
    global _SLICE_SEM
    if _SLICE_SEM is None:
        _SLICE_SEM = asyncio.Semaphore(2)
    return _SLICE_SEM


# Supporti FDM (contratto client wave F1, gia' fisso: client.ts/types.ts):
# POST /api/fdm/jobs con query ?supports=on|off|auto + ?support_type=
# normal|tree (significativo solo con on); POST /api/imports/prepare con
# query ?supports; POST /api/sites/{source}/{id}/load con campo "supports"
# nel body JSON. cnc/laser ignorano i parametri (mai process_overrides).
_SUPPORTED = ("on", "off", "auto")
_SUPPORT_TYPES = ("normal", "tree")


def _process_overrides(supports: Optional[str],
                       support_type: Optional[str] = None) -> Optional[dict]:
    """Costruisce Job.process_overrides dai parametri supporti.

    None se `supports` e' assente (il job nasce SENZA process_overrides:
    il campo resta assente dalle risposte API, vedi _job_payload).

    Forma esatta:
        {"supports": "on"|"off"|"auto",
         "enable_support": true|false|null,
         "support_type": "normal"|"tree"|null}

    - on   -> enable_support=True, support_type normal|tree (default normal)
    - off  -> enable_support=False, support_type=None
    - auto -> enable_support=None, support_type=None (default del profilo)

    supports fuori da {on,off,auto} o support_type fuori da {normal,tree}
    -> 422 (contratto client wave F1: e' 422 e non 400).
    """
    if supports is None:
        return None
    if supports not in _SUPPORTED:
        raise HTTPException(
            status_code=422,
            detail=f"supports deve essere uno di: {', '.join(_SUPPORTED)}",
        )
    if support_type is not None and support_type not in _SUPPORT_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"support_type deve essere uno di: {', '.join(_SUPPORT_TYPES)}",
        )
    return {
        "supports": supports,
        "enable_support": (True if supports == "on"
                           else False if supports == "off" else None),
        "support_type": (support_type or "normal") if supports == "on" else None,
    }


async def _run_fdm_job(job_id: str, dest: Path, machine: MachineProfile,
                       overrides: Optional[dict] = None) -> None:
    # Worker di slicing in background: la 202 e' gia' partita, quindi un
    # errore non puo' piu' arrivare alla response; va nel job.
    job = _JOBS.get(job_id)
    if job is None:
        return  # job evitto dal retention mentre il worker era in coda
    mix_raw = _COLOR_MIX.get()
    try:
        if mix_raw:
            dest, overrides = await asyncio.to_thread(_apply_part_mix, mix_raw, dest, machine, overrides)
            job.design_file = str(dest)
            job.name = dest.name
            job.process_overrides = overrides
        async with _get_slice_sem():
            result = await asyncio.to_thread(
                fdm_pipeline.generate, dest, machine, overrides)
        job.gcode_path = result["gcode_path"]
        job.preview = result["preview"]
        job.status = JobStatus.READY
    except Exception as exc:  # slicer assente/fallito: mai 500, errore nel job
        job.status = JobStatus.ERROR
        job.error = str(exc)


def _apply_part_mix(raw: str, dest: Path, machine, overrides: Optional[dict]) -> Tuple[Path, Optional[dict]]:
    """Riscrive il progetto con i colori misti scelti (fdm/partmix.py).
    Solo stampanti a piu' testine: con l'AMS sarebbe un cambio di
    filamento (con lo spurgo) a ogni strato."""
    from .services.fdm import partmix
    try:
        spec_in = json.loads(raw)
    except ValueError as exc:
        raise ValueError("colori misti: richiesta non valida") from exc
    info = _mixing_info(machine)
    if not (info.get("available") and info.get("toolchanger")):
        raise ValueError(info.get("detail") or _NO_MIX_AMS)
    spec = partmix.validate(spec_in, int(info.get("tools") or 1))
    if not partmix.used(spec):
        return dest, overrides
    if dest.suffix.lower() == ".3mf":
        data = partmix.rewrite_3mf(dest.read_bytes(), spec)
    elif dest.suffix.lower() in (".stl", ".obj"):
        data = partmix.from_mesh(dest.read_bytes(), dest.stem, spec)
    else:
        raise ValueError("I colori misti si fanno su un progetto a colori o su un modello STL/OBJ.")
    out = dest.with_name(dest.stem + "_misto.3mf")
    out.write_bytes(data)
    ov = dict(overrides or {})
    ov["process_set"] = {**(ov.get("process_set") or {}), **partmix.PROCESS_SET}
    ov["part_mix"] = spec
    return out, ov


_NO_MIX_AMS = ("I colori misti e le sfumature si fanno solo con le stampanti a più testine (come la "
               "Snapmaker U1): con un solo ugello e l'AMS a ogni strato si cambierebbe filamento, con "
               "tanto spreco e tanto tempo.")


def _machine_system(machine) -> Optional[dict]:
    cfg = getattr(machine, "slicer", None) or {}
    system = cfg.get("system") if isinstance(cfg, dict) else None
    return system if isinstance(system, dict) and system.get("machine") else None


def _fdm_presets(machine) -> dict:
    """Profili ufficiali OrcaSlicer selezionabili per la stampante."""
    system = _machine_system(machine)
    if system is None:
        return {"available": False, "process": [], "filament": [],
                "default_process": None, "default_filament": None}
    root = fdm_presets.resources_dir(fdm_slicer.find_slicer(machine))
    if root is None:
        return {"available": False, "process": [], "filament": [],
                "default_process": system.get("process"),
                "default_filament": system.get("filament"),
                "detail": "OrcaSlicer o i suoi profili non trovati"}
    lists = fdm_presets.list_presets(root, str(system["vendor"]), str(system["machine"]))
    return {"available": True, **lists,
            "default_process": system.get("process"),
            "default_filament": system.get("filament")}


@app.get("/api/fdm/machines/{machine_id}/presets")
async def fdm_machine_presets(machine_id: str) -> dict:
    """Profili di processo (qualita') e filamento compatibili con la
    stampante, dai preset ufficiali installati con OrcaSlicer."""
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    return await asyncio.to_thread(_fdm_presets, MACHINES[machine_id])


# ------------------------------------------------ rullo rotativo laser (2026-11-21)


class _RotaryBody(BaseModel):
    mode: str = "rullo"
    mm_per_rotation: float
    diameter: float
    object_diameter: Optional[float] = None


@app.post("/api/laser/jobs/{job_id}/rotary", status_code=201)
def laser_job_rotary(job_id: str, body: _RotaryBody) -> dict:
    """Nuovo lavoro con la Y adattata al rullo/mandrino."""
    job = _get_laser_job(job_id)
    if not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="gcode not available")
    try:
        k = laser_rotary.scale_for(body.mode, body.mm_per_rotation, body.diameter)
        text, info = laser_rotary.apply(Path(job.gcode_path).read_text(encoding="utf-8"), k)
    except laser_rotary.RotaryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    notes = []
    obj_d = body.object_diameter or (body.diameter if body.mode == "mandrino" else None)
    if obj_d:
        circ = math.pi * obj_d
        if info["design_height"] > circ:
            notes.append(f"Il disegno è alto {info['design_height']:.0f} mm ma il giro dell'oggetto è "
                         f"{circ:.0f} mm: si sovrapporrà. Rimpiccioliscilo o ruotalo.")
    new_id = uuid.uuid4().hex[:8]
    out = Path(job.gcode_path).with_name(Path(job.gcode_path).stem + f"_rotativo_{new_id}.nc")
    out.write_text(text, encoding="utf-8")
    new = job.model_copy(update={"id": new_id, "name": job.name + " (rotativo)",
                                 "gcode_path": str(out), "status": JobStatus.READY, "created": _now()})
    _JOBS[new_id] = new
    _prune_jobs()
    return {"job_id": new_id, "scale": round(k, 5), "notes": notes, **info}


class _OffsetBody(BaseModel):
    dx: float
    dy: float


@app.post("/api/laser/jobs/{job_id}/offset", status_code=201)
def laser_job_offset(job_id: str, body: _OffsetBody) -> dict:
    """Nuovo lavoro spostato di (dx, dy) mm (posizionato con la fotocamera)."""
    job = _get_laser_job(job_id)
    if not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="gcode not available")
    if abs(body.dx) > 2000 or abs(body.dy) > 2000:
        raise HTTPException(status_code=422, detail="spostamento fuori misura")
    text = laser_rotary.offset(Path(job.gcode_path).read_text(encoding="utf-8"), body.dx, body.dy)
    new_id = uuid.uuid4().hex[:8]
    out = Path(job.gcode_path).with_name(Path(job.gcode_path).stem + f"_spostato_{new_id}.nc")
    out.write_text(text, encoding="utf-8")
    pv = dict(job.preview or {})
    b = dict(pv.get("bounds") or {})
    if b.get("min_x") is not None:
        for k, d in (("min_x", body.dx), ("max_x", body.dx), ("min_y", body.dy), ("max_y", body.dy)):
            b[k] = round(b[k] + d, 3)
        pv["bounds"] = b
    pv["paths"] = [dict(p, points=[[x + body.dx, y + body.dy, z] for x, y, z in p.get("points", [])])
                   for p in pv.get("paths", [])]
    new = job.model_copy(update={"id": new_id, "name": job.name + " (spostato)", "gcode_path": str(out),
                                 "status": JobStatus.READY, "created": _now(), "preview": pv})
    _JOBS[new_id] = new
    _prune_jobs()
    return {"job_id": new_id}


class _TurnBody(BaseModel):
    machine_id: str
    mm_per_rotation: float
    dry_run: bool = True


@app.post("/api/laser/rotary/turn")
def laser_rotary_turn(body: _TurnBody) -> dict:
    """Prova di un giro del rotativo, laser spento."""
    machine = _laser_machine(body.machine_id)
    if not 1 <= body.mm_per_rotation <= 2000:
        raise HTTPException(status_code=422, detail="mm per giro fuori misura (1..2000)")
    gcode = laser_rotary.turn_test(body.mm_per_rotation)
    try:
        out = laser_machine.send_gcode(machine, gcode, dry_run=body.dry_run)
    except Exception as exc:  # pragma: no cover
        raise HTTPException(status_code=502, detail=f"invio non riuscito: {exc}") from exc
    out = dict(out) if isinstance(out, dict) else {"result": out}
    out["gcode"] = gcode
    return out


# ------------------------------------------------ foglio laser con più oggetti (2026-12-07)
# Come il piatto FDM: idee laser diverse (portachiavi, targhette, foto, i
# tuoi disegni...) sullo stesso foglio, con l'incastro delle forme; quello
# che non ci sta va su un altro foglio. Le foto e i disegni caricati
# restano nel motore (blob:<hash>), nel browser solo l'id.
#   POST /api/laser/sheet/blob     {data} -> {id}
#   POST /api/laser/sheet/preview  fogli visti dall'alto, misure, avvisi
#   POST /api/laser/sheet/job      201 job laser READY di un foglio

SHEET_DIR = DESIGNS_DIR / "foglio"
_SHEET_BLOB_RE = re.compile(r"^blob:([0-9a-f]{16})$")
SHEET_MAX_ITEMS = 30
SHEET_MAX_PIECES = 400


class LaserSheetItemIn(BaseModel):
    kind: str
    params: Dict[str, Any] = {}
    cut: bool = True
    copies: int = 1
    label: Optional[str] = None


class LaserSheetIn(BaseModel):
    machine_id: str = "mecpow_x5pro"
    material: str = "compensato_3"
    quality: str = "normale"
    overrides: Dict[str, Any] = {}
    items: List[LaserSheetItemIn]
    sheet_w: Optional[float] = None
    sheet_h: Optional[float] = None
    spacing: float = 3.0
    rotate90: bool = False


class LaserSheetJobIn(LaserSheetIn):
    sheet: int = 0


class _BlobIn(BaseModel):
    data: str


@app.post("/api/laser/sheet/blob")
@app.post("/api/cnc/sheet/blob")
def laser_sheet_blob(body: _BlobIn) -> dict:
    """Foto o disegno (base64) di un oggetto del foglio: resta nel motore."""
    data = body.data.strip()
    if not data or len(data) > 30 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="File vuoto o troppo grande (massimo 20 MB).")
    try:
        base64.b64decode(data, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="File non valido.") from exc
    h = hashlib.sha256(data.encode("ascii")).hexdigest()[:16]
    SHEET_DIR.mkdir(parents=True, exist_ok=True)
    f = SHEET_DIR / f"{h}.b64"
    if not f.exists():
        f.write_text(data, encoding="ascii")
    return {"id": f"blob:{h}"}


def _sheet_params(params: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for k, v in params.items():
        m = _SHEET_BLOB_RE.match(v) if isinstance(v, str) else None
        if m:
            f = SHEET_DIR / f"{m.group(1)}.b64"
            if not f.is_file():
                raise ValueError("Il file di questo oggetto non c'è più: toglilo e aggiungilo di nuovo.")
            v = f.read_text(encoding="ascii")
        out[k] = v
    return out


_SHEET_CACHE: "OrderedDict[str, Any]" = OrderedDict()


def _scan_stamp(params: Dict[str, Any]) -> float:
    """Un oggetto copiato può cambiare misura: l'anteprima va rifatta."""
    from .services.scan3d import shape
    return shape.stamp(params["scan"]) if params.get("scan") else 0.0


def _sheet_item(spec: LaserSheetItemIn, body: LaserSheetIn, md: dict):
    """Programma di un oggetto, all'origine (in cache: l'anteprima si rifà a
    ogni modifica e le foto sono lente)."""
    key = json.dumps([spec.kind, spec.params, spec.cut, body.machine_id, body.material,
                      body.quality, body.overrides, _scan_stamp(spec.params)], sort_keys=True, default=str)
    hit = _SHEET_CACHE.get(key)
    if hit is None:
        try:
            prog = laser_ideas.build(spec.kind, _sheet_params(spec.params), md, body.material,
                                     body.overrides, body.quality, spec.cut).moved_to_origin()
            hit = (prog, None)
        except ValueError as exc:
            hit = (None, str(exc))
        _SHEET_CACHE[key] = hit
        while len(_SHEET_CACHE) > 40:
            _SHEET_CACHE.popitem(last=False)
    else:
        _SHEET_CACHE.move_to_end(key)
    return hit


def _sheet_build(body: LaserSheetIn, machine: MachineProfile):
    md = machine.model_dump()
    if not 1 <= len(body.items) <= SHEET_MAX_ITEMS:
        raise ValueError(f"Da 1 a {SHEET_MAX_ITEMS} oggetti sul foglio.")
    for it in body.items:
        if isinstance(it.copies, bool) or not 1 <= int(it.copies) <= 200:
            raise ValueError("Copie: da 1 a 200.")
    if sum(it.copies for it in body.items) > SHEET_MAX_PIECES:
        raise ValueError(f"Al massimo {SHEET_MAX_PIECES} pezzi in tutto.")
    if not 0 <= body.spacing <= 50:
        raise ValueError("Distanza fra i pezzi: da 0 a 50 mm.")
    pre = laser_ideas.preset_for(md, body.material)
    if pre["blocked"]:
        raise ValueError(pre["fit_note"])
    bed = md.get("bed") or {}
    sw = float(body.sheet_w or bed.get("x") or 300)
    sh = float(body.sheet_h or bed.get("y") or 300)
    if not (10 <= sw <= 3000 and 10 <= sh <= 3000):
        raise ValueError("Misure del foglio non valide.")
    infos, progs, notes = [], [], []
    for i, it in enumerate(body.items):
        prog, err = _sheet_item(it, body, md)
        info = {"index": i, "name": it.label or it.kind, "size_mm": None, "error": err}
        if prog is not None:
            x0, y0, x1, y1 = prog.bounds()
            info["size_mm"] = [round(x1 - x0, 1), round(y1 - y0, 1)]
            for n in prog.notes:
                if n not in notes:
                    notes.append(n)
            progs.append((i, prog))
        infos.append(info)
    sheets_raw, too_big = laser_raster.nest_many([(p, body.items[i].copies) for i, p in progs], sw, sh,
                                                 body.spacing, 2.0, body.rotate90)
    for k in too_big:
        i = progs[k][0]
        w, h = infos[i]["size_mm"]
        infos[i]["error"] = (f"È più grande del foglio ({w:.0f} × {h:.0f} mm su {sw:.0f} × {sh:.0f} mm): "
                             "rimpiccioliscilo o usa un foglio più grande.")
    sheets = []
    for prog, counts in sheets_raw:
        per_item = [0] * len(body.items)
        for k, n in enumerate(counts):
            per_item[progs[k][0]] += n
        sheets.append((prog, per_item))
    placed = sum(sum(c) for _p, c in sheets)
    wanted = sum(body.items[i].copies for i, _p in progs if all(progs[k][0] != i for k in too_big))
    if placed < wanted:
        notes.append(f"Ne ho messi {placed} su {wanted}: con più di 20 fogli il resto non entra.")
    return sheets, infos, notes, (sw, sh)


def _sheet_machine(body: LaserSheetIn) -> MachineProfile:
    return _laser_machine(body.machine_id)


@app.post("/api/laser/sheet/preview")
async def laser_sheet_preview(body: LaserSheetIn) -> dict:
    machine = _sheet_machine(body)
    try:
        sheets, infos, notes, size = await asyncio.to_thread(_sheet_build, body, machine)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    md = machine.model_dump()

    def one(prog, counts):
        _g, minutes = laser_raster.program_gcode(prog, md)
        return {"png_b64": base64.b64encode(laser_raster.program_png(prog, size)).decode("ascii"),
                "items": [{"index": i, "count": n} for i, n in enumerate(counts) if n],
                "pieces": sum(counts), "est_time_min": round(minutes, 1)}
    out = [await asyncio.to_thread(one, p, c) for p, c in sheets]
    return {"sheet": list(size), "items": infos, "sheets": out, "notes": notes}


@app.post("/api/laser/sheet/job", status_code=201)
async def laser_sheet_job(body: LaserSheetJobIn) -> dict:
    machine = _sheet_machine(body)
    try:
        sheets, infos, _notes, size = await asyncio.to_thread(_sheet_build, body, machine)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not 0 <= body.sheet < len(sheets):
        raise HTTPException(status_code=422, detail="Foglio inesistente: aggiorna l'anteprima.")
    bad = [inf for inf in infos if inf["error"]]
    if bad:
        raise HTTPException(status_code=422, detail="Prima sistema gli oggetti segnati in rosso: " + bad[0]["error"])
    prog, _counts = sheets[body.sheet]
    gcode, minutes = await asyncio.to_thread(laser_raster.program_gcode, prog, machine.model_dump())
    job_id = uuid.uuid4().hex[:8]
    name = f"foglio_{body.sheet + 1}_{job_id}"
    png = DESIGNS_DIR / f"laser_{name}.png"
    await asyncio.to_thread(png.write_bytes, laser_raster.program_png(prog, size))
    gfile = GCODE_DIR / f"{job_id}.nc"
    await asyncio.to_thread(gfile.write_text, gcode, "utf-8")
    preview = laser_raster.program_preview(prog, machine.id)
    preview["est_time_min"] = round(minutes, 1)
    job = Job(id=job_id, name=name, process=Process.LASER, design_file=str(png),
              machine_id=machine.id, status=JobStatus.READY, created=_now(),
              gcode_path=str(gfile), preview=preview)
    _JOBS[job_id] = job
    _prune_jobs()
    return _job_payload(job, include_preview=True)


# ------------------------------------------------ pannello CNC con più oggetti (2026-12-07)
# Come il foglio laser: idee CNC diverse sullo stesso pannello (un materiale,
# uno spessore, le stesse frese); un passo per fresa con tutti i pezzi.
#   POST /api/cnc/sheet/blob     (lo stesso del laser: foto del rilievo)
#   POST /api/cnc/sheet/preview  pannelli visti dall'alto, passi, avvisi
#   POST /api/cnc/sheet/job      201 un job per passo (come le idee CNC)


class CncSheetItemIn(BaseModel):
    kind: str
    params: Dict[str, Any] = {}
    copies: int = 1
    label: Optional[str] = None


class CncSheetIn(BaseModel):
    machine_id: str
    material: str = "legno_duro"
    tool_d: float = 3.175
    v_angle: float = 60.0
    flutes: int = 2
    thickness: float = 6.0
    items: List[CncSheetItemIn]
    board_w: Optional[float] = None
    board_h: Optional[float] = None
    spacing: float = 2.0


_CNC_SHEET_CACHE: "OrderedDict[str, Any]" = OrderedDict()


def _cnc_sheet_build(body: CncSheetIn):
    from .services.cnc import sheet as cnc_sheet
    machine = _cnc_machine(body.machine_id)
    md = machine.model_dump()
    if not 1 <= len(body.items) <= SHEET_MAX_ITEMS:
        raise ValueError(f"Da 1 a {SHEET_MAX_ITEMS} oggetti sul pannello.")
    for it in body.items:
        if isinstance(it.copies, bool) or not 1 <= int(it.copies) <= 100:
            raise ValueError("Copie: da 1 a 100.")
    if sum(it.copies for it in body.items) > 200:
        raise ValueError("Al massimo 200 pezzi in tutto.")
    if not 0.3 <= body.tool_d <= 12.7:
        raise ValueError("Diametro della fresa fra 0,3 e 12,7 mm.")
    if not 1 <= body.thickness <= 60:
        raise ValueError("Spessore del pannello fra 1 e 60 mm.")
    if not 0 <= body.spacing <= 30:
        raise ValueError("Distanza fra i pezzi: da 0 a 30 mm.")
    bed = md.get("bed") or {}
    bx, by = float(bed.get("x") or 300), float(bed.get("y") or 300)
    bw, bh = float(body.board_w or bx), float(body.board_h or by)
    if not (20 <= bw <= 3000 and 20 <= bh <= 3000):
        raise ValueError("Misure del pannello non valide.")
    if bw > bx + 0.5 or bh > by + 0.5:
        raise ValueError(f"Il pannello ({bw:g} × {bh:g} mm) è più grande dell'area di lavoro della macchina "
                         f"({bx:g} × {by:g} mm): usa misure più piccole.")
    infos, built, notes = [], [], []
    for i, it in enumerate(body.items):
        key = json.dumps([it.kind, it.params, body.machine_id, body.material, body.tool_d, body.v_angle,
                          body.flutes, body.thickness, _scan_stamp(it.params)], sort_keys=True, default=str)
        hit = _CNC_SHEET_CACHE.get(key)
        if hit is None:
            try:
                hit = (cnc_sheet.build_piece(it.kind, _sheet_params(it.params), md, body.material,
                                             body.tool_d, body.v_angle, body.flutes, body.thickness), None)
            except ValueError as exc:
                hit = (None, str(exc))
            _CNC_SHEET_CACHE[key] = hit
            while len(_CNC_SHEET_CACHE) > 40:
                _CNC_SHEET_CACHE.popitem(last=False)
        else:
            _CNC_SHEET_CACHE.move_to_end(key)
        res, err = hit
        info = {"index": i, "name": it.label or it.kind, "size_mm": None, "error": err}
        if res is not None:
            w, h = res["pieces"][0]["stock"]
            info["size_mm"] = [round(w, 1), round(h, 1)]
            info["pieces"] = len(res["pieces"])
            for n in res["notes"]:
                if n not in notes:
                    notes.append(n)
            built.append((i, res))
        infos.append(info)
    out = cnc_sheet.build_sheets([(res, body.items[i].copies) for i, res in built], (bw, bh), md,
                                 body.spacing)
    for k in out["too_big"]:
        i = built[k][0]
        w, h = infos[i]["size_mm"]
        infos[i]["error"] = (f"È più grande del pannello ({w:.0f} × {h:.0f} mm su {bw:.0f} × {bh:.0f} mm): "
                             "rimpiccioliscilo o usa un pannello più grande.")
    if out["left"] > 0:
        notes.append(f"{out['left']} pezzi non entrano nemmeno in {len(out['sheets'])} pannelli: togline qualcuno.")
    for sh in out["sheets"]:
        sh["counts"] = {built[k][0]: n for k, n in sh["counts"].items()}
    return machine, out, infos, notes, (bw, bh)


def _cnc_sheet_summary(out: dict, infos: list, notes: list, board, thickness: float) -> dict:
    steps = []
    for si, sh in enumerate(out["sheets"]):
        for s in sh["steps"]:
            rec = s["rec"]
            steps.append({"index": len(steps), "sheet": si,
                          "title": f"Pannello {si + 1}" if len(out["sheets"]) > 1 else "",
                          "tool": s["tool"], "tool_name": s["tool_name"], "what": s["what"],
                          "est_time_min": round(s["est_time_min"], 1), "stock": list(s["stock"]),
                          "rpm": rec["rpm"], "feed": rec["feed"], "stepdown": rec["stepdown"]})
    return {"pngs": [base64.b64encode(sh["png"]).decode() for sh in out["sheets"]], "steps": steps,
            "notes": notes, "thickness": thickness, "sheets": len(out["sheets"]),
            "total_min": round(sum(s["est_time_min"] for s in steps), 1),
            "board": list(board), "items": infos,
            "sheet_items": [[{"index": i, "count": n} for i, n in sorted(sh["counts"].items())]
                            for sh in out["sheets"]]}


@app.post("/api/cnc/sheet/preview")
async def cnc_sheet_preview(body: CncSheetIn) -> dict:
    try:
        _m, out, infos, notes, board = await asyncio.to_thread(_cnc_sheet_build, body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _cnc_sheet_summary(out, infos, notes, board, body.thickness)


@app.post("/api/cnc/sheet/job", status_code=201)
async def cnc_sheet_job(body: CncSheetIn) -> dict:
    try:
        machine, out, infos, notes, board = await asyncio.to_thread(_cnc_sheet_build, body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    bad = [inf for inf in infos if inf["error"]]
    if bad:
        raise HTTPException(status_code=422, detail="Prima sistema gli oggetti segnati in rosso: " + bad[0]["error"])
    if not out["sheets"]:
        raise HTTPException(status_code=422, detail="Nessun pezzo entra sul pannello.")
    res = _cnc_sheet_summary(out, infos, notes, board, body.thickness)
    base = f"pannello_{uuid.uuid4().hex[:4]}"
    dest = DESIGNS_DIR / f"cncsheet_{base}.json"
    dest.write_text(json.dumps(body.model_dump(exclude={"items"}) | {"items": [
        {"kind": it.kind, "copies": it.copies, "label": it.label} for it in body.items]}, indent=2),
        encoding="utf-8")
    flat = [s for sh in out["sheets"] for s in sh["steps"]]
    multi = len(flat) > 1
    for i, s in enumerate(flat):
        job_id = uuid.uuid4().hex[:8]
        tool_tag = "V" if s["tool"] == "v" else f"fresa{body.tool_d:g}"
        name = f"{base}_passo{i + 1}_{tool_tag}" if multi else f"{base}_{tool_tag}"
        gcode_file = GCODE_DIR / f"{job_id}.nc"
        await asyncio.to_thread(gcode_file.write_text, s["gcode"], "utf-8")
        work, rapid, _pos = cnc_pipeline._preview_paths(s["moves"], "cnc", s["tool"])
        w, h = s["stock"]
        preview = {"unit": "mm", "machine_id": machine.id, "paths": work + rapid,
                   "est_time_min": s["est_time_min"],
                   "bounds": {"min_x": 0.0, "min_y": 0.0, "max_x": w, "max_y": h, "width": w, "height": h},
                   "design_size": {"width": w, "height": h}, "warnings": notes}
        job = Job(id=job_id, name=name, process=Process.CNC, design_file=str(dest),
                  machine_id=machine.id, status=JobStatus.READY, created=_now(),
                  gcode_path=str(gcode_file), preview=preview)
        _JOBS[job_id] = job
        res["steps"][i]["job_id"] = job_id
        res["steps"][i]["name"] = name
    _prune_jobs()
    return res


# ------------------------------------------------ incastro dei pezzi di un disegno (2026-11-21)


@app.post("/api/nest")
async def nest_drawing(file: UploadFile = File(...), sheet_w: float = Form(...), sheet_h: float = Form(...),
                       spacing: float = Form(3.0), rotate: bool = Form(True)) -> dict:
    """Ridispone i pezzi di un SVG/DXF sul foglio per usare meno materiale."""
    if not (10 <= sheet_w <= 3000 and 10 <= sheet_h <= 3000) or not 0 <= spacing <= 50:
        raise HTTPException(status_code=422, detail="misure del foglio o distanza fuori dai limiti")
    data = await file.read()
    try:
        shapes = await asyncio.to_thread(nest_shapes.load, data, file.filename or "disegno.svg")
        res = await asyncio.to_thread(nest_shapes.nest, shapes, sheet_w, sheet_h, spacing, 2.0, rotate)
    except nest_shapes.NestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    res["filename"] = Path(file.filename or "disegno").stem + "_incastrato.svg"
    return res


# ------------------------------------------------ quarto asse CNC (2026-11-21)


class _WrapBody(BaseModel):
    diameter: float


@app.post("/api/cnc/jobs/{job_id}/wrap", status_code=201)
def cnc_job_wrap(job_id: str, body: _WrapBody) -> dict:
    """Nuovo lavoro con la Y avvolta sul quarto asse (A in gradi)."""
    job = _JOBS.get(job_id)
    if not job or job.process != Process.CNC or not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="job not found")
    try:
        text, info = cnc_wrap.wrap(Path(job.gcode_path).read_text(encoding="utf-8"), body.diameter)
    except cnc_wrap.WrapError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    notes = []
    if info["design_height"] > info["circumference"]:
        notes.append(f"Il disegno è alto {info['design_height']:.0f} mm ma il giro del pezzo è "
                     f"{info['circumference']:.0f} mm: si sovrappone.")
    new_id = uuid.uuid4().hex[:8]
    out = Path(job.gcode_path).with_name(Path(job.gcode_path).stem + f"_4asse_{new_id}.nc")
    out.write_text(text, encoding="utf-8")
    new = job.model_copy(update={"id": new_id, "name": job.name + " (quarto asse)", "gcode_path": str(out),
                                 "status": JobStatus.READY, "created": _now()})
    _JOBS[new_id] = new
    _prune_jobs()
    return {"job_id": new_id, "notes": notes, **info}


# ------------------------------------------------ simulazione del pezzo CNC (2026-11-21)


class _SimStep(BaseModel):
    job_id: str
    tool_d: Optional[float] = None
    angle: Optional[float] = None


class _SimBody(BaseModel):
    steps: List[_SimStep]
    thickness: Optional[float] = None


@app.post("/api/cnc/simulate")
async def cnc_simulate_job(body: _SimBody) -> dict:
    """Pezzo finito simulato: i file (uno per fresa) uno dopo l'altro sullo
    stesso grezzo. La fresa viene dal lavoro (operazioni) o dal body."""
    if not 1 <= len(body.steps) <= 12:
        raise HTTPException(status_code=422, detail="da 1 a 12 file")
    steps = []
    for st in body.steps:
        job = _JOBS.get(st.job_id)
        if not job or job.process != Process.CNC or not job.gcode_path or not Path(job.gcode_path).exists():
            raise HTTPException(status_code=404, detail="job not found")
        d, a = st.tool_d, st.angle
        if d is None and job.operations:
            tool = TOOLS.get(job.operations[0].tool_id)
            if tool is not None:
                d = tool.diameter
                a = a if a is not None else (tool.angle if tool.type == "vbit" else None)
        steps.append((Path(job.gcode_path).read_text(encoding="utf-8"), float(d or 3.175), a))
    try:
        res = await asyncio.to_thread(cnc_simulate.simulate_steps, steps, body.thickness)
    except cnc_simulate.SimError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    res["png_b64"] = res.pop("png")
    return res


# ------------------------------------------------ mappa del piano CNC (2026-11-21)


class _AutolevelBody(BaseModel):
    width: float
    height: float
    nx: int = 4
    ny: int = 3
    depth: float = 3.0
    feed: float = 60.0
    safe_z: float = 2.0


def _cnc_machine_eff(machine_id: str):
    if machine_id not in MACHINES or MACHINES[machine_id].process != Process.CNC:
        raise HTTPException(status_code=404, detail="machine not found")
    return _effective_machine(machine_id)


@app.get("/api/cnc/machines/{machine_id}/autolevel")
def cnc_autolevel_get(machine_id: str) -> dict:
    """Ultima mappa del piano misurata (null se nessuna)."""
    _cnc_machine_eff(machine_id)
    data = cnc_autolevel.load(machine_id)
    if not data:
        return {"map": None}
    return {"map": data, "stats": cnc_autolevel.HeightMap(data["xs"], data["ys"], data["z"]).stats()}


@app.post("/api/cnc/machines/{machine_id}/autolevel")
async def cnc_autolevel_probe(machine_id: str, body: _AutolevelBody) -> dict:
    """Sonda il piano sulla macchina vera (zero X/Y nell'angolo in basso a
    sinistra della basetta, zero Z sulla superficie, sonda collegata)."""
    machine = _cnc_machine_eff(machine_id)
    try:
        xs, ys = cnc_autolevel.grid_points(body.width, body.height, body.nx, body.ny)
    except cnc_autolevel.AutolevelError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not 0.5 <= body.depth <= 10 or not 10 <= body.feed <= 300 or not 0.5 <= body.safe_z <= 20:
        raise HTTPException(status_code=422, detail="valori della sonda fuori dai limiti sicuri")
    try:
        data = await asyncio.to_thread(cnc_machine.run_autolevel, machine, xs, ys,
                                       body.safe_z, body.depth, body.feed)
    except cnc_autolevel.AutolevelError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"sondaggio non riuscito: {exc}") from exc
    saved = cnc_autolevel.save(machine_id, data)
    return {"map": saved, "stats": cnc_autolevel.HeightMap(data["xs"], data["ys"], data["z"]).stats()}


@app.post("/api/cnc/jobs/{job_id}/autolevel", status_code=201)
def cnc_job_autolevel(job_id: str) -> dict:
    """Nuovo lavoro con il G-code corretto dall'ultima mappa della macchina."""
    job = _JOBS.get(job_id)
    if not job or job.process != Process.CNC or not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="job not found")
    data = cnc_autolevel.load(job.machine_id)
    if not data:
        raise HTTPException(status_code=409, detail="Prima misura il piano con la sonda.")
    hmap = cnc_autolevel.HeightMap(data["xs"], data["ys"], data["z"])
    try:
        text, n = cnc_autolevel.apply(Path(job.gcode_path).read_text(encoding="utf-8"), hmap)
    except cnc_autolevel.AutolevelError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    new_id = uuid.uuid4().hex[:8]
    out = Path(job.gcode_path).with_name(Path(job.gcode_path).stem + f"_mappa_{new_id}.nc")
    out.write_text(text, encoding="utf-8")
    new = job.model_copy(update={"id": new_id, "name": job.name + " (con mappa del piano)",
                                 "gcode_path": str(out), "status": JobStatus.READY, "created": _now()})
    _JOBS[new_id] = new
    _prune_jobs()
    return {"job_id": new_id, "moves": n, "stats": hmap.stats()}


# ------------------------------------------------ dividere i modelli grandi (2026-11-21)


def _split_bed(machine_id: str):
    if machine_id not in MACHINES or MACHINES[machine_id].process != Process.FDM:
        raise HTTPException(status_code=404, detail="machine not found")
    b = MACHINES[machine_id].bed
    g = (lambda k: b[k]) if isinstance(b, dict) else (lambda k: getattr(b, k))
    return (float(g("x")), float(g("y")), float(g("z")))


def _split_scale(scale: float) -> float:
    # dimensione scelta dall'utente (2026-12-07): da 5% a 2000%
    if not 0.05 <= scale <= 20:
        raise HTTPException(status_code=422, detail="Scala fra 5% e 2000%.")
    return scale


@app.post("/api/fdm/split/check")
async def fdm_split_check(file: UploadFile = File(...), machine_id: str = Form(...),
                          scale: float = Form(1.0)) -> dict:
    """Il modello sta sul piatto? Se no, in quanti pezzi va diviso."""
    bed = _split_bed(machine_id)
    scale = _split_scale(scale)
    data = await file.read()
    try:
        items = await asyncio.to_thread(fdm_split.load_items, data, file.filename or "model.stl", False)
    except fdm_split.SplitError as exc:
        return {"fits": None, "detail": str(exc)}
    if scale != 1:
        for m in items:
            m.apply_scale(scale)
    return fdm_split.check_items(items, bed)


@app.post("/api/fdm/scale")
async def fdm_scale_model(file: UploadFile = File(...), scale: float = Form(...)) -> Response:
    """Il modello ingrandito o rimpicciolito (STL binario), da stampare intero."""
    scale = _split_scale(scale)
    data = await file.read()
    name = file.filename or "model.stl"
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(name).stem).strip("_") or "modello"
    if name.lower().endswith(".3mf"):
        # progetto (MakerWorld ecc.): colori e impostazioni restano
        try:
            out = await asyncio.to_thread(fdm_split.scale_3mf, data, scale)
        except fdm_split.SplitError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return Response(content=out, media_type="model/3mf", headers={
            "Content-Disposition": f'attachment; filename="{stem}_{round(scale * 100)}pct.3mf"'})
    try:
        mesh = await asyncio.to_thread(fdm_split.load, data, name)
    except fdm_split.SplitError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    mesh.apply_scale(scale)
    out = await asyncio.to_thread(mesh.export, file_type="stl")
    return Response(content=out, media_type="model/stl", headers={
        "Content-Disposition": f'attachment; filename="{stem}_{round(scale * 100)}pct.stl"'})


@app.post("/api/fdm/split")
async def fdm_split_model(file: UploadFile = File(...), machine_id: str = Form(...),
                          pins: bool = Form(True), scale: float = Form(1.0),
                          joint: str = Form("pins")) -> dict:
    """Divide il modello in pezzi che stanno sul piatto. joint: come si
    uniscono i pezzi (pins = perni e colla, inserts = viti M3 con inserti
    filettati, dovetail = coda di rondine)."""
    if joint not in fdm_split.JOINTS:
        raise HTTPException(status_code=422, detail="joint: pins, inserts o dovetail")
    bed = _split_bed(machine_id)
    scale = _split_scale(scale)
    data = await file.read()
    name = file.filename or "model.stl"
    try:
        items = await asyncio.to_thread(fdm_split.load_items, data, name)
        if len(items) > 1:
            raise fdm_split.SplitError(
                f"Il progetto contiene {len(items)} oggetti: posso dividerne solo uno alla volta. "
                "Scegli una misura che stia sul piatto, oppure scarica l'oggetto da solo (STL).")
        mesh = items[0]
        if scale != 1:
            fdm_split.scale_mesh(mesh, scale)
        # correzioni della prova degli incastri (calibrazioni guidate)
        fit = fdm_calib.joint_fit(machine_id)
        res = await asyncio.to_thread(fdm_split.split, mesh, bed, pins, joint, fit)
    except fdm_split.SplitError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if name.lower().endswith(".3mf") and await asyncio.to_thread(fdm_split.is_multicolor_3mf, data):
        res["notes"] = res["notes"] + [
            "I pezzi sono senza i colori del progetto: si stampano in un colore solo."]
    stem = Path(file.filename or "modello").stem
    return {
        "grid": res["grid"],
        "pins": res["pins"],
        "joint": res["joint"],
        "inserts": res["inserts"],
        "screws": {str(k): v for k, v in res["screws"].items()},
        "screws_from_below": res["screws_from_below"],
        "dovetails": res["dovetails"],
        "notes": res["notes"],
        "parts": [{"name": p["name"], "size": p["size"],
                   "filename": f"{stem}_pezzo{i + 1}.stl",
                   "stl_b64": base64.b64encode(p["stl"]).decode()} for i, p in enumerate(res["parts"])],
        "pins_stl_b64": base64.b64encode(res["pins_stl"]).decode() if res["pins_stl"] else None,
        "pins_filename": f"{stem}_perni.stl",
    }


# ------------------------------------------------ kit card da montare (2026-12-08)
# Carta stampata in un colpo solo con i pezzi di un modello piatto pronto
# (services/fdm/kitcard.py). preview: STL + pezzi numerati + istruzioni;
# job: stesso contratto di POST /api/fdm/jobs.


class _KitCardBody(BaseModel):
    model: str
    scale: float = 1.0
    machine_id: Optional[str] = None
    filament_preset: Optional[str] = None
    # colori per pezzo (2026-12-10): nome del pezzo -> #rrggbb, "Cornice" = telaio
    colors: Optional[Dict[str, str]] = None


def _kitcard_design(card: dict, colors: Optional[Dict[str, str]], machine, stem: str,
                    job_id: str) -> Path:
    """Scrive la carta: STL a un colore, o 3MF con un filamento per gruppo di
    pezzi se i colori sono piu' di uno (servono altrettanti filamenti)."""
    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    if colors and fdm_kitcard.distinct_colors(card, colors) > 1:
        for v in colors.values():
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)):
                raise HTTPException(status_code=422, detail="Colore non valido: usa #rrggbb.")
        n = fdm_kitcard.distinct_colors(card, colors)
        info = _mixing_info(machine)
        tools = int(info.get("tools") or 1) if info.get("available") else 1
        if n > tools:
            raise HTTPException(status_code=422, detail=(
                f"Hai scelto {n} colori ma {machine.name} ne stampa {tools} insieme: dai lo stesso colore "
                "a più gruppi di pezzi, o stampa la carta in un colore solo."))
        dest = DESIGNS_DIR / f"fdm_{job_id}_{stem}.3mf"
        dest.write_bytes(fdm_kitcard.color_3mf(card, colors))
        return dest
    dest = DESIGNS_DIR / f"fdm_{job_id}_{stem}.stl"
    dest.write_bytes(card["stl"])
    return dest


def _kitcard_build(body: _KitCardBody) -> dict:
    # la carta e' la stessa dell'anteprima: pensata per un piatto da 180 mm
    # (A1 mini), piu' piccola solo se la stampante e' piu' piccola
    bed = (180.0, 180.0)
    if body.machine_id:
        b = _split_bed(body.machine_id)
        bed = (min(b[0], 180.0), min(b[1], 180.0))
    try:
        return fdm_kitcard.build(body.model, body.scale, bed)
    except fdm_kitcard.KitCardError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/fdm/kitcard/models")
def fdm_kitcard_models() -> List[dict]:
    """Modelli pronti da montare."""
    return fdm_kitcard.models()


@app.post("/api/fdm/kitcard/preview")
async def fdm_kitcard_preview(body: _KitCardBody) -> dict:
    r = await asyncio.to_thread(_kitcard_build, body)
    return {"model": r["model"], "title": r["title"], "size": r["size"], "parts": r["parts"],
            "steps": r["steps"], "filename": f"kit_card_{r['model']}.stl",
            "stl_b64": base64.b64encode(r["stl"]).decode()}


@app.post("/api/fdm/kitcard/job", status_code=202)
async def fdm_kitcard_job(body: _KitCardBody) -> dict:
    if not body.machine_id:
        raise HTTPException(status_code=422, detail="machine_id mancante")
    _split_bed(body.machine_id)   # 404 se non e' una stampante FDM
    machine = MACHINES[body.machine_id]
    r = await asyncio.to_thread(_kitcard_build, body)
    overrides = await asyncio.to_thread(_with_presets, machine, None, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    dest = await asyncio.to_thread(_kitcard_design, r["cards"][0], body.colors, machine,
                                   f"kit_card_{r['model']}", job_id)
    design_name = dest.name
    job = Job(id=job_id, name=design_name, process=Process.FDM, design_file=str(dest),
              machine_id=body.machine_id, status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


# Kit card generate (2026-12-09, services/fdm/kitcard_custom.py): sagoma a
# croce o con zampe (da immagine, testo o immagine dell'IA) o modello 3D a
# fette. Il risultato resta in memoria (id): ogni carta si prepara con job.

_KITCARD_CACHE: "OrderedDict[str, Any]" = OrderedDict()


class _KitCustomBody(BaseModel):
    kind: str
    size: float = 80.0
    slices: int = 4
    text: str = ""
    image_b64: Optional[str] = None
    model_b64: Optional[str] = None
    model_name: str = ""
    machine_id: Optional[str] = None


@app.post("/api/fdm/kitcard/custom/preview")
async def fdm_kitcard_custom_preview(body: _KitCustomBody) -> dict:
    for v in (body.image_b64, body.model_b64):
        if v and len(v) > 70_000_000:
            raise HTTPException(status_code=413, detail="File troppo grande (al massimo 50 MB).")
    bed = (180.0, 180.0)
    if body.machine_id:
        b = _split_bed(body.machine_id)
        bed = (min(b[0], 256.0), min(b[1], 256.0))
    try:
        image = base64.b64decode(body.image_b64) if body.image_b64 else None
        model = base64.b64decode(body.model_b64) if body.model_b64 else None
    except Exception as exc:
        raise HTTPException(status_code=422, detail="File non leggibile.") from exc
    try:
        r = await asyncio.to_thread(fdm_kitcard_custom.build, body.kind, body.size, bed, image=image,
                                    text=body.text, model=model, model_name=body.model_name,
                                    slices=body.slices)
    except fdm_kitcard.KitCardError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    rid = uuid.uuid4().hex[:10]
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", r["title"])[:30].strip("_") or "kit"
    _KITCARD_CACHE[rid] = {"res": r, "stem": stem}
    while len(_KITCARD_CACHE) > 4:
        _KITCARD_CACHE.popitem(last=False)
    many = len(r["cards"]) > 1
    cards = [{"filename": f"kit_card_{stem}{f'_{i + 1}' if many else ''}.stl", "size": c["size"],
              "parts": c["parts"], "stl_b64": base64.b64encode(c["stl"]).decode()}
             for i, c in enumerate(r["cards"])]
    return {"id": rid, "kind": r["kind"], "title": r["title"], "size": r["size"], "parts": r["parts"],
            "steps": r["steps"], "notes": r["notes"], "cards": cards,
            "filename": cards[0]["filename"], "stl_b64": cards[0]["stl_b64"]}


class _KitCustomJobBody(BaseModel):
    id: str
    card: int = 0
    machine_id: str
    filament_preset: Optional[str] = None
    colors: Optional[Dict[str, str]] = None


@app.post("/api/fdm/kitcard/custom/job", status_code=202)
async def fdm_kitcard_custom_job(body: _KitCustomJobBody) -> dict:
    _split_bed(body.machine_id)
    cached = _KITCARD_CACHE.get(body.id)
    if cached is None:
        raise HTTPException(status_code=410, detail="La carta non c'è più (FabCompass è stato riavviato): "
                                                    "torna al primo passo e rifalla.")
    cards = cached["res"]["cards"]
    if not 0 <= body.card < len(cards):
        raise HTTPException(status_code=404, detail="Carta non trovata.")
    machine = MACHINES[body.machine_id]
    overrides = await asyncio.to_thread(_with_presets, machine, None, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    suffix = f"_{body.card + 1}" if len(cards) > 1 else ""
    dest = await asyncio.to_thread(_kitcard_design, cards[body.card], body.colors, machine,
                                   f"kit_card_{cached['stem']}{suffix}", job_id)
    design_name = dest.name
    job = Job(id=job_id, name=design_name, process=Process.FDM, design_file=str(dest),
              machine_id=body.machine_id, status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


# ------------------------------------------------ quadro a strati (2026-12-10)
# Immagine divisa in lastre che si infilano in una base con la striscia LED
# (services/fdm/layered.py). preview: anteprime, montato, piatti da stampare
# (lastre e base); il risultato resta in memoria (id) per preparare ogni
# piatto con job. La versione laser e' fra le idee laser (quadro_lastre,
# quadro_base).

_LAYERED_CACHE: "OrderedDict[str, Any]" = OrderedDict()


class _LayeredBody(BaseModel):
    image_b64: str
    layers: int = 3
    size: float = 100.0
    spacing: float = 8.0
    background: str = "tieni"
    invert: bool = False
    plates: str = "stampate"      # "stampate" | "plexiglass" (solo la base)
    acrylic_t: float = 3.0
    machine_id: Optional[str] = None


@app.post("/api/fdm/layered/preview")
async def fdm_layered_preview(body: _LayeredBody) -> dict:
    if len(body.image_b64) > 30_000_000:
        raise HTTPException(status_code=413, detail="Immagine troppo grande (al massimo 20 MB).")
    if body.plates not in ("stampate", "plexiglass") or body.background not in ("tieni", "togli"):
        raise HTTPException(status_code=422, detail="Opzione non valida.")
    bed = (180.0, 180.0)
    if body.machine_id:
        bed = _split_bed(body.machine_id)[:2]
    try:
        data = base64.b64decode(body.image_b64)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Immagine non leggibile.") from exc
    try:
        r = await asyncio.to_thread(fdm_layered.build_fdm, data, body.layers, body.size, body.spacing,
                                    body.background, body.invert, body.plates, body.acrylic_t, bed)
    except fdm_layered.LayeredError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    rid = uuid.uuid4().hex[:10]
    _LAYERED_CACHE[rid] = r
    while len(_LAYERED_CACHE) > 4:
        _LAYERED_CACHE.popitem(last=False)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    prints = []
    for i, p in enumerate(r["prints"]):
        if p["what"] == "base":
            name = "quadro_strati_base.stl"
        else:
            ks = p["plates"]
            name = f"quadro_strati_lastre_{ks[0]}-{ks[-1]}.stl" if len(ks) > 1 else f"quadro_strati_lastra_{ks[0]}.stl"
        prints.append({"what": p["what"], "plates": p["plates"], "size": p["size"], "filename": name,
                       "stl_b64": b64(p["stl"])})
    return {"id": rid, "dims": r["dims"], "notes": r["notes"], "composite_png_b64": b64(r["composite_png"]),
            "layer_pngs_b64": [b64(x) for x in r["layer_pngs"]],
            "assembled_stl_b64": b64(r["assembled_stl"]), "prints": prints}


class _LayeredJobBody(BaseModel):
    id: str
    index: int = 0
    machine_id: str
    filament_preset: Optional[str] = None


@app.post("/api/fdm/layered/job", status_code=202)
async def fdm_layered_job(body: _LayeredJobBody) -> dict:
    _split_bed(body.machine_id)
    r = _LAYERED_CACHE.get(body.id)
    if r is None:
        raise HTTPException(status_code=410, detail="Il quadro non c'è più (FabCompass è stato riavviato): "
                                                    "torna al primo passo e rifallo.")
    if not 0 <= body.index < len(r["prints"]):
        raise HTTPException(status_code=404, detail="Piatto non trovato.")
    p = r["prints"][body.index]
    machine = MACHINES[body.machine_id]
    overrides = await asyncio.to_thread(_with_presets, machine, None, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    what = "base" if p["what"] == "base" else "lastre_" + "-".join(str(k) for k in p["plates"])
    design_name = f"fdm_{job_id}_quadro_strati_{what}.stl"
    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, p["stl"])
    job = Job(id=job_id, name=design_name, process=Process.FDM, design_file=str(dest),
              machine_id=body.machine_id, status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


# ------------------------------------------------ un colore per pezzo (2026-12-09)
# Modello a piu' colori -> un pezzo per colore, da stampare con un filamento
# solo e montare (services/fdm/colorsplit.py). preview: pezzi, piatti,
# istruzioni; il risultato resta in memoria (id) per preparare ogni piatto
# con job (stesso contratto di POST /api/fdm/jobs).

_CSPLIT_CACHE: "OrderedDict[str, Any]" = OrderedDict()
_CSPLIT_MAX_BYTES = 200 * 1024 * 1024


@app.post("/api/fdm/colorsplit/preview")
async def fdm_colorsplit_preview(files: List[UploadFile] = File(...), machine_id: str = Form(...),
                                 scale: float = Form(1.0)) -> dict:
    """files: un progetto .3mf a colori, oppure piu' STL/OBJ (uno per colore)."""
    bed = _split_bed(machine_id)
    scale = _split_scale(scale)
    if not files or len(files) > fdm_colorsplit.MAX_COLORS:
        raise HTTPException(status_code=422, detail=f"Da 1 a {fdm_colorsplit.MAX_COLORS} file.")
    datas = []
    total = 0
    for f in files:
        d = await f.read()
        total += len(d)
        if total > _CSPLIT_MAX_BYTES:
            raise HTTPException(status_code=413, detail="File troppo grandi (al massimo 200 MB in tutto).")
        datas.append((d, f.filename or "modello.stl"))
    # gioco degli incastri: segue in proporzione la correzione della coda di
    # rondine data dalla prova degli incastri (0,2 -> 0,1 mm: 0,15 -> 0,075)
    clear = fdm_colorsplit.fit_clear(fdm_calib.joint_fit(machine_id).get("dovetail", 0.0))

    machine = MACHINES[machine_id]

    def run() -> dict:
        bodies, colors, painted = fdm_colorsplit.load(datas)
        if scale != 1:
            fdm_colorsplit.scale_bodies(bodies, scale)
        res = fdm_colorsplit.build(bodies, colors, bed, clear, painted)
        # piatti con più colori insieme (2026-12-10): solo stampanti multicolore;
        # "strati" solo a cambio testina (con l'AMS sarebbe un cambio per strato)
        mix = _mixing_info(machine)
        res["mix"] = {"tools": int(mix.get("tools") or 1) if mix.get("available") else 1,
                      "toolchanger": bool(mix.get("available") and mix.get("toolchanger"))}
        res["mixed"] = {}
        if res["mix"]["tools"] >= 2 and len(res["colors"]) >= 2:
            radius, rod = _seq_clearance(machine)
            modes = ["oggetti"] + (["strati"] if res["mix"]["toolchanger"] else [])
            for mode in modes:
                res["mixed"][mode] = fdm_colorsplit.mixed_plates(
                    res, (bed[0], bed[1]), mode, res["mix"]["tools"], radius, rod)
        return res

    try:
        res = await asyncio.to_thread(run)
    except fdm_colorsplit.ColorSplitError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    rid = uuid.uuid4().hex[:10]
    stem = Path(datas[0][1]).stem if len(datas) == 1 else "modello"
    _CSPLIT_CACHE[rid] = {"res": res, "stem": stem}
    while len(_CSPLIT_CACHE) > 4:
        _CSPLIT_CACHE.popitem(last=False)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return {
        "id": rid, "size": res["size"], "clear": round(clear, 3),
        "steps": res["steps"], "notes": res["notes"], "joints": res["joints"],
        "colors": [{
            "ext": c["ext"], "hex": c["hex"], "name": c["name"], "pieces": c["pieces"],
            "grams": c["grams"],
            "plates": [{"filename": f"{stem}_{c['name'].replace(' ', '_')}"
                                    f"{'' if len(c['plates']) == 1 else '_' + str(i + 1)}.stl",
                        "size": c["plate_sizes"][i], "stl_b64": b64(stl)}
                       for i, stl in enumerate(c["plates"])],
        } for c in res["colors"]],
        "assembled": [{"ext": a["ext"], "hex": a["hex"], "stl_b64": b64(a["stl"]),
                       "exploded_b64": b64(a["exploded"])} for a in res["assembled"]],
        "mix": res["mix"],
        "mixed": {mode: [{
            "colors": pl["colors"], "size": pl["size"], "tall": pl["tall"],
            "groups": [{"ext": e, "stl_b64": b64(fdm_colorsplit._stl(m))} for e, m in pl["groups"]],
        } for pl in plates] for mode, plates in res["mixed"].items()},
    }


def _seq_clearance(machine) -> tuple:
    """Spazio della testina per la stampa un oggetto alla volta, dal profilo
    OrcaSlicer della stampante: (raggio attorno all'ugello, altezza della
    barra/carrello sopra l'ugello). Senza profilo: valori prudenti."""
    radius, rod = 75.0, 20.0
    exe = fdm_slicer.find_slicer(machine)
    system = _machine_system(machine)
    root = fdm_presets.resources_dir(exe) if exe else None
    if system and root:
        try:
            m = fdm_presets.flatten(root, str(system["vendor"]), "machine", str(system["machine"]))
            num = lambda k: float(str(m.get(k) or 0).split(",")[0] or 0)  # noqa: E731
            r = max(num("extruder_clearance_radius"), num("extruder_clearance_max_radius"))
            h = num("extruder_clearance_height_to_rod")
            if r > 0:
                radius = r
            if h > 0:
                rod = h
        except (fdm_presets.PresetError, ValueError):
            pass
    return radius, rod


@app.get("/api/fdm/colorsplit/sample")
async def fdm_colorsplit_sample() -> Response:
    """Targhetta di prova a tre colori (per provare senza un modello proprio)."""
    data = await asyncio.to_thread(fdm_colorsplit.sample)
    return Response(content=data, media_type="model/3mf",
                    headers={"Content-Disposition": 'attachment; filename="targhetta_3_colori.3mf"'})


class _ColorSplitJobBody(BaseModel):
    id: str
    ext: int = 0
    plate: int = 0
    # "colore" = un piatto per colore (ext + plate); "oggetti"/"strati" =
    # piatto misto numero `plate` (2026-12-10)
    mode: str = "colore"
    machine_id: str
    filament_preset: Optional[str] = None


@app.post("/api/fdm/colorsplit/job", status_code=202)
async def fdm_colorsplit_job(body: _ColorSplitJobBody) -> dict:
    """Prepara un piatto (un colore) della divisione `id`."""
    _split_bed(body.machine_id)   # 404 se non e' una stampante FDM
    cached = _CSPLIT_CACHE.get(body.id)
    if cached is None:
        raise HTTPException(status_code=410, detail="La divisione non c'è più (FabCompass è stato riavviato): "
                                                    "torna al passo dei pezzi e rifalla.")
    if body.mode != "colore":
        return await _colorsplit_mixed_job(body, cached)
    col = next((c for c in cached["res"]["colors"] if c["ext"] == body.ext), None)
    if col is None or not 0 <= body.plate < len(col["plates"]):
        raise HTTPException(status_code=404, detail="Piatto non trovato.")
    machine = MACHINES[body.machine_id]
    overrides = await asyncio.to_thread(_with_presets, machine, None, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    suffix = "" if len(col["plates"]) == 1 else f"_{body.plate + 1}"
    design_name = f"fdm_{job_id}_{cached['stem']}_{col['name'].replace(' ', '_')}{suffix}.stl"
    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, col["plates"][body.plate])
    job = Job(id=job_id, name=design_name, process=Process.FDM, design_file=str(dest),
              machine_id=body.machine_id, status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


async def _colorsplit_mixed_job(body: _ColorSplitJobBody, cached: dict) -> dict:
    """Piatto con più colori: un oggetto alla volta ("oggetti") o strato per
    strato ("strati", solo stampanti a cambio testina)."""
    res = cached["res"]
    plates = res.get("mixed", {}).get(body.mode)
    if plates is None:
        raise HTTPException(status_code=422, detail=(
            "Con questa stampante i colori non si possono stampare insieme in questo modo: "
            "scegli «Un piatto per colore»."))
    if not 0 <= body.plate < len(plates):
        raise HTTPException(status_code=404, detail="Piatto non trovato.")
    machine = MACHINES[body.machine_id]
    pl = plates[body.plate]
    colors = {c["ext"]: c["hex"] for c in res["colors"]}
    data = await asyncio.to_thread(fdm_colorsplit.mixed_3mf, pl, colors)
    seq = "by object" if body.mode == "oggetti" else "by layer"
    overrides = await asyncio.to_thread(
        _with_presets, machine, {"process_set": {"print_sequence": seq}}, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    suffix = "" if len(plates) == 1 else f"_{body.plate + 1}"
    design_name = f"fdm_{job_id}_{cached['stem']}_colori{suffix}.3mf"
    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, data)
    job = Job(id=job_id, name=design_name, process=Process.FDM, design_file=str(dest),
              machine_id=body.machine_id, status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


# ------------------------------------------------ mattoncini da una foto (2026-12-09)
# La foto diventa un set di piastrine da costruzione (services/fdm/brickart.py):
# anteprima con istruzioni strato per strato, poi un piatto per volta per
# colore (stesso contratto di POST /api/fdm/jobs).

_BRICK_CACHE: "OrderedDict[str, Any]" = OrderedDict()


@app.post("/api/fdm/brickart/preview")
async def fdm_brickart_preview(file: UploadFile = File(...), machine_id: str = Form(...),
                               mode: str = Form("mosaico"), width: int = Form(24),
                               n_colors: int = Form(4), subject: bool = Form(False),
                               layers: int = Form(4), fit: str = Form("normale"),
                               colors: str = Form(""), close: bool = Form(False)) -> dict:
    """colors: facoltativo, i colori dei filamenti separati da virgola (#rrggbb)."""
    bed = _split_bed(machine_id)
    data = await file.read()
    if len(data) > 30 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Foto troppo grande (al massimo 30 MB).")
    cols = [c.strip() for c in colors.split(",") if re.fullmatch(r"#[0-9A-Fa-f]{6}", c.strip())]
    try:
        res = await asyncio.to_thread(fdm_brickart.build, data, mode, width, n_colors, subject, layers,
                                      cols or None, fit, (bed[0], bed[1]), True, close)
    except fdm_brickart.BrickArtError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    rid = uuid.uuid4().hex[:10]
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(file.filename or "foto").stem)[:40] or "foto"
    _BRICK_CACHE[rid] = {"res": res, "stem": stem}
    while len(_BRICK_CACHE) > 4:
        _BRICK_CACHE.popitem(last=False)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return {
        "id": rid, "mode": res["mode"], "studs": res["studs"], "layers": res["layers"], "size": res["size"],
        "colors": res["colors"], "base_color": res["base_color"], "pieces": res["pieces"], "notes": res["notes"],
        "steps": [{"layer": st["layer"], "count": st["count"], "parts": st["parts"],
                   "map_png_b64": b64(st["map_png"])} for st in res["steps"]],
        "preview": [{"layer": pv["layer"], "color": pv["color"], "stl_b64": b64(pv["stl"])} for pv in res["preview"]],
        "tiles": [{"n": t["n"], "studs": t["studs"], "size": t["size"],
                   "filename": f"{stem}_piastrella_{t['n']}.3mf"} for t in res.get("tiles", [])],
        "parts": [{"color": c["color"], "hex": c["hex"], "name": c["name"], "parts": c["parts"],
                   "pieces": c["pieces"], "grams": c["grams"],
                   "plates": [{"filename": f"{stem}_mattoncini_{c['name'].replace(' ', '_')}"
                                           f"{'' if len(c['plates']) == 1 else '_' + str(i + 1)}.stl",
                               "size": c["plate_sizes"][i]} for i in range(len(c["plates"]))]}
                  for c in res["parts"]],
    }


def _brick_plate(rid: str, color: int, plate: int):
    cached = _BRICK_CACHE.get(rid)
    if cached is None:
        raise HTTPException(status_code=410, detail="Il set non c'è più (FabCompass è stato riavviato): "
                                                    "torna al primo passo e rifallo.")
    col = next((c for c in cached["res"]["parts"] if c["color"] == color), None)
    if col is None or not 0 <= plate < len(col["plates"]):
        raise HTTPException(status_code=404, detail="Piatto non trovato.")
    return cached, col


@app.get("/api/fdm/brickart/{rid}/plate/{color}/{plate}")
async def fdm_brickart_plate(rid: str, color: int, plate: int) -> Response:
    cached, col = _brick_plate(rid, color, plate)
    suffix = "" if len(col["plates"]) == 1 else f"_{plate + 1}"
    name = f"{cached['stem']}_mattoncini_{col['name'].replace(' ', '_')}{suffix}.stl"
    return Response(content=col["plates"][plate], media_type="model/stl",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _brick_tile(rid: str, n: int):
    cached = _BRICK_CACHE.get(rid)
    if cached is None:
        raise HTTPException(status_code=410, detail="Il set non c'è più (FabCompass è stato riavviato): "
                                                    "torna al primo passo e rifallo.")
    tile = next((t for t in cached["res"].get("tiles", []) if t["n"] == n), None)
    if tile is None:
        raise HTTPException(status_code=404, detail="Piastrella non trovata.")
    return cached, tile


@app.get("/api/fdm/brickart/{rid}/tile/{n}")
async def fdm_brickart_tile(rid: str, n: int) -> Response:
    """Una piastrella nitida (3MF a colori, faccia sul piatto)."""
    cached, tile = _brick_tile(rid, n)
    name = f"{cached['stem']}_piastrella_{n}.3mf"
    return Response(content=tile["3mf"], media_type="model/3mf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


class _BrickTileJobBody(BaseModel):
    id: str
    n: int
    machine_id: str
    filament_preset: Optional[str] = None


@app.post("/api/fdm/brickart/tile_job", status_code=202)
async def fdm_brickart_tile_job(body: _BrickTileJobBody) -> dict:
    """Prepara una piastrella nitida: 3MF a colori, strati da 0,2 (i colori
    stanno nei primi 3)."""
    _split_bed(body.machine_id)
    cached, tile = _brick_tile(body.id, body.n)
    machine = MACHINES[body.machine_id]
    overrides = await asyncio.to_thread(
        _with_presets, machine, {"process_set": photo_color.mosaic_process(None)}, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    design_name = f"fdm_{job_id}_{cached['stem']}_piastrella_{body.n}.3mf"
    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, tile["3mf"])
    job = Job(id=job_id, name=design_name, process=Process.FDM, design_file=str(dest),
              machine_id=body.machine_id, status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


class _BrickJobBody(BaseModel):
    id: str
    color: int
    plate: int = 0
    machine_id: str
    filament_preset: Optional[str] = None


@app.post("/api/fdm/brickart/job", status_code=202)
async def fdm_brickart_job(body: _BrickJobBody) -> dict:
    """Prepara un piatto (un colore) del set `id`."""
    _split_bed(body.machine_id)
    cached, col = _brick_plate(body.id, body.color, body.plate)
    machine = MACHINES[body.machine_id]
    overrides = await asyncio.to_thread(_with_presets, machine, None, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    suffix = "" if len(col["plates"]) == 1 else f"_{body.plate + 1}"
    design_name = f"fdm_{job_id}_{cached['stem']}_mattoncini_{col['name'].replace(' ', '_')}{suffix}.stl"
    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, col["plates"][body.plate])
    job = Job(id=job_id, name=design_name, process=Process.FDM, design_file=str(dest),
              machine_id=body.machine_id, status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


# ------------------------------------------------ da foto a linee (2026-11-21)


class _TraceBody(BaseModel):
    image_b64: str
    mode: str = "contorno"
    width_mm: float = 100.0
    threshold: int = -1
    invert: bool = False
    detail: float = 0.5
    source: str = "auto"   # auto | logo (forme piene) | carta (disegno su foglio)


@app.post("/api/trace")
async def trace_image(body: _TraceBody) -> dict:
    """Foto o disegno -> SVG in mm (contorno o linea centrale), per laser e CNC."""
    if len(body.image_b64) > 30_000_000:
        raise HTTPException(status_code=413, detail="immagine troppo grande (max ~20 MB)")
    try:
        return await asyncio.to_thread(img_trace.trace, body.image_b64, body.mode, body.width_mm,
                                       body.threshold, body.invert, body.detail, body.source)
    except img_trace.TraceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ------------------------------------------------ calibrazioni guidate (2026-11-21)


def _calib_machine(machine_id: str):
    if machine_id not in MACHINES or MACHINES[machine_id].process != Process.FDM:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[machine_id]
    if _machine_system(machine) is None:
        raise HTTPException(status_code=422, detail=(
            "Le calibrazioni guidate servono le stampanti con il profilo ufficiale di "
            "OrcaSlicer: aggiungi la tua dal catalogo in Profili."))
    return machine


def _calib_filament(machine, filament_preset: Optional[str]) -> str:
    system = _machine_system(machine) or {}
    return (filament_preset or "").strip() or str(system.get("filament") or "")


def _calib_current(machine, filament: str) -> dict:
    """Valori del profilo filamento, con sopra quelli gia' calibrati."""
    system = _machine_system(machine)
    root = fdm_presets.resources_dir(fdm_slicer.find_slicer(machine))
    base: dict = {}
    if system and root:
        try:
            _, pr, f = fdm_presets.build_system_presets(root, system, None, filament or None)
            base = fdm_calib.current_values(f)
            try:
                base["support_top_z"] = float(str(pr.get("support_top_z_distance") or "").split(",")[0])
            except ValueError:
                base["support_top_z"] = None
            try:
                base["support_interface_spacing"] = float(str(pr.get("support_interface_spacing") or "").split(",")[0])
            except ValueError:
                base["support_interface_spacing"] = None
        except fdm_presets.PresetError:
            base = {}
    saved = fdm_calib.get_saved(machine.id, filament)
    return {"profile": base, "saved": saved,
            "effective": {**base, **{k: v for k, v in saved.items() if k != "updated"}}}


@app.get("/api/fdm/calibration/{machine_id}")
async def fdm_calibration_info(machine_id: str, filament_preset: Optional[str] = Query(None)) -> dict:
    """Stato delle calibrazioni guidate per stampante e filamento."""
    machine = _calib_machine(machine_id)
    filament = _calib_filament(machine, filament_preset)
    cur = await asyncio.to_thread(_calib_current, machine, filament)
    return {"machine_id": machine_id, "filament": filament,
            "dialect": machine.gcode_dialect, **cur,
            "joints": fdm_calib.joint_fit(machine_id)}


class _CalibJobBody(BaseModel):
    machine_id: str
    test: str
    material: str = "PLA"
    bowden: bool = False
    filament_preset: Optional[str] = None
    # prova dei supporti: serie di distanze (normale, fine, altro) e, con
    # «altro», il filamento dell'interfaccia
    variant: Optional[str] = None
    support_filament: Optional[str] = None


@app.post("/api/fdm/calibration/spec")
def fdm_calibration_spec(body: _CalibJobBody) -> dict:
    """Valori della prova (per disegnare la torre con i valori)."""
    try:
        return fdm_calib.spec(body.test, body.material, body.bowden, body.variant)
    except fdm_calib.CalibrationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/fdm/calibration/job", status_code=202)
async def fdm_calibration_job(body: _CalibJobBody) -> dict:
    """Prepara la stampa di prova (stesso contratto di /api/fdm/jobs)."""
    machine = _calib_machine(body.machine_id)
    try:
        sp = fdm_calib.spec(body.test, body.material, body.bowden, body.variant)
        if sp["test"] == "incastri":
            sp["fit"] = fdm_calib.joint_fit(machine.id)
        # supporti e interfaccia: 3MF, perché ogni mensolina ha il suo valore
        plate = fdm_calib.is_plate_test(sp)
        stl = await asyncio.to_thread(fdm_calib.plate_3mf if plate else fdm_calib.model_stl, sp)
    except fdm_calib.CalibrationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    support_filament = (body.support_filament or "").strip() or None
    if sp.get("variant") == "altro":
        if not support_filament:
            raise HTTPException(status_code=422, detail="Scegli il filamento dell'interfaccia.")
        info = await asyncio.to_thread(_mixing_info, machine)
        if not info.get("available") or int(info.get("tools") or 1) < 2:
            raise HTTPException(status_code=422, detail=(
                "Per l'interfaccia in un altro filamento serve una stampante con almeno due "
                "filamenti (AMS o più testine)."))
        if support_filament not in _fdm_presets(machine).get("filament", []):
            raise HTTPException(status_code=422, detail=f"Filamento dell'interfaccia non compatibile: {support_filament}")
    overrides = {"calib": sp, "process_set": fdm_calib.process_set(sp),
                 "filament_set": fdm_calib.filament_set(sp)}
    if sp.get("variant") == "altro":
        overrides["support_filament"] = support_filament
    overrides = await asyncio.to_thread(_with_presets, machine, overrides, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    design_name = f"fdm_{job_id}_prova_{sp['test']}.{'3mf' if plate else 'stl'}"
    dest = DESIGNS_DIR / design_name
    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(stl)
    job = Job(id=job_id, name=design_name, process=Process.FDM, design_file=str(dest),
              machine_id=body.machine_id, status=JobStatus.DRAFT, created=_now(),
              process_overrides=overrides)
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


class _CalibSaveBody(BaseModel):
    machine_id: str
    test: str
    choice: float
    material: str = "PLA"
    bowden: bool = False
    filament_preset: Optional[str] = None
    variant: Optional[str] = None


@app.post("/api/fdm/calibration/save")
async def fdm_calibration_save(body: _CalibSaveBody) -> dict:
    """Salva il valore scelto: segmento/blocco (indice da 0) o, per il PA,
    l'altezza misurata in mm."""
    machine = _calib_machine(body.machine_id)
    filament = _calib_filament(machine, body.filament_preset)
    try:
        sp = fdm_calib.spec(body.test, body.material, body.bowden, body.variant)
        cur = await asyncio.to_thread(_calib_current, machine, filament)
        values = fdm_calib.result_value(sp, body.choice, cur["effective"])
    except fdm_calib.CalibrationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    saved = fdm_calib.save(machine.id, filament, values)
    return {"machine_id": machine.id, "filament": filament, "saved": saved, "value": values}


class _CalibRapidSaveBody(BaseModel):
    machine_id: str
    material: str = "PLA"
    bowden: bool = False
    filament_preset: Optional[str] = None
    # indice scelto (da 0) per ogni prova del piatto; None = non salvare
    flusso: Optional[int] = None
    supporti: Optional[int] = None
    retrazione: Optional[int] = None


@app.post("/api/fdm/calibration/save-rapida")
async def fdm_calibration_save_rapid(body: _CalibRapidSaveBody) -> dict:
    """Calibrazione rapida: salva insieme flusso, supporti e retrazione."""
    machine = _calib_machine(body.machine_id)
    filament = _calib_filament(machine, body.filament_preset)
    try:
        sp = fdm_calib.spec("rapida", body.material, body.bowden)
        cur = await asyncio.to_thread(_calib_current, machine, filament)
        values = fdm_calib.result_rapid(sp, {"flusso": body.flusso, "supporti": body.supporti,
                                             "retrazione": body.retrazione}, cur["effective"])
    except (fdm_calib.CalibrationError, IndexError) as exc:
        raise HTTPException(status_code=422, detail=str(exc) or "scelta non valida") from exc
    saved = fdm_calib.save(machine.id, filament, values)
    return {"machine_id": machine.id, "filament": filament, "saved": saved, "value": values}


class _CalibLinkBody(BaseModel):
    machine_id: str
    test: str
    vendor: str
    material: str
    color: Optional[str] = None
    color_name: Optional[str] = None
    filament_preset: Optional[str] = None


@app.post("/api/fdm/calibration/link")
def fdm_calibration_link(body: _CalibLinkBody) -> dict:
    """Dopo «Salva questo valore»: di che filamento si tratta (marca, tipo,
    colore). Così il Magazzino sa quali bobine sono calibrate."""
    machine = _calib_machine(body.machine_id)
    filament = _calib_filament(machine, body.filament_preset)
    try:
        fil = fdm_calib.link_filament(machine.id, filament, body.test, body.vendor,
                                      body.material, body.color, body.color_name)
    except fdm_calib.CalibrationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"machine_id": machine.id, "filament": filament, "linked": fil}


class _CalibApplyBody(BaseModel):
    machine_id: str
    key: str


@app.post("/api/fdm/calibration/apply")
def fdm_calibration_apply(body: _CalibApplyBody) -> dict:
    """«Usa queste calibrazioni»: rimette sul profilo i valori salvati per
    una marca e un tipo di filamento."""
    machine = _calib_machine(body.machine_id)
    try:
        r = fdm_calib.apply_filament(machine.id, body.key)
    except fdm_calib.CalibrationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"machine_id": machine.id, **r}


def _spools_calibration(spools: list) -> dict:
    """Per ogni bobina e ogni stampante 3D dell'utente: quante calibrazioni
    di base sono fatte per la sua marca e tipo, e se sul suo colore."""
    machines = []
    for mid in _mine_payload()["ids"]:
        m = MACHINES.get(mid)
        if m is not None and m.process == Process.FDM and _machine_system(m) is not None:
            machines.append(m)
    required = [(t, k, lbl) for t, k, lbl, _w, opt in _readiness.FDM_CALIB if not opt]
    store = fdm_calib.load_all()
    out: dict = {}
    for sp in spools:
        if sp.get("archived"):
            continue
        rows = []
        try:
            key = fdm_calib.filament_key(sp.get("vendor") or "", sp.get("material") or "")
        except fdm_calib.CalibrationError:
            key = None
        for m in machines:
            row = {"machine_id": m.id, "machine_name": m.name, "key": key, "done": 0,
                   "total": len(required), "missing": [lbl for _t, _k, lbl in required],
                   "same_color": False, "colors": [], "active": False, "preset": None}
            fil = (fdm_calib.filament_links(m.id).get(key) if key else None) or {}
            if fil:
                vals = fil.get("values") or {}
                row["done"] = sum(1 for _t, k, _l in required if vals.get(k) is not None)
                row["missing"] = [lbl for _t, k, lbl in required if vals.get(k) is None]
                cols = fil.get("colors") or {}
                row["colors"] = [{"color": c, "name": n} for c, n in cols.items()]
                row["same_color"] = any(spools_svc.color_distance(sp.get("color"), c) < 40 for c in cols)
                row["preset"] = fil.get("preset")
                row["active"] = ((store.get(m.id) or {}).get(fil.get("preset") or "") or {}).get("filamento") == key
            rows.append(row)
        out[sp["id"]] = rows
    return {"machines": [{"id": m.id, "name": m.name} for m in machines], "spools": out}


@app.get("/api/spools/calibration")
def spools_calibration() -> dict:
    return _spools_calibration(spools_svc.list_spools(False))


class _CalibJointsBody(BaseModel):
    machine_id: str
    # per incastro (pins, dovetail, inserts): 1 = troppo stretto,
    # 0 = giusto, -1 = troppo largo
    answers: Dict[str, int]


@app.post("/api/fdm/calibration/joints")
def fdm_calibration_joints(body: _CalibJointsBody) -> dict:
    """Risultato della prova degli incastri: corregge il gioco di perni,
    coda di rondine e fori degli inserti per questa stampante."""
    machine = _calib_machine(body.machine_id)
    try:
        values = fdm_calib.joint_result(fdm_calib.joint_fit(machine.id), body.answers)
    except fdm_calib.CalibrationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    fdm_calib.save_joint_fit(machine.id, values)
    _readiness.mark(machine.id, "incastri")
    return {"machine_id": machine.id, "joints": values}


@app.delete("/api/fdm/calibration/{machine_id}/joints")
def fdm_calibration_joints_reset(machine_id: str) -> dict:
    """Torna alle misure di serie degli incastri."""
    machine = _calib_machine(machine_id)
    fdm_calib.reset_joint_fit(machine.id)
    return {"ok": True, "joints": fdm_calib.joint_fit(machine.id)}


@app.delete("/api/fdm/calibration/{machine_id}")
def fdm_calibration_reset(machine_id: str, filament_preset: Optional[str] = Query(None)) -> dict:
    """Torna ai valori del profilo ufficiale."""
    machine = _calib_machine(machine_id)
    fdm_calib.reset(machine.id, _calib_filament(machine, filament_preset))
    return {"ok": True}


# ------------------------------------------------ catalogo stampanti (2026-11-21)


def _orca_profiles_root() -> Optional[Path]:
    probe = MACHINES.get("fdm_generic") or next(
        (m for m in MACHINES.values() if m.process == Process.FDM), None)
    return fdm_presets.resources_dir(fdm_slicer.find_slicer(probe)) if probe else None


def _save_user_machine(profile: dict) -> MachineProfile:
    m = MachineProfile(**profile)
    d = _config.USER_MACHINES_DIR
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f"{m.id}.json.tmp"
    tmp.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, d / f"{m.id}.json")
    MACHINES[m.id] = m
    _mine_add(m.id)
    return m


# ------------------------------------------------ le mie macchine (2026-12-02)


# fresatrice Makera -> il suo modulo laser (è la stessa macchina)
_LASER_MODULE = {"makera_z1pro": "makera_z1pro_laser", "makera_carvera": "makera_carvera_laser",
                 "makera_carvera_air": "makera_carvera_air_laser"}


def _initial_mine() -> List[str]:
    """Prima volta (file assente): macchine aggiunte dall'utente + quelle
    collegate in rete (Makera compresa). Il modulo laser della Z1 (o della
    Carvera) va con la sua fresatrice: è la stessa macchina."""
    ids = [mid for mid in MACHINES if mid not in _BUILTIN_MACHINES]
    for c in list_connections()["connections"]:
        if c["configured"]:
            ids.append(c["machine_id"])
    for cnc, laser in _LASER_MODULE.items():
        if cnc in ids and laser in MACHINES and laser not in ids:
            ids.append(laser)
    return ids


def _mine_add(machine_id: str) -> None:
    """Aggiunta o collegata: entra fra le mie macchine (mai blocca la chiamata)."""
    try:
        my_machines.add(machine_id, _initial_mine() if not my_machines.exists() else ())
        laser = _LASER_MODULE.get(machine_id)
        if laser and laser in MACHINES:
            my_machines.add(laser)
    except OSError:
        logging.getLogger(__name__).warning("non riesco a salvare le mie macchine")


def _mine_payload() -> dict:
    ids = my_machines.load()
    if ids is None:
        ids = my_machines.save(_initial_mine())
    return {"ids": [i for i in ids if i in MACHINES]}


# ---------------------------------------------------------------------------
# Laser e CNC Grbl via USB (2026-12-12, services/cnc/grbl_setup.py): porta
# USB, lettura delle impostazioni ($$) e controlli; correzioni del profilo
# (services/machine_tweaks.py).
#   GET    /api/grbl/ports                porte seriali del PC
#   GET    /api/grbl/{id}                 porta salvata, correzioni, ultima lettura
#   POST   /api/grbl/{id}/connect         {port, baud} salva e legge
#   POST   /api/grbl/{id}/probe           rilegge
#   POST   /api/grbl/{id}/setting         {key, value} solo $32 e $30
#   POST   /api/grbl/{id}/adopt           {patch} corregge il profilo
#   DELETE /api/grbl/{id}/tweaks          toglie le correzioni
# ---------------------------------------------------------------------------

_GRBL_DIALECTS = ("grbl", "grbl_laser")
_GRBL_LAST: Dict[str, dict] = {}


def _is_grbl_usb(machine) -> bool:
    md = machine if isinstance(machine, dict) else machine.model_dump()
    return (md.get("gcode_dialect") in _GRBL_DIALECTS
            and ((md.get("connection") or {}).get("type") or "usb") == "usb")


def _grbl_machine(machine_id: str) -> MachineProfile:
    m = MACHINES.get(machine_id)
    if m is None:
        raise HTTPException(status_code=404, detail="machine not found")
    if not _is_grbl_usb(m):
        raise HTTPException(status_code=422, detail=f"{m.name} non si collega con Grbl via USB")
    return m


def _grbl_port(machine_id: str) -> tuple:
    conn = conn_store.effective_connection(MACHINES[machine_id].model_dump())
    return conn.get("port"), int(conn.get("baud") or 115200)


def _grbl_busy(machine_id: str) -> None:
    from .services.cnc import grbl_stream
    s = grbl_stream.get(machine_id)
    if s is not None and s.is_alive():
        raise HTTPException(status_code=409, detail="La macchina sta lavorando: aspetta la fine o fermala.")


def _grbl_read(machine_id: str, port: Optional[str] = None, baud: Optional[int] = None) -> dict:
    from .services.cnc import grbl_setup
    if port is None:
        port, baud = _grbl_port(machine_id)
    baud = int(baud or 115200)
    if not port:
        raise HTTPException(status_code=409, detail="Scegli prima la porta USB della macchina.")
    _grbl_busy(machine_id)
    try:
        r = grbl_setup.probe(str(port), baud)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "port": port, "baud": baud,
                "detail": f"non riesco ad aprire {port}: {exc}. Chiudi LightBurn, LaserGRBL o il programma "
                          "del produttore (tengono occupata la porta) e controlla il cavo."}
    if not r["grbl"]:
        return {"ok": False, "port": port, "baud": baud, "raw": r["raw"],
                "detail": f"Su {port} non risponde Grbl. Prova un'altra porta, controlla che la macchina sia "
                          "accesa e la velocità (di solito 115200)."}
    md = MACHINES[machine_id].model_dump()
    out = {"ok": True, "port": port, "baud": baud, **r,
           "checks": grbl_setup.checks(r["settings"], md)}
    out.pop("raw", None)
    _GRBL_LAST[machine_id] = out
    # controlli prima dell'uso: impostazioni a posto (nessun avviso)
    _readiness.mark(machine_id, "impostazioni",
                    not any(c.get("level") == "warn" for c in out["checks"]))
    return out


class _GrblConnect(BaseModel):
    port: str
    baud: int = 115200


class _GrblSetting(BaseModel):
    key: int
    value: float


class _GrblAdopt(BaseModel):
    patch: Dict[str, Any]


@app.get("/api/grbl/ports")
def grbl_ports() -> dict:
    from .services.cnc import grbl_setup
    return {"ports": grbl_setup.ports()}


@app.get("/api/grbl/{machine_id}")
def grbl_info(machine_id: str) -> dict:
    _grbl_machine(machine_id)
    port, baud = _grbl_port(machine_id)
    return {"port": port, "baud": baud, "tweaks": _tweaks.get(machine_id),
            "last": _GRBL_LAST.get(machine_id)}


@app.post("/api/grbl/{machine_id}/connect")
def grbl_connect(machine_id: str, body: _GrblConnect) -> dict:
    from .services.cnc import grbl_setup
    _grbl_machine(machine_id)
    port = body.port.strip()
    if not grbl_setup.PORT_RE.match(port):
        raise HTTPException(status_code=422, detail="Porta non valida: scegline una dall'elenco (per esempio COM3).")
    if body.baud not in (9600, 19200, 38400, 57600, 115200, 230400, 250000):
        raise HTTPException(status_code=422, detail="Velocità della porta non valida.")
    out = _grbl_read(machine_id, port, body.baud)
    if out.get("ok"):
        # si salva solo se risponde Grbl: una porta sbagliata non resta
        stored = conn_store.get_stored(machine_id) or {}
        stored.update({"type": "usb", "port": port, "baud": body.baud})
        conn_store.save_config(machine_id, stored)
        _mine_add(machine_id)
    return out


@app.post("/api/grbl/{machine_id}/probe")
def grbl_probe(machine_id: str) -> dict:
    _grbl_machine(machine_id)
    return _grbl_read(machine_id)


@app.post("/api/grbl/{machine_id}/setting")
def grbl_setting(machine_id: str, body: _GrblSetting) -> dict:
    from .services.cnc import grbl_setup
    m = _grbl_machine(machine_id)
    if body.key == 32 and m.process != Process.LASER:
        raise HTTPException(status_code=422, detail="$32 serve solo ai laser.")
    port, baud = _grbl_port(machine_id)
    if not port:
        raise HTTPException(status_code=409, detail="Scegli prima la porta USB della macchina.")
    _grbl_busy(machine_id)
    try:
        grbl_setup.write_setting(str(port), baud, body.key, body.value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return _grbl_read(machine_id)


@app.post("/api/grbl/{machine_id}/adopt")
def grbl_adopt(machine_id: str, body: _GrblAdopt) -> dict:
    from .services.cnc import grbl_setup
    _grbl_machine(machine_id)
    try:
        tw = _tweaks.update(machine_id, body.patch)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _apply_tweak(machine_id)
    last = _GRBL_LAST.get(machine_id)
    if last:
        last["checks"] = grbl_setup.checks(last["settings"], MACHINES[machine_id].model_dump())
        _readiness.mark(machine_id, "impostazioni",
                        not any(c.get("level") == "warn" for c in last["checks"]))
    return {"tweaks": tw, "last": last}


@app.delete("/api/grbl/{machine_id}/tweaks")
def grbl_tweaks_clear(machine_id: str) -> dict:
    from .services.cnc import grbl_setup
    _grbl_machine(machine_id)
    _tweaks.clear(machine_id)
    _apply_tweak(machine_id)
    last = _GRBL_LAST.get(machine_id)
    if last:
        last["checks"] = grbl_setup.checks(last["settings"], MACHINES[machine_id].model_dump())
    return {"tweaks": {}, "last": last}


# ---------------------------------------------------------------------------
# «Com'è andata?» dopo un lavoro (2026-12-12, services/outcomes.py): diario
# locale delle prove; la pagina prepara anche la segnalazione su GitHub.
# ---------------------------------------------------------------------------

class _OutcomeIn(BaseModel):
    process: str
    machine_id: str
    rating: str
    note: str = ""
    job_id: str = ""
    what: str = ""


@app.post("/api/outcomes", status_code=201)
def outcome_add(body: _OutcomeIn) -> dict:
    from .services import outcomes
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    try:
        return outcomes.add(body.model_dump(), MACHINES[body.machine_id].name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/outcomes")
def outcome_list(machine_id: Optional[str] = None) -> dict:
    from .services import outcomes
    items = outcomes.load()
    if machine_id:
        items = [o for o in items if o.get("machine_id") == machine_id]
    return {"items": items[-50:][::-1], "summary": outcomes.summary(items)}


# ------------------------------------------------ controlli prima dell'uso
# (2026-12-13) Icone e promemoria per ogni macchina: calibrazioni della
# stampa 3D per filamento, collegamento, fuoco, prova del materiale,
# prime mosse della CNC... (services/readiness.py).

def _readiness_for(machine_id: str, filament_preset: Optional[str] = None) -> dict:
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[machine_id]
    md = machine.model_dump()
    calibratable = md.get("process") == Process.FDM and _machine_system(machine) is not None
    saved, filament, joints = {}, "", {}
    if calibratable:
        filament = _calib_filament(machine, filament_preset)
        saved = fdm_calib.get_saved(machine_id, filament)
        joints = fdm_calib.joint_fit(machine_id)
    return _readiness.build(md, conn_store.effective_connection(md), conn_store.is_network_configured,
                            calib_saved=saved, joints=joints, calibratable=calibratable,
                            filament=filament)


@app.get("/api/readiness/{machine_id}")
def readiness_get(machine_id: str, filament_preset: Optional[str] = Query(None)) -> dict:
    """Controlli prima di usare la macchina, con lo stato di ognuno."""
    return _readiness_for(machine_id, filament_preset)


class _ReadinessMark(BaseModel):
    done: bool = True


@app.post("/api/readiness/{machine_id}/{item}")
def readiness_mark(machine_id: str, item: str, body: _ReadinessMark) -> dict:
    """Segna come fatto (o da rifare) un controllo che FabCompass non può
    vedere da solo: occhiali, fuoco, prova del materiale, prime mosse..."""
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    if item not in _readiness.MANUAL_IDS:
        raise HTTPException(status_code=422, detail="Questo controllo si segna da solo quando fai la prova.")
    _readiness.mark(machine_id, item, body.done)
    return _readiness_for(machine_id)


class _MineBody(BaseModel):
    machine_id: str


@app.get("/api/my-machines")
def get_my_machines() -> dict:
    """Le macchine dell'utente (Profili → «Le tue macchine»)."""
    return _mine_payload()


@app.post("/api/my-machines")
def add_my_machine(body: _MineBody) -> dict:
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    _mine_payload()                      # crea l'elenco iniziale se manca
    _mine_add(body.machine_id)
    return _mine_payload()


@app.delete("/api/my-machines/{machine_id}")
def remove_my_machine(machine_id: str) -> dict:
    """Toglie dalle mie macchine (il profilo di serie resta in FabCompass)."""
    _mine_payload()
    my_machines.remove(machine_id)
    return _mine_payload()


@app.get("/api/machines/catalog")
async def machine_catalog() -> dict:
    """Stampanti 3D dei preset ufficiali installati con OrcaSlicer (marca ->
    modello -> ugello), da aggiungere con un clic."""
    root = await asyncio.to_thread(_orca_profiles_root)
    if root is None:
        return {"available": False, "vendors": [],
                "detail": "OrcaSlicer non trovato: installalo per avere il catalogo delle stampanti"}
    vendors = await asyncio.to_thread(fdm_catalog.list_catalog, root)
    for v in vendors:
        for mo in v["models"]:
            for e in mo["variants"]:
                e["added"] = e["id"] in MACHINES
    return {"available": True, "vendors": vendors,
            "count": sum(len(mo["variants"]) for v in vendors for mo in v["models"])}


class _CatalogAddBody(BaseModel):
    vendor: str
    preset: str


@app.post("/api/machines/catalog", status_code=201)
async def add_catalog_machine(body: _CatalogAddBody) -> dict:
    root = await asyncio.to_thread(_orca_profiles_root)
    if root is None:
        raise HTTPException(status_code=409, detail="OrcaSlicer non trovato: installalo e riprova")
    mid = fdm_catalog.machine_id(body.vendor, body.preset)
    if mid in MACHINES:
        _mine_add(mid)
        return MACHINES[mid].model_dump()
    try:
        profile = await asyncio.to_thread(fdm_catalog.make_profile, root, body.vendor, body.preset)
    except fdm_catalog.CatalogError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _save_user_machine(profile).model_dump()


@app.post("/api/machines/custom", status_code=201)
async def add_custom_machine(body: Dict[str, Any]) -> dict:
    """CNC o laser Grbl generico con misure e potenza dell'utente."""
    try:
        profile = fdm_catalog.make_custom(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if profile["id"] in _BUILTIN_MACHINES:
        raise HTTPException(status_code=409, detail="esiste già una macchina con questo nome: scegline un altro")
    return _save_user_machine(profile).model_dump()


@app.delete("/api/machines/{machine_id}")
async def delete_user_machine(machine_id: str) -> dict:
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    if machine_id in _BUILTIN_MACHINES:
        raise HTTPException(status_code=409, detail="le macchine incluse in FabCompass non si possono togliere")
    MACHINES.pop(machine_id, None)
    try:
        (_config.USER_MACHINES_DIR / f"{machine_id}.json").unlink()
    except FileNotFoundError:
        pass
    if my_machines.exists():
        my_machines.remove(machine_id)
    return {"ok": True, "id": machine_id}


def _with_presets(machine, overrides: Optional[dict],
                  process_preset: Optional[str], filament_preset: Optional[str]) -> Optional[dict]:
    """Aggiunge a process_overrides i profili scelti (validati: 422 se non
    compatibili con la stampante)."""
    process_preset = (process_preset or "").strip() or None
    filament_preset = (filament_preset or "").strip() or None
    if not process_preset and not filament_preset:
        return overrides
    info = _fdm_presets(machine)
    if not info["available"]:
        raise HTTPException(status_code=422, detail="questa stampante non ha profili ufficiali selezionabili")
    if process_preset and process_preset not in info["process"]:
        raise HTTPException(status_code=422, detail=f"profilo di qualità non compatibile: {process_preset}")
    if filament_preset and filament_preset not in info["filament"]:
        raise HTTPException(status_code=422, detail=f"profilo filamento non compatibile: {filament_preset}")
    out = dict(overrides or {})
    if process_preset:
        out["process_preset"] = process_preset
    if filament_preset:
        out["filament_preset"] = filament_preset
    return out


# ------------------------------------------------ colori misti (2026-11-21)


def _mixing_info(machine) -> dict:
    """Colori misti possibili? Servono OrcaSlicer 2.5+ (color mixing) e
    piu' testine (o un cambio filamento automatico)."""
    exe = fdm_slicer.find_slicer(machine)
    if exe is None:
        return {"available": False, "tools": 0, "detail": "OrcaSlicer non trovato"}
    if not fdm_presets.packaged_profiles(exe):
        return {"available": False, "tools": 0,
                "detail": "Serve OrcaSlicer 2.5 o più recente (colori misti): aggiornalo."}
    system = _machine_system(machine)
    tools, single_mm = 1, False
    root = fdm_presets.resources_dir(exe)
    if system and root:
        try:
            m = fdm_presets.flatten(root, str(system["vendor"]), "machine", str(system["machine"]))
            nd = m.get("nozzle_diameter")
            tools = len(nd) if isinstance(nd, list) and nd else 1
            single_mm = str(m.get("single_extruder_multi_material", "0")) == "1"
        except fdm_presets.PresetError:
            pass
    if tools < 2 and not single_mm:
        return {"available": False, "tools": tools,
                "detail": "Questa stampante ha una sola testina e nessun cambio filamento automatico."}
    return {"available": True, "tools": max(tools, 4 if single_mm and tools < 2 else tools),
            "toolchanger": tools >= 2,
            "detail": None if tools >= 2 else _NO_MIX_AMS}


# ------------------------------------------------ spurgo al cambio colore (2026-12-02)


def _fdm_machine_or_404(machine_id: str):
    if machine_id not in MACHINES or MACHINES[machine_id].process != Process.FDM:
        raise HTTPException(status_code=404, detail="machine not found")
    return MACHINES[machine_id]


class _PurgeBody(BaseModel):
    mode: str


@app.get("/api/fdm/machines/{machine_id}/purge")
async def fdm_purge_get(machine_id: str) -> dict:
    """Dove spurga la stampante al cambio colore: torre / riempimento / nessuna."""
    _fdm_machine_or_404(machine_id)
    from .services.fdm import purge
    return {"mode": purge.get(machine_id), "modes": list(purge.MODES)}


@app.post("/api/fdm/machines/{machine_id}/purge")
async def fdm_purge_set(machine_id: str, body: _PurgeBody) -> dict:
    _fdm_machine_or_404(machine_id)
    from .services.fdm import purge
    try:
        return {"mode": purge.set_mode(machine_id, body.mode), "modes": list(purge.MODES)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ------------------------------------------- prima di stampare (2026-12-14)


class _PrestartBody(BaseModel):
    values: Dict[str, bool]


async def _prestart_client(machine_id: str):
    """Client di rete e famiglia (fdm/prestart.py); None se la stampante
    non è collegata in rete o non è raggiungibile."""
    try:
        client = _client_for(_effective_machine(machine_id))
    except Exception:
        return None, None
    if client is None:
        return None, None
    from .services.fdm import prestart
    return client, await prestart.family(client)


@app.get("/api/fdm/machines/{machine_id}/prestart")
async def fdm_prestart_get(machine_id: str) -> dict:
    """Cosa può fare la stampante prima di stampare (livellamento, flusso,
    vibrazioni) e cosa è scelto. options vuoto = nessuna scelta (stampante
    non in rete, spenta o che fa solo il suo G-code di avvio)."""
    _fdm_machine_or_404(machine_id)
    from .services.fdm import prestart
    _client, fam = await _prestart_client(machine_id)
    vals = prestart.get(machine_id, fam)
    return {"family": fam,
            "options": [{**o, "value": vals[o["id"]]} for o in prestart.options(fam)]}


@app.post("/api/fdm/machines/{machine_id}/prestart")
async def fdm_prestart_set(machine_id: str, body: _PrestartBody) -> dict:
    _fdm_machine_or_404(machine_id)
    from .services.fdm import prestart
    _client, fam = await _prestart_client(machine_id)
    if fam is None:
        raise HTTPException(status_code=409, detail=(
            "La stampante non risponde o non ha scelte prima della stampa: accendila e riprova."))
    try:
        vals = prestart.set_values(machine_id, fam, body.values)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"family": fam,
            "options": [{**o, "value": vals[o["id"]]} for o in prestart.options(fam)]}


async def _prestart_values(machine_id: str, client) -> Optional[Dict[str, bool]]:
    """Scelte salvate da passare a client.start(prepare=...); None se la
    stampante non ne ha (così i client senza il parametro non cambiano)."""
    from .services.fdm import prestart
    fam = await prestart.family(client)
    return prestart.get(machine_id, fam) if fam else None


@app.get("/api/fdm/mixing")
async def fdm_mixing(machine_id: str) -> dict:
    if machine_id not in MACHINES or MACHINES[machine_id].process != Process.FDM:
        raise HTTPException(status_code=404, detail="machine not found")
    return await asyncio.to_thread(_mixing_info, MACHINES[machine_id])


class _MixPreviewBody(BaseModel):
    mix: Dict[str, Any]


@app.post("/api/fdm/mixing/preview")
def fdm_mixing_preview(body: _MixPreviewBody) -> dict:
    """Colore che si vedra' (misto) o colori della sfumatura."""
    try:
        return mixcolor.preview_colors(body.mix)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# Progetto .3mf preparato per una stampante (feedback 2026-11-23: un .3mf
# della Kobra X aperto con la U1 scelta). Lo slicing usa SEMPRE i profili
# della stampante scelta: qui si dice per quale stampante era il file e a
# quale stampante di FabCompass corrisponde, cosi' l'interfaccia lo spiega.
def _match_fdm_machine(info: Dict[str, str]) -> Optional[str]:
    pid = info.get("printer_settings_id", "").lower()
    model = info.get("printer_model", "").lower()
    by_name = None
    for mid, m in MACHINES.items():
        if getattr(m, "process", None) not in (Process.FDM, "fdm"):
            continue
        system = fdm_slicer._slicer_cfg(m).get("system")
        if pid and isinstance(system, dict) and str(system.get("machine", "")).lower() == pid:
            return mid
        if model and by_name is None and fdm_slicer._name(m).lower() == model:
            by_name = mid
    return by_name


@app.post("/api/fdm/project-info")
def fdm_project_info(file: UploadFile = File(...)) -> dict:
    if Path(file.filename or "").suffix.lower() != ".3mf":
        return {"printer": None, "machine_id": None, "plates": 1}
    from .services.fdm import project_plates
    plates = project_plates.count(file.file)
    info = fdm_slicer.project_printer(file.file)
    if not info:
        return {"printer": None, "machine_id": None, "plates": plates}
    return {
        "plates": plates,
        "printer": info.get("printer_model") or info.get("printer_settings_id"),
        "printer_preset": info.get("printer_settings_id"),
        "process_preset": info.get("print_settings_id"),
        "layer_height": info.get("layer_height"),
        "machine_id": _match_fdm_machine(info),
    }


# Supporto in un altro filamento (2026-12-10, richiesta dell'utente): solo
# l'interfaccia (gli strati che toccano il pezzo) nel secondo filamento, che
# non si attacca al primo (PLA con PETG, o un filamento «per supporti»):
# distanza zero, interfaccia piena, il resto del supporto nel filamento
# del pezzo (il filamento speciale costa di più).
# (2026-12-13: le impostazioni stanno in calibration.py, con la spaziatura
# trovata dalla prova «interfaccia in un altro filamento» se c'è)
SUPPORT_OTHER_SET = fdm_calib.SUPPORT_OTHER_SET


def _check_support_filament(machine, supports, mix, filename, name: str) -> None:
    if supports != "on":
        raise HTTPException(status_code=422, detail="Il supporto in un altro filamento serve con i supporti accesi.")
    if mix:
        raise HTTPException(status_code=422, detail="Il supporto in un altro filamento non va insieme ai colori misti.")
    if Path(filename or "").suffix.lower() not in (".stl", ".obj", ".ply"):
        raise HTTPException(status_code=422, detail=(
            "Il supporto in un altro filamento si fa su un modello STL, OBJ o PLY "
            "(un progetto 3MF ha già i suoi filamenti: imposta il supporto nello slicer)."))
    info = _mixing_info(machine)
    if not info.get("available") or int(info.get("tools") or 1) < 2:
        raise HTTPException(status_code=422, detail=(
            "Per il supporto in un altro filamento serve una stampante con almeno due filamenti "
            "(AMS o più testine)."))
    if name not in _fdm_presets(machine).get("filament", []):
        raise HTTPException(status_code=422, detail=f"Filamento del supporto non compatibile: {name}")


def _support_3mf(dest: Path) -> bytes:
    """Il modello in un 3MF con due filamenti: il pezzo sul primo, il
    secondo resta per l'interfaccia dei supporti."""
    import trimesh

    m = trimesh.load(str(dest), force="mesh")
    if not isinstance(m, trimesh.Trimesh) or len(m.faces) == 0:
        raise ValueError("Il modello è vuoto o non si legge.")
    name = Path(dest).stem
    return color_export.write_3mf([(name, 0, m.vertices.tolist(), m.faces.tolist())],
                                  {0: "#F2F2F2", 1: "#5B8DEF"}, assembly_name=name)


@app.post("/api/fdm/jobs", status_code=202)
async def create_fdm_job(
    file: UploadFile = File(...),
    machine_id: Optional[str] = Query(None),
    mix: Optional[str] = Form(None),
    supports: Optional[str] = Query(None),
    support_type: Optional[str] = Query(None),
    process_preset: Optional[str] = Query(None),
    filament_preset: Optional[str] = Query(None),
    support_filament: Optional[str] = Query(None),
    machine_id_form: Optional[str] = Form(None, alias="machine_id"),
) -> dict:
    # machine_id anche come campo del form multipart (il frontend lo manda
    # li': prima veniva ignorato e si affettava sempre con fdm_generic).
    machine_id = machine_id_form or machine_id or "fdm_generic"
    # 202 con job DRAFT: lo slicing e' in background (_run_fdm_job) e porta
    # lo stato a READY o ERROR (job.error con il messaggio; mai HTTP 500).
    # ?supports=on|off|auto (+ ?support_type=normal|tree solo con on):
    # process_overrides sul job (forma esatta in _process_overrides).
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[machine_id]
    overrides = _process_overrides(supports, support_type)
    overrides = await asyncio.to_thread(
        _with_presets, machine, overrides, process_preset, filament_preset)
    support_filament = (support_filament or "").strip() or None
    if support_filament:
        await asyncio.to_thread(_check_support_filament, machine, supports, mix, file.filename, support_filament)

    job_id = uuid.uuid4().hex[:8]
    # Nome design univoco: il basename resta umano, il prefisso job_id
    # evita che upload col medesimo nome si sovrascrivano tra job.
    design_name = f"fdm_{job_id}_{Path(file.filename or 'design.stl').name}"
    dest = DESIGNS_DIR / design_name
    mix_spec = None
    if mix:
        # Colori misti: il modello diventa un 3MF col pezzo sullo slot misto
        try:
            mix_spec = mixcolor.validate(json.loads(mix))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if Path(dest).suffix.lower() not in (".stl", ".obj"):
            raise HTTPException(status_code=422, detail="i colori misti si fanno su un modello STL o OBJ")
        info = await asyncio.to_thread(_mixing_info, machine)
        if not (info["available"] and info.get("toolchanger")):
            raise HTTPException(status_code=422, detail=info["detail"] or _NO_MIX_AMS)
    # Upload streamato a blocchi (non blocca l'event loop; cap MAX_UPLOAD_MB).
    await asyncio.to_thread(_stream_upload, file.file, dest)
    if mix_spec is not None:
        try:
            data, pset = await asyncio.to_thread(
                mixcolor.build_3mf, dest.read_bytes(), Path(dest).stem, mix_spec)
        except ValueError as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        dest.unlink(missing_ok=True)
        design_name = Path(design_name).stem + "_misto.3mf"
        dest = DESIGNS_DIR / design_name
        dest.write_bytes(data)
        overrides = dict(overrides or {})
        overrides["process_set"] = {**(overrides.get("process_set") or {}), **pset}
        overrides["mix"] = mix_spec
    if support_filament:
        # supporto in un altro filamento (2026-12-10): il modello diventa un
        # 3MF con due filamenti, il secondo solo per l'interfaccia
        try:
            data = await asyncio.to_thread(_support_3mf, dest)
        except ValueError as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        dest.unlink(missing_ok=True)
        design_name = Path(design_name).stem + "_supporto.3mf"
        dest = DESIGNS_DIR / design_name
        dest.write_bytes(data)
        overrides = dict(overrides or {})
        overrides["support_filament"] = support_filament
        saved_cal = fdm_calib.get_saved(machine.id, _calib_filament(machine, filament_preset))
        overrides["process_set"] = {**(overrides.get("process_set") or {}),
                                    **fdm_calib.support_other_set(saved_cal)}

    job = Job(
        id=job_id,
        name=design_name,
        process=Process.FDM,
        design_file=str(dest),
        machine_id=machine_id,
        status=JobStatus.DRAFT,
        created=_now(),
        process_overrides=overrides,
    )
    _JOBS[job_id] = job
    _prune_jobs()
    # Task orfana accettata nello scaffold: allo shutdown il job resta DRAFT.
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))

    payload = _job_payload(job)
    payload.pop("error", None)  # draft: nessun campo error/preview nel body 202
    return payload


# ---------------------------------------------------------------------------
# QR 3D (fdm/qr3d): QR code dal testo -> STL generata in codice (piastra
# base + moduli estrusi), poi affettata col flusso FDM normale.
# POST /api/fdm/qr/preview: 200 con {stl_b64, width_mm, depth_mm, height_mm,
# filename} + campi colore/modo opzionali (mode rilievo|piano; color con
# base_color/feature_color #rrggbb e px_per_mm 2..16 -> color_3mf_b64 in
# rilievo, png_b64 in piano). ValueError (parametri o campi colore/modo)
# -> 422 col motivo (mai 500).
# POST /api/fdm/qr/job: 202 con job DRAFT + worker in background (stesso
# contratto di POST /api/fdm/jobs): l'STL e' salvata in DESIGNS_DIR con nome
# univoco (fdm_<job_id>_<name>.stl), lo slicing va in background e il job
# passa a READY o ERROR (job.error; mai HTTP 500). Errori: 404 macchina
# ignota o non FDM, 422 geometria non valida.
# ---------------------------------------------------------------------------


# --- Campi colore/modo condivisi dai 3 endpoint preview FDM (QR 3D,
# Biglietto, Portachiavi) ----------------------------------------------------
# Campi opzionali del body preview: assenti -> default che preservano il
# contratto precedente (mode "rilievo", color false). Sempre validati:
# 422 col motivo se mode non e' rilievo|piano, colori non #rrggbb
# (regex #?[0-9a-fA-F]{6}) o px_per_mm fuori da 2..16. Con color=true:
# mode rilievo -> chiavi "color_3mf_b64" (3MF con 2 oggetti
# base/features dalle due STL dello split, mesh via
# bumpmesh.load_mesh) + "base_stl_b64"/"features_stl_b64" (le stesse
# due STL in base64); mode piano -> chiave "png_b64" (PNG del raster
# del modulo, px_per_mm dal body). Le route /job non li espongono
# (body job invariato).


class PreviewColorIn(BaseModel):
    """Campi colore/modo opzionali condivisi dai 3 endpoint preview
    (default: rilievo, senza colori -> contratto precedente)."""
    mode: str = "rilievo"
    color: bool = False
    base_color: str = "#e0e0e0"
    feature_color: str = "#111111"
    px_per_mm: int = 4
    # Stampa con la faccia di scritte/QR SUL PIATTO (pezzo capovolto):
    # superficie da scansionare liscia come il piatto. Solo a 2 colori,
    # scritte/QR a filo (forzate). Vale per il 3MF (download e job).
    face_down: bool = False
    # Copie identiche dello stesso pezzo sul piatto (1..50).
    copies: int = 1


MAX_COPIES = 50


def _check_face_down(body) -> bool:
    """True se il body chiede la faccia sul piatto (ValueError col motivo
    se non e' a 2 colori in rilievo: a un colore la faccia sul piatto e'
    liscia e scritte/QR non si vedrebbero)."""
    if not getattr(body, "face_down", False):
        return False
    if not getattr(body, "color", False) or getattr(body, "mode", "rilievo") != "rilievo":
        raise ValueError("Con la faccia sul piatto scritte e QR si vedono solo "
                         "a 2 colori: scegli \"2 colori\" oppure stampa con la "
                         "faccia in alto.")
    return True


def _check_copies(body) -> int:
    c = getattr(body, "copies", 1)
    if isinstance(c, bool) or not isinstance(c, int) or not 1 <= c <= MAX_COPIES:
        raise ValueError(f"Copie: scegli un numero da 1 a {MAX_COPIES}.")
    return c


def _flip_face_down(objs: list) -> list:
    """Capovolge il pezzo (rotazione di 180 gradi attorno a X: y -> -y,
    z -> H - z): la faccia di sopra (scritte/QR) va sul piatto e, vista
    da sotto, resta DRITTA (rotazione, non specchio)."""
    h = max(v[2] for _n, _m, vs, _t in objs for v in vs)
    return [(nm, mi, [(x, -y, h - z) for x, y, z in vs], ts)
            for nm, mi, vs, ts in objs]


def _generator_3mf(body, objs: list, colors: dict, extra: Optional[list] = None) -> bytes:
    """3MF dei generatori con faccia sul piatto e copie dal body. extra:
    parti in piu' che non si capovolgono (es. il supporto del QR)."""
    if _check_face_down(body):
        objs = _flip_face_down(objs)
    objs = list(objs) + list(extra or [])
    return color_export.write_3mf(objs, colors, assembly_name="FabCompass",
                                  copies=_check_copies(body))


_HEX_COLOR_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")


def _hex_color_norm(s: str) -> str:
    """Colore hex normalizzato con prefisso '#' (formato richiesto da
    color_export.write_3mf)."""
    return s if s.startswith("#") else "#" + s


def _preview_hex_to_rgb(s: str) -> Tuple[int, int, int]:
    """'rrggbb' o '#rrggbb' -> (r, g, b) 0..255. ValueError col motivo se
    il formato non e' esadecimale a 6 cifre."""
    if not isinstance(s, str) or not _HEX_COLOR_RE.match(s):
        raise ValueError(f"colore non valido (aspettato #rrggbb): {s!r}")
    h = s.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _preview_color_kwargs(body: PreviewColorIn) -> Tuple[Tuple[int, int, int],
                                                        Tuple[int, int, int]]:
    """Valida mode/colori/px_per_mm del body preview (ValueError col motivo
    se non validi) e ritorna (base_rgb, feature_rgb) per i raster."""
    if body.mode not in ("rilievo", "piano"):
        raise ValueError("mode deve essere 'rilievo' o 'piano'")
    base_rgb = _preview_hex_to_rgb(body.base_color)
    feat_rgb = _preview_hex_to_rgb(body.feature_color)
    if isinstance(body.px_per_mm, bool) or not isinstance(body.px_per_mm, int):
        raise ValueError("px_per_mm deve essere int")
    if not 2 <= body.px_per_mm <= 16:
        raise ValueError("px_per_mm deve essere tra 2 e 16")
    _check_copies(body)
    _check_face_down(body)
    return base_rgb, feat_rgb


def _preview_color_payload(body: PreviewColorIn, p,
                           base_rgb: Tuple[int, int, int],
                           feat_rgb: Tuple[int, int, int], build_split,
                           raster) -> dict:
    """Chiavi colore aggiuntive della risposta preview (solo con
    color=true; i campi vanno validati prima da _preview_color_kwargs):
    - rilievo: "color_3mf_b64", 3MF con 2 oggetti (base mat 0 e features
      mat 1) dalle due STL di build_split, mesh lette con
      bumpmesh.load_mesh, + "base_stl_b64"/"features_stl_b64" (le stesse
      due STL in base64, riusate senza ricalcolo);
    - piano: "png_b64", PNG del raster del modulo (px_per_mm dal body).
    ValueError (es. 3MF non valido) -> 422 all'endpoint (mai 500)."""
    if not body.color:
        return {}
    if body.mode == "rilievo":
        base_stl, feat_stl = build_split(p)
        base_v, base_t = bumpmesh.load_mesh(base_stl.encode("utf-8"))
        feat_v, feat_t = bumpmesh.load_mesh(feat_stl.encode("utf-8"))
        # un oggetto con 2 parti: i rilievi restano SOPRA la base (con 2
        # oggetti separati lo slicer li appoggia sul piatto); faccia sul
        # piatto e copie come nel job
        data = _generator_3mf(
            body,
            [("base", 0, base_v, base_t), ("features", 1, feat_v, feat_t)],
            {0: _hex_color_norm(body.base_color),
             1: _hex_color_norm(body.feature_color)})
        return {
            "color_3mf_b64": base64.b64encode(data).decode("ascii"),
            "base_stl_b64": base64.b64encode(
                base_stl.encode("utf-8")).decode("ascii"),
            "features_stl_b64": base64.b64encode(
                feat_stl.encode("utf-8")).decode("ascii"),
        }
    pixels, w, h = raster(p, base_rgb, feat_rgb, px_per_mm=body.px_per_mm)
    return {"png_b64": base64.b64encode(
        color_export.write_png(pixels, w, h)).decode("ascii")}


def _fit_hint(exc: ValueError, p, build, kind: str) -> str:
    """Messaggio 422 per principianti: a "testo troppo lungo" aggiunge una
    correzione CONCRETA trovata provando (carattere piu' piccolo, QR piu'
    fitto o pezzo piu' grande); gli altri errori restano invariati."""
    msg = str(exc)

    def fits(ignore_hole: bool = True, **kw) -> bool:
        try:
            build(dataclasses.replace(p, **kw))
            return True
        except ValueError as e:
            # cercando la misura del testo, i problemi del foro sono un
            # discorso a parte (hanno il loro suggerimento)
            return ignore_hole and str(e).startswith("foro")

    if kind == "coaster" and msg.startswith("foro"):
        what = ("Il foro per l'anello e' troppo vicino al bordo"
                if "bordo" in msg else
                "Il foro per l'anello finisce sopra le scritte")
        r = (p.side if getattr(p, "shape", "") == "quadrato" else p.diameter) / 2.0
        for dy in range(1, int(r)):
            for y in (-float(dy), float(dy)):
                if fits(ignore_hole=False, hole_x_mm=0.0, hole_y_mm=y):
                    where = "in basso" if y < 0 else "in alto"
                    return (f"{what}. Scegli \"Posizione del foro: automatica\" "
                            f"oppure spostalo {where}: Foro X = 0, Foro Y = {y:g} mm. "
                            "Se non ti serve, metti il diametro del foro a 0.")
        return (f"{what}: riduci il diametro del foro o mettilo a 0 "
                "(nessun foro).")
    if not msg.startswith("testo troppo lungo") or "QR" in msg:
        return msg

    tips: List[str] = []
    f = round(p.font - 0.5, 1)
    while f >= 2.0:
        if fits(font=f):
            tips.append(f"carattere {f:g} mm (ora {p.font:g})")
            break
        f = round(f - 0.5, 1)
    if getattr(p, "qr", "") and p.qr_cell > 0.8:
        c = round(p.qr_cell - 0.1, 1)
        while c >= 0.8:
            if fits(qr_cell=c):
                tips.append(f"quadratini del QR da {c:g} mm (ora {p.qr_cell:g})")
                break
            c = round(c - 0.1, 1)
    size_field = {"card": "width", "coaster": ("side" if getattr(p, "shape", "") == "quadrato"
                                                else "diameter")}.get(kind)
    if size_field:
        cur = getattr(p, size_field)
        v = cur + 5
        while v <= cur + 120:
            if fits(**{size_field: v}):
                label = {"width": "larghezza", "side": "lato",
                         "diameter": "diametro"}[size_field]
                tips.append(f"{label} {v:g} mm (ora {cur:g})")
                break
            v += 5
    base = ("Il contenuto non ci sta: scritte, QR e icone insieme sono "
            "piu' grandi del pezzo.")
    if tips:
        return base + " Basta una di queste modifiche: " + "; ".join(tips) + \
            ". In alternativa accorcia il testo."
    return base + " Accorcia il testo o togli il QR."


# A 2 colori i rilievi sottili appoggiati sulla base si staccano: li si
# annega 0.6 mm (3 strati da 0.2) nella base (portachiavi e biglietto).
COASTER_ANCHOR_MM = 0.6


def _lettering_kwargs(body) -> dict:
    """Campi inlay/anchor dei generatori con scritte (portachiavi,
    biglietto): inlay = scritte "a filo" dentro la base (superficie
    liscia), solo a 2 colori (ValueError altrimenti); anchor assente ->
    0.6 mm a colori, 0 a un colore."""
    out: dict = {}
    color = bool(getattr(body, "color", False))
    if _check_face_down(body):
        # faccia sul piatto: le scritte devono essere a filo
        out["inlay"] = True
    elif getattr(body, "inlay", None):
        if not color or getattr(body, "mode", "rilievo") != "rilievo":
            raise ValueError("Le scritte a filo si vedono solo a 2 colori: "
                             "scegli \"2 colori\" oppure le scritte in rilievo.")
        out["inlay"] = True
    anchor = getattr(body, "anchor", None)
    if anchor is not None:
        out["anchor"] = anchor
    elif color:
        out["anchor"] = COASTER_ANCHOR_MM
    return out


def _generator_design(body: PreviewColorIn, p, stl: str, build_split,
                      design_name: str, extra: Optional[list] = None) -> Tuple[str, bytes]:
    """File da affettare per i job dei generatori (QR/Biglietto/
    Portachiavi), coerente con l'anteprima:
    - colore in rilievo: 3MF con UN oggetto e 2 parti (base = filamento 1,
      scritte/QR = filamento 2), lo stesso che si scarica;
    - modalita' piano: solo la base piatta;
    - altrimenti l'STL completa (un colore), come prima."""
    if body.mode not in ("rilievo", "piano"):
        raise ValueError("mode deve essere 'rilievo' o 'piano'")
    copies = _check_copies(body)
    to3mf = re.sub(r"\.stl$", ".3mf", design_name)
    if body.mode == "piano":
        base_stl, _f = build_split(p)
        if copies > 1 or extra:
            v, t = bumpmesh.load_mesh(base_stl.encode("utf-8"))
            return to3mf, _generator_3mf(
                body, [("pezzo", 0, v, t)],
                {0: _hex_color_norm(body.base_color)}, extra)
        return design_name, base_stl.encode("utf-8")
    if body.color:
        _preview_hex_to_rgb(body.base_color)
        _preview_hex_to_rgb(body.feature_color)
        base_stl, feat_stl = build_split(p)
        base_v, base_t = bumpmesh.load_mesh(base_stl.encode("utf-8"))
        objs = [("base", 0, base_v, base_t)]
        colors = {0: _hex_color_norm(body.base_color)}
        if feat_stl.count("facet normal"):
            feat_v, feat_t = bumpmesh.load_mesh(feat_stl.encode("utf-8"))
            objs.append(("features", 1, feat_v, feat_t))
            colors[1] = _hex_color_norm(body.feature_color)
        return to3mf, _generator_3mf(body, objs, colors, extra)
    _check_face_down(body)
    if copies > 1 or extra:
        v, t = bumpmesh.load_mesh(stl.encode("utf-8"))
        return to3mf, _generator_3mf(body, [("pezzo", 0, v, t)],
                                     {0: _hex_color_norm(body.base_color)}, extra)
    return design_name, stl.encode("utf-8")


class InkPreviewIn(BaseModel):
    image_b64: str
    size_mm: float = 15.0


@app.post("/api/fdm/image/ink")
def fdm_image_ink(body: InkPreviewIn) -> dict:
    """Anteprima di come un logo/immagine caricato diventa rilievo:
    PNG (nero = in rilievo) alla stessa risoluzione usata nel pezzo
    (quadratini da ~0,25 mm per size_mm). 422 se l'immagine non va."""
    try:
        if not 2 <= body.size_mm <= 300:
            raise ValueError("misura tra 2 e 300 mm")
        n = card3d.ink_cells(body.size_mm)
        raw = base64.b64decode(body.image_b64.split(",", 1)[-1].encode("ascii"))
        if len(raw) > 5 * 1024 * 1024:
            raise ValueError("immagine troppo grande (max 5 MB)")
        grid = card3d.image_ink_grid(raw, n)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    import numpy as _np
    from PIL import Image as _Image
    img = _Image.fromarray(_np.where(_np.array(grid), 20, 245).astype(_np.uint8), "L")
    buf = io.BytesIO()
    img.resize((n * max(1, 240 // n), n * max(1, 240 // n)), _Image.NEAREST).save(buf, "PNG")
    return {"png_b64": base64.b64encode(buf.getvalue()).decode("ascii"),
            "cells": n, "cell_mm": round(body.size_mm / n, 3)}


@app.get("/api/fdm/fonts")
def fdm_fonts() -> dict:
    """Font per le scritte di Biglietto e Portachiavi: id, nome e
    anteprima (PNG in base64, assente per il classico a puntini)."""
    out = []
    for f in fonts3d.faces():
        item = dict(f)
        if not fonts3d.is_classic(f["id"]):
            item["sample_png_b64"] = base64.b64encode(
                fonts3d.sample_png(f["id"])).decode("ascii")
        out.append(item)
    return {"fonts": out}


class QrParamsIn(BaseModel):
    """Contratto QrParams: campi opzionali assenti/None -> default del
    dataclass qr3d (height 12.0, cell 2.0, quiet 4, base 2.0)."""
    text: str
    height: Optional[float] = None
    cell: Optional[float] = None
    quiet: Optional[int] = None
    base: Optional[float] = None
    inlay: Optional[bool] = None
    # supporto facoltativo dove infilare la targhetta in piedi (qr3d.build_stand_stl)
    stand: bool = False


class QrPreviewParamsIn(QrParamsIn, PreviewColorIn):
    """Body di POST /api/fdm/qr/preview: contratto QrParams + campi
    colore/modo opzionali (assenti -> contratto precedente invariato)."""


class QrJobParamsIn(QrParamsIn, PreviewColorIn):
    machine_id: str
    # profilo filamento OrcaSlicer (PLA, PETG...) scelto prima di preparare
    filament_preset: Optional[str] = None


def _qr_params(body: QrParamsIn) -> qr3d.QrParams:
    """QrParams dal body: i campi assenti (None) lasciano i default del
    dataclass."""
    kwargs: dict = {"text": body.text}
    if body.height is not None:
        kwargs["height"] = body.height
    if body.cell is not None:
        kwargs["cell"] = body.cell
    if body.quiet is not None:
        kwargs["quiet"] = body.quiet
    if body.base is not None:
        kwargs["base"] = body.base
    if _check_face_down(body):
        kwargs["inlay"] = True
    elif body.inlay:
        if not getattr(body, "color", False) or getattr(body, "mode", "rilievo") != "rilievo":
            raise ValueError("I quadratini a filo si vedono solo a 2 colori: "
                             "scegli \"2 colori\".")
        kwargs["inlay"] = True
    return qr3d.QrParams(**kwargs)


def _qr_filename(text: str) -> str:
    """Filename leggibile (basename del design): qr3d_<primi 8 char safe>.
    stl (solo A-Za-z0-9_-; fallback "qr" se il testo non ne contiene)."""
    safe = re.sub(r"[^A-Za-z0-9_\-]", "", text)
    return f"qr3d_{safe[:8] or 'qr'}.stl"


def _qr_span_mm(p: qr3d.QrParams) -> float:
    """Impronta della piastra in mm: (n + 2*quiet) * cell, dove n e' il
    lato della matrice QR scelta da segno (stessa versione usata da
    build_qr_stl). ValueError se il testo non e' encodabile (es. troppo
    lungo)."""
    n = len(qr3d.make_qr(p.text).matrix)
    return (n + 2 * p.quiet) * p.cell


@app.post("/api/fdm/qr/preview")
def fdm_qr_preview(body: QrPreviewParamsIn) -> dict:
    """Anteprima del pezzo QR 3D: STL ASCII in base64 + dimensioni
    complessive in mm + filename. Campi colore/modo opzionali (default ->
    contratto precedente): mode "piano" -> solo la piastra base (STL base
    dello split, height_mm = base); color=true -> chiavi aggiuntive
    color_3mf_b64 + base_stl_b64 + features_stl_b64 (mode rilievo)
    o png_b64 (mode piano). ValueError di
    QrParams o dei campi colore/modo (testo vuoto, troppo lungo, misure
    non valide, mode/colori/px_per_mm invalidi) -> 422 col motivo (mai
    500)."""
    try:
        p = _qr_params(body)
        base_rgb, feat_rgb = _preview_color_kwargs(body)
        if body.mode == "piano":
            stl, _feats = qr3d.build_qr_split(p)
            height_mm = p.base
        else:
            stl = qr3d.build_qr_stl(p)
            height_mm = p.base if p.inlay else p.height
        span_mm = _qr_span_mm(p)
        extra = _preview_color_payload(body, p, base_rgb, feat_rgb,
                                       qr3d.build_qr_split, qr3d.raster_qr)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    resp = {
        "stl_b64": base64.b64encode(stl.encode("utf-8")).decode("ascii"),
        "width_mm": round(span_mm, 3),
        "depth_mm": round(span_mm, 3),
        "height_mm": round(height_mm, 3),
        "filename": _qr_filename(p.text),
    }
    resp.update(extra)
    if body.stand:
        try:
            stand = qr3d.build_stand_stl(p, face_down=body.face_down)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        resp["stand_stl_b64"] = base64.b64encode(stand.encode("utf-8")).decode("ascii")
    return resp

@app.post("/api/fdm/qr/job", status_code=202)
async def create_fdm_qr_job(body: QrJobParamsIn) -> dict:
    """Job FDM reale dall'STL QR generata (stesso flusso di
    create_fdm_job): l'STL e' salvata in DESIGNS_DIR con nome univoco
    (fdm_<job_id>_<name>.stl, stesso pattern degli upload), il job nasce
    DRAFT e il worker in background (_run_fdm_job) lo affetta: lo stato
    passa a READY (gcode_path + preview) o ERROR (job.error col messaggio;
    mai HTTP 500). Risponde 202 col payload del job, stesso contratto di
    POST /api/fdm/jobs (dettaglio su GET /api/fdm/jobs/{id}). Errori: 404
    macchina ignota o non FDM, 422 geometria non valida."""
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[body.machine_id]
    if machine.process != Process.FDM:
        raise HTTPException(
            status_code=404,
            detail=f"{machine.name} non e' una stampante FDM",
        )
    try:
        p = _qr_params(body)
        stl = qr3d.build_qr_stl(p)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    overrides = await asyncio.to_thread(
        _with_presets, machine, None, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    # Nome design univoco: il basename resta umano, il prefisso job_id
    # evita sovrascritture tra job (stesso pattern degli upload).
    design_name = f"fdm_{job_id}_{_qr_filename(p.text)}"
    try:
        extra = None
        if body.stand:
            sv, st = bumpmesh.load_mesh(qr3d.build_stand_stl(p, face_down=body.face_down).encode("utf-8"))
            extra = [("supporto", 0, sv, st)]
        design_name, data = _generator_design(body, p, stl, qr3d.build_qr_split,
                                              design_name, extra)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, data)

    job = Job(
        id=job_id,
        name=design_name,
        process=Process.FDM,
        design_file=str(dest),
        machine_id=body.machine_id,
        status=JobStatus.DRAFT,
        created=_now(),
    )
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    # Task orfana accettata nello scaffold: allo shutdown il job resta DRAFT.
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))

    payload = _job_payload(job)
    payload.pop("error", None)  # draft: nessun campo error/preview nel body 202
    return payload


# ---------------------------------------------------------------------------
# Business card 3D (fdm/card3d): piastra base + testo a matrice 5x7 + QR ->
# STL generata in codice, poi affettata col flusso FDM normale.
# POST /api/fdm/card/preview: 200 con {stl_b64, width_mm, depth_mm,
# height_mm, filename} + campi colore/modo opzionali (mode rilievo|piano;
# color con base_color/feature_color #rrggbb e px_per_mm 2..16 ->
# color_3mf_b64 in rilievo, png_b64 in piano) + nuovi campi opzionali
# lines (max 4 righe {text, size_mm, icon?, align?}, size 1.5..10, text
# vuoto saltato; icon = uno dei 7 nomi di card_icons o 'nessuna'/assente
# = nessuna icona; align = sinistra|centro|destra, assente = centro)
# e icon_b64 (base64 di PNG 8-bit, byte decodificati <= 512 KB, griglia
# bool 28x28 via card3d.decode_icon_b64). ValueError (parametri, righe o
# icon/align di riga non validi, icona o campi colore/modo) -> 422 col
# motivo (mai 500).
# POST /api/fdm/card/job: 202 con job DRAFT + worker in background (stesso
# contratto di POST /api/fdm/jobs): l'STL e' salvata in DESIGNS_DIR con nome
# univoco (fdm_<job_id>_card3d_<primi 8 char safe>.stl), lo slicing va in
# background e il job passa a READY o ERROR (job.error; mai HTTP 500).
# Errori: 404 macchina ignota o non FDM, 422 geometria non valida.
# ---------------------------------------------------------------------------


class CardLineIn(BaseModel):
    """Una riga aggiuntiva del body (lines): text (puo' essere vuoto: la
    riga viene saltata nel layout), size_mm (1.5..10; fuori range ->
    422 via card3d), icon (uno dei 7 nomi di card_icons, o
    'nessuna'/assente = nessuna icona) e align (sinistra/centro/destra;
    assente = centro, comportamento precedente). icon/align non validi ->
    422 col motivo (via _card_params; mai 500)."""
    text: str
    size_mm: float
    icon: Optional[str] = None
    align: Optional[str] = None


class CardParamsIn(BaseModel):
    """Contratto CardParams: campi opzionali assenti/None -> default del
    dataclass card3d (width 85.6, height 54.0, base 2.0, emboss 1.0,
    font 6.0, qr_cell 1.5). lines (max 4 righe {text, size_mm} con
    size 1.5..10 e icon/align opzionali per riga, vedi CardLineIn) e
    icon_b64 (base64 di PNG 8-bit, byte decodificati <= 512 KB) assenti
    -> nessuna riga aggiuntiva e nessuna icona (comportamento originale
    invariato); char_spacing (spaziatura orizzontale tra caratteri,
    0..5 mm, default 0.0 = glifi a contatto) assente -> default 0.0."""
    name: Optional[str] = None
    role: Optional[str] = None
    qr: Optional[str] = None
    width: Optional[float] = None
    height: Optional[float] = None
    base: Optional[float] = None
    emboss: Optional[float] = None
    font: Optional[float] = None
    qr_cell: Optional[float] = None
    lines: Optional[List[CardLineIn]] = None
    icon_b64: Optional[str] = None
    char_spacing: Optional[float] = None
    font_face: Optional[str] = None
    # true = scritte "a filo" dentro la base (superficie liscia): solo a
    # 2 colori; anchor = mm di rilievo annegati nella base (assente: 0.6 a
    # colori)
    inlay: Optional[bool] = None
    anchor: Optional[float] = None
    # true = se il contenuto non ci sta, riduce da solo carattere e
    # quadratini del QR (risposta: fit_note con cosa e' cambiato)
    auto_fit: Optional[bool] = None


class CardPreviewParamsIn(CardParamsIn, PreviewColorIn):
    """Body di POST /api/fdm/card/preview: contratto CardParams + campi
    colore/modo opzionali (assenti -> contratto precedente invariato)."""


class CardJobParamsIn(CardParamsIn, PreviewColorIn):
    machine_id: str
    # profilo filamento OrcaSlicer (PLA, PETG...) scelto prima di preparare
    filament_preset: Optional[str] = None


def _card_icon_grid(icon_b64: Optional[str]) -> Optional[List[List[bool]]]:
    """Griglia bool 28x28 per l'icona laterale dal body (base64 di PNG
    8-bit): None -> nessuna icona. ValueError col motivo (messaggi
    italiani di card3d.decode_icon_b64) se la base64 non e' valida, i
    byte decodificati superano 512 KB o il PNG non e' supportato."""
    if icon_b64 is None:
        return None
    try:
        raw = base64.b64decode(icon_b64.encode("ascii"), validate=True)
    except Exception as e:
        raise ValueError("icona: base64 non valido") from e
    if len(raw) > 5 * 1024 * 1024:
        raise ValueError("icona: immagine troppo grande (max 5 MB)")
    if raw[:4] == bytes([0x89, 0x50, 0x4E, 0x47]) or raw[:3] == b"\xff\xd8\xff":
        grid, _n = card3d.decode_icon_b64(icon_b64, card3d.ink_cells(14.0))
        return grid
    try:
        text = raw.decode("utf-8")
    except Exception as e:
        raise ValueError("l\'icona deve essere un PNG, un JPEG o un SVG valido") from e
    if "<svg" in text.lower():
        return card_icons.svg_icon_grid(text)
    raise ValueError("l\'icona deve essere un PNG o un SVG valido")


# Align validi di una riga aggiuntiva (stessi di card3d): assente =
# centro (comportamento precedente).
_CARD_ALIGNS = ("sinistra", "centro", "destra")


def _card_line_tuple(ln: CardLineIn) -> Tuple[str, float, ...]:
    """Una riga del body: valida icon/align e ritorna la tupla
    (text, size_mm[, icon, align]) per card3d: icon None/'nessuna' =
    nessuna icona, align None = centro; senza icon/align la riga resta
    2-elementi (contratto precedente). ValueError col motivo (italiano
    ASCII) se icon non e' uno dei 7 nomi di card_icons o align non e' in
    sinistra/centro/destra."""
    icon = None if ln.icon in (None, "nessuna") else ln.icon
    if icon is not None and icon not in card_icons.ICON_NAMES:
        raise ValueError(
            f"icona di riga non valida: {icon!r} "
            f"(validi: {', '.join(card_icons.ICON_NAMES)} o 'nessuna')")
    align = "centro" if ln.align is None else ln.align
    if align not in _CARD_ALIGNS:
        raise ValueError(
            f"align di riga non valido: {align!r} "
            f"(validi: {', '.join(_CARD_ALIGNS)})")
    if icon is None and align == "centro":
        return (ln.text, ln.size_mm)
    if icon is None:
        return (ln.text, ln.size_mm, None, align)
    if align == "centro":
        return (ln.text, ln.size_mm, icon)
    return (ln.text, ln.size_mm, icon, align)


def _card_params(body: CardParamsIn) -> card3d.CardParams:
    """CardParams dal body: i campi assenti (None) lasciano i default del
    dataclass; lines (tupla (text, size_mm[, icon, align]) per riga,
    icon/align validati da _card_line_tuple) e icon_b64 (griglia 28x28
    via _card_icon_grid) passati solo se presenti; char_spacing passato
    solo se presente. ValueError (righe fuori range, max 4 righe,
    icon/align di riga non validi, icona non valida, char_spacing fuori
    range 0..5) -> 422 all'endpoint."""
    kwargs: dict = {}
    if body.name is not None:
        kwargs["name"] = body.name
    if body.role is not None:
        kwargs["role"] = body.role
    if body.qr is not None:
        kwargs["qr"] = body.qr
    if body.width is not None:
        kwargs["width"] = body.width
    if body.height is not None:
        kwargs["height"] = body.height
    if body.base is not None:
        kwargs["base"] = body.base
    if body.emboss is not None:
        kwargs["emboss"] = body.emboss
    if body.font is not None:
        kwargs["font"] = body.font
    if getattr(body, "font_face", None) is not None:
        kwargs["font_face"] = body.font_face
    if body.qr_cell is not None:
        kwargs["qr_cell"] = body.qr_cell
    if body.lines is not None:
        kwargs["lines"] = [_card_line_tuple(ln) for ln in body.lines]
    icon = _card_icon_grid(body.icon_b64)
    if icon is not None:
        kwargs["icon"] = icon
    if body.char_spacing is not None:
        kwargs["char_spacing"] = body.char_spacing
    kwargs.update(_lettering_kwargs(body))
    p = card3d.CardParams(**kwargs)
    if body.auto_fit:
        p, _note = _auto_fit_card(p)
    return p


def _auto_fit_card(p: card3d.CardParams) -> Tuple[card3d.CardParams, str]:
    """Contenuto che non ci sta ("troppo lungo"): prova carattere piu'
    piccolo (fino a 2.5 mm) e poi quadratini del QR piu' piccoli (fino a
    1.0 mm). Ritorna (parametri, nota per l'utente; "" se non serviva o
    se niente basta: allora resta l'errore con i suggerimenti)."""
    def ok(q) -> bool:
        try:
            card3d.build_card_stl(q)
            return True
        except ValueError as e:
            if "troppo lungo" not in str(e):
                return True   # altri errori: non e' un problema di spazio
            return False
    if ok(p):
        return p, ""
    cells = [p.qr_cell] + ([c for c in (1.2, 1.0) if c < p.qr_cell] if p.qr else [])
    for cell in cells:
        f = p.font
        while f >= 2.5 - 1e-9:
            q = dataclasses.replace(p, font=round(f, 1), qr_cell=cell)
            if ok(q):
                parts = []
                if q.font != p.font:
                    parts.append(f"carattere {q.font:g} mm (era {p.font:g})")
                if q.qr_cell != p.qr_cell:
                    parts.append(f"quadratini del QR {q.qr_cell:g} mm (era {p.qr_cell:g})")
                return q, ("Per far stare tutto ho ridotto: " + ", ".join(parts) + ".")
            f -= 0.5
    return p, ""


def _auto_fit_info(body, p) -> Optional[dict]:
    """Adattamento automatico applicato (None se non e' servito):
    {font, font_was, qr_cell, qr_cell_was} in mm."""
    if not getattr(body, "auto_fit", None):
        return None
    was_font = body.font if body.font is not None else card3d.CardParams.font
    was_cell = (body.qr_cell if body.qr_cell is not None
                else card3d.CardParams.qr_cell)
    if p.font == was_font and p.qr_cell == was_cell:
        return None
    return {"font": p.font, "font_was": was_font,
            "qr_cell": p.qr_cell, "qr_cell_was": was_cell}


def _card_filename(name: str) -> str:
    """Filename leggibile (basename del design): card3d_<primi 8 char
    safe>.stl (solo A-Za-z0-9_-; fallback "card" se il nome non ne
    contiene)."""
    safe = re.sub(r"[^A-Za-z0-9_\-]", "", name)
    return f"card3d_{safe[:8] or 'card'}.stl"


def _card_height_mm(p: card3d.CardParams) -> float:
    """Altezza complessiva del pezzo in mm: base + emboss se e' presente
    testo (name/role), QR, righe aggiuntive non vuote o icona, base sola
    altrimenti (solo la piastra)."""
    has_lines = any(ln[0] for ln in (p.lines or []))
    if p.inlay:
        return p.base
    if p.name or p.role or p.qr or p.icon is not None or has_lines:
        return p.base + p.emboss
    return p.base


@app.post("/api/fdm/card/preview")
def fdm_card_preview(body: CardPreviewParamsIn) -> dict:
    """Anteprima della business card 3D: STL ASCII in base64 + dimensioni
    complessive in mm + filename. Campi colore/modo opzionali (default ->
    contratto precedente): mode "piano" -> solo la piastra base (STL base
    dello split, height_mm = base); color=true -> chiavi aggiuntive
    color_3mf_b64 + base_stl_b64 + features_stl_b64 (mode rilievo)
    o png_b64 (mode piano). ValueError di
    build_card_stl, delle righe aggiuntive (max 4, size_mm 1.5..10,
    icon/align di riga non validi) e dell'icona (base64 non valida, > 512 KB, PNG non supportato) o dei
    campi colore/modo (carattere non supportato, misure non valide, testo
    troppo lungo per l'area/QR, mode/colori/px_per_mm invalidi) -> 422
    col motivo (mai 500)."""
    p = None
    try:
        p = _card_params(body)
        base_rgb, feat_rgb = _preview_color_kwargs(body)
        if body.mode == "piano":
            stl, _feats = card3d.build_card_split(p)
            height_mm = p.base
        else:
            stl = card3d.build_card_stl(p)
            height_mm = _card_height_mm(p)
        extra = _preview_color_payload(body, p, base_rgb, feat_rgb,
                                       card3d.build_card_split,
                                       card3d.raster_card)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=_fit_hint(
            exc, p, card3d.build_card_stl, "card") if p else str(exc)) from exc
    resp = {
        "stl_b64": base64.b64encode(stl.encode("utf-8")).decode("ascii"),
        "width_mm": round(p.width, 3),
        "depth_mm": round(p.height, 3),
        "height_mm": round(height_mm, 3),
        "filename": _card_filename(p.name),
    }
    if body.auto_fit:
        resp["auto_fit"] = _auto_fit_info(body, p)
    resp.update(extra)
    return resp

@app.post("/api/fdm/card/job", status_code=202)
async def create_fdm_card_job(body: CardJobParamsIn) -> dict:
    """Job FDM reale dall'STL business card generata (stesso flusso di
    create_fdm_qr_job): l'STL e' salvata in DESIGNS_DIR con nome univoco
    (fdm_<job_id>_card3d_<primi 8 char safe>.stl, stesso pattern degli
    upload), il job nasce DRAFT e il worker in background (_run_fdm_job)
    lo affetta: lo stato passa a READY (gcode_path + preview) o ERROR
    (job.error col messaggio; mai HTTP 500). Risponde 202 col payload del
    job, stesso contratto di POST /api/fdm/jobs (dettaglio su
    GET /api/fdm/jobs/{id}). Errori: 404 macchina ignota o non FDM, 422
    geometria non valida."""
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[body.machine_id]
    if machine.process != Process.FDM:
        raise HTTPException(
            status_code=404,
            detail=f"{machine.name} non e' una stampante FDM",
        )
    p = None
    try:
        p = _card_params(body)
        stl = card3d.build_card_stl(p)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=_fit_hint(
            exc, p, card3d.build_card_stl, "card") if p else str(exc)) from exc

    overrides = await asyncio.to_thread(
        _with_presets, machine, None, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    # Nome design univoco: il basename resta umano, il prefisso job_id
    # evita sovrascritture tra job (stesso pattern degli upload).
    design_name = f"fdm_{job_id}_{_card_filename(p.name)}"
    try:
        design_name, data = _generator_design(body, p, stl, card3d.build_card_split,
                                              design_name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, data)

    job = Job(
        id=job_id,
        name=design_name,
        process=Process.FDM,
        design_file=str(dest),
        machine_id=body.machine_id,
        status=JobStatus.DRAFT,
        created=_now(),
    )
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    # Task orfana accettata nello scaffold: allo shutdown il job resta DRAFT.
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))

    payload = _job_payload(job)
    payload.pop("error", None)  # draft: nessun campo error/preview nel body 202
    return payload


# ---------------------------------------------------------------------------
# Coaster 3D (fdm/coaster3d): disco base (opz. foro centrale) + testo a
# matrice 5x7 + QR -> STL generata in codice, poi affettata col flusso FDM
# normale.
# POST /api/fdm/coaster/preview: 200 con {stl_b64, width_mm, depth_mm,
# height_mm, filename} + campi colore/modo opzionali (mode rilievo|piano;
# color con base_color/feature_color #rrggbb e px_per_mm 2..16 ->
# color_3mf_b64 in rilievo, png_b64 in piano). ValueError (parametri o
# campi colore/modo) -> 422 col motivo (mai 500).
# POST /api/fdm/coaster/job: 202 con job DRAFT + worker in background
# (stesso contratto di POST /api/fdm/jobs): l'STL e' salvata in DESIGNS_DIR
# con nome univoco (fdm_<job_id>_coaster3d_<primi 8 char safe>.stl), lo
# slicing va in background e il job passa a READY o ERROR (job.error; mai
# HTTP 500). Errori: 404 macchina ignota o non FDM, 422 geometria non valida.
# ---------------------------------------------------------------------------


class CoasterParamsIn(BaseModel):
    """Contratto CoasterParams: campi opzionali assenti/None -> default del
    dataclass coaster3d (text "", qr "", diameter 50.0, thickness 3.0,
    hole 6.0, emboss 1.0, font 5.0, qr_cell 1.5, hole_x_mm/hole_y_mm
    0.0 = foro centrato, shape "tondo", side 50.0, text_pos "lato",
    logo_b64 None, logo_size 15.0, icona None)."""
    text: Optional[str] = None
    qr: Optional[str] = None
    diameter: Optional[float] = None
    thickness: Optional[float] = None
    hole: Optional[float] = None
    emboss: Optional[float] = None
    font: Optional[float] = None
    qr_cell: Optional[float] = None
    hole_x_mm: Optional[float] = None
    hole_y_mm: Optional[float] = None
    shape: Optional[str] = None        # "tondo" (default) o "quadrato"
    side: Optional[float] = None       # lato in mm del quadrato (default 50.0)
    text_pos: Optional[str] = None     # "lato" (default), "sopra" o "sotto"
    logo_b64: Optional[str] = None     # logo PNG/JPEG in base64 (assente = no logo)
    font_face: Optional[str] = None    # font della scritta (fonts3d.FACES)
    logo_size: Optional[float] = None  # lato in mm della zona logo (default 15.0)
    icona: Optional[str] = None        # nome icona dot-matrix (assente = no icona)
    # true = foro dell'anello posizionato in automatico vicino al bordo
    # (ignora hole_x_mm/hole_y_mm); assente/false = posizione manuale
    hole_auto: Optional[bool] = None
    # true = scritta, QR e logo ingranditi (o rimpiccioliti) insieme fino a
    # riempire il pezzo: font/qr_cell/logo_size diventano il punto di
    # partenza delle proporzioni (vedi _fill_coaster)
    fill: Optional[bool] = None
    # scritte a filo / ancoraggio: vedi LetteringIn
    inlay: Optional[bool] = None
    anchor: Optional[float] = None


class CoasterPreviewParamsIn(CoasterParamsIn, PreviewColorIn):
    """Body di POST /api/fdm/coaster/preview: contratto CoasterParams +
    campi colore/modo opzionali (assenti -> contratto precedente
    invariato)."""


class CoasterJobParamsIn(CoasterParamsIn, PreviewColorIn):
    machine_id: str
    # profilo filamento OrcaSlicer (PLA, PETG...) scelto prima di preparare
    filament_preset: Optional[str] = None


def _coaster_params(body: CoasterParamsIn) -> coaster3d.CoasterParams:
    """CoasterParams dal body: i campi assenti (None) lasciano i default del
    dataclass."""
    kwargs: dict = {}
    if body.text is not None:
        kwargs["text"] = body.text
    if body.qr is not None:
        kwargs["qr"] = body.qr
    if body.diameter is not None:
        kwargs["diameter"] = body.diameter
    if body.thickness is not None:
        kwargs["thickness"] = body.thickness
    if body.hole is not None:
        kwargs["hole"] = body.hole
    if body.emboss is not None:
        kwargs["emboss"] = body.emboss
    if body.font is not None:
        kwargs["font"] = body.font
    if getattr(body, "font_face", None) is not None:
        kwargs["font_face"] = body.font_face
    if body.qr_cell is not None:
        kwargs["qr_cell"] = body.qr_cell
    if body.hole_x_mm is not None:
        kwargs["hole_x_mm"] = body.hole_x_mm
    if body.hole_y_mm is not None:
        kwargs["hole_y_mm"] = body.hole_y_mm
    if body.shape is not None:
        kwargs["shape"] = body.shape
    if body.side is not None:
        kwargs["side"] = body.side
    if body.text_pos is not None:
        kwargs["text_pos"] = body.text_pos
    if body.logo_b64 is not None:
        kwargs["logo_b64"] = body.logo_b64
    if body.logo_size is not None:
        kwargs["logo_size"] = body.logo_size
    if body.icona is not None:
        kwargs["icona"] = body.icona
    kwargs.update(_lettering_kwargs(body))
    p = coaster3d.CoasterParams(**kwargs)
    if getattr(body, "fill", None):
        return _fill_coaster(p, bool(body.hole_auto))
    if body.hole_auto:
        p = _auto_hole(p)
    return p


# Limiti del riempimento automatico del portachiavi.
FILL_MAX = {"font": 25.0, "qr_cell": 4.0, "logo_size": 90.0}
# Sotto queste misure, con l'ugello da 0,4 mm, i quadratini del QR e i
# tratti delle lettere vengono stampati con 1-2 linee sole: sottili, con
# buchi o fusi (foto utente 2026-11-15). Ugello 0,2: nessun problema.
SMALL_QR_CELL = 1.6
SMALL_FONT = 5.0


def _fill_coaster(p: coaster3d.CoasterParams, hole_auto: bool) -> coaster3d.CoasterParams:
    """Scritta, QR e logo scalati INSIEME (stesse proporzioni) fino alla
    misura piu' grande che sta nel pezzo, foro compreso. Se il contenuto
    non ci sta nemmeno cosi' com'e', lo rimpicciolisce. Se nessuna scala
    va bene restituisce p (l'errore spiega cosa fare)."""
    fields = [f for f, on in (("font", bool(p.text.strip())), ("qr_cell", bool(p.qr)),
                              ("logo_size", p.logo_b64 is not None)) if on]
    if not fields:
        return _auto_hole(p) if hole_auto else p

    def fits(q: coaster3d.CoasterParams) -> bool:
        try:
            coaster3d._layout(q)
            return True
        except ValueError:
            return False

    # 1) la misura piu' grande che sta nel pezzo, foro escluso
    #    (veloce: niente ricerca del foro a ogni prova)
    no_hole = dataclasses.replace(p, hole=0.0, hole_x_mm=0.0, hole_y_mm=0.0)
    lo, hi = 0.1, max(FILL_MAX[f] / getattr(p, f) for f in fields)
    if not fits(dataclasses.replace(no_hole, **_kw(p, fields, lo))):
        return _auto_hole(p) if hole_auto else p
    for _ in range(16):
        mid = (lo + hi) / 2
        if fits(dataclasses.replace(no_hole, **_kw(p, fields, mid))):
            lo = mid
        else:
            hi = mid
    # 2) poi si fa posto al foro, rimpicciolendo un poco alla volta
    k = lo
    for _ in range(40):
        q = dataclasses.replace(p, **_kw(p, fields, k))
        if p.hole <= 0:
            return q
        if hole_auto:
            q = _auto_hole(q)
        if fits(q):
            return q
        k *= 0.96
    return _auto_hole(p) if hole_auto else p


def _kw(p: coaster3d.CoasterParams, fields: List[str], k: float) -> dict:
    return {f: min(FILL_MAX[f], math.floor(getattr(p, f) * k * 10) / 10) for f in fields}


def _coaster_sizes(p: coaster3d.CoasterParams) -> dict:
    """Misure usate (dopo l'eventuale riempimento) + avviso ugello 0,4."""
    out: dict = {}
    if p.text.strip():
        out["font"] = p.font
    if p.qr:
        out["qr_cell"] = p.qr_cell
    if p.logo_b64 is not None:
        out["logo_size"] = p.logo_size
    warn = []
    it = lambda v: f"{round(v, 1):g}".replace(".", ",")
    if p.qr and p.qr_cell < SMALL_QR_CELL:
        warn.append(f"i quadratini del QR sono da {it(p.qr_cell)} mm")
    if p.text.strip() and p.font < SMALL_FONT:
        warn.append(f"le lettere sono alte {it(p.font * 7 / 5)} mm")
    if warn:
        out["small_details"] = (
            "Dettagli piccoli: " + " e ".join(warn) + ". Con l'ugello da 0,4 mm "
            "possono uscire sottili o con dei buchi (con lo 0,2 mm nessun problema). "
            "Scegli una misura più grande del pezzo, accorcia il testo o il link del QR.")
    return out


def _auto_hole(p: coaster3d.CoasterParams) -> coaster3d.CoasterParams:
    """Foro dell'anello in posizione automatica (per principianti): vicino
    al bordo dove non tocca scritte/QR/logo, provando alto, basso, destra,
    sinistra e poi sempre piu' verso il centro. Senza foro o se nessuna
    posizione va bene restituisce p invariato (l'errore spiega cosa fare)."""
    if p.hole <= 0:
        return p
    r_out = (p.side if p.shape == "quadrato" else p.diameter) / 2.0
    edge = r_out - 1.5 - p.hole / 2.0 - 0.5   # parete minima + margine
    if edge <= 0:
        return p
    step = 0.5
    d = edge
    while d > 0:
        for x, y in ((0.0, d), (0.0, -d), (d, 0.0), (-d, 0.0)):
            q = dataclasses.replace(p, hole_x_mm=round(x, 2), hole_y_mm=round(y, 2))
            try:
                coaster3d._layout(q)
                return q
            except ValueError:
                continue
        d -= step
    return p


def _coaster_filename(text: str) -> str:
    """Filename leggibile (basename del design): coaster3d_<primi 8 char
    safe>.stl (solo A-Za-z0-9_-; fallback "coaster" se il testo non ne
    contiene)."""
    safe = re.sub(r"[^A-Za-z0-9_\-]", "", text)
    return f"coaster3d_{safe[:8] or 'coaster'}.stl"


def _coaster_height_mm(p: coaster3d.CoasterParams) -> float:
    """Altezza complessiva del pezzo in mm: thickness + emboss se e'
    presente testo o QR, thickness sola altrimenti (solo il disco)."""
    if p.inlay:
        return p.thickness
    if p.text or p.qr or p.logo_b64:
        return p.thickness + p.emboss
    return p.thickness


@app.post("/api/fdm/coaster/preview")
def fdm_coaster_preview(body: CoasterPreviewParamsIn) -> dict:
    """Anteprima del coaster 3D: STL ASCII in base64 + dimensioni
    complessive in mm + filename. Campi colore/modo opzionali (default ->
    contratto precedente): mode "piano" -> solo il disco base (STL base
    dello split, height_mm = thickness); color=true -> chiavi aggiuntive
    color_3mf_b64 + base_stl_b64 + features_stl_b64 (mode rilievo)
    o png_b64 (mode piano). ValueError di
    build_coaster_stl o dei campi colore/modo (carattere non supportato,
    misure non valide, hole troppo grande, testo/QR troppo grandi per
    l'area libera, foro sovrapposto al contenuto o troppo vicino al
    bordo, mode/colori/px_per_mm invalidi) -> 422 col motivo
    (mai 500)."""
    p = None
    try:
        p = _coaster_params(body)
        base_rgb, feat_rgb = _preview_color_kwargs(body)
        if body.mode == "piano":
            stl, _feats = coaster3d.build_coaster_split(p)
            height_mm = p.thickness
        else:
            stl = coaster3d.build_coaster_stl(p)
            height_mm = _coaster_height_mm(p)
        extra = _preview_color_payload(body, p, base_rgb, feat_rgb,
                                       coaster3d.build_coaster_split,
                                       coaster3d.raster_coaster)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=_fit_hint(
            exc, p, coaster3d.build_coaster_stl, "coaster") if p else str(exc)) from exc
    resp = {
        "stl_b64": base64.b64encode(stl.encode("utf-8")).decode("ascii"),
        "width_mm": round(p.diameter, 3),
        "depth_mm": round(p.diameter, 3),
        "height_mm": round(height_mm, 3),
        "filename": _coaster_filename(p.text),
    }
    if body.fill is not None:
        resp["sizes"] = _coaster_sizes(p)
    resp.update(extra)
    return resp

@app.post("/api/fdm/coaster/job", status_code=202)
async def create_fdm_coaster_job(body: CoasterJobParamsIn) -> dict:
    """Job FDM reale dall'STL coaster generata (stesso flusso di
    create_fdm_card_job): l'STL e' salvata in DESIGNS_DIR con nome univoco
    (fdm_<job_id>_coaster3d_<primi 8 char safe>.stl, stesso pattern degli
    upload), il job nasce DRAFT e il worker in background (_run_fdm_job)
    lo affetta: lo stato passa a READY (gcode_path + preview) o ERROR
    (job.error col messaggio; mai HTTP 500). Risponde 202 col payload del
    job, stesso contratto di POST /api/fdm/jobs (dettaglio su
    GET /api/fdm/jobs/{id}). Errori: 404 macchina ignota o non FDM, 422
    geometria non valida."""
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[body.machine_id]
    if machine.process != Process.FDM:
        raise HTTPException(
            status_code=404,
            detail=f"{machine.name} non e' una stampante FDM",
        )
    p = None
    try:
        p = _coaster_params(body)
        stl = coaster3d.build_coaster_stl(p)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=_fit_hint(
            exc, p, coaster3d.build_coaster_stl, "coaster") if p else str(exc)) from exc

    overrides = await asyncio.to_thread(
        _with_presets, machine, None, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    # Nome design univoco: il basename resta umano, il prefisso job_id
    # evita sovrascritture tra job (stesso pattern degli upload).
    design_name = f"fdm_{job_id}_{_coaster_filename(p.text)}"
    try:
        design_name, data = _generator_design(body, p, stl, coaster3d.build_coaster_split,
                                              design_name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, data)

    job = Job(
        id=job_id,
        name=design_name,
        process=Process.FDM,
        design_file=str(dest),
        machine_id=body.machine_id,
        status=JobStatus.DRAFT,
        created=_now(),
    )
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    # Task orfana accettata nello scaffold: allo shutdown il job resta DRAFT.
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))

    payload = _job_payload(job)
    payload.pop("error", None)  # draft: nessun campo error/preview nel body 202
    return payload


@app.get("/api/fdm/jobs")
def list_fdm_jobs() -> List[dict]:
    # CNC, laser e FDM condividono _JOBS: filtro per processo.
    # "preview" esclusa dal payload job: e' dell'endpoint dedicato /preview;
    # tempo e grammi pero' servono per scegliere cosa mettere in coda.
    return [
        {**_job_payload(j), "est_time_min": (j.preview or {}).get("est_time_min"),
         "filament_g": (j.preview or {}).get("filament_g")}
        for j in _JOBS.values()
        if j.process == Process.FDM
    ]


@app.get("/api/fdm/jobs/{job_id}")
def get_fdm_job(job_id: str) -> dict:
    return _job_payload(_get_fdm_job(job_id))


@app.delete("/api/fdm/jobs/{job_id}")
def delete_fdm_job(job_id: str) -> dict:
    """Toglie una stampa preparata dall'elenco (e i suoi file)."""
    job = _get_fdm_job(job_id)
    _JOBS.pop(job.id, None)
    _remove_job_files(job)
    _FDM_CHECKS.pop(job.id, None)
    return {"deleted": job.id}


@app.get("/api/fdm/jobs/{job_id}/gcode", response_class=PlainTextResponse)
def get_fdm_gcode(job_id: str) -> str:
    job = _get_fdm_job(job_id)
    if not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="gcode not available")
    return Path(job.gcode_path).read_text(encoding="utf-8")


@app.get("/api/fdm/jobs/{job_id}/filaments")
def get_fdm_filaments(job_id: str) -> dict:
    """Filamenti usati dal G-code (indice T, materiale, colore, grammi):
    per abbinarli alle bobine/testine della stampante."""
    job = _get_fdm_job(job_id)
    if not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="gcode not available")
    return {"job_id": job_id, "filaments": fdm_slicer.gcode_filaments(job.gcode_path)}


# Controlli prima della stampa, per id job (il G-code di un job non cambia).
_FDM_CHECKS: Dict[str, dict] = {}


@app.get("/api/fdm/jobs/{job_id}/checks")
async def get_fdm_checks(job_id: str) -> dict:
    """Controlli sul pezzo affettato, per chi non e' esperto: parti sospese
    senza supporti (overhangs: area, quota, needs_support)."""
    job = _get_fdm_job(job_id)
    if not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="gcode not available")
    if job_id not in _FDM_CHECKS:
        def run() -> dict:
            cfg = fdm_slicer.gcode_config(job.gcode_path)
            try:
                return fdm_overhangs.check_supports(job.design_file, cfg)
            except Exception as exc:  # modello illeggibile: il controllo si salta
                return {"supports_enabled": cfg.get("enable_support") == "1",
                        "overhangs": None, "error": str(exc)}

        result = await asyncio.to_thread(run)
        ov = result.get("overhangs")
        if ov and (job.process_overrides or {}).get("bridges_only"):
            # solo ponti corti fra pareti (es. mattoncini): niente avviso
            result["overhangs"] = {**ov, "needs_support": False, "bridges_only": True}
        for old in [k for k in _FDM_CHECKS if k not in _JOBS]:
            del _FDM_CHECKS[old]  # job eliminati dal retention
        _FDM_CHECKS[job_id] = result
    return {"job_id": job_id, **_FDM_CHECKS[job_id]}


@app.get("/api/fdm/jobs/{job_id}/preview")
def get_fdm_preview(job_id: str) -> dict:
    return _get_fdm_job(job_id).preview or {}


def _remote_gcode_name(job: Job) -> str:
    """Nome del file sulla stampante: nome del modello + id del job (es.
    "cubo_calibrazione_20mm_5465688d.gcode"), riconoscibile sul display e
    senza sovrascrivere invii precedenti (lo slicer chiama tutto
    "plate_1.gcode"). Solo caratteri sicuri per SD e FTP."""
    stem = Path(job.name or "stampa").stem
    # i file caricati sono salvati come "fdm_<id>_<nome>": niente id doppio
    stem = stem.replace(f"fdm_{job.id}_", "").replace(job.id, "")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")[:40] or "stampa"
    return f"{stem}_{job.id}.gcode"


def _launch(cmd: List[str]) -> None:
    """Avvia un programma del PC (slicer, Esplora risorse) senza attenderlo
    e senza shell (argomenti passati cosi' come sono)."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True,
                     creationflags=flags if sys.platform == "win32" else 0)


# --- «Disegna un pezzo con Claude Code» (2026-11-29) ------------------------
# FabCompass prepara Documenti/FabCompass/Pezzi su misura con un CLAUDE.md
# scritto dai dati veri delle stampanti; Claude Code (dell'utente) disegna in
# OpenSCAD e fa preparare la stampa a FabCompass (POST /api/fdm/jobs). Vedi
# services/claude_workspace.py.


class ClaudeWorkspaceIn(BaseModel):
    machine_ids: List[str] = []
    material: str = "PLA"
    ui_url: str = "http://localhost:5173"


def _engine_url(request: Request) -> str:
    """Indirizzo vero del motore (non quello della pagina, che dal browser
    passa per il proxy di Vite): lo stesso nel CLAUDE.md e nei permessi di
    Claude, altrimenti il controllo della stampa viene bloccato."""
    server = request.scope.get("server")
    if server and server[0] and server[1]:
        host = "127.0.0.1" if server[0] in ("0.0.0.0", "::") else server[0]
        return f"http://{host}:{server[1]}"
    return str(request.base_url).rstrip("/")


@app.get("/api/claude/workspace")
def claude_workspace_state() -> dict:
    from .services import claude_workspace, openscad
    d = claude_workspace.folder(EXPORT_DIR)
    return {"folder": str(d), "exists": (d / claude_workspace.FILE).exists(),
            "openscad": openscad.find(), "openscad_url": openscad.DOWNLOAD_URL}


@app.post("/api/claude/workspace")
async def claude_workspace_create(body: ClaudeWorkspaceIn, request: Request) -> dict:
    from .services import claude_workspace, openscad
    ids = [i for i in body.machine_ids if i in MACHINES and MACHINES[i].process == Process.FDM]
    if not ids:
        raise HTTPException(status_code=422, detail="Scegli almeno una stampante 3D.")
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-:\[\]]+", body.ui_url.rstrip("/")):
        raise HTTPException(status_code=422, detail="indirizzo della pagina non valido")
    machines = [MACHINES[i].model_dump() for i in ids]
    presets = {}
    for i in ids:
        try:
            presets[i] = (await asyncio.to_thread(_fdm_presets, MACHINES[i])).get("process") or []
        except Exception:
            presets[i] = []
    engine_url = _engine_url(request)
    text = claude_workspace.build(machines, presets, engine_url, body.ui_url.rstrip("/"),
                                  openscad.find(), (body.material or "PLA")[:30])
    out = await asyncio.to_thread(claude_workspace.write, claude_workspace.folder(EXPORT_DIR), text)
    return {**out, "openscad": openscad.find()}


# --- Claude Code dentro FabCompass (2026-11-29) -----------------------------
# Chat «Descrivi il pezzo»: FabCompass avvia Claude Code dell'utente senza
# finestra nella cartella «Pezzi su misura» (services/claude_runner.py).


class ClaudeAskIn(BaseModel):
    prompt: str
    session: Optional[str] = None
    machine_ids: List[str] = []
    ui_url: str = "http://localhost:5173"
    area: str = "fdm"           # "laser" / "cnc": disegni 2D (2026-11-30)


def _flat_machines(area: str) -> list:
    proc = Process.LASER if area == "laser" else Process.CNC
    return [m.model_dump() for m in MACHINES.values() if m.process == proc]


def _flat_bed(area: str):
    beds = [(float((m.get("bed") or {}).get("x") or 0), float((m.get("bed") or {}).get("y") or 0))
            for m in _flat_machines(area)]
    beds = [b for b in beds if b[0] > 0 and b[1] > 0]
    return max(beds, key=lambda b: b[0] * b[1]) if beds else None


@app.get("/api/claude/status")
def claude_status() -> dict:
    from .services import claude_runner, claude_workspace, openscad
    from .services import local_agent, tool_paths
    tool_paths.refresh_path()
    d = claude_workspace.folder(EXPORT_DIR)
    return {"claude": claude_runner.find_claude(), "logged_in": claude_runner.logged_in(),
            "platform": sys.platform, "bash": tool_paths.find_bash(),
            "ai": local_agent.public_prefs(),
            "openscad": openscad.find(), "openscad_url": openscad.DOWNLOAD_URL,
            "folder": str(d), "workspace": (d / claude_workspace.FILE).exists()}


ORCASLICER_URL = "https://github.com/SoftFever/OrcaSlicer/releases/latest"


@app.get("/api/setup")
def setup_status() -> dict:
    """Guida al primo avvio (beta, 2026-11-30): cosa c'e' su questo PC e
    cosa manca. OrcaSlicer serve per la stampa 3D; OpenSCAD e Claude Code
    sono facoltativi (misure modificabili, «Descrivilo e lo disegna Claude»)."""
    from . import __version__
    from .services import claude_runner, openscad, tool_paths
    tool_paths.refresh_path()       # programmi installati con FabCompass aperto
    from .services.fdm import slicer as fdm_slicer
    orca = None
    for m in MACHINES.values():
        cfg = fdm_slicer._slicer_cfg(m)
        if getattr(m.process, "value", m.process) == "fdm" and not cfg.get("required"):
            orca = fdm_slicer.find_slicer(m)
            if orca:
                break
    claude = claude_runner.find_claude()
    return {"version": __version__, "installed": bool(getattr(sys, "frozen", False)),
            "orcaslicer": orca, "orcaslicer_url": ORCASLICER_URL,
            "openscad": openscad.find(), "openscad_url": openscad.DOWNLOAD_URL,
            "claude": claude, "claude_logged_in": bool(claude) and claude_runner.logged_in(),
            "claude_url": "https://code.claude.com/docs/en/setup",
            "platform": sys.platform, "bash": tool_paths.find_bash()}


@app.post("/api/claude/login")
def claude_login() -> dict:
    """Apre Claude Code in una finestra, solo per fare l'accesso la prima volta."""
    from .services import claude_runner, claude_workspace
    exe = claude_runner.find_claude()
    if not exe:
        raise HTTPException(status_code=409, detail="Claude Code non è installato su questo PC.")
    d = claude_workspace.folder(EXPORT_DIR)
    d.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        subprocess.Popen(["cmd", "/c", "start", "Claude Code", "cmd", "/k", exe], cwd=str(d),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif sys.platform == "darwin":
        _launch(["open", "-a", "Terminal", exe])
    else:
        _launch([exe])
    return {"ok": True}


async def _local_ai_ask(body: ClaudeAskIn, request: Request) -> dict:
    """La stessa chat con un'IA locale (Ollama, LM Studio, vLLM…):
    services/local_agent.py. Il modello scrive il codice OpenSCAD, il resto
    lo fa FabCompass."""
    from .services import claude_workspace, local_agent, openscad
    if body.area not in ("fdm", "laser", "cnc"):
        raise HTTPException(status_code=422, detail="area non valida")
    d = claude_workspace.folder(EXPORT_DIR, body.area)
    d.mkdir(parents=True, exist_ok=True)
    presets: dict = {}
    bed = None
    if body.area == "fdm":
        ids = [i for i in body.machine_ids if i in MACHINES and MACHINES[i].process == Process.FDM]
        ids = ids or [m for m in ("snapmaker_u1", "fdm_generic") if m in MACHINES]
        machines = [MACHINES[i].model_dump() for i in ids]
        for i in ids:
            try:
                presets[i] = (await asyncio.to_thread(_fdm_presets, MACHINES[i])).get("process") or []
            except Exception:
                presets[i] = []
    else:
        machines = _flat_machines(body.area)
        bed = _flat_bed(body.area)
    system = local_agent.system_prompt(body.area, machines, presets)
    try:
        return await asyncio.to_thread(local_agent.start, body.prompt, d, _engine_url(request), system,
                                       body.session, openscad.find(), body.area, machines, presets, bed)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class AiSettingsIn(BaseModel):
    provider: Optional[str] = None
    url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None


@app.get("/api/ai/settings")
def ai_settings() -> dict:
    from .services import local_agent
    return local_agent.public_prefs()


@app.post("/api/ai/settings")
def ai_settings_save(body: AiSettingsIn) -> dict:
    from .services import local_agent
    try:
        return local_agent.save_prefs(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/ai/models")
async def ai_models(url: Optional[str] = None) -> dict:
    """I modelli del server locale (per scegliere quello giusto)."""
    from .services import local_agent
    p = local_agent.load_prefs()
    u = (url or p["url"]).strip()
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-:\[\]]+(/[A-Za-z0-9._~\-/]*)?", u):
        raise HTTPException(status_code=422, detail="indirizzo non valido")
    try:
        models = await asyncio.to_thread(local_agent.list_models, u, p["api_key"])
    except local_agent.LocalAIError as exc:
        return {"ok": False, "models": [], "error": str(exc)}
    return {"ok": True, "models": models, "error": None}


@app.post("/api/ai/test")
async def ai_test() -> dict:
    """Prova la connessione con le impostazioni salvate (server, chiave, modello)."""
    from .services import local_agent
    return await asyncio.to_thread(local_agent.test, local_agent.load_prefs())


@app.post("/api/claude/ask")
async def claude_ask(body: ClaudeAskIn, request: Request) -> dict:
    from .services import claude_runner, claude_workspace, local_agent, openscad
    if local_agent.load_prefs()["provider"] == "local":
        return await _local_ai_ask(body, request)
    if body.area in ("laser", "cnc"):
        d = claude_workspace.folder(EXPORT_DIR, body.area)
        text = claude_workspace.build_flat(body.area, _flat_machines(body.area), _engine_url(request),
                                           openscad.find())
        await asyncio.to_thread(claude_workspace.write, d, text)
        try:
            return await asyncio.to_thread(claude_runner.start, body.prompt, d, _engine_url(request),
                                           body.session, openscad.find(), body.area)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    d = claude_workspace.folder(EXPORT_DIR)
    if not (d / claude_workspace.FILE).exists() or body.machine_ids:
        await claude_workspace_create(ClaudeWorkspaceIn(
            machine_ids=body.machine_ids or [m for m in ("snapmaker_u1", "fdm_generic") if m in MACHINES],
            ui_url=body.ui_url), request)
    try:
        return await asyncio.to_thread(claude_runner.start, body.prompt, d, _engine_url(request),
                                       body.session, openscad.find())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/claude/runs/{run_id}")
def claude_run(run_id: str) -> dict:
    from .services import claude_runner, claude_workspace
    try:
        run = claude_runner.get(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="lavoro di Claude non trovato") from None
    base = claude_workspace.folder(EXPORT_DIR, run.get("area", "fdm"))
    files = claude_runner.recent_files(base, run["started"])
    drawings = [p for p in run.get("drawings", []) if (base / p).is_file()]
    jobs = []
    for jid in run["jobs"]:
        j = _JOBS.get(jid)
        if j is not None and j.process == Process.FDM:
            jobs.append({"id": jid, "status": j.status.value if hasattr(j.status, "value") else str(j.status),
                         "name": j.name, "error": j.error})
    images = files.get(".png", [])
    if drawings:   # la foto del disegno come lo vede la macchina, prima di tutto
        png = drawings[-1][:-4] + ".png"
        if (base / png).is_file():
            images = [png] + [i for i in images if i != png]
    return {**run, "images": images, "scad": files.get(".scad", []), "job_info": jobs,
            "drawings": drawings}


@app.post("/api/claude/runs/{run_id}/stop")
def claude_run_stop(run_id: str) -> dict:
    from .services import claude_runner
    try:
        return claude_runner.stop(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="lavoro di Claude non trovato") from None


@app.get("/api/claude/file")
def claude_file(path: str, area: str = "fdm") -> Response:
    """Foto del pezzo (.png), disegno (.scad) o disegno 2D (.svg) creati da
    Claude nella sua cartella."""
    from .services import claude_workspace
    if area not in claude_workspace.AREAS:
        raise HTTPException(status_code=404, detail="file non trovato")
    base = claude_workspace.folder(EXPORT_DIR, area).resolve()
    f = (base / path).resolve()
    if base not in f.parents or f.suffix.lower() not in (".png", ".scad", ".svg") or not f.is_file():
        raise HTTPException(status_code=404, detail="file non trovato")
    media = {".png": "image/png", ".svg": "image/svg+xml"}.get(f.suffix.lower(), "text/plain; charset=utf-8")
    return Response(content=f.read_bytes(), media_type=media,
                    headers={"Cache-Control": "no-store",
                             "Content-Disposition": f'inline; filename="{f.name}"'})


@app.get("/api/claude/drawing")
def claude_drawing(area: str, out: str, cut: Optional[str] = None, engrave: Optional[str] = None,
                   src: Optional[str] = None) -> dict:
    """Lo usa Claude (laser/CNC): unisce le linee da tagliare (rosse) e da
    incidere (blu) in un SVG in mm e fa la foto di come lo vede la macchina.
    Solo file .svg dentro la cartella dei disegni; non crea lavori."""
    from .services import claude_drawing, claude_workspace
    if area not in ("laser", "cnc"):
        raise HTTPException(status_code=422, detail="area: laser o cnc")
    try:
        return claude_drawing.make(claude_workspace.folder(EXPORT_DIR, area), out, cut, engrave, src,
                                   _flat_bed(area))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # SVG illeggibile
        raise HTTPException(status_code=422, detail=f"disegno non leggibile: {exc}") from exc


# --- File OpenSCAD con le misure modificabili (2026-11-29) ------------------
# Il .scad si salva in DESIGNS_DIR/scad_<id>/; le variabili in cima al file
# (convenzione del Customizer) diventano caselle; OpenSCAD (installato a
# parte) crea l'STL con -D nome=valore, poi si stampa come ogni modello.

_SCAD_MAX = 2 * 1024 * 1024


def _scad_dir(scad_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{10}", scad_id):
        raise HTTPException(status_code=404, detail="file OpenSCAD non trovato")
    d = DESIGNS_DIR / f"scad_{scad_id}"
    if not d.is_dir():
        raise HTTPException(status_code=404, detail="file OpenSCAD non trovato: ricaricalo")
    return d


@app.post("/api/scad/parse")
async def scad_parse(file: UploadFile = File(...)) -> dict:
    from .services import openscad
    data = await file.read(_SCAD_MAX + 1)
    if len(data) > _SCAD_MAX:
        raise HTTPException(status_code=422, detail="file OpenSCAD troppo grande (massimo 2 MB)")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(file.filename or "pezzo.scad").stem)[:60] or "pezzo"
    scad_id = uuid.uuid4().hex[:10]
    d = DESIGNS_DIR / f"scad_{scad_id}"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{stem}.scad").write_text(text, encoding="utf-8")
    params = openscad.parse_params(text)
    return {"id": scad_id, "name": stem, "params": params, "openscad": openscad.find(),
            "openscad_url": openscad.DOWNLOAD_URL}


class ScadRenderIn(BaseModel):
    values: Dict[str, Any] = {}


@app.post("/api/scad/{scad_id}/render")
async def scad_render(scad_id: str, body: ScadRenderIn) -> Response:
    from .services import openscad
    d = _scad_dir(scad_id)
    scad = next(d.glob("*.scad"), None)
    if scad is None:
        raise HTTPException(status_code=404, detail="file OpenSCAD non trovato: ricaricalo")
    exe = openscad.find()
    if not exe:
        raise HTTPException(status_code=409, detail="OpenSCAD non è installato: scaricalo gratis da "
                                                    + openscad.DOWNLOAD_URL)
    params = openscad.parse_params(scad.read_text(encoding="utf-8"))
    out = d / f"{scad.stem}.stl"
    if out.exists():
        out.unlink()
    try:
        info = await asyncio.to_thread(openscad.render, exe, scad, params, body.values, out)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(content=out.read_bytes(), media_type="model/stl", headers={
        "Content-Disposition": f'attachment; filename="{scad.stem}.stl"',
        "X-Render-Seconds": str(info["seconds"])})


@app.post("/api/claude/workspace/open")
def claude_workspace_open() -> dict:
    from .services import claude_workspace
    d = claude_workspace.folder(EXPORT_DIR)
    d.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        _launch(["explorer", str(d)])
    elif sys.platform == "darwin":
        _launch(["open", str(d)])
    return {"folder": str(d)}


@app.post("/api/fdm/jobs/{job_id}/handoff")
async def fdm_handoff(job_id: str, action: str = Query(..., pattern="^(slicer|folder)$")) -> dict:
    """Stampanti senza invio da FabCompass (es. Kobra X: in LAN parla solo
    con lo slicer del produttore). Il G-code viene copiato in
    Documenti/FabCompass con un nome leggibile, poi:
    - action=slicer: si apre nello slicer del produttore (Anycubic Slicer
      Next), da cui si invia alla stampante in LAN;
    - action=folder: si apre la cartella col file selezionato, per
      copiarlo sulla chiavetta USB."""
    job = _get_fdm_job(job_id)
    if not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="gcode not available")
    machine = MACHINES.get(job.machine_id)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    dest = EXPORT_DIR / _remote_gcode_name(job)
    await asyncio.to_thread(shutil.copyfile, job.gcode_path, dest)
    app_name = None
    if action == "slicer":
        exe = fdm_slicer.find_slicer(machine) if machine else None
        cfg = (getattr(machine, "slicer", None) or {}) if machine else {}
        if not exe or not cfg.get("required"):
            raise HTTPException(status_code=409,
                                detail="Questa stampante non usa uno slicer del produttore.")
        app_name = cfg.get("app") or Path(exe).stem
        try:
            _launch([exe, str(dest)])
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"{app_name} non si apre: {exc}") from None
    elif sys.platform == "win32":
        _launch(["explorer", f"/select,{dest}"])
    elif sys.platform == "darwin":
        _launch(["open", "-R", str(dest)])
    return {"path": str(dest), "file": dest.name, "folder": str(EXPORT_DIR), "app": app_name}


@app.post("/api/fdm/machines/{machine_id}/send")
async def send_fdm_machine(machine_id: str, job_id: str = "", dry_run: bool = True) -> dict:
    """Invio del G-code alla stampante.

    Stampante con connessione di rete configurata (Profili -> Connessioni:
    Moonraker o Bambu LAN) -> il file viene CARICATO via rete
    (client.upload_file) e la risposta riporta remote_name + can_start: la
    stampa si avvia poi con POST /api/printers/{id}/start, su conferma
    esplicita dell'utente. Senza rete -> invio seriale USB (se la porta e'
    configurata). dry_run (default) non tocca la macchina."""
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    if not job_id:
        raise HTTPException(status_code=400, detail="job_id required")
    job = _get_fdm_job(job_id)
    if not job.gcode_path or not Path(job.gcode_path).exists():
        raise HTTPException(status_code=404, detail="job gcode not available")
    gcode_path = Path(job.gcode_path)
    if not dry_run and job.machine_id and job.machine_id != machine_id:
        # G-code di un'altra stampante: piatto, procedura di avvio e
        # comandi diversi, stamparlo puo' danneggiare la macchina.
        other = MACHINES.get(job.machine_id)
        raise HTTPException(
            status_code=409,
            detail=(
                f"questo file è stato preparato per "
                f"{other.name if other else job.machine_id}: rigeneralo scegliendo "
                f"{MACHINES[machine_id].name} come stampante"
            ),
        )

    m = _effective_machine(machine_id)
    try:
        client = _client_for(m)
    except Exception as exc:
        raise HTTPException(
            status_code=409,
            detail=f"connessione di rete incompleta: {exc}. Completala in Profili → Connessioni",
        ) from exc

    if client is not None:
        conn_type = (m.get("connection") or {}).get("type")
        lines = sum(
            1
            for line in gcode_path.read_text(encoding="utf-8", errors="ignore").splitlines()
            if line.strip() and not line.strip().startswith(";")
        )
        if dry_run:
            return {
                "dry_run": True,
                "machine": machine_id,
                "via": conn_type,
                "gcode_lines": lines,
                "message": "Prova: il file verrebbe caricato sulla stampante via rete.",
            }
        try:
            remote = await client.upload_file(str(gcode_path), _remote_gcode_name(job))
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"invio via rete non riuscito: {exc}") from exc
        job.status = JobStatus.SENT
        await asyncio.to_thread(_note_sent, machine_id, remote, job)
        return {
            "dry_run": False,
            "machine": machine_id,
            "via": conn_type,
            "gcode_lines": lines,
            "remote_name": remote,
            "can_start": True,
            "message": "File caricato sulla stampante. Ora puoi avviare la stampa.",
        }

    conn = m.get("connection") or {}
    if not dry_run and not conn.get("port"):
        raise HTTPException(
            status_code=409,
            detail=(
                "questa stampante non ha una connessione di rete configurata: "
                "aprila in Profili → Connessioni e inserisci indirizzo IP "
                "(e, per Bambu Lab, numero di serie e codice di accesso)"
            ),
        )
    gcode = gcode_path.read_text(encoding="utf-8")
    try:
        out = await asyncio.to_thread(cnc_machine.send_gcode, m, gcode, dry_run)
    except Exception as exc:  # pragma: no cover
        job.status = JobStatus.FAILED
        raise HTTPException(status_code=502, detail=f"send failed: {exc}") from exc
    if dry_run:
        return out
    job.status = JobStatus.SENT
    return out

# ---------------------------------------------------------------------------
# Foto -> stampa 3D (fdm/photo3d, 2026-11-15): litofania (piatta/curva/
# cilindro) e foto a strati in scala di grigi (cambi filamento per altezza
# nel 3MF). Immagine PNG/JPEG in base64 nel body (come i loghi).
# POST /api/fdm/photo/preview -> anteprima leggera (STL binario) + PNG
#   simulato (controluce o colori) + misure + grammi;
# POST /api/fdm/photo/model -> 3MF completo da scaricare;
# POST /api/fdm/photo/job -> job FDM (202) col 3MF completo e le
#   impostazioni consigliate (strato 0.12, riempimento 100%);
# GET /api/fdm/photo/suggest -> bobine consigliate da Spoolman.
# ---------------------------------------------------------------------------

PHOTO_MODES = ("litofania", "strati", "colori", "mosaico", "cmy")


class PhotoParamsIn(BaseModel):
    image_b64: str
    mode: str = "litofania"
    width: Optional[float] = None
    negative: bool = False
    autocontrast: bool = True
    # litofania
    shape: Optional[str] = None
    min_t: Optional[float] = None
    max_t: Optional[float] = None
    frame: Optional[float] = None
    standing: Optional[bool] = None
    arc: Optional[float] = None
    litho_color: str = "#FFFFFF"
    # foto a strati
    base: Optional[float] = None
    height: Optional[float] = None
    colors: Optional[List[str]] = None
    layer: Optional[float] = None
    # cambio colore a mano (pausa M600) invece del cambio automatico
    manual_change: bool = False
    # litofania a colori: strati per ciascun colore (C, M, Y)
    color_layers: Optional[int] = None
    # mosaico (2026-11-21): tassello, lastra, colori nella faccia
    pixel: Optional[float] = None
    thickness: Optional[float] = None
    inlay: Optional[float] = None
    face_down: Optional[bool] = None
    dither: Optional[bool] = None
    # foto a colori CMY + bianco: TD di ciano, magenta, giallo (mm) e
    # stampa di prova a gradini (senza foto)
    td: Optional[List[float]] = None
    calibration: bool = False


class PhotoJobParamsIn(PhotoParamsIn):
    machine_id: str
    # profilo filamento OrcaSlicer (PLA, PETG...) scelto prima di preparare
    filament_preset: Optional[str] = None


def _photo_image(body: PhotoParamsIn) -> bytes:
    s = body.image_b64 or ""
    if "," in s[:100] and s.startswith("data:"):
        s = s.split(",", 1)[1]
    try:
        return base64.b64decode(s, validate=False)
    except (ValueError, TypeError) as exc:
        raise ValueError("Immagine non valida: carica una foto PNG o JPEG.") from exc


def _photo_params(body: PhotoParamsIn):
    if body.mode not in PHOTO_MODES:
        raise ValueError("Modalità non valida: litofania, strati, colori, mosaico o cmy.")
    if body.mode == "mosaico":
        km: dict = {"autocontrast": False}
        for k in ("width", "pixel", "thickness", "inlay", "frame", "face_down", "dither"):
            if getattr(body, k) is not None:
                km[k] = getattr(body, k)
        if body.colors is not None:
            km["colors"] = tuple(_hex_color_norm(c) for c in body.colors)
        return photo_color.MosaicParams(**km)
    if body.mode == "cmy":
        kc2: dict = {"autocontrast": False}
        for k in ("width", "pixel", "frame", "layer", "base"):
            if getattr(body, k) is not None:
                kc2[k] = getattr(body, k)
        if body.colors is not None:
            kc2["colors"] = tuple(_hex_color_norm(c) for c in body.colors)
        if body.td is not None:
            kc2["td"] = tuple(float(x) for x in body.td)
        return photo_color.CmyParams(**kc2)
    if body.mode == "colori":
        kc: dict = {"autocontrast": body.autocontrast}
        for k, src in (("width", "width"), ("min_t", "min_t"), ("max_t", "max_t"),
                       ("frame", "frame"), ("layers", "color_layers")):
            if getattr(body, src) is not None:
                kc[k] = getattr(body, src)
        if body.colors is not None:
            kc["colors"] = tuple(_hex_color_norm(c) for c in body.colors)
        return photo3d.ColorLithoParams(**kc)
    kw = {"negative": body.negative, "autocontrast": body.autocontrast}
    if body.width is not None:
        kw["width"] = body.width
    if body.mode == "litofania":
        for k in ("shape", "min_t", "max_t", "frame", "standing", "arc"):
            if getattr(body, k) is not None:
                kw[k] = getattr(body, k)
        _preview_hex_to_rgb(body.litho_color)
        return photo3d.LithoParams(**kw)
    for k in ("base", "height", "layer"):
        if getattr(body, k) is not None:
            kw[k] = getattr(body, k)
    if body.colors is not None:
        kw["colors"] = tuple(_hex_color_norm(c) for c in body.colors)
    return photo3d.LayeredParams(**kw)


def _photo_build(body: PhotoParamsIn, preview: bool) -> Tuple[object, dict]:
    p = _photo_params(body)
    if body.mode == "cmy" and body.calibration:
        return p, photo_color.build_cmy_calibration(p)
    data = _photo_image(body)
    if body.mode == "mosaico":
        return p, photo_color.build_mosaic(data, p, preview=preview)
    if body.mode == "cmy":
        return p, photo_color.build_cmy(data, p, preview=preview)
    if body.mode == "litofania":
        return p, photo3d.build_lithophane(data, p, preview=preview)
    if body.mode == "colori":
        return p, photo3d.build_color_litho(data, p, preview=preview)
    return p, photo3d.build_layered(data, p, preview=preview)


def _photo_filename(body: PhotoParamsIn) -> str:
    if body.mode == "cmy" and body.calibration:
        return "prova_filamenti_cmy.3mf"
    return {"litofania": "litofania.3mf", "colori": "litofania_a_colori.3mf",
            "mosaico": "mosaico_a_colori.3mf", "cmy": "foto_a_colori.3mf"}.get(
        body.mode, "foto_a_strati.3mf")


def _photo_3mf(body: PhotoParamsIn, p, r: dict) -> bytes:
    objs = [(f"parte_{i + 1}" if i else "foto", 0, v.tolist(), f.tolist())
            for i, (v, f) in enumerate(r["meshes"])]
    if body.mode == "litofania":
        return color_export.write_3mf(objs, {0: _hex_color_norm(body.litho_color)},
                                      assembly_name="FabCompass")
    if body.mode in ("mosaico", "cmy"):
        # parte 0 = lastra / base bianca, le altre = un colore ciascuna
        # (dentro la lastra o sopra la base): i pezzi vuoti si saltano
        names = (("bianco", "ciano", "magenta", "giallo") if body.mode == "cmy"
                 else tuple(f"colore_{i + 1}" for i in range(len(p.colors))))
        objs = [(names[i], i, v.tolist(), f.tolist())
                for i, (v, f) in enumerate(r["meshes"]) if len(f)]
        return color_export.write_3mf(objs, {i: c for i, c in enumerate(p.colors)},
                                      assembly_name="FabCompass")
    if body.mode == "colori":
        # parte 1 bianco (lastra), 2-4 ciano/magenta/giallo dentro la lastra
        names = ("bianco", "ciano", "magenta", "giallo")
        objs = [(names[i], i, v.tolist(), f.tolist())
                for i, (v, f) in enumerate(r["meshes"]) if len(f)]
        return color_export.write_3mf(objs, {i: c for i, c in enumerate(p.colors)},
                                      assembly_name="FabCompass")
    colors = {i: c for i, c in enumerate(p.colors)}
    return color_export.write_3mf(objs, colors, assembly_name="FabCompass",
                                  layer_changes=r["changes"],
                                  manual_change=body.manual_change)


@app.post("/api/fdm/photo/preview")
def fdm_photo_preview(body: PhotoParamsIn) -> dict:
    """Anteprima della foto stampabile: modello leggero (STL binario in
    base64), immagine simulata (controluce per la litofania, colori per la
    foto a strati), misure, grammi stimati e (strati) quote dei cambi.
    422 col motivo se immagine o misure non vanno."""
    try:
        p, r = _photo_build(body, preview=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if body.mode == "mosaico" and p.face_down:
        # anteprima: il pezzo girato come lo vedi tolto dal piatto (rotazione
        # di 180 gradi attorno a Y: la foto si legge dritta, niente specchio)
        r = dict(r, meshes=[(v * [-1.0, 1.0, -1.0] + [0.0, 0.0, p.thickness], f)
                            for v, f in r["meshes"]])
    out = {
        "stl_b64": base64.b64encode(photo3d.mesh_to_binary_stl(r["meshes"])).decode("ascii"),
        "width_mm": round(r["width_mm"], 1),
        "depth_mm": round(r["depth_mm"], 1),
        "height_mm": round(r["height_mm"], 2),
        "grams": r["grams"],
        "filename": _photo_filename(body),
    }
    if body.mode == "litofania":
        out["sim_png_b64"] = base64.b64encode(r["light_png"]).decode("ascii")
    elif body.mode in ("colori", "mosaico", "cmy"):
        out["sim_png_b64"] = base64.b64encode(r["sim_png"]).decode("ascii")
        for k in ("error", "max_layers", "steps", "layer"):
            if k in r:
                out[k] = r[k]
        # anteprima a colori: una STL per parte (bianco, C, M, Y)
        out["parts_stl_b64"] = [
            base64.b64encode(photo3d.mesh_to_binary_stl([m])).decode("ascii")
            if len(m[1]) else "" for m in r["meshes"]]
    else:
        out["sim_png_b64"] = base64.b64encode(r["sim_png"]).decode("ascii")
        out["changes"] = [{"z": z, "filament": f} for z, f in r["changes"]]
        out["layer"] = p.layer
    return out


@app.post("/api/fdm/photo/model")
def fdm_photo_model(body: PhotoParamsIn) -> Response:
    """Il 3MF completo (risoluzione piena) da scaricare."""
    try:
        p, r = _photo_build(body, preview=False)
        data = _photo_3mf(body, p, r)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(content=data, media_type="model/3mf", headers={
        "Content-Disposition": f'attachment; filename="{_photo_filename(body)}"'})


@app.post("/api/fdm/photo/job", status_code=202)
async def create_fdm_photo_job(body: PhotoJobParamsIn) -> dict:
    """Job FDM dalla foto (stesso contratto dei generatori: 202 DRAFT +
    worker): 3MF completo, impostazioni consigliate (strato 0.12,
    riempimento 100%) passate allo slicer."""
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[body.machine_id]
    if machine.process != Process.FDM:
        raise HTTPException(status_code=404, detail=f"{machine.name} non e' una stampante FDM")
    try:
        p, r = await asyncio.to_thread(_photo_build, body, False)
        data = await asyncio.to_thread(_photo_3mf, body, p, r)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    process_set = (photo3d.litho_process() if body.mode == "litofania"
                   else photo3d.color_litho_process(p) if body.mode == "colori"
                   else photo_color.mosaic_process(p) if body.mode == "mosaico"
                   else photo_color.cmy_process(p) if body.mode == "cmy"
                   else photo3d.layered_process(p))
    overrides = await asyncio.to_thread(
        _with_presets, machine, {"process_set": process_set}, None, body.filament_preset)
    job_id = uuid.uuid4().hex[:8]
    design_name = f"fdm_{job_id}_{_photo_filename(body)}"
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, data)
    job = Job(id=job_id, name=design_name, process=Process.FDM,
              design_file=str(dest), machine_id=body.machine_id,
              status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


# --------------------------------------------------------------------------
# Insegne e retro' (fdm/signs3d, 2026-11-20): insegna neon, portachiavi
# videogioco, targa, poster "Ricercato", tramonto anni '80, insegna da
# spiaggia, supporto per controller. Un solo contratto per tutti:
#   GET  /api/fdm/retro/kinds   -> tipi, campi (per costruire il modulo) e colori
#   POST /api/fdm/retro/preview -> parti 3D a colori, vista dall'alto, avvisi
#   POST /api/fdm/retro/model   -> 3MF a colori da scaricare
#   POST /api/fdm/retro/job     -> 202 job FDM (stesso flusso dei generatori)
# 422 col motivo per campi/colori non validi (mai 500).

class RetroIn(BaseModel):
    kind: str
    params: Dict[str, Any] = {}
    colors: Optional[List[str]] = None
    multicolor: bool = True
    copies: int = 1


class RetroJobIn(RetroIn):
    machine_id: str
    # profilo filamento OrcaSlicer (PLA, PETG...) scelto prima di preparare
    filament_preset: Optional[str] = None


def _retro_build(body: RetroIn, preview: bool) -> "signs3d.Model":
    _check_copies(body)
    return signs3d.build(body.kind, body.params, body.colors, body.multicolor, preview)


def _retro_swaps(body: RetroIn, model: "signs3d.Model", machine) -> tuple:
    """Più colori che testine: colori ad altezze diverse sulla stessa testina,
    con il cambio del filamento a metà stampa (services/fdm/color_swaps.py).
    Ritorna (modello con i colori delle testine, cambi da fare)."""
    from .services.fdm import color_swaps
    used = signs3d.used_colors(model)
    if not body.multicolor or len(used) <= 1:
        return model, []
    info = _mixing_info(machine)
    slots = int(info.get("tools") or 1) if info.get("available") else 1
    if len(used) <= slots or slots < 2:
        return model, []
    ranges = color_swaps.z_ranges([(pt.color, pt.mesh[0]) for pt in model.parts if len(pt.mesh[1])])
    slot_of, swaps = color_swaps.plan(ranges, slots)
    # nome delle parti di ogni colore (pupazzetto), per dire cosa cambiare
    names: Dict[int, List[str]] = {}
    for prt in ((model.extra or {}).get("parts") or []):
        names.setdefault(int(prt["filament"]), []).append(str(prt["label"]).lower())
    labels = {c: model.colors[c] + (f" ({', '.join(names[c])})" if c in names else "") for c in ranges}
    msgs = color_swaps.swap_messages(swaps, labels)
    first = {}
    for c in sorted(ranges, key=lambda c: ranges[c][0]):
        first.setdefault(slot_of[c], c)
    colors = [model.colors[first[i]] for i in range(max(slot_of.values()) + 1)]
    parts = [signs3d.Part(pt.name, slot_of.get(pt.color, 0), pt.mesh) for pt in model.parts]
    import dataclasses
    model = dataclasses.replace(model, parts=parts, colors=colors,
                                labels=[f"Filamento {i + 1}" for i in range(len(colors))])
    return model, [{"z": s["z"], "slot": s["slot"], "message": msg} for s, msg in zip(swaps, msgs)]


def _retro_fits(body: RetroIn, model: "signs3d.Model", machine) -> None:
    """Il pezzo sta sul piatto? Meglio dirlo in chiaro che lasciare
    l'errore di OrcaSlicer («No object is fully inside the print volume»)."""
    if body.copies != 1:
        return
    b = machine.bed
    g = (lambda k: b.get(k)) if isinstance(b, dict) else (lambda k: getattr(b, k, None))
    try:
        bx, by = float(g("x") or 0), float(g("y") or 0)
    except (TypeError, ValueError):
        return
    w, d = float(model.width), float(model.depth)
    if bx <= 0 or by <= 0 or (w <= bx + 0.5 and d <= by + 0.5):
        return
    msg = (f"Il pezzo occupa {w:.0f} × {d:.0f} mm e il piatto della {machine.name} è "
           f"{bx:.0f} × {by:.0f} mm: ")
    if (model.sizes or {}).get("piatti"):
        msg += (f"scegli in «Piatto da stampare» un numero da 1 a {int(model.sizes['piatti'])}, "
                "oppure indica il piatto giusto in «Piatto della stampante».")
    elif "pieces" in (body.params or {}) or body.kind == "borsa":
        msg += "scegli in «Pezzi da stampare» un pezzo alla volta, oppure rimpicciolisci la borsa."
    elif w <= by + 0.5 and d <= bx + 0.5:
        msg += "giralo di 90° (scambia larghezza e altezza) oppure rimpiccioliscilo."
    else:
        msg += "rimpiccioliscilo, oppure scaricalo e dividilo con «Dividi un modello grande»."
    raise ValueError(msg)


def _retro_3mf(body: RetroIn, model: "signs3d.Model") -> bytes:
    objs = [(pt.name, pt.color, pt.mesh[0].tolist(), pt.mesh[1].tolist())
            for pt in model.parts if len(pt.mesh[1])]
    if body.multicolor:
        colors = {i: c for i, c in enumerate(model.colors)}
    else:
        colors = {0: model.colors[0]}
    return color_export.write_3mf(objs, colors, assembly_name="FabCompass",
                                  copies=_check_copies(body))


# Modelli facoltativi grandi (2026-11-23): scaricati solo se l'utente li
# attiva (services/optional_models.py).
#   GET    /api/models/{id}           -> stato (pronto, download, MB, licenza)
#   POST   /api/models/{id}/download  -> avvia il download (verificato SHA-256)
#   DELETE /api/models/{id}           -> lo toglie per liberare spazio

def _opt_model(model_id: str) -> None:
    from .services import optional_models
    if model_id not in optional_models.MODELS:
        raise HTTPException(status_code=404, detail="modello sconosciuto")


@app.get("/api/models/{model_id}")
def optional_model_state(model_id: str) -> dict:
    from .services import optional_models
    _opt_model(model_id)
    return optional_models.state(model_id)


@app.post("/api/models/{model_id}/download")
async def optional_model_download(model_id: str) -> dict:
    from .services import optional_models
    _opt_model(model_id)
    st = optional_models.state(model_id)
    if not st["ready"] and not st["running"]:
        asyncio.get_running_loop().run_in_executor(None, optional_models.download, model_id)
    return optional_models.state(model_id)


@app.delete("/api/models/{model_id}")
def optional_model_remove(model_id: str) -> dict:
    from .services import optional_models
    _opt_model(model_id)
    try:
        return optional_models.remove(model_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# Mappe di una nazione sul PC (facoltative, 2026-12-13): per non dipendere
# dai server di OpenStreetMap (services/maps_local.py).
#   GET    /api/maps/local               -> mappe scaricate + download in corso
#   GET    /api/maps/regions             -> nazioni e regioni di Geofabrik
#   GET    /api/maps/regions/{id}/size   -> MB del file da scaricare
#   POST   /api/maps/local/{id}          -> scarica e prepara la mappa
#   DELETE /api/maps/local/{id}          -> la toglie

# Scelta della zona sulla mappa (2026-12-30), prima dell'anteprima del pezzo:
#   GET /api/maps/find?q=                 -> {lat, lon, name} del luogo scritto
#   GET /api/maps/tile/{z}/{x}/{y}.png    -> tessera della mappa (relief=1: con le montagne)

@app.get("/api/maps/find")
def maps_find(q: str) -> dict:
    from .services import maps
    try:
        lat, lon, name = maps.geocode(q[:120])
    except maps.MapError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"lat": lat, "lon": lon, "name": name}


@app.get("/api/maps/tile/{z}/{x}/{y}.png")
def maps_tile(z: int, x: int, y: int, relief: int = 0) -> Response:
    from .services import maps
    try:
        data = maps.map_tile(z, x, y, bool(relief))
    except maps.MapError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "private, max-age=604800"})


@app.get("/api/maps/local")
def maps_local_state() -> dict:
    from .services import maps_local
    return {"installed": maps_local.installed(), "job": maps_local.job()}


@app.get("/api/maps/regions")
def maps_regions() -> dict:
    from .services import maps_local
    try:
        return {"regions": [{k: r[k] for k in ("id", "name", "parent", "iso")} for r in maps_local.regions()],
                "max_mb": maps_local.MAX_PBF_MB}
    except maps_local.LocalMapError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/maps/regions/{region_id}/size")
def maps_region_size(region_id: str) -> dict:
    from .services import maps_local
    try:
        size = maps_local.region_size(region_id)
        try:
            maps_local.check_fits(size)
            problem = ""
        except maps_local.LocalMapError as exc:
            problem = str(exc)
        return {"mb": round(size / 1e6, 1), "disk_mb": round(size * maps_local.DISK_PER_MB / 1e6),
                "problem": problem}
    except maps_local.LocalMapError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="Non riesco a sapere quanto pesa: controlla la connessione.") from exc


@app.post("/api/maps/local/{region_id}")
def maps_local_download(region_id: str) -> dict:
    from .services import maps_local
    try:
        maps_local.start(region_id)
    except maps_local.LocalMapError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return maps_local_state()


@app.delete("/api/maps/local/{region_id}")
def maps_local_remove(region_id: str) -> dict:
    from .services import maps_local
    maps_local.remove(region_id.replace("/", "_"))
    return maps_local_state()


class ImageGenRequest(BaseModel):
    # "frontale": la foto rimessa di fronte; "testo": immagine da una descrizione;
    # "pupazzetto"; "fumetto": la foto a colori pieni (mattoncini)
    mode: str
    image: Optional[str] = None      # base64 (PNG/JPEG) per "frontale"
    prompt: Optional[str] = None     # descrizione per "testo"
    style: str = "oggetto"           # per "testo": oggetto, sagoma, disegno, foto (imagegen.TEXT_STYLES)
    seed: int = 42
    details: Optional[Dict[str, str]] = None   # per "pupazzetto": imagegen.FIGURINE_DETAILS


# Immagini con FLUX.2 klein sul PC (modello facoltativo "imagegen",
# services/imagegen.py): ~1 min con la scheda video, molto di più senza.
#   POST /api/fdm/imagegen -> {"image": base64 PNG 512x512, "seconds": ...}
@app.post("/api/fdm/imagegen")
def fdm_imagegen(body: ImageGenRequest) -> dict:
    import base64 as _b64
    from .services import imagegen
    try:
        if body.mode == "frontale":
            if not body.image:
                raise ValueError("Carica prima una foto.")
            png, secs = imagegen.timed(imagegen.frontal, _b64.b64decode(body.image), seed=body.seed)
        elif body.mode == "pupazzetto":
            if not body.image:
                raise ValueError("Carica prima la foto della persona.")
            png, secs = imagegen.timed(imagegen.figurine, _b64.b64decode(body.image), body.details,
                                       seed=body.seed)
        elif body.mode == "fumetto":
            if not body.image:
                raise ValueError("Carica prima una foto.")
            png, secs = imagegen.timed(imagegen.cartoon, _b64.b64decode(body.image), seed=body.seed)
        elif body.mode == "testo":
            png, secs = imagegen.timed(imagegen.from_text, body.prompt or "", seed=body.seed,
                                       style=body.style)
        else:
            raise ValueError("modo sconosciuto")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"image": _b64.b64encode(png).decode(), "seconds": round(secs, 1)}


@app.get("/api/fdm/retro/kinds")
def fdm_retro_kinds() -> dict:
    return {"kinds": signs3d.kinds()}


class FigureAutoIn(BaseModel):
    params: Dict[str, Any] = {}


@app.post("/api/fdm/figure/auto")
async def fdm_figure_auto(body: FigureAutoIn) -> dict:
    """Pupazzetto a kit: le scelte più vicine alla foto (capelli, barba...)."""
    from .services.fdm import photo_object as fdm_po
    try:
        return {"choices": await asyncio.to_thread(fdm_po.pupazzetto_auto, body.params)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/fdm/retro/preview")
def fdm_retro_preview(body: RetroIn) -> dict:
    try:
        m = _retro_build(body, preview=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "parts": [{"name": pt.name, "filament": pt.color + 1, "color": m.colors[pt.color],
                   "stl_b64": base64.b64encode(
                       photo3d.mesh_to_binary_stl([pt.mesh])).decode("ascii")}
                  for pt in m.parts if len(pt.mesh[1])],
        "view_png_b64": base64.b64encode(signs3d.view_png(m)).decode("ascii"),
        "width_mm": round(m.width, 1),
        "depth_mm": round(m.depth, 1),
        "height_mm": round(m.height, 1),
        "notes": m.notes,
        "sizes": m.sizes,
        "filaments": [{"filament": i + 1, "label": m.labels[i], "color": m.colors[i]}
                      for i in signs3d.used_colors(m)],
        # colori scelti dal generatore (es. presi dalla foto): l'interfaccia li mostra
        "colors": m.colors if m.auto_colors else None,
        "filename": signs3d.filename(body.kind, body.params),
        "edit_frame": m.edit_frame,
        "extra": m.extra,
    }


@app.post("/api/fdm/retro/model")
def fdm_retro_model(body: RetroIn) -> Response:
    try:
        m = _retro_build(body, preview=False)
        data = _retro_3mf(body, m)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(content=data, media_type="model/3mf", headers={
        "Content-Disposition": f'attachment; filename="{signs3d.filename(body.kind, body.params)}"'})


@app.post("/api/fdm/retro/job", status_code=202)
async def create_fdm_retro_job(body: RetroJobIn) -> dict:
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[body.machine_id]
    if machine.process != Process.FDM:
        raise HTTPException(status_code=404, detail=f"{machine.name} non e' una stampante FDM")
    try:
        m = await asyncio.to_thread(_retro_build, body, False)
        _retro_fits(body, m, machine)
        m, swaps = await asyncio.to_thread(_retro_swaps, body, m, machine)
        data = await asyncio.to_thread(_retro_3mf, body, m)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    overrides = await asyncio.to_thread(
        _with_presets, machine, ({"process_set": m.process_set} if m.process_set else None), None, body.filament_preset)
    # pause chieste dal pezzo (stampa sul tulle): stesso meccanismo dei cambi filamento
    swaps = list(swaps) + [{"z": pz["z"], "slot": 0, "message": pz["message"], "kind": "pausa"}
                           for pz in (getattr(m, "pauses", None) or [])]
    if swaps:
        overrides = dict(overrides or {}, swaps=swaps)
    if getattr(m, "bridges_only", False):
        overrides = dict(overrides or {}, bridges_only=True)
    job_id = uuid.uuid4().hex[:8]
    design_name = f"fdm_{job_id}_{signs3d.filename(body.kind, body.params)}"
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, data)
    job = Job(id=job_id, name=design_name, process=Process.FDM,
              design_file=str(dest), machine_id=body.machine_id,
              status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


# --------------------------------------------------------------------------
# Piatto con oggetti diversi (fdm/plate.py, 2026-12-06): idee di FabCompass
# e file STL/3MF dell'utente, disposti da soli sul piatto della stampante;
# quello che non ci sta va su un altro piatto.
#   POST /api/fdm/plate/upload  -> salva un file (id = hash), misure
#   POST /api/fdm/plate/preview -> piatti (vista dall'alto), colori, avvisi
#   POST /api/fdm/plate/model   -> 3MF di un piatto da scaricare
#   POST /api/fdm/plate/job     -> 202 job FDM di un piatto
# La posizione finale la sceglie OrcaSlicer (dispone sempre i 3MF senza
# piatto suo); noi decidiamo cosa va su ogni piatto: verificato anche con
# un piatto pieno (49 pezzi sulla U1, tutti dentro).

PLATE_DIR = DESIGNS_DIR / "piatto"
_PLATE_FILE_RE = re.compile(r"^[0-9a-f]{16}\.(stl|3mf|obj|ply)$")
PLATE_MAX_ITEMS = 30


class PlateItemIn(BaseModel):
    source: str = "idea"                  # "idea" | "file"
    kind: Optional[str] = None            # idea: tipo di signs3d
    params: Dict[str, Any] = {}
    colors: Optional[List[str]] = None
    multicolor: bool = True
    file_id: Optional[str] = None         # file: id da /api/fdm/plate/upload
    color: str = "#f2f2f2"
    label: Optional[str] = None
    copies: int = 1


class PlateIn(BaseModel):
    machine_id: str
    items: List[PlateItemIn]
    # colori uniti dall'utente (più colori che testine): "#da" -> "#a",
    # anche a catena (a -> b, b -> c)
    merge: Dict[str, str] = {}


class PlateJobIn(PlateIn):
    plate: int = 0
    filament_preset: Optional[str] = None
    # più colori che testine: l'utente ha scelto il cambio filamento con pausa
    color_change: bool = False


_PLATE_CACHE: "OrderedDict[str, Any]" = OrderedDict()


def _plate_item(spec: PlateItemIn):
    """Un oggetto del piatto (in cache: l'anteprima si rifà a ogni modifica)."""
    import dataclasses
    from .services.fdm import plate as fdm_plate
    if isinstance(spec.copies, bool) or not 1 <= int(spec.copies) <= MAX_COPIES:
        raise ValueError(f"Copie: scegli un numero da 1 a {MAX_COPIES}.")
    key = json.dumps(spec.model_dump(exclude={"copies"}), sort_keys=True, default=str)
    item = _PLATE_CACHE.get(key)
    if item is None:
        if spec.source == "file":
            fid = spec.file_id or ""
            if not _PLATE_FILE_RE.match(fid) or not (PLATE_DIR / fid).is_file():
                raise ValueError("File non trovato: caricalo di nuovo.")
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", spec.color or ""):
                raise ValueError("Colore non valido.")
            item = fdm_plate.from_file((PLATE_DIR / fid).read_bytes(), fid, spec.color)
            if spec.label:
                item.name = spec.label[:40]
        elif spec.source == "idea":
            if not spec.kind or spec.kind not in signs3d.KINDS:
                raise ValueError("Oggetto sconosciuto.")
            item = fdm_plate.from_idea(spec.kind, spec.params, spec.colors, spec.multicolor,
                                       label=(spec.label or None))
        else:
            raise ValueError("Tipo di oggetto sconosciuto.")
        _PLATE_CACHE[key] = item
        while len(_PLATE_CACHE) > 40:
            _PLATE_CACHE.popitem(last=False)
    else:
        _PLATE_CACHE.move_to_end(key)
    return dataclasses.replace(item, copies=int(spec.copies))


def _plate_build(body: PlateIn):
    """(oggetti, piatti, misure del piatto). ValueError col motivo."""
    from .services.fdm import plate as fdm_plate
    bx, by, bz = _split_bed(body.machine_id)
    if not body.items:
        raise ValueError("Aggiungi almeno un oggetto al piatto.")
    if len(body.items) > PLATE_MAX_ITEMS:
        raise ValueError(f"Al massimo {PLATE_MAX_ITEMS} oggetti diversi per volta.")
    items = [_plate_item(s) for s in body.items]
    to = _plate_merge_map(body.merge)
    if to:
        import dataclasses
        items = [dataclasses.replace(it, parts=[(n, to.get(c.lower(), c.lower()), v, f) for n, c, v, f in it.parts])
                 for it in items]
    for it in items:
        if it.bounds()[2] > bz:
            raise ValueError(f"«{it.name}» è alto {it.bounds()[2]:.0f} mm, la stampante arriva a "
                             f"{bz:.0f} mm: dividilo in pezzi con «Dividi un modello grande».")
    return items, fdm_plate.layout(items, (bx, by)), (bx, by)


def _plate_merge_map(merge: Dict[str, str]) -> Dict[str, str]:
    """Colori uniti dall'utente, risolti a catena (a -> b -> c diventa a -> c)."""
    ok = re.compile(r"#[0-9a-f]{6}")
    m = {}
    for a, b in (merge or {}).items():
        a, b = str(a).lower(), str(b).lower()
        if not ok.fullmatch(a) or not ok.fullmatch(b):
            raise ValueError("Colore da unire non valido.")
        if a != b:
            m[a] = b
    out = {}
    for a in m:
        b, seen = m[a], {a}
        while b in m and b not in seen:
            seen.add(b)
            b = m[b]
        if b != a:
            out[a] = b
    return out


def _plate_tools(machine) -> int:
    """Testine (o slot del cambio automatico) della stampante; 1 = nessun limite
    da controllare (stampante a un colore o slicer non trovato)."""
    info = _mixing_info(machine)
    return int(info.get("tools") or 1) if info.get("available") else 1


def _plate_color_plan(grp, pal, slots):
    """Più colori che testine: cambio filamento con pausa possibile? Ritorna
    (gruppi con le testine, colori delle testine, cambi) o ValueError col motivo."""
    from .services.fdm import color_swaps
    ranges = color_swaps.z_ranges([(m, verts) for _n, parts, _o in grp for _pn, m, verts, _t in parts])
    try:
        slot_of, sw = color_swaps.plan(ranges, slots)
    except ValueError:
        raise ValueError(
            f"Il cambio filamento con pausa non si può fare: {len(pal)} colori partono dalla stessa "
            f"altezza e la stampante ha {slots} testine. Unisci dei colori.") from None
    msgs = color_swaps.swap_messages(sw, {c: pal[c] for c in ranges})
    first: Dict[int, int] = {}
    for c in sorted(ranges, key=lambda c: ranges[c][0]):
        first.setdefault(slot_of[c], c)
    grp = [(n, [(pn, slot_of.get(m, 0), v, t) for pn, m, v, t in parts], o) for n, parts, o in grp]
    tool_colors = [pal[first[i]] for i in range(max(slot_of.values()) + 1)]
    return grp, tool_colors, [{"z": s["z"], "slot": s["slot"], "message": msg} for s, msg in zip(sw, msgs)]


def _plate_3mf(items, placed, machine=None, color_change: bool = False):
    """3MF di un piatto: (dati, impostazioni, solo ponti, cambi colore, avvisi).
    Più colori che testine: ValueError, a meno che l'utente abbia scelto il
    cambio filamento con pausa (e sia possibile)."""
    from .services.fdm import plate as fdm_plate
    used = [items[i] for i in sorted({p.item for p in placed})]
    settings, bridges, notes = fdm_plate.merged_settings(used)
    pal = fdm_plate.palette(used)
    grp = fdm_plate.groups(items, placed, pal)
    swaps: List[dict] = []
    if machine is not None and len(pal) > 1:
        slots = _plate_tools(machine)
        if 2 <= slots < len(pal):
            if not color_change:
                raise ValueError(f"Questo piatto ha {len(pal)} colori e la stampante {slots} testine: "
                                 "unisci dei colori oppure scegli il cambio filamento con pausa.")
            grp, pal, swaps = _plate_color_plan(grp, pal, slots)
    data = color_export.write_3mf_plate(grp, {i: c for i, c in enumerate(pal)})
    return data, settings, bridges, swaps, notes


@app.post("/api/fdm/plate/upload")
async def fdm_plate_upload(file: UploadFile = File(...)) -> dict:
    from .services.fdm import plate as fdm_plate
    name = Path(file.filename or "modello.stl").name
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ("stl", "3mf", "obj", "ply"):
        raise HTTPException(status_code=422, detail="Servono file STL, 3MF, OBJ o PLY.")
    data = await file.read(MAX_UPLOAD_MB * 1024 * 1024 + 1)
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"file troppo grande (max {MAX_UPLOAD_MB} MB)")
    try:
        item = await asyncio.to_thread(fdm_plate.from_file, data, name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    fid = f"{hashlib.sha256(data).hexdigest()[:16]}.{ext}"
    PLATE_DIR.mkdir(parents=True, exist_ok=True)
    if not (PLATE_DIR / fid).is_file():
        await asyncio.to_thread((PLATE_DIR / fid).write_bytes, data)
    w, d, h = item.bounds()
    return {"file_id": fid, "name": item.name, "width_mm": round(w, 1), "depth_mm": round(d, 1),
            "height_mm": round(h, 1)}


@app.post("/api/fdm/plate/preview")
async def fdm_plate_preview(body: PlateIn) -> dict:
    from .services.fdm import plate as fdm_plate

    def work():
        items, plates, bed = _plate_build(body)
        machine = MACHINES.get(body.machine_id)
        slots = _plate_tools(machine) if machine is not None else 1
        out = []
        for pl in plates:
            used = [items[i] for i in sorted({p.item for p in pl})]
            try:
                _s, _b, notes = fdm_plate.merged_settings(used)
                err = None
            except ValueError as exc:
                notes, err = [], str(exc)
            pal = fdm_plate.palette(used)
            # più colori che testine: si può fare con le pause? (l'utente sceglie)
            pause = None
            if 2 <= slots < len(pal):
                try:
                    _g, _c, sw = _plate_color_plan(fdm_plate.groups(items, pl, pal), pal, slots)
                    pause = {"possible": True, "pauses": len(sw), "messages": [s["message"] for s in sw]}
                except ValueError as exc:
                    pause = {"possible": False, "pauses": 0, "messages": [], "why": str(exc)}
            out.append({"png_b64": base64.b64encode(fdm_plate.plate_png(items, pl, bed)).decode("ascii"),
                        "pieces": len(pl),
                        "items": [{"index": i, "count": sum(p.item == i for p in pl)}
                                  for i in sorted({p.item for p in pl})],
                        "colors": pal, "notes": notes, "error": err,
                        "tools": slots, "pause": pause})
        return {"bed": list(bed), "plates": out, "tools": slots,
                "items": [{"name": it.name, "size_mm": [round(x, 1) for x in it.bounds()],
                           "colors": fdm_plate.palette([it])} for it in items]}

    try:
        return await asyncio.to_thread(work)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _plate_pick(body: PlateJobIn, machine=None):
    items, plates, _bed = _plate_build(body)
    if not 0 <= body.plate < len(plates):
        raise ValueError("Piatto inesistente: rifai l'anteprima.")
    return _plate_3mf(items, plates[body.plate], machine, body.color_change)


@app.post("/api/fdm/plate/model")
async def fdm_plate_model(body: PlateJobIn) -> Response:
    try:
        data, *_ = await asyncio.to_thread(_plate_pick, body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(content=data, media_type="model/3mf", headers={
        "Content-Disposition": f'attachment; filename="piatto_{body.plate + 1}.3mf"'})


@app.post("/api/fdm/plate/job", status_code=202)
async def create_fdm_plate_job(body: PlateJobIn) -> dict:
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[body.machine_id]
    if machine.process != Process.FDM:
        raise HTTPException(status_code=404, detail=f"{machine.name} non e' una stampante FDM")
    try:
        data, settings, bridges, swaps, _notes = await asyncio.to_thread(_plate_pick, body, machine)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    overrides = await asyncio.to_thread(
        _with_presets, machine, ({"process_set": settings} if settings else None), None, body.filament_preset)
    if swaps:
        overrides = dict(overrides or {}, swaps=swaps)
    if bridges:
        overrides = dict(overrides or {}, bridges_only=True)
    job_id = uuid.uuid4().hex[:8]
    design_name = f"fdm_{job_id}_piatto_{body.plate + 1}.3mf"
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, data)
    job = Job(id=job_id, name=design_name, process=Process.FDM,
              design_file=str(dest), machine_id=body.machine_id,
              status=JobStatus.DRAFT, created=_now())
    job.process_overrides = overrides
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


# ---------------------------------------------------------------------------
# Progetto su più stampanti (fdm/project_plates.py, 2027-01-01): i piatti di
# un .3mf (o un modello solo) preparati ognuno per la stampante scelta.
#   POST /api/fdm/project/open -> salva il file (id = hash), piatti e miniature
#   POST /api/fdm/project/job  -> 202 job FDM di un piatto su una stampante
# ---------------------------------------------------------------------------

PROJECT_DIR = DESIGNS_DIR / "progetti"
_PROJECT_FILE_RE = re.compile(r"^[0-9a-f]{16}\.(stl|3mf|obj|ply)$")
PROJECT_MAX_AGE_DAYS = 60


class ProjectJobIn(BaseModel):
    file_id: str
    name: str = "progetto"
    plate: int = 1
    machine_id: str
    filament_preset: Optional[str] = None
    supports: Optional[str] = None
    support_type: Optional[str] = None
    # piatto a più colori su una stampante che non li ha: tutto in uno
    one_color: bool = False


def _project_prune(keep: str) -> None:
    """I progetti non più usati da tempo (i lavori hanno la loro copia)."""
    limit = time.time() - PROJECT_MAX_AGE_DAYS * 86400
    for f in PROJECT_DIR.iterdir():
        try:
            if _PROJECT_FILE_RE.match(f.name) and f.name != keep and f.stat().st_mtime < limit:
                f.unlink()
        except OSError:
            continue


def _single_plate(path: Path, name: str) -> List[dict]:
    """Un STL/OBJ/PLY come progetto con un piatto solo."""
    from .services.fdm import plate as fdm_plate
    from .services.fdm import project_plates
    item = fdm_plate.from_file(path.read_bytes(), path.name)
    size = [round(v, 1) for v in item.bounds()]
    png = None
    try:
        png = project_plates._draw([(v[f], c) for _n, c, v, f in item.parts])
    except Exception:  # noqa: BLE001 - senza miniatura si va avanti
        log.warning("miniatura del modello non riuscita", exc_info=True)
    return [{"id": 1, "name": "", "objects": [{"name": Path(name).stem, "count": 1}], "size_mm": size,
             "biggest_mm": size[:2], "filaments": [{"n": 1, "color": "#F2F2F2", "type": ""}], "png": png,
             "lost": []}]


@app.post("/api/fdm/project/open")
async def fdm_project_open(file: UploadFile = File(...)) -> dict:
    from .services.fdm import project_plates
    name = Path(file.filename or "progetto.3mf").name
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in ("stl", "3mf", "obj", "ply"):
        raise HTTPException(status_code=422, detail="Servono file STL, 3MF, OBJ o PLY.")
    PROJECT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = PROJECT_DIR / f"arrivo_{uuid.uuid4().hex}.{ext}"

    def work() -> dict:
        _stream_upload(file.file, tmp)
        h = hashlib.sha256()
        with open(tmp, "rb") as fh:
            for chunk in iter(lambda: fh.read(_UPLOAD_CHUNK), b""):
                h.update(chunk)
        fid = f"{h.hexdigest()[:16]}.{ext}"
        rows = project_plates.plates(tmp) if ext == "3mf" else _single_plate(tmp, name)
        info = fdm_slicer.project_printer(tmp) if ext == "3mf" else {}
        os.replace(tmp, PROJECT_DIR / fid)
        _project_prune(fid)
        for r in rows:
            png = r.pop("png")
            r["png_b64"] = base64.b64encode(png).decode("ascii") if png else None
        return {"file_id": fid, "name": name, "plates": rows,
                "printer": info.get("printer_model") or info.get("printer_settings_id"),
                "machine_id": _match_fdm_machine(info) if info else None}

    try:
        return await asyncio.to_thread(work)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        tmp.unlink(missing_ok=True)


@app.post("/api/fdm/project/job", status_code=202)
async def create_fdm_project_job(body: ProjectJobIn) -> dict:
    from .services.fdm import project_plates
    machine = _fdm_machine_or_404(body.machine_id)
    src = PROJECT_DIR / body.file_id
    if not _PROJECT_FILE_RE.match(body.file_id) or not src.is_file():
        raise HTTPException(status_code=404, detail="Il progetto non c'è più: aprilo di nuovo.")
    overrides = _process_overrides(body.supports, body.support_type)
    overrides = await asyncio.to_thread(_with_presets, machine, overrides, None, body.filament_preset)
    is_3mf = src.suffix == ".3mf"

    def work() -> bytes:
        if not is_3mf:
            return src.read_bytes()
        data = project_plates.extract(src, body.plate, body.one_color)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            n = len(json.loads(z.read(project_plates.PROJECT_CFG))["filament_colour"])
        info = _mixing_info(machine)
        tools = int(info.get("tools") or 0)     # 0 = non si sa: decide lo slicer
        if tools and n > tools:
            raise ValueError(f"Questo piatto ha {n} colori e {machine.name} ne gestisce {tools}: scegli un'altra "
                             "stampante oppure stampalo in un colore solo.")
        return data

    try:
        data = await asyncio.to_thread(work)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    os.utime(src)       # ancora in uso: non va fra quelli da togliere
    job_id = uuid.uuid4().hex[:8]
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", Path(body.name).stem)[:80].strip(" .") or "progetto"
    design_name = f"fdm_{job_id}_{stem}{f'_piatto_{body.plate}' if is_3mf else ''}{src.suffix}"
    dest = DESIGNS_DIR / design_name
    await asyncio.to_thread(dest.write_bytes, data)
    job = Job(id=job_id, name=design_name, process=Process.FDM, design_file=str(dest),
              machine_id=body.machine_id, status=JobStatus.DRAFT, created=_now(), process_overrides=overrides)
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)
    return payload


class PhotoPaletteIn(BaseModel):
    image_b64: str
    colors: int = 4
    spoolman: bool = False


@app.post("/api/fdm/photo/palette")
async def fdm_photo_palette(body: PhotoPaletteIn) -> dict:
    """Mosaico: i colori che riproducono meglio la foto (k-means) e, con
    spoolman=true, la combinazione delle bobine di Spoolman con l'errore
    minore. error = Delta E medio (sotto 10 e' buono). Sempre 200 per
    Spoolman non configurato (configured false); 422 per foto/numero."""
    if not 2 <= body.colors <= 6:
        raise HTTPException(status_code=422, detail="Da 2 a 6 colori.")
    try:
        img = photo3d.load_image_rgb(_photo_image(PhotoParamsIn(image_b64=body.image_b64)))
        pal = await asyncio.to_thread(photo_color.kmeans_palette, img, body.colors)
        out: dict = {"colors": pal, "error": round(photo_color.palette_error(img, pal), 1)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not body.spoolman:
        return out
    # bobine di FabCompass (2026-11-22; Spoolman, se collegato, sincronizzato prima)
    await spools_svc.sync()
    spools = [s for s in spools_svc.list_spools() if s.get("color")]
    if not spools:
        return {**out, "configured": False, "suggestion": []}
    sug, err = await asyncio.to_thread(photo_color.suggest_mosaic, img, spools, body.colors)
    return {**out, "configured": True, "suggestion": sug, "suggestion_error": err}


@app.get("/api/fdm/photo/suggest")
async def fdm_photo_suggest(mode: str = "litofania", colors: int = 2,
                            grams: Optional[str] = None) -> dict:
    """Bobine consigliate per la foto, prese da Spoolman: litofania -> la
    piu' vicina al bianco; strati -> `colors` bobine dalla piu' scura alla
    piu' chiara. grams: grammi necessari (uno, o uno per colore separati
    da virgola) per segnalare le bobine che non bastano. Sempre 200:
    configured false se Spoolman non e' impostato, error se non risponde."""
    if mode not in PHOTO_MODES:
        raise HTTPException(status_code=422, detail="mode: litofania, strati, colori, mosaico o cmy")
    if not 2 <= colors <= 4:
        raise HTTPException(status_code=422, detail="colors tra 2 e 4")
    need: List[float] = []
    for g in (grams or "").split(","):
        try:
            need.append(float(g))
        except ValueError:
            pass
    await spools_svc.sync()
    spools = [s for s in spools_svc.list_spools() if s.get("color")]
    if not spools:
        return {"configured": False, "suggestion": []}
    if mode == "litofania":
        sug = photo3d.suggest_litho(spools, need[0] if need else None)
    elif mode in ("colori", "cmy"):
        sug = photo3d.suggest_cmyw(spools, need if len(need) == 4 else None)
    else:
        sug = photo3d.suggest_layered(spools, colors, need if len(need) == colors else None)
    return {"configured": True, "suggestion": sug, "spools": len(spools)}


# ---------------------------------------------------------------------------
# Generatore G-code nativo FDM (fullcontrol_gcode, 2026-11-06): anteprima
# del G-code completo per forme semplici (cubo/cilindro) dai parametri del
# dataclass GenParams. Strumento generatore/preview: NON crea job (l'utente
# scarica il .gcode e, se vuole un job macchina, lo importa col flusso
# esistente di import).
# POST /api/fdm/gcodegen/preview: 200 con {gcode (testo G-code completo),
# lines (numero righe), layers (round(z/layer)), x_range/y_range/z_range
# [min, max] parse delle posizioni G0/G1, filename}. FullControl emette solo
# gli assi che cambiano nelle righe G0/G1 (i valori assenti ereditano la
# riga precedente): le posizioni vanno ricostruite cumulativamente.
# ValueError di build_gcode (shape non permessa, misure/velocita' non
# positive, layer > z, inset >= x/2) -> 422 col motivo (mai 500).
# ---------------------------------------------------------------------------


class GcodegenParamsIn(BaseModel):
    """Parametri dell'anteprima (contratto GenParams di fullcontrol_gcode):
    ogni campo opzionale assente/None -> default del dataclass (cubo
    20x20x20, layer 0.2, inset 1.0, infill_spacing 0.4, infill_angle 45,
    print_speed 1000, travel_speed 3000, hotend 210, bed 60)."""
    shape: Optional[str] = None
    x: Optional[float] = None
    y: Optional[float] = None
    z: Optional[float] = None
    layer: Optional[float] = None
    inset: Optional[float] = None
    infill_spacing: Optional[float] = None
    infill_angle: Optional[float] = None
    print_speed: Optional[float] = None
    travel_speed: Optional[float] = None
    hotend: Optional[float] = None
    bed: Optional[float] = None
    # stampante FDM: pezzo centrato sul suo piatto + controllo ingombro
    machine_id: Optional[str] = None


# Assi delle righe G0/G1: FullControl emette solo gli assi che cambiano
# (gli assenti ereditano il valore della riga precedente), quindi le
# posizioni vanno ricostruite cumulativamente (stesso pattern di
# tests/test_fdm_fullcontrol.py).
_RE_ASSE_GCODE = re.compile(r"([XYZ])([-+]?\d+(?:\.\d+)?)")


def _gcodegen_params(body: GcodegenParamsIn) -> fullcontrol_gcode.GenParams:
    """GenParams dal body: i campi assenti (None) lasciano i default del
    dataclass (stesso pattern di _coaster_params)."""
    kwargs: dict = {}
    for nome in ("shape", "x", "y", "z", "layer", "inset",
                 "infill_spacing", "infill_angle", "print_speed",
                 "travel_speed", "hotend", "bed"):
        val = getattr(body, nome)
        if val is not None:
            kwargs[nome] = val
    if body.machine_id:
        m = MACHINES.get(body.machine_id)
        if m is None or m.process != Process.FDM:
            raise ValueError("stampante non trovata: " + body.machine_id)
        bed = m.bed or {}
        for k in ("x", "y", "z"):
            if bed.get(k):
                kwargs["bed_" + k] = float(bed[k])
    return fullcontrol_gcode.GenParams(**kwargs)


def _gcodegen_rangi(gcode: str) -> dict:
    """x_range/y_range/z_range [min, max] dalle posizioni G0/G1,
    ricostruite cumulativamente (gli assi assenti ereditano la riga
    precedente). ValueError se non trova righe G0/G1."""
    x = y = z = 0.0
    seen_xy = False
    xs: list = []
    ys: list = []
    zs: list = []
    for riga in gcode.splitlines():
        tok = riga.split()
        if not tok or tok[0] not in ("G0", "G1"):
            continue
        for m in _RE_ASSE_GCODE.finditer(riga):
            if m.group(1) == "X":
                x = float(m.group(2))
            elif m.group(1) == "Y":
                y = float(m.group(2))
            else:
                z = float(m.group(2))
        if not seen_xy and re.search(r"\bX", riga) and re.search(r"\bY", riga):
            seen_xy = True
        if not seen_xy:
            continue   # movimenti solo-Z dell'avvio: X/Y ancora ignoti
        xs.append(x)
        ys.append(y)
        zs.append(z)
    if not xs:
        raise ValueError("G-code generato senza righe G0/G1")
    return {
        "x_range": [round(min(xs), 3), round(max(xs), 3)],
        "y_range": [round(min(ys), 3), round(max(ys), 3)],
        "z_range": [round(min(zs), 3), round(max(zs), 3)],
    }


@app.post("/api/fdm/gcodegen/preview")
def fdm_gcodegen_preview(body: GcodegenParamsIn) -> dict:
    """Anteprima del G-code nativo completo (generatore, NON crea job):
    testo G-code + numero righe + numero layer + range XYZ (parse delle
    posizioni G0/G1) + filename. L'utente scarica il .gcode e, se vuole un
    job macchina, lo importa col flusso esistente. ValueError di
    build_gcode (shape non permessa, misure/velocita' non positive,
    layer > z, inset >= x/2) -> 422 col motivo (mai 500)."""
    try:
        p = _gcodegen_params(body)
        gcode = fullcontrol_gcode.build_gcode(p)
        rangi = _gcodegen_rangi(gcode)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "gcode": gcode,
        "lines": len(gcode.splitlines()),
        "layers": round(p.z / p.layer),
        **rangi,
        "filename": "gcodegen_{}_{}x{}x{}.gcode".format(
            p.shape, format(p.x, "g"), format(p.y, "g"), format(p.z, "g")),
    }


# ---------------------------------------------------------------------------
# Bump mesh (fdm/bumpmesh, 2026-11-06): mesh STL ASCII/binary o OBJ in byte
# -> STL ASCII in rilievo (texture griglia/scacchi/punti, proiezione
# planar/triplanar). Strumento generatore/preview: NON crea job (l'utente
# scarica l'STL e, se vuole un job macchina, la importa col flusso
# esistente di import).
# POST /api/fdm/bump/preview: multipart (campo "file" = STL ASCII/binary o
# OBJ + campi form texture/height/scale/projection, tutti opzionali col
# default del dataclass BumpParams) -> 200 con {stl_b64 (STL ASCII in
# rilievo in base64), vertices (vertici della mesh caricata), triangles
# (triangoli della mesh caricata), filename bump_<texture>_<modelbasename>.stl}.
# File assente (422 di FastAPI) o vuoto, ValueError di build_bumped_stl
# (formato sconosciuto/corrotto, texture/projection non ammesse,
# height/scale <= 0, mesh vuota) -> 422 col motivo (mai 500).
# ---------------------------------------------------------------------------


def _bump_params(texture: Optional[str], height: Optional[str],
                 scale: Optional[str],
                 projection: Optional[str]) -> bumpmesh.BumpParams:
    """BumpParams dai campi del form: i campi assenti (None) lasciano i
    default del dataclass (texture griglia, height 1.0, scale 0.02,
    projection triplanar). height/scale arrivano come stringhe del form e
    vengono convertite a float: una conversione non valida -> ValueError
    col motivo (l'endpoint lo traduce in 422, mai 500)."""
    kwargs: dict = {}
    if texture is not None:
        kwargs["texture"] = str(texture)
    if projection is not None:
        kwargs["projection"] = str(projection)
    if height is not None:
        kwargs["height"] = float(height)
    if scale is not None:
        kwargs["scale"] = float(scale)
    return bumpmesh.BumpParams(**kwargs)


@app.post("/api/fdm/bump/preview")
async def fdm_bump_preview(
    file: UploadFile = File(...),
    texture: Optional[str] = Form(None),
    height: Optional[str] = Form(None),
    scale: Optional[str] = Form(None),
    projection: Optional[str] = Form(None),
) -> dict:
    """Anteprima del bump mesh: STL ASCII in rilievo in base64 + conteggi
    dei vertici/triangoli della mesh caricata + filename. Strumento
    generatore/preview: NON crea job (l'STL scaricata si importa col flusso
    esistente di import per diventare job macchina). File assente -> 422
    (campo obbligatorio di FastAPI), file vuoto o ValueError di
    build_bumped_stl (formato sconosciuto/corrotto, texture/projection non
    ammesse, height/scale <= 0, mesh vuota) -> 422 col motivo (mai 500)."""
    data = await file.read()
    if not data:
        raise HTTPException(
            status_code=422, detail="file vuoto: nessun mesh da leggere")
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail=f"file troppo grande (max {MAX_UPLOAD_MB} MB)")
    try:
        p = _bump_params(texture, height, scale, projection)
        stl = bumpmesh.build_bumped_stl(data, p)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # conteggi del RISULTATO (suddiviso), non del modello caricato
    ntri = stl.count("facet normal")
    stem = Path(file.filename or "model.stl").stem or "model"
    return {
        "stl_b64": base64.b64encode(stl.encode("utf-8")).decode("ascii"),
        "vertices": ntri * 3,
        "triangles": ntri,
        "filename": f"bump_{p.texture}_{stem}.stl",
    }


# ---------------------------------------------------------------------------
# Import progetto (wave 1A): file + metadati "Makerables" -> job del
# processo della macchina scelta (POST /api/imports/prepare, multipart).
#
# I file arrivano nel campo "files":
# - il file PRIMARIO (priorita' di estensione, case-insensitive:
#   cnc|laser .nc > .gcode > .tap > .mpg > .dxf; fdm .3mf > .stl > .obj >
#   .ply) diventa il design del job;
# - gli altri restano ALLEGATI: i percorsi assoluti vivono nel dict privato
#   _IMPORT_ATTACHMENTS (mai esposto dalle API: il payload job pubblica
#   solo nome/dimensione/indice) e si scaricano con
#   GET /api/imports/{job_id}/attachments/{index}.
#
# Esiti:
# - cnc|laser + NC (.nc/.gcode/.tap/.mpg): preview dry-run da parse_nc ->
#   201, job READY (gcode_path = design file, lo stesso file NC);
# - cnc|laser + DXF: la pipeline esistente (stesso flusso di
#   create_cnc_job/create_laser_job) -> 201, job READY;
# - fdm: stesso flusso di create_fdm_job -> 202, job DRAFT + worker in
#   background (_run_fdm_job tocca solo gcode_path/preview/status/error:
#   i metadati impostati qui restano intatti).
# ---------------------------------------------------------------------------


# Percorsi assoluti degli allegati per job: PRIVATO (i path non escono mai
# dai payload JSON; GET /api/imports/{job_id}/attachments/{index} li usa
# internamente per la FileResponse).
_IMPORT_ATTACHMENTS: dict[str, list[Path]] = {}

# Priorita' delle estensioni (case-insensitive) per la scelta del file
# primario, per processo.
_PRIMARY_EXT: dict[str, tuple] = {
    Process.CNC.value: (".nc", ".gcode", ".cnc", ".tap", ".mpg", ".dxf"),
    Process.LASER.value: (".nc", ".gcode", ".cnc", ".tap", ".mpg", ".dxf"),
    Process.FDM.value: (".3mf", ".stl", ".obj", ".ply"),
}

# Estensioni NC (G-code grezzo): il file primario resta il G-code del job.
# .cnc = G-code grezzo (siti/MakeItReal), stesso percorso di .nc.
_NC_EXT = (".nc", ".gcode", ".cnc", ".tap", ".mpg")


def _unique_upload_name(filename: Optional[str], index: int, used: set) -> str:
    """Nome sicuro (solo basename) per i file caricati; in caso di collisione
    nello stesso upload aggiunge un suffisso prima dell'estensione."""
    base = Path(filename or f"file_{index:02d}").name
    stem, suffix = Path(base).stem, Path(base).suffix
    name = base
    k = 1
    while name.lower() in used:
        k += 1
        name = f"{stem}_{k}{suffix}"
    used.add(name.lower())
    return name


def _select_primary(names: list, process: Process) -> Optional[int]:
    """Indice del file primario: prima estensione in prioritaria, poi ordine
    di upload; None se nessun file e' riconosciuto."""
    for ext in _PRIMARY_EXT.get(process.value, ()):
        for i, n in enumerate(names):
            if n.lower().endswith(ext):
                return i
    return None


def _build_source(source_url, title, author, license, tags) -> Optional[dict]:
    """Metadati "fonte" (makerables): url/title/author/license vuoti omessi,
    tags da csv (strip, vuoti rimossi), imported_at in ISO8601; None se
    nessun campo e' presente."""
    src: dict = {}
    for key, val in (("url", source_url), ("title", title),
                     ("author", author), ("license", license)):
        v = (val or "").strip()
        if v:
            src[key] = v
    tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()]
    if not (src or tag_list):
        return None
    src["tags"] = tag_list
    src["imported_at"] = _now()
    return src


def _build_notes(instructions, finishing) -> Optional[dict]:
    """Note del progetto (istruzioni + finitura); None se entrambe vuote."""
    notes: dict = {}
    for key, val in (("instructions", instructions), ("finishing", finishing)):
        v = (val or "").strip()
        if v:
            notes[key] = v
    return notes or None


def _bbox_tuple(dims) -> Optional[tuple]:
    """Normalizza il bbox in (w, d, h): accetta (w,d,h) oppure
    {"width_mm","depth_mm","height_mm"}; None se non derivabile."""
    if isinstance(dims, dict):
        try:
            return (float(dims["width_mm"]), float(dims["depth_mm"]),
                    float(dims["height_mm"]))
        except (KeyError, TypeError, ValueError):
            return None
    try:
        w, d, h = dims
        return (float(w), float(d), float(h))
    except (TypeError, ValueError):
        return None


def _bbox_from_preview(preview: dict) -> Optional[tuple]:
    """Dimensioni da una preview di pipeline (import DXF): la pipeline
    CNC/laser oggi NON espone il bbox (nei paths ci sono solo i punti),
    quindi in pratica ritorna None; se un campo "bbox" comparira' sara'
    usato (contratto wave 1A: da dxf le dimensioni non sono derivabili)."""
    return _bbox_tuple((preview or {}).get("bbox"))


def _build_dimensions(bbox, machine: MachineProfile) -> Optional[dict]:
    """{width_mm, depth_mm, height_mm, fits_bed, bed} da bbox (w,d,h) + bed
    della macchina. Regola fits_bed: width<=bed.x E depth<=bed.y E
    (bed.z<=0 O height<=bed.z) - i bed laser (z=0) non hanno vincolo in Z."""
    if not bbox:
        return None
    bed = machine.bed or {}
    bx = float(bed.get("x", 0.0) or 0.0)
    by = float(bed.get("y", 0.0) or 0.0)
    bz = float(bed.get("z", 0.0) or 0.0)
    width, depth, height = bbox
    fits = (width <= bx) and (depth <= by) and (bz <= 0 or height <= bz)
    return {
        "width_mm": round(width, 3),
        "depth_mm": round(depth, 3),
        "height_mm": round(height, 3),
        "fits_bed": fits,
        "bed": {"x": bed.get("x"), "y": bed.get("y"), "z": bed.get("z")},
    }


def _tools_from_preview(preview: dict) -> Optional[List[str]]:
    """Utensili (valori "tool") in ordine di apparizione nei paths della
    pipeline; None se non derivabili."""
    tools: List[str] = []
    for p in (preview or {}).get("paths", []):
        t = p.get("tool")
        if t and t not in tools:
            tools.append(t)
    return tools or None


@app.post("/api/imports/prepare", status_code=201)
async def import_prepare(
    machine_id: str = Form(...),
    source_url: Optional[str] = Form(None),
    title: Optional[str] = Form(None),
    author: Optional[str] = Form(None),
    license: Optional[str] = Form(None),
    tags: Optional[str] = Form(None),
    instructions: Optional[str] = Form(None),
    finishing: Optional[str] = Form(None),
    operations: Optional[str] = Form(None),
    files: Optional[List[UploadFile]] = File(None),
    supports: Optional[str] = Query(None),
) -> dict:
    """Import progetto: streama i file in DESIGNS_DIR/imp_<job_id>/, sceglie
    il file primario per estensione e crea il job del processo della
    macchina (cnc|laser: 201 job READY; fdm: 202 job DRAFT + worker).
    ?supports=on|off|auto (solo macchine FDM, cnc/laser ignorano):
    process_overrides sul job FDM (422 se il valore non e' on|off|auto).
    Errori: 400 (nessun file / nessun primario riconosciuto), 404 macchina
    ignota, 413 upload sopra MAX_UPLOAD_MB, 422 toolpath fallito (stesso
    comportamento dei POST esistenti)."""
    if not files:
        raise HTTPException(
            status_code=400, detail="Almeno un file e' richiesto (campo 'files')"
        )
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[machine_id]
    process = machine.process
    # Supporti FDM (query ?supports): validati solo per le macchine FDM,
    # cnc/laser ignorano il parametro (contratto client wave F1).
    overrides = (_process_overrides(supports)
                 if process == Process.FDM else None)

    job_id = uuid.uuid4().hex[:8]
    imp_dir = DESIGNS_DIR / f"imp_{job_id}"
    imp_dir.mkdir(parents=True, exist_ok=True)

    # Tutti i file streamati (1MB chunks, cap MAX_UPLOAD_MB) nella cartella
    # del job, con nomi univoci (anti-sovrascrittura tra upload uguali).
    used: set = set()
    dests: List[tuple] = []  # (nome, path) in ordine di upload
    for i, up in enumerate(files):
        name = _unique_upload_name(up.filename, i, used)
        dest = imp_dir / name
        await asyncio.to_thread(_stream_upload, up.file, dest)
        dests.append((name, dest))

    names = [n for n, _ in dests]
    primary_i = _select_primary(names, process)
    if primary_i is None:
        shutil.rmtree(imp_dir, ignore_errors=True)
        exts = ", ".join(_PRIMARY_EXT.get(process.value, ()))
        raise HTTPException(
            status_code=400,
            detail=(f"Nessun file primario riconosciuto per il processo "
                    f"'{process.value}': estensioni accettate: {exts}"),
        )

    primary_name, primary = dests[primary_i]
    non_primary = [d for i, d in enumerate(dests) if i != primary_i]
    _IMPORT_ATTACHMENTS[job_id] = [path for _, path in non_primary]
    attachments = [
        {"name": n, "size": p.stat().st_size, "index": i}
        for i, (n, p) in enumerate(non_primary)
    ]

    source = _build_source(source_url, title, author, license, tags)
    notes = _build_notes(instructions, finishing)
    job_name = (title or "").strip() or primary_name
    primary_ext = Path(primary_name).suffix.lower()

    # --- cnc|laser + NC: preview dry-run da parse_nc, job READY ---
    if process in (Process.CNC, Process.LASER) and primary_ext in _NC_EXT:
        is_laser = process == Process.LASER
        parsed = await asyncio.to_thread(parse_nc, primary, is_laser)
        parsed["machine_id"] = machine_id
        job = Job(
            id=job_id,
            name=job_name,
            process=process,
            design_file=str(primary),
            machine_id=machine_id,
            status=JobStatus.READY,
            created=_now(),
            gcode_path=str(primary),
            preview=parsed,
            source=source,
            notes=notes,
            dimensions=_build_dimensions(_bbox_tuple(parsed.get("dimensions")), machine),
            tools=parsed.get("tools") or None,
            attachments=attachments or None,
        )
        _JOBS[job_id] = job
        _prune_jobs()
        return _job_payload(job)

    # --- cnc|laser + DXF: pipeline esistente (stesso flusso dei POST) ---
    if process in (Process.CNC, Process.LASER):
        if process == Process.LASER:
            default_ops = "engrave_2d,profile"
            tool_id = _default_laser_tool(machine)
            fallback_op = OperationType.ENGRAVE_2D
        else:
            default_ops = "profile"
            tool_id = _default_tool(machine)
            fallback_op = OperationType.PROFILE
        op_specs = [o.strip() for o in (operations or default_ops).split(",")
                    if o.strip()]
        ops = [Operation(type=OperationType(o), tool_id=tool_id) for o in op_specs] \
            or [Operation(type=fallback_op, tool_id=tool_id)]
        job = Job(
            id=job_id,
            name=job_name,
            process=process,
            design_file=str(primary),
            machine_id=machine_id,
            operations=ops,
            status=JobStatus.DRAFT,
            created=_now(),
        )
        _JOBS[job_id] = job
        _prune_jobs()
        gen = laser_pipeline.generate if process == Process.LASER else cnc_pipeline.generate
        try:
            result = await asyncio.to_thread(gen, primary, machine, ops, TOOLS)
        except Exception as exc:
            job.status = JobStatus.FAILED
            raise HTTPException(status_code=422, detail=f"toolpath failed: {exc}") from exc
        gcode_file = GCODE_DIR / f"{job_id}.nc"
        gcode_file.write_text(result["gcode"], encoding="utf-8")
        job.gcode_path = str(gcode_file)
        job.preview = result["preview"]
        job.status = JobStatus.READY
        job.source = source
        job.notes = notes
        job.dimensions = _build_dimensions(_bbox_from_preview(result["preview"]), machine)
        job.tools = _tools_from_preview(result["preview"])
        job.attachments = attachments or None
        return _job_payload(job)

    # --- fdm: 202 + worker in background (stesso flusso di create_fdm_job) ---
    bbox = await asyncio.to_thread(stl_bbox, primary) if primary_ext == ".stl" else None
    job = Job(
        id=job_id,
        name=job_name,
        process=Process.FDM,
        design_file=str(primary),
        machine_id=machine_id,
        status=JobStatus.DRAFT,
        created=_now(),
        source=source,
        notes=notes,
        dimensions=_build_dimensions(_bbox_tuple(bbox), machine),
        tools=None,
        attachments=attachments or None,
        process_overrides=overrides,
    )
    _JOBS[job_id] = job
    _prune_jobs()
    # Il worker (stesso _run_fdm_job) tocca solo gcode_path/preview/status/
    # error: i metadati impostati qui sopra restano intatti.
    asyncio.create_task(_run_fdm_job(job_id, primary, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)  # draft: nessun campo error/preview nel body 202
    return JSONResponse(content=payload, status_code=202)


@app.get("/api/imports/{job_id}/attachments/{index}")
def get_import_attachment(job_id: str, index: int) -> FileResponse:
    """Scarica un allegato dell'import (nome originale + media type
    dall'estensione). 400 per indice negativo; 404 per job ignoto o indice
    fuori range. I percorsi restano nel dict privato del modulo."""
    if index < 0:
        raise HTTPException(status_code=400, detail="indice allegato non valido")
    paths = _IMPORT_ATTACHMENTS.get(job_id)
    if not paths or index >= len(paths):
        raise HTTPException(status_code=404, detail="allegato non trovato")
    p = paths[index]
    if not p.is_file():
        raise HTTPException(status_code=404, detail="allegato non disponibile")
    # Nome originale: dal job se ancora presente, altrimenti dal file.
    name = p.name
    job = _JOBS.get(job_id)
    if job and job.attachments and index < len(job.attachments):
        name = job.attachments[index].get("name") or p.name
    media = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return FileResponse(p, filename=name, media_type=media)

# ---------------------------------------------------------------------------
# Sites (wave F): ricerca combinata Snapmaker Space + MakerOnline +
# Thingiverse + SVGRepo e load
# diretto in macchina. I job creati dal load seguono la STESSA pipeline di
# /api/imports/prepare (staging DESIGNS_DIR/imp_<job_id>/, metadati
# source/notes/dimensions/tools); la sorgente resta identificabile in notes
# ("Cercato da <source>: <title>"): job.source e' il dict metadati della
# stessa forma di /api/imports/prepare (url/title/author/license/tags/
# imported_at), non una stringa.
# ---------------------------------------------------------------------------

# Sorgenti note: id -> adapter (search/detail/download_url uniforme).
_SITE_ADAPTERS: dict[str, object] = {
    "snapmaker": sites_snapmaker,
    "makeronline": sites_makeronline,
    "thingiverse": sites_thingiverse,
    "svgrepo": sites_svgrepo,
    "wikimedia": sites_wikimedia,
    "makerworld": sites_makerworld,
    "vinish": sites_vinish,
}

# Nome display per sorgente (messaggi assistiti, es. 401 download).
_SITE_DISPLAY: dict[str, str] = {
    "snapmaker": "Snapmaker",
    "makeronline": "MakerOnline",
    "thingiverse": "Thingiverse",
    "svgrepo": "SVGRepo",
    "wikimedia": "Wikimedia Commons",
    "makerworld": "MakerWorld",
    "vinish": "vinish.dev",
}

# Priorita' file per il load (primario implicito se body.file_id e'
# assente): come /api/imports/prepare, ma .cnc tra .mpg e .dxf e .svg
# dopo .dxf per cnc/laser (fonti vettoriali SVGRepo/Thingiverse); i
# siti espone l'estensione reale nel nome file.
_SITES_LOAD_EXT: dict[str, tuple] = {
    Process.CNC.value: (".nc", ".gcode", ".tap", ".mpg", ".cnc", ".dxf", ".svg"),
    Process.LASER.value: (".nc", ".gcode", ".tap", ".mpg", ".cnc", ".dxf", ".svg"),
    Process.FDM.value: (".3mf", ".stl", ".obj", ".ply"),
}


class _SiteLoadBody(BaseModel):
    """Body di POST /api/sites/{source}/{id}/load: macchina + (opzionale)
    file_id del progetto da scaricare; operations e' usato solo per i file
    DXF di cnc/laser; supports (on|off|auto) solo per macchine FDM
    (cnc/laser ignorano il campo): process_overrides sul job FDM."""
    machine_id: str
    file_id: Optional[str] = None
    operations: Optional[str] = None
    supports: Optional[str] = None


def _site_detail_error(source: str, exc: Exception) -> HTTPException:
    """Traduce un errore di adapter.detail nel contratto HTTP: ValueError ->
    422 (id non valido per la sorgente); SiteError 404 -> 404 (progetto
    inesistente); qualsiasi altro errore -> 502 (detail dell'errore)."""
    if isinstance(exc, ValueError):
        return HTTPException(
            status_code=422, detail=f"id non valido per {source}"
        )
    if isinstance(exc, SiteError):
        if exc.status == 404:
            return HTTPException(status_code=404, detail=exc.detail)
        return HTTPException(status_code=502, detail=exc.detail)
    return HTTPException(status_code=502, detail=f"errore {source}: {exc}")


# ---------------------------------------------------------------------------
# Account portali: credenziali PERSONALI dell'utente (chiave Thingiverse,
# token MakerOnline) inserite dalla pagina guidata "Account portali".
# Mai restituite in chiaro: solo stato, provenienza e versione mascherata.
# ---------------------------------------------------------------------------


class _CredentialBody(BaseModel):
    value: Optional[str] = None


_CRED_VERIFY = {
    "thingiverse_key": lambda v: sites_thingiverse.verify_key(v),
    "makeronline_token": lambda v: sites_makeronline.verify_token(v),
    "makerworld_token": lambda v: sites_makerworld.verify_token(v),
}


def _cred_status(name: str) -> dict:
    value = creds.get(name)
    return {
        "name": name,
        "configured": bool(value),
        "source": creds.source(name),          # "app" | "env" | None
        "masked": creds.mask(value) if value else None,
        # token JWT (MakerOnline): scadenza per avvisare prima che smetta di andare
        **(creds.expiry_info(value) if value else {}),
    }


def _cred_name(name: str) -> str:
    if name not in creds.CREDENTIALS:
        raise HTTPException(status_code=404, detail="credenziale sconosciuta")
    return name


@app.get("/api/credentials")
def list_credentials() -> dict:
    return {"credentials": [_cred_status(n) for n in creds.CREDENTIALS]}


@app.post("/api/credentials/{name}")
def save_credential(name: str, body: _CredentialBody) -> dict:
    """Salva la credenziale (value vuoto = rimuove quella salvata
    dall'app; resta l'eventuale variabile d'ambiente)."""
    creds.save(_cred_name(name), body.value or "")
    return _cred_status(name)


@app.post("/api/credentials/{name}/test")
async def test_credential(name: str, body: _CredentialBody) -> dict:
    """Verifica la credenziale sul servizio reale (value del body, o
    quella gia' salvata se assente). Sempre 200 {ok, detail}."""
    _cred_name(name)
    value = (body.value or "").strip() or creds.get(name)
    if not value:
        return {"ok": False, "detail": "inserisci prima il valore da verificare"}
    try:
        await asyncio.wait_for(_CRED_VERIFY[name](value), timeout=40)
    except asyncio.TimeoutError:
        return {"ok": False, "detail": "il servizio non risponde, riprova più tardi",
                "unverified": True}
    except SiteError as exc:
        # unverified: il servizio ha bloccato la verifica (anti-bot), la
        # chiave non e' sbagliata -> la UI offre "Salva comunque"
        return {"ok": False, "detail": exc.detail, "unverified": bool(getattr(exc, "blocked", False))}
    except Exception as exc:
        return {"ok": False, "detail": f"verifica non riuscita: {exc}"}
    return {"ok": True, "detail": None}


# ---------------------------------------------------------------------------
# Spoolman (gestore bobine open-source): l'utente indica l'URL del proprio
# server; FabCompass legge l'inventario e scala il filamento usato. API senza
# autenticazione (services/spoolman.py), errori mappati (mai HTTP 500).
# ---------------------------------------------------------------------------


class _SpoolmanConfigBody(BaseModel):
    url: Optional[str] = None


class _SpoolmanUseBody(BaseModel):
    grams: Optional[float] = None
    length_mm: Optional[float] = None


@app.get("/api/spoolman/config")
def get_spoolman_config() -> dict:
    url = spoolman_svc.get_url()
    return {"url": url, "configured": bool(url)}


@app.post("/api/spoolman/config")
async def save_spoolman_config(body: _SpoolmanConfigBody) -> dict:
    """Salva l'URL di Spoolman e prova subito la connessione.
    url vuoto = rimuove la configurazione."""
    url = spoolman_svc.save_url(body.url or "")
    if not url:
        return {"url": "", "configured": False, "ok": False, "detail": None}
    try:
        info = await spoolman_svc.SpoolmanClient(url).info()
        return {"url": url, "configured": True, "ok": True,
                "version": info.get("version"), "detail": None}
    except spoolman_svc.SpoolmanError as exc:
        return {"url": url, "configured": True, "ok": False, "detail": str(exc)}


class _SpoolCreateBody(BaseModel):
    material: str
    weight_g: float
    color: Optional[str] = None
    vendor: Optional[str] = None
    name: Optional[str] = None
    diameter: Optional[float] = None
    density: Optional[float] = None
    location: Optional[str] = None


@app.post("/api/spoolman/spools")
async def create_spool(body: _SpoolCreateBody) -> dict:
    """Crea una bobina su Spoolman da pochi campi (materiale, peso, colore,
    fornitore): FabCompass crea per te fornitore+filamento+bobina."""
    url = spoolman_svc.get_url()
    if not url:
        raise HTTPException(status_code=409, detail="Spoolman non configurato")
    try:
        spool = await spoolman_svc.SpoolmanClient(url).create_spool(
            material=body.material, weight_g=body.weight_g, color=body.color,
            vendor=body.vendor, name=body.name,
            diameter=body.diameter or 1.75, density=body.density,
            location=body.location)
    except spoolman_svc.SpoolmanError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"spool": spool}


@app.get("/api/spoolman/spools")
async def list_spools(allow_archived: bool = False) -> dict:
    """Bobine da Spoolman (409 se non configurato; 502 se irraggiungibile)."""
    url = spoolman_svc.get_url()
    if not url:
        raise HTTPException(status_code=409, detail="Spoolman non configurato")
    try:
        spools = await spoolman_svc.SpoolmanClient(url).spools(allow_archived=allow_archived)
    except spoolman_svc.SpoolmanError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return {"spools": spools}


@app.post("/api/spoolman/spools/{spool_id}/use")
async def use_spool(spool_id: int, body: _SpoolmanUseBody) -> dict:
    """Scala filamento usato da una bobina (grams o length_mm)."""
    url = spoolman_svc.get_url()
    if not url:
        raise HTTPException(status_code=409, detail="Spoolman non configurato")
    try:
        spool = await spoolman_svc.SpoolmanClient(url).use(
            spool_id, grams=body.grams, length_mm=body.length_mm)
    except spoolman_svc.SpoolmanError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return {"spool": spool}


class _SpoolTdBody(BaseModel):
    td: float


@app.post("/api/spoolman/spools/{spool_id}/td")
async def set_spool_td(spool_id: int, body: _SpoolTdBody) -> dict:
    """Salva la trasparenza (TD, mm) misurata con la stampa di prova sul
    filamento della bobina (campo aggiuntivo "td", creato se manca)."""
    if not 0.05 <= body.td <= 50:
        raise HTTPException(status_code=422, detail="TD da 0,05 a 50 mm")
    url = spoolman_svc.get_url()
    if not url:
        raise HTTPException(status_code=409, detail="Spoolman non configurato")
    try:
        spool = await spoolman_svc.SpoolmanClient(url).set_td(spool_id, body.td)
    except spoolman_svc.SpoolmanError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return {"spool": spool}


# ---------------------------------------------------------------------------
# Bobine di filamento (2026-11-22): gestite da FabCompass (services/spools.py),
# Spoolman facoltativo (sincronizzato se collegato). Errori 404/422/502.


def _spools_http(exc: "spools_svc.SpoolsError") -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


def _spool_out(s: dict) -> dict:
    return {**s, "price_per_kg": spools_svc.price_per_kg(s)}


@app.get("/api/spools")
async def spools_list(sync: bool = True, archived: bool = False) -> dict:
    """Bobine di FabCompass; con sync (default) e Spoolman collegato, prima
    le allinea a Spoolman. spoolman = stato della sincronizzazione."""
    status = await spools_svc.sync() if sync else {"configured": bool(spoolman_svc.get_url())}
    return {"spools": [_spool_out(s) for s in spools_svc.list_spools(include_archived=archived)],
            "spoolman": status}


@app.post("/api/spools")
async def add_spool_local(body: Dict[str, Any]) -> dict:
    try:
        r = await spools_svc.add(body or {})
    except spools_svc.SpoolsError as exc:
        raise _spools_http(exc) from None
    return {"spool": _spool_out(r["spool"]), "warning": r["warning"]}


@app.patch("/api/spools/{spool_id}")
async def update_spool_local(spool_id: str, body: Dict[str, Any]) -> dict:
    try:
        return {"spool": _spool_out(await spools_svc.update(spool_id, body or {}))}
    except spools_svc.SpoolsError as exc:
        raise _spools_http(exc) from None


class _SpoolUseBody(BaseModel):
    grams: float


@app.post("/api/spools/{spool_id}/use")
async def use_spool_local(spool_id: str, body: _SpoolUseBody) -> dict:
    try:
        return {"spool": _spool_out(await spools_svc.use(spool_id, body.grams))}
    except spools_svc.SpoolsError as exc:
        raise _spools_http(exc) from None


@app.post("/api/spools/{spool_id}/td")
async def set_spool_td_local(spool_id: str, body: _SpoolTdBody) -> dict:
    if not 0.05 <= body.td <= 50:
        raise HTTPException(status_code=422, detail="TD da 0,05 a 50 mm")
    try:
        return {"spool": _spool_out(await spools_svc.set_td(spool_id, body.td))}
    except spools_svc.SpoolsError as exc:
        raise _spools_http(exc) from None


@app.delete("/api/spools/{spool_id}")
async def delete_spool_local(spool_id: str) -> dict:
    try:
        await spools_svc.delete(spool_id)
    except spools_svc.SpoolsError as exc:
        raise _spools_http(exc) from None
    return {"ok": True}


@app.get("/api/spools/slots/{machine_id}")
async def spool_slots(machine_id: str) -> dict:
    """Cosa c'e' caricato nella stampante (AMS, testine U1...) e, per ogni
    slot, la bobina di FabCompass piu' probabile."""
    r = await printer_filaments(machine_id)
    return {"machine_id": machine_id,
            "slots": spools_svc.match_slots(r["filaments"], spools_svc.list_spools())}


# ---------------------------------------------------------------------------
# Magazzino: scorte dell'utente (materiali, utensili) con quantità. Dati
# locali (services/inventory.py); campi liberi definiti dal frontend.
# ---------------------------------------------------------------------------


@app.get("/api/inventory")
def get_inventory() -> dict:
    return inventory_svc.all_items()


@app.post("/api/inventory/{category}")
def add_inventory_item(category: str, body: Dict[str, Any]) -> dict:
    try:
        return inventory_svc.add(category, body)
    except inventory_svc.InventoryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.patch("/api/inventory/{category}/{item_id}")
def update_inventory_item(category: str, item_id: str, body: Dict[str, Any]) -> dict:
    try:
        return inventory_svc.update(category, item_id, body)
    except inventory_svc.InventoryError as exc:
        code = 404 if "non trovato" in str(exc) else 422
        raise HTTPException(status_code=code, detail=str(exc)) from None


@app.delete("/api/inventory/{category}/{item_id}")
def delete_inventory_item(category: str, item_id: str) -> dict:
    try:
        inventory_svc.remove(category, item_id)
    except inventory_svc.InventoryError as exc:
        code = 404 if "non trovato" in str(exc) else 422
        raise HTTPException(status_code=code, detail=str(exc)) from None
    return {"ok": True}


# ---------------------------------------------------------------------------
# Accademia: file di prova generati da FabCompass per le lezioni guidate.
# ---------------------------------------------------------------------------


@app.get("/api/academy/samples/{sample_id}")
def academy_sample(sample_id: str) -> Response:
    try:
        name, content = academy.sample(sample_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="file di prova sconosciuto") from None
    media = "image/svg+xml" if name.endswith(".svg") else "model/stl"
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.get("/api/sites/search")
async def sites_search(
    q: str = Query(...), limit: int = Query(12, ge=1, le=30),
    page: Optional[int] = Query(None, ge=1, le=50),
    per_source: int = Query(8, ge=1, le=20),
) -> dict:
    """Ricerca combinata Snapmaker + MakerOnline + Thingiverse +
    SVGRepo (round-robin per rango: sp1, mo1, tv1, sr1, ...). q: 2..100
    caratteri (400 se fuori
    range, contratto client: e' 400 e non 422); limit 1..30. Risposta
    {"query", "results", "errors"}: un errore parziale va in "errors" (i
    risultati dell'altro sito sono comunque restituiti); 502 solo se tutte
    le sorgenti falliscono (detail col motivo per sito)."""
    q = q.strip()
    if not (2 <= len(q) <= 100):
        raise HTTPException(status_code=400, detail="query troppo breve")
    if page is not None:
        # paginazione: pagina `page` di ogni sito (per_source ciascuno);
        # has_more se almeno un sito ne ha probabilmente altre
        results, errors, more = await paged_search(q, page=page, per_source=per_source)
        if page == 1 and not results and len(errors) == len(SOURCE_NAMES):
            detail = "; ".join(f"{e['source']}: {e['error']}" for e in errors)
            raise HTTPException(status_code=502,
                                detail=f"nessuna sorgente raggiungibile: {detail}")
        return {"query": q, "page": page, "results": results, "errors": errors,
                "has_more": bool(more), "more_sources": more}
    try:
        results, errors = await combined_search(q, limit=limit)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"nessuna sorgente raggiungibile: {exc}",
        ) from None
    if not results and len(errors) == len(SOURCE_NAMES):
        detail = "; ".join(f"{e['source']}: {e['error']}" for e in errors)
        raise HTTPException(
            status_code=502,
            detail=f"nessuna sorgente raggiungibile: {detail}",
        )
    return {"query": q, "results": results, "errors": errors}


@app.get("/api/sites/filamentcolors")
def get_filamentcolors(
    query: str = Query(""), limit: int = Query(50, ge=1),
) -> dict:
    """Libreria colori filamentcolors.xyz (FDM): ricerca colori o swatch
    di default. Query vuota = swatch di default; limit e' limitata a
    1..100 (il sito risponde al massimo con ~15 elementi e ignora il
    parametro pagina). Risposta: {"colors": [{id, name, brand, hex}],
    "from_cache", "stale", "fetched_at",
    "source": "filamentcolors.xyz"}. SiteError (nessuna cache + rete
    giu') -> 502 con messaggio leggibile (mai 500). Il client e'
    istanziato per richiesta (niente stato globale); cache a disco in
    ~/.orcaforge/cache/ con TTL 24h (stale ok al fallimento rete)."""
    limit = min(max(1, limit), 100)
    client = sites_filamentcolors.FilamentcolorsClient()
    # la libreria e' in inglese: "nero opaco" -> "black matte"
    searched = sites_filamentcolors.translate_query(query.strip())
    try:
        results = client.search(query=searched, limit=limit)
    except SiteError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"filamentcolors.xyz non disponibile: {exc}",
        ) from None
    except Exception as exc:  # difensivo: mai 500
        raise HTTPException(
            status_code=502, detail=f"errore su filamentcolors.xyz: {exc}"
        ) from None
    return {
        "colors": list(results),
        "from_cache": results.from_cache,
        "stale": results.stale,
        "fetched_at": results.fetched_at,
        "source": "filamentcolors.xyz",
        "searched": searched,
    }


_PROCESS_BY_NAME = {p.value: p for p in Process}

# File apribili nelle pagine guidate (il G-code gia' pronto .nc/.gcode
# passa invece da /load, che crea direttamente il lavoro).
_GUIDED_EXT = {
    Process.CNC.value: (".dxf", ".svg"),
    Process.LASER.value: (".dxf", ".svg"),
    Process.FDM.value: (".3mf", ".stl", ".obj", ".ply"),
}
_GUIDED_HINT = {
    Process.CNC.value: ("{name} ({fmt}) non si apre nella CNC: serve un disegno 2D "
                        "(DXF o SVG). I modelli 3D (STL/3MF) sono per la stampa 3D."),
    Process.LASER.value: ("{name} ({fmt}) non si apre nel laser: serve un disegno 2D "
                          "(DXF o SVG). I modelli 3D (STL/3MF) sono per la stampa 3D."),
    Process.FDM.value: ("{name} ({fmt}) non si stampa in 3D: serve un modello 3D "
                        "(3MF, STL, OBJ o PLY). DXF/SVG sono disegni per CNC e laser."),
}


@app.get("/api/sites/vinish/categories")
async def sites_vinish_categories() -> dict:
    """Libreria vinish.dev (CC BY 4.0): tutte le categorie, con anteprima,
    numero di modelli e link alla pagina del sito."""
    try:
        return {"categories": await sites_vinish.categories(),
                "license": sites_vinish.LICENSE, "site": "https://vinish.dev/free-3d-models/categories"}
    except SiteError as exc:
        raise HTTPException(status_code=502, detail=exc.detail) from None


@app.get("/api/sites/vinish/category/{folder}")
async def sites_vinish_category(folder: str, q: str = "", page: int = 1, limit: int = 60) -> dict:
    """I modelli di una categoria della libreria vinish.dev (q filtra)."""
    try:
        items = await sites_vinish.search(q, limit=max(1, min(120, limit)), page=max(1, page), folder=folder)
    except SiteError as exc:
        raise HTTPException(status_code=502, detail=exc.detail) from None
    return {"results": items}


@app.get("/api/sites/{source}/{id:path}/file")
async def sites_file(
    source: str,
    id: str,
    process: str = Query(...),
    file_id: Optional[str] = Query(None),
) -> FileResponse:
    """Scarica il file del progetto e lo restituisce cosi' com'e', per
    aprirlo nella pagina guidata del processo (CNC/Laser/Stampa 3D) invece
    di generare subito un lavoro con valori predefiniti. Header
    X-Orcaforge-Meta: metadati del progetto (titolo, autore, licenza, url)
    in JSON. Stessi errori di /load."""
    adapter = _SITE_ADAPTERS.get(source)
    if adapter is None:
        raise HTTPException(status_code=404, detail="sorgente sconosciuta")
    proc = _PROCESS_BY_NAME.get(process)
    if proc is None:
        raise HTTPException(status_code=422, detail="process deve essere fdm, cnc o laser")
    if file_id is not None:
        # controllo PRIMA del download: messaggio comprensibile a chi non
        # conosce il processo (es. STL scelto per la CNC)
        try:
            files = (await adapter.detail(id)).get("files") or []
        except Exception as exc:
            raise _site_detail_error(source, exc) from None
        fname = next((str(f.get("name") or "") for f in files
                      if isinstance(f, dict) and str(f.get("id")) == str(file_id)), "")
        ext = Path(fname).suffix.lower()
        if fname and ext not in _GUIDED_EXT[proc.value]:
            raise HTTPException(status_code=400, detail=_GUIDED_HINT[proc.value].format(
                name=fname, fmt=ext.lstrip(".").upper() or "?"))
    detail, _chosen, _job_id, _imp_dir, name, dest = await _site_fetch_file(
        source, adapter, id, file_id, proc
    )
    meta = {
        "source": source,
        "title": detail.get("title"),
        "author": detail.get("author"),
        "license": detail.get("license"),
        "url": detail.get("url"),
    }
    from urllib.parse import quote as _q
    return FileResponse(
        dest,
        filename=name,
        media_type="application/octet-stream",
        headers={"X-Orcaforge-Meta": _q(json.dumps(meta, ensure_ascii=False))},
    )


@app.get("/api/sites/{source}/{id:path}")
async def sites_detail(source: str, id: str) -> dict:
    """Dettaglio di un progetto (metadati + files) da una sorgente. 404
    sorgente sconosciuta o progetto inesistente; 422 id non valido per la
    sorgente; 502 altro errore adapter/HTTP (detail dell'errore).
    L'id usa {id:path}: puo' contenere slash (SVGRepo usa l'URL SVG)."""
    adapter = _SITE_ADAPTERS.get(source)
    if adapter is None:
        raise HTTPException(status_code=404, detail="sorgente sconosciuta")
    try:
        return await adapter.detail(id)
    except Exception as exc:
        raise _site_detail_error(source, exc) from None


async def _site_fetch_file(source: str, adapter, id: str,
                           file_id: Optional[str], process: Process):
    """Dettaglio del progetto + scelta del file (file_id esplicito o primo
    compatibile col processo) + download in DESIGNS_DIR/imp_<job_id>/.
    Ritorna (detail, file scelto, job_id, cartella, nome, percorso).
    Errori HTTP come /load: 400/404/422/502 con detail leggibile."""
    # --- dettaglio progetto (stessi errori di GET /api/sites/{source}/{id}) ---
    try:
        detail = await adapter.detail(id)
    except Exception as exc:
        raise _site_detail_error(source, exc) from None

    files = [f for f in (detail.get("files") or []) if isinstance(f, dict)]

    # --- selezione file: file_id esplicito, altrimenti primario per
    #      estensione (priorita' per processo) ---
    chosen: Optional[dict] = None
    if file_id is not None:
        for f in files:
            if str(f.get("id")) == str(file_id):
                chosen = f
                break
        if chosen is None:
            raise HTTPException(
                status_code=400, detail="file_id non presente nel progetto"
            )
    else:
        for ext in _SITES_LOAD_EXT.get(process.value, ()):
            for f in files:
                if str(f.get("name") or "").lower().endswith(ext):
                    chosen = f
                    break
            if chosen is not None:
                break
        if chosen is None:
            raise HTTPException(
                status_code=400,
                detail=(f"nessun file compatibile con il processo "
                        f"'{process.value}'"),
            )

    # --- URL di download (contratto uniforme: adapter.download_url(file);
    #      MakerOnline usa l'endpoint firmato, 401 senza token) ---
    display = _SITE_DISPLAY.get(source, source)
    try:
        url = await adapter.download_url(chosen)
    except SiteError as exc:
        if exc.status == 401:
            raise HTTPException(
                status_code=502,
                detail=(f"download {display} non autorizzato (401): serve "
                        f"l'accesso al sito. Scarica da {detail.get('url') or ''} "
                        f"e poi scegli il file qui (o usa la pagina Importa)."),
            ) from None
        raise HTTPException(status_code=502, detail=exc.detail) from None
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"download {display}: {exc}"
        ) from None

    # --- download in staging (stessa struttura di /api/imports/prepare:
    #      DESIGNS_DIR/imp_<job_id>/ + nome univoco dal nome file) ---
    job_id = uuid.uuid4().hex[:8]
    imp_dir = DESIGNS_DIR / f"imp_{job_id}"
    imp_dir.mkdir(parents=True, exist_ok=True)
    name = _unique_upload_name(chosen.get("name"), 0, set())
    dest = imp_dir / name
    try:
        async with httpx.AsyncClient() as client:
            await sites_base.download_to_file(client, url, dest)
    except SiteError as exc:
        shutil.rmtree(imp_dir, ignore_errors=True)
        raise HTTPException(status_code=502, detail=exc.detail) from None
    except Exception as exc:
        shutil.rmtree(imp_dir, ignore_errors=True)
        raise HTTPException(
            status_code=502, detail=f"download fallito: {exc}"
        ) from None
    # sorgenti che consegnano un formato da convertire (vinish.dev: GLB ->
    # 3MF a colori)
    post = getattr(adapter, "postprocess", None)
    if post is not None:
        try:
            await asyncio.to_thread(post, dest)
        except Exception as exc:
            shutil.rmtree(imp_dir, ignore_errors=True)
            raise HTTPException(status_code=422, detail=f"conversione del modello non riuscita: {exc}") from None
    return detail, chosen, job_id, imp_dir, name, dest


@app.post("/api/sites/{source}/{id:path}/load", status_code=201)
async def sites_load(source: str, id: str, body: _SiteLoadBody) -> JSONResponse:
    """Scarica il file del progetto e crea il job della macchina.

    Stessa pipeline di /api/imports/prepare: file in
    DESIGNS_DIR/imp_<job_id>/, source = dict metadati del progetto
    (url/title/author/license/tags/imported_at) + notes
    ("Cercato da <source>: <title>"), dimensioni solo per STL, tools da
    parse_nc per i file NC. cnc/laser: 201 job READY; fdm: 202 job DRAFT +
    worker di slicing. Risposta {"process", "job"} SENZA preview (la preview
    arriva dagli endpoint dedicati dei processi). Errori: 404 (sorgente/
    macchina ignota, progetto inesistente), 400 (file_id assente dal
    progetto / nessun file compatibile col processo), 422 (id non valido),
    502 (detail/download non riusciti, es. MakerOnline 401 senza token)."""
    adapter = _SITE_ADAPTERS.get(source)
    if adapter is None:
        raise HTTPException(status_code=404, detail="sorgente sconosciuta")
    if body.machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    machine = MACHINES[body.machine_id]
    process = machine.process
    # Supporti FDM (campo "supports" nel body): solo macchine FDM,
    # cnc/laser ignorano il campo (contratto client wave F1).
    overrides = (_process_overrides(body.supports)
                 if process == Process.FDM else None)

    detail, chosen, job_id, imp_dir, name, dest = await _site_fetch_file(
        source, adapter, id, body.file_id, process
    )

    # --- job (stessa pipeline di /api/imports/prepare) ---
    title = str(detail.get("title") or "").strip()
    job_name = title or name
    tags = detail.get("tags")
    tags_csv = (
        ",".join(t for t in tags if isinstance(t, str))
        if isinstance(tags, list) else tags
    )
    source_meta = _build_source(
        detail.get("url"), detail.get("title"), detail.get("author"),
        detail.get("license"), tags_csv,
    )
    notes = _build_notes(f"Cercato da {source}: {title or id}", None)
    primary_ext = Path(name).suffix.lower()

    # --- cnc|laser + NC: preview dry-run da parse_nc, job READY ---
    if process in (Process.CNC, Process.LASER) and primary_ext in _NC_EXT:
        is_laser = process == Process.LASER
        parsed = await asyncio.to_thread(parse_nc, dest, is_laser)
        parsed["machine_id"] = body.machine_id
        job = Job(
            id=job_id,
            name=job_name,
            process=process,
            design_file=str(dest),
            machine_id=body.machine_id,
            status=JobStatus.READY,
            created=_now(),
            gcode_path=str(dest),
            preview=parsed,
            source=source_meta,
            notes=notes,
            dimensions=_build_dimensions(
                _bbox_tuple(parsed.get("dimensions")), machine
            ),
            tools=parsed.get("tools") or None,
        )
        _JOBS[job_id] = job
        _prune_jobs()
        return JSONResponse(
            content={"process": process.value,
                     "job": _job_payload(job)},
            status_code=201,
        )

    # --- cnc|laser + DXF: pipeline esistente (stesso flusso di prepare) ---
    if process in (Process.CNC, Process.LASER):
        if process == Process.LASER:
            default_ops = "engrave_2d,profile"
            tool_id = _default_laser_tool(machine)
            fallback_op = OperationType.ENGRAVE_2D
        else:
            default_ops = "profile"
            tool_id = _default_tool(machine)
            fallback_op = OperationType.PROFILE
        op_specs = [o.strip()
                    for o in (body.operations or default_ops).split(",")
                    if o.strip()]
        ops = [Operation(type=OperationType(o), tool_id=tool_id)
               for o in op_specs] \
            or [Operation(type=fallback_op, tool_id=tool_id)]
        job = Job(
            id=job_id,
            name=job_name,
            process=process,
            design_file=str(dest),
            machine_id=body.machine_id,
            operations=ops,
            status=JobStatus.DRAFT,
            created=_now(),
        )
        _JOBS[job_id] = job
        _prune_jobs()
        gen = (laser_pipeline.generate
               if process == Process.LASER else cnc_pipeline.generate)
        try:
            result = await asyncio.to_thread(gen, dest, machine, ops, TOOLS)
        except Exception as exc:
            job.status = JobStatus.FAILED
            raise HTTPException(
                status_code=422, detail=f"toolpath failed: {exc}"
            ) from exc
        gcode_file = GCODE_DIR / f"{job_id}.nc"
        gcode_file.write_text(result["gcode"], encoding="utf-8")
        job.gcode_path = str(gcode_file)
        job.preview = result["preview"]
        job.status = JobStatus.READY
        job.source = source_meta
        job.notes = notes
        job.dimensions = _build_dimensions(
            _bbox_from_preview(result["preview"]), machine
        )
        job.tools = _tools_from_preview(result["preview"])
        return JSONResponse(
            content={"process": process.value,
                     "job": _job_payload(job)},
            status_code=201,
        )

    # --- fdm: 202 + worker in background (stesso flusso di prepare) ---
    bbox = (await asyncio.to_thread(stl_bbox, dest)
            if primary_ext == ".stl" else None)
    job = Job(
        id=job_id,
        name=job_name,
        process=Process.FDM,
        design_file=str(dest),
        machine_id=body.machine_id,
        status=JobStatus.DRAFT,
        created=_now(),
        source=source_meta,
        notes=notes,
        dimensions=_build_dimensions(_bbox_tuple(bbox), machine),
        tools=None,
        process_overrides=overrides,
    )
    _JOBS[job_id] = job
    _prune_jobs()
    asyncio.create_task(_run_fdm_job(job_id, dest, machine, overrides))
    payload = _job_payload(job)
    payload.pop("error", None)  # draft: nessun campo error/preview nel 202
    return JSONResponse(
        content={"process": process.value, "job": payload}, status_code=202
    )

# ---------------------------------------------------------------------------
# Connessioni stampanti (wave 6-2): controllo di rete delle macchine.
# La config e' un overlay sul profilo (connections/store.py, file
# connections.json, path da config.CONNECTIONS_CONFIG_PATH): le chiavi
# presenti nello store vincono sul blocco "connection" del profilo; i dati
# reali (IP/uuid/access_code) arrivano col PC, tutto e' config-driven.
# I client reali sono quelli del package services/connections (Moonraker,
# Bambu LAN); gli errori sono mappati da _conn_http_error (mai HTTP 500).
# ---------------------------------------------------------------------------


_CONN_TYPES = ("moonraker", "bambu_lan", "prusalink", "octoprint", "anycubic_lan")
# tipi HTTP con porta configurabile e un segreto (access_code): password
# PrusaLink (utente "maker"), chiave API OctoPrint
_HTTP_SECRET_TYPES = {"prusalink": "password", "octoprint": "chiave API"}
_CONN_NOT_CONFIGURED_DETAIL = "non configurata per il controllo di rete"


def _handoff_detail(conn: dict) -> str:
    """Stampanti senza accesso da FabCompass (connection.type=handoff)."""
    app_name = conn.get("app") or "lo slicer del produttore"
    if conn.get("lan") == "anycubic_lan":
        return ("accendi la Modalità LAN sul display (Impostazioni → Rete) e cercala qui: FabCompass "
                f"la comanda direttamente. Senza collegamento si usa {app_name} o la chiavetta USB")
    return (f"si invia da {app_name} (LAN) o con chiavetta USB: FabCompass "
            "prepara il file e lo apre per te")


def _image_type(data: bytes) -> str:
    """Tipo dell'immagine della fotocamera (PrusaLink restituisce PNG)."""
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


_CONN_LOCAL_DETAIL = "macchina locale (USB), nessun controllo di rete"
_CONN_TEST_TIMEOUT_S = 5.0  # POST /api/connections/test: bounded health()


def _as_port(value) -> Optional[int]:
    """Porta int da un valore del body/store (int, float intero o stringa
    numerica); None se assente, vuoto o non valido."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            return int(s)
        except ValueError:
            return None
    return None


def _conn_http_error(exc: Exception) -> HTTPException:
    """Mappa gli errori connessione nel contratto HTTP (mai 500):
    NotConfiguredError -> 409 {detail}; PrinterOfflineError -> 502 {detail};
    ogni altro errore -> 502 {detail}."""
    if isinstance(exc, NotConfiguredError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, PrinterOfflineError):
        return HTTPException(status_code=502, detail=str(exc))
    return HTTPException(status_code=502, detail=f"errore connessione: {exc}")


def _get_machine(machine_id: str) -> MachineProfile:
    if machine_id not in MACHINES:
        raise HTTPException(status_code=404, detail="machine not found")
    return MACHINES[machine_id]


def _effective_machine(machine_id: str) -> dict:
    """Machine dict sintetico {**machine, "connection": effettiva}: la
    connection e' il merge store sul profilo (store.py)."""
    machine = _get_machine(machine_id).model_dump()
    machine["connection"] = conn_store.effective_connection(machine)
    return machine


# Client Bambu LAN persistenti per macchina: ogni client tiene aperta una
# sessione MQTT (stato incrementale A1/P1), quindi NON va ricreato a ogni
# polling di /status (5 s) — si riusa finche' la config non cambia.
_BAMBU_CLIENTS: Dict[str, tuple] = {}


def _client_for(m: dict):
    """connection_from_profile con cache dei client MQTT, Bambu e Anycubic (chiave =
    config effettiva: una modifica della connessione ricrea il client)."""
    machine_id = str(m.get("id"))
    key = json.dumps(m.get("connection") or {}, sort_keys=True, default=str)
    cached = _BAMBU_CLIENTS.get(machine_id)
    if cached is not None and cached[0] == key:
        return cached[1]
    client = connection_from_profile(m)
    if cached is not None:
        _BAMBU_CLIENTS.pop(machine_id, None)
        _close_conn_client(cached[1])
    if isinstance(client, (BambuLanClient, AnycubicLanClient)):
        _BAMBU_CLIENTS[machine_id] = (key, client)
    return client


def _require_client(machine_id: str):
    """Client di rete per la macchina: 404 machine sconosciuta, 409 se la
    macchina e' locale (usb/none) o la connessione di rete non e' completa,
    errori client mappati (mai 500)."""
    m = _effective_machine(machine_id)
    try:
        client = _client_for(m)
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    if client is None:
        raise HTTPException(status_code=409, detail=_CONN_LOCAL_DETAIL)
    return client


class _ConnConfigBody(BaseModel):
    """Body di POST /api/connections/{machine_id}/config e di
    /api/connections/test: campi opzionali, validazione esplicita nel
    handler -> 422 con dettaglio leggibile. Il campo port e' di tipo Any
    (int o stringa): il controllo 1..65535 e' nel handler (dettaglio
    "porta non valida"), non nella validazione pydantic."""

    type: Optional[str] = None
    host: Optional[str] = None
    port: Any = None
    uuid: Optional[str] = None
    access_code: Optional[str] = None
    username: Optional[str] = None  # PrusaLink (default "maker")


class _JobIdBody(BaseModel):
    job_id: Optional[str] = None


class _FileBody(BaseModel):
    file: Optional[str] = None
    ams_slot: Optional[int] = None
    # multicolore: bobina/testina per ogni filamento del file (None = non usato)
    mapping: Optional[List[Optional[int]]] = None


_MAKERA_CNC_DETAIL = ("si collega dalla pagina CNC: «Cerca in rete» trova la macchina "
                      "da sola, senza scrivere l'indirizzo IP")
_MAKERA_LASER_DETAIL = ("il file si prepara nella pagina Laser; si invia con Makera "
                        "Controller o con la chiavetta")


@app.get("/api/connections")
def list_connections() -> dict:
    """Connessioni di tutte le macchine (stessa enumerazione di
    /api/machines): type effettivo (store sul profilo: "moonraker" |
    "bambu_lan" | "usb" | "none"), configured, host, port (solo
    moonraker) e uuid (solo bambu_lan) effettivi o null.
    detail = _CONN_NOT_CONFIGURED_DETAIL se non configured, else None.
    L'access_code non e' mai restituito."""
    out: List[dict] = []
    for machine in MACHINES.values():
        m = machine.model_dump()
        conn = conn_store.effective_connection(m)
        conn_type = conn.get("type")
        type_ = conn_type if conn_type in (*_CONN_TYPES, "usb", "handoff") else "none"
        configured = conn_store.is_network_configured(conn)
        # Makera (Z1 Pro / Carvera): rete TCP 2222, collegata dalla pagina
        # CNC. Prima risultava "nessuna, non configurata" anche con l'IP
        # salvato e la macchina collegata (2026-12-02, segnalazione utente).
        is_makera = conn_type == "tcp" and (m.get("gcode_dialect") or "") in ("smoothieware", "makera_laser")
        if is_makera:
            type_ = "makera"
            configured = bool(conn.get("host"))
        if conn_type == "xtool":
            # xTool D1 / D1 Pro: indirizzo salvato dalla pagina Laser
            type_ = "xtool"
            configured = bool(conn.get("host"))
        port = (_as_port(conn.get("port")) if type_ in ("moonraker", "makera", *_HTTP_SECRET_TYPES)
                else None)
        conn_uuid = (conn.get("uuid") or None) if type_ == "bambu_lan" else None
        if conn_type == "xtool" and not configured:
            detail = "scrivi l'indirizzo della xTool nella pagina Laser, al momento dell'invio"
        elif is_makera and not configured:
            detail = (_MAKERA_CNC_DETAIL if m.get("process") == "cnc" else _MAKERA_LASER_DETAIL)
        elif configured:
            detail = None
        else:
            detail = (_handoff_detail(conn) if type_ == "handoff"
                      else conn.get("note") or _CONN_NOT_CONFIGURED_DETAIL)
        out.append(
            {
                "machine_id": m.get("id"),
                "name": m.get("name"),
                "process": m.get("process"),
                "type": type_,
                "configured": configured,
                "host": conn.get("host") or None,
                "port": port,
                "uuid": conn_uuid,
                "detail": detail,
                # requisito per il controllo da FabCompass (es. "rinkhals")
                "requires": conn.get("requires"),
            }
        )
    return {"connections": out}


def _close_conn_client(client) -> None:
    """Chiude best-effort il client throwaway di un test di rete (mai
    solleva): evita loop MQTT/connessioni aperte dopo la prova."""
    if client is None:
        return
    close = getattr(client, "close", None)
    if close is None:
        return
    try:
        close()
    except Exception:
        pass


@app.post("/api/connections/{machine_id}/config")
def save_connection_config(machine_id: str, body: _ConnConfigBody) -> dict:
    """Salva/aggiorna (edit-aware) la config di rete nello store (overlay sul
    profilo). 404 macchina sconosciuta; 422 config non valida. L'access_code
    non e' mai restituito in chiaro (access_code_masked="***").

    Edit-aware: su ri-salvataggio i campi non specificati mantengono i valori
    gia' salvati (port moonraker, access_code bambu_lan) anziche' azzerarli."""
    _get_machine(machine_id)
    conn_type = (body.type or "").strip()
    if conn_type not in _CONN_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"type deve essere uno di: {', '.join(_CONN_TYPES)}",
        )
    host = (body.host or "").strip()
    if not host:
        raise HTTPException(status_code=422, detail="host e' richiesto")
    prev = conn_store.get_stored(machine_id) or {}
    cfg: dict = {"type": conn_type, "host": host}
    if conn_type == "moonraker":
        # port opzionale: se esplicita deve essere int 1..65535 (altrimenti
        # 422 "porta non valida"); se assente/vuota -> porta gia' salvata
        # (edit) oppure default 7125.
        raw_port = body.port
        provided = raw_port is not None and not (
            isinstance(raw_port, str) and raw_port.strip() == ""
        )
        if provided:
            port = _as_port(raw_port)
            if port is None or not (1 <= port <= 65535):
                raise HTTPException(status_code=422, detail="porta non valida")
        else:
            port = _as_port(prev.get("port"))
            if port is None:
                port = MoonrakerClient.DEFAULT_PORT
        cfg["port"] = port
    elif conn_type == "anycubic_lan":
        pass    # basta l'indirizzo: le credenziali le da' la stampante
    elif conn_type in _HTTP_SECRET_TYPES:
        # PrusaLink / OctoPrint: porta (default 80) + segreto obbligatorio
        # alla prima configurazione, conservato se non ripetuto.
        raw_port = body.port
        if raw_port is not None and not (isinstance(raw_port, str) and raw_port.strip() == ""):
            port = _as_port(raw_port)
            if port is None or not (1 <= port <= 65535):
                raise HTTPException(status_code=422, detail="porta non valida")
        else:
            port = _as_port(prev.get("port")) or 80
        secret = (body.access_code or "").strip() or (
            (prev.get("access_code") or "").strip() if prev.get("type") == conn_type else "")
        if not secret:
            raise HTTPException(status_code=422,
                                detail=f"{_HTTP_SECRET_TYPES[conn_type]} richiesta ({conn_type})")
        cfg["port"] = port
        cfg["access_code"] = secret
        if conn_type == "prusalink":
            cfg["username"] = (body.username or "").strip() or prev.get("username") or "maker"
    else:
        # bambu_lan: uuid obbligatorio; access_code obbligatorio alla prima
        # configurazione, conservato se ri-usato senza specificarlo.
        conn_uuid = (body.uuid or "").strip()
        if not conn_uuid:
            raise HTTPException(status_code=422, detail="uuid e' richiesto")
        access_code = (body.access_code or "").strip()
        if not access_code:
            prev_code = (prev.get("access_code") or "").strip()
            if not prev_code:
                raise HTTPException(
                    status_code=422,
                    detail="access_code e' richiesto (bambu_lan)",
                )
            access_code = prev_code
        cfg["uuid"] = conn_uuid
        cfg["access_code"] = access_code
    saved = conn_store.save_config(machine_id, cfg)
    _mine_add(machine_id)
    resp: dict = {
        "machine_id": machine_id,
        "type": saved["type"],
        "host": saved["host"],
        "access_code_masked": "***",
    }
    if saved.get("port") is not None:
        resp["port"] = saved["port"]
    if saved.get("uuid") is not None:
        resp["uuid"] = saved["uuid"]
    return resp


@app.get("/api/network/info")
def get_network_info() -> dict:
    """Interfacce di rete di questo PC (rete di casa, Tailscale) per la
    guida VPN."""
    return net_diag.network_info()


@app.get("/api/network/discover")
async def discover_printers(seconds: float = 4.0, wide: bool = False) -> dict:
    """Cerca le stampanti nella rete di casa (annunci Bambu e Makera + prova
    delle porte Moonraker/Bambu/PrusaLink/OctoPrint) e le abbina alle
    macchine di FabCompass: linked = gia' collegata a quell'IP, best = la
    macchina piu' simile al modello annunciato, catalog_query = cosa
    cercare nel catalogo se non c'e' ancora. wide = anche le altre reti
    del PC (schede virtuali, seconda scheda)."""
    seconds = min(max(seconds, 1.0), 10.0)
    res = await net_discovery.discover(seconds, wide)
    machines = [m.model_dump() for m in MACHINES.values()]
    conns = {m["id"]: conn_store.effective_connection(m) for m in machines}
    res["devices"] = [net_discovery.match(d, machines, conns) for d in res["devices"]]
    return res


@app.get("/api/connections/{machine_id}/diagnose")
async def diagnose_connection(machine_id: str) -> dict:
    """Controllo guidato della connessione salvata: indirizzo, percorso
    (rete di casa / VPN), porte del servizio, risposta della stampante.
    Sempre 200 con i passi; 404/409 come gli altri controlli."""
    m = _effective_machine(machine_id)
    conn = m.get("connection") or {}
    conn_type = conn.get("type")
    if conn_type not in _CONN_TYPES or not conn_store.is_network_configured(conn):
        raise HTTPException(status_code=409, detail=_CONN_LOCAL_DETAIL)
    client = _require_client(machine_id)
    check = getattr(client, "check", None)
    result = await net_diag.diagnose(
        conn_type, str(conn.get("host") or ""), _as_port(conn.get("port")), check)
    return {"machine_id": machine_id, **result}


@app.post("/api/connections/test")
async def test_connection(body: _ConnConfigBody) -> dict:
    """Test di raggiungibilita' (nessuna persistenza): costruisce un client
    throwaway dal body e chiama health() con timeout bounded. 422 solo per
    body non valido; altrimenti SEMPRE 200 {ok, detail} (ok=false su
    timeout/rifiuto/DNS). Mai 500."""
    conn_type = (body.type or "").strip()
    if conn_type not in _CONN_TYPES:
        raise HTTPException(
            status_code=422,
            detail="test di rete disponibile solo per: " + ", ".join(_CONN_TYPES),
        )
    host = (body.host or "").strip()
    if not host:
        raise HTTPException(status_code=422, detail="host e' richiesto")
    if conn_type == "bambu_lan":
        if not (body.access_code or "").strip():
            raise HTTPException(
                status_code=422,
                detail="access_code e' richiesto per il test bambu_lan",
            )
    if conn_type in _HTTP_SECRET_TYPES and not (body.access_code or "").strip():
        raise HTTPException(
            status_code=422,
            detail=f"{_HTTP_SECRET_TYPES[conn_type]} richiesta per il test {conn_type}",
        )
    client = None
    try:
        if conn_type in _HTTP_SECRET_TYPES:
            port = _as_port(body.port) or 80
            if conn_type == "prusalink":
                client = PrusaLinkClient(host, body.access_code.strip(), port,
                                         (body.username or "").strip() or "maker")
            else:
                client = OctoPrintClient(host, body.access_code.strip(), port)
        elif conn_type == "anycubic_lan":
            client = AnycubicLanClient(host)
        elif conn_type == "bambu_lan":
            client = BambuLanClient(
                host, (body.uuid or "").strip(), body.access_code.strip()
            )
        else:
            port = _as_port(body.port)
            if port is None:
                port = MoonrakerClient.DEFAULT_PORT
            client = MoonrakerClient(host, port)
        check = getattr(client, "check", None)
        if check is not None:
            # check() solleva col motivo (codice errato, non pronta, ...)
            await asyncio.wait_for(check(), timeout=15.0 if conn_type == "anycubic_lan" else _CONN_TEST_TIMEOUT_S)
            ok = True
        else:
            ok = await asyncio.wait_for(
                client.health(), timeout=_CONN_TEST_TIMEOUT_S
            )
    except asyncio.TimeoutError:
        return {"ok": False, "detail": "timeout connessione"}
    except PrinterOfflineError as exc:
        return {"ok": False, "detail": str(exc)}
    except Exception as exc:
        return {"ok": False, "detail": f"non raggiungibile: {exc}"}
    finally:
        _close_conn_client(client)
    if ok:
        return {"ok": True, "detail": None}
    return {"ok": False, "detail": "non raggiungibile"}


@app.get("/api/printers/{machine_id}/status")
async def printer_status(machine_id: str) -> dict:
    """PrinterStatus della stampante. Macchina locale (usb/none) ->
    not_configured (200); network-configured -> client.get_status() (sempre
    dict completo; offline -> state "offline" + detail)."""
    m = _effective_machine(machine_id)
    try:
        client = _client_for(m)
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    if client is None:
        return make_status(False, "not_configured", detail=_CONN_LOCAL_DETAIL)
    try:
        status = await client.get_status()
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    if not isinstance(status, dict):  # contratto: get_status e' sempre dict
        status = make_status(False, "offline", detail="risposta non valida")
    return status


@app.post("/api/printers/{machine_id}/upload")
async def printer_upload(machine_id: str, body: _JobIdBody) -> dict:
    """Carica il G-code del job sulla stampante (client.upload_file).
    404 machine/job sconosciuto; 409 non network-configured;
    422 job_id assente; 502 PrinterOfflineError."""
    _get_machine(machine_id)
    job_id = (body.job_id or "").strip()
    if not job_id:
        raise HTTPException(status_code=422, detail="job_id e' richiesto")
    job = _JOBS.get(job_id)
    if not job or not job.gcode_path:
        raise HTTPException(status_code=404, detail="job not found")
    gcode = Path(job.gcode_path)
    if not gcode.exists():
        raise HTTPException(status_code=404, detail="job gcode non disponibile")
    client = _require_client(machine_id)
    try:
        remote = await client.upload_file(str(gcode))
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    await asyncio.to_thread(_note_sent, machine_id, remote, job)
    return {"machine_id": machine_id, "remote_name": remote}


# ------------------------------------------------ coda di stampa (2026-11-21)


# materiali e colori delle stampe in coda (il G-code di un lavoro non cambia)
_QUEUE_FILAMENTS: Dict[str, list] = {}


def _queue_filaments(job: Job) -> list:
    if job.id not in _QUEUE_FILAMENTS:
        try:
            rows = fdm_slicer.gcode_filaments(job.gcode_path)
        except Exception:  # noqa: BLE001 - solo un'informazione in piu'
            rows = []
        _QUEUE_FILAMENTS[job.id] = [{"type": f["type"], "color": f["color"]} for f in rows if f["used"]]
    return _QUEUE_FILAMENTS[job.id]


def _queue_payload() -> dict:
    pqueue.prune(set(_JOBS.keys()))
    out = {}
    for mid, items in pqueue.all_queues().items():
        rows = []
        for it in items:
            job = _JOBS.get(it["job_id"])
            if not job:
                continue
            pv = job.preview or {}
            rows.append({"job_id": job.id, "name": job.name, "added": it["added"],
                         "est_time_min": pv.get("est_time_min"), "filament_g": pv.get("filament_g"),
                         "filaments": _queue_filaments(job)})
        if rows:
            out[mid] = rows
    return {"queues": out}


class _QueueAdd(BaseModel):
    job_id: str


@app.get("/api/queue")
def queue_list() -> dict:
    return _queue_payload()


@app.post("/api/queue")
def queue_add(body: _QueueAdd) -> dict:
    job = _JOBS.get(body.job_id)
    if not job or job.process != Process.FDM or job.status not in (JobStatus.READY, JobStatus.SENT):
        raise HTTPException(status_code=404, detail="stampa pronta non trovata")
    pqueue.add(job.machine_id, job.id)
    return _queue_payload()


@app.delete("/api/queue/{job_id}")
def queue_remove(job_id: str) -> dict:
    pqueue.remove(job_id)
    return _queue_payload()


@app.post("/api/queue/{machine_id}/move")
def queue_move(machine_id: str, job_id: str, delta: int = -1) -> dict:
    pqueue.move(machine_id, job_id, max(-1, min(1, delta)))
    return _queue_payload()


# ------------------------------------------------ riepilogo (2026-12-24)
# Per il telefono e la pagina Code: le macchine dell'utente con lo stato
# (services/overview.py) e le code, in una richiesta sola.

def _overview_machine(mid: str):
    """(descrizione, funzione che legge lo stato o None se non collegata)"""
    from .services.cnc import grbl_stream
    m = _effective_machine(mid)
    conn = conn_store.effective_connection(m)
    dialect, process = m.get("gcode_dialect") or "", str(getattr(m.get("process"), "value", m.get("process")))
    info = {"id": mid, "name": m.get("name"), "process": process, "kind": "none", "camera": False}

    async def grbl() -> dict:
        s = grbl_stream.get(mid)
        return overview_svc.from_grbl(s.info()) if s else overview_svc.status("idle")

    async def makera() -> dict:
        from .services.cnc import makera_play
        if makera_play.active(mid):
            return overview_svc.from_play(makera_play.state(mid))
        return overview_svc.from_makera(await asyncio.to_thread(cnc_machine.machine_status, m))

    async def galvo() -> dict:
        from .services.laser.galvo import session
        return overview_svc.from_galvo(session.state(m))

    async def printer() -> dict:
        return await printer_status(mid)

    if dialect == "smoothieware":
        if conn.get("host"):
            info.update(kind="makera", camera=bool((m.get("makera") or {}).get("camera", True)))
            return info, makera
    elif m.get("galvo"):
        info["kind"] = "galvo"
        return info, galvo
    elif conn.get("type") == "xtool" or _is_grbl_usb(m):
        # una xTool o una Grbl e' "collegata" quando ha indirizzo o porta
        if conn.get("host") or conn.get("port"):
            info["kind"] = "grbl"
            return info, grbl
    elif conn_store.is_network_configured(conn):
        info.update(kind="printer", camera=True)
        return info, printer
    return info, None


@app.get("/api/overview")
async def overview() -> dict:
    queues = _queue_payload()["queues"]
    ids = list(_mine_payload()["ids"])
    # una coda si vede sempre, anche se la stampante non e' fra le "mie"
    ids += [i for i in queues if i not in ids and i in MACHINES]
    rows = [_overview_machine(i) for i in ids]
    # il modulo laser della Makera e' la stessa macchina della CNC
    if any(i["kind"] == "makera" for i, _ in rows):
        rows = [(i, r) for i, r in rows if not (i["kind"] == "none" and str(
            MACHINES[i["id"]].gcode_dialect) == "makera_laser")]
    states = await overview_svc.collect([(i["id"], r) for i, r in rows if r])
    await asyncio.to_thread(_observe_usage, rows, states)
    off = overview_svc.status("not_configured")
    return {"machines": [{**i, "status": states.get(i["id"], off)} for i, _ in rows], "queues": queues}


# ------------------------------------------- ore e filamento (2026-12-27)

USAGE_TICK_S = 10.0        # lavori CNC e laser: sono gia' qui, non costa niente
USAGE_PRINTERS = 2         # stampanti in rete: ogni 20 secondi (anche per gli avvisi)


def _note_sent(machine_id: str, remote: Any, job: Job) -> None:
    try:
        usage_svc.sent(machine_id, str(remote or ""), (job.preview or {}).get("filament_g"))
    except OSError:      # e' solo un conteggio: non ferma l'invio
        log.warning("conteggio filamento: errore ignorato", exc_info=True)


def _observe_usage(rows: list, states: dict) -> None:
    for i, r in rows:
        if r and i["kind"] == "printer" and i["process"] == "fdm":
            st = states.get(i["id"]) or {}
            try:
                usage_svc.observe(i["id"], st)
            except (OSError, ValueError, TypeError, KeyError):
                log.warning("conteggio ore: errore ignorato", exc_info=True)
            _notify(i, st)


def _notify(i: dict, st: dict) -> None:
    try:
        notify_svc.observe(i["id"], i.get("name") or i["id"], i["process"], st)
    except Exception:      # un avviso non ferma ne' lo stato ne' il conteggio
        log.warning("avvisi: errore ignorato", exc_info=True)


def _local_outcome(mid: str, kind: str) -> Optional[dict]:
    """Com'e' finito l'ultimo lavoro CNC o laser avviato da FabCompass."""
    if kind == "makera":
        from .services.cnc import makera_play
        p = makera_play.state(mid)
        end, why = {"completed": "done", "stopped": "stopped", "failed": "error", "lost": "error",
                    "unverified": "error"}.get(str(p.get("phase"))), p.get("error")
    elif kind == "grbl":
        from .services.cnc import grbl_stream
        s = grbl_stream.get(mid)
        info = s.info() if s else {}
        end, why = {"finito": "done", "fermato": "stopped", "errore": "error"}.get(str(info.get("state"))), info.get("error")
    else:
        from .services.laser.galvo import session
        s = session.get(mid)
        job = s.job if s else {}
        end, why = {"done": "done", "stopped": "stopped", "error": "error"}.get(str(job.get("phase"))), job.get("error")
    return {"outcome": end, "detail": why} if end else None


_WATCH_OFF: set = set()      # controllo spento a mano: vale per la stampa in corso


async def _auto_watch(rows: list, states: dict) -> None:
    """Il controllo con la fotocamera parte da solo con la stampa, se scelto."""
    for i, _r in rows:
        mid, state = i["id"], (states.get(i["id"]) or {}).get("state")
        if state in ("idle", "error"):
            _WATCH_OFF.discard(mid)
        if state != "printing" or mid in _WATCH_OFF or fwatch.current(mid) or not fwatch.model_ready():
            continue
        want = await asyncio.to_thread(notify_svc.watch_for, mid)
        if want.get("on"):
            client = _require_client(mid)
            fwatch.start(mid, 30.0, bool(want.get("pause")), client.get_status, client.camera_snapshot, client.pause)


def _watch_event(mid: str, what: str) -> None:
    m = MACHINES.get(mid)
    notify_svc.watch_event(mid, m.name if m else mid, what)


fwatch.on_event = _watch_event


def _local_run(mid: str, kind: str) -> dict:
    """Lavoro CNC o laser avviato da FabCompass, senza chiedere alla macchina."""
    if kind == "makera":
        from .services.cnc import makera_play
        if makera_play.active(mid):
            return overview_svc.from_play(makera_play.state(mid))
    elif kind == "grbl":
        from .services.cnc import grbl_stream
        s = grbl_stream.get(mid)
        if s:
            return overview_svc.from_grbl(s.info())
    elif kind == "galvo":
        from .services.laser.galvo import session
        if session.get(mid) is not None:
            return overview_svc.from_galvo(session.state(_effective_machine(mid)))
    return overview_svc.status("idle")


def _observe_local(rows: list) -> None:
    for i, _r in rows:
        if i["process"] != "fdm" and i["kind"] in ("makera", "grbl", "galvo"):
            st = _local_run(i["id"], i["kind"])
            usage_svc.observe(i["id"], st)
            if st["state"] in ("idle", "error"):
                end = _local_outcome(i["id"], i["kind"])
                st = {**st, **end, "state": "error" if end["outcome"] == "error" else "idle"} if end else st
            _notify(i, st)


async def _usage_loop() -> None:
    """Conta le stampe anche senza pagine aperte."""
    n = 0
    while True:
        await asyncio.sleep(USAGE_TICK_S)
        n += 1
        try:
            rows = [_overview_machine(i) for i in _mine_payload()["ids"]]
            await asyncio.to_thread(_observe_local, rows)
            if n % USAGE_PRINTERS:
                continue
            rows = [(i, r) for i, r in rows if r and i["kind"] == "printer" and i["process"] == "fdm"]
            states = await overview_svc.collect([(i["id"], r) for i, r in rows])
            await asyncio.to_thread(_observe_usage, rows, states)
            await _auto_watch(rows, states)
        except Exception:
            log.warning("conteggio ore: errore ignorato", exc_info=True)


@app.get("/api/printers/{machine_id}/usage")
async def printer_usage(machine_id: str) -> dict:
    """Ore di stampa e kg di filamento: dalla stampante se li tiene lei,
    altrimenti contati da FabCompass (services/usage.py)."""
    m = _get_machine(machine_id)
    client = _require_client(machine_id) if m.process == Process.FDM else None
    if hasattr(client, "usage_totals"):
        try:
            usage_svc.from_printer(machine_id, await client.usage_totals())
        except PrinterOfflineError:
            pass      # spenta: valgono gli ultimi totali letti
    return {"machine_id": machine_id, **usage_svc.totals(machine_id)}


class _UsageBody(BaseModel):
    hours: Optional[float] = Field(default=None, ge=0, le=200000)
    kg: Optional[float] = Field(default=None, ge=0, le=20000)


@app.post("/api/printers/{machine_id}/usage")
def set_printer_usage(machine_id: str, body: _UsageBody) -> dict:
    """I totali che l'utente legge sul display: si continua da li'."""
    _get_machine(machine_id)
    usage_svc.correct(machine_id, body.hours, body.kg)
    return {"machine_id": machine_id, **usage_svc.totals(machine_id)}


def _presence_unless_fdm(machine_id: str, request: Request) -> None:
    # anche un laser o una CNC puo' essere collegato come "stampante"
    # (Moonraker, OctoPrint): dal telefono vale la stessa conferma
    m = MACHINES.get(machine_id)
    if m is not None and m.process != Process.FDM:
        _require_presence(request)


class _QueueStart(BaseModel):
    job_id: Optional[str] = None            # None = la prima della coda
    # bobina/testina per ogni filamento del file (come /printers/{id}/start)
    mapping: Optional[List[Optional[int]]] = None


_QUEUE_STARTING: set = set()


@app.post("/api/queue/{machine_id}/next")
async def queue_next(machine_id: str, request: Request, body: Optional[_QueueStart] = None) -> dict:
    """Carica e avvia una stampa in coda (dopo la conferma dell'utente che
    il piatto e' libero). Solo a stampante ferma, una alla volta: due
    tocchi (o due telefoni) non fanno partire due stampe."""
    _presence_unless_fdm(machine_id, request)
    if machine_id in _QUEUE_STARTING:
        raise HTTPException(status_code=409, detail="Sto già avviando una stampa su questa stampante.")
    _QUEUE_STARTING.add(machine_id)
    try:
        return await _queue_start(machine_id, body or _QueueStart())
    finally:
        _QUEUE_STARTING.discard(machine_id)
        overview_svc.forget(machine_id)


async def _queue_start(machine_id: str, body: _QueueStart) -> dict:
    items = pqueue.all_queues().get(machine_id) or []
    if not items:
        raise HTTPException(status_code=404, detail="coda vuota")
    client = _require_client(machine_id)
    try:
        st = await client.get_status()
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    if st.get("state") not in ("idle", "complete", "standby"):
        raise HTTPException(status_code=409, detail="La stampante non è libera: aspetta che finisca.")
    job_id = body.job_id or items[0]["job_id"]
    if not any(i["job_id"] == job_id for i in items):
        raise HTTPException(status_code=404, detail="Questa stampa non è più in coda.")
    job = _JOBS.get(job_id)
    if job and body.mapping is None and len((job.preview or {}).get("filament_g") or []) > 1:
        raise HTTPException(status_code=409, detail=(
            "È una stampa a più colori: aprila e avviala dalla pagina Stampa 3D per scegliere "
            "le bobine."))
    sent = await send_fdm_machine(machine_id, job_id=job_id, dry_run=False)
    remote = sent.get("remote_name")
    if not remote:
        raise HTTPException(status_code=409, detail="Questa stampante non si avvia via rete: usa la chiavetta.")
    prep = await _prestart_values(machine_id, client)
    extra: Dict[str, Any] = {"prepare": prep} if prep else {}
    if body.mapping is not None:
        extra["mapping"] = body.mapping
    try:
        await client.start(remote, **extra)
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    pqueue.remove(job_id)
    return {"started": job_id, **_queue_payload()}


@app.post("/api/printers/{machine_id}/start")
async def printer_start(machine_id: str, body: _FileBody, request: Request) -> dict:
    """Avvia la stampa del file remoto (client.start). 404/409/502;
    422 se file e' assente."""
    _get_machine(machine_id)
    _presence_unless_fdm(machine_id, request)
    file = (body.file or "").strip()
    if not file:
        raise HTTPException(status_code=422, detail="file e' richiesto")
    client = _require_client(machine_id)
    # scelte prima della stampa (fdm/prestart.py): solo a chi le accetta
    prep = await _prestart_values(machine_id, client)
    extra = {"prepare": prep} if prep else {}
    try:
        if body.mapping is not None:
            await client.start(file, mapping=body.mapping, **extra)
        elif body.ams_slot is not None:
            await client.start(file, ams_slot=body.ams_slot, **extra)
        else:
            await client.start(file, **extra)
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    return {"machine_id": machine_id, "ok": True}


@app.get("/api/printers/{machine_id}/filaments")
async def printer_filaments(machine_id: str) -> dict:
    """Bobine caricate sulla stampante (AMS + supporto esterno), per
    scegliere da quale stampare. Stampanti che non lo riportano -> []."""
    client = _require_client(machine_id)
    if not hasattr(client, "filaments"):
        return {"machine_id": machine_id, "filaments": []}
    try:
        await client.get_status()  # aggiorna il report (A1/P1: merge MQTT)
        filaments = client.filaments()
        if inspect.isawaitable(filaments):  # Moonraker: query HTTP
            filaments = await filaments
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    return {"machine_id": machine_id, "filaments": filaments}


@app.get("/api/printers/{machine_id}/light")
async def printer_light(machine_id: str) -> dict:
    """Stato della luce: {supported, on}. supported=false se la stampante
    non ha una luce comandabile; on=null se lo stato non è noto."""
    client = _require_client(machine_id)
    try:
        supported = await client.has_light()
        on = await client.light_is_on() if supported else None
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    return {"machine_id": machine_id, "supported": bool(supported), "on": on}


class _LightBody(BaseModel):
    on: bool


@app.post("/api/printers/{machine_id}/light")
async def set_printer_light(machine_id: str, body: _LightBody) -> dict:
    """Accende (on=true) o spegne (on=false) la luce della stampante."""
    client = _require_client(machine_id)
    try:
        await client.set_light(body.on)
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    return {"machine_id": machine_id, "on": body.on}


@app.post("/api/printers/{machine_id}/pause")
async def printer_pause(machine_id: str) -> dict:
    """Mette in pausa la stampa in corso (client.pause)."""
    client = _require_client(machine_id)
    notify_svc.note_command(machine_id, "pause")
    try:
        await client.pause()
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    return {"machine_id": machine_id, "ok": True}


@app.post("/api/printers/{machine_id}/resume")
async def printer_resume(machine_id: str, request: Request) -> dict:
    """Riprende una stampa in pausa (client.resume)."""
    _presence_unless_fdm(machine_id, request)
    client = _require_client(machine_id)
    notify_svc.note_command(machine_id, "resume")
    try:
        await client.resume()
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    return {"machine_id": machine_id, "ok": True}


@app.post("/api/printers/{machine_id}/cancel")
async def printer_cancel(machine_id: str) -> dict:
    """Annulla/ferma la stampa in corso (client.cancel)."""
    client = _require_client(machine_id)
    notify_svc.note_command(machine_id, "cancel")
    try:
        await client.cancel()
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    return {"machine_id": machine_id, "ok": True}


_CAMERA_BOUNDARY = "orcaforgeframe"


@app.get("/api/printers/{machine_id}/cameras")
async def printer_cameras(machine_id: str) -> dict:
    """Tutte le fotocamere della stampante [{id, name}] (es. U1: interna
    + webcam USB configurate)."""
    client = _require_client(machine_id)
    try:
        cams = await client.cameras()
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    return {"machine_id": machine_id, "cameras": cams}


@app.get("/api/printers/{machine_id}/camera/snapshot")
async def printer_camera_snapshot(machine_id: str, camera: Optional[str] = None) -> Response:
    """Un fotogramma JPEG della fotocamera (?camera=<id> da /cameras;
    default la prima). 404/409 come gli altri controlli; 502 {detail} se
    la fotocamera non e' disponibile."""
    client = _require_client(machine_id)
    try:
        frame = await client.camera_snapshot(camera)
    except Exception as exc:
        raise _conn_http_error(exc) from exc
    return Response(
        content=frame, media_type=_image_type(frame), headers={"Cache-Control": "no-store"}
    )


class _TimelapseBody(BaseModel):
    interval: float = 20.0
    camera: Optional[str] = None


@app.get("/api/printers/{machine_id}/timelapse")
def printer_timelapse(machine_id: str) -> dict:
    """Registrazione in corso (o null) e timelapse fatti per la stampante."""
    _effective_machine(machine_id)
    rec = tl.current(machine_id)
    return {"recording": rec.info() if rec else None, "videos": tl.videos(machine_id)}


@app.post("/api/printers/{machine_id}/timelapse/start")
async def printer_timelapse_start(machine_id: str, body: _TimelapseBody) -> dict:
    """Scatta una foto ogni `interval` secondi mentre la stampante stampa;
    alla fine della stampa monta l'animazione."""
    if not 5 <= body.interval <= 600:
        raise HTTPException(status_code=422, detail="intervallo fra 5 e 600 secondi")
    client = _require_client(machine_id)
    rec = tl.start(machine_id, body.interval, body.camera, client.get_status,
                   client.camera_snapshot)
    return {"recording": rec.info()}


@app.post("/api/printers/{machine_id}/timelapse/stop")
def printer_timelapse_stop(machine_id: str) -> dict:
    rec = tl.stop(machine_id)
    return {"recording": rec.info() if rec else None}


@app.get("/api/timelapse/{name}")
async def timelapse_file(name: str, download: bool = False) -> Response:
    """Video MP4 H.264 (si apre con un doppio clic in Windows); i vecchi
    WebP animati si convertono la prima volta. Range supportato (il
    lettore va avanti e indietro)."""
    p = await asyncio.to_thread(tl.video_path, name)
    if not p:
        raise HTTPException(status_code=404, detail="timelapse non trovato")
    return FileResponse(p, media_type="video/mp4", filename=f"{name}.mp4" if download else None,
                        content_disposition_type="attachment" if download else "inline")


@app.get("/api/timelapse/{name}/poster")
async def timelapse_poster(name: str) -> Response:
    """Immagine ferma (l'ultimo fotogramma, la stampa finita): il video
    parte solo quando lo si clicca."""
    p = await asyncio.to_thread(tl.poster_path, name)
    if not p:
        raise HTTPException(status_code=404, detail="timelapse non trovato")
    return Response(content=p.read_bytes(), media_type="image/jpeg")


@app.delete("/api/timelapse/{name}")
def timelapse_delete(name: str) -> dict:
    if not tl.delete(name):
        raise HTTPException(status_code=404, detail="timelapse non trovato")
    return {"ok": True}


class _WatchBody(BaseModel):
    interval: float = 30.0
    auto_pause: bool = False


@app.get("/api/printers/{machine_id}/watch")
def printer_watch(machine_id: str) -> dict:
    """Controllo errori con la fotocamera: stato e modello."""
    _effective_machine(machine_id)
    w = fwatch.current(machine_id)
    return {"watch": w.info() if w else None, "model": fwatch.download_state()}


@app.post("/api/watch/model/download")
async def watch_model_download() -> dict:
    """Scarica (una volta) il modello di Obico, ~200 MB, verificato con SHA-256."""
    if not fwatch.model_ready() and not fwatch.download_state()["running"]:
        asyncio.get_running_loop().run_in_executor(None, fwatch.download)
    return fwatch.download_state()


@app.post("/api/printers/{machine_id}/watch/start")
async def printer_watch_start(machine_id: str, body: _WatchBody) -> dict:
    if not 10 <= body.interval <= 600:
        raise HTTPException(status_code=422, detail="intervallo fra 10 e 600 secondi")
    client = _require_client(machine_id)
    try:
        w = fwatch.start(machine_id, body.interval, body.auto_pause, client.get_status,
                         client.camera_snapshot, client.pause)
    except fwatch.WatchError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"watch": w.info()}


@app.post("/api/printers/{machine_id}/watch/stop")
def printer_watch_stop(machine_id: str) -> dict:
    _WATCH_OFF.add(machine_id)
    w = fwatch.stop(machine_id)
    return {"watch": w.info() if w else None}


@app.get("/api/printers/{machine_id}/camera/stream")
async def printer_camera_stream(machine_id: str, camera: Optional[str] = None) -> Response:
    """Stream MJPEG (multipart/x-mixed-replace, usabile in <img src>).
    Il primo frame e' letto prima di rispondere: se la fotocamera non e'
    disponibile si ottiene un 502 {detail} invece di uno stream vuoto."""
    client = _require_client(machine_id)
    frames = client.camera_frames(camera)
    try:
        first = await frames.__anext__()
    except Exception as exc:
        await frames.aclose()
        raise _conn_http_error(exc) from exc

    def part(jpeg: bytes) -> bytes:
        return (
            f"--{_CAMERA_BOUNDARY}\r\nContent-Type: {_image_type(jpeg)}\r\n"
            f"Content-Length: {len(jpeg)}\r\n\r\n"
        ).encode("ascii") + jpeg + b"\r\n"

    async def body():
        try:
            yield part(first)
            async for jpeg in frames:
                yield part(jpeg)
        except Exception as exc:  # stream interrotto: chiude e basta
            log.info("camera %s: stream terminato (%s)", machine_id, exc)
        finally:
            await frames.aclose()

    return StreamingResponse(
        body(),
        media_type=f"multipart/x-mixed-replace; boundary={_CAMERA_BOUNDARY}",
        headers={"Cache-Control": "no-store"},
    )


# --- La pagina di FabCompass servita dal motore (beta con installatore) -----
# Nella versione installata non c'e' Vite: il motore serve anche la pagina
# (frontend/dist, cartella in ORCAFORGE_UI_DIR) dallo stesso indirizzo delle
# API, cosi' non servono CORS ne' un secondo server. Tutto cio' che non e'
# /api o un file vero torna index.html (i link come /fdm?job=… funzionano).
# Va registrata per ULTIMA: le rotte delle API hanno la precedenza.
mimetypes.add_type("application/manifest+json", ".webmanifest")
_UI_DIR = Path(os.environ["ORCAFORGE_UI_DIR"]) if os.environ.get("ORCAFORGE_UI_DIR") else None


if _UI_DIR is not None and (_UI_DIR / "index.html").is_file():
    @app.get("/{path:path}", include_in_schema=False)
    def _ui(path: str) -> Response:
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        base = _UI_DIR.resolve()
        f = (base / path).resolve() if path else base / "index.html"
        if not path or base not in f.parents or not f.is_file():
            f = base / "index.html"
        media = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.name == "sw.js":      # il registro di Windows puo' dire altro
            media = "text/javascript"
        cache = "no-store" if f.name in ("index.html", "sw.js") else "public, max-age=31536000, immutable"
        return Response(content=f.read_bytes(), media_type=media, headers={"Cache-Control": cache})
