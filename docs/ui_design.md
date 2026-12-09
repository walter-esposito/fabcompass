# FabCompass — Design system UI (v2)

Tema **dark industriale**: neutralli blu-grigio profondi con accento arancio caldo.
Tutta la UI (shell + 12 pagine + componenti condivisi) è restilizzata su questo
set di tokeni nel 2026-11-11; i selettori delle pagine vecchie sono conservati e
ri-skinizzati, non rimossi.

## Tokeni (`frontend/src/index.css`, blocco `:root`)

| Tokene | Valore | Uso |
| --- | --- | --- |
| `--bg` | `#0b0e14` | fondo app |
| `--panel` | `#12161f` | pannelli/card principali |
| `--panel-2` | `#1a202c` | superfici secondarie, hover righe tabelle, input |
| `--border` | `#242c3a` | bordi default |
| `--border-strong` | `#3a4658` | bordi enfatizzati (focus, bordo attivo) |
| `--text` | `#e8ecf4` | testo principale |
| `--muted` | `#98a2b3` | testo secondario, etichette, meta |
| `--faint` | `#5f6b7d` | testo terzario, hint deboli |
| `--accent` | `#ff7a29` | arancio: azioni primarie, stato attivo, brand |
| `--accent-soft` | `rgba(255,122,41,0.13)` | sfondi "soft" accent (badge, stati on) |
| `--ok` / `--warn` / `--err` | `#34d399` / `#fbbf24` / `#f87171` | stati semantici |
| `--info` | `#22d3ee` | info generica |
| `--cnc` / `--laser` / `--fdm` | `#22d3ee` / `#ff5722` / `#a78bfa` | colore di processo (badge, legende viewer 3D) |
| `--radius` / `--radius-s` | `8px` / `6px` | raggio pannelli / elementi piccoli |
| `--shadow` / `--shadow-lg` | `0 1px 3px…` / `0 10px 28px…` | elevazione |

Body: `14px system-ui`, `box-sizing: border-box` globale.
Le pagine **non** introducono mai valori hex propri: solo `var(--…)`.

## Shell (App.tsx + `.sidebar`)

- Sidebar fissa **224px** a sinistra (sostituisce la topbar; `.topbar` resta in
  `display:none` per non rompere layout legacy). Contenuto: brand + `brand-dot`,
  4 gruppi nav in `nav-group` con `nav-group-label` uppercase —
  **Inizio** (Cerca, Importa), **Produzione** (CNC, Laser, Stampa 3D, Materiali,
  Inventaire), **Risorse** (Guida, Accademia, Siti), **Sistema** (Profili,
  Connessioni, Account). Link `side-link` / `side-link.active` (accent).
- `EngineStatus` nel footer: polling `api.health()` ogni 10 s, `status-dot
  ok/err` + testo "Engine online"/"Engine offline" (chiavi i18n).
- `LanguageSwitcher` (IT/EN) in `sidebar-footer`.
- `.content`: `margin-left: 224px`, `max-width: 1280px`, padding 24px
  (media 860/900px: sidebar si restringe/collassa, padding 16px).

## Primitivi (in index.css, riuso ovunque)

- **Pulsanti**: `.btn` base + `.btn-primary` (accent, azione principale),
  `.btn-secondary` (panel-2, azioni secondarie), `.btn-ghost` (trasparente,
  azioni minori/link-stile), `.btn-danger` (err).
- **Pannelli**: `.panel` (bordo + radius + shadow), `.page` (contenitore pagina).
- **Header pagina**: `.page-head` con `overline` (etichetta uppercase, es.
  "PRODUZIONE"), `h1` titolo, `.sub` (sottotitolo muted), `.actions` (zona
  pulsanti a destra).
- **Badge**: `.badge` + varianti `badge-ok/warn/no` (stato), `badge-cnc/fdm/laser`
  (processo), `badge-muted`, `badge-license` (+`-nc`), badge fonte siti
  `sites-badge--snapmaker/-makeronline/-thingiverse/-svgrepo/-wikimedia/-makerworld`.
- **Stati**: `.status-ok/.status-warn/.status-err` (pill di stato),
  `status-dot-ok/warn/err` (puntini), `.error`/`.warn` (testi di errore
  piccoli), `.muted` (testo secondario inline), `.small`.
- **Vuoto**: `.empty` con `.empty-title` + `.empty-sub` — sempre usato per i
  stati vuoti (mai una pagina che mostra "niente" senza `.empty`).
- **Tab/segmentati**: `.tabs` > `.tab`/`.tab-active`; `.seg` > `seg-btn`,
  stato on unificato: `.seg > button.active, .seg > button.seg-btn-on,
  .seg-btn-on` (pattern bare-active dei toggle esistenti).
- **Tabelle**: `table` 13px, header muted uppercase, `tr:hover` su `--panel-2`.
- **Layout**: `.grid2` / `.grid3` (griglie a 2/3 colonne, gap 16px).
- **Viewer 3D**: `.viewer-wrap` (position:relative, **420px fissa**,
  overflow:hidden — serve a rompere il loop ResizeObserver di R3F, non
  toccare) > `.viewer` (100%/100%). `.stl-preview`, `.gcode` (mono 12.5px).
- **Flusso guidato**: `.guided-*` (step, ops, presets, checklist, warnings),
  `.guide-steps` (GuidaPage).

## Convenzioni di flusso

- Errori classificati: **`.status-err`** per engine down / 502 / job non
  trovato (bloccanti), **`.status-warn`** per job draft / timeout / condizioni
  recuperabili. Il testo esplica sempre il fix (es. "verifica che l'engine sia
  in esecuzione…").
- Progress: badge stato + "da N s" (key `"da {{s}} s"`) + barra indeterminata
  (es. `.fdm-progress`).
- Colori di processo: ciano `--cnc` (taglio/rapid CNC), arancio `--laser`
  (laser on), viola `--fdm` — usati in badge e legende del viewer
  (`.legend-swatch-cut/-rapid/-laser-on`).
- Tutte le stringhe visibili passano da `t("…")` (chiave = testo italiano) o da
  `<Trans i18nKey>`; i `defaults` di `Trans` NON sono chiavi. Traduzioni EN in
  `frontend/src/i18n/locales/en.json` (CRLF, no BOM, indent 2 spazi).

## CSS per pagina

Ogni feature ha il proprio file `frontend/src/features/<name>/<name>.css`
(academy, account, cnc, compat, connections, fdm, guida, import, inventory,
laser, materials, profiles, sites): solo selettori pagina + **tokeni :root**,
niente hex, niente !important sui primitivi. I primitivi condivisi vivono in
`index.css` — le modifiche a un primitivo sono globali e vanno verificate su
tutte le pagine.

## Regola per restylare una pagina nuova

1. Non toccare `index.css` (salvo aggiunte di primitivi realmente condivisi).
2. Creare `features/<name>/<name>.css` importato dal componente pagina.
3. Usare `.page-head` (overline del gruppo nav + h1 + sub) e i primitivi
   (`.btn*`, `.panel`, `.empty`, `.status-*`, `.badge*`, tabelle).
4. Colori solo da `var(--…)`; processi da `--cnc/--laser/--fdm`.
5. Stati vuoti con `.empty`, errori con `.status-err/.status-warn`.
6. Build di verifica: `npm run build` (tsc strict + vite) verde.
