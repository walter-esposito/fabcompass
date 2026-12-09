# Frontend FabCompass

Frontend unificato per CNC / Laser / FDM. **Scaffold completo** (React+TS+Vite).

## Stack
- **React 18 + TypeScript + Vite** (core dell'app)
- **three.js** (@react-three/fiber) per la preview 3D del toolpath
- **Tauri v2** per desktop (config in `src-tauri/`, richiede Rust/cargo per la build)
- **Capacitor** per iOS/Android (config in `capacitor.config.ts`)

## Struttura
```
frontend/
  src/
    api/            # client REST (client.ts) + WebSocket (ws.ts, fase 1)
    features/
      cnc/          # upload 2D, operazioni, toolpath 3D, G-code (attivo, MVP)
      laser/        # (fase 2)
      fdm/          # (fase 3)
      profiles/     # profili macchina/utensile/materiale (attivo)
    types.ts        # tipi condivisi (specchio dei modelli pydantic dell'engine)
    App.tsx         # routing + layout
    main.tsx        # entry
  src-tauri/        # shell desktop Tauri v2 (scaffold; build con `npm run tauri:build`)
  capacitor.config.ts
```

## Avvio
```
npm install
npm run dev        # Vite dev server su http://localhost:5173
```
L'engine si avvia in separato: `python -m uvicorn app.main:app --port 8000` (da `engine/`).
In dev Vite fa proxy di `/api` e `/health` verso `127.0.0.1:8000`.
In Tauri/Capacitor si imposta `VITE_ORCA_ENGINE` con l'URL dell'engine.

## Build / verifiche
```
npm run typecheck  # tsc --noEmit
npm run build      # tsc + vite build -> dist/
```

## Note
- L'engine e' separato e si comunica via REST (e WS in fase 1; vedi ARCHITECTURE.md).
- La preview 3D usa i dati `preview` restituiti dall'engine (punti toolpath in mm).
- La shell Tauri (Rust) e i wrapper Android/iOS NON sono buildati in questo
  ambiente (mancano cargo/SDK): le config sono pronte, `npm run build` (web) e'
  il target di validazione dello scaffold.
