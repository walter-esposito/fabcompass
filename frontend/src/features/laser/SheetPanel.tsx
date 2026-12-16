import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type LaserPreset, type LaserSheetPreview, type LaserSheetRequest } from "../../api/client";
import type { Job, MachineProfile } from "../../types";
import { RunPanel, Step, WarningList, baseName } from "../../components/Guided";
import ToolpathViewer from "../cnc/ToolpathViewer";
import FrameButton from "./FrameButton";
import { laserChecklist } from "./LaserIdeas";
import { sheetStore, useSheet } from "./sheetStore";
import "../fdm/fdm.css";

// Foglio laser con oggetti diversi (2026-12-07), come il piatto FDM:
// portachiavi, targhette, foto, i tuoi disegni... sullo stesso foglio.
// FabCompass li incastra da solo e quello che non ci sta va su un altro
// foglio. Un foglio = un materiale (potenza e velocità sono del materiale).

const MACHINE_KEY = "orcaforge.sheet.machine";
const MATERIAL_KEY = "orcaforge.sheet.material";
const MAX_MB = 15;

function num(s: string): number | undefined {
  const n = Number.parseFloat(s.replace(",", "."));
  return Number.isFinite(n) ? n : undefined;
}

// cosa fare di un oggetto: per i disegni contorno/interno, per le idee se ritagliarle
const DRAW_MODES: [string, string, Record<string, string>][] = [
  ["taglia", "Taglia il contorno", { inside: "niente", outline: "taglia" }],
  ["incidi", "Incidi le linee", { inside: "niente", outline: "incidi" }],
  ["riempi", "Riempi l'interno", { inside: "riempi", outline: "niente" }],
  ["riempi_taglia", "Riempi e ritaglia", { inside: "riempi", outline: "taglia" }],
];

function drawMode(params: Record<string, string | number>): string {
  const hit = DRAW_MODES.find(([, , p]) => p.inside === params.inside && p.outline === params.outline);
  return hit ? hit[0] : "taglia";
}

export default function SheetPanel() {
  const { t } = useTranslation();
  const entries = useSheet();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [machineId, setMachineId] = useState(() => window.localStorage.getItem(MACHINE_KEY) || "");
  const [presets, setPresets] = useState<LaserPreset[]>([]);
  const [material, setMaterial] = useState(() => window.localStorage.getItem(MATERIAL_KEY) || "compensato_3");
  const [sheetMode, setSheetMode] = useState<"piano" | "misure">("piano");
  const [sheetW, setSheetW] = useState("300");
  const [sheetH, setSheetH] = useState("200");
  const [spacing, setSpacing] = useState("3");
  const [rotate90, setRotate90] = useState(true);
  const [preview, setPreview] = useState<LaserSheetPreview | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [sheet, setSheet] = useState(0);
  const [job, setJob] = useState<Job | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobError, setJobError] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    api
      .machines()
      .then((m) => {
        // i galvo JCZ non usano il G-code: solo nella scheda Cristallo
        const laser = m.filter((x) => x.process === "laser" && !x.gcode_dialect.endsWith("_galvo"));
        if (!alive.current) return;
        setMachines(laser);
        setMachineId((cur) => (laser.some((x) => x.id === cur) ? cur : laser[0]?.id || ""));
      })
      .catch(() => alive.current && setPreviewError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!machineId) return;
    window.localStorage.setItem(MACHINE_KEY, machineId);
    api
      .laserPresets(machineId)
      .then((r) => {
        if (!alive.current) return;
        setPresets(r.materials);
        setMaterial((cur) => (r.materials.some((m) => m.id === cur) ? cur : r.materials[0]?.id ?? ""));
      })
      .catch(() => undefined);
  }, [machineId]);

  useEffect(() => {
    if (material) window.localStorage.setItem(MATERIAL_KEY, material);
  }, [material]);

  const machine = machines.find((m) => m.id === machineId);
  const preset = presets.find((p) => p.id === material);
  const bed = machine?.bed as { x?: number; y?: number } | undefined;

  const request = useMemo<LaserSheetRequest | null>(() => {
    if (!machineId || !material || !entries.length) return null;
    return {
      machine_id: machineId,
      material,
      items: entries.map((e) => e.spec),
      ...(sheetMode === "misure" ? { sheet_w: num(sheetW), sheet_h: num(sheetH) } : {}),
      spacing: num(spacing) ?? 3,
      rotate90,
    };
  }, [machineId, material, entries, sheetMode, sheetW, sheetH, spacing, rotate90]);
  const requestKey = useMemo(() => JSON.stringify(request), [request]);

  // anteprima dei fogli: rifatta (con un attimo di attesa) a ogni modifica
  useEffect(() => {
    setPreviewError("");
    setJob(null);
    setJobError("");
    if (!request) {
      setPreview(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    const timer = window.setTimeout(() => {
      api
        .laserSheetPreview(request)
        .then((p) => {
          if (cancelled || !alive.current) return;
          setPreview(p);
          setSheet((cur) => (cur < p.sheets.length ? cur : 0));
        })
        .catch((e) => {
          if (cancelled || !alive.current) return;
          setPreview(null);
          setPreviewError(e instanceof Error ? e.message : String(e));
        })
        .finally(() => !cancelled && alive.current && setLoading(false));
    }, 500);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestKey]);

  useEffect(() => {
    setJob(null);
    setJobError("");
  }, [sheet]);

  async function onFiles(ev: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(ev.target.files ?? []);
    ev.target.value = "";
    if (!files.length) return;
    setUploading(true);
    setUploadError("");
    try {
      for (const f of files) {
        if (!/\.(svg|dxf)$/i.test(f.name)) throw new Error(t("Carica un disegno SVG o DXF."));
        if (f.size > MAX_MB * 1024 * 1024) throw new Error(t("Il file è troppo grande (massimo {{mb}} MB).", { mb: MAX_MB }));
        const url = await new Promise<string>((resolve, reject) => {
          const r = new FileReader();
          r.onload = () => resolve(String(r.result || ""));
          r.onerror = () => reject(new Error(t("Non riesco a leggere il file.")));
          r.readAsDataURL(f);
        });
        const { id } = await api.laserSheetBlob(url.slice(url.indexOf(",") + 1));
        sheetStore.add({
          title: "Il tuo disegno (SVG/DXF)",
          subtitle: f.name,
          spec: { kind: "disegno", params: { file: id, inside: "niente", outline: "taglia", scale: 100 }, cut: true, copies: 1, label: f.name },
        });
      }
    } catch (e) {
      if (alive.current) setUploadError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setUploading(false);
    }
  }

  async function prepare() {
    if (!request) return;
    setJobBusy(true);
    setJobError("");
    try {
      const j = await api.laserSheetJob(request, sheet);
      if (!alive.current) return;
      setJob(j);
      setGcode(await api.laserGcode(j.id));
    } catch (e) {
      if (alive.current) setJobError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setJobBusy(false);
    }
  }

  const cur = preview?.sheets[sheet];
  const total = entries.reduce((s, e) => s + e.spec.copies, 0);
  const badItems = preview?.items.filter((i) => i.error) ?? [];
  const checklist = useMemo(() => laserChecklist(machine, t), [machine, t]);

  return (
    <div className="plate-page">
      <div className="plate-grid">
        <div className="plate-col">
          <Step n={1} title={t("Laser, materiale e foglio")}>
            <div className="plate-machine">
              <select value={machineId} onChange={(e) => setMachineId(e.target.value)} aria-label={t("Laser")}>
                {machines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
              <select value={material} onChange={(e) => setMaterial(e.target.value)} aria-label={t("Materiale")}>
                {presets.map((p) => (
                  <option key={p.id} value={p.id}>
                    {t(p.name)}
                  </option>
                ))}
              </select>
            </div>
            {preset && (
              <div className="muted small">
                {t("Incisione: {{p}}% a {{v}} mm/min", { p: preset.engrave.power, v: preset.engrave.speed })}
                {preset.cut
                  ? " · " + t("Taglio: {{p}}% a {{v}} mm/min, {{n}} passate", { p: preset.cut.power, v: preset.cut.speed, n: preset.cut.passes })
                  : " · " + t("non si taglia con il laser a diodo")}
              </div>
            )}
            {preset?.fit_note && (
              <div className={preset.blocked ? "error small" : "warn small"} role={preset.blocked ? "alert" : undefined}>
                {preset.blocked ? "⛔ " : "⚠️ "}
                {t(preset.fit_note)}
              </div>
            )}
            <div className="seg sheet-size">
              <button type="button" className={sheetMode === "piano" ? "active" : ""} onClick={() => setSheetMode("piano")}>
                {bed?.x ? t("Tutto il piano ({{w}} × {{h}} mm)", { w: bed.x, h: bed.y }) : t("Tutto il piano")}
              </button>
              <button type="button" className={sheetMode === "misure" ? "active" : ""} onClick={() => setSheetMode("misure")}>
                {t("Le misure del mio foglio")}
              </button>
            </div>
            {sheetMode === "misure" && (
              <div className="guided-row">
                <label>
                  {t("Larghezza (mm)")}
                  <input type="number" value={sheetW} onChange={(e) => setSheetW(e.target.value)} />
                </label>
                <label>
                  {t("Altezza (mm)")}
                  <input type="number" value={sheetH} onChange={(e) => setSheetH(e.target.value)} />
                </label>
              </div>
            )}
            <details className="gen-advanced">
              <summary>{t("Distanza e rotazione dei pezzi")}</summary>
              <label>
                {t("Distanza fra i pezzi (mm)")}
                <input type="number" min={0} max={50} value={spacing} onChange={(e) => setSpacing(e.target.value)} />
              </label>
              <label className="check">
                <input type="checkbox" checked={rotate90} onChange={(e) => setRotate90(e.target.checked)} />{" "}
                {t("Puoi anche girarle di traverso")}
              </label>
            </details>
            <div className="muted small">
              {t("FabCompass incastra gli oggetti da solo su questo foglio: quello che non ci sta va su un secondo foglio, mai fuori o tolto.")}
            </div>
          </Step>

          {entries.length > 0 && (
            <Step n={3} title={t("Come vengono i fogli")}>
              {previewError && <div className="status-err">{t(previewError)}</div>}
              {loading && !preview && <div className="muted">{t("Dispongo gli oggetti…")}</div>}
              {preview && preview.sheets.length === 0 && (
                <div className="hint-warn">{t("Nessun oggetto entra sul foglio: guarda gli avvisi al passo 2.")}</div>
              )}
              {preview && preview.sheets.length > 0 && (
                <>
                  <div className="muted small">
                    {preview.sheets.length === 1 && preview.sheets[0].pieces === 1
                      ? t("1 pezzo sul foglio.")
                      : preview.sheets.length === 1
                      ? t("{{n}} pezzi, tutti su un foglio.", { n: preview.sheets[0].pieces })
                      : t("{{n}} pezzi: non stanno tutti insieme, servono {{p}} fogli uno dopo l'altro.", {
                          n: preview.sheets.reduce((s, x) => s + x.pieces, 0),
                          p: preview.sheets.length,
                        })}
                  </div>
                  {preview.sheets.length > 1 && (
                    <div className="plate-tabs" role="tablist">
                      {preview.sheets.map((p, i) => (
                        <button
                          key={i}
                          type="button"
                          role="tab"
                          aria-selected={i === sheet}
                          className={i === sheet ? "btn btn-primary" : "btn btn-ghost"}
                          onClick={() => setSheet(i)}
                        >
                          {t("Foglio {{i}}", { i: i + 1 })} · {t("{{n}} pezzi", { n: p.pieces })}
                        </button>
                      ))}
                    </div>
                  )}
                  {cur && (
                    <div className={loading ? "plate-view is-busy" : "plate-view"}>
                      <img src={`data:image/png;base64,${cur.png_b64}`} alt={t("Foglio {{i}} visto dall'alto", { i: sheet + 1 })} />
                      <div>
                        <ul className="plate-contents small">
                          {cur.items.map((it) => (
                            <li key={it.index}>
                              {it.count} × {entries[it.index]?.subtitle || t(entries[it.index]?.title ?? "")}
                            </li>
                          ))}
                        </ul>
                        <div className="muted small">
                          {t("Foglio {{w}} × {{h}} mm", { w: preview.sheet[0], h: preview.sheet[1] })} ·{" "}
                          {t("circa {{min}} min", { min: Math.max(1, Math.round(cur.est_time_min)) })}
                        </div>
                        <div className="muted small">{t("Marrone = inciso, rosso = tagliato, blu = linee incise.")}</div>
                        {preview.notes.map((n) => (
                          <div key={n} className="hint-warn">
                            {t(n)}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </Step>
          )}

          {job && job.preview && (
            <Step n={5} title={t("Il lavoro pronto")}>
              <div className="status-ok">
                {t("Lavoro pronto: {{name}}", { name: baseName(job.name) })} ·{" "}
                {t("prima prova il riquadro, poi avvialo dal passo 6.")}
              </div>
              <WarningList warnings={job.preview.warnings} />
              <ToolpathViewer preview={job.preview} mode="laser" />
              <FrameButton jobId={job.id} machineId={machineId} />
              <button className="btn btn-ghost" type="button" onClick={() => setShowGcode((v) => !v)}>
                {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
              </button>
              {showGcode && <pre className="gcode">{gcode.length > 200000 ? gcode.slice(0, 200000) + "\n…" : gcode}</pre>}
            </Step>
          )}
        </div>

        <div className="plate-col">
          <Step
            n={2}
            title={t("Gli oggetti del foglio")}
            help={t("Aggiungi idee laser (con il pulsante «Aggiungi al foglio» sotto l'anteprima) o i tuoi disegni SVG/DXF. Per ognuno scegli quante copie.")}
          >
            <div className="plate-actions">
              <Link className="btn btn-ghost" to="/laser?tab=idee">
                {t("Aggiungi un'idea")}
              </Link>
              <Link className="btn btn-ghost" to="/laser?tab=foto">
                {t("Aggiungi una foto")}
              </Link>
              <button type="button" className="btn btn-ghost" disabled={uploading} onClick={() => fileRef.current?.click()}>
                {uploading ? t("Carico il file…") : t("Carica un disegno (SVG, DXF)")}
              </button>
              <input ref={fileRef} type="file" accept=".svg,.dxf" multiple hidden onChange={(e) => void onFiles(e)} />
              {entries.length > 0 && (
                <button type="button" className="mat-link small plate-clear" onClick={() => sheetStore.clear()}>
                  {t("Svuota il foglio")}
                </button>
              )}
            </div>
            {uploadError && <div className="status-err">{uploadError}</div>}
            {entries.length === 0 ? (
              <div className="empty">
                <div className="empty-title">{t("Il foglio è vuoto")}</div>
                <div className="empty-sub">
                  {t("Per esempio: sei portachiavi con nomi diversi, due targhette e uno stencil, tutti sullo stesso foglio di compensato.")}
                </div>
              </div>
            ) : (
              <ul className="plate-items">
                {entries.map((e, i) => {
                  const info = preview?.items[i];
                  const size = info?.size_mm ? `${info.size_mm[0]} × ${info.size_mm[1]} mm` : "";
                  const setCopies = (n: number) => sheetStore.update(e.id, { copies: Math.max(1, Math.min(200, n)) });
                  return (
                    <li key={e.id} className={info?.error ? "is-bad" : undefined}>
                      {e.thumb ? <img src={e.thumb} alt="" /> : <span className="plate-noimg">{e.spec.kind === "disegno" ? "SVG" : "▢"}</span>}
                      <div className="plate-item-text">
                        <strong>{t(e.title)}</strong>
                        <span className="muted small">{[e.subtitle, size].filter(Boolean).join(" · ")}</span>
                      </div>
                      {e.spec.kind === "disegno" ? (
                        <select
                          className="sheet-mode"
                          value={drawMode(e.spec.params)}
                          aria-label={t("Cosa fare")}
                          onChange={(ev) => {
                            const m = DRAW_MODES.find(([id]) => id === ev.target.value);
                            if (m) sheetStore.update(e.id, { params: { ...e.spec.params, ...m[2] } });
                          }}
                        >
                          {DRAW_MODES.map(([id, label]) => (
                            <option key={id} value={id}>
                              {t(label)}
                            </option>
                          ))}
                        </select>
                      ) : e.spec.kind === "foto" || e.spec.kind === "scritta" ? (
                        <span />
                      ) : (
                        <select
                          className="sheet-mode"
                          value={e.spec.cut ? "cut" : "engrave"}
                          aria-label={t("Cosa fare")}
                          onChange={(ev) => sheetStore.update(e.id, { cut: ev.target.value === "cut" })}
                        >
                          <option value="cut">{t("Incidi e ritaglia")}</option>
                          <option value="engrave">{t("Solo incisione")}</option>
                        </select>
                      )}
                      <div className="plate-copies" title={t("Copie")}>
                        <button type="button" onClick={() => setCopies(e.spec.copies - 1)} aria-label={t("Una copia in meno")}>
                          −
                        </button>
                        <input
                          type="number"
                          min={1}
                          max={200}
                          value={e.spec.copies}
                          aria-label={t("Copie")}
                          onChange={(ev) => setCopies(Number.parseInt(ev.target.value, 10) || 1)}
                        />
                        <button type="button" onClick={() => setCopies(e.spec.copies + 1)} aria-label={t("Una copia in più")}>
                          +
                        </button>
                      </div>
                      <button type="button" className="plate-remove" onClick={() => sheetStore.remove(e.id)} title={t("Togli")} aria-label={t("Togli")}>
                        ✕
                      </button>
                      {info?.error && <div className="sheet-item-err status-err small">{t(info.error)}</div>}
                    </li>
                  );
                })}
              </ul>
            )}
            {total > 1 && <div className="muted small">{t("In tutto {{n}} pezzi.", { n: total })}</div>}
          </Step>

          {preview && preview.sheets.length > 0 && (
            <Step
              n={4}
              title={preview.sheets.length > 1 ? t("Prepara il foglio {{i}}", { i: sheet + 1 }) : t("Prepara il lavoro")}
              help={t("FabCompass prepara il file per il laser: tutte le incisioni prima, poi i tagli (prima i fori), così i pezzi non si muovono.")}
            >
              {badItems.length > 0 && <div className="hint-warn">{t("Prima sistema gli oggetti segnati in rosso al passo 2.")}</div>}
              <div className="conn-actions">
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={loading || jobBusy || badItems.length > 0 || !!previewError}
                  onClick={() => void prepare()}
                >
                  {jobBusy ? t("Preparo il lavoro…") : job ? t("Rifai la preparazione") : t("Prepara il lavoro")}
                </button>
              </div>
              {jobError && <div className="status-err">{jobError}</div>}
            </Step>
          )}

          {job && job.preview && (
            <RunPanel
              n={6}
              process="laser"
              machineId={machineId}
              jobId={job.id}
              gcode={gcode}
              filename={`${baseName(job.name)}${String(machine?.file_extension ?? ".nc")}`}
              checklist={checklist}
            />
          )}
        </div>
      </div>
    </div>
  );
}
