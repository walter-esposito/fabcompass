import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { Preview } from "../../types";
import ToolpathViewer, { FDM_TOOL_PALETTE } from "../cnc/ToolpathViewer";
import type { FdmMachine } from "./types";

// Risultato della preparazione FDM (condiviso da Stampa 3D e generatori):
// statistiche oneste + anteprima 3D del percorso + legenda per filamento.
// I colori: quelli del G-code se distinti e visibili sul fondo scuro,
// altrimenti una tavolozza (il profilo spesso li mette tutti bianchi).

const AUX_SWATCH = "#7c8796";

export function toolIndexOf(tool: string): number {
  const n = parseInt(tool.replace(/^T/i, ""), 10);
  return Number.isFinite(n) && n >= 0 ? n : 0;
}

// Colore leggibile sul fondo scuro del viewer (scarta nero/quasi nero).
function visibleOnDark(hex: string): boolean {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return false;
  const v = parseInt(m[1], 16);
  const lum = 0.2126 * ((v >> 16) & 255) + 0.7152 * ((v >> 8) & 255) + 0.0722 * (v & 255);
  return lum > 60;
}

export default function FdmResultViewer({
  preview,
  jobId,
  machine,
  colorHints,
}: {
  preview: Preview;
  jobId: string;
  machine?: FdmMachine;
  // Colori scelti dall'utente (es. generatori: base, scritte) per T0, T1...
  colorHints?: string[];
}) {
  const { t } = useTranslation();
  const [showTravel, setShowTravel] = useState(false);
  const [fileColors, setFileColors] = useState<Record<number, string>>({});

  useEffect(() => {
    let alive = true;
    setFileColors({});
    api
      .fdmFilaments(jobId)
      .then((f) => {
        if (!alive) return;
        const c: Record<number, string> = {};
        for (const x of f.filaments) if (x.color) c[x.index] = x.color;
        setFileColors(c);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [jobId]);

  const layers = (preview as Preview & { layers?: number[] }).layers;
  const dims = preview.bounds ?? preview.design_size ?? null;
  const tools = useMemo(() => {
    const s = new Set<string>();
    for (const p of preview.paths) if (!p.rapid && !p.aux) s.add(p.tool);
    return [...s].sort((a, b) => toolIndexOf(a) - toolIndexOf(b));
  }, [preview]);
  const hasAux = useMemo(() => preview.paths.some((p) => p.aux), [preview]);
  const toolColors = useMemo(() => {
    const pick = (src: (string | null | undefined)[]) =>
      src.length === tools.length &&
      new Set(src.map((c) => c?.toLowerCase())).size === tools.length &&
      src.every((c) => c && visibleOnDark(c));
    const hints = tools.map((tool) => colorHints?.[toolIndexOf(tool)]);
    const fromFile = tools.map((tool) => fileColors[toolIndexOf(tool)]);
    const chosen = pick(hints) ? hints : pick(fromFile) ? fromFile : null;
    const out: Record<string, string> = {};
    tools.forEach((tool, i) => {
      out[tool] = chosen?.[i] ?? FDM_TOOL_PALETTE[toolIndexOf(tool) % FDM_TOOL_PALETTE.length];
    });
    return out;
  }, [tools, fileColors, colorHints]);

  return (
    <div className="fdm-result">
      <div className="fdm-stats">
        <div className="fdm-stat">
          <span className="muted">{t("Durata stimata")}</span>
          <strong>{preview.est_time_min ? formatMinutes(preview.est_time_min, t) : "—"}</strong>
        </div>
        <div className="fdm-stat">
          <span className="muted" title={t("Numero di strati")}>{t("Strati")}</span>
          <strong>{layers ? layers.length : "—"}</strong>
        </div>
        <div className="fdm-stat">
          <span className="muted" title={t("Misure in piano del pezzo (senza torre di spurgo e linee di pulizia)")}>
            {t("Ingombro alla base")}
          </span>
          <strong>{dims ? t("{{w}} × {{h}} mm", { w: round1(dims.width), h: round1(dims.height) }) : "—"}</strong>
        </div>
        {tools.length > 1 && (
          <div className="fdm-stat">
            <span className="muted">{t("Colori")}</span>
            <strong>{tools.length}</strong>
          </div>
        )}
      </div>
      <ToolpathViewer
        mode="fdm"
        preview={preview}
        bed={machine?.bed}
        toolColors={toolColors}
        showTravel={showTravel}
      />
      <div className="legend">
        {tools.map((tool) => (
          <span className="legend-item" key={tool}>
            <span className="legend-swatch" style={{ background: toolColors[tool] }} />{" "}
            {tools.length > 1 ? t("filamento {{n}}", { n: toolIndexOf(tool) + 1 }) : t("filamento posato")}
          </span>
        ))}
        {hasAux && (
          <span
            className="legend-item"
            title={t("Servono alla stampante (pulizia dell'ugello e cambio colore), si staccano e si buttano: non fanno parte del pezzo.")}
          >
            <span className="legend-swatch" style={{ background: AUX_SWATCH }} /> {t("torre di spurgo e linee di pulizia")}
          </span>
        )}
        <label className="legend-item fdm-travel-toggle">
          <input type="checkbox" checked={showTravel} onChange={(e) => setShowTravel(e.target.checked)} />{" "}
          {t("mostra spostamenti a vuoto")}
        </label>
      </div>
      <p className="muted small">{t("Trascina per ruotare, rotella per lo zoom, tasto destro per spostare la vista.")}</p>
    </div>
  );
}

function round1(v: number): number {
  return Math.round(v * 10) / 10;
}

function formatMinutes(min: number, t: (k: string, o?: Record<string, unknown>) => string): string {
  const m = Math.round(min);
  if (m < 60) return t("{{m}} min", { m: Math.max(1, m) });
  return t("{{h}} h {{m}} min", { h: Math.floor(m / 60), m: m % 60 });
}
