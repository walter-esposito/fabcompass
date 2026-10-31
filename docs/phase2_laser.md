# Fase 2 — Laser (Mecpow X5 Pro + modulo Makera)

Aggiornato: 2026-10-29. Flotta target: **Mecpow X5 Pro** (laser, in consegna),
**Genmitsu 3018-REX-CNC** (CNC desktop Grbl) e **modulo laser Makera**
(fallback M321..M325).

## Obiettivo fase 2
Portare il laser nel flusso unificato OrcaForge: import 2D (DXF/SVG) →
operazioni laser (`engrave_2d`, `profile`) → G-code dialetto **Grbl laser**
(LightBurn-compatible) → preview 3D + pannello G-code nella pagina Laser.
La Mecpow X5 Pro è la macchina laser di riferimento (dialetto Grbl laser);
il modulo Makera entra come fallback (dialetto M321..M325, fase 2b).

## Contratto API laser (engine :8000)
Endpoint speculari al CNC, prefisso `/api/laser`:
- `POST /api/laser/jobs` — multipart: `file` (DXF/SVG), `machine_id`
  (default `mecpow_x5pro`), `operations` csv (es. `engrave_2d,profile`);
  **query param opzionale `power: float = 0`** (0 = default macchina,
  >0 = potenza 0-100% imposta su ogni operazione).
- `GET /api/laser/jobs` — job laser (filtrati per `process=laser`).
- `GET /api/laser/jobs/{id}` — dettaglio job (stesso shape di Job CNC).
- `GET /api/laser/jobs/{id}/gcode` — G-code (text/plain, file `.nc`).
- `GET /api/laser/jobs/{id}/preview` — stesso shape del preview CNC:
  `unit`, `machine_id`, `paths[{type,tool,points,z=0}]`, `est_time_min`.
- `POST /api/laser/machines/{machine_id}/send?job_id=&dry_run=` — invio
  (dry-run di default).

Note: i job laser convivono con quelli CNC nello stesso storage in-memory
(`process=laser`); le liste sono filtrate per processo. `GET /api/machines`
restituisce **TUTTE** le macchine (cnc + laser): le pagine frontend filtrano
client-side per `process`.

## Implementazione engine (`app/services/laser/`)
- **`laser_post.py` — `GrblLaserPost`** (dialetto Grbl laser,
  LightBurn-compatible). Convenzioni G-code:
  - laser on: **`M3 S<potenza %>`** — S = potenza in % (MAI rpm mandrino);
    code on/off e unità di potenza dal profilo (extra "laser"),
    default M3/M5 e "percent";
  - laser off: **`M5`**;
  - dwell: **`G4 P<ms>`** (Grbl: millisecondi);
  - inizio: `G21` (mm), `G90` (assolute), `G17` (piano XY);
  - fine programma: `M5` + **`M2`** (deduplicato se l'ultima op è già
    chiusa con laser off);
  - **senza G94** (il feed è sempre in mm/min).
- **`pipeline.py`** — pipeline per operazioni:
  - `engrave_2d`: incisione sul contorno **tale e quale** (raggio laser
    trascurabile, nessun offset);
  - `profile`: taglio laser con offset **esterno** di kerf/2 (il "diameter"
    del tool laser = kerf in mm, es. 0.15);
  - `pocket`/`drill`/`engrave_3d`: non implementati (fase 2+) → emettono un
    commento nel G-code, nessun movimento;
  - risoluzione potenza: `op.power` → `default_power` del profilo → 60%;
  - riuso dal modulo cnc: `load_contours`, `offset_contour`,
    `_estimate_minutes`; nessun asse Z (laser a z=0).
- **`machine.py`** — I/O macchina (send con dry-run).
- Profili: `profiles/machines/mecpow_x5pro.json` (extra "laser": max_power_w
  10, wavelength_nm 550, power_unit "percent", default_power 60 —
  PLACEHOLDER da confermare), `genmitsu_3018_rex.json` (CNC, dialetto Grbl),
  `makera_z1pro_laser.json` (fallback Makera). Tool laser in
  `profiles/tools/default.json`: `laser_mecpow` / `laser_makera` (kerf 0.15).
- **Fallback `makera_laser`**: se il profilo ha postprocessor `makera_laser`,
  l'output resta Grbl-laser con nota in header
  (`; NOTE: dialetto Makera laser (M321..M325) non ancora implementato`) —
  implementazione dedicata in fase 2b.

## Implementazione frontend
- **`LaserPage`** (sostituisce lo stub, `features/laser/`): speculare a
  CncPage — select macchine filtrata su `process === "laser"` (da
  `api.machines()`, filtro client-side), operazioni csv con default
  `engrave_2d,profile`, input **potenza** 0-100 con hint "0 = default
  macchina" (state `power`, default 0 → query `?power=...` solo se >0),
  upload `.dxf`/`.svg`, bottone "Genera toolpath laser" →
  `createLaserJob(file, machineId, ops, power)`, preview 3D (riuso di
  `ToolpathViewer` via import da `features/cnc` — in fase 1 si sposterà in
  `ui/` condivisa) + pannello G-code con refresh. Stesso pattern di errore
  di CncPage ("Engine non raggiungibile…").
- **`api/client.ts`**: metodi laser speculari a CNC — `laserJobs()`,
  `laserJob(id)`, `laserGcode(id)`, `createLaserJob(file, machineId,
  operations, power?)`, `sendLaser(machineId, jobId, dryRun?)`.
- **`types.ts`**: `Operation.power?: number | null` (potenza laser %);
  `MachineProfile.laser?` (`max_power_w`, `wavelength_nm`, `power_unit`,
  `default_power`, extra).
- **`CncPage`**: select macchine filtrata su `process === "cnc"` (prima
  mostrava anche le macchine laser).
- **`ProfilesPage`**: badge `process` (cnc/laser) per ogni macchina +
  potenza max laser (`m.laser?.max_power_w` W); lo stile `.badge-*` è in
  `src/index.css`.

## Validazione
- Engine: `pytest` **10/10** (5 CNC esistenti + 5 laser) + smoke API laser
  E2E OK (job → gcode → preview).
- Frontend: `npm run build` (tsc strict + noUnusedLocals, vite) **OK**.

## Aperture / TODO
- **Makera laser M321..M325 (fase 2b)**: post-processor dedicato quando
  arrivano le specifiche del modulo Makera (manuali in arrivo).
- **Lunghezza d'onda X5 Pro**: profilo placeholder a 550 nm — da confermare
  (445 nm blu è il valore atteso sul modulo standard, verificare sulla
  scheda laser reale).
- **Kerf**: 0.15 mm placeholder (diameter tool laser) — da misurare con
  taglio prova per calibrare l'offset di `profile`.
- **Profili LightBurn**: allineare potenza/velocità per materiale
  (legno 3/5/9 mm) sui profili LightBurn della X5 Pro.
- Bed/area di lavoro X5 Pro da confermare (profilo `bed` vuoto).
- (fase 2+) import raster (PNG/JPG), `pocket`/`drill`/`engrave_3d`, blocco
  materiali pericolosi (PVC/ABS) con avviso.