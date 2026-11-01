import { useEffect, useState, type ReactNode } from "react";
import type { Process } from "../types";
import SendPanel from "./SendPanel";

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
  title: string;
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

// Riquadro "Perche'?" richiudibile: la spiegazione c'e' ma non ingombra.
export function Why({ children }: { children: ReactNode }) {
  return (
    <details className="guided-why">
      <summary>Perché?</summary>
      <div>{children}</div>
    </details>
  );
}

export function WarningList({ warnings }: { warnings?: string[] | null }) {
  if (!warnings || warnings.length === 0) {
    return <div className="conn-ok">Nessun problema rilevato nel percorso.</div>;
  }
  return (
    <div className="guided-warnings">
      <strong>Da controllare prima di lavorare:</strong>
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
            {label}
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
}: {
  process: Process;
  machineId: string;
  jobId: string;
  gcode: string;
  filename: string;
  checklist: string[];
}) {
  const [ready, setReady] = useState(false);
  return (
    <div className="panel guided-step">
      <h3>
        <span className="guided-n">✓</span> Prima di avviare
      </h3>
      <div className="guided-help">
        Puoi scaricare il file e caricarlo sulla macchina (chiavetta USB, scheda SD o
        app del produttore), oppure inviarlo da qui. Spunta tutte le voci per
        sbloccare l'invio.
      </div>
      <div className="conn-actions">
        <button onClick={() => downloadText(gcode, filename)} disabled={!gcode}>
          Scarica {filename}
        </button>
      </div>
      <Checklist items={checklist} onComplete={setReady} />
      {ready ? (
        <SendPanel process={process} machineId={machineId} jobId={jobId} />
      ) : (
        <div className="muted">Completa la checklist per inviare alla macchina.</div>
      )}
    </div>
  );
}

export function baseName(fileName: string): string {
  return fileName.replace(/\.[^.]+$/, "") || "lavoro";
}
