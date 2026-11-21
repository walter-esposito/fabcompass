"""Modelli dati condivisi (core, indipendente dal processo)."""

from __future__ import annotations

from enum import Enum
from typing import Optional, List

from pydantic import BaseModel, ConfigDict, Field


class Process(str, Enum):
    FDM = "fdm"
    CNC = "cnc"
    LASER = "laser"


class OperationType(str, Enum):
    PROFILE = "profile"
    POCKET = "pocket"
    DRILL = "drill"
    ENGRAVE_2D = "engrave_2d"
    ENGRAVE_3D = "engrave_3d"
    VCARVE = "vcarve"            # incisione con la fresa a V che segue la larghezza delle forme


class JobStatus(str, Enum):
    DRAFT = "draft"
    READY = "ready"
    SENT = "sent"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    ERROR = "error"      # FDM: slicing fallito / OrcaSlicer assente (job.error)


class MachineProfile(BaseModel):
    # extra="allow": i profili JSON possono portare campi aggiuntivi (es. air_assist,
    # work_origin) che l'engine traspare al post-processor.
    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    brand: str
    model: str
    process: Process
    bed: dict = Field(default_factory=dict)          # {"x": mm, "y": mm, "z": mm}
    home_origin: str = "min"
    gcode_dialect: str = "grbl"
    postprocessor: str = "grbl_generic"
    spindle: dict = Field(default_factory=dict)      # {"max_rpm": int}
    connection: dict = Field(default_factory=dict)   # {"type": "usb"|"network", "port": "COM3", "host": "", "port_no": 9000}
    limits: dict = Field(default_factory=dict)       # {"max_feed": mm/min, ...}
    notes: str = ""


class Tool(BaseModel):
    id: str
    name: str
    type: str = "endmill"                            # endmill | vbit | drill
    diameter: float = 3.0                            # mm
    flute_count: int = 2
    length: float = 0.0                              # mm
    max_rpm: int = 10000
    feeds: dict = Field(default_factory=dict)        # {"profile": 1000, "pocket": 500, "engrave": 2000}  # mm/min
    angle: Optional[float] = None                    # fresa a V: angolo pieno in gradi
    notes: str = ""


class Material(BaseModel):
    id: str
    name: str
    thickness: float = 0.0                           # mm
    feeds: dict = Field(default_factory=dict)
    safe: bool = True
    notes: str = ""
    # processi con cui si lavora ("cnc", "laser"); vuoto = tutti
    processes: List[str] = Field(default_factory=list)
    # CNC: profondita' massima per passata (mm) per materiali duri (metalli,
    # vetroresina); None = regola generale della pagina guidata
    max_stepdown: Optional[float] = None


class Operation(BaseModel):
    type: OperationType = OperationType.PROFILE
    tool_id: str
    depth: float = 0.0                               # mm sotto zero
    stepdown: float = 0.0                            # mm per passata (0 = singola)
    feed: Optional[float] = None                     # mm/min (override)
    rapid: bool = True
    clear_z: float = 5.0
    power: Optional[float] = None                    # laser: potenza 0-100% (ignorato dai processi CNC)
    # CNC (2026-11-21): ponticelli che tengono il pezzo, tacche negli angoli
    # interni per gli incastri, passo laterale delle tasche (mm, None = 40%)
    tabs: bool = False
    dogbone: bool = False
    stepover: Optional[float] = None


class Job(BaseModel):
    id: str
    name: str
    process: Process
    design_file: str
    machine_id: str
    operations: List[Operation] = Field(default_factory=list)
    status: JobStatus = JobStatus.DRAFT
    created: str = ""
    error: Optional[str] = None  # FDM: motivo del fallimento (status ERROR)
    gcode_path: Optional[str] = None
    preview: Optional[dict] = None
    # Import progetto (wave 1A): metadati opzionali, popolati da
    # POST /api/imports/prepare (None per i job dei POST esistenti).
    source: Optional[dict] = None        # {url?, title?, author?, license?, tags: [str], imported_at}
    # Supporti FDM (query ?supports=on|off|auto): forma esatta
    # {"supports": "on"|"off"|"auto", "enable_support": true|false|null,
    # "support_type": "normal"|"tree"|null}; None se il job e' nato senza
    # parametri (campo assente dalle risposte API: main._job_payload).
    process_overrides: Optional[dict] = None
    notes: Optional[dict] = None         # {instructions: str, finishing: str}
    dimensions: Optional[dict] = None    # {width_mm, depth_mm, height_mm, fits_bed: bool, bed: {x,y,z}}
    tools: Optional[List[str]] = None    # codici utensile in ordine di apparizione (es. ["T1", "T2"])
    attachments: Optional[List[dict]] = None  # [{name, size, index}]: index 0-based, path mai esposti
