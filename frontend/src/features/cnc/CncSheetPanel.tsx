import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type CncFeedMaterial, type CncSheetRequest, type CncSheetResult } from "../../api/client";
import type { Job, MachineProfile } from "../../types";
import { RunPanel, Step, baseName } from "../../components/Guided";
import ToolpathViewer from "./ToolpathViewer";
import { cncSheetStore, useCncSheet } from "../laser/sheetStore";
import "../fdm/fdm.css";

// Pannello CNC con oggetti diversi (2026-12-07), come il piatto FDM e il
// foglio laser: portachiavi, sottobicchieri, insegne, scatole... sullo
// stesso pannello. Un pannello = un materiale, uno spessore e le stesse
// frese: un file per fresa con tutti i pezzi (la V una volta sola).

const MATERIAL_KEY = "orcaforge.cncsheet.material";
const FLAT_TOOLS = [0.8, 1, 1.5, 2, 3.175, 4, 6, 6.35];

function num(s: string): number | undefined {
  const n = Number.parseFloat(s.replace(",", "."));
  return Number.isFinite(n) ? n : undefined;
}

export default function CncSheetPanel({
  machines,
  machineId,
  setMachineId,
  onGoMachine,
}: {
  machines: MachineProfile[];
  machineId: string;
  setMachineId: (id: string) => void;
  onGoMachine: () => void;
}) {
  const { t } = useTranslation();
  const entries = useCncSheet();
  const [materials, setMaterials] = useState<CncFeedMaterial[]>([]);
  const [material, setMaterial] = useState(() => window.localStorage.getItem(MATERIAL_KEY) || "legno_duro");
  const [toolD, setToolD] = useState(3.175);
  const [vAngle, setVAngle] = useState(60);
  const [thickness, setThickness] = useState("6");
  const [boardMode, setBoardMode] = useState<"piano" | "misure">("piano");
  const [boardW, setBoardW] = useState("300");
  const [boardH, setBoardH] = useState("200");
  const [spacing, setSpacing] = useState("2");
  const [preview, setPreview] = useState<CncSheetResult | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [loading, setLoading] = useState(false);
  const [sheet, setSheet] = useState(0);
  const [result, setResult] = useState<CncSheetResult | null>(null);
  const [stepIdx, setStepIdx] = useState(0);
  const [stepJob, setStepJob] = useState<Job | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobError, setJobError] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    api
      .cncFeedMaterials()
      .then((m) => {
        if (!alive.current) return;
        setMaterials(m.materials);
        setMaterial((cur) => (m.materials.some((x) => x.id === cur) ? cur : m.materials[0]?.id ?? ""));
      })
      .catch(() => alive.current && setPreviewError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (material) window.localStorage.setItem(MATERIAL_KEY, material);
  }, [material]);

  const machine = machines.find((m) => m.id === machineId);
  const bed = machine?.bed as { x?: number; y?: number } | undefined;

  const request = useMemo<CncSheetRequest | null>(() => {
    if (!machineId || !material || !entries.length) return null;
    return {
      machine_id: machineId,
      material,
      tool_d: toolD,
      v_angle: vAngle,
      thickness: num(thickness) ?? 6,
      items: entries.map((e) => e.spec),
      ...(boardMode === "misure" ? { board_w: num(boardW), board_h: num(boardH) } : {}),
      spacing: num(spacing) ?? 2,
    };
  }, [machineId, material, toolD, vAngle, thickness, entries, boardMode, boardW, boardH, spacing]);
  const requestKey = useMemo(() => JSON.stringify(request), [request]);

  // anteprima dei pannelli: rifatta (con un attimo di attesa) a ogni modifica
  useEffect(() => {
    setPreviewError("");
    setResult(null);
    setStepJob(null);
    setJobError("");
    if (!request) {
      setPreview(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    const timer = window.setTimeout(() => {
      api
        .cncSheetPreview(request)
        .then((p) => {
          if (cancelled || !alive.current) return;
          setPreview(p);
          setSheet((cur) => (cur < p.sheets ? cur : 0));
        })
        .catch((e) => {
          if (cancelled || !alive.current) return;
          setPreview(null);
          setPreviewError(e instanceof Error ? e.message : String(e));
        })
        .finally(() => !cancelled && alive.current && setLoading(false));
    }, 700);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestKey]);

  async function openStep(r: CncSheetResult, i: number) {
    setStepIdx(i);
    setShowGcode(false);
    setStepJob(null);
    setGcode("");
    const id = r.steps[i]?.job_id;
    if (!id) return;
    try {
      const [j, g] = await Promise.all([api.job(id), api.gcode(id)]);
      if (!alive.current) return;
      setStepJob(j);
      setGcode(g);
    } catch (e) {
      if (alive.current) setJobError(e instanceof Error ? e.message : String(e));
    }
  }

  async function prepare() {
    if (!request) return;
    setJobBusy(true);
    setJobError("");
    try {
      const r = await api.cncSheetJob(request);
      if (!alive.current) return;
      setResult(r);
      await openStep(r, 0);
    } catch (e) {
      if (alive.current) setJobError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setJobBusy(false);
    }
  }

  const total = entries.reduce((s, e) => s + e.spec.copies, 0);
  const badItems = preview?.items.filter((i) => i.error) ?? [];
  const sheetSteps = preview?.steps.filter((s) => s.sheet === sheet) ?? [];
  const usesV = preview ? preview.steps.some((s) => s.tool === "v") : true;
  const step = result?.steps[stepIdx];
  const prevStep = result && stepIdx > 0 ? result.steps[stepIdx - 1] : undefined;
  const firstOfSheet = !prevStep || prevStep.sheet !== step?.sheet;

  const checklist = useMemo(
    () => [
      t("Il materiale è fissato bene al piano (morsetti, viti o biadesivo) e i morsetti sono lontani dal percorso della fresa."),
      step ? t("Ho montato la {{tool}} ben stretta nella pinza.", { tool: t(step.tool_name) }) : t("Ho montato la fresa giusta."),
      firstOfSheet
        ? t("Ho azzerato X e Y sull'angolo in basso a sinistra del materiale e Z sulla superficie.")
        : t("Dopo il cambio fresa ho rifatto SOLO lo zero Z sulla superficie (X e Y restano dove erano)."),
      t("Ho occhiali di protezione, aspirazione/aria accesa, capelli e maniche raccolti, mani lontane dalla fresa."),
      t("So dov'è il pulsante di arresto e resto vicino alla macchina durante il lavoro."),
    ],
    [t, step, firstOfSheet],
  );

  return (
    <div className="plate-page">
      <div className="plate-grid">
        <div className="plate-col">
          <Step n={1} title={t("CNC, materiale e frese")}>
            <div className="plate-machine">
              <select value={machineId} onChange={(e) => setMachineId(e.target.value)} aria-label={t("CNC")}>
                {machines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
              <select value={material} onChange={(e) => setMaterial(e.target.value)} aria-label={t("Materiale")}>
                {materials.map((m) => (
                  <option key={m.id} value={m.id}>
                    {t(m.name)}
                  </option>
                ))}
              </select>
            </div>
            <div className="guided-row">
              <label>
                {t("Spessore del pannello (misuralo!) (mm)")}
                <input type="number" min={1} max={60} step={0.5} value={thickness} onChange={(e) => setThickness(e.target.value)} />
              </label>
              <label>
                {t("Fresa piatta (diametro)")}
                <select value={String(toolD)} onChange={(e) => setToolD(Number(e.target.value))}>
                  {FLAT_TOOLS.map((d) => (
                    <option key={d} value={d}>
                      {d === 3.175 ? t("3,175 mm (1/8\", la più comune)") : `${String(d).replace(".", ",")} mm`}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {usesV && (
              <label>
                {t("Fresa a V (angolo della punta)")}
                <div className="seg">
                  {[30, 60, 90].map((a) => (
                    <button key={a} type="button" className={vAngle === a ? "active" : ""} onClick={() => setVAngle(a)}>
                      {a}°
                    </button>
                  ))}
                </div>
              </label>
            )}
            <div className="seg sheet-size">
              <button type="button" className={boardMode === "piano" ? "active" : ""} onClick={() => setBoardMode("piano")}>
                {bed?.x ? t("Tutta l'area ({{w}} × {{h}} mm)", { w: bed.x, h: bed.y }) : t("Tutta l'area")}
              </button>
              <button type="button" className={boardMode === "misure" ? "active" : ""} onClick={() => setBoardMode("misure")}>
                {t("Le misure del mio pannello")}
              </button>
            </div>
            {boardMode === "misure" && (
              <div className="guided-row">
                <label>
                  {t("Larghezza (mm)")}
                  <input type="number" value={boardW} onChange={(e) => setBoardW(e.target.value)} />
                </label>
                <label>
                  {t("Altezza (mm)")}
                  <input type="number" value={boardH} onChange={(e) => setBoardH(e.target.value)} />
                </label>
              </div>
            )}
            <details className="gen-advanced">
              <summary>{t("Distanza fra i pezzi")}</summary>
              <label>
                {t("Distanza in più fra i pezzi (mm)")}
                <input type="number" min={0} max={30} value={spacing} onChange={(e) => setSpacing(e.target.value)} />
              </label>
            </details>
            <div className="muted small">
              {t("Lo spessore vale per tutti gli oggetti: i ritagli arrivano in fondo al pannello. FabCompass dispone i pezzi da solo: quello che non ci sta va su un secondo pannello.")}
            </div>
          </Step>

          {entries.length > 0 && (
            <Step n={3} title={t("Come vengono i pannelli")}>
              {previewError && <div className="status-err">{t(previewError)}</div>}
              {loading && !preview && <div className="muted">{t("Dispongo gli oggetti e calcolo i percorsi…")}</div>}
              {preview && preview.sheets === 0 && (
                <div className="hint-warn">{t("Nessun oggetto entra sul pannello: guarda gli avvisi al passo 2.")}</div>
              )}
              {preview && preview.sheets > 0 && (
                <>
                  <div className="muted small">
                    {preview.sheets === 1
                      ? t("Tutto su un pannello.")
                      : t("Non stanno tutti insieme: servono {{p}} pannelli uno dopo l'altro.", { p: preview.sheets })}
                  </div>
                  {preview.sheets > 1 && (
                    <div className="plate-tabs" role="tablist">
                      {preview.pngs.map((_p, i) => (
                        <button
                          key={i}
                          type="button"
                          role="tab"
                          aria-selected={i === sheet}
                          className={i === sheet ? "btn btn-primary" : "btn btn-ghost"}
                          onClick={() => setSheet(i)}
                        >
                          {t("Pannello {{i}}", { i: i + 1 })}
                        </button>
                      ))}
                    </div>
                  )}
                  <div className={loading ? "plate-view is-busy" : "plate-view"}>
                    <img src={`data:image/png;base64,${preview.pngs[sheet] ?? preview.pngs[0]}`} alt={t("Pannello {{i}} visto dall'alto", { i: sheet + 1 })} />
                    <div>
                      <ul className="plate-contents small">
                        {(preview.sheet_items[sheet] ?? []).map((it) => (
                          <li key={it.index}>
                            {it.count} × {entries[it.index]?.subtitle || t(entries[it.index]?.title ?? "")}
                          </li>
                        ))}
                      </ul>
                      <div className="muted small">
                        {t("Pannello {{w}} × {{h}} mm, spessore {{th}} mm", { w: preview.board[0], h: preview.board[1], th: preview.thickness })} ·{" "}
                        {t("circa {{min}} min", { min: Math.max(1, Math.round(sheetSteps.reduce((s, x) => s + x.est_time_min, 0))) })}
                      </div>
                      <ol className="cnc-steps">
                        {sheetSteps.map((s) => (
                          <li key={s.index}>
                            <strong>{t(s.tool_name)}</strong> · {t("circa {{min}} min", { min: Math.max(1, Math.round(s.est_time_min)) })}
                            <div className="muted small">{s.what.map((w) => t(w)).join(" · ")}</div>
                          </li>
                        ))}
                      </ol>
                      {preview.notes.map((n) => (
                        <div key={n} className="hint-warn">
                          {t(n)}
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </Step>
          )}

          {result && step && (
            <Step n={5} title={t("Lavora passo per passo")}>
              <div className="status-ok">
                {result.steps.length > 1
                  ? t("Pronti {{n}} file: uno per fresa. Falli nell'ordine.", { n: result.steps.length })
                  : t("File pronto.")}
              </div>
              {result.steps.length > 1 && (
                <div className="seg">
                  {result.steps.map((s, i) => (
                    <button key={s.index} type="button" className={i === stepIdx ? "active" : ""} onClick={() => void openStep(result, i)}>
                      {t("Passo {{n}}", { n: i + 1 })}
                    </button>
                  ))}
                </div>
              )}
              <div className="cnc-step-howto">
                <strong>{t("Passo {{n}}: {{tool}}", { n: stepIdx + 1, tool: t(step.tool_name) })}</strong>
                {step.title && <div className="muted small">{t(step.title)}</div>}
                <div>
                  {firstOfSheet
                    ? step.sheet > 0
                      ? t("Metti il materiale nuovo, monta la {{tool}} e rifai lo zero X, Y e Z.", { tool: t(step.tool_name) })
                      : t("Monta la {{tool}}. Zero X e Y sull'angolo in basso a sinistra del materiale, Z sulla superficie.", { tool: t(step.tool_name) })
                    : t("Cambia fresa: monta la {{tool}} e rifai SOLO lo zero Z sulla superficie. Non toccare X e Y: il pezzo resta fermo.", { tool: t(step.tool_name) })}
                </div>
                <div className="muted small">
                  {step.what.map((w) => t(w)).join(" · ")} · {t("{{rpm}} giri, {{feed}} mm/min", { rpm: step.rpm, feed: step.feed })} ·{" "}
                  {t("circa {{min}} min", { min: Math.max(1, Math.round(step.est_time_min)) })}
                </div>
                <button type="button" className="btn btn-ghost" onClick={onGoMachine}>
                  {t("Come si fa lo zero? (scheda Macchina)")}
                </button>
              </div>
              {stepJob?.preview && <ToolpathViewer preview={stepJob.preview} mode="cnc" />}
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
            title={t("Gli oggetti del pannello")}
            help={t("Aggiungi idee CNC con il pulsante «Aggiungi al pannello» sotto l'anteprima. Per ognuna scegli quante copie.")}
          >
            <div className="plate-actions">
              <Link className="btn btn-ghost" to="/cnc?tab=idee">
                {t("Aggiungi un'idea")}
              </Link>
              {entries.length > 0 && (
                <button type="button" className="mat-link small plate-clear" onClick={() => cncSheetStore.clear()}>
                  {t("Svuota il pannello")}
                </button>
              )}
            </div>
            {entries.length === 0 ? (
              <div className="empty">
                <div className="empty-title">{t("Il pannello è vuoto")}</div>
                <div className="empty-sub">
                  {t("Per esempio: quattro portachiavi con nomi diversi, due sottobicchieri e un'insegna, tutti dalla stessa tavola.")}
                </div>
              </div>
            ) : (
              <ul className="plate-items">
                {entries.map((e, i) => {
                  const info = preview?.items[i];
                  const size = info?.size_mm ? `${info.size_mm[0]} × ${info.size_mm[1]} mm` : "";
                  const setCopies = (n: number) => cncSheetStore.update(e.id, { copies: Math.max(1, Math.min(100, n)) });
                  return (
                    <li key={e.id} className={info?.error ? "is-bad" : undefined}>
                      {e.thumb ? <img src={e.thumb} alt="" /> : <span className="plate-noimg">CNC</span>}
                      <div className="plate-item-text">
                        <strong>{t(e.title)}</strong>
                        <span className="muted small">
                          {[e.subtitle, size, info?.pieces && info.pieces > 1 ? t("{{n}} pezzi", { n: info.pieces }) : ""].filter(Boolean).join(" · ")}
                        </span>
                      </div>
                      <span />
                      <div className="plate-copies" title={t("Copie")}>
                        <button type="button" onClick={() => setCopies(e.spec.copies - 1)} aria-label={t("Una copia in meno")}>
                          −
                        </button>
                        <input
                          type="number"
                          min={1}
                          max={100}
                          value={e.spec.copies}
                          aria-label={t("Copie")}
                          onChange={(ev) => setCopies(Number.parseInt(ev.target.value, 10) || 1)}
                        />
                        <button type="button" onClick={() => setCopies(e.spec.copies + 1)} aria-label={t("Una copia in più")}>
                          +
                        </button>
                      </div>
                      <button type="button" className="plate-remove" onClick={() => cncSheetStore.remove(e.id)} title={t("Togli")} aria-label={t("Togli")}>
                        ✕
                      </button>
                      {info?.error && <div className="sheet-item-err status-err small">{t(info.error)}</div>}
                    </li>
                  );
                })}
              </ul>
            )}
            {total > 1 && <div className="muted small">{t("In tutto {{n}} oggetti.", { n: total })}</div>}
          </Step>

          {preview && preview.sheets > 0 && (
            <Step
              n={4}
              title={t("Prepara i file")}
              help={t("Un file per fresa con tutti i pezzi del pannello: prima la fresa a V (scritte), poi la fresa piatta (tasche e ritagli con i ponticelli).")}
            >
              {badItems.length > 0 && <div className="hint-warn">{t("Prima sistema gli oggetti segnati in rosso al passo 2.")}</div>}
              <div className="conn-actions">
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={loading || jobBusy || badItems.length > 0 || !!previewError}
                  onClick={() => void prepare()}
                >
                  {jobBusy ? t("Preparo i file…") : result ? t("Rifai la preparazione") : t("Prepara i file per la CNC")}
                </button>
              </div>
              {jobError && <div className="status-err">{jobError}</div>}
            </Step>
          )}

          {result && stepJob && (
            <RunPanel
              key={stepJob.id}
              n={6}
              process="cnc"
              machineId={machineId}
              jobId={stepJob.id}
              gcode={gcode}
              filename={`${baseName(stepJob.name)}${String(machine?.file_extension ?? ".nc")}`}
              checklist={checklist}
            />
          )}
        </div>
      </div>
    </div>
  );
}
