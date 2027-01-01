# FabCompass

**English** · [Italiano](#italiano)

**3D printing, CNC and laser in one program, guided step by step. Free, forever.**

> Up to 0.3.0-beta it was called **OrcaForge**: same project, new name.
> Settings, calibrations and saved jobs stay where they are.

FabCompass is for people who own a 3D printer, a small CNC or a laser and
want to *make things*, not learn five different programs. Pick what you
want to make, answer a few questions, and FabCompass prepares the file and
sends it to the machine. If you come from 3D printing, the CNC is explained
in the same words, and the other way round.

The app speaks English and Italian.

<!-- TODO: screenshot of the "What do you want to make?" guide and of a result (e.g. a printed figurine) -->

> **Status: public beta (0.17.0-beta), Windows, Linux and Mac.** The main features are
> tested on real machines (Snapmaker U1, Bambu Lab A1 mini, Anycubic Kobra X); others are
> marked "to be verified" in the [compatibility table](docs/compatibilita.md) (in Italian).
>
> Since 0.7.0-beta FabCompass **updates itself**: at startup it checks for a
> new version and asks whether to install it.

## What you can do

**Start from an idea, not from a file.** The *What do you want to make?* page
collects 111 guided tools: say what you need (a gift, a sign, a spare part,
an engraving) and it takes you to the right tool.

**3D printing**
- Prepare prints with your printer's official profiles (OrcaSlicer engine).
- Ready-made generators: plates and signs, keychains and coasters, cards,
  3D QR codes, photos in relief or in colour, surface textures, dice from 4
  to 20 faces, interlocking bricks compatible with the most common ones and
  a catalogue of 179 numbered parts (3001, 3039, 1751…; needs OpenSCAD, free).
- **Figurine from a photo:** from a photo of a person, a colour figurine with
  a big head, with hair, beard and glasses chosen from the photo.
- **Copy an object:** walk around it with your phone, upload the video and get
  a closed 3D part in its real size, thanks to a sheet you print and put under
  it. Plain or shiny objects get a simpler shape, from their outline. It runs
  on your PC, no NVIDIA card needed (COLMAP + OpenMVS, downloaded
  only if you use it; on Linux Ubuntu 24.04 or newer).
- **Fashion and home, print-in-place:** chainmail fabric, printing on tulle
  (automatic pause), an assemble-it-yourself bag, clothing panels, a link
  belt (also coiled and printed in one piece), TPU slippers, sandals, closed
  shoes and mesh sneakers on your size, and a plate-link fly curtain printed
  already joined.
- **Plate with several objects:** different ideas and your own STL/3MF/OBJ
  files in one print, arranged automatically on the plate; what doesn't fit
  goes on another plate.
- **Relief map:** choose the area on a real map by moving and resizing a frame,
  then see the preview: a mountain, an island or your town centre with roads,
  water and buildings (OpenStreetMap, plus Microsoft buildings where
  OpenStreetMap has none), one colour per part; optionally your country's
  map stays on your PC and no server is needed.
- Multi-colour prints, with a choice of where to purge at colour changes.
- **Before printing:** optional bed leveling, flow calibration and vibration
  check, saved per printer (Bambu Lab and Snapmaker U1).
- Guided calibrations (temperature, flow, retraction, supports…), saved per
  printer and filament, with a **quick calibration** in two prints for a new
  filament; in the Spool storage each spool shows whether it is calibrated.
- **One project, several printers:** open a 3MF project with several plates and
  choose a printer for each plate, even different models.
- Sending, starting, pausing, camera and timelapse on network printers.
- Spool storage, also with [Spoolman](https://github.com/Donkie/Spoolman).

**CNC**
- Toolpaths from DXF/SVG drawings (profiles with tabs, pockets, holes,
  engraving, V-carving), surfacing, ready-made ideas, PCBs from KiCad, a
  height map of the bed to work on uneven surfaces.
- **Carve a copied object:** the object filmed with your phone, one side in
  relief or whole, in two halves to glue together.
- G-code for Grbl and Makera (Z1 Pro / Carvera).

**Laser**
- Engraving and cutting from drawings and photos, ready-made ideas, Grbl laser G-code.
- **Copied object in slices:** numbered layers to cut and glue on top of each
  other, with the outline of the next one engraved.

**And also**
- **Search and Import:** find models on the best-known sites and import them in one click.
- **Academy and Materials:** short lessons with animated slides, quizzes and material sheets, written for beginners.
- **Checks for every machine:** icons that show at a glance which calibrations and tests are done and which are missing (3D printing per filament, laser, CNC).

## Artificial intelligence, only on your PC

Some features (cutting out the subject of a photo, depth, a 3D model from a
photo, drawing the figurine) use AI models **that run on your computer**.
They are downloaded only if you use them, and your photos never leave your
PC. No subscriptions, no cloud.

The models and their licences are listed below, in
[Third-party projects](#third-party-projects).

## Compatible machines

FabCompass prepares the file for **any FDM printer**. What it can do
afterwards depends on the printer:

| Connection | Examples | What FabCompass does |
|---|---|---|
| Klipper / Moonraker | Snapmaker U1, Voron, Qidi, Sovol SV08, Creality K1/K2 (root) | Full control |
| Bambu Lab on LAN | A1, A1 mini, P1S, X1C, H2D | Full control |
| PrusaLink, OctoPrint | Prusa MK4, Core One, any printer with OctoPrint | Full control |
| Anycubic | Kobra X in LAN mode, no plugin (tested with a real print); Kobra 3 / S1 with Rinkhals; the others with their own slicer or a USB stick | Full or file only |
| CNC and laser | Grbl (Genmitsu 3018…), Makera Z1 Pro / Carvera, Grbl lasers | G-code and USB sending |

We only use **official or open** interfaces: no keys extracted from
manufacturers' programs, no protections bypassed.
Details and test status: [docs/compatibilita.md](docs/compatibilita.md) (in Italian).

## What has been tested

Last full check: 14 December 2026.

**Tests on real machines**

| Machine | What has been tested |
|---|---|
| Snapmaker U1 | Complete prints; status, filaments of the 4 toolheads, light and camera |
| Bambu Lab A1 mini | Complete prints |
| Makera Z1 Pro (CNC) | Connection, status, axis movement, light, air blast on the part, ioniser, machine fan, file list, camera. **A complete job has not been run yet.** |
| Makera Carvera and Carvera Air (CNC and laser module) | **Never tested on a real machine.** Every command (model, axis travel, light, vacuum, compressed air, fan, tool change, probe, memory) is checked against Makera's official firmware and a simulator. |
| Galvo lasers with a JCZ/EZCAD2 board (ComMarker B4 and UV/green lasers) and photos inside K9 crystal | **No real laser job.** Direct USB connection without EZCAD: protocol, red light, points and Z axis tested only on the board simulator. Photos on metal and slate with the B4 (fibre) go through the same direct sending, tested only on the simulator. Inside crystal you need green or UV lasers. Monport UV lasers have a BSL board: FabCompass only prepares the files. |

**Copy an object from a video:** tested on computer-generated videos of known
parts (82.2 × 45.3 × 80.0 mm measured, 82 × 45 × 80 real), including plain and
shiny ones, and on a public set of 47 real photos. **Never tested yet with a
real phone video.**

**Automatic tests (no machines)**

- 2077 automatic engine tests, all passing, plus the interface build.
- **CNC (Z1 Pro and Genmitsu 3018):** all ready-made ideas (lettering,
  keychains, coasters, chopping boards, trays, boxes, puzzles, tool holders,
  reliefs), jobs from SVG and DXF files, the air run, the simulation of the
  finished part and surfacing. The G-code is checked: spindle on, cutter
  inside the part, lines within the Z1's limit. The Z1 is simulated
  following its official firmware.
- **Laser (Mecpow X5 Pro and the Z1 laser module):** all ready-made ideas,
  jobs from SVG, the outline test and finger-jointed boxes. The G-code is
  checked (laser on and power).
- **3D printing:** preparation with OrcaSlicer on Snapmaker U1, A1 mini,
  Kobra 3, Kobra S1, Kobra X and a generic printer; QR codes, business
  cards, coasters, calibration tests and all the 3D ideas (signs,
  figurines, objects from photos, dice…).

**Not tested yet**

- **Laser: no test on a real laser.** The laser G-code is checked only by
  the automatic tests: neither the Mecpow X5 Pro nor the Z1 laser module has
  been used. If you have a laser and try it, tell us how it went.
- A complete CNC job on the Z1 Pro and any job on the Genmitsu 3018.
- The other Anycubic printers and Bambu Lab models: the file is prepared,
  but sending and control have not been tested on the machines.
- **Before printing** (bed leveling, flow calibration, vibration check):
  built following Bambu Studio and the public Snapmaker U1 firmware, not yet
  tried on the printers.
- **One colour per part:** splitting is tested on real MakerWorld projects
  and the plates are prepared with OrcaSlicer, but no part has been printed
  and assembled yet: the joint clearance (0.15 mm per side) needs a real
  print. Colour patches painted on curved surfaces are not split yet.
- **Bricks from a photo:** the photo becomes a set of building plates with
  layer-by-layer instructions and plates per colour, but no plate has been
  printed yet: the fit with real bricks needs a test print.
- **More colours than toolheads** on the figurine (up to 8, with a pause to
  swap filament): checked only on the G-code, not printed yet.

## Installation

Download the installer from the [Releases](../../releases) page:

- **Windows:** the `…_x64-setup.exe` file; run it.
- **Linux** (new in 0.8.2-beta, **not yet tested on a real PC**): the
  `.AppImage` (any distribution: make it executable with
  `chmod +x` and open it; it updates itself) or the `.deb` (Debian, Ubuntu,
  Mint; no automatic updates). For USB machines your user must be in the
  `dialout` group.

- **Mac** (new in 0.14.1-beta, Apple chip M1 or later, macOS 14 or newer,
  **not yet tested with real machines**): open the `.dmg` and drag FabCompass
  into Applications. It has no paid Apple signature, so the first time macOS
  blocks it: go to *System Settings → Privacy & Security* and press *Open
  Anyway*. When asked about the local network, answer *Allow*. It updates
  itself.

At first start a short guide checks that your PC has everything (OrcaSlicer
for 3D printing).

**Always-on PC and phone (Windows):** in *System → Server and phone* you can
turn on server mode (FabCompass starts with Windows and keeps running next to
the clock, even with the screen off) and follow the guide to open it from your
phone through [Tailscale](https://tailscale.com), also away from home. It
starts when you sign in to Windows. On the phone you get a dedicated view with
large buttons: machines with camera, progress, total hours, filament used and loaded
spools, print queues, a guided print
from a model, spool inventory. On the PC nothing changes. From the phone,
lasers and CNCs start only if you confirm you are in front of the machine.

**Notifications:** your phone alerts you when a job finishes, when a machine
stops or waits for you, and when it disappears from the network, even with
FabCompass closed (iPhone: iOS 16.4 or later, from the Home Screen icon). The
camera can also watch every print by itself and alert you, or pause it, when it
sees “spaghetti”. Your PC sends the alerts; the text is encrypted, so Apple and
Google deliver it without reading it. Camera pictures never leave your PC.

## Free, forever

FabCompass is and will stay free, with no ads and no affiliate links in the
program. It is free software: you can read its code, change it and
redistribute it under the licence.

### How to support the project

You don't need to spend anything. If FabCompass is useful to you:

- **subscribe to the YouTube channel [Walter Maker Labs](https://www.youtube.com/@waltermakerlabs)**
  (in Italian): there I test the machines I really use, with real
  measurements, mistakes and results;
- star the project here on GitHub;
- report problems and share your tests in the [Issues](../../issues),
  especially if you have a machine we haven't tested yet.
  How to do it, and how to send code: [CONTRIBUTING.md](CONTRIBUTING.md).

If you want to contribute actively and help the project move faster,
**[become a channel member](https://www.youtube.com/@waltermakerlabs/join)**
(optional, paid). Membership gives nothing extra in the program: FabCompass
stays the same and free for everyone.

## For developers

Web app (React + TypeScript + Vite + three.js) packaged with Tauri, plus a
local Python engine (FastAPI) that prepares CNC and laser toolpaths and runs
OrcaSlicer from the command line for 3D printing. Architecture:
[ARCHITECTURE.md](ARCHITECTURE.md). Code comments are mostly in Italian.

```powershell
# engine
cd engine
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# interface (another terminal)
cd frontend
npm install
npm run dev
```

Engine tests: `python -m pytest tests` inside `engine/`.

## Third-party projects

FabCompass exists thanks to many open projects. Thanks to all their
authors. The full list, with licences, versions and how each one is used,
is in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) and in the
[Italian section](#progetti-di-terze-parti) below. In short:

- **External programs:** OrcaSlicer (AGPL-3.0), Anycubic Slicer Next
  (AGPL-3.0), OpenSCAD (GPL-2.0+), stable-diffusion.cpp (MIT), COLMAP
  (BSD-3-Clause) and OpenMVS (AGPL-3.0) to copy an object from a video.
- **Printers and services FabCompass talks to:** Klipper / Moonraker
  (GPL-3.0), PrusaLink (GPL-3.0), OctoPrint (AGPL-3.0), Rinkhals (MIT),
  Spoolman (MIT).
- **AI models (run on your PC, downloaded only if used):** U²-Net via rembg,
  Depth Anything V2 Small, TripoSR, FLUX.2 [klein] 4B + Qwen3-4B, the Obico
  network.
- **Map data:** © OpenStreetMap contributors (ODbL); Microsoft Global ML
  Building Footprints (ODbL).
- **3D models:** hair, glasses, hats, clothes and shoes of the figurine
  from [vinish.dev](https://vinish.dev/free-3d-models/categories),
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Fonts:** Lilita One, Archivo Black, Bebas Neue, Pacifico, Black Ops One
  (SIL Open Font License 1.1).

## Licence

FabCompass is free software released under the **GNU AGPL-3.0** licence (see
[LICENSE](LICENSE)). Copyright © 2026 Walter Esposito.

FabCompass **does not include** the code of OrcaSlicer, Spoolman or the other
tools: it uses them "at a distance", OrcaSlicer as an **external program**
(command line), Spoolman and the printers over **REST/HTTP**. They stay
separate programs, each with its own licence; there is no linking and no
copied code.

---

<a id="italiano"></a>

# FabCompass (italiano)

[English](#fabcompass) · **Italiano**

**Stampa 3D, CNC e laser in un solo programma, guidato passo passo. Gratis, per sempre.**

> Fino alla 0.3.0-beta si chiamava **OrcaForge**: è lo stesso progetto con un nome nuovo.
> Le impostazioni, le calibrazioni e i lavori già salvati restano dove sono.

FabCompass è pensato per chi ha una stampante 3D, una piccola CNC o un laser
e vuole *fare delle cose*, non studiare cinque programmi diversi. Scegli
cosa vuoi ottenere, rispondi a poche domande e FabCompass prepara il file e
lo manda alla macchina. Chi arriva dalla stampa 3D trova la CNC spiegata con
le stesse parole, e viceversa.

<!-- TODO: screenshot della Guida «Cosa vuoi fare?» e di un risultato (es. pupazzetto stampato) -->

> **Stato: beta pubblica (0.17.0-beta), Windows, Linux e Mac.** Le funzioni principali sono
> provate su macchine vere (Snapmaker U1, Bambu Lab A1 mini, Anycubic Kobra X); altre sono
> segnalate come «da verificare» nella [tabella di compatibilità](docs/compatibilita.md).
>
> Dalla 0.7.0-beta FabCompass **si aggiorna da solo**: all'avvio controlla se c'è
> una versione nuova e chiede se installarla.

## Cosa puoi fare

**Partire da un'idea, non da un file.** La pagina *Cosa vuoi fare?* raccoglie
111 strumenti guidati: dici cosa ti serve (un regalo, un'insegna, un pezzo di
ricambio, un'incisione) e ti porta allo strumento giusto.

**Stampa 3D**
- Prepara la stampa con i profili ufficiali della tua stampante (motore OrcaSlicer).
- Generatori pronti: targhe e insegne, portachiavi e sottobicchieri, biglietti,
  QR code in 3D, foto in rilievo o a colori, texture sulle superfici, dadi
  da 4 a 20 facce, mattoncini a incastro compatibili con quelli più diffusi e un catalogo di 179
  pezzi con il loro numero (3001, 3039, 1751…; serve OpenSCAD, gratuito).
- **Pupazzetto da foto:** dalla foto di una persona un pupazzetto a colori con
  la testa grande, con capelli, barba e occhiali scelti dalla foto.
- **Copia un oggetto:** gli giri intorno con il telefono, carichi il video e
  ottieni un pezzo 3D chiuso con le misure vere, grazie a un foglio da stampare
  e mettergli sotto. Se è liscio o lucido la forma, più semplice, viene dal
  contorno. Lavora sul tuo PC, senza scheda NVIDIA (COLMAP + OpenMVS,
  scaricati solo se la usi; su Linux Ubuntu 24.04 o più recente).
- **Moda e casa, stampate già unite:** tessuto a maglie, stampa sul tulle
  (pausa automatica), borsa montabile, pannelli per vestiti, cintura a maglie
  (anche arrotolata in un pezzo), ciabatte, sandali, scarpe chiuse e sneaker
  traforate in TPU sul tuo numero, tenda antimosche a piastrine già unite.
- **Piatto con più oggetti:** idee diverse e i tuoi file STL/3MF/OBJ in una
  sola stampa (per esempio quattro mattoncini, una targa e uno stencil),
  disposti da soli in base al piatto; quello che non ci sta va su un altro piatto.
- **Mappa in rilievo:** scegli la zona su una mappa vera, spostando e
  ridimensionando un riquadro, poi vedi l'anteprima: una montagna, un'isola o il centro della tua città con
  strade, acqua ed edifici (OpenStreetMap, più gli edifici di Microsoft dove
  OpenStreetMap non li ha), un colore per pezzo; volendo, la
  mappa della tua nazione resta sul PC e non serve più il server.
- Stampe a più colori, con scelta dello spurgo al cambio colore.
- **Prima di stampare:** livellamento del piatto, calibrazione del flusso e
  controllo delle vibrazioni facoltativi, salvati per stampante (Bambu Lab e
  Snapmaker U1).
- Calibrazioni guidate (temperatura, flusso, retrazione, supporti…), salvate per stampante e filamento, con la **calibrazione rapida** in due stampe per un filamento nuovo; nel Magazzino ogni bobina mostra se è calibrata.
- **Un progetto, più stampanti:** apri un progetto 3MF con più piatti e scegli
  la stampante per ogni piatto, anche di modelli diversi.
- Invio, avvio, pausa, fotocamera e timelapse sulle stampanti collegate in rete.
- Magazzino delle bobine, anche con [Spoolman](https://github.com/Donkie/Spoolman).

**CNC**
- Percorsi utensile da disegni DXF/SVG (contorni con ponticelli, tasche, fori,
  incisioni, fresa a V), spianatura, idee pronte, circuiti
  stampati da KiCad, mappa del piano per lavorare su superfici non perfette.
- **Scolpisci un oggetto copiato:** l'oggetto ripreso con il telefono, un lato in
  rilievo o intero, in due metà da incollare.
- G-code per Grbl e Makera (Z1 Pro / Carvera).

**Laser**
- Incisione e taglio da disegni e foto, idee pronte, G-code Grbl laser.
- **Oggetto copiato, a fette:** strati numerati da tagliare e incollare, con inciso
  il contorno di quello che va sopra.

**E poi**
- **Cerca e Importa:** trova modelli sui siti più noti e importali in un clic.
- **Accademia e Materiali:** lezioni brevi con slide animate, quiz e schede sui materiali, scritte per chi comincia.
- **Controlli di ogni macchina:** icone che dicono subito quali calibrazioni e prove sono fatte e quali mancano (stampa 3D per filamento, laser, CNC).

## Intelligenza artificiale, solo sul tuo PC

Alcune funzioni (ritaglio della foto, profondità, modello 3D da una foto,
disegno del pupazzetto) usano modelli di IA **che girano sul tuo computer**.
Si scaricano solo se li usi, e le tue foto non escono dal PC. Niente
abbonamenti, niente cloud.

I modelli usati e le loro licenze sono elencati più sotto, in
[Progetti di terze parti](#progetti-di-terze-parti).

## Macchine compatibili

FabCompass prepara il file per **qualsiasi stampante FDM**. Quello che può fare
dopo dipende dalla stampante:

| Collegamento | Esempi | Cosa fa FabCompass |
|---|---|---|
| Klipper / Moonraker | Snapmaker U1, Voron, Qidi, Sovol SV08, Creality K1/K2 (root) | Controllo completo |
| Bambu Lab in LAN | A1, A1 mini, P1S, X1C, H2D | Controllo completo |
| PrusaLink, OctoPrint | Prusa MK4, Core One, qualsiasi stampante con OctoPrint | Controllo completo |
| Anycubic | Kobra X in Modalità LAN, senza plugin (provata con una stampa vera); Kobra 3 / S1 con Rinkhals; le altre col loro slicer o con la chiavetta | Completo o solo file |
| CNC e laser | Grbl (Genmitsu 3018…), Makera Z1 Pro / Carvera, laser Grbl | G-code e invio USB |

Usiamo solo interfacce **ufficiali o aperte**: niente chiavi estratte dai
programmi dei produttori, niente protezioni aggirate.
Dettagli e stato delle prove: [docs/compatibilita.md](docs/compatibilita.md).

## Cosa è stato provato

Ultima verifica completa: 14 dicembre 2026.

**Prove sulle macchine vere**

| Macchina | Cosa è stato provato |
|---|---|
| Snapmaker U1 | Stampe complete; stato, filamenti delle 4 testine, luce e fotocamera |
| Bambu Lab A1 mini | Stampe complete |
| Makera Z1 Pro (CNC) | Collegamento, stato, movimento degli assi, luce, soffio d'aria sul pezzo, ionizzatore, ventola della macchina, elenco dei file, fotocamera. **Una lavorazione completa non è ancora stata fatta.** |
| Makera Carvera e Carvera Air (CNC e modulo laser) | **Mai provate su una macchina vera.** Ogni comando (modello, corsa degli assi, luce, aspiratore, aria compressa, ventola, cambio utensile, sonda, memoria) è controllato sul firmware ufficiale di Makera e su un simulatore. |
| Laser galvo con scheda JCZ/EZCAD2 (ComMarker B4 e laser UV/verdi) e foto nel cristallo K9 | **Nessun lavoro laser vero.** Collegamento diretto via USB senza EZCAD: protocollo, luce rossa, punti e asse Z provati solo sul simulatore della scheda. Le foto su metallo e ardesia col B4 (fibra) passano dallo stesso invio diretto, provato solo sul simulatore. Dentro il cristallo servono laser verdi o UV. I Monport UV hanno una scheda BSL: FabCompass prepara solo i file. |

**Copia un oggetto con un video:** provata su video generati al computer di
pezzi noti (misurati 82,2 × 45,3 × 80,0 mm, veri 82 × 45 × 80), anche lisci e
lucidi, e su una serie pubblica di 47 foto vere. **Mai provata finora con un
vero video del telefono.**

**Prove automatiche (senza macchine)**

- 2077 test automatici del motore, tutti superati, più la compilazione
  dell'interfaccia.
- **CNC (Z1 Pro e Genmitsu 3018):** tutte le idee pronte (scritte,
  portachiavi, sottobicchieri, taglieri, vassoi, scatole, puzzle, porta
  attrezzi, rilievi), il lavoro da file SVG e DXF, la prova in aria, la
  simulazione del pezzo finito e la spianatura. Il G-code è controllato:
  mandrino acceso, fresa dentro al pezzo, righe entro il limite della Z1.
  La Z1 è simulata seguendo il suo firmware ufficiale.
- **Laser (Mecpow X5 Pro e modulo laser della Z1):** tutte le idee pronte,
  il lavoro da SVG, la prova del contorno e le scatole a incastro. Il
  G-code è controllato (accensione e potenza del laser).
- **Stampa 3D:** preparazione con OrcaSlicer su Snapmaker U1, A1 mini,
  Kobra 3, Kobra S1, Kobra X e stampante generica; QR, biglietti da
  visita, sottobicchieri, prove di calibrazione e tutte le idee 3D
  (insegne, pupazzetti, oggetti da foto, dadi…).

**Non ancora provato**

- **Laser: nessuna prova su un laser vero.** Il G-code laser è controllato
  solo dai test automatici: né il Mecpow X5 Pro né il modulo laser della
  Z1 sono stati usati. Se hai un laser e lo provi, raccontaci com'è andata.
- Una lavorazione CNC completa sulla Z1 Pro e qualsiasi lavoro sulla
  Genmitsu 3018.
- Le altre stampanti Anycubic e Bambu Lab: il file viene preparato, ma
  l'invio e il controllo non sono stati provati sulle macchine.
- **Prima di stampare** (livellamento, calibrazione del flusso, vibrazioni):
  fatto seguendo Bambu Studio e il firmware pubblico della Snapmaker U1, non
  ancora provato sulle stampanti.
- **Un colore per pezzo:** la divisione è provata su progetti veri di
  MakerWorld (anche quelli dipinti col pennello: le facce piatte dipinte
  diventano piastrine a incastro, i fondi e le fasce tutt'attorno strati
  impilati) e i piatti si preparano con OrcaSlicer,
  ma nessun pezzo è ancora stato stampato e montato: il gioco degli
  incastri (0,15 mm per lato) va confermato con una stampa vera. Le
  macchie di colore dipinte su superfici curve non si dividono ancora.
- **Mattoncini da una foto:** la foto diventa un set di piastrine da
  costruzione con istruzioni strato per strato e piatti per colore, ma
  nessuna piastrina è ancora stata stampata: l'incastro con i mattoncini
  veri va confermato con una stampa di prova.
- **Più colori che testine** nel pupazzetto (fino a 8, con una pausa per
  cambiare il filamento): controllato solo sul G-code, non ancora stampato.

## Installazione

Scarica l'installatore dalla pagina [Releases](../../releases):

- **Windows:** il file `…_x64-setup.exe`; avvialo.
- **Linux** (novità della 0.8.2-beta, **non ancora provato su un PC
  vero**): l'`.AppImage` (qualsiasi distribuzione: rendilo eseguibile con
  `chmod +x` e aprilo; si aggiorna da solo) oppure il `.deb` (Debian,
  Ubuntu, Mint; senza aggiornamenti automatici). Per le macchine via USB il
  tuo utente deve stare nel gruppo `dialout`.

- **Mac** (novità della 0.14.1-beta, chip Apple M1 o successivo, macOS 14 o
  più recente, **non ancora provato con macchine vere**): apri il `.dmg` e
  trascina FabCompass in Applicazioni. Non ha la firma a pagamento di Apple,
  quindi la prima volta macOS lo blocca: vai in *Impostazioni di Sistema →
  Privacy e sicurezza* e premi *Apri comunque*. Quando chiede della rete
  locale, rispondi *Consenti*. Si aggiorna da solo.

Al primo avvio una breve guida controlla che sul PC ci sia tutto
(OrcaSlicer per la stampa 3D).

**PC sempre acceso e telefono (Windows):** in *Sistema → Server e telefono*
puoi attivare la modalità server (FabCompass parte con Windows e resta acceso
accanto all'orologio, anche a schermo spento) e seguire la guida per aprirlo
dal telefono con [Tailscale](https://tailscale.com), anche fuori casa. Parte
quando fai l'accesso a Windows. Sul telefono trovi una vista apposta con
pulsanti grandi: macchine con telecamera, avanzamento, ore totali, filamento
usato e bobine caricate, code di stampa, stampa
guidata da un modello, magazzino delle bobine. Sul PC non cambia niente. Dal
telefono laser e CNC partono solo se confermi di essere davanti alla macchina.

**Notifiche:** il telefono ti avvisa quando un lavoro finisce, quando una
macchina si ferma o aspetta te e quando sparisce dalla rete, anche con
FabCompass chiuso (iPhone: iOS 16.4 o più recente, dall'icona sulla schermata
Home). La fotocamera può anche guardare da sola ogni stampa e avvisarti, o
metterla in pausa, se vede gli «spaghetti». Gli avvisi li manda il tuo PC; il
testo è cifrato, quindi Apple e Google lo consegnano senza leggerlo. Le foto
della fotocamera non escono dal PC.

## Gratis, per sempre

FabCompass è e resterà gratuito, senza pubblicità e senza link di
affiliazione nel programma. È software libero: puoi leggerne il codice,
modificarlo e ridistribuirlo secondo la licenza.

### Come sostenere il progetto

Non serve spendere niente. Se FabCompass ti è utile:

- **iscriviti al canale YouTube [Walter Maker Labs](https://www.youtube.com/@waltermakerlabs)**:
  lì provo le macchine che uso davvero, con misure, errori e risultati reali;
- metti una ⭐ al progetto qui su GitHub;
- segnala i problemi e racconta le tue prove nelle [Issues](../../issues),
  soprattutto se hai una macchina che non abbiamo ancora provato.
  Come farlo, e come mandare codice: [CONTRIBUTING.md](CONTRIBUTING.md#contribuire-a-fabcompass-italiano).

Se vuoi contribuire attivamente e far progredire il progetto più
velocemente, **[abbonati al canale](https://www.youtube.com/@waltermakerlabs/join)**
(abbonamento facoltativo, a pagamento). L'abbonamento non dà niente in più
nel programma: FabCompass resta uguale e gratuito per tutti.

## Per sviluppatori

App web (React + TypeScript + Vite + three.js) impacchettata con Tauri, più
un motore locale in Python (FastAPI) che prepara i percorsi CNC e laser e
usa OrcaSlicer da riga di comando per la stampa 3D. Architettura:
[ARCHITECTURE.md](ARCHITECTURE.md).

```powershell
# motore
cd engine
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# interfaccia (altro terminale)
cd frontend
npm install
npm run dev
```

Test del motore: `python -m pytest tests` dentro `engine/`.

## Progetti di terze parti

FabCompass esiste grazie a molti progetti aperti. Grazie a tutti i loro
autori. Qui l'elenco in breve; licenze, versioni e dettagli d'uso sono in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

**Programmi usati come strumenti esterni**

| Progetto | A cosa serve | Licenza |
|---|---|---|
| [OrcaSlicer](https://github.com/SoftFever/OrcaSlicer) | Prepara le stampe 3D (da riga di comando) | AGPL-3.0 |
| Anycubic Slicer Next | Stampe per le Anycubic chiuse (derivato da OrcaSlicer) | AGPL-3.0 |
| [OpenSCAD](https://openscad.org) | Modelli .scad con misure modificabili (si installa a parte) | GPL-2.0+ |
| [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) | Esegue sul PC i modelli che disegnano le immagini | MIT |

**Stampanti e servizi con cui FabCompass parla in rete**

| Progetto | A cosa serve | Licenza |
|---|---|---|
| [Klipper](https://github.com/Klipper3d/klipper) / [Moonraker](https://github.com/Arksine/moonraker) | Stampanti Klipper (es. Snapmaker U1) | GPL-3.0 |
| [PrusaLink](https://github.com/prusa3d/Prusa-Link) | Stampanti Prusa | GPL-3.0 |
| [OctoPrint](https://github.com/OctoPrint/OctoPrint) | Stampanti con OctoPrint | AGPL-3.0 |
| [Rinkhals](https://github.com/rinkhals-community/Rinkhals) | Firmware aperto per Anycubic Kobra 3 / S1 | MIT |
| [Spoolman](https://github.com/Donkie/Spoolman) | Magazzino delle bobine | MIT |

**Copia un oggetto con un video (si scaricano solo se la usi)**

| Progetto | A cosa serve | Licenza |
|---|---|---|
| [COLMAP](https://github.com/colmap/colmap) | Capisce da dove è stato ripreso l'oggetto | BSD-3-Clause |
| [OpenMVS](https://github.com/cdcseacave/openMVS) | Ricostruisce la superficie | AGPL-3.0 |

**Modelli di intelligenza artificiale (girano sul PC, si scaricano solo se li usi)**

| Modello | A cosa serve | Licenza |
|---|---|---|
| [U²-Net](https://github.com/xuebinqin/U-2-Net) (via [rembg](https://github.com/danielgatis/rembg)) | Ritaglia il soggetto dalle foto | Apache-2.0 (rembg MIT) |
| [Depth Anything V2 Small](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf) | Rilievo da foto (stima della profondità) | Apache-2.0 |
| [TripoSR](https://huggingface.co/stabilityai/TripoSR) (conversione di [Modelado](https://github.com/alegauss/modelado)) | Oggetto 3D da una foto | MIT |
| [FLUX.2 [klein] 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) + [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B) | Foto rimessa di fronte, immagine da una descrizione | Apache-2.0 |
| Rete di [Obico](https://github.com/TheSpaghettiDetective/obico-server) | Riconosce gli errori di stampa dalla fotocamera | AGPL-3.0 |

**Dati delle mappe**

- © contributori di OpenStreetMap (ODbL); Microsoft Global ML Building
  Footprints (ODbL), solo dove OpenStreetMap non ha gli edifici.

**Modelli 3D**

- Capelli, occhiali, cappelli, vestiti e scarpe del pupazzetto: modelli di
  [vinish.dev](https://vinish.dev/free-3d-models/categories), licenza
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), adattati al
  pupazzetto. L'elenco di ogni modello è in THIRD-PARTY-NOTICES.md.

**Font**

- Lilita One, Archivo Black, Bebas Neue, Pacifico, Black Ops One (Google
  Fonts), licenza SIL Open Font License 1.1.

**Librerie principali**

- **Motore (Python):** FastAPI, Starlette, Uvicorn, Pydantic,
  python-multipart, httpx, paho-mqtt, pyserial, ezdxf, Pillow, NumPy, SciPy,
  trimesh, svgpathtools, manifold3d, onnxruntime, segno, FullControl.
- **Interfaccia:** React, React Router, three.js, React Three Fiber,
  i18next, Vite, TypeScript.
- **Programma desktop e installatore:** Tauri, Capacitor, PyInstaller, NSIS.

**Progetti consultati come riferimento (nessun codice copiato)**

- [MakeraZ1Firmware](https://github.com/MakeraInc/MakeraZ1Firmware) (GPL-3.0):
  il firmware ufficiale della Z1, letto per usare i comandi giusti.
- [OpenSpindle](https://github.com/openspindle/openspindle),
  [makera-z1-pendant](https://github.com/jimmyvegas29/makera-z1-pendant),
  [ha-makera-z1](https://github.com/Kannix2005/ha-makera-z1),
  [z1-macros](https://github.com/blackveilprecision/z1-macros) (MIT):
  collegamento, comandi manuali e fotocamera della Makera Z1.
- [cnc-facing](https://github.com/nilsan/cnc-facing) (MPL-2.0): idee per la spianatura.
- [Potrace](https://potrace.sourceforge.net/) (GPL-2.0+): idee per trasformare le foto in linee.
- [Modelado](https://github.com/alegauss/modelado) (Apache-2.0): idea del rilievo e dell'oggetto 3D da foto.
- [LEGO.scad](https://github.com/cfinke/LEGO.scad) (MIT): misure dei mattoncini a incastro e catalogo di 179 pezzi (incluso con la sua licenza, una riga modificata).
- La [guida alle calibrazioni di OrcaSlicer](https://www.orcaslicer.com/wiki/guides/calibration_guide):
  ordine e valori delle prove di calibrazione.

## Licenza

FabCompass è software libero rilasciato con licenza **GNU AGPL-3.0** (vedi
[LICENSE](LICENSE)). Copyright © 2026 Walter Esposito.

FabCompass **non incorpora** il codice di OrcaSlicer, Spoolman o degli altri
strumenti: li usa "a distanza", OrcaSlicer come **programma esterno** (riga di
comando), Spoolman e le stampanti via **REST/HTTP**. Restano quindi programmi
separati, ciascuno con la propria licenza; non c'è linking né codice copiato.
Crediti e licenze dei progetti usati: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
