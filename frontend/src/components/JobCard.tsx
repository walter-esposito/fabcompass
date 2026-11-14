import type { CSSProperties, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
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

// Blocco "Scheda del lavoro": la fonte progetto varia per pagina (ImportPage:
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
function supportsText(o: JobProcessOverrides, t: TFunction): string {
  const mode: SupportsMode | null =
    o.supports ??
    (o.enable_support === undefined || o.enable_support === null
      ? null
      : o.enable_support
        ? "on"
        : "off");
  if (mode === null) return t("n/d");
  const base =
    mode === "auto"
      ? t("auto (default stampante)")
      : mode === "on"
        ? t("attivati")
        : t("disattivati");
  if (mode === "on" && o.support_type) {
    return `${base} (${o.support_type === "tree" ? t("ad albero") : t("normali")})`;
  }
  return base;
}

// Badge stato job (draft/ready/sent/running/done/failed) col colore
// semantico: failed/error = .badge-no, done/ready = .badge-ok,
// sent/running = .badge-warn, resto (draft) = .badge-muted.
function statusBadgeClass(status: string): string {
  if (status === "failed" || status === "error") return "badge-no";
  if (status === "done" || status === "ready") return "badge-ok";
  if (status === "running" || status === "sent") return "badge-warn";
  return "badge-muted";
}

// Layout card (design system): riga titolo con badge a destra, griglia
// meta 13px (label 13px/500 muted), sezioni separate con spacing 16px.
const titleRow: CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  gap: 12,
  flexWrap: "wrap",
  marginBottom: 12,
};
const badgeRow: CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: 6,
  flexWrap: "wrap",
};
const metaGrid: CSSProperties = {
  display: "grid",
  gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
  gap: 12,
};
const metaLabel: CSSProperties = {
  fontSize: 13,
  fontWeight: 500,
  color: "var(--muted)",
  marginBottom: 4,
};
const section: CSSProperties = {
  marginTop: 16,
  paddingTop: 16,
  borderTop: "1px solid var(--border)",
};

interface JobCardProps {
  job: JobCardJob;
  preview: Preview | null;
  gcode: string;
  onRefreshGcode: () => Promise<void> | void;
  // null = niente blocco fonte progetto (pagine senza fonte).
  source?: JobCardSource | null;
}

export default function JobCard({
  job,
  preview,
  gcode,
  onRefreshGcode,
  source,
}: JobCardProps) {
  const { t } = useTranslation();
  // ToolpathViewer accetta solo "cnc" | "laser": il FDM usa la modalita'
  // "cnc" (stessa mappatura rapid/lavoro di FdmPage).
  const viewerMode: "cnc" | "laser" = job.process === "laser" ? "laser" : "cnc";
  const licenseIsNc = (source?.license ?? "").toUpperCase().includes("NC");
  const ov = job.process_overrides;
  const showSupports =
    ov !== undefined &&
    ov !== null &&
    (ov.supports !== undefined || ov.enable_support !== undefined);

  return (
    <>
      {/* Card job: riga titolo + badge processo/stato a destra, meta
          13px, fonte progetto, istruzioni e allegati in un solo panel. */}
      <div className="panel">
        <div style={titleRow}>
          <h3 style={{ margin: 0 }}>{t("Scheda del lavoro")}</h3>
          <div style={badgeRow}>
            <span className={`badge badge-${job.process}`}>{job.process}</span>
            <span className={`badge ${statusBadgeClass(job.status)}`}>{job.status}</span>
          </div>
        </div>

        {source && (
          <div className="source-block">
            {source.head}
            {source.url ? (
              <a href={source.url} target="_blank" rel="noreferrer">
                {source.url}
              </a>
            ) : null}
            {source.author ? (
              <div className="muted">{t("Autore: {{author}}", { author: source.author })}</div>
            ) : null}
            {source.license ? (
              <span
                className={`badge-license${licenseIsNc ? " badge-license-nc" : ""}`}
              >
                {source.license}
                {licenseIsNc ? t(" — uso non commerciale") : ""}
              </span>
            ) : null}
            {source.tags && source.tags.length > 0 && (
              <div>
                {source.tags.map((tag) => (
                  <span key={tag} className="chip">
                    {tag}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        <div style={{ marginTop: 12 }}>
          <div style={metaGrid}>
            <div>
              <div style={metaLabel}>{t("Supporti")}</div>
              {showSupports && ov ? (
                <span>{supportsText(ov, t)}</span>
              ) : (
                <span className="muted">{t("n/d")}</span>
              )}
            </div>
            <div>
              <div style={metaLabel}>{t("Dimensioni")}</div>
              {job.dimensions ? (
                <div className="dims">
                  <span className="dims-value">
                    {job.dimensions.width_mm} × {job.dimensions.depth_mm} ×{" "}
                    {job.dimensions.height_mm} mm
                  </span>
                  {job.dimensions.fits_bed ? (
                    <span className="dims-ok" style={{ color: "var(--ok)" }}>
                      {t("✓ entro bed ({{x}}×{{y}}×{{z}})", {
                        x: job.dimensions.bed.x,
                        y: job.dimensions.bed.y,
                        z: job.dimensions.bed.z,
                      })}
                    </span>
                  ) : (
                    <span className="dims-bad" style={{ color: "var(--err)" }}>
                      {t("✗ FUORI bed ({{x}}×{{y}}×{{z}})", {
                        x: job.dimensions.bed.x,
                        y: job.dimensions.bed.y,
                        z: job.dimensions.bed.z,
                      })}
                    </span>
                  )}
                </div>
              ) : (
                <span className="muted">{t("n/d")}</span>
              )}
            </div>
            <div>
              <div style={metaLabel}>{t("Utensili")}</div>
              {job.tools && job.tools.length > 0 ? (
                <div>
                  {job.tools.map((tool) => (
                    <span key={tool} className="chip">
                      {tool}
                    </span>
                  ))}
                </div>
              ) : (
                <span className="muted">{t("n/d")}</span>
              )}
            </div>
          </div>
        </div>

        <div style={section}>
          <div style={metaLabel}>{t("Istruzioni e finitura")}</div>
          <div className="note-label muted">{t("Istruzioni")}</div>
          {job.notes?.instructions ? (
            <pre className="note-block">{job.notes.instructions}</pre>
          ) : (
            <span className="muted">—</span>
          )}
          <div className="note-label muted">{t("Finitura")}</div>
          {job.notes?.finishing ? (
            <pre className="note-block">{job.notes.finishing}</pre>
          ) : (
            <span className="muted">—</span>
          )}
        </div>

        {job.attachments && job.attachments.length > 0 && (
          <div style={section}>
            <div style={metaLabel}>{t("Allegati")}</div>
            <ul className="attachments">
              {job.attachments.map((a) => (
                <li key={a.index}>
                  <span className="file-name" title={a.name}>
                    {a.name}
                  </span>
                  <span className="file-meta">{fmtSize(a.size)}</span>
                  <a href={api.attachmentUrl(job.id, a.index)} download>
                    {t("Scarica")}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {preview && gcode !== "" && (
        <div className="grid2">
          <div className="panel">
            <h3>
              {t("Preview 3D")}{" "}
              <span className="muted">
                {t("{{min}} min stimati · stato {{status}}", {
                  min: preview.est_time_min ?? 0,
                  status: job.status,
                })}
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
                  ? t("laser acceso")
                  : job.process === "fdm"
                    ? t("estrusione")
                    : t("taglio")}
              </span>
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-rapid" />
                {job.process === "fdm" ? t("travel") : t("a vuoto")}
              </span>
            </div>
          </div>
          <div className="panel">
            <h3>
              {t("G-code")}
              <button className="btn btn-ghost" onClick={onRefreshGcode}>
                {t("refresh")}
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