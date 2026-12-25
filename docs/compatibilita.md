# Compatibilità macchine (stampa 3D, CNC, laser)

FabCompass prepara il file (slicing con OrcaSlicer, o con lo slicer del
produttore quando il profilo ufficiale esiste solo lì) per qualsiasi
stampante FDM. Quanto può fare **dopo** (inviare, avviare, seguire la
stampa) dipende da cosa permette la stampante.

Regola del progetto: solo interfacce **ufficiali o aperte**. Niente chiavi o
certificati estratti dai programmi dei produttori, niente aggiramento delle
protezioni.

| Stampanti | Collegamento | Livello | Cosa fa FabCompass |
|---|---|---|---|
| Snapmaker U1, Qidi, Voron, RatRig, Sovol SV08, Elegoo Neptune 4, Creality K1/K2 (con root) | Klipper / Moonraker | Controllo completo | Invio, avvio, pausa, stato, fotocamere. U1: scelta testine, fotocamera interna. **Verificato su U1.** |
| Bambu Lab A1, A1 mini, P1S, P1P, X1C, H2D | Bambu LAN (solo LAN + modalità sviluppatore) | Controllo completo | Invio, avvio con bobine AMS, pausa, stato, fotocamera. **Verificato su A1 mini.** |
| Prusa MK4/MK4S, Core One, XL, Mini, MK3.9 | PrusaLink (API ufficiale, digest `maker` + password) | Controllo completo | Invio sulla chiavetta della stampante, avvio, pausa, stato, fotocamera. Da verificare su macchina reale. |
| Qualsiasi stampante con OctoPrint | OctoPrint (API REST, chiave API) | Controllo completo | Invio, avvio, pausa, stato, webcam. Da verificare su macchina reale. |
| Anycubic Kobra 3 (+Max, V2), Kobra S1 (+Max), Kobra 2 Pro | Moonraker con il firmware open [Rinkhals](https://github.com/rinkhals-community/Rinkhals) | Completo con add-on | Come Klipper, dopo aver installato Rinkhals. Di serie: solo preparazione del file. |
| Anycubic Kobra X | LAN locale (HTTP 18910, MQTT con TLS 9883) con «Modalità LAN» accesa sul display | Completo | Invio, avvio, pausa, stop, bobine, luce e telecamera, senza plugin. Provata il 2026-12-25 su una Kobra X vera (firmware 1.2.0.2) con un pezzo piccolo a un colore: invio, avvio, pausa, ripresa e telecamera. Da provare: stop, più colori. Per lo slicing serve Anycubic Slicer Next sul PC. Con la Modalità LAN accesa l'app Anycubic non vede la stampante |
| Altre Anycubic di serie | nessuna interfaccia per altri programmi | Prepara il file | Slicing con Anycubic Slicer Next (profilo ufficiale), apertura del file nello slicer Anycubic per l'invio in LAN, oppure salvataggio per chiavetta USB. |
| Altre stampanti FDM | — | Prepara il file | G-code da scaricare su chiavetta/scheda SD. |

## CNC

| Macchine | Collegamento | Livello | Cosa fa FabCompass |
|---|---|---|---|
| CNC Grbl (Genmitsu 3018 e simili) | G-code Grbl, USB seriale | G-code + invio USB base | Percorsi utensile e G-code Grbl; invio USB di base con prova a vuoto, oppure Candle / UGS / chiavetta. Invio non ancora provato su macchina reale. |
| Makera Z1 Pro / Carvera | G-code Smoothieware (post Makera) | G-code + invio USB base | G-code formato Makera; invio con Makera Controller (Wi-Fi) o chiavetta. |
| FluidNC, grblHAL | G-code Grbl | Prepara il file | G-code compatibile; collegamento di rete diretto da aggiungere. |

## Laser

| Macchine | Collegamento | Livello | Cosa fa FabCompass |
|---|---|---|---|
| Laser a diodo Grbl (Mecpow X5 Pro, Ortur, Sculpfun, Atomstack, Creality Falcon, Longer, Snapmaker Ray, Two Trees, Neje) | G-code Grbl laser, USB seriale | G-code + invio USB con avanzamento, pausa e stop | Scheda «Collega il laser» (dalla 0.7): scelta della porta USB, lettura di $$ e controlli di $32 (modalità laser), $30 (potenza massima), $130/$131 (area), $110/$111 (velocità), con le correzioni. Oppure LaserGRBL / LightBurn / scheda TF. Mai provato su una macchina reale: solo una scheda Grbl simulata. |
| Makera Z1 Pro modulo laser | G-code laser Makera | G-code + invio USB base | G-code formato modulo laser Makera; invio con Makera Controller o chiavetta. |
| xTool D1 / D1 Pro | G-code xTool, Wi-Fi (HTTP porta 8080) | G-code + invio Wi-Fi | Riquadro con la croce rossa, invio, avanzamento, pausa e stop. Protocollo preso da progetti open source; mai provato su una xTool vera. |
| xTool S1, F1, F1 Ultra, P2 | protocollo proprietario | Prepara il file | File da aprire in xTool Creative Space o LightBurn. |
| Galvo fibra/MOPA con scheda JCZ EZCAD2 (ComMarker B4 e simili) | USB diretto, comandi JCZ (da MeerK40t) | Invio diretto | Luce rossa, contorno, verifica lente, colori sul metallo, foto incisa (dal 2026-12-16). Provato solo col simulatore della scheda; EZCAD3 non supportata. |
| Galvo UV con scheda BSL (Monport UV Pro / GM 6W) | Nessuno (scheda BSL, driver Cypress) | Solo file | Foto nel cristallo come file di puntini (.ply); il lavoro parte da BSLAppSimple o LightBurn. |
| CO2 con scheda Ruida, K40 | protocolli proprietari | Prepara il file | File da aprire in LightBurn / RDWorks o MeerK40t / K40 Whisperer. |
| Glowforge e altri laser chiusi | nessuna interfaccia aperta | Prepara il file | Esporta SVG/DXF da aprire nel programma del produttore. |

## Aggiungere la propria macchina (2026-11-21)

**Profili → Aggiungi la tua macchina.**

- **Stampanti 3D**: catalogo dei profili ufficiali inclusi in OrcaSlicer
  (`resources/profiles/<Vendor>/machine`): 788 varianti (modello + ugello)
  di 56 marche. Si cerca per marca/modello, si sceglie l'ugello e FabCompass
  scrive `~/.orcaforge/machines/orca_<vendor>_<preset>.json` con
  `slicer.system` (processo e filamento predefiniti del produttore, se
  compatibili). 785 varianti su 788 hanno qualità e filamento compatibili
  (le 3 RatRig V-Core 4 con ugello 0,8 no: 422 con il motivo). Slicing reale
  verificato su 18 modelli (Creality Ender-3 V3 SE / K1C, Prusa MK4S / CORE
  One / MINI, Bambu P1S, Elegoo Neptune 4 Pro, Voron 2.4, Qidi X-Plus 4,
  BIQU B1, Anker M5, Flashforge AD5M, Sovol SV06, Artillery SW X2,
  UltiMaker 2, Snapmaker J1, generica Klipper). Non provate su macchina.
- **Laser / CNC Grbl**: nome, area, potenza ottica (o giri del mandrino);
  usano i post-processor `grbl_laser` / `grbl_generic`.

Compatibilità dei preset come in OrcaSlicer: `compatible_printers` vuoto =
vale per tutte (filamenti `@System` della libreria comune); con
`compatible_printers_condition` si valuta la condizione (forme usate dai
profili inclusi: `printer_notes=~/…/`, `!~`, `nozzle_diameter[0]==0.4`,
chiave nuda, unite da `and`).

## Configurazione

In app: **Profili → Connessioni**. Ogni tipo ha una guida passo passo,
"Prova connessione" e "Controlla connessione" (diagnosi rete / VPN / porte).
Le credenziali (codice Bambu, password PrusaLink, chiave API OctoPrint)
restano solo in `~/.orcaforge/connections.json` e non vengono mai
restituite dalle API.

## Aggiungere un collegamento

I client sono moduli in `engine/app/services/connections/` che implementano
`PrinterConnection` (`base.py`): `health`, `get_status`, `upload_file`,
`start`, `pause`, `resume`, `cancel` e, se c'è, la fotocamera. Si
registrano in `registry.py` e `store.py`; i test usano
`httpx.MockTransport` (vedi `tests/test_prusalink_octoprint.py`).
