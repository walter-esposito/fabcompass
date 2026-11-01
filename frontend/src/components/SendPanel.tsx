import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { Process, PrinterStatus } from "../types";
import ConnectionBadge from "../features/connections/ConnectionBadge";
import { CameraView } from "../features/connections/ConnectionsPanel";

type Spool = { slot: number | null; label: string; type: string; color: string | null; external: boolean };

// Conteggio righe nel risultato di un invio (utile in dry run): i
// campi possibili nell'engine si provano in ordine.
function extractLines(data: Record<string, unknown>): number | null {
  for (const key of ["lines", "line_count", "lines_count"]) {
    const v = data[key];
    if (typeof v === "number") return v;
  }
  return null;
}

// Pannello "Invio alla macchina" (condiviso dalla card job di
// ImportPage/SitesPage): checkbox dry run (default on) + invio +
// esito (OK con conteggio righe in dry run, oppure la JSON completa
// della risposta). Stato interno: la card job e' key={job.id}, quindi
// un job nuovo riparte da zero.
interface SendPanelProps {
  process: Process;
  machineId: string;
  jobId: string;
}

export default function SendPanel({
  process,
  machineId,
  jobId,
}: SendPanelProps) {
  const [sending, setSending] = useState(false);
  const [dryRun, setDryRun] = useState(true);
  const [sendResult, setSendResult] =
    useState<Record<string, unknown> | null>(null);
  const [sendError, setSendError] = useState("");
  // Stampa via rete (fdm): dopo il caricamento il file e' sulla
  // stampante; l'avvio e' un passo separato e confermato.
  const [starting, setStarting] = useState(false);
  const [startMsg, setStartMsg] = useState<{ ok: boolean; text: string } | null>(null);
  // Bobine della stampante (Bambu: AMS + supporto esterno) e scelta.
  const [spools, setSpools] = useState<Spool[]>([]);
  const [spool, setSpool] = useState<string>("");
  const [cameraOpen, setCameraOpen] = useState(false);

  // Guardia unmount: blocca gli update di stato dopo che il pannello
  // e' stato abbandonato (la card cambia/rimonta).
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  // Stato live stampante (solo macchine FDM, wave 6-2): poll
  // /api/printers/{id}/status ogni 5 s per il ConnectionBadge; un
  // errore (non configurata/offline) lascia il badge su "—" senza
  // messaggi di errore nel pannello di invio.
  const [printerStatus, setPrinterStatus] =
    useState<PrinterStatus | null>(null);
  useEffect(() => {
    if (process !== "fdm") {
      setPrinterStatus(null);
      return;
    }
    let cancelled = false;
    const load = async () => {
      try {
        const s = await api.printerStatus(machineId);
        if (!cancelled && alive.current) setPrinterStatus(s);
      } catch {
        /* non bloccante: la badge resta "—" */
      }
    };
    void load();
    const id = window.setInterval(() => void load(), 5000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [process, machineId]);

  async function send() {
    if (sending) return;
    setSending(true);
    setSendResult(null);
    setSendError("");
    setStartMsg(null);
    try {
      const data = await api.sendJob(process, machineId, jobId, dryRun);
      if (!alive.current) return;
      setSendResult(data);
    } catch (e) {
      if (!alive.current) return;
      setSendError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setSending(false);
    }
  }

  async function startPrint(remote: string) {
    if (starting) return;
    if (
      !window.confirm(
        `Avviare la stampa di "${remote}"?

Prima controlla che il piatto sia pulito e vuoto e che il filamento giusto sia caricato.`,
      )
    )
      return;
    setStarting(true);
    setStartMsg(null);
    try {
      const chosen = spools.find((s) => String(s.slot) === spool);
      await api.printerStart(machineId, remote, chosen ? chosen.slot ?? -1 : undefined);
      if (alive.current) {
        setStartMsg({ ok: true, text: "Stampa avviata: la stampante si scalda e prepara il piatto (qualche minuto), poi parte. Guarda il primo strato qui sotto." });
        setCameraOpen(true);
      }
    } catch (e) {
      if (alive.current) setStartMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      if (alive.current) setStarting(false);
    }
  }

  const sendLines = sendResult ? extractLines(sendResult) : null;
  const remoteName =
    sendResult && sendResult.can_start === true && typeof sendResult.remote_name === "string"
      ? sendResult.remote_name
      : null;
  const sendMessage = sendResult && typeof sendResult.message === "string" ? sendResult.message : null;

  // Dopo il caricamento: bobine disponibili per scegliere da quale stampare.
  useEffect(() => {
    if (!remoteName) return;
    let cancelled = false;
    api
      .printerFilaments(machineId)
      .then((r) => {
        if (cancelled || !alive.current) return;
        setSpools(r.filaments);
        const first = r.filaments.find((s) => !s.external) ?? r.filaments[0];
        setSpool(first ? String(first.slot) : "");
      })
      .catch(() => {
        /* stampante che non riporta le bobine: si avvia senza scelta */
      });
    return () => {
      cancelled = true;
    };
  }, [remoteName, machineId]);

  return (
    <div className="panel">
      <h3>Invio alla macchina</h3>
      {process === "fdm" && (
        <div className="send-badge">
          <span className="muted">Stampante:</span>{" "}
          <ConnectionBadge status={printerStatus} />
        </div>
      )}
      <div className="send-row">
        <label className="send-check">
          <input
            type="checkbox"
            checked={dryRun}
            onChange={(e) => setDryRun(e.target.checked)}
          />
          {process === "fdm"
            ? "solo prova (non invia niente alla stampante)"
            : "dry run (solo conteggio righe, nessuna trasmissione)"}
        </label>
        <button onClick={send} disabled={sending}>
          {sending ? "Invio…" : process === "fdm" ? "Invia alla stampante" : "Invia alla macchina"}
        </button>
      </div>
      {sendError && (
        <div className="send-box send-box-err">
          <div className="error">{sendError}</div>
        </div>
      )}
      {sendResult && (
        <div className="send-box send-box-ok">
          <div className="send-ok">
            {dryRun && sendLines !== null
              ? `OK — ${sendLines} righe (dry run)`
              : sendMessage ?? "OK"}
          </div>
          {remoteName ? (
            <>
              {spools.length > 0 && (
                <div className="spool-pick">
                  <div className="muted">
                    Da quale bobina stampo? Scegli quella con lo stesso materiale del profilo
                    filamento usato per preparare il file.
                  </div>
                  {spools.map((s) => (
                    <label key={String(s.slot)} className="guided-radio">
                      <input
                        type="radio"
                        name={`spool-${jobId}`}
                        checked={spool === String(s.slot)}
                        onChange={() => setSpool(String(s.slot))}
                      />
                      <span className="spool-swatch" style={{ background: s.color ?? "transparent" }} />
                      <span>
                        {s.label} · {s.type}
                      </span>
                    </label>
                  ))}
                </div>
              )}
              <div className="send-row">
                <button onClick={() => void startPrint(remoteName)} disabled={starting}>
                  {starting ? "Avvio…" : "Avvia stampa"}
                </button>
                <span className="muted">File sulla stampante: {remoteName}</span>
              </div>
            </>
          ) : (
            <pre className="gcode">{JSON.stringify(sendResult, null, 2)}</pre>
          )}
          {startMsg && <div className={startMsg.ok ? "conn-ok" : "error"}>{startMsg.text}</div>}
        </div>
      )}
      {process === "fdm" && (
        <div className="send-camera">
          {cameraOpen ? (
            <CameraView machineId={machineId} name={machineId} onClose={() => setCameraOpen(false)} />
          ) : (
            <button className="mini" onClick={() => setCameraOpen(true)}>
              Mostra fotocamera
            </button>
          )}
        </div>
      )}
    </div>
  );
}