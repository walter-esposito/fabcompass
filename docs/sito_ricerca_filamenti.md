# Ricerca filamenti sul sito waltermakerlabs.it (analisi, 2026-11-22)

Regola: i link di affiliazione stanno **solo sul sito**, mai dentro FabCompass.
L'app ha soltanto la pagina "Il progetto" (`/il-progetto`) con i link al canale
YouTube e alla pagina `/sconti/` del sito.

## Stato del sito (letto il 2026-11-22)
- Costruito con Astro (asset in `/_astro/`), menu: Stampa 3D, CNC, AI, Il canale,
  Recensioni, Problemi, YouTube, English. Footer: Chi sono, Sconti e codici, Privacy.
- `/sconti/` è organizzata **per marca** (Anycubic, Snapmaker, Makera, Flashforge,
  Creality, R3D per i filamenti), ognuna con codici e sottopagina "Come funziona".
- Da correggere: `/chi-sono/` parla di app "con licenza GPL 3.0", ma FabCompass è
  **AGPL-3.0**.

## Pagina proposta: `/sconti/filamenti/`
- Filtri: materiale, diametro, colore, marca, prezzo; ordinamento per **€/kg**
  (il vero valore aggiunto: i negozi mostrano il prezzo a bobina).
- Ogni scheda: foto del produttore (dal feed affiliato, non copiata), €/kg,
  "provato da me" con link alla recensione o al video se esiste, pulsante "Vai all'offerta".
- Dati in un file (JSON/YAML nel repo del sito, content collection di Astro):
  pagina statica, nessun server, filtri in JavaScript nel browser.

## Fonti dei prodotti
| Fonte | Come | Nota |
|---|---|---|
| R3D (già affiliato) | link `/s/waltermakerlabs` | partenza immediata |
| Amazon Associates | link manuali, poi Creators/PA-API | l'API si sblocca dopo 3 vendite in 180 giorni; vietato copiare in automatico le pagine Amazon; prezzi mostrati solo se aggiornati da meno di 24h |
| Programmi delle marche (Anycubic, Snapmaker, Bambu Lab, Elegoo, Sunlu, Creality…) | link e codici dedicati | molti passano per reti come Awin o CJ |
| AliExpress Portals | API ufficiale | filamenti economici |

Partenza consigliata: 30-50 filamenti curati a mano (prima quelli già provati),
prezzi indicativi con data ("prezzo al 22/11"), poi aggiornamento automatico solo
dalle API ufficiali.

## Obblighi (Italia/UE)
- Dichiarazione dei link affiliati vicino ai pulsanti; per Amazon la frase
  "In qualità di Affiliato Amazon io ricevo un guadagno dagli acquisti idonei".
- Banner per i cookie e informativa sulla privacy aggiornati (i link affiliati tracciano).
- I guadagni da affiliazione vanno dichiarati (prestazione occasionale o partita IVA):
  chiedere al commercialista.
