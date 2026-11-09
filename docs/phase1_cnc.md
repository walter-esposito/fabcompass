# Fase 1 CNC — Invio e controllo Makera Z1 Pro (protocollo framed TCP)

Aggiornato: 2026-11-09. Implementato e verificato: invio e controllo diretto della
**Makera Z1 Pro** sul protocollo framed TCP della macchina (reference concettuale
OpenSpindle, licenza MIT — attribuzione in `THIRD-PARTY-NOTICES.md`), codec e link
engine, 8 funzioni `machine_*`, endpoint REST, tab "Macchina" nella pagina CNC e
simulatore Z1 in Python come test-double.

## Scopo
Fase 1 della roadmap "Fase 1 CNC": inviare e controllare direttamente la
Makera Z1 Pro via protocollo framed TCP:
- invio reale del G-code del job (`dry_run=false`; il default sicuro `dry_run=True`
  resta invariato);
- controllo macchina: stato, pausa/riprendi/stop, libera allarme, home, override
  feed/mandrino;
- frontend: tab "Macchina" nella pagina CNC con comandi e override (invio REST
  on-demand).

## Protocollo (framed TCP, porta 2222)
Implementazione clean-room (nessun codice copiato). Reference concettuale:
**OpenSpindle** (licenza MIT) — attribuzione in `THIRD-PARTY-NOTICES.md`.
- TCP, **porta 2222**; host = IP della macchina (campo `connection.host` del
  profilo macchina; obbligatorio per i comandi Makera).
- Frame (big-endian): `86 68 | LEN u16 | TYPE u8 | PAYLOAD | CRC u16 | 55 AA`:
  magic **0x8668** (in), footer **0x55AA** (out), **CRC-16/XMODEM** sul payload
  (init 0x0000, polinomio 0x1021); LEN = 1 + len(PAYLOAD) + 2, lunghezza frame
  totale = LEN + 6.
- Tipi frame usati in fase 1:

| Tipo | Valore | Uso |
|---|---|---|
| command | 0xA2 | comandi testuali (righe G-code, controllo) |
| normal_info | 0x90 | righe macchina: **1 ack per ogni riga inviata**, handshake `model = ...` |
| status | 0x81 | stato macchina (vedi "Forma dello status") |
| diagnostics | 0x82 | diagnostics macchina |

(control 0xA1 usato dallo stop; tipi file 0xB0..0xB6 fuori scope, fase 1b.)

- Comandi di controllo:

| Comando | Come si emette |
|---|---|
| status | `control ?` + diagnostics (status 0x81) |
| pause | `suspend` |
| resume | `resume` |
| stop | halt: control **0x18**, attesa stato Alarm (timeout bounded 10 s) |
| clear-alarm | `$X` |
| home | `$H` |
| override feed | `M220 S<pct>` |
| override mandrino | `M223 S<pct>` |

- Override: il firmware clampa al range **10..1000**; la conferma avviene
  rileggendo lo status (feed[2]/spindle[2]) con timeout bounded; su
  disconferma errore (policy no-retry: a timeout/corruzione il link e' segnato
  broken e va ricreato).
- **Backpressure intrinseca**: 1 ack (frame 0x90) per ogni riga inviata —
  l'invio procede solo in sequenza.

## Moduli engine
| File | Ruolo |
|---|---|
| `engine/app/services/cnc/z1proto.py` | codec: `crc16`, `encode_frame`, `decode_stream` (decodifica progressiva del flusso, validazione LEN/CRC/footer), `classify` (righe macchina: ack/alarm/error/halt/rejection/...), `parse_status` (0x81), `parse_model` (handshake) |
| `engine/app/services/cnc/makera_link.py` | `MakeraLink`: sessione TCP (handshake `model = ...`), `send_lines` (backpressure), `status`, `pause`/`resume`/`stop`/`clear_alarm`/`home`, override feed/spindle (conferma via status, timeout bounded) |
| `engine/app/services/cnc/machine.py` | `send_gcode` (`dry_run=True` di default: nessun I/O, conta le righe; su Makera con `dry_run=false`: invio reale TCP) + le 8 funzioni `machine_*` |
| `engine/profiles/machines/makera_z1pro.json` (+ `makera_z1pro_laser.json`) | profilo macchina: `connection` con `type tcp`, `host` (obbligatorio per i comandi Makera) e `port` 2222 |

Le 8 funzioni `machine_*` (riservate a macchine Makera, dialetto
`smoothieware`; gli altri dialetti — Grbl — restano sul percorso seriale
pyserial invariato); tutte restituiscono il dict di stato macchina:
`machine_status`, `machine_feed_override`, `machine_spindle_override`,
`machine_pause`, `machine_resume`, `machine_stop`, `machine_clear_alarm`,
`machine_home`.

## Endpoint REST (engine :8000)
| Metodo | Path | Risposta | Errori |
|---|---|---|---|
| GET | `/api/cnc/machines/{id}/status` | dict stato macchina | 404, 502 |
| POST | `/api/cnc/machines/{id}/pause` | dict stato macchina | 404, 502 |
| POST | `/api/cnc/machines/{id}/resume` | dict stato macchina | 404, 502 |
| POST | `/api/cnc/machines/{id}/stop` | dict stato macchina | 404, 502 |
| POST | `/api/cnc/machines/{id}/clear-alarm` | dict stato macchina | 404, 502 |
| POST | `/api/cnc/machines/{id}/home` | dict stato macchina | 404, 502 |
| POST | `/api/cnc/machines/{id}/overrides?feed=N&spindle=M` (almeno uno dei due) | dict stato macchina | 404, 400, 502 |

Errori:
- **404** — macchina sconosciuta;
- **400** — overrides senza parametri `feed`/`spindle`;
- **502** — `{"detail":"comando macchina fallito: <motivo>"}` per errori del
  layer (host non configurato nel profilo, macchina non Makera, stato non
  compatibile col comando, timeout) — MAI 500.

## Forma dello status (da `parse_status`)
```json
{
  "state": "Run",
  "mpos": [0.0, 0.0, 0.0],
  "wpos": [0.0, 0.0, 0.0],
  "feed": [0.0, 0.0, 0.0],
  "spindle": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
  "tool": null,
  "progress": null,
  "model": null,
  "absolute": false,
  "halt_reason": null,
  "compensation": null
}
```
- `state`: `"Run" | "Pause" | "Idle" | "Alarm" | ...`
- `mpos` / `wpos`: `[x, y, z]` (posizione macchina / posizione lavoro)
- `feed` (3 valori): `feed[2]` = override feed %
- `spindle` (10 valori): `spindle[2]` = override mandrino %
- `tool`: utensile corrente
- `progress`: `[..]` con `progress[0]` = % di avanzamento; `null` se il job
  non e' in esecuzione
- `model`, `absolute`, `halt_reason`, `compensation`: campi di stato
  aggiuntivi

## Test
- `engine/tests/z1_sim.py` — **simulatore Z1 in Python puro**: test-double
  della macchina (server TCP con il protocollo framed: handshake, ack per
  riga, status, pause/resume/stop+alarm, override), usato come controparte
  nei test.
- `engine/tests/test_cnc_machine_z1.py` — **33 test**: codec (crc16,
  round-trip, decode_stream, classify, parse_status), link contro il
  simulatore (handshake, send_lines, timeout, fallita su alarm, recovery
  clear-alarm+home), funzioni `machine_*`, endpoint REST, determinismo
  (due simulazioni identiche).

## Frontend
- Tab **"Macchina"** nella pagina CNC (`CncPage.tsx`):
  - stato macchina (state, posizioni, override, tool, progress);
  - comandi: pausa, riprendi, stop, libera allarme, home;
  - override feed/spindle;
  - invio REST **on-demand** (solo al comando dell'utente; nessun polling
    continuo).

## Fuori scope (dichiarati)
- File upload/read-back via ESP32 — fase 1b.
- Stato live via WebSocket — fase 2.
- Calibrazione con macchina reale — da fare quando disponibile (i test usano
  il simulatore Python).

## Verifica
- Engine: `pytest tests -q` -> **838 passed / 0 failed** (inclusi i 33 nuovi
  test di `test_cnc_machine_z1.py`).
- Frontend: `npm run build` (tsc strict + vite) -> verde.