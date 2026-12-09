# Roadmap

## Fase 0 — Scaffold (fatto)
- Struttura repo, architettura documentata.
- Motore **CNC** (Python/FastAPI): modelli, pipeline DXF/SVG → toolpath →
  post-processor Grbl → G-code, profilo macchina Makera Z1 Pro (placeholder),
  I/O macchina (dry-run), endpoint API.

## Fase 1 — CNC MVP (completata 2026-10-29)
- Import DXF/SVG affidabile (contorni, archi, fori).
- Operazioni: `profile`, `pocket`, `drill`, `engrave_2d`.
- Post-processor Makera Z1 Pro **allineato** al post-processor ufficiale (quando
  abbiamo le specifiche esatte).
- Preview toolpath (polilinee) + stima tempo.
- Invio reale Grbl (USB serial) con dry-run di default e stop.
- Test automatizzati (pipeline + post-processor).

## Fase 2 — Laser (completata)
- Import 2D (vettoriale/raster) → `cut` + `engrave` → G-code Grbl/LightBurn.
- Profili laser per **Mecpow** e **modulo laser Makera** (potenza/velocità per
  materiale).
- Blocco materiali pericolosi (PVC/ABS) + avvisi.
- Invio Grbl (dry-run + reale).

## Fase 3 — FDM (completata)
- Integrazione **OrcaSlicer headless** (CLI) come motore FDM (AGPL, separato).
- Profili macchina + materiale FDM; invio (USB/rete: Klipper/OctoPrint/Bambu).

## Fase 4 — Frontend unificato (completata)
- React + TypeScript + Vite.
- Tauri (desktop) + Capacitor (iOS/Android).
- UI: import → scelta processo/macchina/profilo → "Genera job" (1 clic) →
  preview 3D/2D (three.js) → invio → stato live (WebSocket).

## Fase 5 — Maturità
- Libreria profili (macchina/utensile/materiale) estesa.
- Multi-macchina, calibrazione, batch, template.
- (Opzionale) cloud/remote, aggiornamenti, i18n.

## Nuove funzioni CNC / laser / stampa 3D (analisi 2026-11-21)
Elenco completo, licenze e fonti in `docs/analisi_nuove_funzioni.md`.
Vincolo: FabCompass resta AGPL-3.0 e gratuito, quindi solo componenti con
licenza compatibile.
Priorità consigliate:
1. calibrazioni FDM guidate;
2. da foto o disegno a linee da tagliare (laser);
3. dividere i modelli troppo grandi;
4. mappa del piano per i PCB;
5. simulazione del pezzo finito CNC.

## Prossima release — AI facoltativa e pupazzetti da foto (rimandato, valutazioni del 2026-11-21)
Dettagli e decisioni aperte in `docs/ai_prossima_release.md`. La release
attuale resta senza AI.
- «Cosa vuoi fare?» con AI facoltativa, solo quando la ricerca locale non
  capisce. Fornitori intercambiabili:
  - Ollama (locale, gratis, privato);
  - Claude e ChatGPT (chiave API dell'utente).
  Consenso esplicito, risposta a schema fisso con i soli strumenti
  esistenti.
- «Pupazzetto da foto»: modello da immagine a 3D, locale o cloud.
  - Locali: TripoSR, Stable Fast 3D, TRELLIS. Hunyuan3D è escluso:
    licenza non valida nell'UE.
  - Il pezzo viene sistemato per la stampa (base, scala, buchi, colori ai
    filamenti).
  - Prima di sviluppare: una prova vera sul PC dell'utente.

## Oggetto 3D e idee «Dalle foto»: opzioni a passi, poi ritocchi a mano (2026-11-25)
Le idee «Dalle foto» (oggetto 3D, rilievo, sagoma, lampada) usano la pagina
generica delle idee (`RetroGenerator`): tutto in un solo passo «Cosa scrivere
e aspetto». Problemi trovati:
- titolo del passo pensato per le scritte, non per le foto;
- colori chiesti due volte: «Quanti colori» (2-4) e poi «N colori / Un
  colore»;
- con «Presi dalla foto» i selettori dei colori restano modificabili, ma
  all'anteprima dopo vengono sovrascritti: la modifica sparisce;
- «Griglia (dettaglio) 96/128/256/512» è gergo; la stessa pagina mescola
  download del modello, foto, aiuto con l'IA, misure e colori.

Si procede a passi, uno alla volta, con una prova vera dopo ognuno:
- [x] Passo A (fatto 2026-11-25), riordino dei colori: una sola scelta «1, 2, 3, 4 colori»;
  con «Presi dalla foto» i colori proposti si vedono come campioni e
  «Cambiali» passa a «Scelti da me» tenendoli. Titolo del passo adatto
  all'idea.
- [x] Passo B (fatto 2026-11-25, su tutte e quattro le idee), pagina guidata per le idee da foto:
  1. scegli l'idea;
  2. la foto (modello da scaricare, foto o immagine creata con l'IA, «come
     la vede il modello»);
  3. forma e misure (altezza, base, dettaglio a parole: veloce, normale,
     fine, massimo);
  4. colori;
  5. stampa.

  Prima su «Oggetto 3D da foto», poi su rilievo, sagoma e lampada.
  Aggiornamento 2026-11-25 (richiesta dell'utente): passi in una barra in
  alto, uno alla volta, con «Indietro» e «Avanti». Il modello 3D non parte
  finché non si preme «Crea il modello 3D» alla fine dei colori: prima
  partiva a 2 colori e si rifaceva a ogni scelta, e sembrava lentissimo.
  Dopo la creazione ogni modifica aggiorna l'anteprima da sola.
- [ ] Passo C, **ritocchi a mano — DA INTEGRARE, non ancora iniziato**: un
  passo «Ritocchi» fra colori e stampa, con correzioni disegnate sulla foto
  in 2D, salvate come strati sopra il risultato dell'IA (annullabili, restano
  se cambi altezza, colori o dettaglio):
  1. pennello dei colori (occhi, righe, macchioline);
  2. gomma e riempimento della forma attraverso il pezzo (pellicole fra le
     gambe, buchi, parti sottili);
  3. profilo di lato o dall'alto ridisegnato per correggere la profondità
     (pancia gonfia, testa piatta).

  La scultura vera sul 3D resta fuori: difficile per chi non è esperto.
- [x] **Ritocca il modello 3D** (2026-11-26, richiesta dell'utente: «modificare
  il 3D come Bambu Scan o i programmi che aggiustano le scansioni»), per
  l'oggetto 3D da foto, nel passo finale dopo «Crea il modello 3D»
  (`TouchUp.tsx`, `photo_object.touch_up`): ritocchi a mano con un clic sul
  modello (togli / aggiungi / liscia, pennello 6-24 mm, annulla), correzioni
  veloci (simmetria, più grosso o sottile, superficie più liscia, pezzi
  staccati) e raddrizza (inclina, gira). Tutto sul campo della forma: pezzo
  sempre chiuso, colori che seguono. Provato su panda e Barbapapa' con
  TripoSR vero (7-15 s per ritocco). Restano da fare i punti 1 e 3 del
  passo C (pennello dei colori, profilo ridisegnato) e, se serve, i ritocchi
  sulle STL importate.

## Blocchi / dipendenze esterne
- **Makera Z1 Pro**: specifiche + post-processor ufficiale (da Makera Wiki).
- **Mecpow**: modello esatto + parametri Grbl.
- **Toolchain**: Rust (Cargo) per i wrapper nativi (Node portatile e MinGit attivi).
- **OrcaSlicer**: build/binary per il motore FDM (fase 3).

## Aperto
- Import `.kicad_pcb` (endpoint `POST /api/cnc/pcb/kicad`): COMPLETATO
  2026-11-08 (vedi `docs/pcb.md`).

## Foto -> stampa 3D (analisi 2026-11-15, dettagli in `docs/photo_print.md`)
- [x] Fase 1: litofania (piatta in piedi/sdraiata, curva, lampada) da PNG/JPEG
  + bobina chiara proposta da Spoolman.
- [x] Fase 2: foto a strati in scala di grigi (2-4 filamenti, cambi per
  altezza nel 3MF, automatico o con pausa) + bobine da Spoolman.
- [x] Fase 2b: litofania a colori CMY + bianco (4 filamenti, zona colore a voxel).
- [x] Biglietto/Portachiavi: scelta del font (classico 5x7 + 5 font OFL) e logo/icona PNG o JPEG.
- [x] Fase 3: foto a colori «a mosaico» con i colori delle bobine (2026-11-21).
- [x] Fase 4: foto a colori a strati CMY + bianco a luce normale, calibrazione TD (2026-11-21).
- [ ] Fase 5 (in arrivo, da valutare): esportazione per Snapmaker Orca
  FullSpectrum (Snapmaker U1); oggi non integrabile nella CLI OrcaSlicer 2.4.2.
