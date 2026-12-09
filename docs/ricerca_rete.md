# Ricerca delle stampanti in rete (2026-11-21)

«Cerca stampanti in rete» trova le macchine accese nella rete di casa e le
collega senza dover scrivere l'indirizzo IP. Si trova in cima a
**Connessioni** (pagina Profili e Guida) e nell'esito di «Aggiungi la tua
macchina».

## Cosa cerca (in circa 5 secondi, tutto insieme)

| Macchine | Come la trova | Cosa ricava |
|---|---|---|
| Bambu Lab | annunci SSDP (UDP 2021) e porta 8883 con certificato verificato dalla CA Bambu | IP, numero di serie, modello, modalità cloud/LAN |
| Klipper (Moonraker: Snapmaker U1, Kobra con Rinkhals, Voron, Creality rootate…) | porta 7125, oppure 80 con Mainsail/Fluidd | IP, modello e seriale (`/machine/system_info`), stato |
| Prusa con PrusaLink | porta 80, realm «Printer API» | IP |
| OctoPrint | porta 80, pagina OctoPrint | IP |
| Makera | annunci UDP 3333 | IP, porta, nome |

Esplora solo la rete /24 da cui il PC esce verso internet (la rete di casa).
«Cerca anche nelle altre reti del PC» include le altre reti private, come le
schede virtuali o una seconda scheda di rete. Usa solo pagine pubbliche e
nessuna credenziale, e niente esce dalla rete locale.

## Abbinamento

- **Già collegata:** una macchina di FabCompass usa già quell'IP.
- **Proposta:** la macchina compatibile col modello più simile. Per esempio
  una A1 non viene scambiata per una A1 mini.
- **Modello non presente:** «Aggiungila dal catalogo» apre il catalogo già
  filtrato (`/profiles?catalogo=Bambu Lab P1S#aggiungi`).

## Collegamento

- **Klipper e Makera:** «Collega» salva subito IP e porta.
- **Bambu, PrusaLink, OctoPrint:** si apre il modulo della connessione con
  IP e numero di serie già compilati. Manca solo il codice di accesso o la
  password, che la rete non può dare.

API: `GET /api/network/discover?wide=false` → `{devices, networks, took_ms}`.
