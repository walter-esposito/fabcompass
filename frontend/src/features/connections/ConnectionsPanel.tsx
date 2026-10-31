import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type {
  ConnectionConfig,
  ConnectionInfo,
  PrinterStatus,
} from "../../types";
import ConnectionBadge from "./ConnectionBadge";

// Stato live stampanti (wave 6-2): per ogni macchina configurata
// GET /api/printers/{id}/status ogni ~5 s (pattern polling di
// useFdmPolling: intervallo + guardia unmount, StrictMode-safe;
// l'intervallo e' pulito allo unmount).
const STATUS_POLL_MS = 5000;

export default function ConnectionsPanel() {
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
  }, [load]);

  return (
    <div className="panel conn-panel">
      {loading ? (
        <div className="muted">Caricamento connessioni…</div>
      ) : error ? (
        <div className="error">{error}</div>
      ) : connections.length === 0 ? (
        <div className="muted">Nessuna macchina nella lista connessioni.</div>
      ) : (
        connections.map((c) => (
          <ConnectionRow
            key={c.machine_id}
            conn={c}
            onReload={() => void load()}
          />
        ))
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
  const [status, setStatus] = useState<PrinterStatus | null>(null);
  const [statusErr, setStatusErr] = useState("");
  const [busy, setBusy] = useState<"pause" | "resume" | "cancel" | null>(null);
  const [actionErr, setActionErr] = useState("");
  const [savedNote, setSavedNote] = useState<{ host: string; mask: string } | null>(null);
  const [formOpen, setFormOpen] = useState(false);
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
  useEffect(() => {
    if (!conn.configured) {
      setStatus(null);
      setStatusErr("");
      return;
    }
    void loadStatus();
    const id = window.setInterval(() => void loadStatus(), STATUS_POLL_MS);
    return () => window.clearInterval(id);
  }, [loadStatus, conn.configured]);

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

  return (
    <div className="conn-row">
      <div className="conn-row-head">
        <strong>{conn.name}</strong>{" "}
        <span className="badge">{conn.type}</span>{" "}
        {conn.configured ? (
          <span className="badge badge-ok">Configurata</span>
        ) : (
          <span className="badge badge-muted">Non configurata</span>
        )}
      </div>
      {conn.configured && (
        <div className="conn-row-status">
          <ConnectionBadge status={status} />
          <div className="conn-actions">
            <button
              className="mini"
              disabled={st !== "printing" || busy !== null}
              onClick={() => void runAction("pause")}
            >
              {busy === "pause" ? "Pausa…" : "Pausa"}
            </button>
            <button
              className="mini"
              disabled={st !== "paused" || busy !== null}
              onClick={() => void runAction("resume")}
            >
              {busy === "resume" ? "Riprendi…" : "Riprendi"}
            </button>
            <button
              className="mini"
              disabled={(st !== "printing" && st !== "paused") || busy !== null}
              onClick={() => void runAction("cancel")}
            >
              {busy === "cancel" ? "Annulla…" : "Annulla"}
            </button>
          </div>
        </div>
      )}
      {conn.detail && <div className="conn-detail">{conn.detail}</div>}
      {statusErr && <div className="error">{statusErr}</div>}
      {actionErr && <div className="error">{actionErr}</div>}
      {savedNote && (
        <div className="conn-ok">
          Configurazione salvata — host: {savedNote.host}
          {savedNote.mask ? ` · access code: ${savedNote.mask}` : ""}
        </div>
      )}
      {!conn.configured &&
        (formOpen ? (
          <ConfigForm
            conn={conn}
            onDone={({ host, mask }) => {
              setFormOpen(false);
              setSavedNote({ host, mask });
              onReload();
            }}
          />
        ) : (
          <div className="conn-actions">
            <button className="mini" onClick={() => setFormOpen(true)}>
              Configura
            </button>
          </div>
        ))}
    </div>
  );
}

// Form locale di configurazione: tipo (moonraker/bambu_lan) + host,
// port (solo moonraker), uuid + access_code (solo bambu_lan). Salva
// via POST /api/connections/{id}/config; in risposta mostra
// access_code_masked, su errore mostra il detail dell'engine.
function ConfigForm({
  conn,
  onDone,
}: {
  conn: ConnectionInfo;
  onDone: (result: { host: string; mask: string }) => void;
}) {
  const [type, setType] = useState<ConnectionConfig["type"]>("moonraker");
  const [host, setHost] = useState(conn.host ?? "");
  const [port, setPort] = useState("");
  const [uuid, setUuid] = useState("");
  const [accessCode, setAccessCode] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    if (saving) return;
    const trimmedHost = host.trim();
    if (!trimmedHost) {
      setError("Host mancante.");
      return;
    }
    setSaving(true);
    setError("");
    const cfg: ConnectionConfig = { type, host: trimmedHost };
    if (type === "moonraker") {
      if (port.trim() !== "") {
        const p = Number(port);
        if (!Number.isFinite(p)) {
          setError("Porta non valida.");
          setSaving(false);
          return;
        }
        cfg.port = p;
      }
    } else {
      if (uuid.trim() !== "") cfg.uuid = uuid.trim();
      if (accessCode.trim() !== "") cfg.access_code = accessCode.trim();
    }
    try {
      const res = await api.saveConnectionConfig(conn.machine_id, cfg);
      onDone({ host: res.host, mask: res.access_code_masked ?? "" });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setSaving(false);
    }
  }

  return (
    <div className="conn-form">
      <label>
        Tipo connessione
        <select
          value={type}
          onChange={(e) =>
            setType(e.target.value as ConnectionConfig["type"])
          }
          disabled={saving}
        >
          <option value="moonraker">moonraker (Klipper)</option>
          <option value="bambu_lan">bambu_lan (Bambu Labs)</option>
        </select>
      </label>
      <label>
        Host (IP o nome)
        <input
          type="text"
          value={host}
          onChange={(e) => setHost(e.target.value)}
          disabled={saving}
          placeholder="192.168.1.50"
        />
      </label>
      {type === "moonraker" && (
        <label>
          Porta
          <input
            type="number"
            value={port}
            onChange={(e) => setPort(e.target.value)}
            disabled={saving}
            placeholder="7125"
          />
        </label>
      )}
      {type === "bambu_lan" && (
        <>
          <label>
            UUID stampante
            <input
              type="text"
              value={uuid}
              onChange={(e) => setUuid(e.target.value)}
              disabled={saving}
              placeholder="uuid stampante"
            />
          </label>
          <label>
            Access code
            <input
              type="text"
              value={accessCode}
              onChange={(e) => setAccessCode(e.target.value)}
              disabled={saving}
              placeholder="access code stampante"
            />
          </label>
        </>
      )}
      <div className="conn-form-actions">
        <button onClick={() => void save()} disabled={saving}>
          {saving ? "Salvataggio…" : "Salva configurazione"}
        </button>
      </div>
      {error && <div className="error">{error}</div>}
    </div>
  );
}