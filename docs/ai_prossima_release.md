# AI e pupazzetti da foto: valutazioni per una prossima release (2026-11-21)

**Stato: rimandato.** Questa release resta **senza AI**: la ricerca
«Cosa vuoi fare?» funziona solo in locale (`docs/cosa_vuoi_fare.md`). Qui
sono salvate le valutazioni fatte con l'utente, da riprendere quando si
decide di farlo.

I dati su modelli, licenze, requisiti e prezzi sono quelli noti a metà
2026: **vanno ricontrollati** prima di iniziare.

---

## 1. AI facoltativa per «Cosa vuoi fare?»

### Quando entra in gioco
- **Mai da sola.** La ricerca locale resta quella principale e funziona
  offline.
- Il pulsante «Chiedi all'AI» compare solo quando la ricerca locale non
  capisce: nessun risultato o punteggio basso, per esempio «un drago
  articolato» o «qualcosa per tenere in ordine i cavi».
- **Spenta all'inizio.** La prima volta spiega cosa viene inviato e chiede
  il consenso; si attiva da Profili/Account.

### Cosa viene inviato
- Solo la frase e l'elenco compatto degli strumenti (id, nome, macchina,
  parole chiave). Niente email, file, IP o altri dati personali.
- La chiave API è dell'utente. L'engine la salva come i codici delle
  stampanti: mai restituita alle pagine, mai nei log, mai su git.

### Funzionamento previsto
1. Il frontend manda all'engine (`POST /api/intent/ai`) la frase, le
   macchine dell'utente e i candidati.
   - I candidati sono i 10–15 strumenti più vicini secondo la ricerca
     locale: aiuta i modelli piccoli.
   - L'elenco resta solo in `frontend/src/features/guida/tools.ts`: niente
     copie.
2. L'engine chiama il fornitore scelto, con risposta a **schema fisso**:
   - fino a 3 id di strumento, presi **solo dall'elenco degli id validi**,
     quindi non può inventarne;
   - il testo da scrivere sul pezzo, se c'è;
   - la macchina consigliata;
   - una spiegazione breve in italiano.
3. Il risultato appare con la stessa scheda della ricerca locale:
   miniatura, «Inizia», «La stessa idea anche con», testo precompilato.
   Si aggiungono l'etichetta «suggerito dall'AI» e la spiegazione.
4. Errore, nessuna rete, rifiuto o risposta fuori schema: si torna a
   «Cerca modelli già pronti», come oggi.

### Fornitori (un adattatore ciascuno, stessa domanda e stesso schema)

| Fornitore | Costo | Privacy | Cosa serve | Qualità attesa |
|---|---|---|---|---|
| Ollama (modelli locali) | gratis | massima: niente esce dal PC | Ollama installato e un modello (2–5 GB) | buona con modelli da 7–8 miliardi di parametri, discreta con i piccoli |
| Claude (Anthropic) | qualche centesimo ogni 100 domande | inviata ad Anthropic | chiave API | la migliore |
| ChatGPT (OpenAI) | simile a Claude | inviata a OpenAI | chiave API | molto buona |

- **Ordine predefinito:** Ollama se è acceso sul PC; altrimenti Claude o
  ChatGPT se c'è una chiave; altrimenti niente AI.
- **Ollama, guidato:**
  - FabCompass rileva Ollama su `localhost:11434`;
  - se manca, mostra i passi per installarlo;
  - il modello si scarica con «Scarica il modello consigliato», con barra
    di avanzamento;
  - consigliare un modello piccolo (circa 2 GB, va anche senza scheda
    video, qualche secondo a risposta) e uno più bravo (circa 5 GB) per i
    PC con scheda video NVIDIA.
- **Claude:**
  - SDK ufficiale `anthropic`, structured outputs, elenco strumenti in un
    blocco con prompt caching;
  - gestire lo `stop_reason` di rifiuto;
  - modello di base Claude Opus 5.5 a effort basso (stima circa 0,5–1
    centesimo a domanda); Claude Haiku 5.5 circa 0,05 centesimi. La scelta
    del modello è dell'utente.
  - Stime da verificare con poche chiamate vere, solo con l'ok
    dell'utente a spendere.
- **API cloud "gratis":** i limiti cambiano spesso e i testi possono
  essere usati per l'addestramento. Non come scelta predefinita; da
  valutare solo dopo aver letto le condizioni del momento.

### Prove previste
- Test automatici con risposte simulate: schema, rifiuti, chiave mai
  esposta, risposta fuori schema scartata.
- Le 25 frasi di `npm run check:intent` restano invariate: la ricerca
  locale non cambia.
- Una trentina di frasi difficili da provare su ogni fornitore per
  confrontare la qualità.

### Decisioni ancora aperte
1. Il modello Claude: Opus 5.5 o Haiku 5.5.
2. Solo quando la ricerca locale non capisce (proposta) oppure anche come
   «secondo parere» su ogni ricerca.
3. L'ordine di sviluppo: proposta Ollama + Claude, poi ChatGPT.
4. La scheda video del PC dell'utente, per scegliere il modello locale
   consigliato.

---

## 2. Pupazzetti da foto (immagine → 3D)

I modelli dell'AI facoltativa (Claude, ChatGPT, modelli testuali di
Ollama) **non generano oggetti 3D**. Servono modelli «da immagine a 3D»,
da integrare allo stesso modo: in locale e gratis, oppure in cloud con la
chiave dell'utente.

### Modelli valutati

| Modello | Dove | Requisiti | Qualità | Licenza |
|---|---|---|---|---|
| TripoSR | locale, gratis | anche senza scheda video (lento); con NVIDIA pochi secondi | discreta, forme semplici | MIT |
| Stable Fast 3D (Stability) | locale, gratis | NVIDIA con circa 6–8 GB | buona, con colori | community license: gratis sotto 1 milione di fatturato |
| TRELLIS (Microsoft) | locale, gratis | NVIDIA con circa 16 GB o più | molto buona | MIT |
| Hunyuan3D (Tencent) | locale | NVIDIA potente | ottima | **la licenza esclude l'Unione Europea: non usabile in Italia** |
| Servizi cloud (es. Meshy, Tripo) | online, crediti a pagamento | chiave API | ottima | condizioni del servizio |
| InstantMesh (TencentARC), provato il 2026-12-01 | locale | sul processore i7-1165G7: **45 minuti a oggetto** (6 viste Zero123++ 30 s a passo × 75 passi, poi 1 minuto di ricostruzione) | retro più credibile di TripoSR, superficie a gradini e pareti spurie ai bordi del cubo da togliere a mano; nel complesso simile | codice Apache-2.0, ma **pesi Zero123++ CC-BY-NC 4.0** (non commerciale): scartato |
| Magic3D (NVIDIA) | — | ottimizzazione di ~40 minuti a oggetto su GPU da data center, codice ufficiale mai pubblicato | — | non valutabile: scartato |

Rilievi (profondità da una foto), provato il 2026-12-01: **MiDaS v2.1 small**
(MIT, 66 MB, 0,1 s) contro **Depth Anything V2 Small** (Apache-2.0, 27 MB,
~3 s) sulle stesse foto e con lo stesso calcolo dell'app: con MiDaS panda e
Barbapapà quasi piatti con righe e doppi contorni, muso del cane perso.
Resta Depth Anything V2 Small.

### Flusso previsto: scheda «Pupazzetto da foto» in Stampa 3D
1. **Foto.**
   - Consigli per la foto: soggetto intero, ben illuminato, di fronte,
     sfondo semplice.
   - Lo sfondo si toglie con lo strumento già usato dalle foto.
2. **Generazione 3D**, con il modello locale o il servizio cloud scelto.
3. **Sistemazione per la stampa**, con trimesh come nei generatori:
   - chiudere i buchi;
   - portare il pezzo all'altezza scelta (es. 8 cm);
   - spianare la base o aggiungere un piedistallo con il nome;
   - controllare le parti troppo sottili.
4. **Colori:** i colori generati si riducono ai filamenti della stampante
   (es. 4 della U1) con il multicolore esistente (`color_export`).
5. **Anteprima 3D e «Stampa»**, con supporti automatici.

Un modello testuale o "visivo" (punto 1) può fare da contorno, per esempio
dire se la foto è adatta.

### Limiti da spiegare all'utente
- Il retro del soggetto viene "inventato": le figure semplici e frontali
  vengono bene, i dettagli fini (dita, capelli) meno.
- I modelli locali buoni vogliono una scheda video NVIDIA. Senza, restano
  TripoSR (lento, più grezzo) o il cloud.
- Personaggi protetti (cartoni, film): per uso personale va bene, la
  vendita no. Mostrare un avviso.

### Primo passo quando si riprende
Una prova vera sul PC dell'utente, prima di toccare l'app:
1. installare il modello locale adatto alla sua scheda video in una
   cartella separata (fuori dal repository);
2. generare 2–3 pupazzetti da foto sue;
3. passarli nello slicer e valutare la qualità.

Solo dopo si costruisce la scheda guidata.
