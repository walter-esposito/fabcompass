# Nuove funzioni per CNC, laser e stampa 3D: analisi (2026-11-21)

Ricerca sul web delle funzioni che i programmi più usati (aperti e
commerciali) offrono e che FabCompass non ha ancora. Per ognuna sono
indicati il progetto di riferimento, la sua licenza e la compatibilità con
la licenza di FabCompass.

## Stato dei lavori («fai tutto», dal 2026-11-21)

| # | Funzione | Stato |
|---|---|---|
| F1 | Calibrazioni guidate | **fatto** (scheda «Calibra» in Stampa 3D) |
| L1 | Da foto o disegno a linee | **fatto** (Laser e CNC, passo «Carica il disegno») |
| F2 | Dividere i modelli grandi | **fatto** (avviso nel passo 2 di Stampa 3D quando il modello non ci sta) |
| C1 | Mappa del piano (autolevel) | **fatto** (scheda PCB, pannello «Mappa del piano»; da provare con la sonda vera) |
| C2 | Simulazione del pezzo finito | **fatto** (pannello «Il pezzo finito» in Dal tuo disegno, Idee e PCB) |
| F6 | Costo della stampa | **fatto** (riga «Filamento» nel risultato di ogni stampa) |
| L2 | Incastro vero sul foglio | **fatto** (pezzi diversi di un disegno, laser e CNC; le copie erano già incastrate) |
| L3 | Rotativa | **fatto** (pannello «Rullo rotativo» nei risultati laser; da provare con un rotativo vero) |
| F4 | Timelapse | **fatto** (pulsante «Timelapse» nella riga della stampante in Connessioni) |
| C4 | V-carve a profondità variabile | **già presente** (la fresa a V segue la linea mediana; gli intarsi a V restano un possibile sviluppo) |
| F3 | Controllo errori con fotocamera | **fatto** (pulsante «Controllo errori» in Connessioni; modello Obico scaricato su richiesta; licenza dei pesi da verificare) |
| C3 | Rilievo 3D | **fatto** (idea CNC «Rilievo da foto») |
| F5 | Coda di stampa | **fatto** («Aggiungi alla coda» nel risultato, coda nella riga della stampante; la prossima parte solo su conferma) |
| L5 | Invio diretto al laser Grbl | **fatto** (anche CNC 3018: avanzamento, pausa, STOP, velocità e potenza al volo; da provare sulle macchine vere) |
| C6 | PCB da Gerber | **fatto** (scheda PCB, «Hai i file Gerber?»: isolamento attorno al rame, fori, contorno) |
| F7 | Oggetti parametrici | **fatto** (Idee da stampare: barattolo con tappo a vite, vite e dado, staffa a L; con manifold3d invece di build123d) |
| C5 | Sgrossatura adattiva | **fatto in versione semplificata** (tasca «Sgrossatura leggera»: passo 15% e passate profonde; non è l'algoritmo adattivo completo di FreeCAD) |
| L4 | Fotocamera sul laser | **fatto** (pannello «Fotocamera sopra il piano» nei risultati laser: webcam del browser, calibrazione 4 clic, trascina e sposta; niente stampa-e-taglia con segni) |
| C7 | Quarto asse | **fatto** (pannello «Quarto asse» nel risultato della CNC guidata; serve un controller a 4 assi, da provare su macchina vera) |

## Regole di licenza (FabCompass resta AGPL-3.0 e gratuito)

| Licenza del componente | Si può usare il codice? | Nota |
|---|---|---|
| MIT, BSD, Apache-2.0 | sì | citarlo in `THIRD-PARTY-NOTICES.md` |
| LGPL-2.1 / LGPL-3.0 | sì | anche come libreria |
| GPL-3.0 (o "GPL-2.0 o successiva") | sì | la sezione 13 di GPL-3 e AGPL-3 permette di combinarle |
| AGPL-3.0 | sì | stessa licenza |
| **GPL-2.0 "solo"** | **no** (solo le idee, codice scritto da noi) | non ha il passaggio a GPL-3 |
| "Gratis solo per uso non commerciale" o "sotto 1 milione di fatturato" | **no** | non è software libero: FabCompass deve restare libero per tutti |
| Software proprietario (LightBurn, Vectric, Bambu Studio…) | **no** | si possono prendere solo le idee, non codice, testi o grafica |

Come già fatto con OrcaSlicer, un programma esterno lanciato come processo
separato mantiene la propria licenza. Va comunque scritto nei crediti.

Ricordare anche la sezione 13 della AGPL: FabCompass si usa via browser,
quindi chi lo usa in rete deve poter scaricare il sorgente. Conviene un
link al codice nella pagina «Informazioni».

Le licenze sotto vengono da ricerche sul web del 2026-11-21: alcune sono
confermate solo da siti terzi (segnato «da verificare»). Prima di copiare
codice si legge il file LICENSE del repository.

---

## CNC

| # | Funzione | Per chi | Riferimento (licenza) | Compatibile | Sforzo |
|---|---|---|---|---|---|
| C1 | **Mappa del piano (autolevel) per PCB e incisioni**: la sonda tocca il pezzo su una griglia e FabCompass corregge la Z del G-code. Sulle basette bastano pochi centesimi di differenza per rovinare le piste. | chi fa PCB (scheda PCB già presente) | bCNC AutoLevel (GPL-2.0 secondo siti terzi) | **solo l'idea**, codice nostro (G38.2 di Grbl) | medio |
| C2 | **Simulazione del pezzo finito**: anteprima 3D del materiale dopo la fresatura, con avvisi su dove la fresa entra troppo o non arriva. | tutti, soprattutto i principianti | CAMotics (GPL-2.0 o successiva) | sì; meglio però una simulazione semplice nostra a "mappa di altezze" con numpy, senza dipendenze C++ | medio |
| C3 | **Rilievo 3D**: fresare in legno un modello STL o una foto come bassorilievo (insegne, litofanie in legno). | chi ha già fatto i primi pezzi | OpenCAMLib (LGPL-2.1, Python, percorsi "waterline" e "drop cutter") | sì | alto |
| C4 | **V-carve a profondità variabile** (larghezza della linea data dalla profondità) e intarsi a V. | scritte e insegne belle | F-Engrave (GPL-3.0) | sì | medio (prima verificare cosa fa già la fresa a V di FabCompass) |
| C5 | **Sgrossatura adattiva**: la fresa lavora con carico costante, più sicura sulle CNC leggere come 3018 e Z1. | chi svuota tasche grandi | FreeCAD CAM Adaptive (LGPL) | sì | alto |
| C6 | **PCB da file Gerber** (EasyEDA, Eagle, qualsiasi programma), oltre a KiCad. | chi disegna con altri programmi | pcb2gcode (GPL-3.0, da verificare), FlatCAM (MIT secondo siti terzi) | sì | medio |
| C7 | **Quarto asse / rotativo** per pezzi cilindrici. | avanzati | idea generica | codice nostro | alto, e serve l'hardware |

## Laser

| # | Funzione | Per chi | Riferimento (licenza) | Compatibile | Sforzo |
|---|---|---|---|---|---|
| L1 | **Da foto o disegno a linee da tagliare** (vettorizzazione): il contorno, oppure la «linea centrale» per scritte e schizzi. Esempio: fotografi un disegno a matita del bambino e lo tagli. | tutti | Potrace (GPL-2.0 o successiva); VTracer (licenza da verificare); "Center Line Trace" di LightBurn 2.2 (proprietario, solo l'idea) | Potrace sì | medio |
| L2 | **Incastro vero dei pezzi sul foglio** (nesting secondo la forma, non a griglia): meno legno sprecato. | chi taglia tanti pezzi | SVGnest / Deepnest (MIT, da verificare sul repository scelto); "True Nest" di LightBurn (proprietario, solo l'idea) | sì | medio-alto |
| L3 | **Rotativa**: incidere bicchieri, bottiglie, thermos (asse Y come rullo, calcolo dal diametro). | chi ha il rullo | LaserGRBL (GPL-3.0) e idea generica | sì | medio |
| L4 | **Fotocamera sopra il piano**: vedere il pezzo e posizionare il disegno sopra, "stampa e taglia" con i segni di riferimento. | chi ha una fotocamera | Rayforge (MIT: allineamento, correzione del fish-eye), OpenCV (Apache-2.0) | sì | alto, e serve la fotocamera |
| L5 | **Invio "in diretta" al laser Grbl con anteprima della posizione** (sender stile LaserGRBL): pausa, ripresa, velocità al volo. | chi usa il Mecpow via USB | LaserGRBL (GPL-3.0) | sì | medio (parte del controllo c'è già per la CNC) |

## Stampa 3D

| # | Funzione | Per chi | Riferimento (licenza) | Compatibile | Sforzo |
|---|---|---|---|---|---|
| F1 | **Calibrazioni guidate**: torre delle temperature, flusso, pressure advance, retrazione. FabCompass genera la stampa di prova, l'utente sceglie il campione migliore e il valore va nel profilo del filamento. La CLI di OrcaSlicer non genera le prove (si fanno dal menu dell'app), quindi le generiamo noi. | tutti dopo le prime stampe | OrcaSlicer calibrazioni (AGPL-3.0, idea e procedure); FullControl (GPL-3.0, **già una dipendenza**) | sì | medio |
| F2 | **Dividere un modello troppo grande** per il piatto (es. A1 mini) in parti con incastri o perni. | chi ha stampanti piccole | trimesh (MIT, già presente), manifold3d (Apache-2.0, da verificare il pacchetto Python). **MeshLib no**: è gratis solo per uso non commerciale | sì | medio |
| F3 | **Controllo errori con la fotocamera** ("spaghetti"): avvisa o mette in pausa se la stampa si stacca. Il modello gira sul PC, nessuna immagine esce di casa. | tutti quelli con la fotocamera (U1, Bambu) | Obico (AGPL-3.0, stessa licenza; modello eseguibile in locale); PrintGuard (licenza da verificare) | Obico sì | alto |
| F4 | **Timelapse** della stampa con le foto della fotocamera già lette da FabCompass. | per divertimento e condivisione | moonraker-timelapse (GPL-3.0, plugin lato stampante), ffmpeg | sì | basso-medio |
| F5 | **Coda di stampa** e più stampanti insieme (un mini "print farm"). | chi ha più stampanti | idea generica | codice nostro | medio |
| F6 | **Costo della stampa**: grammi dallo slicer per il prezzo della bobina presa dal Magazzino o da Spoolman (Spoolman è MIT e già integrato). Da verificare se c'è già in parte. | tutti | Spoolman (MIT) | sì | basso |
| F7 | **Oggetti parametrici "veri"** (raccordi, smussi, filetti) per scatole, ganci e staffe su misura. | chi vuole pezzi utili | build123d (Apache-2.0, basato su Open CASCADE); OpenSCAD (GPL-2.0 o successiva) come programma esterno | sì (dipendenza pesante) | alto |

---

## Priorità consigliate (valore per i principianti / sforzo)

1. **F1 Calibrazioni guidate.** Migliora ogni stampa; codice nostro più
   FullControl, che c'è già.
2. **L1 Da foto o disegno a linee da tagliare.** Molto richiesto, tutto
   locale.
3. **F2 Dividere i modelli grandi.** Utile subito con l'A1 mini.
4. **C1 Mappa del piano per i PCB.** Completa la scheda PCB esistente.
5. **C2 Simulazione del pezzo finito.** Fa vedere l'errore prima di
   rovinare il legno.
6. Poi: F6 costo stampa (piccolo), L2 incastro vero, L3 rotativa, F4
   timelapse, C4 V-carve, F3 controllo errori, C3 rilievo 3D.
7. Più avanti, perché serve hardware: L4 fotocamera laser, C7 quarto
   asse, C5 sgrossatura adattiva.

## Escluso o solo come idea

- **MeshLib:** gratis solo per uso non commerciale.
- **Stable Fast 3D** (per i pupazzetti, `docs/ai_prossima_release.md`):
  licenza "community", non libera.
- **Hunyuan3D:** licenza non valida nell'UE.
- **bCNC** (GPL-2.0 secondo siti terzi): solo le idee, codice scritto da
  noi.
- **LightBurn, Vectric, Bambu Studio e altri proprietari:** solo le idee.

## Fonti (ricerca del 2026-11-21)

- OpenCAMLib: https://github.com/aewallin/opencamlib, https://pypi.org/project/opencamlib/
- PyCAM (GPL-3.0): https://sourceforge.net/projects/pycam/
- FreeCAD CAM Adaptive: https://wiki.freecad.org/CAM_Adaptive
- CAMotics: https://github.com/KimK/CAMotics, https://www.linuxlinks.com/camotics-3-axis-cnc-gcode-simulator/
- F-Engrave: https://scorchworks.com/Fengrave/fengrave.html
- bCNC AutoLevel: https://github.com/vlachoudis/bCNC/wiki/AutoLevel, https://awesome.ecosyste.ms/projects/github.com%2Fvlachoudis%2FbCNC
- FlatCAM: https://flatcam.org, https://github.com/dwrobel/flatcam; pcb2gcode: https://github.com/eyal0/pcb2gcode
- LaserGRBL: https://github.com/ro31337/LaserGRBL
- Rayforge: https://github.com/yoyey/rayforge, https://pypi.org/project/rayforge/
- LightBurn 2.2 (idee): https://forum.lightburnsoftware.com/t/lightburn-2-2-true-nest-center-line-trace-camera-print-and-cut-and-more/193274
- Potrace: https://en.wikipedia.org/wiki/Potrace; VTracer: https://github.com/visioncortex/vtracer
- Deepnest / SVGnest: https://github.com/rdwh/deepnest, https://awesome.ecosyste.ms/projects/github.com%2Fdeepnest-next%2Fdeepnest
- Kiri:Moto (MIT): https://docs.grid.space/kiri-moto/faq
- Calibrazioni OrcaSlicer: https://www.orcaslicer.com/wiki/guides/calibration_guide, https://www.orcaslicer.com/wiki/calibration/pressure_advance_calib
- Obico: https://docs.fluidd.xyz/configuration/obico_for_remote_access, https://simplyprint.io/alternatives/obico
- PrintGuard: https://pypi.org/project/printguard/, https://github.com/Meightem/PrintGuard
- moonraker-timelapse: https://github.com/fbeauKmi/moonraker-timelapse
- Spoolman: https://github.com/Donkie/Spoolman
- build123d: https://github.com/gumyr/build123d
- manifold: https://github.com/elalish/manifold; MeshLib: https://pypi.org/project/meshlib/
- Compatibilità GPL/AGPL: https://www.gnu.org/l/license-list.html, https://wikipedia.com/wiki/License_compatibility
