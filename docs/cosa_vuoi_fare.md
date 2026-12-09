# «Cosa vuoi fare?» — ricerca per idea (2026-11-21)

L'utente scrive l'idea con parole sue («un portachiavi in legno con scritto
Marco») e FabCompass consiglia lo strumento giusto, con la miniatura e un link
diretto che apre la scheda con l'idea già scelta e il testo già scritto.

Si trova in cima alla **Guida** e da ogni pagina con il pulsante **«Cosa vuoi
fare?»** nella barra laterale o con **Ctrl+K**.

## Come funziona

È tutto nel browser: niente AI, niente internet, il testo non esce dal PC.

- **Catalogo** `frontend/src/features/guida/tools.ts`: le 28 schede progetto
  della Guida (`recipes.ts`) più 23 strumenti delle schede (QR, generatori
  retrò, texture, colori misti, disegno laser/CNC, PCB, spianatura, Cerca,
  Importa). Ogni voce ha:
  - parole chiave in italiano e in inglese, senza accenti; `~parola` vuol
    dire peso basso;
  - la famiglia (`portachiavi`, `insegna`, `scatola`…), per proporre la
    stessa idea con un'altra macchina;
  - la lezione dell'Accademia da fare prima;
  - `text: true` se il generatore accetta il testo dal link.
- **Motore** `frontend/src/features/guida/intent.ts` (`understand`). Per
  ogni parola della frase cerca la parola chiave più vicina:
  - uguale → 1;
  - prefisso che copre almeno il 70% della parola → 0,85;
  - radice comune di 6 lettere → 0,8;
  - errore di battitura (distanza di Levenshtein 1–2) → 0,7.

  Al punteggio si sommano:
  - la macchina nominata («laser», «fresa», «stampa»): +3, oppure −4 per
    gli strumenti delle altre macchine;
  - il materiale («legno» → laser/CNC, «alluminio» → CNC, «ardesia» →
    laser): +2 / −2;
  - una penalità se la macchina non è fra quelle configurate.

  Il testo da scrivere sul pezzo («con scritto Marco», «nome Anna», le
  virgolette) viene estratto e non pesa nella scelta.
- **Link diretti**:
  - `?text=` precompila il primo campo di testo dei generatori (Insegne e
    retrò, Idee laser, Idee CNC, Portachiavi), tramite
    `components/deepLink.ts` (`useDeepText`, `prefillValues`);
  - `/cerca?q=` avvia subito la ricerca nei portali;
  - `/accademia?lesson=<id>` apre la lezione, anche se non è ancora
    sbloccata.
- **Interfaccia** `IntentSearch.tsx`:
  - risultato consigliato grande, con miniatura, macchina, difficoltà,
    tempo, «Ti serve», il testo che verrà scritto, «Inizia», «Impara
    prima: …» e «La stessa idea anche con: Laser / CNC»;
  - altre idee in griglia;
  - se i risultati migliori sono su macchine diverse, la domanda «Con quale
    macchina?»;
  - se non trova niente, «Cerca modelli già pronti per …».
- **Miniature** in `frontend/public/recipes/`: `<id>.webp` per le schede e
  `tool-*.webp` per gli strumenti. Sono fatte da
  `engine/scripts/make_recipe_thumbs.py` con i generatori di FabCompass
  (render 3D, anteprime laser/CNC) o con disegni originali, senza foto di
  terzi.

## Controllo

`npm run check:intent` (da `frontend/`): 25 frasi di esempio, anche con
errori di battitura, con lo strumento atteso e il testo estratto.

## Possibili sviluppi

- AI facoltativa solo quando la ricerca locale non trova niente: rimandata a
  una prossima release. Fornitori valutati: Ollama locale e gratuito, Claude,
  ChatGPT. Il piano completo è in `docs/ai_prossima_release.md`.
- Tenere conto del Magazzino (materiali che l'utente ha davvero).
