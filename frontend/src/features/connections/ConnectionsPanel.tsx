import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type {
  ConnectionConfig,
  ConnectionInfo,
  ConnectionTestResult,
  PrinterStatus,
} from "../../types";
import ConnectionBadge from "./ConnectionBadge";
import { ConnectionCheck, RemoteAccessGuide } from "./RemoteAccess";
import NetworkScan, { CONNECTIONS_CHANGED } from "./NetworkScan";
import TimelapsePanel from "./TimelapsePanel";
import WatchPanel from "./WatchPanel";
import QueuePanel from "./QueuePanel";
import "./connections.css";

// Stato live stampanti (wave 6-2): per ogni macchina configurata
// GET /api/printers/{id}/status ogni ~5 s (pattern polling di
// useFdmPolling: intervallo + guardia unmount, StrictMode-safe;
// l'intervallo e' pulito allo unmount).
const STATUS_POLL_MS = 5000;

// Porta Moonraker di default: gia' compilata nel form guidato
// (contratto 2026-11-01); se il campo resta vuoto l'engine usa la stessa.
const DEFAULT_MOONRAKER_PORT = "7125";
const DEFAULT_HTTP_PORT = "80";
type FormType = ConnectionConfig["type"];
const HTTP_SECRET: Partial<Record<FormType, string>> = {
  prusalink: "Password PrusaLink",
  octoprint: "Chiave API",
};
const TYPE_LABEL: Record<string, string> = {
  moonraker: "Klipper / Moonraker",
  bambu_lan: "Bambu LAN",
  anycubic_lan: "Anycubic LAN",
  prusalink: "PrusaLink",
  octoprint: "OctoPrint",
  usb: "USB",
  handoff: "slicer del produttore",
  makera: "Makera (Wi-Fi)",
  xtool: "xTool (Wi-Fi)",
  none: "nessuna",
};

// Aiuto guidato del ConfigForm (contratto 2026-11-01): passi in
// italiano sopra i campi, uguali per prima configurazione e modifica
// di una macchina gia' configurata.
const MOONRAKER_GUIDE =
  "La stampante usa Klipper con Moonraker (server web/API). 1) Trova l'IP della stampante (touchscreen → Rete, o app del produttore, o lista dispositivi del router). 2) Moonraker usa la porta 7125 (già compilata). 3) PC e stampante devono essere sulla stessa rete Wi-Fi. 4) Premi 'Prova connessione'; in caso di errore prova ad aprire http://IP:7125 nel browser.";
const PRUSALINK_GUIDE =
  "Stampanti Prusa recenti (MK4/MK4S, Core One, XL, Mini, MK3.9) con PrusaLink. 1) Sul display: Impostazioni → Rete → collega il Wi-Fi (o il cavo) e attiva PrusaLink. 2) Nella stessa schermata trovi l'indirizzo IP, l'utente (di solito 'maker') e la password: copiali qui. 3) Porta 80 (già compilata). 4) Per stampare serve la chiavetta USB inserita nella stampante (MK4/Core One/XL): i file vengono caricati lì. 5) Premi 'Prova connessione'.";
const OCTOPRINT_GUIDE =
  "Qualsiasi stampante collegata a OctoPrint (di solito un Raspberry Pi con OctoPi). 1) Indirizzo: quello che usi nel browser per aprire OctoPrint (es. 192.168.1.30 o octopi.local); porta 80 se non l'hai cambiata (5000 se OctoPrint gira su un PC). 2) Chiave API: in OctoPrint apri Impostazioni (chiave inglese) → Application Keys → scrivi 'FabCompass' e premi Generate, poi copiala qui. 3) La stampante deve risultare collegata in OctoPrint (Connection → Connect). 4) Premi 'Prova connessione'.";
const ANYCUBIC_GUIDE =
  "Anycubic Kobra X, senza plugin e senza cloud. 1) Sul display: Impostazioni → Rete → collega il Wi-Fi e accendi «Modalità LAN». 2) Copia qui l'indirizzo IP che vedi nella stessa schermata: non servono codici, la stampante li dà da sola. 3) Premi 'Prova connessione', poi 'Salva'. Finché la Modalità LAN è accesa l'app Anycubic non vede la stampante. Le altre Anycubic recenti usano lo stesso collegamento, ma non le abbiamo provate.";
const RINKHALS_GUIDE =
  "Anycubic Kobra 3 / S1: di serie accettano solo Anycubic Slicer Next. Con il firmware open Rinkhals (github.com/rinkhals-community/Rinkhals) diventano stampanti Moonraker e FabCompass le comanda come le altre. Installazione: 1) scarica dalla pagina Releases il file per la tua stampante e rinominalo update.swu; 2) copialo in una cartella chiamata aGVscF9zb3Nf su una chiavetta USB FAT32; 3) inserisci la chiavetta nella stampante e attendi. Poi qui: IP della stampante e porta 7125. Rinkhals è un progetto della community, non di Anycubic: leggi le istruzioni del progetto prima di installarlo.";
const BAMBU_LAN_GUIDE =
  "La stampante usa Bambu-LAN (rete privata). Serve IP, numero di serie e codice di accesso LAN. 1) IP e codice di accesso: touchscreen della stampante → Impostazioni → WLAN (A1/A1 mini) o Rete. 2) Numero di serie: touchscreen → Impostazioni → Dispositivo, o app Bambu Handy. 3) Premi 'Prova connessione', poi 'Salva'. Con firmware recenti, per comandare la stampa da qui può servire attivare 'Modalità sviluppatore' nelle impostazioni LAN.";

export default function ConnectionsPanel({ only }: { only?: string[] } = {}) {
  const { t } = useTranslation();
  const [connections, setConnections] = useState<ConnectionInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const load = useCallback(async () => {
    try {
      const { connections } = await api.listConnections();
      if (!alive.current) return;
      setConnections(connections);
      setError("");
    } catch (e) {
      if (!alive.current) return;
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    // collegata dalla ricerca in rete: ricarica le righe
    const onChange = () => void load();
    window.addEventListener(CONNECTIONS_CHANGED, onChange);
    return () => window.removeEventListener(CONNECTIONS_CHANGED, onChange);
  }, [load]);

  return (
<div className="conn-panel">
      <NetworkScan />
      {loading ? (
<div className="panel muted">{t("Caricamento connessioni…")}</div>
      ) : error ? (
<div className="panel"><div className="error">{error}</div></div>
      ) : (only ? connections.filter((c) => only.includes(c.machine_id)) : connections).length === 0 ? (
<div className="panel muted">{t("Nessuna macchina nella lista connessioni.")}</div>
      ) : (
        <>
          {(only ? connections.filter((c) => only.includes(c.machine_id)) : connections).map((c) => (
            <ConnectionRow
              key={c.machine_id}
              conn={c}
              onReload={() => void load()}
            />
          ))}
          <RemoteAccessGuide connections={connections} />
        </>
      )}
    </div>
  );
}

function ConnectionRow({
  conn,
  onReload,
}: {
  conn: ConnectionInfo;
  onReload: () => void;
}) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<PrinterStatus | null>(null);
  const [statusErr, setStatusErr] = useState("");
  const [busy, setBusy] = useState<"pause" | "resume" | "cancel" | null>(null);
  const [actionErr, setActionErr] = useState("");
  const [savedNote, setSavedNote] = useState<{ host: string; mask: string } | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [tlOpen, setTlOpen] = useState(false);
  const [watchOpen, setWatchOpen] = useState(false);
  const [light, setLight] = useState<{ supported: boolean; on: boolean | null } | null>(null);
  const [lightBusy, setLightBusy] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const loadStatus = useCallback(async () => {
    try {
      const s = await api.printerStatus(conn.machine_id);
      if (!alive.current) return;
      setStatus(s);
      setStatusErr("");
    } catch (e) {
      if (!alive.current) return;
      setStatusErr(e instanceof Error ? e.message : String(e));
    }
  }, [conn.machine_id]);

  // Solo macchine gia' configurate: per le altre l'engine risponderebbe
  // 409 {detail} a ogni ciclo di polling.
  // Makera (Z1 Pro / Carvera): si comanda dalla pagina CNC, qui niente
  // stato da stampante né pausa/annulla (sulla CNC li dà l'utente).
  const isMakera = conn.type === "makera" || conn.type === "xtool";   // xTool: dalla pagina Laser

  useEffect(() => {
    if (!conn.configured || isMakera) {
      setStatus(null);
      setStatusErr("");
      return;
    }
    void loadStatus();
    const id = window.setInterval(() => void loadStatus(), STATUS_POLL_MS);
    return () => window.clearInterval(id);
  }, [loadStatus, conn.configured, isMakera]);

  // Stato luce (una volta, quando la connessione è configurata).
  useEffect(() => {
    if (!conn.configured || isMakera) {
      setLight(null);
      return;
    }
    let cancelled = false;
    api
      .printerLight(conn.machine_id)
      .then((l) => !cancelled && setLight({ supported: l.supported, on: l.on }))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [conn.configured, conn.machine_id, isMakera]);

  async function toggleLight() {
    if (lightBusy || !light) return;
    setLightBusy(true);
    const next = !(light.on ?? false);
    try {
      await api.setPrinterLight(conn.machine_id, next);
      if (alive.current) setLight({ supported: true, on: next });
    } catch (e) {
      if (alive.current) setActionErr(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setLightBusy(false);
    }
  }

  async function runAction(kind: "pause" | "resume" | "cancel") {
    if (busy) return;
    setBusy(kind);
    setActionErr("");
    try {
      if (kind === "pause") await api.printerPause(conn.machine_id);
      else if (kind === "resume") await api.printerResume(conn.machine_id);
      else await api.printerCancel(conn.machine_id);
      if (!alive.current) return;
      void loadStatus();
    } catch (e) {
      if (!alive.current) return;
      setActionErr(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setBusy(null);
    }
  }

  const st = status?.state ?? null;

  if (conn.type === "xtool") {
    return (
      <div className="conn-row">
        <div className="conn-row-head">
          <strong>{conn.name}</strong> <span className="badge">{t(TYPE_LABEL.xtool)}</span>{" "}
          <span className={conn.configured ? "badge badge-ok" : "badge badge-muted"}>
            {conn.configured ? t("Configurata") : t("Non configurata")}
          </span>
        </div>
        <div className="muted">
          {conn.configured
            ? t("Indirizzo {{host}}. Si invia dalla pagina Laser, nel passo «Prima di avviare il lavoro».", { host: conn.host ?? "" })
            : t("L'indirizzo si scrive nella pagina Laser, nel passo «Prima di avviare il lavoro».")}
        </div>
      </div>
    );
  }

  if (isMakera) {
    return (
      <div className="conn-row">
        <div className="conn-row-head">
          <strong>{conn.name}</strong> <span className="badge">{t(TYPE_LABEL.makera)}</span>{" "}
          {conn.configured ? (
            <span className="badge badge-ok">{t("Configurata")}</span>
          ) : conn.process === "laser" ? (
            <span className="badge badge-muted">{t("Con Makera Controller o chiavetta")}</span>
          ) : (
            <span className="badge badge-muted">{t("Non configurata")}</span>
          )}
        </div>
        {conn.configured && (
          <div className="muted">
            {t("Collegata all'indirizzo {{host}}. Movimenti, avvio e pausa si fanno dalla pagina CNC.", { host: conn.host ?? "" })}
          </div>
        )}
        {conn.detail && <div className="conn-detail">{t(conn.detail)}</div>}
        {conn.process === "cnc" && (
          <div className="conn-actions">
            <Link className="btn btn-secondary" to="/cnc">
              {conn.configured ? t("Apri la pagina CNC") : t("Collegala dalla pagina CNC")}
            </Link>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="conn-row">
      <div className="conn-row-head">
        <strong>{conn.name}</strong>{" "}
        <span className="badge">{TYPE_LABEL[conn.type] ? t(TYPE_LABEL[conn.type]) : conn.type}</span>{" "}
        {conn.configured ? (
          <span className="badge badge-ok">{t("Configurata")}</span>
        ) : (
          <span className="badge badge-muted">{t("Non configurata")}</span>
        )}
      </div>
      {conn.configured && (
        <div className="conn-row-status">
          <ConnectionBadge status={status} />
          <div className="conn-actions">
            <button
              className="btn btn-secondary"
              disabled={st !== "printing" || busy !== null}
              onClick={() => void runAction("pause")}
            >
              {busy === "pause" ? t("Pausa…") : t("Pausa")}
            </button>
            <button
              className="btn btn-secondary"
              disabled={st !== "paused" || busy !== null}
              onClick={() => void runAction("resume")}
            >
              {busy === "resume" ? t("Riprendi…") : t("Riprendi")}
            </button>
            <button
              className="btn btn-danger"
              disabled={(st !== "printing" && st !== "paused") || busy !== null}
              onClick={() => void runAction("cancel")}
            >
              {busy === "cancel" ? t("Annulla…") : t("Annulla")}
            </button>
            {/* Modifica (contratto 2026-11-01): apre lo stesso form
                guidato in modalita' modifica (prefill dalla riga). */}
            {!formOpen && (
              <button className="btn btn-ghost" onClick={() => setFormOpen(true)}>
                {t("Modifica")}
              </button>
            )}
            <button
              className={cameraOpen ? "btn btn-ghost is-on" : "btn btn-ghost"}
              onClick={() => setCameraOpen((v) => !v)}
            >
              {cameraOpen ? t("Chiudi fotocamera") : t("Fotocamera")}
            </button>
            <button
              className={tlOpen ? "btn btn-ghost is-on" : "btn btn-ghost"}
              onClick={() => setTlOpen((v) => !v)}
              title={t("Video accelerato della stampa con la fotocamera")}
            >
              {t("Timelapse")}
            </button>
            <button
              className={watchOpen ? "btn btn-ghost is-on" : "btn btn-ghost"}
              onClick={() => setWatchOpen((v) => !v)}
              title={t("Avvisa se la stampa si rovina (spaghetti, pezzo staccato)")}
            >
              {t("Controllo errori")}
            </button>
            {light?.supported && (
              <button
                className={light.on ? "btn btn-ghost is-on" : "btn btn-ghost"}
                onClick={() => void toggleLight()}
                disabled={lightBusy}
                title={t("Accende o spegne la luce della stampante")}
              >
                {lightBusy
                  ? t("Luce…")
                  : light.on
                    ? t("💡 Luce accesa")
                    : t("💡 Luce spenta")}
              </button>
            )}
          </div>
        </div>
      )}
      {conn.configured && cameraOpen && (
        <CameraView
          machineId={conn.machine_id}
          name={conn.name}
          onClose={() => setCameraOpen(false)}
        />
      )}
      {conn.configured && <QueuePanel machineId={conn.machine_id} idle={status?.state === "idle"} />}
      {conn.configured && tlOpen && <TimelapsePanel machineId={conn.machine_id} />}
      {conn.configured && watchOpen && <WatchPanel machineId={conn.machine_id} />}
      {conn.detail && <div className="conn-detail">{conn.detail}</div>}
      {statusErr && <div className="error">{statusErr}</div>}
      {conn.configured && (statusErr || status?.online === false) && (
        <div className="muted">
          {t("Non risponde? Premi \"Controlla connessione\": ti dico dove si ferma (rete, VPN, porte).")}
        </div>
      )}
      {conn.configured && <ConnectionCheck machineId={conn.machine_id} />}
      {actionErr && <div className="error">{actionErr}</div>}
      {savedNote && (
        <div className="conn-ok">
          {t("Configurazione salvata — host: {{host}}", { host: savedNote.host })}
          {savedNote.mask ? t(" · access code: {{mask}}", { mask: savedNote.mask }) : ""}
        </div>
      )}
      {/* Prima configurazione (Configura) e modifica (Modifica) aprono
          lo stesso form guidato; in modifica i campi partono gia'
          compilati con i valori salvati (host/port/uuid). */}
      {formOpen ? (
        <ConfigForm
          conn={conn}
          editing={conn.configured}
          onDone={({ host, mask }) => {
            setFormOpen(false);
            setSavedNote({ host, mask });
            onReload();
          }}
          onCancel={() => {
            if (alive.current) setFormOpen(false);
          }}
        />
      ) : !conn.configured ? (
        <div className="conn-actions">
          <button className="btn btn-primary" onClick={() => setFormOpen(true)}>
            {t("Configura")}
          </button>
        </div>
      ) : null}
    </div>
  );
}

// Fotocamera della stampante: <img> sullo stream MJPEG dell'engine
// (GET /api/printers/{id}/camera/stream). Smontare l'<img> chiude la
// connessione e l'engine rilascia la fotocamera. Su errore l'<img> non
// dice il motivo: si legge il {detail} dallo snapshot (es. "nessuna
// fotocamera disponibile..." o "access code errato?").
// Tutte le fotocamere della stampante (es. Snapmaker U1: interna + webcam
// USB), una accanto all'altra.
export function CameraView({
  machineId,
  name,
  onClose,
}: {
  machineId: string;
  name: string;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [cameras, setCameras] = useState<{ id: string; name: string }[] | null>(null);
  useEffect(() => {
    let cancelled = false;
    api
      .printerCameras(machineId)
      .then((r) => !cancelled && setCameras(r.cameras))
      .catch(() => !cancelled && setCameras([{ id: "", name: "Fotocamera" }]));
    return () => {
      cancelled = true;
    };
  }, [machineId]);
  if (cameras === null) return <div className="muted">{t("Cerco le fotocamere…")}</div>;
  return (
    <div>
      <div className="camera-grid">
        {cameras.map((c) => (
          <CameraFeed
            key={c.id}
            machineId={machineId}
            camera={c.id || undefined}
            title={cameras.length > 1 ? c.name : ""}
            name={name}
          />
        ))}
      </div>
      <div className="conn-actions">
        <button className="btn btn-ghost" onClick={onClose}>
          {t("Chiudi")}
        </button>
      </div>
    </div>
  );
}

function CameraFeed({
  machineId,
  camera,
  title,
  name,
}: {
  machineId: string;
  camera?: string;
  title: string;
  name: string;
}) {
  const { t } = useTranslation();
  const [nonce, setNonce] = useState(() => Date.now());
  const [state, setState] = useState<"loading" | "live" | "error">("loading");
  const [error, setError] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  async function onImgError() {
    setState("error");
    let detail: string | null = null;
    try {
      detail = await api.cameraError(machineId, camera);
    } catch (e) {
      detail = e instanceof Error ? e.message : String(e);
    }
    if (alive.current) {
      setError(detail ?? t("Stream della fotocamera interrotto."));
    }
  }

  function retry() {
    setError("");
    setState("loading");
    setNonce(Date.now());
  }

  return (
    <div className="conn-camera">
      {title && <div className="muted">{title}</div>}
      {state !== "error" && (
        <img
          key={nonce}
          src={api.cameraStreamUrl(machineId, nonce, camera)}
          alt={`${title || t("Fotocamera")} ${name}`}
          onLoad={() => setState("live")}
          onError={() => void onImgError()}
        />
      )}
      {state === "loading" && (
        <div className="muted">{t("Connessione alla fotocamera…")}</div>
      )}
      {state === "error" && <div className="error">{error || t("Errore fotocamera.")}</div>}
      <div className="conn-actions">
        <button className="btn btn-ghost" onClick={retry}>
          {t("Ricarica")}
        </button>
      </div>
    </div>
  );
}

// Form locale di configurazione GUIDATO (contratto 2026-11-01): tipo
// (moonraker/bambu_lan) + host, port (solo moonraker), uuid +
// access_code (solo bambu_lan), pannello di istruzioni passo-passo e
// pulsante "Prova connessione" (POST /api/connections/test: verifica
// raggiungibilita' senza persistenza). Stesso form per prima
// configurazione e modifica: in modifica type/host/port/uuid partono
// prefill dalla riga GET /api/connections e access_code resta vuoto
// (= non cambiare; l'engine mantiene il codice salvato e non lo
// restituisce mai in chiaro). Salva via
// POST /api/connections/{id}/config; in risposta mostra
// access_code_masked, su errore mostra il detail dell'engine.
export function ConfigForm({
  conn,
  editing,
  onDone,
  onCancel,
}: {
  conn: ConnectionInfo;
  editing: boolean;
  onDone: (result: { host: string; mask: string }) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  // Prefill in modifica: type dall'attuale, host/port/uuid dalla riga
  // (port null/assente se non moonraker, uuid se non bambu_lan).
  const [type, setType] = useState<FormType>(
    conn.type === "bambu_lan" || conn.type === "anycubic_lan" || conn.type === "prusalink" || conn.type === "octoprint"
      ? conn.type
      : conn.type === "handoff"
        ? "anycubic_lan"
        : "moonraker",
  );
  const [username, setUsername] = useState("maker");
  const [host, setHost] = useState(conn.host ?? "");
  const [port, setPort] = useState(
    conn.port != null ? String(conn.port) : DEFAULT_MOONRAKER_PORT,
  );
  const [uuid, setUuid] = useState(conn.uuid ?? "");
  // access_code mai prefill: l'engine non lo restituisce in chiaro;
  // vuoto in modifica = non cambiare.
  const [accessCode, setAccessCode] = useState("");
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<ConnectionTestResult | null>(
    null,
  );
  const [testError, setTestError] = useState("");
  const [error, setError] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // Valori correnti del form come payload di /test e /config: host
  // sempre incluso (se vuoto l'engine risponde 422 "host e' richiesto"),
  // port solo se presente e valida (moonraker), uuid/access_code solo
  // se non vuoti (bambu_lan; access_code vuoto in modifica = keep).
  function collectConfig(): ConnectionConfig | null {
    const trimmedHost = host.trim();
    if (trimmedHost === "") return null;
    const cfg: ConnectionConfig = { type, host: trimmedHost };
    if (type === "moonraker") {
      if (port.trim() !== "") {
        const p = Number(port);
        if (!Number.isFinite(p)) return null;
        cfg.port = p;
      }
    } else if (HTTP_SECRET[type]) {
      if (port.trim() !== "") {
        const p = Number(port);
        if (!Number.isFinite(p)) return null;
        cfg.port = p;
      }
      if (accessCode.trim() !== "") cfg.access_code = accessCode.trim();
      if (type === "prusalink" && username.trim() !== "") cfg.username = username.trim();
    } else if (type === "bambu_lan") {
      if (uuid.trim() !== "") cfg.uuid = uuid.trim();
      if (accessCode.trim() !== "") cfg.access_code = accessCode.trim();
    }
    return cfg;
  }

  async function save() {
    if (saving || testing) return;
    const trimmedHost = host.trim();
    if (!trimmedHost) {
      setError(t("Host mancante."));
      return;
    }
    if (type === "bambu_lan" && uuid.trim() === "") {
      setError(t("Numero di serie mancante."));
      return;
    }
    // Prima configurazione: access_code obbligatorio per bambu_lan
    // (l'engine risponderebbe 422 se nessun codice e' ancora salvato);
    // in modifica vuoto = non cambiare.
    if (type === "bambu_lan" && !editing && accessCode.trim() === "") {
      setError(t("Access code mancante: inserisci il codice di accesso LAN."));
      return;
    }
    if (HTTP_SECRET[type] && !(editing && conn.type === type) && accessCode.trim() === "") {
      setError(t("{{label}} mancante.", { label: t(HTTP_SECRET[type]!) }));
      return;
    }
    const cfg = collectConfig();
    if (cfg === null) {
      setError(t("Porta non valida."));
      return;
    }
    setSaving(true);
    setError("");
    try {
      const res = await api.saveConnectionConfig(conn.machine_id, cfg);
      if (!alive.current) return;
      onDone({ host: res.host, mask: res.access_code_masked ?? "" });
    } catch (e) {
      if (!alive.current) return;
      setError(e instanceof Error ? e.message : String(e));
      setSaving(false);
    }
  }

  // Verifica connessione (POST /api/connections/test): senza
  // persistenza, risponde SEMPRE 200 {ok, detail} (ok=false con detail
  // in italiano su timeout/rifiuto); 422 con detail di validazione
  // (tipo non valido / host vuoto / bambu_lan senza access_code).
  // Prima dell'invio si bloccano solo bambu_lan senza codice
  // (pulsante disabilitato + nota) e porta non numerica.
  async function test() {
    if (saving || testing) return;
    const cfg = collectConfig();
    if (cfg === null) {
      setTestError(
        host.trim() === "" ? t("Host mancante.") : t("Porta non valida."),
      );
      return;
    }
    setTesting(true);
    setTestError("");
    setTestResult(null);
    try {
      const res = await api.testConnection(cfg);
      if (!alive.current) return;
      setTestResult(res);
    } catch (e) {
      if (!alive.current) return;
      setTestError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setTesting(false);
    }
  }

  // bambu_lan senza codice: l'engine risponderebbe 422 a ogni test,
  // quindi il pulsante resta disabilitato con la nota che dice
  // cosa inserire.
  const testBlocked = (type === "bambu_lan" || !!HTTP_SECRET[type]) && accessCode.trim() === "";

  return (
    <div className="conn-form">
      {/* Istruzioni guidate passo-passo (contratto 2026-11-01). */}
      <div className="conn-form-guida">
        {conn.requires === "rinkhals" && type === "moonraker" && (
          <p className="conn-requires">{t(RINKHALS_GUIDE)}</p>
        )}
        {type === "moonraker"
          ? t(MOONRAKER_GUIDE)
          : type === "prusalink"
            ? t(PRUSALINK_GUIDE)
            : type === "octoprint"
              ? t(OCTOPRINT_GUIDE)
              : type === "anycubic_lan"
                ? t(ANYCUBIC_GUIDE)
                : t(BAMBU_LAN_GUIDE)}
      </div>
      <label>
        {t("Tipo connessione")}
        <select
          value={type}
          onChange={(e) => {
            const next = e.target.value as FormType;
            setType(next);
            // porta di default del nuovo tipo, se l'utente non l'aveva cambiata
            if (port === DEFAULT_MOONRAKER_PORT || port === DEFAULT_HTTP_PORT || port === "") {
              setPort(next === "moonraker" ? DEFAULT_MOONRAKER_PORT : DEFAULT_HTTP_PORT);
            }
            setTestResult(null);
            setTestError("");
          }}
          disabled={saving || testing}
        >
          <option value="moonraker">{t("Klipper / Moonraker")}</option>
          <option value="bambu_lan">{t("Bambu-LAN")}</option>
          <option value="anycubic_lan">{t("Anycubic LAN (Kobra X)")}</option>
          <option value="prusalink">{t("PrusaLink (Prusa)")}</option>
          <option value="octoprint">OctoPrint</option>
        </select>
      </label>
      <label>
        {t("Host (IP o nome)")}
        <input
          type="text"
          value={host}
          onChange={(e) => setHost(e.target.value)}
          disabled={saving || testing}
          placeholder="192.168.1.50"
        />
      </label>
      {(type === "moonraker" || HTTP_SECRET[type]) && (
        <label>
          {t("Porta")}
          <input
            type="number"
            value={port}
            onChange={(e) => setPort(e.target.value)}
            disabled={saving || testing}
            placeholder={type === "moonraker" ? "7125" : "80"}
          />
        </label>
      )}
      {type === "prusalink" && (
        <label>
          {t("Utente")}
          <input
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            disabled={saving || testing}
            placeholder="maker"
          />
        </label>
      )}
      {HTTP_SECRET[type] && (
        <label>
          {t(HTTP_SECRET[type]!)}
          <input
            type="password"
            value={accessCode}
            onChange={(e) => setAccessCode(e.target.value)}
            disabled={saving || testing}
            placeholder={
              editing && conn.type === type ? t("(lascia vuoto per non cambiare)") : ""
            }
          />
        </label>
      )}
      {type === "bambu_lan" && (
        <>
          <label>
            {t("Numero di serie")}
            <input
              type="text"
              value={uuid}
              onChange={(e) => setUuid(e.target.value)}
              disabled={saving || testing}
              placeholder="es. 0309DA500000001"
            />
          </label>
          <label>
            {t("Access code")}
            <input
              type="text"
              value={accessCode}
              onChange={(e) => setAccessCode(e.target.value)}
              disabled={saving || testing}
              placeholder={
                editing
                  ? t("(lascia vuoto per non cambiare)")
                  : t("access code stampante")
              }
            />
          </label>
        </>
      )}
      {testBlocked && (
        <div className="conn-form-actions">
          <span className="muted">
            {t("Inserisci il codice di accesso per testare la connessione.")}
          </span>
        </div>
      )}
      {testError && (
        <div className="conn-form-actions">
          <span className="error">{testError}</span>
        </div>
      )}
      {testResult && (
        <div className="conn-form-actions">
          {testResult.ok ? (
            <span className="conn-ok">
              {testResult.detail
                ? t("Connessione riuscita — {{detail}}", { detail: testResult.detail })
                : t("Connessione riuscita")}
            </span>
          ) : (
            <span className="error">
              {testResult.detail
                ? t("Connessione non riuscita — {{detail}}", { detail: testResult.detail })
                : t("Connessione non riuscita")}
            </span>
          )}
        </div>
      )}
      <div className="conn-form-actions">
        <button
          className="btn btn-secondary"
          onClick={() => void test()}
          disabled={saving || testing || testBlocked}
        >
          {testing ? t("Verifica in corso…") : t("Prova connessione")}
        </button>
        <button className="btn btn-primary" onClick={() => void save()} disabled={saving || testing}>
          {saving ? t("Salvataggio…") : t("Salva configurazione")}
        </button>
        {editing && (
          <button
            className="btn btn-ghost"
            onClick={onCancel}
            disabled={saving || testing}
          >
            {t("Chiudi")}
          </button>
        )}
      </div>
      {error && (
        <div className="conn-form-actions">
          <span className="error">{error}</span>
        </div>
      )}
    </div>
  );
}