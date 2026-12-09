# FabCompass — Architettura

Obiettivo: un'unica app che, partendo da un design, produce il file di lavoro per
**FDM**, **CNC** e **laser** con il minor numero di passaggi possibili, e lo invia
alla macchina. OrcaSlicer è il **motore FDM**; CNC e laser sono engine separati.

## Principi

1. **Un Job, un pipeline.** Ogni lavoro (FDM/CNC/laser) è lo stesso concetto:
   `design + processo + macchina + operazione + materiali/utensili → output (G-code)`.
2. **Engine per processo.** Ogni processo ha un engine separato (processo/PC diverso),
   chiamato via API. Si può scalare/sostituire un engine senza toccare gli altri.
3. **Profili = semplicità.** La "one-click" vive nei **profili** (macchina,
   utensile, materiale, operazione): valori predefiniti sensati, modificabili.
4. **Output standardizzato.** Tutti gli engine emettono **G-code** (o il dialetto
   macchina) + **dati di preview** (polilinee toolpath / layer 3D) per l'UI.
5. **Dry-run sempre.** Ogni invio alla macchina ha una modalità simulazione
   (genera G-code + preview senza toccare l'hardware).

## Layer

```
┌──────────────────────────────────────────────────────────────┐
│  FRONTEND (React + TS)                                         │
│  Tauri (desktop) + Capacitor (iOS/Android)                     │
│  · import design   · scelta processo/macchina/profilo           │
│  · "Genera job" (1 clic)   · preview 3D/2D (three.js)          │
│  · invio macchina   · stato live (WebSocket)                    │
└───────────────▲──────────────────────────────────────────────┘
                │  REST (job) + WebSocket (stato)
┌───────────────┴──────────────────────────────────────────────┐
│  ENGINE HUB (FastAPI, Python 3.12)                            │
│  · Job store (SQLite)   · prof. macchina/utensile/materiale    │
│  · routing per processo   · orchestrazione   · file (design/G) │
└──────▲───────────────▲───────────────────▲───────────────────┘
       │               │                   │
┌──────┴──────┐ ┌──────┴──────┐ ┌──────────┴─────────┐
│  CNC        │ │  LASER      │ │  FDM               │
│  pymill     │ │  2D cut/eng │ │  OrcaSlicer CLI    │
│  DXF/SVG/3D │ │  raster     │ │  (AGPL, separato)  │
│  → G-code   │ │  → G-code   │ │  → G-code          │
│  (Grbl/Mak) │ │ (Grbl/LB)   │ │                    │
│  I/O Grbl   │ │  I/O Grbl   │ │  I/O (USB/net)     │
└─────────────┘ └─────────────┘ └────────────────────┘
```

## Modello dati (core, condiviso)

- **MachineProfile**: brand/model, process (cnc/laser/fdm), bed (X/Y/Z),
  home, spindle (max rpm), gcode_dialect (es. `grbl`), postprocessor (es.
  `grbl_makera`), connection (usb serial | network host:port), limiti.
- **Tool**: type, diameter, flute, length, max_rpm, feeds per operazione.
- **Material**: name, feeds per operazione, note (spessore, sicurezza).
- **Operation**: type (profile/pocket/drill/engrave_2d/engrave_3d/...), tool_id,
  depth, steps (depth per passata), feed override, ...
- **Job**: id, name, process, design_file, machine_id, operations[], status
  (draft/ready/sent/running/done/failed), created, output (gcode path), preview.

Il **profilo** è ciò che rende "un clic": un preset = macchina + operazione +
utensile + materiale già accordati (es. "MDF 3mm — taglio profilo — Makera Z1 Pro").

## Pipeline CNC (MVP)

1. **Import** design: DXF/SVG (contorni 2D) o 3D (STL/STEP) — `ezdxf`, `svgpathtools`, `trimesh`.
2. **Toolpath**: per operazione:
   - `profile` → contorno offset del raggio utensile, plunge + taglio + risalita.
   - `pocket` / `engrave_2d` → riempimento (pimping/serpentine).
   - `drill` → posizioni fori.
   - 3D (relief/3D-engrave) → più avanti con pymill.
   - Genera una lista ordinata di **Move** (rapid/feed, Z, spindle, coolant, dwell).
3. **Post-process** → **G-code** dialetto Grbl + regole Makera (sistema di
   coordinate, riferimento Z, cambi utensile manuali, note di sicurezza).
4. **Preview** → polilinee (per operazione, con colore/velocità) + stima tempo.
5. **Invio** → Grbl (USB serial o rete): `dry_run` (solo log) oppure reale
   (`$H` home, feed override, pause, `M2` fine).

## Post-processor Grbl (note)

- Unità mm (`G21`), assoluto (`G90`).
- `G0` rapid, `G1` lineare, `G2/G3` archi (i/j), `F` in mm/min.
- Mandrino: `M3 S{rpm}` on, `M5` off; refrigerante `M8/M9`.
- `G43 H{n}` offset lunghezza utensile (Z zero a contatto pezzo).
- Grbl **non fa cambi utensile automatici**: su Makera (mandrino singolo) il cambio
  è **manuale** → il post-processor emette una **pausa/commento** ("Cambia in T2")
  e aspetta conferma.
- Ogni job: `G21 G90 G94` (feed per minuto), home, Z a riferimento, fine `M5`+`M9`.

## I/O macchina

- **USB serial**: `pyserial` + protocollo Grbl (`>`, ok/ok:, `$` stati, `!` feed).
- **Rete**: se la Makera ha Ethernet/WiFi (verifica) → socket/serial-over-TCP.
- **Stato live** → WebSocket al frontend (posizione, occupato/fermo, errore).
- **Sicurezza**: dry-run di default; conferma esplicita per l'invio reale; limite
  di feed/speed dal profilo macchina; stop d'emergenza.

## Sicurezza (CNC + laser)

- Dry-run obbligatorio come default.
- Validazione limiti macchina (bed, Z, rpm, feed) prima dell'invio.
- Laser: blocco materiali pericolosi (es. PVC/ABS → HCl/fumi) con avviso.
- Log completo di ogni invio.

## Fasi

- **Fase 0** — scaffold (questo).
- **Fase 1** — CNC MVP: DXF/SVG → profile/pocket/drill → G-code Grbl (Makera) → preview → invio (dry-run + reale).
- **Fase 2** — Laser: 2D cut/engrave → G-code Grbl/LightBurn → invio (Mecpow + Makera laser).
- **Fase 3** — FDM: integrazione OrcaSlicer headless (CLI) come motore.
- **Fase 4** — Frontend unificato (React + Tauri + Capacitor) su tutti i processi.
- **Fase 5** — Libreria profili, multi-macchina, calibrazione, cloud (opzionale).

## Decisioni da chiudere

- Specifiche esatte **Makera Z1 Pro** (bed, mandrino, rpm, controller/Grbl) e
  **post-processor ufficiale** → `docs/machine_research.md`.
- Modello **Mecpow** esatto (X3/X4/X5 Pro/M1) e i suoi parametri (Grbl).
- Conferma stack (React/Tauri/Capacitor + Python FastAPI).
- Nome definitivo del progetto.
