import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { Process, PrinterStatus } from "../types";
import ConnectionBadge from "../features/connections/ConnectionBadge";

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

  const sendLines = sendResult ? extractLines(sendResult) : null;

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
          dry run (solo conteggio righe, nessuna trasmissione)
        </label>
        <button onClick={send} disabled={sending}>
          {sending ? "Invio…" : "Invia alla macchina"}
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
              : "OK"}
          </div>
          <pre className="gcode">{JSON.stringify(sendResult, null, 2)}</pre>
        </div>
      )}
    </div>
  );
}