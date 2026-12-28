import { useEffect, useRef, useState, type ReactNode } from "react";
import { ask } from "../ask";
import { createPortal } from "react-dom";
import GrblLive from "./GrblLive";
import { useTranslation } from "react-i18next";
import { api } from "../api/client";
import type { Process, PrinterStatus } from "../types";
import ConnectionBadge from "../features/connections/ConnectionBadge";
import { CameraView } from "../features/connections/ConnectionsPanel";
import SpoolDeduct from "./SpoolDeduct";
import PrestartChoice from "./PrestartChoice";
import TimelapsePanel from "../features/connections/TimelapsePanel";
import SpoolMapping, {
  assignmentProblems,
  suggestAssignment,
  toMapping,
  type Assignment,
  type FileFilament,
  type Spool,
} from "../features/fdm/SpoolMapping";

// Conteggio righe nel risultato di un invio (utile in dry run): i
// campi possibili nell'engine si provano in ordine.
function extractLines(data: Record<string, unknown>): number | null {
  for (const key of ["lines", "line_count", "lines_count"]) {
    const v = data[key];
    if (typeof v === "number") return v;
  }
  return null;
}

const TL_KEY = "orcaforge.fdm.timelapse";
const TL_CHOICES: [number, string][] = [
  [0, "No"],
  [10, "Una foto ogni 10 s"],
  [30, "Ogni 30 s"],
];

// Pannello "Invio alla macchina" (condiviso dalla card job di
// ImportPage/SitesPage): checkbox dry run (default on) + invio +
// esito (OK con conteggio righe in dry run, oppure la JSON completa
// della risposta). Stato interno: la card job e' key={job.id}, quindi
// un job nuovo riparte da zero.
interface SendPanelProps {
  process: Process;
  machineId: string;
  jobId: string;
  // Piatto (2026-12-07): bobine/timelapse/avvio e "durante la stampa"
  // vanno in due passi a parte (n e n+1) nei contenitori indicati.
  stages?: SendStages;
}

export interface SendStages {
  start: HTMLElement | null;
  live: HTMLElement | null;
  n: number;
}

// Pausa / Riprendi / Ferma subito dopo l'avvio: chi ha mandato il file
// sbagliato deve poter fermare la stampa da qui, senza cercare la
// pagina delle connessioni. "Ferma" resta attivo anche finche' la
// stampante non riporta ancora "in stampa" (riscaldamento).
function PrintControls({ machineId, status }: { machineId: string; status: PrinterStatus | null }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState<"pause" | "resume" | "cancel" | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const st = status?.state ?? null;
  const stopped = st === "cancelling" || (msg?.ok === true && busy === null && st !== "printing" && st !== "paused");

  async function run(kind: "pause" | "resume" | "cancel") {
    if (busy) return;
    if (
      kind === "cancel" &&
      !(await ask(t("Fermare la stampa?\n\nLa stampa viene annullata e non si può riprendere: la testina si alza e i riscaldatori si spengono.")))
    )
      return;
    setBusy(kind);
    setMsg(null);
    try {
      if (kind === "pause") await api.printerPause(machineId);
      else if (kind === "resume") await api.printerResume(machineId);
      else await api.printerCancel(machineId);
      if (alive.current)
        setMsg({
          ok: true,
          text:
            kind === "cancel"
              ? t("Stampa fermata. Togli dal piatto quello che è stato stampato prima di avviarne un'altra.")
              : kind === "pause"
                ? t("Stampa in pausa.")
                : t("Stampa ripresa."),
        });
    } catch (e) {
      if (alive.current) setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      if (alive.current) setBusy(null);
    }
  }

  return (
    <div className="send-row print-controls" style={{ flexWrap: "wrap", marginTop: 8 }}>
      {st === "paused" ? (
        <button className="btn btn-secondary" disabled={busy !== null} onClick={() => void run("resume")}>
          {busy === "resume" ? t("Riprendi…") : t("Riprendi")}
        </button>
      ) : (
        <button className="btn btn-secondary" disabled={busy !== null || st !== "printing"} onClick={() => void run("pause")}>
          {busy === "pause" ? t("Pausa…") : t("Pausa")}
        </button>
      )}
      <button className="btn btn-danger" disabled={busy !== null || stopped} onClick={() => void run("cancel")}>
        {busy === "cancel" ? t("Fermo…") : t("Ferma la stampa")}
      </button>
      <span className="muted small">
        {t("Hai mandato il file sbagliato o qualcosa non va? Ferma la stampa da qui o dallo schermo della stampante.")}
      </span>
      {msg && <div style={{ width: "100%", color: msg.ok ? "var(--ok)" : "var(--err)" }}>{msg.text}</div>}
    </div>
  );
}

function StageBox({ n, title, help, children }: { n: number; title: string; help?: ReactNode; children?: ReactNode }) {
  return (
    <div className="panel guided-step">
      <h3>
        <span className="guided-n">{n}</span> {title}
      </h3>
      {help && <div className="guided-help">{help}</div>}
      {children}
    </div>
  );
}

// Passi 7 e 8 prima dell'invio: si vede già cosa viene dopo.
export function SendStagesWaiting({ stages }: { stages: SendStages }) {
  const { t } = useTranslation();
  return (
    <>
      {stages.start &&
        createPortal(
          <StageBox n={stages.n} title={t("Bobine, timelapse e avvio")}>
            <div className="muted">{t("Invia il file alla stampante (passo {{n}}): poi qui scegli le bobine, il timelapse e avvii la stampa.", { n: stages.n - 1 })}</div>
          </StageBox>,
          stages.start,
        )}
      {stages.live &&
        createPortal(
          <StageBox n={stages.n + 1} title={t("Durante la stampa")}>
            <div className="muted">{t("Dopo l'avvio qui vedi la fotocamera, il video timelapse e scali il filamento usato dalle bobine.")}</div>
          </StageBox>,
          stages.live,
        )}
    </>
  );
}

export default function SendPanel({
  process,
  machineId,
  jobId,
  stages,
}: SendPanelProps) {
  const { t } = useTranslation();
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
  // Filamenti del file (uno per colore) e abbinamento alle bobine.
  const [fileFilaments, setFileFilaments] = useState<FileFilament[]>([]);
  const [assign, setAssign] = useState<Assignment>({});
  const [cameraOpen, setCameraOpen] = useState(false);
  // Timelapse a richiesta all'avvio (2026-11-23): scelta ricordata.
  const [timelapse, setTimelapse] = useState<number>(() => {
    try {
      return Number(localStorage.getItem(TL_KEY) ?? "0") || 0;
    } catch {
      return 0;
    }
  });
  const [tlMsg, setTlMsg] = useState<{ ok: boolean; text: string } | null>(null);
  function chooseTimelapse(v: number) {
    setTimelapse(v);
    try {
      localStorage.setItem(TL_KEY, String(v));
    } catch {
      /* archivio del browser non disponibile */
    }
  }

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
      !(await ask(
        t('Avviare la stampa di "{{remote}}"?\n\nPrima controlla che il piatto sia pulito e vuoto e che il filamento giusto sia caricato.', { remote }),
      ))
    )
      return;
    setStarting(true);
    setStartMsg(null);
    try {
      await api.printerStart(
        machineId,
        remote,
        spools.length > 0 ? toMapping(fileFilaments, spools, assign) : undefined,
      );
      if (alive.current) {
        setStartMsg({ ok: true, text: t("Stampa avviata: la stampante si scalda e prepara il piatto (qualche minuto), poi parte. Guarda il primo strato qui sotto.") });
        setCameraOpen(true);
      }
      if (timelapse > 0) {
        try {
          await api.timelapseStart(machineId, timelapse);
          if (alive.current) setTlMsg({ ok: true, text: "" });
        } catch (e) {
          if (alive.current)
            setTlMsg({
              ok: false,
              text: t("Stampa avviata, ma il timelapse non parte: {{e}}", { e: e instanceof Error ? e.message : String(e) }),
            });
        }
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
    // senza info dal G-code: un solo filamento di materiale sconosciuto
    const fallback: FileFilament[] = [{ index: 0, type: "", color: null, preset: "", grams: 0, used: true }];
    Promise.all([
      api.printerFilaments(machineId),
      api.fdmFilaments(jobId).then((r) => r.filaments).catch(() => fallback),
    ])
      .then(([r, ff]) => {
        if (cancelled || !alive.current) return;
        const files = ff.some((f) => f.used) ? ff : fallback;
        setSpools(r.filaments);
        setFileFilaments(files);
        setAssign(suggestAssignment(files, r.filaments));
      })
      .catch(() => {
        /* stampante che non riporta le bobine: si avvia senza scelta */
      });
    return () => {
      cancelled = true;
    };
  }, [remoteName, machineId, jobId]);
  const blocked =
    spools.length > 0 && assignmentProblems(fileFilaments, spools, assign, t).blocking.length > 0;

  const split = process === "fdm" && stages ? stages : null;
  const startPart = remoteName ? (
    <>
              {spools.length > 0 && fileFilaments.length > 0 && (
                <SpoolMapping
                  filaments={fileFilaments}
                  spools={spools}
                  assign={assign}
                  onChange={setAssign}
                  name={`spool-${jobId}`}
                />
              )}
              {process === "fdm" && <PrestartChoice machineId={machineId} />}
              <div className="send-row send-timelapse">
                <span className="small">{t("Timelapse")}</span>
                <div className="seg">
                  {TL_CHOICES.map(([v, label]) => (
                    <button key={v} type="button" className={timelapse === v ? "active" : ""} onClick={() => chooseTimelapse(v)}>
                      {t(label)}
                    </button>
                  ))}
                </div>
                <span className="muted small">
                  {timelapse > 0
                    ? t("FabCompass scatta una foto ogni {{s}} s con la fotocamera della stampante e a fine stampa monta il video. Tieni FabCompass aperto.", { s: timelapse })
                    : t("Facoltativo: un video accelerato della stampa.")}
                </span>
              </div>
              <div className="send-row">
                <button
                  className="btn btn-secondary"
                  onClick={() => void startPrint(remoteName)}
                  disabled={starting || blocked}
                >
                  {starting ? t("Avvio…") : t("Avvia stampa")}
                </button>
                <span className="muted">{t("File sulla stampante: {{name}}", { name: remoteName })}</span>
              </div>
    </>
  ) : null;
  const msgsLive = (
    <>
          {startMsg && (
            <div style={{ color: startMsg.ok ? "var(--ok)" : "var(--err)", marginTop: 8 }}>
              {startMsg.text}
            </div>
          )}
          {process === "fdm" && startMsg?.ok && <PrintControls machineId={machineId} status={printerStatus} />}
          {process === "fdm" && startMsg?.ok && tlMsg && !tlMsg.ok && <div className="status-warn">{tlMsg.text}</div>}
          {process === "fdm" && startMsg?.ok && tlMsg?.ok && <TimelapsePanel machineId={machineId} onlyCurrent />}
          {process === "fdm" && startMsg?.ok && (
            <SpoolDeduct filaments={fileFilaments} printerStatus={printerStatus} />
          )}
    </>
  );
  const camera = (
    <>
      {process === "fdm" && (
        <div
          className="send-camera"
          style={{
            background: "var(--panel-2)",
            border: "1px solid var(--border)",
            borderRadius: "var(--radius)",
            padding: 10,
          }}
        >
          {cameraOpen ? (
            <CameraView machineId={machineId} name={machineId} onClose={() => setCameraOpen(false)} />
          ) : (
            <button className="btn btn-ghost" onClick={() => setCameraOpen(true)}>
              {t("Mostra fotocamera")}
            </button>
          )}
        </div>
      )}
    </>
  );

  return (
    <>
    <div className="panel">
      <h3>{t("Invio alla macchina")}</h3>
      {process === "fdm" && (
        <div className="send-badge">
          <span className="muted">{t("Stampante:")}</span>{" "}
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
            ? t("solo prova (non invia niente alla stampante)")
            : t("dry run (solo conteggio righe, nessuna trasmissione)")}
        </label>
        <button
          className="btn btn-primary"
          style={{ marginLeft: "auto" }}
          onClick={send}
          disabled={sending}
        >
          {sending ? t("Invio…") : dryRun ? t("Prova l'invio (nessuna stampa)") : process === "fdm" ? t("Invia alla stampante") : t("Invia alla macchina")}
        </button>
      </div>
      {sendError && (
        <div className="status-err">
          <div style={{ color: "var(--err)" }}>{sendError}</div>
        </div>
      )}
      {sendResult && (
        <div className="status-ok">
          <div style={{ fontWeight: 600, color: "var(--ok)", marginBottom: 8 }}>
            {dryRun && sendLines !== null
              ? t("Prova riuscita: la stampante risponde. Deseleziona «invio di prova» e premi di nuovo per inviare davvero.")
              : sendMessage ?? "OK"}
          </div>
          {sendResult.streaming === true && (process === "laser" || process === "cnc") && (
            <GrblLive machineId={machineId} process={process} />
          )}
          {dryRun && sendLines !== null ? (
            <details>
              <summary>{t("Dettaglio tecnico")}</summary>
              <div className="muted">{t("OK — {{n}} righe (dry run)", { n: sendLines })}</div>
            </details>
          ) : null}
          {remoteName ? (
            split ? (
              <div className="muted">{t("File caricato sulla stampante: continua al passo {{n}}.", { n: split.n })}</div>
            ) : (
              startPart
            )
          ) : (
            <div>
              <div className="muted">{t("Invio eseguito. Non posso avviare la stampa da qui: verifica lo stato direttamente sulla stampante.")}</div>
              <details>
                <summary>{t("Dettaglio tecnico (JSON)")}</summary>
                <pre className="gcode">{JSON.stringify(sendResult, null, 2)}</pre>
              </details>
            </div>
          )}
          {!split && msgsLive}
        </div>
      )}
      {!split && camera}
    </div>
      {split?.start &&
        createPortal(
          <StageBox n={split.n} title={t("Bobine, timelapse e avvio")}>
            {startPart ? (
              <>
                {startPart}
                {startMsg && (
                  <div style={{ color: startMsg.ok ? "var(--ok)" : "var(--err)", marginTop: 8 }}>{startMsg.text}</div>
                )}
                {startMsg?.ok && <PrintControls machineId={machineId} status={printerStatus} />}
              </>
            ) : (
              <div className="muted">{t("Invia il file alla stampante (passo {{n}}): poi qui scegli le bobine, il timelapse e avvii la stampa.", { n: split.n - 1 })}</div>
            )}
          </StageBox>,
          split.start,
        )}
      {split?.live &&
        createPortal(
          <StageBox
            n={split.n + 1}
            title={t("Durante la stampa")}
            help={startMsg?.ok ? undefined : t("Dopo l'avvio qui vedi la fotocamera, il video timelapse e scali il filamento usato dalle bobine.")}
          >
            {startMsg?.ok && tlMsg && !tlMsg.ok && <div className="status-warn">{tlMsg.text}</div>}
            {startMsg?.ok && tlMsg?.ok && <TimelapsePanel machineId={machineId} onlyCurrent />}
            {startMsg?.ok && <SpoolDeduct filaments={fileFilaments} printerStatus={printerStatus} />}
            {camera}
          </StageBox>,
          split.live,
        )}
    </>
  );
}
