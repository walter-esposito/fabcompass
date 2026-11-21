# Installazione e setup su Windows (test su macchina pulita)

## 1. Panoramica
- App unificata: **engine** Python/FastAPI (REST+WebSocket) + **frontend** React+TS+Vite (three.js). I wrapper nativi (Tauri v2 / Capacitor 7) NON sono inclusi/buildati in questo ambiente (manca cargo + Android SDK); il target di validazione e' `npm run build` (web) che produce `frontend/dist/`.
- Per fare i test su una macchina Windows pulita servono: **Python >= 3.10** + **Node >= 18**; opzionali **OrcaSlicer v2.4.2** (E2E FDM reali) e **git** (solo per commit).

## 2. Prerequisiti
| Tool | Versione minima | Obbligatorio | A cosa serve |
|------|-----------------|--------------|--------------|
| Python | >= 3.10 (pyproject `requires-python`) | si | engine + test |
| Node.js | >= 18 (vincolo Vite 5.4; ambiente di riferimento v26.13.0) | si | frontend build/dev |
| OrcaSlicer CLI | v2.5.1 (va anche 2.3/2.4) | no (solo E2E FDM reali) | slicing reale; senza gli E2E FDM vengono SKIPPATI; colori misti solo con 2.5+ |
| git | qualsiasi (riferimento MinGit 2.56.0.4) | no | solo commit/versioning |

Nessuna variabile d'ambiente e' obbligatoria per avviare l'engine o far passare la suite offline.

## 3. Setup engine (Python)
Comandi (shell Windows, da `engine/`):
```
cd engine
python -m venv .venv              # OPZIONALE (venv non committato); poi .venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install pytest               # ATTENZIONE: pytest NON e' in requirements.txt/pyproject -> va installato a parte per i test
```
- Avvio: `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
- Test: `python -m pytest tests -q`
- Dipendenze principali: fastapi, uvicorn[standard], pydantic, python-multipart, ezdxf (DXF), svgpathtools (SVG), pyserial, httpx, paho-mqtt; opzionali pymill/trimesh/numpy (gia' incluse in requirements.txt).

## 4. Setup frontend (Node)
Comandi (da `frontend/`):
```
cd frontend
npm install
npm run build        # = tsc && vite build -> dist/  (typecheck strict incluso)
npm run dev          # Vite :5173, proxy /api e /health -> http://127.0.0.1:8000
```
- Node deve essere in PATH (>= 18). Se il winget/MSI risulta bloccato (prompt admin) o l'execution policy blocca `npm.ps1`, usare il portatile e `npm.cmd` (vedi sez. 5).

## 5. Tool esterni portatili (per replicare l'ambiente noto)
In questa macchina i tool stanno in `%LOCALAPPDATA%\orcaforge-tools\` perche' gli installer chiedono privilegi admin. Per replicare:
- **MinGit** — zip `MinGit-2.56.0.4-64-bit.zip` → `%LOCALAPPDATA%\orcaforge-tools\git\`; exe `git\cmd\git.exe`. (serve solo per i commit)
- **Node** — zip `node-v26.13.0-win-x64.zip` → `%LOCALAPPDATA%\orcaforge-tools\node-v26.13.0-win-x64\`; uso: `npm.cmd` (il `.ps1` e' bloccato dall'execution policy). Pattern di installazione: `cmd /c "set PATH=%LOCALAPPDATA%\orcaforge-tools\node-v26.13.0-win-x64;%PATH% && npm install && npm run build"` (fa trovare node ai postinstall).
- **OrcaSlicer** — portatile v2.5.1 in `%LOCALAPPDATA%\orcaforge-tools\OrcaSlicer-2.5.1\` (exe `orca-slicer.exe`, zip ufficiale delle release GitHub, SHA-256 controllato); invocato in CLI headless (AGPL come componente separato). Dalla 2.5 i profili sono in `.opc`: dopo aver scompattato esegui `engine/.venv/Scripts/python.exe engine/scripts/orca_profiles_json.py <cartella> v2.5.1` (aggiunge i JSON del tag ufficiale, serve git) e imposta `ORCASLICER_PATH` alla cartella.

Motivazione comune: su questa macchina non c'era git/node di sistema e gli installer/winget MSI richiedono admin → versioni portatili (zip) che non toccano il sistema.

## 6. Variabili d'ambiente
| Variabile | A cosa serve | Obbligatoria | Se assente |
|-----------|--------------|--------------|------------|
| ORCASLICER_PATH | Path all'exe OrcaSlicer o alla cartella che lo contiene (E2E FDM reali) | no | E2E FDM/imports vengono SKIPPATI; job FDM -> status=error con hint, MAI 500 |
| ORCAFORGE_MO_TOKEN | Token download MakerOnline (riserva: di norma si inserisce dall'app, pagina **Account portali**) | no | load MakerOnline -> 502 assistito (scarica dal sito e scegli il file) |
| ORCAFORGE_THINGIVERSE_KEY | Chiave API Thingiverse (riserva: di norma si inserisce dall'app, pagina **Account portali**) | no | -> 401 offline (no rete) -> 502 assistito; le altre fonti restano operative |
| ORCAFORGE_MAKERWORLD_TOKEN | Token download MakerWorld (riserva: di norma si inserisce dall'app, pagina **Account portali**) | no | anonimo: visibili solo preview 3D firmate; load file -> 502 assistito con URL makerworld.com da cui scaricare |
| VITE_ORCA_ENGINE / VITE_ORCA_ENGINE_WS | URL engine (build-time frontend, per Tauri/Capacitor) | no | default: stesso host (proxy) / ws://127.0.0.1:8000 |

Credenziali dei portali: ogni utente le recupera e inserisce dalla pagina **Account portali** (procedura guidata con verifica); sono salvate in `~/.orcaforge/credentials.json` e hanno la precedenza sulle variabili d'ambiente.

Nota: `CONNECTIONS_CONFIG_PATH` NON e' una variabile d'ambiente ma una costante (`~/.orcaforge/connections.json`).

## 7. Validazione su macchina pulita
- Engine (da `engine/`): `python -m pytest tests -q` -> atteso **857 passed / 0 failed / 0 skipped** in offline; con `ORCASLICER_PATH` impostata anche gli E2E FDM/imports reali girano.
- Frontend (da `frontend/`): `npm run build` -> tsc strict + vite verdi, **129 moduli**.
- Avvio: engine su `:8000`, frontend dev su `:5173` (proxy verso l'engine).

## Avvio rapido (e verifica)
- Due terminali separati: (1) engine `cd engine` + `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`; (2) frontend `cd frontend` + `npm run dev` (Vite :5173, proxy /api e /health -> :8000; se npm.ps1 e' bloccato usare il pattern portable node della sez. 5).
- Verifica: `GET http://127.0.0.1:8000/health` -> 200 `{"ok":true,...}`; `GET http://localhost:5173/api/machines` -> 200 con 10 macchine.
- Aprire **http://localhost:5173/** — nota: Vite ascolta sul loopback IPv6 `[::1]:5173`, quindi `127.0.0.1:5173` rifiuta la connessione: usare sempre `localhost`.

## 8. Note e blocchi tipici Windows
- Execution policy: se `npm.ps1` e' bloccato, usare `npm.cmd`.
- Percorso nome-corto `C:\Users\WALTER~1\...`: problema specifico della macchina di riferimento (il nome lungo non si risolve a FS); su una macchina pulita usare il percorso reale dell'utente.
- Se ricompare il symlink velenoso `%TEMP%\pytest-current` (WinError 5), lanciare pytest con `--basetemp` isolato.
- I profili FDM dichiarano `search_paths` Windows-only (`profiles/machines/*.json`).
- Wrapper nativi (Tauri v2 / Capacitor 7): fuori scope (manca cargo + Android SDK; `@tauri-apps/cli` nemmeno in devDependencies) -> sola validazione web `npm run build`.
- Pagina si apre ma ogni azione da errore (500 nel browser; nel log Vite `http proxy error ... ECONNREFUSED 127.0.0.1:8000`) -> l'engine su :8000 non e' avviato: lanciarlo (Avvio rapido, punto 1) e ricaricare.
- Porta gia' occupata (`Address already in use`): individuare il PID con `netstat -ano | findstr :8000` (o `:5173`), verificarlo con `tasklist`, poi `taskkill /F /PID <pid>`.
- MakerWorld senza token: ricerca e dettaglio funzionano, ma il load dei file raw -> 502 assistito con l'URL makerworld.com (by design: i file raw richiedono login). Inserire il token dalla pagina **Account portali**.

> Aggiornato 2026-11-10 (aggiunti: variabile MakerWorld, avvio rapido + verifica, troubleshooting; stato verificato: suite 857 passed, build 129 moduli, avvio :8000+:5173 healthy).