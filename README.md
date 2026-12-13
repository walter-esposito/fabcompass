# FabCompass

**Stampa 3D, CNC e laser in un solo programma, guidato passo passo. Gratis, per sempre.**

> Fino alla 0.3.0-beta si chiamava **OrcaForge**: è lo stesso progetto con un nome nuovo.
> Le impostazioni, le calibrazioni e i lavori già salvati restano dove sono.

FabCompass è pensato per chi ha una stampante 3D, una piccola CNC o un laser
e vuole *fare delle cose*, non studiare cinque programmi diversi. Scegli
cosa vuoi ottenere, rispondi a poche domande e FabCompass prepara il file e
lo manda alla macchina. Chi arriva dalla stampa 3D trova la CNC spiegata con
le stesse parole, e viceversa.

<!-- TODO: screenshot della Guida «Cosa vuoi fare?» e di un risultato (es. pupazzetto stampato) -->

> **Stato: beta pubblica (0.7.1-beta), Windows.** Le funzioni principali sono
> provate su macchine vere (Snapmaker U1, Bambu Lab A1 mini); altre sono
> segnalate come «da verificare» nella [tabella di compatibilità](docs/compatibilita.md).
>
> Dalla 0.7.0-beta FabCompass **si aggiorna da solo**: all'avvio controlla se c'è
> una versione nuova e chiede se installarla.

## Cosa puoi fare

**Partire da un'idea, non da un file.** La pagina *Cosa vuoi fare?* raccoglie
101 strumenti guidati: dici cosa ti serve (un regalo, un'insegna, un pezzo di
ricambio, un'incisione) e ti porta allo strumento giusto.

**Stampa 3D**
- Prepara la stampa con i profili ufficiali della tua stampante (motore OrcaSlicer).
- Generatori pronti: targhe e insegne, portachiavi e sottobicchieri, biglietti,
  QR code in 3D, foto in rilievo o a colori, texture sulle superfici,
  mattoncini a incastro compatibili con quelli più diffusi e un catalogo di 179
  pezzi con il loro numero (3001, 3039, 1751…; serve OpenSCAD, gratuito).
- **Pupazzetto da foto:** dalla foto di una persona un pupazzetto a colori con
  la testa grande, con capelli, barba e occhiali scelti dalla foto.
- **Piatto con più oggetti:** idee diverse e i tuoi file STL/3MF/OBJ in una
  sola stampa (per esempio quattro mattoncini, una targa e uno stencil),
  disposti da soli in base al piatto; quello che non ci sta va su un altro piatto.
- **Mappa in rilievo:** una montagna, un'isola o il centro della tua città con
  strade, acqua ed edifici da OpenStreetMap, un colore per pezzo; volendo, la
  mappa della tua nazione resta sul PC e non serve più il server.
- Stampe a più colori, con scelta dello spurgo al cambio colore.
- Calibrazioni guidate (temperatura, flusso, retrazione, supporti…), salvate per stampante e filamento, con la **calibrazione rapida** in due stampe per un filamento nuovo; nel Magazzino ogni bobina mostra se è calibrata.
- Invio, avvio, pausa, fotocamera e timelapse sulle stampanti collegate in rete.
- Magazzino delle bobine, anche con [Spoolman](https://github.com/Donkie/Spoolman).

**CNC**
- Percorsi utensile da disegni DXF/SVG, spianatura, idee pronte, circuiti
  stampati da KiCad, mappa del piano per lavorare su superfici non perfette.
- G-code per Grbl e Makera (Z1 Pro / Carvera).

**Laser**
- Incisione e taglio da disegni e foto, idee pronte, G-code Grbl laser.

**E poi**
- **Cerca e Importa:** trova modelli sui siti più noti e importali in un clic.
- **Accademia e Materiali:** lezioni brevi e schede sui materiali, scritte per chi comincia.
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
| Anycubic | Kobra 3 / S1 con Rinkhals; le altre col loro slicer o con la chiavetta | Completo o solo file |
| CNC e laser | Grbl (Genmitsu 3018…), Makera Z1 Pro / Carvera, laser Grbl | G-code e invio USB |

Usiamo solo interfacce **ufficiali o aperte**: niente chiavi estratte dai
programmi dei produttori, niente protezioni aggirate.
Dettagli e stato delle prove: [docs/compatibilita.md](docs/compatibilita.md).

## Cosa è stato provato

Ultima verifica completa: 6 dicembre 2026.

**Prove sulle macchine vere**

| Macchina | Cosa è stato provato |
|---|---|
| Snapmaker U1 | Stampe complete; stato, filamenti delle 4 testine, luce e fotocamera |
| Bambu Lab A1 mini | Stampe complete |
| Makera Z1 Pro (CNC) | Collegamento, stato, movimento degli assi, luce, soffio d'aria sul pezzo, ionizzatore, ventola della macchina, elenco dei file, fotocamera. **Una lavorazione completa non è ancora stata fatta.** |
| Makera Carvera e Carvera Air (CNC e modulo laser) | **Mai provate su una macchina vera.** Ogni comando (modello, corsa degli assi, luce, aspiratore, aria compressa, ventola, cambio utensile, sonda, memoria) è controllato sul firmware ufficiale di Makera e su un simulatore. |
| Laser galvo con scheda JCZ/EZCAD2 (ComMarker B4 e laser UV/verdi) e foto nel cristallo K9 | **Nessun lavoro laser vero.** Collegamento diretto via USB senza EZCAD: protocollo, luce rossa, punti e asse Z provati solo sul simulatore della scheda. Sul B4 (fibra 1064 nm) FabCompass usa solo la luce rossa; dentro il cristallo servono laser verdi o UV. |

**Prove automatiche (senza macchine)**

- 1517 test automatici del motore, tutti superati, più la compilazione
  dell'interfaccia.
- **CNC (Z1 Pro e Genmitsu 3018):** tutte le idee pronte (scritte,
  portachiavi, sottobicchieri, taglieri, vassoi, scatole, puzzle, porta
  attrezzi, rilievi), il lavoro da file SVG, la prova in aria, la
  simulazione del pezzo finito e la spianatura. Il G-code è controllato:
  mandrino acceso, fresa dentro al pezzo, righe entro il limite della Z1.
  La Z1 è simulata seguendo il suo firmware ufficiale.
- **Laser (Mecpow X5 Pro e modulo laser della Z1):** tutte le idee pronte,
  il lavoro da SVG, la prova del contorno e le scatole a incastro. Il
  G-code è controllato (accensione e potenza del laser).
- **Stampa 3D:** preparazione con OrcaSlicer su Snapmaker U1, A1 mini,
  Kobra 3, Kobra S1, Kobra X e stampante generica; QR, biglietti da
  visita, sottobicchieri, prove di calibrazione e tutte le 22 idee 3D
  (insegne, pupazzetti, oggetti da foto…).

**Non ancora provato**

- **Laser: nessuna prova su un laser vero.** Il G-code laser è controllato
  solo dai test automatici: né il Mecpow X5 Pro né il modulo laser della
  Z1 sono stati usati. Se hai un laser e lo provi, raccontaci com'è andata.
- Una lavorazione CNC completa sulla Z1 Pro e qualsiasi lavoro sulla
  Genmitsu 3018.
- Le stampanti Anycubic e le altre Bambu Lab: il file viene preparato, ma
  l'invio e il controllo non sono stati provati sulle macchine.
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

## Installazione

Scarica l'installatore per Windows dalla pagina
[Releases](../../releases) e avvialo. Al primo avvio una breve guida
controlla che sul PC ci sia tutto (OrcaSlicer per la stampa 3D).

Durante la beta FabCompass è disponibile solo per **Windows**. Le versioni
per **macOS** e **Linux** arriveranno appena si esce dalla beta.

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

**Modelli di intelligenza artificiale (girano sul PC, si scaricano solo se li usi)**

| Modello | A cosa serve | Licenza |
|---|---|---|
| [U²-Net](https://github.com/xuebinqin/U-2-Net) (via [rembg](https://github.com/danielgatis/rembg)) | Ritaglia il soggetto dalle foto | Apache-2.0 (rembg MIT) |
| [Depth Anything V2 Small](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf) | Rilievo da foto (stima della profondità) | Apache-2.0 |
| [TripoSR](https://huggingface.co/stabilityai/TripoSR) (conversione di [Modelado](https://github.com/alegauss/modelado)) | Oggetto 3D da una foto | MIT |
| [FLUX.2 [klein] 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) + [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B) | Foto rimessa di fronte, immagine da una descrizione | Apache-2.0 |
| Rete di [Obico](https://github.com/TheSpaghettiDetective/obico-server) | Riconosce gli errori di stampa dalla fotocamera | AGPL-3.0 |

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
