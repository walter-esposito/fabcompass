# Ricerca macchine — stato e domande aperte

_Aggior. 2026-10-29: ricerca web completata (shop ufficiali + manuali PDF + docs). Fonti:
www.mecpow.com, genmitsu.com, sainsmart.com, makera.com, docs.sainsmart.com, forum LightBurn,
manuali PDF (S3 Genmitsu / download center Mecpow)._

## Mecpow X5 Pro (laser) — Confermato (ricerca 2026-10-29)

**Modello esatto: X5 Pro 33W (in consegna).**
Pagina ufficiale: https://www.mecpow.com/products/x5-pro-33w-laser-engraving-machine-with-air-pump

| Parametro | Valore | Fonte / confidenza |
|---|---|---|
| Tipo laser | diode | pagina ufficiale / alta |
| Potenza | **33 W** | pagina ufficiale ("Laser Power: 33W") / alta |
| Lunghezza d'onda | **445 nm (±5)** — NON dichiarata sulla pagina X5 Pro; stessa piattaforma di X3/X3 Pro (manuale ufficiale Mecpow: "445±5 nm"; lens L20 condivisa X4/X4 Pro/X5/X5 Pro) | manuale X3/X3 Pro (Mecpow download center) / **media — da confermare su macchina** |
| Area di lavoro | **600 x 600 mm** | pagina ufficiale / alta |
| Velocità max | 28000 mm/min | pagina ufficiale / alta |
| Spot laser | 0.08 x 0.1 mm | pagina ufficiale / alta |
| Firmware / G-code | dialetto **Grbl** (software dichiarati: MKSLaser APP / **LaserGRBL** / **LightBurn**; USB-seriale) | pagina ufficiale + forum LightBurn #129474 / alta; versione Grbl da leggere al primo collegamento (`$$`) |
| Connettività | **USB** (driver **CH341** "CH341SER" Win/Mac/Linux, download center Mecpow), **WiFi + TF card** (offline via app MKSLaser) | pagina ufficiale + download center / alta |
| Software supportati | MKSLaser APP, LaserGRBL, LightBurn (Windows/Mac/Linux) | pagina ufficiale / alta |
| Format file | JPEG, BMP, GIF, PLT, PNG, DXF | pagina ufficiale / alta |
| Air assist | pompa inclusa, 30 L/min, ON/OFF da software | pagina ufficiale / alta |
| Alimentazione | AC 110-220V, 192W; PSU 24V 8A | pagina ufficiale / alta |
| Dimensioni / peso | 805 x 712 x 194 mm / 7.5 kg | pagina ufficiale / alta |
| Sicurezza | flame sensor, E-stop, tilt alarm ±50°, child lock (security lock), limit switch X/Y, laser head schermato, **occhialini in dotazione** | pagina ufficiale / alta |
| Taglio 1-pass (claim ufficiale) | legno 15 mm, acrilico nero 12 mm, inox 0.1 mm | pagina ufficiale / media (da misurare) |
| Prezzo | $799 (varianti US/EU) | pagina ufficiale, 2026-10-29 / alta |
| Profilo LightBurn | **da confermare**: thread forum #129474 ("Software will not connect to Mecpow X5 pro") indica dispositivo non auto-recognized → profilo manuale (driver CH341 + Grbl) | forum LightBurn / bassa |

**Implicazione per noi**
- Dialetto **Grbl laser** (M3/M4/S + G0/G1/G2/G3/G4) → il nostro motore laser (fase 2) lo copre;
  lo stesso stack di LaserGRBL/LightBurn.
- Limiti per il profilo macchina: bed **600x600**, max feed **28000 mm/min**.
- Connessione: USB-seriale CH341 (baud tipico Grbl 115200, da confermare) oppure WiFi.

**Da confermare (al primo collegamento)**
- [x] **Area di lavoro / velocita' max** -> risolta nel profilo `mecpow_x5pro.json` (finalizzazione 2026-10-29): bed 600x600 mm, max 28000 mm/min.
- [ ] Versione firmware Grbl (`$$`) e baud rate.
- [ ] Profilo LightBurn esatto (creare manualmente se assente).
- [ ] Lunghezza d'onda 445 nm (verifica su etichetta del laser head).
- [ ] Parametri di taglio/incisione per i materiali (da misurare).

## Genmitsu 3018-REX-CNC (CNC desktop) — Confermato (ricerca 2026-10-29)

**Modello esatto: "3018 REX CNC Router"** (sainsmart.com `/products/3018-rex`; genmitsu.com
`/products/3018-rex-cnc-router`) — 15th Anniversary Edition, tiratura 300 pezzi.
Prezzi: genmitsu.com $199 (sold out) / sainsmart.com $249 (ETA Nov) — entrambi in consegna.
**Manuale ufficiale (PDF, V1.0 Aug. 2026):**
https://genmitsu.s3.dualstack.us-east-1.amazonaws.com/GM-3018REX/Genmitsu_3018_REX_CNC_Router_Kit_User_Guide_260811.pdf
**Resource page ufficiale:** https://docs.sainsmart.com/article/u9cxonilqn-genmitsu-3018-rex-cnc-router-kit-resource-page

| Parametro | Valore | Fonte / confidenza |
|---|---|---|
| Area di lavoro | **300 x 180 x 60 mm** | manuale + sainsmart.com / alta |
| Dimensioni totali | 455 x 360 x 350 mm | manuale / alta |
| Controllo | **Grbl 1.1h, board 32-bit** | manuale / alta |
| Velocità max | **3000 mm/min** | manuale + sainsmart.com / alta |
| Viti (leadscrew) | X/Y: ACME T10, pitch 2 mm, lead 4 mm — Z: ACME T8, pitch 2 mm, lead 4 mm | manuale / alta |
| Mandrino | **motore 775, 12V-24V, 9000 RPM** (1.68 A, 0.45 Nm); watt non dichiarati | manuale / alta (watt: da confermare) |
| Alimentazione | 24V/4A | manuale / alta |
| Connettività | **USB seriale A-B** (appare "CH340" in device manager; driver CH341SER nella resource page ufficiale), **WiFi + Genmitsu App**, **controller offline incluso**, SD card (manuale PDF, Candle, sample files, driver) | manuale + docs.sainsmart.com / alta |
| Z-probe | **incluso** (kit nella confezione) | manuale / alta |
| Limit switch + E-stop | X/Y/Z + E-stop fisico | manuale + sainsmart.com / alta |
| 4° asse | supportato (montaggio) | sainsmart.com / alta |
| Software | Grbl-based: **Candle/GrblControl 1.17**, UGS, Easel, Carveco Maker, Fusion 360 | docs.sainsmart.com (resource page REX) / alta |
| X-axis | linear guide + optical shaft 10 mm, ±0.1 mm; Z clearance 91 mm | sainsmart.com / media-alta |
| Peso | 7.12 kg | genmitsu.com / alta |

**Speeds & feeds di riferimento (motore 775 — docs.sainsmart.com "CNC Engraving Reference")**
| Materiale | DOC (mm) | Feed (mm/min) | RPM | Utensile |
|---|---|---|---|---|
| MDF | 0.5 | 800 | 6000 | 3.175 single-flute |
| Pino | 0.2 | 800 | 6000 | 3.175 single-flute |
| Faggio | 0.2 | 360 | 6000 | 3.175 single-flute |
| Noce nero | 0.2 | 360 | 6000 | 3.175 single-flute |
| Rosenwood | 0.2 | 800 | 6000 | 3.175 single-flute |
| Acrilico | 0.1 | 600 | 6000 | tapered |
| PCB | 0.1 | 300 | 8000 | tapered |
| Alluminio 6061 | 0.1 | 100 | 8000 | 3.175 single-flute |
| Carta (penna) | — | 2000 | — | penna |

**Implicazione per noi**
- **Dialetto Grbl standard (1.1h)** → il nostro GrblPost (CNC) la gestisce senza modifiche;
  steps/mm precaricati sulla board ("parametri preconfigurati per il modello 3018 REX", manuale).
- Profilo macchina: bed **300x180x60**, max feed **3000 mm/min**, max RPM **9000**,
  z-probe disponibile, 4° asse disponibile.
- Connessione per l'engine: USB-seriale (driver CH340/CH341); WiFi come alternativa.

**Da confermare**
- [x] **Area di lavoro / versione Grbl** -> risolta nel profilo `genmitsu_3018_rex.json` (finalizzazione 2026-10-29): bed 300x180x60 mm, Grbl 1.1h.
- [ ] Watt mandrino (non in manuale; classe 775 tipicamente ~25-35W).
- [ ] Collet (775: standard 3 mm? verificare sul bit set in dotazione).
- [ ] Chip USB-seriale esatto (CH340 nel manuale vs driver CH341SER nella resource page) → al primo collegamento.
- [ ] Parametri Grbl definitivi (`$$`) e velocità di taglio (non incisione) per materiale.

## Makera Z1 Pro (CNC + laser)

**Confermato (Makera Wiki: Z1 Manual/QuickStart, Supported Codes, Speeds & Feeds)**
- Macchina 3-in-1: **CNC (router)** + **modulo laser** (+ capacit' 3D printing).
- **Firmware: basato su Smoothieware (NON Grbl)** — pagina "Supported Codes".
  Differenze chiave da Grbl già implementate in `engine/app/services/cnc/makera_post.py`:
  G4 dwell in **secondi**, fine programma **M30** (non M2), **niente G94**,
  air assist **M7/M9** (non M8/M9), G28 = posizione di sgombero (non homing).
- **Mandrino: max 12000 rpm** (utensili per metal); 10000 rpm per legno/plastica.
  **Collet 1/8" (3.175 mm)**.
- **Cambio utensile: manuale a leva** (Quick Tool Change).
- **Origine di lavoro: angolo in basso a sinistra (Anchor 1)**, offset X/Y = 0.
- **Probe: wired (Z) + 3D probe rod (XYZ)**; auto-leveling 3+3 punti, altezza 2 mm.
- **Raccolta trucioli: porte Ø22 mm + air assist** (aspirazione).
- **Connessione: USB, hotspot Wi-Fi integrato (SSID "Makera Z1"), Bluetooth**.
- **File: .nc**. Software ufficiali: **Makera Studio** (desktop) + **Makera App** (mobile).
- **Post-processor ufficiali: repo GitHub `MakeraInc/CarveraProfiles`** (riferimento per
  replicare le regole esatte di Makera: Z-ref, coordinate, limiti).
- **Modulo laser**: il wiki Speeds & Feeds elenca Carvera (2.5 W) e Carvera Air (5 W);
  potenza/lunghezza d'onda esatte del laser Z1 Pro da confermare.
- Speeds & feeds per materiale (tabella wiki, flat end 3.175 mm): legno duro/morbido e
  plastica ~10000 rpm, feed 1000, plunge 300, DOC 1-2; metal 12000 rpm, feed 500, plunge 200.

**Bed / area di lavoro — TROVATO (ricerca 2026-10-29)**
- **3 assi: 200 mm (X) x 200 mm (Y) x 100 mm (Z)** — fonte: pagina prodotto ufficiale
  makera.com (`/products/makera-z1-desktop-cnc`, FAQ "What are the working area dimensions
  of the Z1?"), 2026-10-29 — confidenza **alta** (Z1); la Z1 Pro è la stessa macchina con
  modulo laser (da verificare su macchina).
- 4° asse (rotary opzionale): Ø80 mm x 150 mm (stessa fonte).
- **RISOLTO (finalizzazione 2026-10-29):** il profilo engine `engine/profiles/machines/makera_z1pro.json`
  aggiornato al bed **200x200x100** (era il provvisorio 300x300x50).
- Nota dalla stessa fonte: mandrino Z1 base 150 W, 0-13000 RPM closed-loop (il wiki Z1 Pro
  indica 12000 max per utensili metal — non in conflitto: 13000 limite mandrino, 12000
  raccomandato).

**Implicazione per noi**
- Post-processor: **MakeraPost** (dialetto Smoothieware) selezionato automaticamente per il
  profilo `makera_z1pro` (`postprocessor: "makera_smoothieware"`); GrblPost resta per le altre.
- I valori di feed/RPM sono riflessi nei profili utensile (`engine/profiles/tools/default.json`).
- Modulo laser: **RISOLTO 2026-10-31 (fase 2b)**: service `laser`, dialetto
  Makera M321..M325 implementato nel post-processor `MakeraLaserPost`
  (engine/app/services/laser/laser_post.py; selezione in `make_post` su
  postprocessor "makera_laser"); fallback Grbl-laser rimosso. Fonte:
  firmware MakeraInc/MakeraZ1Firmware src/modules/tools/laser/Laser.cpp +
  Makera Wiki supported-codes / speeds-and-feeds (verificato 2026-10-31).

**Da confermare**
- [x] **Bed / area di lavoro X/Y/Z** → risolto: **200x200x100** (vedi sopra).
- [ ] Modulo laser Z1 Pro: potenza esatta, lunghezza d'onda, limiti.
- [ ] Se esiste un code per la leva di cambio utensile (sulle Carvera ATC è M6/M490.x;
      sulla Z1 il cambio è manuale a leva).

## xTool (laser) — opzionale / futuro

- Software proprietario **xTool Studio** (no API laser open).
- Per il MVP laser puntiamo a **Grbl/LightBurn** (Mecpow + Makera). xTool, se
  serve, via interoperabilità o più avanti (alcuni modelli supportano Grbl).

- [ ] (Se possiedi xTool) modello esatto (es. D1/P2/S1/F1) → valutarlo in fase 2+.

## Nota
Le ricerche web dirette che erano state bloccate (Bing/DuckDuckGo captcha, wiki.makera.com
SPA) sono state risolte il 2026-10-29 via:
- shop ufficiali (Shopify): www.mecpow.com, genmitsu.com, sainsmart.com, makera.com
  (anche endpoint `.json` dei prodotti per i dati strutturati).
- docs.sainsmart.com (HelpDocs): resource page 3018-REX + "CNC Engraving Reference".
- manuali PDF: S3 Genmitsu (3018-REX User Guide V1.0) e download center Mecpow
  (X3/X3 Pro manual via Google Drive — per la lunghezza d'onda 445±5 nm della piattaforma X).
- forum LightBurn (thread #129474: X5 Pro non auto-recognized, setup manuale CH341/Grbl).
- GitHub `MakeraInc/CarveraProfiles`: profili Fusion360 ufficiali presenti
  (`Makera Z1 3 axis.f3d`), ma i limiti macchina sono in binario .f3d non parsabile
  facilmente → il bed Z1 è stato preso dalla FAQ ufficiale makera.com.
Restano aperti: lunghezza d'onda X5 Pro (verifica su etichetta laser head), watt/collet mandrino REX, potenza modulo laser Z1 Pro, kerf laser reali (X5 Pro e modulo Z1 Pro).
