import { useEffect, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import type { Process, SiteFileMeta } from "../types";
import SendPanel, { SendStagesWaiting, type SendStages } from "./SendPanel";
import XToolSetup from "./XToolSetup";
import GrblSetup from "./GrblSetup";
import JobFeedback from "./JobFeedback";
import ReadinessPanel from "./Readiness";
import HandoffPanel from "./HandoffPanel";

// File in arrivo da un'altra pagina (es. "Apri nella CNC" dalla Cerca):
// passato nello state della navigazione. Letto una volta sola e poi
// rimosso dallo state, cosi' un refresh non lo ripropone.
export interface IncomingFile {
  file: File;
  meta?: SiteFileMeta;
}

export function useIncomingFile(onFile: (incoming: IncomingFile) => void) {
  const location = useLocation();
  const navigate = useNavigate();
  useEffect(() => {
    const state = location.state as { incoming?: IncomingFile } | null;
    if (state?.incoming?.file) {
      onFile(state.incoming);
      navigate(location.pathname, { replace: true, state: null });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state]);
}

// Provenienza del file aperto da Cerca: titolo, autore, licenza, link.
export function SourceBanner({ meta, fileName }: { meta: SiteFileMeta; fileName: string }) {
  const { t } = useTranslation();
  return (
    <div className="guided-source">
      <div>
        <strong>{meta.title || fileName}</strong>
        {meta.author ? (
          <span className="muted"> {t("di {{author}}", { author: meta.author })}</span>
        ) : null}
      </div>
      <div className="muted">
        {t("File: {{file}} · da {{source}}", { file: fileName, source: meta.source })}
        {meta.license
          ? ` · ${t("licenza: {{lic}}", { lic: meta.license })}`
          : ` · ${t("licenza non indicata: verificala sul sito")}`}
        {meta.url ? (
          <>
            {" · "}
            <a href={meta.url} target="_blank" rel="noreferrer">
              {t("pagina del progetto")}
            </a>
          </>
        ) : null}
      </div>
    </div>
  );
}

// Mattoni comuni delle pagine guidate (CNC / Laser / FDM): pensati per
// chi conosce un processo ma non l'altro (es. pratico di stampa 3D ma
// nuovo alla CNC). Ogni passo dice COSA fare e PERCHE'; il risultato
// mostra gli avvisi dell'engine e una checklist di sicurezza da spuntare
// prima di poter inviare alla macchina.

export function Step({
  n,
  title,
  help,
  children,
}: {
  n: number;
  title: ReactNode;
  help?: ReactNode;
  children: ReactNode;
}) {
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

// Passo "Cosa vuoi fare" delle idee (FDM / Laser / CNC, feedback di un
// collega 2026-11-23): scelta l'idea il passo si richiude in una riga con
// il nome e "Cambia", cosi' le impostazioni salgono accanto all'anteprima
// e si vede subito l'effetto senza scorrere su e giu'.
export function KindStep({
  n,
  open,
  label,
  desc,
  onReopen,
  children,
}: {
  n: number;
  open: boolean;
  label?: string;
  desc?: string;
  onReopen: () => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  if (!open && label) {
    return (
      <div className="panel guided-step kind-chosen">
        <div className="kind-chosen-row">
          <h3>
            <span className="guided-n">{n}</span> {label}
          </h3>
          <button type="button" className="kind-change" onClick={onReopen}>
            {t("Cambia idea")}
          </button>
        </div>
        {desc && <div className="muted small">{desc}</div>}
      </div>
    );
  }
  return (
    <Step n={n} title={t("Cosa vuoi fare")}>
      {children}
      {desc && <div className="muted small">{desc}</div>}
    </Step>
  );
}

// Riquadro "Perche'?" richiudibile: la spiegazione c'e' ma non ingombra.
export function Why({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <details className="guided-why">
      <summary style={{ color: "var(--muted)" }}>{t("Perché?")}</summary>
      <div>{children}</div>
    </details>
  );
}

export function WarningList({ warnings }: { warnings?: string[] | null }) {
  const { t } = useTranslation();
  if (!warnings || warnings.length === 0) {
    return <div className="status-ok">{t("Nessun problema rilevato nel percorso.")}</div>;
  }
  return (
    <div className="status-warn">
      <strong>{t("Da controllare prima di lavorare:")}</strong>
      <ul>
        {warnings.map((w) => (
          <li key={w}>{w}</li>
        ))}
      </ul>
    </div>
  );
}

// Checklist pre-lavorazione: l'invio reale si sblocca solo con tutte le
// voci spuntate (il download del G-code resta sempre possibile).
export function Checklist({
  items,
  onComplete,
}: {
  items: string[];
  onComplete: (done: boolean) => void;
}) {
  const [checked, setChecked] = useState<boolean[]>(() => items.map(() => false));
  const key = items.join("|");
  useEffect(() => {
    setChecked(items.map(() => false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  useEffect(() => {
    onComplete(checked.length > 0 && checked.every(Boolean));
  }, [checked, onComplete]);
  return (
    <ul className="guided-checklist">
      {items.map((label, i) => (
        <li key={label}>
          <label>
            <input
              type="checkbox"
              checked={checked[i] ?? false}
              onChange={(e) =>
                setChecked((cur) => cur.map((v, j) => (j === i ? e.target.checked : v)))
              }
            />
            <span style={{ flex: 1 }}>{label}</span>
            {checked[i] ? (
              <span style={{ color: "var(--ok)", fontWeight: 700 }}>✓</span>
            ) : null}
          </label>
        </li>
      ))}
    </ul>
  );
}

export function downloadText(text: string, filename: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

// Passo finale comune: scarica il file (per chi lo porta in macchina con
// chiavetta/SD) oppure checklist + invio diretto.
export function RunPanel({
  process,
  machineId,
  jobId,
  gcode,
  filename,
  checklist,
  handoffApp,
  n,
  hideDownload = false,
  stages,
}: {
  process: Process;
  machineId: string;
  jobId: string;
  gcode: string;
  filename: string;
  checklist: string[];
  // stampante senza invio da FabCompass: nome dello slicer del produttore
  handoffApp?: string;
  // numero del passo (default ✓) e Scarica già mostrato altrove (piatto, 2026-12-07)
  n?: number;
  hideDownload?: boolean;
  // bobine/avvio e "durante la stampa" in due passi a parte (piatto)
  stages?: SendStages;
}) {
  const { t } = useTranslation();
  const [ready, setReady] = useState(false);
  return (
    <div className="panel guided-step">
      <h3>
        <span className="guided-n">{n ?? "✓"}</span> {process === "fdm" ? t("Prima di avviare la stampa") : t("Prima di avviare il lavoro")}
      </h3>
      <div className="guided-help">
        {hideDownload
          ? t("Spunta tutte le voci per sbloccare l'invio alla stampante.")
          : t("Puoi scaricare il file e caricarlo sulla macchina (chiavetta USB, scheda SD o app del produttore), oppure inviarlo da qui. Spunta tutte le voci per sbloccare l'invio.")}
      </div>
      {!hideDownload && <div className="conn-actions">
        <button
          className="btn btn-secondary"
          onClick={() => downloadText(gcode, filename)}
          disabled={!gcode}
        >
          {process === "fdm"
            ? t("Scarica il file per la stampante ({{file}}.gcode)", { file: filename.replace(/\.gcode$/, "") })
            : t("Scarica {{file}}", { file: filename })}
        </button>
      </div>}
      {process === "laser" && <XToolSetup machineId={machineId} />}
      {process !== "fdm" && <GrblSetup machineId={machineId} compact />}
      <ReadinessPanel machineId={machineId} />
      <Checklist items={checklist} onComplete={setReady} />
      {ready && handoffApp ? (
        <HandoffPanel jobId={jobId} app={handoffApp} />
      ) : ready ? (
        <SendPanel process={process} machineId={machineId} jobId={jobId} stages={stages} />
      ) : (
        <div className="muted">{process === "fdm"
            ? t("Completa la checklist per inviare alla stampante.")
            : t("Completa la checklist per inviare alla macchina.")}</div>
      )}
      {stages && !ready && !handoffApp && process === "fdm" && <SendStagesWaiting stages={stages} />}
      {jobId && <JobFeedback process={process} machineId={machineId} jobId={jobId} what={baseName(filename)} />}
    </div>
  );
}

export function baseName(fileName: string): string {
  return fileName.replace(/\.[^.]+$/, "") || "lavoro";
}