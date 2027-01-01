"""Percorsi e costanti del motore."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PROFILES_DIR = BASE_DIR / "profiles"
# Profili ufficiali di OrcaSlicer inclusi nell'installatore (fdm/presets.py)
ORCA_PROFILES_DIR = BASE_DIR / "orca_profiles"

DATA_DIR = Path.home() / ".orcaforge"
DESIGNS_DIR = DATA_DIR / "designs"
GCODE_DIR = DATA_DIR / "gcode"
# Lavori salvati (services/jobstore.py): un file <id>.json.gz per job, cosi'
# non si perdono al riavvio del motore.
JOBS_DIR = DATA_DIR / "jobs"
# Macchine aggiunte dall'utente (catalogo OrcaSlicer, CNC/laser Grbl a
# mano): un JSON per macchina, caricate dopo quelle di engine/profiles.
USER_MACHINES_DIR = DATA_DIR / "machines"
# Calibrazioni guidate FDM salvate (services/fdm/calibration.py):
# {machine_id: {profilo filamento: {temperature, flow_ratio, ...}}}
CALIBRATIONS_PATH = DATA_DIR / "calibrations.json"
# Scelte FDM per stampante (services/fdm/purge.py): {machine_id: {"purge": ...}}
FDM_PREFS_PATH = DATA_DIR / "fdm_prefs.json"
# quale IA disegna i pezzi su misura: Claude Code o un server locale (2026-12-15)
AI_PREFS_PATH = DATA_DIR / "ai_assistant.json"
# Colori sul metallo del laser MOPA (laser/metal_color.py): {machine_id: {grid, colors}}
LASER_COLORS_PATH = DATA_DIR / "laser_colors.json"
# Le macchine dell'utente mostrate in Profili (services/my_machines.py)
MY_MACHINES_PATH = DATA_DIR / "my_machines.json"
# Correzioni dell'utente ai profili (area, velocita', potenza max lette dalla
# macchina: services/machine_tweaks.py)
MACHINE_TWEAKS_PATH = DATA_DIR / "machine_tweaks.json"
# «Com'e' andata?» dopo un lavoro (services/outcomes.py)
OUTCOMES_PATH = DATA_DIR / "outcomes.json"
# ore di stampa e filamento per stampante (services/usage.py)
USAGE_PATH = DATA_DIR / "usage.json"
# avvisi e telefoni che ricevono le notifiche (services/notify.py)
NOTIFY_PATH = DATA_DIR / "notify.json"
# Controlli prima di usare una macchina (services/readiness.py)
READINESS_PATH = DATA_DIR / "readiness.json"
# Modalita' server e accesso dal telefono (services/server_mode.py). La legge
# anche la finestra Tauri: stesso percorso in src-tauri/src/lib.rs
SERVER_PATH = DATA_DIR / "server.json"
# Mappe del piano CNC (cnc/autolevel.py): <machine_id>.json
HEIGHTMAPS_DIR = DATA_DIR / "heightmaps"
# Timelapse delle stampe (services/timelapse.py): animazioni WebP + foto
TIMELAPSE_DIR = DATA_DIR / "timelapse"
# Oggetti copiati dal video del telefono (services/scan3d)
SCANS_DIR = DATA_DIR / "scansioni"
# Coda di stampa (services/print_queue.py)
QUEUE_PATH = DATA_DIR / "queue.json"
# Mappe (services/maps.py): copia dei dati gia' scaricati (quote e
# OpenStreetMap) e mappe di una nazione scaricate per usarle senza rete
MAPS_CACHE_DIR = DATA_DIR / "cache" / "maps"
MAPS_LOCAL_DIR = DATA_DIR / "maps"
# Modelli scaricati su richiesta (ritaglio foto, controllo errori di stampa)
MODELS_DIR = Path(os.environ.get("ORCAFORGE_MODELS_DIR", DATA_DIR / "models"))
# File pronti per la stampa da portare altrove (chiavetta USB, slicer del
# produttore): cartella visibile all'utente in Documenti.
EXPORT_DIR = Path.home() / "Documents" / "FabCompass"

# Connessioni stampanti (overlay sul profilo, wave 6-2): file JSON
# {machine_id: {type, host, port?, uuid?, access_code?}}.
CONNECTIONS_CONFIG_PATH = Path.home() / ".orcaforge" / "connections.json"

# Credenziali personali dei portali (chiave Thingiverse, token MakerOnline):
# inserite dall'utente nella pagina "Account portali" (services/credentials.py).
CREDENTIALS_PATH = Path.home() / ".orcaforge" / "credentials.json"

# Spoolman (gestore bobine open-source): URL del server dell'utente,
# {"url": "http://host:7912"} (services/spoolman.py).
SPOOLMAN_CONFIG_PATH = Path.home() / ".orcaforge" / "spoolman.json"

# Magazzino dell'utente: scorte di materiali e utensili con quantità
# (services/inventory.py).
INVENTORY_PATH = Path.home() / ".orcaforge" / "inventory.json"

# Bobine di filamento gestite da FabCompass (2026-11-22, services/spools.py):
# {"spools": [...]}. Spoolman e' facoltativo: se collegato le bobine si
# sincronizzano (campo spoolman_id).
SPOOLS_PATH = Path.home() / ".orcaforge" / "spools.json"

# Retention job: massimo job tenuti in _JOBS (oltre soglia i piu' vecchi
# vengono evitti, con pulizia di cartella G-code e design file).
MAX_JOBS = 50
# Prune orphan: eta' (giorni) oltre la quale una sottocartella G-code non
# referenziata da job live viene eliminata.
JOB_DIR_MAX_AGE_DAYS = 7
# Upload: dimensione massima (MB) accettata dai POST; se superata -> HTTP 413.
MAX_UPLOAD_MB = 512
# Video di «Copia un oggetto» (services/scan3d): un minuto in 4K sta sotto 1 GB
MAX_VIDEO_MB = 1500

for _p in (DATA_DIR, DESIGNS_DIR, GCODE_DIR, JOBS_DIR):
    _p.mkdir(parents=True, exist_ok=True)
