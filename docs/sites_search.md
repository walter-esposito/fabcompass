# Fase 5 — Cerca sorgenti (Snapmaker Space + MakerOnline) + load in macchina

Aggiornato: 2026-10-31. Flusso "ricerca keyword → dettaglio progetto → load
diretto in macchina": **q → risultati mescolati (Snapmaker + MakerOnline) →
dettaglio (metadati + file) → POST load → job**, con la stessa pipeline di
`/api/imports/prepare` (staging `~/.orcaforge/designs/imp_<job_id>/`,
metadati source/notes/dimensions/tools). MakerOnline senza token = **502
assistito** (download firmato): messaggio con la pagina del progetto e il
punto verso la pagina Importa (import assistito, Fase 4).

## 1. Obiettivo e flusso utente

Obiettivo: portare modelli 3D da due cataloghi pubblici (Snapmaker Space,
MakerOnline) dentro OrcaForge usando le **API pubbliche ufficiali** (nessuno
scraping; Snapmaker espone download pubblici, MakerOnline richiede token solo
per il download firmato).

Flusso:
1. Pagina **Cerca sorgenti** (route `/cerca`): query (2..100 caratteri).
2. Engine interroga **in parallelo** i due siti con un solo client httpx e
   restituisce i risultati **mescolati per rango** (sp1, mo1, sp2, ...),
   al massimo `limit` (1..30, default 12). Un guasto di un sito va in
   `errors` senza bloccare l'altro; 502 solo se tutte le sorgenti falliscono.
3. Il risultato espone: sorgente, titolo, autore, thumbnail, licenza,
   download (quando noto), URL della pagina progetto.
4. Dettaglio del progetto: metadati + **files[]** (nome, dimensione, formato;
   per Snapmaker anche l'URL di download pubblico, per MakerOnline il
   file_id).
5. Scelta macchina + **load**: engine scarica il file (o, per MakerOnline
   senza token, risponde 502 assistito) e crea il job del processo della
   macchina scelta — cnc/laser + NC: **201 READY** (NC as-is, come Fase 4);
   fdm: **202 DRAFT** + worker OrcaSlicer in background.
6. La card del job e' identica a quella di Importa: dimensioni (fits_bed),
   utensili, allegati, preview 3D, G-code, invio alla macchina (dry-run di
   default).

## 2. Cosa fa l'app

- **Item normalizzato** (search e detail):
  `{source, id, title, author, thumbnail, license, kind, downloads, url}`.
  - Snapmaker: `license`/`downloads` = `null` nella lista (l'API li espone
    solo nel detail / non li espone); `url` = `space.snapmaker.com/en/model/{id}`.
  - MakerOnline: `license` = codice int mappato (8 = "Standard Digital File
    License"; i codici non mappati sono resi "Licenza MakerOnline (codice N)"
    per non dichiarare diritti errati); `downloads` = `download_num`;
    `url` = `makeronline.com/model/{id}.html`.
- **Detail**: metadati + `files[]`:
  - Snapmaker: file 3MF col campo `model` dell'API, **URL di download
    pubblico** nel file dict (download senza token).
  - MakerOnline: `{id: file_id, name, size, format}` — l'URL di download
    firmato viene richiesto a parte (vedi sotto).
- **Load** (`POST /api/sites/{source}/{id}/load`, body
  `{machine_id, file_id?, operations?}`):
  - **Selezione file**: `file_id` esplicito (400 se assente dal progetto),
    altrimenti primario per estensione in ordine di priorita' per processo:
    cnc/laser `.nc > .gcode > .tap > .mpg > .cnc > .dxf`, fdm
    `.3mf > .stl > .obj > .ply` (400 se nessun file compatibile).
  - **URL di download**: Snapmaker = url del file; MakerOnline =
    `POST /api/file/get-download-url` (serve `ORCAFORGE_MO_TOKEN`; 401 senza
    token → **502 assistito** col messaggio "download MakerOnline non
    autorizzato (401). Scarica da <url> e usa la pagina Importa.").
  - **Job**: download in staging (nomi univoci), `source =
    {url, title, author, license, tags, imported_at}` dal detail +
    `notes.instructions = "Cercato da <source>: <title>"` + dimensioni
    (NC: bbox di `parse_nc`; STL: bbox vertici; 3MF/obj/ply: `None`) + tools
    (T-codes, solo NC). La sorgente resta identificabile anche in notes
    (stesso contratto di Fase 4).

## 3. API

| Endpoint | Metodo | Descrizione | Codici |
|---|---|---|---|
| `/api/sites/search?q=&limit=` | GET | Ricerca combinata (q 2..100, limit 1..30 default 12) → `{query, results, errors}` | 400 (q troppo breve) · 502 (tutte le sorgenti falliscono) |
| `/api/sites/{source}/{id}` | GET | Dettaglio progetto (source: `snapmaker` \| `makeronline`) | 404 (sorgente sconosciuta / progetto inesistente) · 422 (id non valido) · 502 (errore adapter/HTTP) |
| `/api/sites/{source}/{id}/load` | POST | Scarica il file e crea il job della macchina | 201 (cnc/laser ready) · 202 (fdm draft + worker) · 400 (file_id assente / nessun file compatibile) · 404 (sorgente/macchina/progetto ignoti) · 422 (id non valido) · 502 (download non riuscito, es. 401 MakerOnline) |

Risposta load: `{"process", "job"}` SENZA preview (come gli altri POST
job: la preview arriva dagli endpoint dedicati del processo).

Gli adapter vivono in `engine/app/services/sites/` (`snapmaker.py`,
`makeronline.py`, `search.py` con `combined_search` parallela + interleave
round-robin, `base.py` con `fetch_json`/`download_to_file` a retry e
`SiteError` con status).

## 4. Comportamento reale delle API esterne (verificato E2E 2026-10-31)

**Snapmaker Space** (`https://api.snapmaker.com/api/model`):
- **Nessuna keyword server-side**: `GET /list` ignora i parametri
  `keyword`/`name`/`q`/`search`/`word`/`text` (risposta identica) e
  `/api/model/search` non esiste (404). La ricerca e' quindi **client-side**:
  l'adapter scarica le pagine del catalogo in parallelo e filtra i termini
  (AND, case-insensibile) su nome+autore.
- Il server **ignora `pageSize`** e risponde sempre a blocchi di **15**.
- Il payload NON contiene `page.total`: quando `total` e' assente l'adapter
  copre fino a `MAX_PAGES` (20) pagine; le pagine oltre il catalogo rispondono
  404 e vengono scartate (`gather(return_exceptions=True)`). Catalogo
  osservato in E2E: **~115 modelli (8 pagine)**; query senza match = 0
  risultati senza errori.
- File pubblici: `public.resource.snapmaker.com/models/*.3mf` (nessun token).
- Licenza: oggetto `copyright` del detail (nome oggetto), altrimenti etichetta
  fissa "Uso personale, non commerciale".
- Attenzione: il campo `url` dei modelli nell'API punta a
  `pre.api.snapmaker.com` (host pre-produzione); l'adapter usa l'URL ufficiale
  `space.snapmaker.com/en/model/{id}` (campo `url` normalizzato).

**MakerOnline** (`https://www.makeronline.com/api`):
- search: `POST /api/search/model` `{"keyword","page","page_size","print_type":1}`
  (keyword server-side, pubblica, senza token).
- detail: `GET /api/mold/detail?id=<mold_id>` (pubblico): `files[]` con
  `file_id`/`file_name`/`file_size`.
- download: `POST /api/file/get-download-url` `{"id": <file_id>}` —
  **richiede token Bearer** (env `ORCAFORGE_MO_TOKEN` del processo engine);
  senza token risponde **401** → il load risponde 502 assistito (by design).
- Licenza = codice int (8 = "Standard Digital File License"; in E2E osservati
  anche i codici 1 e 4 → etichetta generica "Licenza MakerOnline (codice N)").

## 5. Frontend

- **Pagina `/cerca`** (`src/features/sites/SitesPage.tsx`, voce di nav in
  `App.tsx`): form query (min 2 caratteri; il 400 dell'engine e' gestito),
  lista risultati mescolata (badge sorgente, thumbnail, licenza, download,
  link esterno), pannello dettaglio (descrizione, tag, file) con selezione
  macchina e **load**; a seguire la card job (dimensioni, utensili,
  allegati, preview 3D, G-code, invio) con lo stesso contratto di Importa.
- `CNC_LASER_FORMATS` (mappatura client-side per il select macchine) include
  `cnc`: l'engine accetta `.cnc` nel load (priorita' tra `.mpg` e `.dxf`).
- `src/api/client.ts`: `sitesSearch(q, limit)`, `sitesDetail(source, id)`,
  `sitesLoad(source, id, body)`; `src/types.ts`: `SitesSearchResponse` +
  shape item/dettaglio.

## 6. Risultati E2E (live, 2026-10-31; uvicorn 127.0.0.1:8012, ORCASLICER_PATH impostato)

- **(a) `GET /api/sites/search?q=clamp&limit=12`** → 200, 12 item (12
  MakerOnline, 0 Snapmaker — verificato su tutto il catalogo Snapmaker:
  nessun "clamp" in nome/autore), `errors=[]`, tutti gli item col shape
  corretto (source/id/title/url presenti).
- **(b) `GET /api/sites/search?q=a`** → 400 "query troppo breve".
- **(c) Load Snapmaker (fdm, `bambu_lab_a1_mini`)**:
  - modello 101 "Lighthouse and Benchy" → 202, job → **error**: OrcaSlicer
    exit -50 (non nella lista dei codici normalizzati; messaggio generico);
  - retry modello 115 "White Eagle by Rocket Luo" → 202 → **ready in 48 s**:
    gcode 60,8 MB, header "generated by OrcaSlicer 2.4.2", 873 layer, 117.133
    paths preview (est_time 322,5 min = estimatore condiviso; la stima reale
    Orca nel header e' 9h41m); `job.source.url == detail.url`,
    `notes.instructions = "Cercato da snapmaker: White Eagle by Rocket Luo"`,
    `dimensions = None` (3MF, atteso), `license` dal copyright dell'API.
- **(d) MakerOnline (detail + load, id 224040 "Clamp" by andalu)**: detail 200
  (file `Clamp.3mf` 2.53 MB, license "Licenza MakerOnline (codice 1)");
  load → **502** "download MakerOnline non autorizzato (401). Scarica da
  https://www.makeronline.com/model/224040.html e usa la pagina Importa."
  (token non impostato: comportamento by design).
- **(e) Progetto Makerables reale (CNC `makera_z1pro`)** — progetto
  "Adjustable workholding CNC edge clamps"
  (`makerables.com/it/project/adjustable-workholding-cnc-edge-clamps-push-clamps-10mm`),
  file reali in `%TEMP%\orcaforge_makerables_test\`:
  - `POST /api/imports/prepare` con "Setup 1 - Standard Version_CNC.cnc"
    (1.144.098 B) + metadati → **201 ready**: `dimensions
    {95.44 × 49.34 × 5.0, fits_bed: true, bed 200×200×100}`, `tools ["T1"]`,
    G-code **byte-identico** all'originale, preview **163 paths (98 work /
    65 rapid)**, est_time 27,9 min.
  - `POST /api/cnc/machines/makera_z1pro/send?job_id=&dry_run=true` → **200**
    `{dry_run: true, machine: "makera_z1pro", gcode_lines: 52001}`.
  - **Multi-file** (5 .cnc in un solo prepare, ordine: READ_ME, Setup 1
    Standard/Longer, Setup 2 Standard/Longer): **201**, primario = **primo in
    ordine di upload** (`READ_ME.cnc`, tutti .cnc → nessuna estensione
    prioritaria diversa), 4 allegati con nomi originali; allegato 0 scaricato
    byte-identico (1.144.098 B) con `Content-Disposition` col nome originale.
- **Suite engine**: 71 passed / 0 skipped (E2E FDM reali OrcaSlicer v2.4.2
  eseguiti, `ORCASLICER_PATH` impostato).
- **Build frontend**: `tsc` (strict) + `vite` OK, 65 moduli.

## 7. Fix applicati in questa sessione

1. **Frontend** (`SitesPage.tsx`): `CNC_LASER_FORMATS` mancava di `"cnc"`
   (l'engine accetta `.cnc` nel load e in prepare) → aggiunto.
2. **Engine** (`services/sites/snapmaker.py`): se il payload non riporta
   `page.total` (caso reale dell'API), la ricerca copriva solo la prima
   pagina (15 modelli) → ora copre fino a `MAX_PAGES` pagine in parallelo
   (le pagine oltre il catalogo 404 e vengono scartate). Nessun test toccato
   (la suite mocka `search`/`detail`): 71 passati invariati.

## 8. Limitazioni e note

- **Snapmaker senza keyword server-side**: ogni query scarica il catalogo
  (≤20 pagine, ~1-2 s): accettabile per un'app desktop single-user; con un
  catalogo piu' grande servirebbe un indice o una cache.
- **MakerOnline**: load senza token = 502 assistito (by design). Per i
  download diretti serve `ORCAFORGE_MO_TOKEN` nel processo engine (non
  impostato di default); in alternativa import assistito via pagina Importa.
- **Dimensioni 3MF/obj/ply = None** fino al slicing (stessa limitazione di
  Fase 4): nel load FDM da Snapmaker il job non ha dimensioni fino a ready
  (e il parser FDM non le espone dal G-code).
- **est_time = stimatore condiviso** (distanza 3D, 6000 mm/min): e' una stima,
  non l'orario reale di OrcaSlicer (nel caso E2E (c): 322,5 min vs 9h41m).
- **OrcaSlicer exit -50** (modello 101 Snapmaker, E2E 2026-10-31): non nella
  lista dei codici normalizzati (-8 mesh aperta, -10 fuori bed, -6/-14
  caricamento file, -17 process incompatibile) → messaggio generico. Da
  mappare alla prossima occorrenza (causa non identificata: il 3MF e'
  scaricabile e valido in API, ma la CLI rifiuta il load/slice).
- **Job in memoria**: retention MAX_JOBS=50 + prune al startup (stesso
  contratto di tutti i job OrcaForge); i file restano in
  `~/.orcaforge/designs/imp_<job_id>/`.
- **Licenze**: campi dichiarati dall'API (Snapmaker copyright / MakerOnline
  codici); verificare sempre la licenza reale sulla pagina progetto prima di
  usare/distribuire il file.
