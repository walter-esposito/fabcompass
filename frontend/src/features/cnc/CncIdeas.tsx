import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import {
  api,
  type CncFeedMaterial,
  type CncFeeds,
  type CncIdeaKind,
  type CncIdeaRequest,
  type CncIdeaResult,
  type RetroField,
} from "../../api/client";
import type { Job, MachineProfile } from "../../types";
import { KindStep, RunPanel, baseName } from "../../components/Guided";
import Wizard from "../../components/Wizard";
import MapZoneStep, { MAP_KINDS, MapZoneView, ZONE_KEYS, useZoneCheck, zoneKey } from "../../components/MapZoneStep";
import ToolpathViewer from "./ToolpathViewer";
import SimulatePanel from "./SimulatePanel";
import { pickKind, prefillValues, useDeepText } from "../../components/deepLink";
import ImageAssist, { assistStyle } from "../fdm/ImageAssist";
import IdeaThumb from "../../components/IdeaThumb";
import ScanField from "../../components/ScanField";
import { smallThumb } from "../fdm/plateStore";
import { cncSheetStore, storeBlobs } from "../laser/sheetStore";
import "../fdm/fdm.css";

// Scheda CNC "Idee" (2026-11-21, engine services/cnc/ideas.py + cam.py +
// feeds.py): scritte con la fresa a V, portachiavi, sottobicchieri,
// taglieri, vassoi, scatole a incastro, puzzle, porta-attrezzi. Un passo per
// fresa = un file: fra un passo e l'altro si cambia fresa e si rifa' lo zero Z.

const AUTO_PREVIEW_MS = 1100;
const MAX_MB = 15;
const FLAT_TOOLS = [0.8, 1, 1.5, 2, 3.175, 4, 6, 6.35];
type Values = Record<string, string | number>;

function visible(f: RetroField, values: Values): boolean {
  if (!f.show_if) return true;
  return Object.entries(f.show_if).every(([k, opts]) => opts.includes(String(values[k])));
}

export default function CncIdeas({
  machines,
  machineId,
  setMachineId,
  onGoMachine,
  initialKind,
}: {
  machines: MachineProfile[];
  machineId: string;
  setMachineId: (id: string) => void;
  onGoMachine: () => void;
  initialKind?: string;
}) {
  const { t } = useTranslation();
  const prefill = useDeepText();
  const [kinds, setKinds] = useState<CncIdeaKind[]>([]);
  const [kindId, setKindId] = useState("");
  // quante immagini caricate: rimette da capo l'aiuto con l'IA (ImageAssist)
  const [uploads, setUploads] = useState(0);
  // passo 1 aperto finche' non si sceglie (gia' chiuso se l'idea arriva dal link)
  const [picking, setPicking] = useState(!initialKind);
  const [values, setValues] = useState<Values>({});
  const [imageUrls, setImageUrls] = useState<Record<string, string>>({});
  const [fileError, setFileError] = useState("");
  const [materials, setMaterials] = useState<CncFeedMaterial[]>([]);
  const [material, setMaterial] = useState("legno_duro");
  const [toolD, setToolD] = useState(3.175);
  const [vAngle, setVAngle] = useState(60);
  const [feedsFlat, setFeedsFlat] = useState<CncFeeds | null>(null);
  const [feedsV, setFeedsV] = useState<CncFeeds | null>(null);
  const [preview, setPreview] = useState<CncIdeaResult | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [sheetIdx, setSheetIdx] = useState(0);
  const [result, setResult] = useState<CncIdeaResult | null>(null);
  const [stepIdx, setStepIdx] = useState(0);
  const [stepJob, setStepJob] = useState<Job | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobError, setJobError] = useState("");
  const [loadError, setLoadError] = useState("");
  // «Aggiungi al pannello con più oggetti»: "" | "busy" | "done" | messaggio d'errore
  const [sheetState, setSheetState] = useState("");

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    Promise.all([api.cncIdeaKinds(), api.cncFeedMaterials()])
      .then(([k, m]) => {
        if (!alive.current) return;
        setKinds(k.kinds);
        const first = pickKind(k.kinds, initialKind);
        if (first) {
          choose(first);
          if (prefill) setValues((v) => prefillValues(first, v, prefill));
        }
        setMaterials(m.materials);
      })
      .catch(() => {
        if (alive.current) setLoadError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova."));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!machineId || !material) return;
    api.cncFeeds(machineId, material, toolD).then((r) => alive.current && setFeedsFlat(r)).catch(() => setFeedsFlat(null));
    api.cncFeeds(machineId, material, 6.35, 2, "vbit").then((r) => alive.current && setFeedsV(r)).catch(() => setFeedsV(null));
  }, [machineId, material, toolD]);

  const kind = kinds.find((k) => k.id === kindId) ?? null;
  const machine = machines.find((m) => m.id === machineId);
  // mappe: finché si sceglie la zona niente anteprima; se la zona cambia,
  // quella di prima non vale più
  const [wizStep, setWizStep] = useState(0);
  const isMap = !!kind && MAP_KINDS.includes(kind.id);
  const zone = useZoneCheck(isMap ? kind?.fields : undefined, values);
  const zoneNow = isMap ? zoneKey(values) : "";
  useEffect(() => {
    if (!zoneNow) return;
    setPreview(null);
    setPreviewError("");
  }, [zoneNow]);

  function choose(k: CncIdeaKind) {
    setKindId(k.id);
    const v: Values = {};
    for (const f of k.fields) v[f.key] = f.default;
    setValues(v);
    setImageUrls({});
    setToolD(k.flat_default || 3.175);
    setPreview(null);
    setPreviewError("");
    setResult(null);
  }

  function set(key: string, v: string | number) {
    setValues((cur) => ({ ...cur, [key]: v }));
  }

  function onFile(f: RetroField, e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setFileError("");
    if (!/\.(png|jpe?g)$/i.test(file.name)) {
      setFileError(t("Carica un'immagine PNG o JPEG."));
      return;
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      setFileError(t("L'immagine è troppo grande (massimo {{mb}} MB).", { mb: MAX_MB }));
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result || "");
      const comma = url.indexOf(",");
      setImageUrls((cur) => ({ ...cur, [f.key]: url }));
      set(f.key, comma >= 0 ? url.slice(comma + 1) : "");
      setUploads((n) => n + 1);
    };
    reader.readAsDataURL(file);
  }

  const missingFile = kind
    ? kind.fields.some((f) => (f.type === "image" || f.type === "scan") && f.required && visible(f, values) && !values[f.key])
    : false;

  const request = useMemo<CncIdeaRequest | null>(() => {
    if (!kind || !machineId || !material || missingFile) return null;
    if (isMap && (wizStep === 0 || !zone.ok)) return null;
    return { kind: kind.id, params: values, machine_id: machineId, material, tool_d: toolD, v_angle: vAngle };
  }, [kind, machineId, material, missingFile, values, toolD, vAngle, isMap, wizStep, zone.ok]);

  useEffect(() => {
    setResult(null);
    if (!request) return;
    let cancelled = false;
    const h = window.setTimeout(async () => {
      setPreviewBusy(true);
      try {
        const r = await api.cncIdeaPreview(request);
        if (cancelled || !alive.current) return;
        setPreview(r);
        setSheetIdx((i) => Math.min(i, Math.max(0, r.pngs.length - 1)));
        setPreviewError("");
      } catch (e) {
        if (cancelled || !alive.current) return;
        setPreviewError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled && alive.current) setPreviewBusy(false);
      }
    }, AUTO_PREVIEW_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(h);
    };
  }, [request]);

  useEffect(() => setSheetState(""), [request]);

  // l'idea com'è adesso va nel pannello con più oggetti (scheda «Pannello»)
  async function addToSheet() {
    if (!request || !preview || !kind) return;
    setSheetState("busy");
    try {
      const fileKeys = kind.fields.filter((f) => f.type === "image" || f.type === "file").map((f) => f.key);
      const params = await storeBlobs(request.params, fileKeys);
      const thumb = preview.pngs[0] ? await smallThumb(preview.pngs[0]) : undefined;
      const textField = kind.fields.find((f) => f.type === "text" && String(values[f.key] ?? "").trim());
      cncSheetStore.add({
        title: kind.label,
        subtitle: textField ? String(values[textField.key]) : undefined,
        thumb,
        spec: { kind: request.kind, params, copies: 1, label: kind.label },
      });
      if (alive.current) setSheetState("done");
    } catch (e) {
      if (alive.current) setSheetState(e instanceof Error ? e.message : String(e));
    }
  }

  async function openStep(r: CncIdeaResult, i: number) {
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
      const r = await api.cncIdeaJob(request);
      if (!alive.current) return;
      setResult(r);
      await openStep(r, 0);
    } catch (e) {
      if (alive.current) setJobError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setJobBusy(false);
    }
  }

  function renderField(f: RetroField) {
    const v = values[f.key] ?? f.default;
    if (f.type === "image" || f.type === "file") {
      return (
        <div key={f.key}>
          <label>
            {t(f.label)}
            <input type="file" accept="image/png,image/jpeg,.png,.jpg,.jpeg" onChange={(e) => onFile(f, e)} />
          </label>
          {fileError && <div className="status-err small">{fileError}</div>}
          {imageUrls[f.key] && (
            <div className="photo-thumb">
              <img src={imageUrls[f.key]} alt="" />
            </div>
          )}
          {f.type === "image" && assistStyle(f.assist) && (
            <ImageAssist
              key={`${kindId}:${f.key}:${uploads}`}
              style={assistStyle(f.assist) ?? undefined}
              value={String(values[f.key] || "")}
              onChange={(b64, url) => {
                setImageUrls((cur) => ({ ...cur, [f.key]: url }));
                set(f.key, b64);
              }}
            />
          )}
        </div>
      );
    }
    if (f.type === "scan") return <ScanField key={f.key} label={t(f.label)} value={String(v)} onChange={(id) => set(f.key, id)} />;
    if (f.type === "text") {
      return (
        <label key={f.key}>
          {t(f.label)}
          <input type="text" value={String(v)} maxLength={f.max} onChange={(e) => set(f.key, e.target.value)} />
        </label>
      );
    }
    if (f.type === "number") {
      return (
        <label key={f.key}>
          {t(f.label)}
          <input type="number" min={f.min} max={f.max} step={f.step} value={String(v)} onChange={(e) => set(f.key, e.target.value)} />
        </label>
      );
    }
    const opts = f.options ?? [];
    if (opts.length <= 4) {
      return (
        <label key={f.key}>
          {t(f.label)}
          <div className="seg">
            {opts.map(([val, lab]) => (
              <button key={val} type="button" className={String(v) === val ? "active" : ""} onClick={() => set(f.key, val)}>
                {t(lab)}
              </button>
            ))}
          </div>
        </label>
      );
    }
    return (
      <label key={f.key}>
        {t(f.label)}
        <select value={String(v)} onChange={(e) => set(f.key, e.target.value)}>
          {opts.map(([val, lab]) => (
            <option key={val} value={val}>
              {t(lab)}
            </option>
          ))}
        </select>
      </label>
    );
  }

  const shown = kind ? kind.fields.filter((f) => visible(f, values) && !f.hidden && !(isMap && ZONE_KEYS.includes(f.key))) : [];
  const basic = shown.filter((f) => !f.advanced);
  const advanced = shown.filter((f) => f.advanced);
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
    <>
      <p className="muted">
        {t("Oggetti pronti da fare con la CNC: scegli l'idea, scrivi il testo, scegli materiale e frese. Velocità e passate sono già calcolate.")}
      </p>
      {loadError && <div className="status-err">{loadError}</div>}
      {kind ? (
        <Wizard
          first={2}
          header={
          <KindStep
            n={1}
            open={picking}
            label={kind ? t(kind.label) : undefined}
            desc={kind ? t(kind.desc) : undefined}
            onReopen={() => setPicking(true)}
          >
            <div className="retro-kinds">
              {kinds.map((k) => (
                <button
                  key={k.id}
                  type="button"
                  className={k.id === kindId ? "retro-kind active" : "retro-kind"}
                  onClick={() => {
                    if (k.id !== kindId) choose(k);
                    setPicking(false);
                  }}
                >
                  <IdeaThumb process="cnc" id={k.id} />{t(k.label)}
                </button>
              ))}
            </div>
          </KindStep>
          }
          resetKey={kind.id}
          onStep={setWizStep}
          steps={[
            ...(isMap
              ? [
                  {
                    title: t("Scegli la zona"),
                    wide: true,
                    canNext: zone.ok,
                    blockedHint: zone.hint,
                    nextLabel: t("Usa questa zona"),
                    content: (
                      <MapZoneStep key={kind.id} fields={kind.fields} values={values} set={set} renderField={renderField} />
                    ),
                  },
                ]
              : []),
            {
              title: t("Misure e scritte"),
              canNext: !missingFile,
              blockedHint: t("Carica prima la foto."),
              content: (
                <>
            {basic.map(renderField)}
            {advanced.length > 0 && (
              <details className="gen-advanced">
                <summary>{t("Impostazioni avanzate")}</summary>
                {advanced.map(renderField)}
              </details>
            )}
                </>
              ),
            },
            {
              title: t("Macchina, materiale e frese"),
              content: (
                <>
            <label>
              {t("CNC")}
              <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
                {machines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("Materiale")}
              <select value={material} onChange={(e) => setMaterial(e.target.value)}>
                {materials.map((m) => (
                  <option key={m.id} value={m.id}>
                    {t(m.name)}
                  </option>
                ))}
              </select>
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
            {feedsFlat && (
              <div className="muted small">
                {t("Fresa piatta: {{rpm}} giri, {{feed}} mm/min, passate da {{sd}} mm", { rpm: feedsFlat.rpm, feed: feedsFlat.feed, sd: feedsFlat.stepdown })}
              </div>
            )}
            {usesV && (
              <>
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
                {feedsV && (
                  <div className="muted small">
                    {t("Fresa a V: {{rpm}} giri, {{feed}} mm/min", { rpm: feedsV.rpm, feed: feedsV.feed })}
                  </div>
                )}
              </>
            )}
            {feedsFlat?.note && <div className="hint-warn">{t(feedsFlat.note)}</div>}
            <div className="muted small">{t("Valori di partenza prudenti: se la fresa fischia o brucia il legno, abbassa i giri o alza l'avanzamento.")}</div>
                </>
              ),
            },
          ]}
          changeNote={t("Se torni a un passo e cambi qualcosa, l'anteprima si aggiorna da sola: poi premi di nuovo «Prepara i file per la CNC».")}
          final={{
            title: t("Prepara e lavora"),
            content: (
              <>
                <div className="panel guided-step">
                  <h3>
                    <span className="guided-n">{isMap ? 5 : 4}</span> {t("Prepara i file")}
                  </h3>
              <div className="conn-actions">
                <button className="btn btn-primary" type="button" disabled={!preview || !!previewError || jobBusy} onClick={() => void prepare()}>
                  {jobBusy ? t("Preparo i file…") : t("Prepara i file per la CNC")}
                </button>
              </div>
              {jobError && <div className="status-err">{jobError}</div>}
                </div>
                {result && step && (
                  <>
                <div className="panel">
                  <h3>{t("Risultato")}</h3>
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
                </div>
                {stepJob && (
                  <RunPanel
                    process="cnc"
                    machineId={machineId}
                    jobId={stepJob.id}
                    gcode={gcode}
                    filename={`${baseName(stepJob.name)}${String(machine?.file_extension ?? ".nc")}`}
                    checklist={checklist}
                  />
                )}
                  </>
                )}
              </>
            ),
          }}
          aside={
            <div className="gen-stage">
              <div className="gen-follow">
                <div className="panel gen-preview">
                  <h3>
                    {t("Anteprima")} {previewBusy && <span className="muted small">{t("aggiorno…")}</span>}
                  </h3>
                  {previewError && <div className="status-err">{previewError}</div>}
                  {preview ? (
                    <div style={previewError ? { opacity: 0.4 } : undefined}>
                      {preview.pngs.length > 1 && (
                        <div className="seg">
                          {preview.pngs.map((_p, i) => (
                            <button key={i} type="button" className={i === sheetIdx ? "active" : ""} onClick={() => setSheetIdx(i)}>
                              {t("Foglio {{n}}", { n: i + 1 })}
                            </button>
                          ))}
                        </div>
                      )}
                      <img className="laser-idea-view" src={"data:image/png;base64," + (preview.pngs[sheetIdx] ?? preview.pngs[0])} alt="" />
                      {isMap && <MapZoneView values={values} relief />}
                      {preview.steps[0] && (
                        <div className="muted">
                          {preview.thickness > 0
                            ? t("Materiale: almeno {{w}} × {{h}} mm, spessore {{th}} mm", {
                                w: Math.ceil(preview.steps[0].stock[0]),
                                h: Math.ceil(preview.steps[0].stock[1]),
                                th: preview.thickness,
                              })
                            : t("Zona di lavoro {{w}} × {{h}} mm", { w: Math.ceil(preview.steps[0].stock[0]), h: Math.ceil(preview.steps[0].stock[1]) })}
                          {" · "}
                          {t("circa {{min}} min in tutto", { min: Math.max(1, Math.round(preview.total_min)) })}
                        </div>
                      )}
                      <ol className="cnc-steps">
                        {preview.steps.map((s) => (
                          <li key={s.index}>
                            <strong>{t(s.tool_name)}</strong>
                            {s.title ? ` · ${t(s.title)}` : ""} · {t("circa {{min}} min", { min: Math.max(1, Math.round(s.est_time_min)) })}
                            <div className="muted small">{s.what.map((w) => t(w)).join(" · ")}</div>
                          </li>
                        ))}
                      </ol>
                      {preview.notes.map((n) => (
                        <div key={n} className="hint-warn">
                          {t(n)}
                        </div>
                      ))}
                      <div className="sheet-add">
                        <button
                          className="btn btn-ghost"
                          type="button"
                          onClick={() => void addToSheet()}
                          disabled={previewBusy || !!previewError || sheetState === "busy" || sheetState === "done"}
                        >
                          {sheetState === "done"
                            ? t("Aggiunto al pannello ✓")
                            : sheetState === "busy"
                            ? t("Aggiungo…")
                            : t("Aggiungi al pannello con più oggetti")}
                        </button>
                        {sheetState === "done" ? (
                          <Link className="small" to="/cnc?tab=pannello">
                            {t("Vai al pannello")}
                          </Link>
                        ) : (
                          <span className="muted small">{t("Per fresare insieme cose diverse sullo stesso pannello.")}</span>
                        )}
                        {sheetState && sheetState !== "busy" && sheetState !== "done" && (
                          <div className="status-err small">{sheetState}</div>
                        )}
                      </div>
                    </div>
                  ) : !previewError ? (
                    <div className="empty">
                      <div className="empty-title">{missingFile ? t("Carica la foto") : t("Preparo l'anteprima…")}</div>
                      <div className="empty-sub">
                        {missingFile
                          ? t("Al passo 2 scegli la foto dal computer: l'anteprima arriva da sola. La foto resta sul tuo PC.")
                          : t("Scegli cosa fare a sinistra: l'anteprima si aggiorna da sola.")}
                      </div>
                    </div>
                  ) : null}
                </div>
              </div>
              {result && step && (
                <>
                  {stepJob?.preview && (
                    <div className="panel">
                      <h3>{t("Percorso della fresa")}</h3>
                      <ToolpathViewer preview={stepJob.preview} mode="cnc" />
                    </div>
                  )}
                        <SimulatePanel
                          steps={result.steps
                            .filter((s) => s.job_id)
                            .map((s) => ({ jobId: s.job_id!, toolD: s.tool === "v" ? 6 : toolD, angle: s.tool === "v" ? vAngle : null }))}
                          thickness={result.thickness || undefined}
                        />
                        <div className="panel">
                          <button className="btn btn-ghost" onClick={() => setShowGcode((v) => !v)}>
                            {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
                          </button>
                          {showGcode && <pre className="gcode">{gcode.length > 200000 ? gcode.slice(0, 200000) + "\n…" : gcode}</pre>}
                        </div>
                </>
              )}
            </div>
          }
        />
      ) : (
        <KindStep
          n={1}
          open={picking}
          label={undefined}
          desc={undefined}
          onReopen={() => setPicking(true)}
        >
          <div className="retro-kinds">
            {kinds.map((k) => (
              <button
                key={k.id}
                type="button"
                className={k.id === kindId ? "retro-kind active" : "retro-kind"}
                onClick={() => {
                  if (k.id !== kindId) choose(k);
                  setPicking(false);
                }}
              >
                <IdeaThumb process="cnc" id={k.id} />{t(k.label)}
              </button>
            ))}
          </div>
        </KindStep>
      )}
    </>
  );
}
