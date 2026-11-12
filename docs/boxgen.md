# Generatore di casse (laser)

Modulo engine nativo che genera la piattina 2D di una cassa da tagliare al
laser a partire da misure (larghezza x profondita' x altezza) e spessore del
pannello: niente CAD esterno. Frontend: pagina Laser (`/laser`, tab "Casse").

## Cosa fa

- 5 pannelli chiusi su un unico frame (fondo + 4 pareti), oppure 6 con
  `lid=True` (coperchio piatto, stesse misure del fondo).
- Ogni pannello e' ridotto del `kerf` rispetto alla misura esterna, cosi' i
  tagli laser si combmano: il raggio del raggio laser e' centrato sulla linea
  e mangia `kerf/2` per lato.
- L'SVG e' deterministico (stesse misure -> stesso byte per byte) e in unita'
  mm (`viewBox` 1:1, `width`/`height` con suffisso `mm`): si apre direttamente
  in LightBurn o software simili.

## Design delle giunzioni

- **Spalle angolari**: ogni parete ha un linguetta angolare (spalla) sul bordo
  verticale e un incastro sul bordo inferiore (che diventa la base della
  cassa): una parte di ogni spigolo ha la spalla, la parte adiacente l'incastro,
  cosi' le pareti si assemblano alternando senza colla.
- **Linguette sul fondo**: ogni parete ha 1-2 linguette sul bordo inferiore
  (centrate a 1/4 e 3/4 del bordo), larghezza `finger_size - kerf` e altezza
  pari allo spessore; il fondo ha le sedi (fessure) corrispondenti, profonde
  `spessore + kerf`, nella stessa posizione relativa. Con `kerf=0` la
  linguetta entra a filo; con `kerf>0` la giunzione ha un gioco del kerf che
  assorbe la tolleranza del taglio.
- Le linguette sono omesse se toccassero la zona angolare (primo/ultimo
  `finger_size` del bordo, dove stanno le spalle).

## API engine

`engine/app/services/laser/boxgen.py`:

- `BoxParams(width, depth, height, thickness, kerf=0.2, finger_size=10.0,
  lid=False, dividers=0)` - misure in mm. `dividers`: N pannelli divisori
  interni press-fit che attraversano la depth (UI: 0..12, default 0 =
  nessuno: output invariato). Vincoli (ValueError): width/depth/height/
  thickness > 0; width e depth > 2*thickness; 0 < finger_size < height;
  kerf >= 0; dividers intero non negativo (con dividers > 0 la width deve
  contenere i N pannelli).
- `build_box(p: BoxParams) -> str` - SVG completo (root `<svg>` con
  width/height in mm, un `<path>` chiuso per pannello, stroke rosso `#ff0000`
  come convenzione di taglio LightBurn). Solleva `ValueError` su misure non
  valide.

### Endpoint (engine/app/main.py)

- `POST /api/laser/box` - body `{width, depth, height, thickness, kerf?,
  finger_size?, lid?, dividers?}` (stessi default di BoxParams; `finger_size: null` =
  auto). Risposta 200: `{svg, width_mm, height_mm, filename}` (contratto
  `BoxFlatPreview` atteso dal frontend). Misure non valide -> 422 col motivo
  (mai 500).
- `POST /api/laser/box/job` - stesso body + `machine_id`. Crea un job laser
  reale con la pipeline laser esistente: l'SVG viene salvato in
  `~/.orcaforge/designs/box_<job_id>_....svg`, il G-code in
  `~/.orcaforge/gcode/<job_id>.nc`, il job nasce subito READY. Risposta 201:
  `{job_id}`; dettaglio, preview, G-code e invio dry-run sugli endpoint
  esistenti `GET /api/laser/jobs/{id}[/preview|/gcode]` e
  `POST /api/laser/machines/{machine_id}/send`. Errori: 404 macchina ignota,
  422 misure non valide o toolpath fallito (mai 500).

Operazione di taglio: `profile` con un tool laser `diameter = kerf` (offset
esterno `kerf/2`, feeds di default come il tool laser della macchina):
l'offset sommato al pannello gia' ridotto del kerf risostituisce la geometria
progettata.

## Uso dal frontend

Pagina Laser (`/laser`, tab "Casse",
`frontend/src/features/laser/BoxGenerator.tsx`):

- Larghezza/Profondita'/Altezza + Spessore (mm), Kerf e "Dimensione linguetta"
  (vuoto = auto: 10 mm), opzionale "Coperchio" e "Divisori interni"
  (0..12, 0 = nessuno).
- Anteprima live (debounce 400 ms): piattina `W x H mm` + filename, SVG
  renderizzato come immagine.
- "Inizia job": crea il job sulla macchina laser scelta, attende il READY e
  mostra la preview 3D del toolpath (ToolpathViewer in modalita' laser), il
  G-code e il pannello di invio con la checklist di sicurezza laser.

## Test

- `engine/tests/test_laser_boxgen.py` - modulo: geometria dei pannelli,
  spalle/incastri/linguette/sedi, kerf, lid, determinismo, misure non valide
  (17 test).
- `engine/tests/test_laser_box_api.py` - API: anteprima 200 + forma SVG, 422
  parametri non validi, job 201 READY (Mecpow, dialetto Grbl) e Makera
  (M321..M325), 404 macchina ignota, 422 misure non valide sul job.
  Offline-safe (TestClient + cartelle tmp, nessun hardware reale).

## Divisori interni: verticali, orizzontali e incrociati

I divisori interni sono pannelli piatti (senza sedi/linguette) che
riposano sul fondo e si inseriscono dall'alto col gioco
`_DIV_CLEARANCE`. Due famiglie, attivabili separatamente o insieme:

- `dividers` (verticali): attraversano la depth (fronte-retro) e
  dividono la width in `dividers+1` scomparti; pannelli
  `div_1..div_N`.
- `dividers_horiz` (orizzontali): attraversano la width (sinistra-
  destra) e dividono la depth in `dividers_horiz+1` scomparti;
  pannelli `divh_1..divh_M`, a piena width.

### Incrociati (dividers > 0 e dividers_horiz > 0)

Con entrambe le famiglie attive il reticolo si incrocia a croce
(cross-lap): ogni divisore resta un PANNELLO UNICO (nessuna
segmentazione). I VERTICALI (div_1..div_N, a piena depth) hanno `M`
incavi a meta' altezza tagliati dal bordo BASSO (uno per ogni
orizzontale); gli ORIZZONTALI (divh_1..divh_M, a piena width)
hanno `N` incavi a meta' altezza tagliati dal bordo ALTO (uno per
ogni verticale). A ogni incrocio le due pareti si incastrano come
una "+": il verticale conserva la sua meta' superiore, l'orizzontale
la sua meta' inferiore, senza sovrapposizione.

Incavo: larghezza = `thickness + kerf` (gioco), profondita' =
`(height - kerf - 0.5)/2` (meta' dell'altezza del divisore, con
gioco di inserimento 0.5 mm). La bounding box del pannello non
cambia: gli incavi sono ritagliati dai bordi.

### Validazione

- `dividers_horiz` intero >= 0 (altrimenti 422: "dividers_horiz deve
  essere un intero" / "dividers_horiz non puo' essere negativo").
- Orizzontali: `width - 2*thickness > kerf` e
  `depth - 2*thickness > M*thickness` (altrimenti 422).
- Incrociati: `c_h > kerf` (altrimenti 422 "spaziatura
  insufficiente tra i divisori incrociati").
- `dividers=0` e `dividers_horiz=0` -> SVG identico alla cassa senza
  divisori (retrocompatibile).
