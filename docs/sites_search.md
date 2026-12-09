# Fase 5 — Cerca sorgenti (Snapmaker Space + MakerOnline + Thingiverse + SVGRepo) + load in macchina

Aggiornato: 2026-11-09. Flusso "ricerca keyword → dettaglio progetto → load
diretto in macchina": **q → risultati mescolati (Snapmaker + MakerOnline +
Thingiverse + SVGRepo + Wikimedia Commons + MakerWorld) → dettaglio
(metadati + file) → POST load → job**, con la stessa pipeline di
`/api/imports/prepare` (staging `~/.orcaforge/designs/imp_<job_id>/`,
metadati source/notes/dimensions/tools). MakerOnline senza token,
Thingiverse senza chiave e MakerWorld senza token (file grezzi) = **502
assistito** (messaggio con la pagina del progetto e il punto verso la
pagina Importa, import assistito, Fase 4). Le sorgenti laser
(Thingiverse/SVGRepo/MakerWorld laser) restituiscono `kind = laser_vector`:
file vettoriali SVG/DXF, formato supportato sia da CNC che da LASER.

## 1. Obiettivo e flusso utente

Obiettivo: portare modelli 3D e file laser vettoriali (SVG/DXF) da sei
sorgenti pubbliche (Snapmaker Space, MakerOnline, Thingiverse, SVGRepo,
Wikimedia Commons, MakerWorld) dentro FabCompass usando le **API pubbliche
ufficiali** (nessuno scraping; Snapmaker e Thingiverse espone download
pubblici, MakerOnline e MakerWorld richiedono token solo per il download
firmato dei file grezzi, SVGRepo e' no-auth single-file).

Flusso:
1. Pagina **Cerca sorgenti** (route `/cerca`): query (2..100 caratteri).
2. Engine interroga **in parallelo** le sei sorgenti con un solo client
   httpx e restituisce i risultati **mescolati per rango** (round-robin:
   sp1, mo1, tv1, sr1, wm1, mw1, sp2, ...), al massimo `limit` (1..30,
   default 12). Un guasto di una sorgente va in `errors` senza bloccare
   le altre; 502 solo se tutte le sorgenti falliscono.
3. Il risultato espone: sorgente, titolo, autore, thumbnail, licenza,
   download (quando noto), URL della pagina progetto.
4. Dettaglio del progetto: metadati + **files[]** (nome, dimensione, formato;
   per Snapmaker l'URL di download pubblico, per MakerOnline il file_id, per
   Thingiverse l'URL CDN diretta, per SVGRepo l'URL del file .svg).
5. Scelta macchina + **load**: engine scarica il file (o, per MakerOnline
   senza token, risponde 502 assistito) e crea il job del processo della
   macchina scelta — cnc/laser + NC: **201 READY** (NC as-is, come Fase 4);
   fdm: **202 DRAFT** + worker OrcaSlicer in background.
6. La card del job e' identica a quella di Importa: dimensioni (fits_bed),
   utensili, allegati, preview 3D, G-code, invio alla macchina (dry-run di
   default).

## 2. Cosa fa l'app

- **Item normalizzato** (search e detail):
  `{source, id, title, author, thumbnail, license, kind, downloads, url}`, con
  `kind` = `"3d_model"` (default) o `"laser_vector"` (file vettoriale laser).
  - Snapmaker: `license`/`downloads` = `null` nella lista (l'API li espone
    solo nel detail / non li espone); `url` = `space.snapmaker.com/en/model/{id}`.
  - MakerOnline: `license` = codice int mappato (8 = "Standard Digital File
    License"; i codici non mappati sono resi "Licenza MakerOnline (codice N)"
    per non dichiarare diritti errati); `downloads` = `download_num`;
    `url` = `makeronline.com/model/{id}.html`.
  - Thingiverse: `license`/`downloads` = `null` nella lista (esposte solo nel
    detail); `kind` = `laser_vector` se i tag del detail contengono
    laser/svg/vector/engraving/cut, altrimenti `3d_model` (i tag sono
    disponibili solo nel detail); `url` = `thingiverse.com/thing:{id}`.
  - SVGRepo: `id` = **URL diretta del file .svg** (contiene slash: la route
    engine usa `{id:path}`, il frontend codifica con `encodeURIComponent`);
    `kind` = `laser_vector` (sempre); formato file `svg`; `author`/`license`/
    `downloads` = `null` (l'API non le espone per item).
- **Detail**: metadati + `files[]`:
  - Snapmaker: file 3MF col campo `model` dell'API, **URL di download
    pubblico** nel file dict (download senza token).
  - MakerOnline: `{id: file_id, name, size, format}` — l'URL di download
    firmato viene richiesto a parte (vedi sotto).
  - Thingiverse: files con `download_url`/`url` = **URL CDN diretta**
    (pubblica, senza token); `size` = `null` quando ignota (l'API riporta 0).
  - SVGRepo: single-file `{id: URL .svg, name, size: null, format: "svg",
    url: URL .svg}`. L'API **non ha detail-by-id**: l'adapter tiene una cache
    in-process bounded (max 200) della search corrente; id non in cache →
    **404** "cerca prima su /cerca".
- **Load** (`POST /api/sites/{source}/{id}/load`, body
  `{machine_id, file_id?, operations?}`):
  - **Selezione file**: `file_id` esplicito (400 se assente dal progetto),
    altrimenti primario per estensione in ordine di priorita' per processo:
    cnc/laser `.nc > .gcode > .tap > .mpg > .cnc > .dxf > .svg`, fdm
    `.3mf > .stl > .obj > .ply` (400 se nessun file compatibile). `svg` e' un
    formato vettoriale supportato sia da CNC che da LASER.
  - **URL di download**: Snapmaker = url del file; MakerOnline =
    `POST /api/file/get-download-url` (serve `ORCAFORGE_MO_TOKEN`; 401 senza
    token → **502 assistito** col messaggio "download MakerOnline non
    autorizzato (401). Scarica da <url> e usa la pagina Importa.");
    Thingiverse = `download_url` CDN diretta del file (senza token); SVGRepo =
    URL diretta del file .svg (no auth).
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
| `/api/sites/{source}/{id:path}` | GET | Dettaglio progetto (source: `snapmaker` \| `makeronline` \| `thingiverse` \| `svgrepo` \| `wikimedia` \| `makerworld`; `id` puo' contenere slash — SVGRepo usa l'URL .svg) | 404 (sorgente sconosciuta / progetto inesistente / id SVGRepo non in cache) · 422 (id non valido) · 502 (errore adapter/HTTP, es. Thingiverse senza chiave) |
| `/api/sites/{source}/{id:path}/load` | POST | Scarica il file e crea il job della macchina (id come sopra: puo' contenere slash) | 201 (cnc/laser ready) · 202 (fdm draft + worker) · 400 (file_id assente / nessun file compatibile) · 404 (sorgente/macchina/progetto ignoti) · 422 (id non valido) · 502 (download non riuscito, es. MakerOnline/MakerWorld senza token sui file grezzi, Thingiverse senza chiave) |

Risposta load: `{"process", "job"}` SENZA preview (come gli altri POST
job: la preview arriva dagli endpoint dedicati del processo).

Gli adapter vivono in `engine/app/services/sites/` (`snapmaker.py`,
`makeronline.py`, `thingiverse.py`, `svgrepo.py`, `wikimedia.py`,
`makerworld.py`, `search.py` con `combined_search` parallela + interleave
round-robin sull'ordine di `SOURCES` (snapmaker, makeronline, thingiverse,
svgrepo, wikimedia, makerworld), `base.py` con `fetch_json`/`fetch_raw`/
`download_to_file` a retry e `SiteError` con status).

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

**Thingiverse** (`https://api.thingiverse.com`):
- search: `GET /search/{query}/?type=things&sort=relevant&per_page={n}&page=1`
  → `{total, hits[]}` (keyword server-side). **Richiede chiave**: header
  `Authorization: Bearer <key>` da env `ORCAFORGE_THINGIVERSE_KEY` del
  processo engine; **senza chiave nessuna chiamata di rete** (offline-safe) e
  SiteError(401) → route **502 assistito** (non 500) col messaggio
  "manca la chiave ORCAFORGE_THINGIVERSE_KEY (imposta la variabile
  d'ambiente)".
- detail: `GET /things/{id}`: `tags` → `kind` = `laser_vector` se un tag
  contiene laser/svg/vector/engraving/cut, altrimenti `3d_model`; files:
  `GET /things/{id}/files` con `download_url` = **URL CDN diretta** (pubblica,
  senza token); `size` 0/assente → `null`.
- I hit della search non espone licenza ne download_count → `null` nella
  lista (solo nel detail).
- UA desktop Chrome sulle richieste (riduce le sfide Cloudflare); base.py
  ritenta su 429/5xx.

**SVGRepo** (`https://www.svgrepo.com/api`):
- search: `GET /api/search?keyword={q}` → `{data: [...], total}`
  (pubblico, **no auth**, keyword server-side).
- Ogni item e' **single-file**: `svg` = **URL diretta di download del .svg**,
  `preview_url` = thumbnail; `id` = **URL del .svg** (contiene slash →
  route `{id:path}`; il frontend usa gia' `encodeURIComponent(id)`).
- **Niente detail-by-id**: cache in-process bounded (max 200) della search
  corrente; id non cacheato → **404** "cerca prima su /cerca" (cache
  persa al riavvio dell'engine).
- `kind` = `laser_vector` sempre; formato file `svg` (CNC e LASER).
- **Attenzione rate-limit (429)** in rete live: l'endpoint e' rate-limited da
  molte reti; l'implementazione segue la shape documentata e i test usano
  `httpx.MockTransport` (no rete live).

## 5. Frontend

- **Pagina `/cerca`** (`src/features/sites/SitesPage.tsx`, voce di nav in
  `App.tsx`): form query (min 2 caratteri; il 400 dell'engine e' gestito),
  lista risultati mescolata (badge sorgente, badge **"Laser"** quando
  `kind = laser_vector`, thumbnail, licenza, download, link esterno),
  pannello dettaglio (descrizione, tag, file) con selezione
  macchina e **load**; a seguire la card job (dimensioni, utensili,
  allegati, preview 3D, G-code, invio) con lo stesso contratto di Importa.
- `sourceLabel` (`SitesPage.tsx`): `snapmaker` → "Snapmaker",
  `makeronline` → "MakerOnline", `thingiverse` → "Thingiverse",
  `svgrepo` → "SVGRepo", `wikimedia` → "Wikimedia Commons",
  `makerworld` → "MakerWorld".
- `CNC_LASER_FORMATS` (mappatura client-side per il select macchine) include
  `cnc` e `svg`: l'engine accetta `.cnc` (tra `.mpg` e `.dxf`) e `.svg`
  (ultima priorita' cnc/laser) nel load; SVG e' un formato CNC e LASER.
- `src/api/client.ts`: `sitesSearch(q, limit)`, `sitesDetail(source, id)`,
  `sitesLoad(source, id, body)` — `id` sempre via `encodeURIComponent`
  (l'URL .svg di SVGRepo contiene slash; la route engine e' `{id:path}`).
  `src/types.ts`: `SitesSearchResponse`, `SiteSource`
  (`snapmaker | makeronline | thingiverse | svgrepo | wikimedia |
  makerworld`), `SiteResult.kind` (`"3d_model" | "laser_vector"`) + shape
  item/dettaglio.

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
- **Thingiverse**: search/detail/load senza chiave = **502 assistito** (by
  design, offline-safe: nessuna chiamata di rete). Per i download diretti
  serve `ORCAFORGE_THINGIVERSE_KEY` nel processo engine.
- **SVGRepo**: endpoint rate-limited (429) in rete live; i test usano
  `httpx.MockTransport`. `id` = URL .svg valido solo se visto in una search
  nello stesso processo engine (cache bounded 200, persa al riavvio);
  detail/load su id non in cache = 404 "cerca prima su /cerca".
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
  contratto di tutti i job FabCompass); i file restano in
  `~/.orcaforge/designs/imp_<job_id>/`.
- **Licenze**: campi dichiarati dall'API (Snapmaker copyright / MakerOnline
  codici); verificare sempre la licenza reale sulla pagina progetto prima di
  usare/distribuire il file.

**Fonti valutate e non integrate**:
- **`tools.help3d.it`** (valutata 2026-11-01, NON integrata): e' il "Help3D Tools — catalogo indipendente" (sito di Andrea Pirazzini / `help3d.it`, blog+servizi 3D FDM). Catalogo curato di **141 tool SOFTWARE** per maker (categorie: stampa 3D, modellazione, taglio laser, CNC, reverse engineering, varie; badge prezzo e open-source) con **link esterni** a tool di terzi.
  - **Niente file sorgente** (STL/SVG/DXF/3MF/G-code) e **niente dati utensili/feed** -> non e' una fonte per "Cerca sorgenti" (che importa/convertisce disegni) ne' per `profiles/tools/`.
  - **No API pubblica**, ma scraping facile (HTML statico con JSON island `script#catalog-data` in homepage; 1 GET senza auth). ToS: solo Privacy/Cookie, riuso dei testi descrittivi = area grigia (link+credito = sicuro).
  - **Verdetto:** scartata come 5a sorgente; opzione residua (basso valore) = piccolo pannello "Scopri tool" (link curati) come feature separata. URL: `https://tools.help3d.it/it/`.

## Aggiornamento 2026-11-01 — quinta fonte: Wikimedia Commons

Ricerca di altri portali per file laser/CNC (criterio: API ufficiale o uso
automatico permesso dai termini):

| Portale | Esito |
|---|---|
| **Wikimedia Commons** | **Integrato** (`sites/wikimedia.py`): API MediaWiki ufficiale, nessun account, SVG con licenza libera (pubblico dominio, CC0, CC BY, CC BY-SA) e autore per ogni file; verificato live (ricerca, dettaglio, download, lettura in forme chiuse). User-Agent con contatto come richiesto dalla policy API. |
| Openverse | Non integrato: API ufficiale ma timeout nei test live e limiti anonimi molto bassi (secondo fonti terze 100 richieste/giorno). |
| MyMiniFactory | API ufficiale OAuth, ma il download richiede login dell'utente e i contenuti sono soprattutto modelli 3D. Candidato futuro (via Account portali). |
| Cults3D | L'API espone solo metadati, non i file. |
| 3axis.co, freepatternsarea, VectorsArt, DXFDownloads, Craftmanspace, Ameede | Nessuna API: al massimo assistiti (apri il sito, scarica, scegli il file). |
| Makerables | Termini Makera vietano scraping: pannello assistito dedicato. |

## Aggiornamento 2026-11-09 — sesta fonte: MakerWorld

Sesta sorgente di "Cerca sorgenti" (dopo Snapmaker, MakerOnline, Thingiverse,
SVGRepo e Wikimedia Commons): **MakerWorld** (`sites/makerworld.py`), API
web pubblica `https://makerworld.com/api/v1` con gli header del client web
ufficiale (`X-BBL-Client-Type: web`, `X-BBL-Client-Version: 00.00.00.01`,
`X-BBL-App-Source: makerworld`, `X-BBL-Client-Name: MakerWorld`),
verificata live 2026-11-09.

**search** — `GET /api/v1/search-service/select/design2?keyword={q}&offset={o}&limit={n}&orderBy=hotScore&designType={0|1}`
(pubblica, no auth). L'adapter interroga **entrambi i designType in
parallelo** (0 = modelli 3D → `kind = 3d_model`; 1 = Laser & Cut 2D →
`kind = laser_vector`), mescola i risultati round-robin e tronca a
`limit`; pagina → `offset = (page-1)*limit` per tipo. Risposta piatta
`{total, hits[], keywordBlock, blockedMessage}`: query bloccata → risultati
vuoti, **mai errore**; un designType in errore → risultato parziale,
entrambi in errore → SiteError. Item: `id` (stringa), `title`,
`author` = `designCreator.name`, `thumbnail` = `cover`, `license`,
`downloads` = `downloadCount` (int o stringa numerica), `url` =
`makerworld.com/en/models/{id}-{slug}` (slug assente → `.../models/{id}`).

**detail** — `GET /api/v1/design-service/design/{id}` (id int; non numerico
→ 422, inesistente → 404). `files[]` da `designExtension.model_files` (uno
per file: `id` = `unikey`, `name` = `modelName`, `size` = `modelSize`,
`format` = `modelType` o estensione, più `design_id` del modello); l'URL
firmata (OSS) arriva da `instances[].extention.extensionModelFileList[].modelFile`
(il refuso "extention" è dell'API) e viene abbinata al file per nome (stem,
case-insensitive; fallback: prima firmata non usata con la stessa
estensione; assente se non abbinabile con certezza).

**file grezzo (login-gated)** —
`GET /api/v1/design-service/design/{id}/model?type=download&key={unikey}&modelName={name}&modelType={type}`.
Anonimo → 403 `{"error": "Please log in to download models."}`; con token
di sessione (header `Cookie`) → 200 `{"url": <URL firmata>}`.

**Metadati senza auth, token solo per i download grezzi**: la credenziale
`makerworld_token` (pagina **Account portali**; env
`ORCAFORGE_MAKERWORLD_TOKEN`) serve **solo** per scaricare i file grezzi
(STL/DXF/SVG): senza token `download_url()` risponde 401 **senza chiamata
di rete** (offline-safe, come Thingiverse) → la route load risponde **502
assistito** ("download MakerWorld non autorizzato (401): serve l'accesso
al sito. Scarica da <url> e poi scegli il file qui (o usa la pagina
Importa)"). Token scaduto/rifiutato (401/403) → SiteError(401) "aggiorna
il token in Account portali". Se il file espone già l'URL firmata dal
detail (es. preview), il download procede senza token.

**Limitazione**: senza token, i file esposti nel detail sono in gran parte
i **preview zip firmati** (scaricabili ma non sempre la mesh reale di
stampa); le mesh STL e i DXF/SVG laser reali richiedono il token di
sessione.

**Verifica token** (`verify_token`, endpoint
`POST /api/credentials/makerworld_token/test`): token vuoto →
SiteError(401); altrimenti verifica la raggiungibilità con una ricerca
anonima minima (2 richieste, designType 0+1) — il token viene validato in
modo definitivo solo dal primo download di file grezzo (l'unico endpoint
che richiede la sessione). Sfida anti-bot Cloudflare → messaggio
"protezione anti-bot ... il token NON risulta sbagliato".

**Frontend**: `sourceLabel` "MakerWorld" (badge `.sites-badge--makerworld`),
`NEEDS_ACCOUNT` include `makerworld` (token), link apri-browser
`makerworld.com/en/search/models?keyword=`.

**Test**: `engine/tests/test_sites_makerworld.py` (18 test offline,
`httpx.MockTransport`); `test_sites.py` (interleave a 6 sorgenti),
`test_sites_adapters.py` (combined_search a 6 sorgenti) e
`test_sites_paging.py` (offset MakerWorld) aggiornati.
