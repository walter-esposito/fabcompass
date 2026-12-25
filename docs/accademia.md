# Accademia (percorsi per imparare)

Aggiornato: 2026-12-25. Pagina `/accademia` (voce di menu "Accademia").

Obiettivo: chi conosce un processo ma non gli altri impara le basi di CNC,
laser e stampa 3D con piccoli progetti di prova, diventando autonomo.

## Struttura
- 3 percorsi: CNC (8 lezioni), Laser (6), Stampa 3D (6) - 20 totali —
  `frontend/src/features/academy/lessons.ts`.
- Lezioni di calibrazione (ultima coppia di ogni percorso): CNC 7-8 (profilo di taglio per materiale + correzione del profilo col test di corrivo), Laser 5-6 (centratura/origine + matrice potenza/velocita' per materiale), FDM 5-6 (torre temperatura/flusso + test ritiro/velocita', profilo finale filamento); 6 samples dedicati in `academy.py` (cnc_taglio_materiale, cnc_test_corrivo, laser_centraggio, laser_matrice, fdm_torre_temperatura, fdm_test_ritiro).
- Ogni lezione: obiettivo, concetti, passi, **file di prova** che si apre
  nella pagina guidata del processo (stato di navigazione `incoming`), quiz
  con spiegazione, sfida pratica facoltativa.
- Punti: 10 per risposta giusta al primo tentativo, 20 per lezione
  completata (tutte le risposte giuste), 30 di bonus per il pezzo
  realizzato davvero. Livelli: Principiante, Apprendista (100), Artigiano
  (250), Esperto (450), Maestro (700). Medaglie per percorso. Lezioni
  sbloccate in sequenza. Progressi in `localStorage`
  (`orcaforge.accademia.v1`).

## Slide animate (2026-12-25)
Ogni lezione si apre con 2-6 slide animate al posto dell'elenco «Cosa
imparerai» (202 slide, 87 scene); il testo completo resta sotto «Leggi tutti i
dettagli». Codice in `frontend/src/features/academy/slides/`:
- `decks.ts`: le slide di ogni lezione (scena, opzioni, titolo corto e una riga
  facoltativa). Lezione nuova = aggiungere qui le sue slide.
- `scenes*.tsx`: disegni SVG, funzioni del tempo p da 0 a 1; a p = 1 deve
  restare il disegno che spiega il concetto. `kit.tsx`: attrezzi comuni.
- `SlideDeck.tsx`: avvio automatico, pausa con un tocco, dito o frecce per
  scorrere; ferme fuori dallo schermo e con le animazioni ridotte del sistema.
- `npm run check:slides`: ogni lezione ha slide, ogni scena si disegna a ogni
  istante, testi corti e tradotti. `--html file` salva i fotogrammi.

## File di prova
Generati dall'engine (`engine/app/services/academy.py`, endpoint
`GET /api/academy/samples/{id}`): SVG in millimetri per CNC/laser (linee
rosse = taglio, blu = incisione) e STL ASCII per la stampa 3D. Nessuna
licenza di terzi. `engine/tests/test_academy.py` li fa passare dalle
pipeline reali con le scelte chieste dalle lezioni (senza avvisi) e
slicizza gli STL con OrcaSlicer quando `ORCASLICER_PATH` e' impostata.

## Colori delle linee (CNC e laser)
Convenzione dei software laser (es. LightBurn), valida per tutti i disegni:
rosso = solo ritaglio/taglio (e fori), blu = solo incisione, altri colori =
tutte le operazioni. SVG: attributo `stroke` o `style`; DXF: colore ACI
(1 rosso, 5 blu, anche BYLAYER) o nome del layer (TAGLIO/CUT,
INCISIONE/ENGRAVE).
