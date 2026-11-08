# OrcaForge

> **Nome provvisorio** — da rinominare.

Software unico "one-box" per **stampa 3D (FDM) + CNC + laser**, con la stessa
semplificazione di OrcaSlicer: importi un design → scegli macchina e profilo →
un clic → file di lavoro (G-code) pronto → invio alla macchina.

*Gratuito per tutti.* Il "fork" di OrcaSlicer diventa il **motore FDM**
(headless/CLI), non la GUI: la GUI è un'unica app web (React + Tauri per desktop +
Capacitor per mobile) che parla a engine specializzati (CNC, laser, FDM).

## Perché questa architettura

- Requisito **telefono + cross-platform** → la GUI non può essere il fork nativo
  C++/wxWidgets di OrcaSlicer (non gira su telefono).
- Il core di slicing FDM di OrcaSlicer **non genera toolpath CNC né percorsi laser**
  → servono engine separati per processo.
- La vera "semplificazione" è un **layer comune** (Job + profilo macchina + invio),
  indipendente dal processo. OrcaSlicer lo offre solo per FDM; qui lo estendiamo a tutti.

## Stack

| Layer | Tecnologia |
|---|---|
| Frontend | React + TypeScript + Vite, **Tauri** (desktop Win/mac/Linux), **Capacitor** (iOS/Android), three.js (preview 3D/2D) |
| Engine | Python 3.12 + FastAPI, **pymill** (CNC), ezdxf/svgpathtools (DXF/SVG), trimesh (3D), pyserial (macchine), OrcaSlicer CLI (FDM) |
| Dato | SQLite + file (design + G-code) |
| API | REST (job) + WebSocket (stato macchina/progresso live) |

## Layout

```
orcaforge/
  engine/       # servizi engine (Python/FastAPI) — il "cervello"
    app/
      services/cnc/     # toolpath + post-processor Grbl + I/O macchina
      services/laser/   # percorsi 2D + G-code Grbl/LightBurn
      services/fdm/     # wrapper OrcaSlicer headless
      models.py         # Job, MachineProfile, Tool, Material, Operation
      config.py         # percorsi + settings
      main.py           # API REST
    profiles/           # profili macchina/utensile/materiale (JSON)
    tests/
  frontend/     # app web (React/Tauri/Capacitor) — fase 4
  docs/         # machine_research.md, roadmap.md, guide per modulo
```

## Avvio motore CNC (MVP)

Richiede **Python 3.10+** e pip.

```powershell
cd engine
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Endpoint di prova:

- `GET  /health`
- `GET  /api/machines`
- `POST /api/cnc/jobs` (crea job da file DXF/SVG)
- `GET  /api/cnc/jobs/{id}`
- `GET  /api/cnc/jobs/{id}/gcode` (scarica G-code)
- `GET  /api/cnc/jobs/{id}/preview` (toolpath per visualizzazione 3D)
- `POST /api/cnc/machines/{id}/send` (con `dry_run=true` per non toccare la macchina)

> **Toolchain attuale:** Python 3.12 + pip, **Node portatile** v26 e **MinGit**
> attivi (%LOCALAPPDATA%\orcaforge-tools); **Rust (Cargo) non installato** →
> i wrapper nativi (desktop/mobile) restano fuori scope: la validazione
> frontend è `npm run build` (vedi docs/install_windows.md).

## Macchine compatibili

Slicing per qualsiasi stampante FDM; controllo diretto (invio, avvio, stato,
fotocamera) per Klipper/Moonraker, Bambu Lab (LAN), Prusa (PrusaLink),
OctoPrint e Anycubic con firmware Rinkhals. Per le stampanti chiuse (es.
Anycubic Kobra X) OrcaForge prepara il file e lo passa allo slicer del
produttore o alla chiavetta USB. CNC e laser: G-code Grbl, Smoothieware/Makera e
Grbl laser, con invio USB seriale di base. Tabella completa:
[docs/compatibilita.md](docs/compatibilita.md) (anche in app: menu
**Compatibilità**).

## Licenza

OrcaForge è software libero rilasciato con licenza **GNU AGPL-3.0** (vedi
[LICENSE](LICENSE)). Copyright © 2026 Walter Esposito.

OrcaForge **non incorpora** il codice di OrcaSlicer, Spoolman o degli altri
strumenti: li usa "a distanza" — OrcaSlicer come **programma esterno** (riga di
comando), Spoolman e le stampanti via **REST/HTTP**. Restano quindi programmi
separati, ciascuno con la propria licenza; non c'è linking né codice copiato.
Crediti e licenze dei progetti usati: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
