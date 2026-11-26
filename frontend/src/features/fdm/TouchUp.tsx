import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { RetroField, RetroPreview } from "../../api/client";
import type { Vec3 } from "./StlPreview";

// «Ritocca il modello 3D» (2026-11-26, richiesta dell'utente: modificare il
// 3D generato come nei programmi che aggiustano le scansioni). Per l'oggetto
// 3D da foto, nel passo finale dopo «Crea il modello 3D»:
// - correzioni veloci (simmetria, spessore, superficie, pezzi staccati);
// - raddrizza (inclina e gira);
// - ritocchi a mano: togli / aggiungi / liscia con un clic sul modello.
// Tutto lo calcola l'engine sul campo della forma (photo_object.touch_up):
// il pezzo resta chiuso e stampabile, i colori seguono. I ritocchi a mano
// stanno nel campo "edits" come [op, x, y, z, r] in coordinate del modello,
// quindi restano anche cambiando misura, colori o dettaglio.

export type Tool = "vista" | "togli" | "aggiungi" | "liscia";
export type Edit = [number, number, number, number, number];

export const TOOL_OP: Record<Exclude<Tool, "vista">, number> = { togli: 0, aggiungi: 1, liscia: 2 };
export const OP_COLOR = ["#e5484d", "#30a46c", "#3e7bfa"];
export const BRUSHES: [number, string][] = [
  [3, "Piccolo"],
  [6, "Medio"],
  [12, "Grande"],
];
const TILTS = ["tilt_f", "tilt_s", "turn"];

type Frame = NonNullable<RetroPreview["edit_frame"]>;

export function parseEdits(raw: unknown): Edit[] {
  if (typeof raw !== "string" || !raw) return [];
  try {
    const v: unknown = JSON.parse(raw);
    return Array.isArray(v) ? (v.filter((e) => Array.isArray(e) && e.length === 5) as Edit[]) : [];
  } catch {
    return [];
  }
}

// mm del pezzo -> coordinate del modello e ritorno (vedi build_oggetto)
export function toField(f: Frame, mm: Vec3): Vec3 {
  const q = [mm[0] / f.k + f.c[0], mm[1] / f.k + f.c[1], (mm[2] - f.dz) / f.k + f.c[2]];
  // rot^T · q
  return [0, 1, 2].map((j) => f.rot[0][j] * q[0] + f.rot[1][j] * q[1] + f.rot[2][j] * q[2]) as Vec3;
}

export function toMm(f: Frame, p: Vec3): Vec3 {
  const r = [0, 1, 2].map((i) => f.rot[i][0] * p[0] + f.rot[i][1] * p[1] + f.rot[i][2] * p[2]);
  return [(r[0] - f.c[0]) * f.k, (r[1] - f.c[1]) * f.k, (r[2] - f.c[2]) * f.k + f.dz];
}

export default function TouchUp({
  fields,
  values,
  set,
  renderField,
  tool,
  setTool,
  brush,
  setBrush,
  edits,
  setEdits,
  ready,
}: {
  fields: RetroField[];
  values: Record<string, string | number>;
  set: (key: string, v: string | number) => void;
  renderField: (f: RetroField) => ReactNode;
  tool: Tool;
  setTool: (t: Tool) => void;
  brush: number;
  setBrush: (n: number) => void;
  edits: Edit[];
  setEdits: (e: Edit[]) => void;
  ready: boolean;
}) {
  const { t } = useTranslation();
  const quick = fields.filter((f) => f.section === "ritocchi" && !TILTS.includes(f.key));
  const tilts = fields.filter((f) => TILTS.includes(f.key));
  const crooked = tilts.some((f) => Number(values[f.key] ?? f.default) !== 0);
  const counts = [0, 1, 2].map((op) => edits.filter((e) => e[0] === op).length);

  return (
    <div className="panel touch-up">
      <h3>
        {t("Ritocca il modello 3D")} <span className="muted small">{t("(facoltativo)")}</span>
      </h3>
      <div className="muted small">
        {t("Come nei programmi che aggiustano le scansioni: correggi la forma prima di stamparla. Ogni ritocco aggiorna l'anteprima a destra in qualche secondo, e il pezzo resta sempre chiuso e stampabile.")}
      </div>

      <details open>
        <summary>{t("Ritocchi a mano sul modello")}</summary>
        <label>
          {t("Cosa fa il clic sul modello")}
          <div className="seg">
            {(
              [
                ["vista", t("Niente (giro la vista)")],
                ["togli", t("Togli")],
                ["aggiungi", t("Aggiungi")],
                ["liscia", t("Liscia")],
              ] as [Tool, string][]
            ).map(([k, lab]) => (
              <button key={k} type="button" className={tool === k ? "active" : ""} onClick={() => setTool(k)}>
                {k !== "vista" && <span className="touch-dot" style={{ background: OP_COLOR[TOOL_OP[k]] }} />}
                {lab}
              </button>
            ))}
          </div>
        </label>
        {tool !== "vista" && (
          <label>
            {t("Grandezza del pennello")}
            <div className="seg">
              {BRUSHES.map(([mm, lab]) => (
                <button key={mm} type="button" className={brush === mm ? "active" : ""} onClick={() => setBrush(mm)}>
                  {t(lab)} ({mm * 2} mm)
                </button>
              ))}
            </div>
          </label>
        )}
        <div className="muted small">
          {tool === "togli"
            ? t("Clicca sul modello dove c'è materiale di troppo (una pellicola fra le gambe, un bozzo, un pezzetto storto): ogni clic scava una pallina grande come il pennello.")
            : tool === "aggiungi"
              ? t("Clicca dove manca materiale (un buco, un orecchio troppo sottile, un piede da allargare): ogni clic aggiunge una pallina. Più clic vicini fanno un pezzo più lungo.")
              : tool === "liscia"
                ? t("Clicca sulle zone ruvide o a gradini: le ammorbidisce solo lì, il resto non cambia.")
                : t("Scegli Togli, Aggiungi o Liscia, poi clicca sul modello a destra. Trascinando giri la vista come sempre, la rotellina avvicina.")}
        </div>
        {!ready && tool !== "vista" && <div className="hint-warn small">{t("Aspetta l'anteprima: poi puoi cliccare sul modello.")}</div>}
        <div className="touch-row">
          <span className="muted small">
            {edits.length === 0
              ? t("Nessun ritocco a mano.")
              : t("Ritocchi: {{a}} tolti, {{b}} aggiunti, {{c}} lisciati.", { a: counts[0], b: counts[1], c: counts[2] })}
          </span>
          <button type="button" className="btn btn-secondary" disabled={edits.length === 0} onClick={() => setEdits(edits.slice(0, -1))}>
            {t("Annulla l'ultimo")}
          </button>
          <button type="button" className="btn btn-ghost" disabled={edits.length === 0} onClick={() => setEdits([])}>
            {t("Togli tutti")}
          </button>
        </div>
      </details>

      <details>
        <summary>{t("Correzioni veloci")}</summary>
        {quick.map(renderField)}
      </details>

      <details>
        <summary>{t("Raddrizza")}</summary>
        <div className="muted small">
          {t("Se il modello è venuto storto o non sta bene in piedi. Il taglio piano sotto si rifà da solo.")}
        </div>
        {tilts.map((f) => {
          const v = Number(values[f.key] ?? f.default) || 0;
          const step = f.step ?? 5;
          const clamp = (x: number) => Math.max(f.min ?? -180, Math.min(f.max ?? 180, x));
          return (
            <div key={f.key} className="touch-tilt">
              <span>{t(f.label)}</span>
              <button type="button" className="btn btn-secondary" onClick={() => set(f.key, clamp(v - step))}>
                −{step}°
              </button>
              <strong>{v}°</strong>
              <button type="button" className="btn btn-secondary" onClick={() => set(f.key, clamp(v + step))}>
                +{step}°
              </button>
            </div>
          );
        })}
        <button type="button" className="btn btn-ghost" disabled={!crooked} onClick={() => tilts.forEach((f) => set(f.key, 0))}>
          {t("Rimetti com'era")}
        </button>
      </details>
    </div>
  );
}
