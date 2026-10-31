import type { ReactNode } from "react";
import { api } from "../api/client";
import type {
  JobAttachment,
  JobDimensions,
  JobNotes,
  JobProcessOverrides,
  Preview,
  Process,
  SupportsMode,
} from "../types";
import ToolpathViewer from "../features/cnc/ToolpathViewer";
import SendPanel from "./SendPanel";

// Dimensione file in KB/MB (lista allegati).
function fmtSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

// Job strutturale: shape comune di ImportJob/SiteJob/FdmJob (Job base
// con status esteso) meno i campi che la card non mostra.
export interface JobCardJob {
  id: string;
  process: Process;
  machine_id: string;
  status: string;
  dimensions?: JobDimensions | null;
  tools?: string[] | null;
  notes?: JobNotes | null;
  attachments?: JobAttachment[] | null;
  process_overrides?: JobProcessOverrides | null;
}

// Blocco "Scheda job": la fonte progetto varia per pagina (ImportPage:
// job.source; SitesPage: detail con badge per-source) -> la head
// (badge + titolo) viene passata come ReactNode; url/autore/licenza/
// tag si rendono qui.
export interface JobCardSource {
  head?: ReactNode;
  url?: string | null;
  author?: string | null;
  license?: string | null;
  tags?: string[];
}

// Riga "Supporti": la scelta persistita dallo job (process_overrides,
// mandata alla creazione dall'engine).
function supportsText(o: JobProcessOverrides): string {
  const mode: SupportsMode | null =
    o.supports ??
    (o.enable_support === undefined || o.enable_support === null
      ? null
      : o.enable_support
        ? "on"
        : "off");
  if (mode === null) return "n/d";
  const base =
    mode === "auto"
      ? "auto (default stampante)"
      : mode === "on"
        ? "attivati"
        : "disattivati";
  if (mode === "on" && o.support_type) {
    return `${base} (${o.support_type === "tree" ? "ad albero" : "normali"})`;
  }
  return base;
}

interface JobCardProps {
  job: JobCardJob;
  preview: Preview | null;
  gcode: string;
  onRefreshGcode: () => Promise<void> | void;
  // null = niente pannello "Scheda job" (pagine senza fonte).
  source?: JobCardSource | null;
}

export default function JobCard({
  job,
  preview,
  gcode,
  onRefreshGcode,
  source,
}: JobCardProps) {
  // ToolpathViewer accetta solo "cnc" | "laser": il FDM usa la modalita'
  // "cnc" (stessa mappatura rapid/lavoro di FdmPage).
  const viewerMode: "cnc" | "laser" =
    job.process === "laser" ? "laser" : "cnc";
  const licenseIsNc = (source?.license ?? "").toUpperCase().includes("NC");
  const ov = job.process_overrides;
  const showSupports =
    ov !== undefined &&
    ov !== null &&
    (ov.supports !== undefined || ov.enable_support !== undefined);

  return (
    <>
      {source && (
        <div className="panel">
          <h3>Scheda job</h3>
          <div className="source-block">
            {source.head}
            {source.url ? (
              <a href={source.url} target="_blank" rel="noreferrer">
                {source.url}
              </a>
            ) : null}
            {source.author ? (
              <div className="muted">Autore: {source.author}</div>
            ) : null}
            {source.license ? (
              <span
                className={`badge-license${
                  licenseIsNc ? " badge-license-nc" : ""
                }`}
              >
                {source.license}
                {licenseIsNc ? " — uso non commerciale" : ""}
              </span>
            ) : null}
            {source.tags && source.tags.length > 0 && (
              <div>
                {source.tags.map((t) => (
                  <span key={t} className="chip">
                    {t}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {showSupports && ov && (
        <div className="panel">
          <h3>Supporti</h3>
          <span className="muted">{supportsText(ov)}</span>
        </div>
      )}

      <div className="panel">
        <h3>Dimensioni</h3>
        {job.dimensions ? (
          <div className="dims">
            <span className="dims-value">
              {job.dimensions.width_mm} × {job.dimensions.depth_mm} ×{" "}
              {job.dimensions.height_mm} mm
            </span>
            {job.dimensions.fits_bed ? (
              <span className="dims-ok">
                ✓ entro bed ({job.dimensions.bed.x}×{job.dimensions.bed.y}
                ×{job.dimensions.bed.z})
              </span>
            ) : (
              <span className="dims-bad">
                ✗ FUORI bed ({job.dimensions.bed.x}×{job.dimensions.bed.y}
                ×{job.dimensions.bed.z})
              </span>
            )}
          </div>
        ) : (
          <span className="muted">n/d</span>
        )}
      </div>

      <div className="panel">
        <h3>Utensili</h3>
        {job.tools && job.tools.length > 0 ? (
          <div>
            {job.tools.map((t) => (
              <span key={t} className="chip">
                {t}
              </span>
            ))}
          </div>
        ) : (
          <span className="muted">n/d</span>
        )}
      </div>

      <div className="panel">
        <h3>Istruzioni e finitura</h3>
        <div className="note-label muted">Istruzioni</div>
        {job.notes?.instructions ? (
          <pre className="note-block">{job.notes.instructions}</pre>
        ) : (
          <span className="muted">—</span>
        )}
        <div className="note-label muted">Finitura</div>
        {job.notes?.finishing ? (
          <pre className="note-block">{job.notes.finishing}</pre>
        ) : (
          <span className="muted">—</span>
        )}
      </div>

      {job.attachments && job.attachments.length > 0 && (
        <div className="panel">
          <h3>Allegati</h3>
          <ul className="attachments">
            {job.attachments.map((a) => (
              <li key={a.index}>
                <span className="file-name" title={a.name}>
                  {a.name}
                </span>
                <span className="file-meta">{fmtSize(a.size)}</span>
                <a href={api.attachmentUrl(job.id, a.index)} download>
                  Scarica
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}

      {preview && gcode !== "" && (
        <div className="grid2">
          <div className="panel">
            <h3>
              Preview 3D{" "}
              <span className="muted">
                {preview.est_time_min ?? 0} min stimati · stato {job.status}
              </span>
            </h3>
            <ToolpathViewer preview={preview} mode={viewerMode} />
            <div className="legend">
              <span className="legend-item">
                <span
                  className={`legend-swatch ${
                    job.process === "laser"
                      ? "legend-swatch-laser-on"
                      : "legend-swatch-cut"
                  }`}
                />
                {job.process === "laser"
                  ? "laser acceso"
                  : job.process === "fdm"
                    ? "estrusione"
                    : "taglio"}
              </span>
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-rapid" />
                {job.process === "fdm" ? "travel" : "a vuoto"}
              </span>
            </div>
          </div>
          <div className="panel">
            <h3>
              G-code
              <button className="mini" onClick={onRefreshGcode}>
                refresh
              </button>
            </h3>
            <pre className="gcode">{gcode}</pre>
          </div>
        </div>
      )}

      <SendPanel
        process={job.process}
        machineId={job.machine_id}
        jobId={job.id}
      />
    </>
  );
}