# Fase 4 — Import progetto (Makerables) + Invio alla macchina

Aggiornato: 2026-10-30. Flusso "pagina progetto (Makerables o siti simili) →
job FabCompass pronto": **URL + file + istruzioni → job**, con metadati
(sorgente/licenza/tags), dimensioni, utensili, allegati, preview 3D e invio
alla macchina (dry-run o USB).

> **Aggiornamento 2026-11-01** — verificato di nuovo: nessuna API pubblica;
> i termini Makera (makera.com/policies/terms-of-service, sez. 13(i))
> vietano di usare il sito per "spider, crawl, or scrape". Makerables resta
> quindi **solo assistito**, ma ora ha un pannello dedicato in **Cerca**
> (`frontend/src/features/sites/MakerablesPanel.tsx`): "Apri Makerables" →
> l'utente scarica dal browser → incolla link e licenza (spesso CC BY-NC-ND
> 4.0) → sceglie il file, che viene smistato per tipo: "File NC"
> (.nc/.cnc/.gcode/.tap, G-code dell'autore per Carvera/Carvera Air/Z1) →
> **Importa** precompilata (as-is, con avviso di usarlo solo se e' per la
> propria macchina); DXF/SVG → **CNC/Laser guidati**; STL/3MF → **stampa 3D
> guidata**; STEP/F3D → spiegazione "esporta dal CAD". Nessuna richiesta di
> rete verso makerables.com parte dall'app.

## 1. Obiettivo e flusso utente

Obiettivo: portare un progetto da Makerables (o siti analoghi) dentro FabCompass
**senza scraping automatizzato**: Makerables non ha API pubblica e i ToS vietano
l'accesso automatizzato, quindi l'import e' **sempre assistito** — l'utente
scarica i file nel proprio browser (rispetto ToS) e l'app fa il resto.

Flusso:
1. L'utente consulta la pagina progetto su Makerables e scarica i file
   (browser, download normale).
2. Apre la pagina **Importa** (route `/importa`, voce di nav "Importa") e
   inserisce: URL del progetto, titolo, autore, licenza dichiarata, tag.
3. Aggiunge i file del progetto (primario + eventuali allegati), le
   istruzioni di assemblaggio e la finitura prevista.
4. Sceglie la macchina: da qui e' determinato il processo (cnc | laser | fdm)
   e di conseguenza l'estensione primaria accettata.
5. Invio del form → engine:
   - **CNC/laser + NC**: job **READY** immediato (201);
   - **CNC/laser + DXF**: pipeline esistente (ricut/ritaglio) → 201;
   - **FDM**: job **DRAFT** (202) + worker di slicing in background
     (OrcaSlicer CLI) → READY.
6. La card del job mostra: dimensioni (fits_bed), utensili, istruzioni,
   allegati, preview 3D, G-code e l'invio alla macchina (default **dry-run**).

## 2. Cosa fa l'app

- **File primario per processo** (scelta per estensione, in ordine di
  priorita'):
  - **cnc/laser**: `.nc > .gcode > .tap > .mpg > .dxf`. Gli **NC
    (.nc/.gcode/.tap/.mpg) sono importati AS-IS**: nessun ricut, nessuna
    rigenerazione — il G-code caricato viene *passeggiato* (walker) per
    produrre la preview "dry run" con lo stesso contratto dei processi
    CNC/laser (paths rapid/work, layers, T-codes, laser on/off) e restituito
    identico byte per byte. Il DXF invece passa dalle pipeline esistenti
    (CNC: `profile`; laser: `engrave_2d,profile`) e genera un nuovo G-code.
  - **fdm**: `.3mf > .stl > .obj > .ply` → slicing OrcaSlicer CLI
    (background job DRAFT → READY/ERROR).
- **Dimensioni + fits_bed**: NC = bounding box dei punti della preview
  (width/depth = max-min, height = massimo Z, 0 se assente); STL = bbox dai
  vertici (ascii o binary, pure python, in streaming); 3MF/obj/ply = n/d
  (nessun bbox senza slicing). `fits_bed` confronta width/depth/height col
  bed della macchina scelta (`bed {x,y,z}` del profilo; es. Makera
  200×200×100, X5 Pro 600×600×0, A1 Mini 180×180×180).
- **Utensili**: T-codes presenti nel NC, in ordine di apparizione
  (es. `["T1", "T2"]`); e' solo il *label* del cambio utensile, senza
  mapping ai nomi fisici (oltre al label).
- **Metadati**: `source {url, title, author, license, tags[], imported_at}` e
  `notes {instructions, finishing}` — campi liberi forniti dall'utente;
  la licenza e' quella *dichiarata* (da verificare sempre sul progetto).
- **Allegati**: i file non primari (es. manuali PDF) vengono streamati nella
  cartella del job (nomi univoci) e sono scaricabili dall'endpoint allegati;
  nel job appaiono come `[{name, size, index}]` (index 0-based).
- **Invio**: endpoint gia' esistenti
  `POST /api/{proc}/machines/{mid}/send?job_id=&dry_run=` (dry-run di
  default: conta le righe G-code senza toccare l'hardware; l'invio reale
  richiede la porta USB configurata nel profilo macchina).

## 3. API

### Endpoint

| Endpoint | Metodo | Descrizione | Codici |
|---|---|---|---|
| `/api/imports/prepare` | POST (multipart) | Import progetto → job | 201 (cnc/laser ready) · 202 (fdm draft + worker) · 400 (nessun file / nessun primario) · 404 (macchina ignota) · 413 (upload > cap) · 422 (toolpath fallito, DXF) |
| `/api/imports/{job_id}/attachments/{index}` | GET | Allegato (FileResponse, nome originale + media type dall'estensione) | 400 (indice negativo) · 404 (job ignoto / indice fuori range / file assente) |
| `/api/cnc/jobs/{id}` · `/api/laser/jobs/{id}` | GET | Dettaglio job (incl. source/notes/dimensions/tools/attachments) | 404 |
| `/api/cnc/jobs/{id}/preview` · `/api/laser/jobs/{id}/preview` | GET | Preview (paths rapid/work [+laser_on], layers, tools, est_time_min) | 404 |
| `/api/cnc/jobs/{id}/gcode` · `/api/laser/jobs/{id}/gcode` | GET | G-code (NC: as-is, byte-identico all'upload) | 404 |
| `/api/cnc/machines/{mid}/send` · `/api/laser/machines/{mid}/send` | POST | Invio (`?job_id=&dry_run=`; dry_run default true) | 400 · 404 · 502 |
| `/api/fdm/jobs/{id}` | GET | Polling job FDM (draft → ready/error) | 404 |

### Form `POST /api/imports/prepare` (multipart)

| Campo | Tipo | Note |
|---|---|---|
| `machine_id` | str (richiesto) | id profilo macchina; determina il processo |
| `source_url`, `title`, `author`, `license` | str opzionali | → `source` (i campi assenti restano assenti) |
| `tags` | csv opzionale | → `source.tags[]` |
| `instructions`, `finishing` | str opzionali | → `notes` |
| `operations` | csv opzionale | solo DXF cnc/laser (default: `profile` / `engrave_2d,profile`) |
| `files[]` | file, chiave `files` | 1 o piu'; upload streamato 1 MB/chunk, cap 512 MB |

I file finiscono in `~/.orcaforge/designs/imp_<job_id>/` con nomi univoci
(anti-sovrascrittura); il primario resta intonso e il suo path e' anche
`gcode_path` del job (per NC).

### Campi job (opzionali, nulli per i job dei POST esistenti)

| Campo | Shape |
|---|---|
| `source` | `{url?, title?, author?, license?, tags: [str], imported_at}` |
| `notes` | `{instructions: str, finishing: str}` |
| `dimensions` | `{width_mm, depth_mm, height_mm, fits_bed: bool, bed: {x, y, z}}` |
| `tools` | `[str]` T-codes in ordine di apparizione (null se il file non ne contiene) |
| `attachments` | `[{name, size, index}]` (i path restano nel dict privato del modulo, mai esposti) |

## 4. Frontend

- **Pagina `/importa`** (`src/features/import/ImportPage.tsx`, route + voce di
  nav "Importa" in `App.tsx`):
  - **Form**: fonte progetto (URL, titolo, autore, licenza, tag),
    istruzioni e finitura, file del progetto (multi-upload con elenco e
    rimozione), macchina (selezione dai profili; il processo e' quello della
    macchina scelta).
  - **Card job** dopo l'invio: **Scheda** (id/nome/stato/macchina/creazione),
    **Dimensioni** (mm + fits_bed col bed), **Utensili**, **Istruzioni e
    finitura**, **Allegati** (download via `api.attachmentUrl`),
    **Preview 3D** (ToolpathViewer, stessa mappatura assi degli altri
    processi), **G-code** (monospace, download) e **Invio alla macchina**
    con **dry-run attivo di default** (l'invio reale solo con toggle
    esplicito; `api.sendJob` sugli endpoint `/api/{proc}/machines/.../send`).
  - **FDM**: dopo la 202 la card mostra stato draft e fa polling di
    `GET /api/fdm/jobs/{id}` finché ready/error.
- `src/api/client.ts`: `importPrepare(form)` (multipart),
  `attachmentUrl(jobId, index)`, `sendJob(process, machineId, jobId, dryRun)`.
- `src/types.ts`: Job condiviso con i campi opzionali di import (source,
  notes, dimensions, tools, attachments).

## 5. File toccati

**Engine** (`engine/`):
- `app/models.py` — Job: campi opzionali `source`/`notes`/`dimensions`/
  `tools`/`attachments`.
- `app/main.py` — `POST /api/imports/prepare` (stream upload, scelta
  primario, 3 rami: NC as-is / DXF pipeline / FDM worker) +
  `GET /api/imports/{job_id}/attachments/{index}`; helper
  `_select_primary`, `_build_source`, `_build_notes`, `_build_dimensions`,
  `_tools_from_preview`, `_stream_upload`, `_unique_upload_name`.
- `app/services/imports/nc_parse.py` — walker NC → preview + dimensioni +
  tools (stesse convenzioni di cnc/pipeline e fdm/pipeline).
- `app/services/imports/bbox_stl.py` — bbox STL ascii/binary (pure python,
  streaming, mai eccezioni).
- `tests/test_imports.py` — 12 test (prepare 201/202/400/404, allegati,
  NC as-is, bbox STL).

**Frontend** (`frontend/`):
- `src/App.tsx` — route `/importa` + voce di nav "Importa".
- `src/api/client.ts` — `importPrepare`, `attachmentUrl`, `sendJob`.
- `src/types.ts` — campi job di import (source/notes/dimensions/tools/
  attachments).
- `src/index.css` — stili pagina import e card job.
- `src/features/import/types.ts`, `src/features/import/ImportPage.tsx` —
  pagina + card job.

## 6. Limitazioni e note

- **No API pubblica Makerables + ToS anti-scraping** → l'import e' SEMPRE
  assistito: l'app non scarica mai file dal sito; l'utente li scarica nel
  browser.
- **Utensili = T-codes senza mapping**: e' il solo codice di cambio utensile
  presente nel G-code; nessun collegamento a nomi fisici, offset o feeds
  (da affinare con le librerie utensili per macchina).
- **Dimensioni 3MF/obj/ply = n/d**: la bbox e' calcolata solo per NC
  (paths) e STL (vertici); con gli altri formati FDM le dimensioni restano
  note dopo lo slicing (dal G-code generato).
- **est_time NC = estimatore condiviso** (distanza 3D, 6000 mm/min): stima,
  non simulazione macchina.
- **Send reale** richiede la porta USB configurata nel profilo macchina
  (`connection.port`); il dry-run (default) non tocca l'hardware.
- **Licenza**: campo dichiarato dall'utente e non verificato dall'app →
  verificare sempre la licenza reale sulla pagina del progetto prima di
  usare/distribuire il file.
- I job (e i metadati di import) vivono in memoria con la stessa retention di
  tutti i job FabCompass (MAX_JOBS=50, prune al startup): al restart i job
  vanno persi, i file restano su disco in `imp_<job_id>/`.
