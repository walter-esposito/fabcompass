import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type FilamentSpool } from "../../api/client";
import type { Preview } from "../../types";
import ToolpathViewer, { FDM_TOOL_PALETTE } from "../cnc/ToolpathViewer";
import type { FdmMachine } from "./types";
import { materialOf } from "./FilamentPicker";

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
  // materiale per cui e' stato preparato il file (profilo filamento)
  const [fileType, setFileType] = useState("");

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
        setFileType(f.filaments[0]?.type ?? "");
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
        {preview.filament_g && preview.filament_g.length > 0 && <FilamentCost grams={preview.filament_g} fileType={fileType} />}
        {tools.length > 1 && (
          <div className="fdm-stat">
            <span className="muted">{t("Colori")}</span>
            <strong>{tools.length}</strong>
          </div>
        )}
      </div>
      <QueueButton jobId={jobId} machineName={machine?.name} />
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


// Filamento e costo (2026-11-21): grammi dallo slicer x prezzo al kg
// (modificabile, ricordato in questo browser).
const PRICE_KEY = "orcaforge.filament.eurkg";

function readPrice(): number {
  try {
    const v = Number(localStorage.getItem(PRICE_KEY));
    return v > 0 ? v : 20;
  } catch {
    return 20;
  }
}

const SPOOL_KEY = "orcaforge.filament.spool";

function FilamentCost({ grams, fileType = "" }: { grams: number[]; fileType?: string }) {
  const { t } = useTranslation();
  const [generic, setPrice] = useState(readPrice);
  const [edit, setEdit] = useState(false);
  // bobine di FabCompass (2026-11-22): prezzo vero e "basta il filamento?"
  const [spools, setSpools] = useState<FilamentSpool[]>([]);
  const [spoolId, setSpoolId] = useState(() => {
    try {
      return localStorage.getItem(SPOOL_KEY) ?? "";
    } catch {
      return "";
    }
  });
  useEffect(() => {
    api
      .spools(false)
      .then((r) => setSpools(r.spools))
      .catch(() => undefined);
  }, []);
  const spool = grams.length === 1 ? spools.find((s) => s.id === spoolId) : undefined;
  const price = spool?.price_per_kg ?? generic;
  const g = grams.reduce((a, b) => a + b, 0);
  const cost = (g / 1000) * price;
  function pick(id: string) {
    setSpoolId(id);
    try {
      localStorage.setItem(SPOOL_KEY, id);
    } catch {
      /* archivio del browser non disponibile */
    }
  }
  function save(v: number) {
    if (v > 0) {
      setPrice(v);
      try {
        localStorage.setItem(PRICE_KEY, String(v));
      } catch {
        /* archivio del browser non disponibile */
      }
    }
  }
  return (
    <div className="fdm-stat">
      <span className="muted" title={grams.length > 1 ? grams.map((x, i) => `${i + 1}: ${x} g`).join(" · ") : undefined}>
        {t("Filamento")}
      </span>
      <strong>
        {t("{{g}} g · circa {{c}} €", { g: g < 10 ? g.toFixed(1) : Math.round(g), c: cost < 1 ? cost.toFixed(2) : cost.toFixed(1) })}
      </strong>
      {grams.length === 1 && spools.length > 0 && (
        <select className="fdm-spool" value={spool ? spoolId : ""} onChange={(e) => pick(e.target.value)}>
          <option value="">{t("Bobina: prezzo generico")}</option>
          {spools.map((s) => (
            <option key={s.id} value={s.id}>
              {[s.material, s.name, s.vendor].filter(Boolean).join(" · ")}
              {s.remaining_g != null ? ` (${Math.round(s.remaining_g)} g)` : ""}
            </option>
          ))}
        </select>
      )}
      {spool && spool.remaining_g != null && spool.remaining_g < g && (
        <span className="status-warn small">
          {t("Sulla bobina restano {{r}} g: non basta, preparane un'altra.", { r: Math.round(spool.remaining_g) })}
        </span>
      )}
      {spool && fileType && materialOf(spool.material) !== "altro" && materialOf(fileType) !== "altro" && materialOf(spool.material) !== materialOf(fileType) && (
        <span className="status-warn small">
          {t("Questa bobina è {{s}}, ma il file è preparato per {{f}}: scegli {{s}} in «Materiale del filamento» e rifai la preparazione.", { s: materialOf(spool.material), f: materialOf(fileType) })}
        </span>
      )}
      {spool && !spool.price_per_kg && <span className="muted small">{t("(questa bobina non ha il prezzo: uso quello generico)")}</span>}
      {spool ? null : edit ? (
        <label className="small fdm-price">
          <input
            type="number"
            min={1}
            step={1}
            defaultValue={price}
            autoFocus
            onBlur={(e) => {
              save(Number(e.target.value));
              setEdit(false);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") (e.target as HTMLInputElement).blur();
            }}
          />{" "}
          €/kg
        </label>
      ) : (
        <button type="button" className="fdm-price-link" onClick={() => setEdit(true)}>
          {t("bobina a {{p}} €/kg (cambia)", { p: price })}
        </button>
      )}
    </div>
  );
}


// "Aggiungi alla coda" (2026-11-21): la stampa aspetta il suo turno nella
// riga della stampante in Connessioni.
function QueueButton({ jobId, machineName }: { jobId: string; machineName?: string }) {
  const { t } = useTranslation();
  const [done, setDone] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => {
    setDone(false);
    setErr("");
  }, [jobId]);
  return (
    <div className="fdm-queue">
      {done ? (
        <span className="status-ok small">
          ✓ {t("In coda per {{p}}: la avvii da Profili → Connessioni quando la stampante è libera.", { p: machineName ?? "" })}
        </span>
      ) : (
        <button
          type="button"
          className="fdm-price-link"
          onClick={() =>
            void api
              .queueAdd(jobId)
              .then(() => {
                setDone(true);
                window.dispatchEvent(new Event("orcaforge:queue"));
              })
              .catch((e) => setErr(e instanceof Error ? e.message : String(e)))
          }
        >
          {t("+ Aggiungi alla coda di stampa")}
        </button>
      )}
      {err && <span className="status-err small"> {err}</span>}
    </div>
  );
}
