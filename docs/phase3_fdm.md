# Fase 3 — FDM (OrcaSlicer CLI in headless)

Aggiornato: 2026-10-30. Motore di slicing: **OrcaSlicer** (AGPL-3.0) invocato
come CLI esterna da `engine/app/services/fdm/` — componente separato per
rispetto del copyleft.

## Obiettivo fase 3
Portare l'FDM nel flusso unificato FabCompass: import 3D
(.3mf/.stl/.obj/.ply) → slicing **OrcaSlicer CLI** → G-code Marlin/RepRap +
preview 3D layer per layer nella pagina FDM.

## Dialetto CLI OrcaSlicer (verificato dal sorgente)
Fonte: repo `OrcaSlicer/OrcaSlicer`, versione corrente **v2.4.2** —
`src/libslic3r/PrintConfig.cpp` (option table `cli_actions_config_def`,
`cli_transform_config_def`, `cli_misc_config_def`), `src/OrcaSlicer.cpp`
(parsing/help, naming output), `tests/cli/*.sh` (invocazioni di riferimento).
Confidenza **ALTA** (letto dal sorgente, non da wiki/README).

    orca-slicer [OPTIONS] [file.3mf/file.stl ...]

- `--datadir <dir>` — data directory per i settaggi (FabCompass la isola per
  job, vuota);
- `--load-settings "machine.json;process.json"` — preset caricati in
  sequenza, separati da `;`. I preset **standalone** (tipo `"machine"`/
  `"process"`, `from: "User"`) funzionano con datadir vuota a patto che
  il process esponga in `compatible_printers` il valore di `inherits`
  della machine (v2.4.2: check di compatibilità process/printer,
  altrimenti exit `CLI_PROCESS_NOT_COMPATIBLE` = -17 senza dettagli);
- `--load-filaments "f1.json;f2.json"` — non usato (filamenti nel .3mf);
- `--slice 0` — 0 = tutte le plates, `i` = plate i;
- `--outputdir <dir>` — i file di output vanno in `<dir>`, incluso il
  G-code **`<dir>/plate_N.gcode`** (N = indice plate, da 1);
- flag extra verificati: `--no-check` (salta le validazioni mesh),
  `--strict` (incompatibile con `--no-check`), `--export-3mf <file>`,
  `--export-statistics`, `--arrange`/`--rotate`/`--scale`/`--repair`/
  `--orient` (trasformazioni pre-slice), `--help`;
- convenzione nomi flag: `--` + key con `_` → `-` (`no_check` →
  `--no-check`);
- **exit code**: 0 = ok, -2 = parametri non validi, -17 = process non
  compatibile con la machine, -100 = errore slicing (modulo 256 nel
  shell: 254 / 156); l'engine tratta `!= 0` come errore;
- `result.json` viene scritto **solo su Linux**: su Windows l'esito si
  legge dall'exit code e dai log (l'engine usa `capture_output`);
- naming output G-code: `plate_N.gcode` (N=1 per modelli con plate unica);
  l'engine fa fallback a `*.gcode` se il nome esatto non c'è.

`cli_args` scelte (profilo `fdm_generic.json`, template con placeholder
`{input}`, `{output}`, `{datadir}`, `{machine_json}`, `{process_json}`):

    ["--datadir", "{datadir}",
     "--load-settings", "{machine_json};{process_json}",
     "--slice", "0",
     "--outputdir", "{output}",
     "{input}"]

## Contratto API FDM (engine :8000)
Endpoint speculari al laser, prefisso `/api/fdm`:
- `POST /api/fdm/jobs` — multipart: `file` (.3mf/.stl/.obj/.ply),
  `machine_id` (default `fdm_generic`). **Comportamento d'errore**: se
  OrcaSlicer è assente o lo slicing fallisce, il job viene salvato con
  `status="error"` + `error` (testo con suggerimento `ORCASLICER_PATH`) e
  la risposta resta **HTTP 201** (mai 500): la UI mostra il problema nel
  job stesso. Su slicing ok: `status="ready"`, `gcode_path`, `preview`.
- `GET /api/fdm/jobs` — job FDM (filtrati per `process=fdm`).
- `GET /api/fdm/jobs/{id}` — dettaglio job.
- `GET /api/fdm/jobs/{id}/gcode` — G-code (text/plain).
- `GET /api/fdm/jobs/{id}/preview` — shape CNC/laser + `layers` (array di
  Z in mm): `unit`, `machine_id`, `paths[{type:"fdm",tool,points,rapid}]`,
  `est_time_min`, `layers`.
- `POST /api/fdm/machines/{machine_id}/send?job_id=&dry_run=` — invio
  (reuse del sender CNC; dry-run di default).

Note: i job FDM convivono con CNC/laser nello stesso storage in-memory
(`process=fdm`); le liste sono filtrate per processo. `GET /api/machines`
restituisce TUTTE le macchine: le pagine filtrano client-side.

## Implementazione engine (`app/services/fdm/`)
- **`slicer.py`** — driver CLI:
  - `find_slicer(machine)`: ordine di ricerca
    (1) variabile `machine.slicer.env` (default `ORCASLICER_PATH`),
    (2) `machine.slicer.search_paths` con espansione `%ENV%`/`~`
    (su Windows prova anche `*.exe`), (3) `shutil.which("OrcaSlicer")`;
    ritorna il percorso o `None`;
  - `run_slicer(machine, input_path, work_dir, timeout)`: crea in
    `work_dir` la cartella-job (`machine.json`, `process.json`, `datadir/`,
    `out/`), esegue `subprocess.run([exe, ...cli_args])` con
    `capture_output` + `timeout` (default `slicer.timeout` = 600 s);
    ritorna `{"gcode_path", "stdout_tail", "stderr_tail"}`;
    `FdmSlicerError` con il tail del log se: binario assente (messaggio
    standard con `ORCASLICER_PATH`), exit code `!= 0`, timeout, o .gcode
    non prodotto;
  - `build_cli_args(...)`: espansione letterale dei placeholder nel
    template del profilo;
  - preset JSON minimi "standalone": `machine.json` con `name` (riusato
    in `inherits`, "lineage" del check di compatibilità), `printable_area`
    (da `bed`), `printable_height`, `layer_change_gcode: "G92 E0"`,
    `nozzle_diameter` (da `nozzle.diameter`); `process.json` con
    `compatible_printers` = [`inherits` della machine] (obbligatorio in
    v2.4.2, altrimenti exit -17) + extra opzionali da `slicer.process`
    (valori come stringa);
- **`pipeline.py`** —
  - `generate(design_path, machine)`: cartella-job `GCODE_DIR/fdm_<uuid8>/`,
    esecuzione OrcaSlicer, lettura `out/plate_1.gcode` (fallback `*.gcode`),
    parsing preview; ritorna `{"gcode", "gcode_path", "preview"}`;
  - `parse_gcode(text, machine_id)`: G-code → preview FDM. Convenzioni:
    G0 / G1 senza E = travel (`rapid=true`), G1 con E>0 = estrusione
    (`rapid=false`), cambio Z = layer, `T0/T1` = tool, **M82/M83** gestiti
    (E assoluta/relativa; un retract in M82 = travel), G90/G91 tollerati,
    feed F in mm/min (default 6000), unit mm; `est_time_min` =
    SUM(lunghezza/feed); paths raggruppati per (tool, tipo, layer) con
    punto di partenza incluso (i travel restano visibili).
- **`models.py`** (aggiunta): `JobStatus.ERROR = "error"` (usato solo da FDM)
  e `Job.error: Optional[str]` — nessuna modifica a CNC/laser.
- **`main.py`** (aggiunta): sezione FDM speculare al laser (vedi contratto
  sopra); su `Exception` in `generate` → job `ERROR` + `error` + 201.
- Profili: `profiles/machines/fdm_generic.json` (process `fdm`, bed
  220×220×250 e nozzle 0.4 **PLACEHOLDER** da aggiornare con la stampante
  reale; blocco `slicer` con executable/env/search_paths/cli_args/timeout).

## Implementazione frontend
- **`FdmPage`** (sostituisce lo stub, `features/fdm/`): speculare a CncPage —
  select stampanti filtrata su `process === "fdm"` (da `api.machines()`,
  filtro client-side), info bed/nozzle/slicer, upload
  `accept=".3mf,.stl,.obj,.ply"`, bottone "Genera G-code (OrcaSlicer)" →
  `createFdmJob(file, machineId)`. Se il job torna con `status="error"`:
  pannello "Errore OrcaSlicer" con `job.error` in evidenza (contiene il
  suggerimento `ORCASLICER_PATH`); altrimenti preview 3D (riuso di
  `ToolpathViewer` da `features/cnc`, palette di default: estrusione =
  colore "taglio", travel = rapid) + pannello G-code con refresh.
- **`features/fdm/types.ts`** (nuovo, locale): `FdmJob`
  (`Job` con `status: JobStatus | "error"` e `error?: string | null`),
  `FdmSlicerConfig`, `FdmMachine` (`MachineProfile` + `nozzle`/`slicer`).
  `src/types.ts` resta invariato (off-limits).
- **`api/client.ts`**: metodi FDM — `fdmJobs()`, `fdmJob(id)`,
  `fdmGcode(id)`, `createFdmJob(file, machineId)`,
  `sendFdm(machineId, jobId, dryRun?)`.

## Validazione
- Engine: `pytest` **22/22** (6 CNC + 6 laser + 10 FDM, E2E inclusa)
  con `ORCASLICER_PATH` impostata; senza slicer: 21 passed + 1 skipped.
  Test FDM: parser (layer/travel/estrusione, M82+retract, empty), ricerca
  slicer (assente → `None` + `FdmSlicerError` con messaggio standard,
  presente via env), template `cli_args`, preset macchina da profilo.
  E2E (STL → OrcaSlicer reale) gira solo con `ORCASLICER_PATH` impostata
  (skip in assenza). Verificato 2026-10-30 su v2.4.2 portatile: cube
  10×10×10 → `plate_1.gcode` (50 layer, ~97 KB), preview coerente.
- Smoke API: `POST /api/fdm/jobs` con STL + `fdm_generic` → **201** con
  `status="error"` e messaggio `ORCASLICER_PATH` (path errore verificata
  live, mai 500); `GET /api/fdm/jobs` filtra per process.
- Frontend: `npm run build` (tsc strict + noUnusedLocals, vite) **OK**.

## Aperture / TODO
- **2026-10-30: E2E FDM reale verificata** (v2.4.2 portatile, cube
  10×10×10 → `plate_1.gcode`, 50 layer): la CLI v2.4.2 rifiutava i
  preset standalone con exit -17 (`CLI_PROCESS_NOT_COMPATIBLE`,
  sorgente `src/OrcaSlicer.cpp`) — il process deve esporre
  `compatible_printers` contenente `inherits` della machine;
  `slicer.py` genera ora entrambi i campi (helper
  `_machine_preset_name`). `--slice` è headless: su Windows non serve
  `QT_QPA_PLATFORM=offscreen` (verificato empiricamente).
- **2026-10-29: OrcaSlicer v2.4.2 portatile installato** in
  `%LOCALAPPDATA%\orcaforge-tools\OrcaSlicer` (exe `orca-slicer.exe`);
  `ORCASLICER_PATH` accetta path all'exe o cartella (fix `find_slicer`).
- **Profilo generico**: bed 220×220×250 e nozzle 0.4 sono placeholder —
  da sostituire con la stampante reale (nuovo profilo + `cli_args`
  invariati).
- **Preset processo**: oggi `process.json` minimale (default OrcaSlicer:
  PLA generico). Per filamenti/layer height/qualità specifici:
  `slicer.process` nel profilo (es. `{"layer_height": "0.2"}`) oppure
  preset `.3mf` con filamenti nel modello.
- `.ply`: accettato dall'upload; OrcaSlicer supporta .3mf/.stl/.obj
  nativamente (best-effort per il resto).
- (fase 3+) selezione plate multipla (`--slice i`), `--arrange`/`--orient`
  pre-slice, `--export-statistics` per il tempo stimato dallo slicer
  (oggi stimato dal parser G-code), filamenti da `--load-filaments`.

## Review e hardening (2026-10-30)

Hardening del modulo FDM dopo code review completa ed E2E su file reali
(OrcaSlicer v2.4.2). Questa sezione aggiorna la sezione "Contratto API
FDM" sopra: `POST /api/fdm/jobs` risponde ora **202** con job `DRAFT`
(prima 201 sincrono) e le liste/dettaglio non contengono piu' la chiave
`preview`. Suite test corrente: **39 passed / 0 failed / 0 skipped**
(E2E FDM reali non-skipped se `ORCASLICER_PATH` impostata; senza slicer
gli E2E vengono skippati). Build frontend (tsc + vite) OK (62 moduli).

### 1. Code review: 13 findings (6 WARNING + 7 SUGGESTION), tutti corretti

- **POST /api/fdm/jobs: 202 + worker in background** (`main.py`): la
  richiesta ritorna subito con job `DRAFT`; un worker (semaphoro 2,
  esecuzione in thread via `to_thread`) lo porta a `READY` o `ERROR`.
  L'errore va in `job.error` (con hint `ORCASLICER_PATH`): HTTP mai 500.
- **GET list/detail FDM senza chiave "preview"** (`main.py`,
  `frontend/src/api/client.ts`): la preview resta solo su
  `GET /api/fdm/jobs/{id}/preview` e `GET /api/fdm/jobs/{id}/gcode`
  (invariati).
- **Upload streamato a blocchi 1MB con cap `MAX_UPLOAD_MB=512`**
  (`main.py`): niente file intero in memoria; **HTTP 413** oltre.
- **Design univoco + retention** (`main.py`): cartella-job
  `fdm_<job_id>_<name>` (nessuna collisione); `MAX_JOBS=50` con evict
  dei piu' vecchi; prune delle cartelle-job orfane da >7gg; pulizia allo
  startup (lifespan FastAPI).
- **FdmPage** (`frontend/src/features/fdm/`): polling job ogni 1500ms,
  timeout generazione 620s, preview letta dall'endpoint dedicato.
- **Slicer** (`engine/app/services/fdm/slicer.py`, `fdm/pipeline.py`):
  argv costruito in single-pass; esito multi-plate → errore esplicito
  (elenca le plates); `G92 E0` reset estrusore nel preset machine;
  regex G che copre anche `G90`/`G91`; parse streaming dal percorso del
  G-code (niente testo intero in memoria); template CLI a fonte singola
  (rimosso `cli_args` dal profilo); estimatore tempo/distanza condiviso
  (feed 6000 mm/min, 3D).

### 2. Nuovo contratto API FDM

- `POST /api/fdm/jobs` — **202** + job `DRAFT` (era 201 sincrono):
  worker di background (semaphoro 2, `to_thread`) → `READY` o `ERROR`;
  gli errori restano in `job.error` (HTTP mai 500).
- `GET /api/fdm/jobs` e `GET /api/fdm/jobs/{id}` — **senza chiave
  "preview"** (preview solo su `/preview` e `/gcode`, invariati).
- Upload: streamato a blocchi 1MB, cap `MAX_UPLOAD_MB=512` → **413**
  oltre.
- Retention (3 costanti): `MAX_JOBS=50` (evict piu' vecchi),
  `MAX_UPLOAD_MB=512`, prune delle dir-job orfane dopo **7gg** (al
  startup, lifespan); design univoco `fdm_<job_id>_<name>`.

### 3. Bug residui corretti (emersi su slice reali, OrcaSlicer v2.4.2)

1. **Regex decimali leading-dot** — `Z.4`/`E.8` (decimale con punto
   iniziale, G-code valido) erano persi; ora
   `r"([XYZEFGSTM])(-?(?:\d+\.?\d*|\.\d+))"` (accetta `\d+.\d*` e `.\d+`).
2. **Layer = solo Z di deposizione** (G0/G1 con estrusione) — esclusi
   M201/M203/M205 (header OrcaSlicer) e i movimenti di z-hop
   (`Z10.2`/`Z10.4`). Cube 10mm → **esattamente 50 layer** [0.2..10.0].
3. **est_time in minuti reali** — formula `d/f*60` → `d/f` (d in mm, f
   in mm/min): cube = **4.99 min** (era 314.62).
4. **M204 non contamina piu' il tool** — `M204 P1500 R1500 T1500`
   (header OrcaSlicer) veniva letto come tool `T1500`; il tool ora
   viene riconosciuto solo su riga T senza G/M.

### 4. Nuovi profili FDM (spec UFFICIALI, verificate 2026-10-30)

Note in ogni JSON con fonte e confidenza; nozzle 0.4 per tutte.
Autoscoperti via glob (`main.py._load_profiles`) e subito disponibili in
`GET /api/machines` (10 profili totali).

| Stampante | Bed (mm) | Fonte | ID |
|---|---|---|---|
| Anycubic Kobra X | 260×260×260 | anycubic.com/products/kobra-x | `any_cubic_kobra_x` |
| Snapmaker U1 (Klipper) | 270×270×270 | snapmaker.com/snapmaker-u1/specs | `snapmaker_u1` |
| Bambu Lab A1 Mini | 180×180×180 | bambulab.com/en/a1-mini/tech-specs | `bambu_lab_a1_mini` |

### 5. E2E su file reali utente

- **Happy_Shark_3MF.3mf** (81.8×130×47.8 mm, scale embedded): il file
  originale fallisce su tutti i bed con **exit -10** (fuori bed): il
  .3mf contiene una prime tower embedded (config Bambu A1) piazzata
  fuori bed. Variante **noTower** (`enable_prime_tower:0`) → **READY**
  su `any_cubic_kobra_x`: **171 layer** (0.2→47.8), tool T0/T1/T2,
  est_time parse **29.43 min** (header slicer 2h14m), G-code **7.26 MB**.
- **Animals39.dxf** (AC1009, 58 POLYLINE classici + 4 ARC) — CNC: prima
  **HTTP 422** "get_points" (bug: il parser supportava solo LWPOLYLINE).
  Fix `_entity_points` in `engine/app/services/cnc/pipeline.py`:
  POLYLINE classico letto via `e.points()`, entita' non-2D scartate,
  bulge ignorato (parita' LWPOLYLINE). → **201 ready** su
  `makera_z1pro`: 62 work paths + 63 rapid; G-code di **1507 righe**
  dialetto Makera (M7 air assist, M3 S10000, Z negativi, M30, no G94).

### 6. STL binary + exit code OrcaSlicer

- **STL binary: OrcaSlicer CLI v2.4.2 non li carica** (load failure:
  **exit -6** su questa build; -14 riportato in letteratura) →
  conversione binary→ASCII in pure Python in `fdm/slicer.py`
  (`is_binary_stl` + `convert_binary_stl_to_ascii`), file
  `<stem>_ascii.stl` scritto nella job dir. E2E binary cube verde:
  **exit 0, 50 layer**.
- **Exit code leggibili** (normalizzati a valori firmati, esposti in
  `job.error`):

| Exit | Significato |
|---:|---|
| `0` | OK |
| `-2` | parametri non validi |
| `-6` / `-14` | impossibile caricare file (STL binary su questa build: -6) |
| `-8` | mesh aperta / normali invertite |
| `-10` | modello (o tower) fuori bed |
| `-17` | processo non compatibile (`CLI_PROCESS_NOT_COMPATIBLE`) |
| `-100` (254/156) | errore slicing (vedi sezione "Dialetto CLI OrcaSlicer") |
| altro | fallback generico (tail dei log) |

### 7. Limitazioni note

- **Bulge ignorato** (LWPOLYLINE e POLYLINE classico): gli archi
  diventano corde rette; per fedelta' sugli archi serve
  poligonalizzazione.
- **.3mf con prime tower embedded generica** (caso Happy Shark, config
  Bambu A1): la tower overflowa gli altri bed → exit -10; disabilitare
  la tower embedded (`enable_prime_tower:0`).
- **Mesh STL aperte** → exit -8.
- **Contratto CNC/FDM**: il CNC porta `machine_id`/`operations` come
  query params, il FDM come form fields — inconsistenza nota, funziona.
- **Siti laser da integrare DOPO** (makerables, makerworld, makeronline,
  space.snapmaker): richiesta utente 2026-10-30, posticipati.