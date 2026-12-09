# Generatore di basette PCB (CNC)

Modulo engine nativo che genera la basetta FR4 di un prototipo da fresare con
CNC 2D: da misure, fori e tracce (SVG utente in mm, oppure file KiCad
`.kicad_pcb` importato nativamente) produce il disegno della
basetta (una faccia, prototipale) e un job CNC pronto.
Modulo: `engine/app/services/cnc/pcbgen.py`. Frontend: pagina CNC (`/cnc`,
tab "PCB").

## Cosa fa

- Basetta FR4 1.6 mm su una faccia: contorno rettangolare **20..300 mm** con
  angoli arrotondati (raggio **0..min(w,h)/2**, default 2 mm), fori passanti
  con diametro **1.5..8.0 mm** (default 3.0, UNO solo per tutti i fori) e
  tracce incise a **0.1 mm**: SVG utente in mm (Y verso l'alto) oppure test
  pattern di prova (3 elementi: linea 15 mm, L di due gambe da 8 mm, cerchio
  raggio 4 mm; se la basetta e' troppo piccola -> 422 "traccia fuori dai
  limiti").
- **Import nativo da file KiCad** (`POST /api/cnc/pcb/kicad`, v1): da un
  `.kicad_pcb` (S-expr) estrae contorno (Edge.Cuts), fori (pad su Edge.Cuts
  con drill) e tracce (segmenti/archi/vias del layer `F.Cu`/`B.Cu`); stessa
  anteprima e job, form precompilato (vedi sezione "KiCad").
- **Piano CNC fisso** (non configurabile dal frontend):
  - contorno: operazione `profile`, endmill 3 mm, depth 1.6 mm, stepdown 0.5 mm
  - fori: operazione `drill`, trapano 3 mm, depth 1.6 mm (solo i cerchi
    INTERNI al contorno: il contorno esterno non viene forato)
  - tracce: operazione `engrave_2d`, endmill 3 mm, depth 0.1 mm
  - materiale `mat_fr4_16` (FR4 1.6 mm): feed dal materiale (300 mm/min per
    `profile`) con fallback operazione->materiale->utensile
- **Limiti chiari**: NON e' una manifattura PCB (niente rame, multistrato,
  piazzali o serigrafia) - e' una basetta in FR4 con tracce incise
  superficialmente. La fresa da 3 mm non e' adatta a tracce fini reali
  (tipicamente 0.1-0.2 mm): il sistema lo segnala sempre con un warning in
  anteprima e nel job.

## Flusso UI (tab "PCB" in `/cnc`)

- Misure (w/h mm, default 60x40), raggio angoli (clamped automaticamente se
  w/h cambiano), diametro foro (default 3.0) e fori X/Y con righe dinamiche
  (aggiungi/rimuovi).
- Upload tracce SVG (in mm): file vuoto ignorato, errore di lettura
  segnalato; con SVG presente il test pattern e' disattivato (avviso in
  anteprima).
- Zona "Importa da file KiCad": upload `.kicad_pcb` + select layer
  (`F.Cu`/`B.Cu`); import automatico al cambio file: precompila il form
  (misure, fori, tracce) e mostra subito l'anteprima; il form resta
  modificabile e il job si avvia come sotto.
- "Genera anteprima" -> `POST /api/cnc/pcb`: anteprima SVG inline + warning;
  il motivo di un eventuale 422 viene mostrato.
- Select macchina CNC (default Makera Z1 Pro) -> "Avvia job" ->
  `POST /api/cnc/pcb/job`: pannello "Job creato" con Risultato, Anteprima 3D
  del toolpath (ToolpathViewer in modalita' cnc), RunPanel e G-code con
  checklist di invio; se la lettura del job fallisce, il job_id resta
  visibile con il pulsante "Rileggi job".
- Lo stato della tab sopravvive al cambio tab (tornando non si riparte da
  zero).

## API engine

### `POST /api/cnc/pcb` (anteprima)

Body: `width`/`height` (mm, obbligatorie, default 60/40), `corner_radius`
(default 2.0), `holes` (lista `[x, y]`, default []), `hole_diameter` (default
3.0), `test_pattern` (default true), `trace_svg` (SVG string, default
null). Risposta 200: `PcbPreview { svg, width_mm, height_mm, filename,
holes, traces, warnings }`.

### `POST /api/cnc/pcb/kicad` (import da file KiCad)

Multipart: campo `file` (`.kicad_pcb`, max **5 MB**) e campo opzionale
`layer` (`F.Cu`/`B.Cu`, default `F.Cu`). Risposta 200: `{ params, preview }`:

- `params`: `{ width_mm, height_mm, corner_radius_mm, hole_diameter_mm,
  holes [[x, y]...], trace_svg, test_pattern: false }` (vedi "Regole di
  mapping", sezione KiCad).
- `preview`: STESSA forma di `POST /api/cnc/pcb` (`svg`, `width_mm`,
  `height_mm`, `filename`, `holes [[x, y, d]...]`, `traces [{d, points}...]`,
  `warnings`); i warning di import sono dentro `preview.warnings`.

Job: `POST /api/cnc/pcb/job` invariato, body = `params` restituito +
`machine_id` (nessun nuovo endpoint job). Errore SEMPRE 422 con dettaglio in
italiano, mai 500.

### `POST /api/cnc/pcb/job` (job)

Come sopra, piu' `machine_id` (default `makera_z1pro`). Risposta 201:
`{ job_id, ... }`; file del job: `basetta_pcb.gcode`, `basetta_pcb.png`,
`basetta_pcb.svg`, `basetta_pcb_job.json`.

### Errori (motivo in `detail`)

| Motivo | 422 |
|---|---|
| `width/height` fuori 20..300 mm | SI |
| `corner_radius` fuori 0..min(w,h)/2 | SI |
| `hole_diameter` fuori 1.5..8.0 mm | SI |
| foro esce oltre il bordo (controllo su disco, non centro) | SI |
| foro esce dal contorno (angolo arrotondato) | SI |
| fori sovrapposti | SI |
| `trace_svg` > 1 MB | SI |
| SVG non valido / senza radice `<svg>` | SI |
| foro malformato (attese le coordinate `[x, y]`) | SI |
| traccia SVG fuori dai limiti della basetta | SI |
| (import KiCad) estensione file non `.kicad_pcb` | SI (kicad) |
| (import KiCad) `layer` non `F.Cu`/`B.Cu` | SI (kicad) |
| (import KiCad) file > 5 MB | SI (kicad) |
| (import KiCad) encoding non UTF-8 | SI (kicad) |
| (import KiCad) file vuoto | SI (kicad) |
| (import KiCad) versione KiCad non supportata (suggerito `kicad-cli pcb upgrade`) | SI (kicad) |
| (import KiCad) contorno non rettangolare | SI (kicad) |
| (import KiCad) raggi angolari non uniformi | SI (kicad) |
| (import KiCad) fori con diametri distinti | SI (kicad) |
| (import KiCad) diametro foro fuori 1.5..8.0 mm | SI (kicad) |
| (import KiCad) nessun contorno Edge.Cuts | SI (kicad) |
| (import KiCad) misure fuori 20..300 mm | SI (kicad) |
| (import KiCad) tracce fuori dai limiti | SI (kicad) |
| la basetta esce dall'area di lavoro della macchina | SOLO job |
| errore toolpath | SOLO job |
| macchina sconosciuta | SOLO job (404) |

### Avvisi (in `warnings`)

- `fori: hole_diameter_mm (...) diverso dal trapano di riferimento (3.0 mm)`
  (solo anteprima; il job usa sempre il trapano di riferimento)
- `test_pattern: ignorato (e' presente una trace_svg personalizzata)`
- `trace_svg: nessun elemento di traccia riconosciuto`
- `traccia N: colore non blu (#0000ff atteso): verra' comunque incisa`
- `engrave 0.1 mm con fresa 3 mm: non adatto a tracce reali ...`
  (sempre con tracce)
- `SVG: scala X x Y invece di 1:1 ... verifica le dimensioni reali` (se
  l'SVG non e' in mm espliciti)
- `drill: nessun cerchio nel disegno, nessun foro generato` / `drill: N
  cerchio/i di diametro diverso dalla punta (...): il foro verra' del
  diametro della punta` (job)
- (import KiCad) `n pad su {layer} non inclusi (importa segmenti, archi e
  vias; per i pad usa l'export SVG manuale)`
- (import KiCad) `zone (copper pour) non incluse nell'import`
- (import KiCad) `foro {id}: drill obround {dx}x{dy} approssimato al
  diametro max`

## SVG tracce (formato atteso)

- **Unita' mm, scala 1:1**: 1 unita' = 1 mm. Senza `width`/`height` in mm
  espliciti la conversione assume 96 DPI (e arriva il warning di scala
  sopra).
- **Y verso l'alto** (coordinata Y = altezza dalla base; in SVG e' y =
  height - y_mm).
- Elementi riconosciuti: `path`, `line`, `polyline`, `polygon`, `circle`,
  `ellipse`, `rect` (con rx/ry se presente).
- Colore: `#0000ff` (blu) per le tracce - il test pattern usa il blu per
  questa ragione; altri colori vengono comunque incisi (con warning).

## Vincoli macchina (bed)

- L'area di lavoro e' quella del profilo macchina (es. Makera Z1 Pro 200x200
  mm, Genmitsu 300x180 mm): la basetta piu' la fresa (raggio 1.5 mm) deve
  stare dentro, quindi con margine pratico **~2.5 mm** dal bordo - un job
  con la basetta fuori area viene rifiutato (SOLO job, non anteprima).
- Il G-code e' sempre dentro l'area: coordinate mai negative.

## KiCad (strumento consigliato)

KiCad (attualmente 10.x) e' lo strumento consigliato per disegnare il
prototipo. Due vie di import:

- **Import nativo** del file `.kicad_pcb` (IMPLEMENTATO, qui sotto):
  contorno, fori e tracce estratti direttamente dal file.
- **Export SVG manuale** (necessario se servono i pad rame, esclusi
  dall'import nativo): disegna la basetta (F.Cu per le tracce) ed esporta
  con `kicad-cli pcb export svg --layers F.Cu --fit-page-to-board
  --exclude-drawing-sheet board.kicad_pcb` -> file in mm, pronto per
  `trace_svg`.
- `kicad-cli pcb export dxf` usa di default le POLLICI: usa
  `--output-units mm` se serve DXF.
- I file Gerber (RS-274X) servono per la produzione vera di PCB e restano
  fuori scope di questo modulo.

### Import nativo `POST /api/cnc/pcb/kicad` (v1)

Flusso consigliato:

1. Progetta in KiCad: contorno su `Edge.Cuts` (rettangolo, angoli
   arrotondati opzionali), fori passanti come pad su `Edge.Cuts` con drill,
   tracce sul layer scelto (`F.Cu` o `B.Cu`).
2. Salva il progetto -> file `.kicad_pcb`.
3. Importa in FabCompass: frontend (tab "PCB" -> zona "Importa da file
   KiCad": file `.kicad_pcb` + select layer) oppure API; l'import e'
   automatico al cambio file, precompila il form (misure, fori, tracce) e
   mostra subito l'anteprima; il form resta modificabile.
4. Avvia il job come prima: `POST /api/cnc/pcb/job` con body = `params`
   restituito dall'import + `machine_id` (nessun nuovo endpoint job).

```bash
# Import .kicad_pcb (layer opzionale, default F.Cu) + anteprima
curl -X POST localhost:8000/api/cnc/pcb/kicad ^
  -F "file=@board.kicad_pcb" -F "layer=F.Cu"
```

### Regole di mapping (cosa diventa cosa)

- **Contorno** -> `gr_line`/`gr_arc` di `Edge.Cuts`: SOLO rettangolo con
  angoli arrotondati opzionali (4 lati + 0/4 archi, tolleranza 0.05 mm) ->
  `width_mm`, `height_mm`, `corner_radius_mm`.
- **Fori** -> SOLO pad su `Edge.Cuts` con drill, tutti stesso diametro ->
  `holes [[x, y]...]` + `hole_diameter_mm` (dal drill); drill obround ->
  diametro max + warning.
- **Tracce** -> segmenti + archi (campionati) + vias del layer scelto ->
  `trace_svg`.
- **Esclusi con warning**: pad rame e zone (copper pour).
- **Coordinate**: traslate su (0,0) in basso a sinistra; nessuna inversione
  Y (entrambe le convenzioni sono Y-up); unita' mm.

### Scope v1 e limitazioni

- Versioni KiCad: 7-9 (token 20221017) e 10 (20250907); versione non
  supportata -> 422 con suggerimento `kicad-cli pcb upgrade`.
- Contorno Edge.Cuts SOLO rettangolo: basette con contorno NON
  rettangolare (es. cutout) NON supportate in v1 -> 422 con messaggio
  esplicativo; alternativa: export SVG manuale gia' supportato.
- Pad rame e zone (copper pour) esclusi dall'import (con warning): se
  servono nel disegno, usa l'export SVG manuale.
- Errori di import SEMPRE 422 con dettaglio in italiano, mai 500 (tabella
  `Errori` qui sopra).

## Esempi minimi

```bash
# Anteprima 60x40 con test pattern
curl -X POST localhost:8000/api/cnc/pcb ^
  -H "Content-Type: application/json" ^
  -d "{\"width\":60,\"height\":40}"

# Job con 2 fori su Makera
curl -X POST localhost:8000/api/cnc/pcb/job ^
  -H "Content-Type: application/json" ^
  -d "{\"width\":60,\"height\":40,\"holes\":[[10,10],[50,30]],\"machine_id\":\"makera_z1pro\"}"

# Job a partire dall'import KiCad: body = oggetto "params" restituito
# da POST /api/cnc/pcb/kicad (salvalo in params.json) + machine_id
curl -X POST localhost:8000/api/cnc/pcb/job ^
  -H "Content-Type: application/json" -d @params.json
```

## Test

- `engine/tests/test_cnc_pcbgen.py`: generatore, vincoli e 422.
- `engine/tests/test_cnc_pcb_api.py`: API anteprima + job + errori.
- `engine/tests/test_cnc_kicad_import.py`: import KiCad (parser S-expr,
  mapping, 422, round-trip file->job 201, fixture reale KiCad 10 con
  contorno non rettangolare -> 422).
