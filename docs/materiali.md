# Guida materiali

Aggiornato: 2026-11-01. Pagina `/materiali` (voce di menu "Materiali").

Per chi non conosce i materiali: cosa ci si realizza, caratteristiche e come
lavorarli con CNC, laser e stampa 3D, con le cose da evitare.

## Contenuti (`frontend/src/features/materials/materials.ts`)
- Legni: balsa, MDF, compensato, legno massello.
- Plastiche: plexiglass/acrilico, HDPE, POM, policarbonato, PVC/vinile.
- Metalli: alluminio, ottone e rame, acciaio/inox.
- Elettronica: basette ramate FR4 per PCB.
- Altri: cartone e carta, pelle naturale, ardesia/pietra/vetro.
- Filamenti: PLA, PETG, TPU, ABS, ASA, nylon e caricati (CF/GF).

Ogni scheda: difficolta', cosa realizzare, caratteristiche, idoneita' per
processo (adatto / con limiti / da evitare) con istruzioni, sicurezza,
finitura. Filtri per processo, per esigenza (esterno, flessibile,
trasparente, calore, ...) e ricerca. Quiz finale con medaglia
(`localStorage` `orcaforge.materiali.quiz.v1`).

Indicazioni prudenti e qualitative; i valori numerici (es. temperature dei
filamenti) sono intervalli tipici da confrontare con il produttore. Il
laser e' considerato **a diodo** (macchine dei profili): niente metalli nudi,
plexiglass trasparente/blu, vetro.

## Collegamento alle pagine guidate
"Usalo nella CNC guidata / nel laser guidato" apre la pagina con il
materiale gia' selezionato (stato di navigazione `materialId`).
Materiali dell'engine (`engine/profiles/materials/default.json`):
balsa, MDF, compensato, plexiglass, cartone (solo laser), alluminio (solo
CNC, `max_stepdown` 0,2 mm, dati tabella Makera), FR4 (solo CNC,
`max_stepdown` 0,5 mm), PVC (vietato al laser).

Campi nuovi del materiale: `processes` (processi ammessi: l'engine rifiuta
con 422 un materiale non adatto, es. FR4 al laser) e `max_stepdown` (la CNC
guidata lo usa nei valori consigliati; l'engine avvisa se le passate lo
superano). `test_materials_guide.py` verifica che ogni collegamento della
guida punti a un materiale esistente e compatibile.
