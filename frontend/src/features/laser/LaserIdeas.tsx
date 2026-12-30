import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import {
  api,
  type LaserIdeaPreview,
  type LaserIdeaRequest,
  type LaserPreset,
  type RetroField,
  type RetroKind,
} from "../../api/client";
import type { Job, MachineProfile } from "../../types";
import { KindStep, RunPanel, WarningList, baseName } from "../../components/Guided";
import Wizard from "../../components/Wizard";
import LocalMapsPanel from "../../components/LocalMapsPanel";
import MapZoneStep, { MAP_KINDS, MapZoneView, ZONE_KEYS, useZoneCheck, zoneKey } from "../../components/MapZoneStep";
import ToolpathViewer from "../cnc/ToolpathViewer";
import FrameButton from "./FrameButton";
import RotaryPanel from "./RotaryPanel";
import LaserCamera from "./LaserCamera";
import { pickKind, prefillValues, useDeepText } from "../../components/deepLink";
import ImageAssist, { assistStyle } from "../fdm/ImageAssist";
import IdeaThumb from "../../components/IdeaThumb";
import ScanField from "../../components/ScanField";
import BambuSuiteExport from "./BambuSuiteExport";
import { smallThumb } from "../fdm/plateStore";
import { sheetStore, storeBlobs } from "./sheetStore";
import "../fdm/fdm.css";

// Schede laser "Foto", "Idee e scritte", "Prova materiale" (2026-11-21,
// engine services/laser/ideas.py + raster.py): i campi arrivano dall'engine,
// materiale con potenza/velocita' gia' pronte, copie e incastro sul foglio,
// anteprima dall'alto, "Prepara il lavoro", prova del riquadro, invio.

const AUTO_PREVIEW_MS = 900;
const MAX_MB = 15;
type Values = Record<string, string | number>;

function visible(f: RetroField, values: Values): boolean {
  if (!f.show_if) return true;
  return Object.entries(f.show_if).every(([k, opts]) => opts.includes(String(values[k])));
}

function num(s: string): number | undefined {
  const n = Number.parseFloat(s.replace(",", "."));
  return Number.isFinite(n) ? n : undefined;
}

// Controlli prima di accendere il laser (anche per il foglio con più oggetti).
export function laserChecklist(machine: MachineProfile | undefined, t: (k: string, o?: Record<string, unknown>) => string): string[] {
  return [
    machine?.laser?.wavelength_nm
      ? t("Indosso occhiali di protezione specifici per questo laser ({{nm}} nm): gli occhiali normali NON proteggono.", {
          nm: machine.laser.wavelength_nm,
        })
      : t("Indosso occhiali di protezione specifici per questo laser: gli occhiali normali NON proteggono."),
    t("Ho messo a fuoco il laser sulla superficie del materiale (distanza indicata dal produttore)."),
    t("Ho posizionato il laser sull'angolo in basso a sinistra del materiale e impostato lì lo zero."),
    t("Aspirazione accesa o finestra aperta: il fumo del taglio è irritante."),
    t("Il materiale è sicuro per il laser (niente PVC, vinile o similpelle sintetica) e il piano sotto è resistente al calore."),
    t("Non lascio il laser incustodito e ho un estintore a portata di mano."),
  ];
}

export default function LaserIdeas({ only, intro, initialKind }: {
  /** solo queste idee; un elenco che finisce con "*" le mette prima e poi tutte le altre */
  only: string[];
  intro: string;
  initialKind?: string;
}) {
  const { t } = useTranslation();
  const prefill = useDeepText();
  const [kinds, setKinds] = useState<RetroKind[]>([]);
  const [kindId, setKindId] = useState("");
  // quante immagini caricate: rimette da capo l'aiuto con l'IA (ImageAssist)
  const [uploads, setUploads] = useState(0);
  // passo 1 aperto finche' non si sceglie (gia' chiuso se l'idea arriva dal link)
  const [picking, setPicking] = useState(!initialKind);
  const [values, setValues] = useState<Values>({});
  const [imageUrls, setImageUrls] = useState<Record<string, string>>({});
  const [fileNames, setFileNames] = useState<Record<string, string>>({});
  const [fileError, setFileError] = useState("");
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [machineId, setMachineId] = useState("");
  const [presets, setPresets] = useState<LaserPreset[]>([]);
  const [material, setMaterial] = useState("compensato_3");
  const [quality, setQuality] = useState<"fine" | "normale" | "veloce">("normale");
  const [doCut, setDoCut] = useState(true);
  const [ov, setOv] = useState<Record<string, string>>({});
  const [copies, setCopies] = useState("1");
  const [sheetMode, setSheetMode] = useState<"piano" | "misure">("piano");
  const [sheetW, setSheetW] = useState("300");
  const [sheetH, setSheetH] = useState("200");
  const [spacing, setSpacing] = useState("3");
  const [nesting, setNesting] = useState(true);
  const [rotate90, setRotate90] = useState(false);
  const [preview, setPreview] = useState<LaserIdeaPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobError, setJobError] = useState("");
  const [loadError, setLoadError] = useState("");
  // «Aggiungi al foglio con più oggetti»: "" | "busy" | "done" | messaggio d'errore
  const [sheetState, setSheetState] = useState("");

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    Promise.all([api.laserIdeaKinds(), api.machines()])
      .then(([k, m]) => {
        if (!alive.current) return;
        const ks = only.flatMap((id) => (id === "*" ? k.kinds.filter((x) => !only.includes(x.id) && !["foto", "prova"].includes(x.id)) : k.kinds.filter((x) => x.id === id)));
        setKinds(ks);
        const first = pickKind(ks, initialKind);
        if (first) {
          choose(first);
          if (prefill) setValues((v) => prefillValues(first, v, prefill));
        }
        // i galvo (B4, UV, Monport) non usano il G-code: solo nella scheda Cristallo
        const laser = m.filter((x) => x.process === "laser" && !x.gcode_dialect.endsWith("_galvo"));
        setMachines(laser);
        setMachineId((cur) => cur || laser[0]?.id || "");
      })
      .catch(() => {
        if (alive.current) setLoadError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova."));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!machineId) return;
    api
      .laserPresets(machineId)
      .then((r) => {
        if (!alive.current) return;
        setPresets(r.materials);
        setMaterial((cur) => (r.materials.some((m) => m.id === cur) ? cur : r.materials[0]?.id ?? ""));
      })
      .catch(() => undefined);
  }, [machineId]);

  const kind = kinds.find((k) => k.id === kindId) ?? null;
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
  const machine = machines.find((m) => m.id === machineId);
  const preset = presets.find((p) => p.id === material);

  function choose(k: RetroKind & { material?: string }) {
    setKindId(k.id);
    // materiale consigliato dall'idea (stencil -> cartoncino), se c'e'
    if (k.material) {
      const want = k.material;
      setMaterial((cur) => (presets.length === 0 || presets.some((p) => p.id === want) ? want : cur));
    }
    const v: Values = {};
    for (const f of k.fields) v[f.key] = f.default;
    setValues(v);
    setImageUrls({});
    setFileNames({});
    setPreview(null);
    setPreviewError("");
    setJob(null);
  }

  function set(key: string, v: string | number) {
    setValues((cur) => ({ ...cur, [key]: v }));
  }

  function onFile(f: RetroField, e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setFileError("");
    const isImage = f.type === "image";
    if (isImage && !/\.(png|jpe?g)$/i.test(file.name)) {
      setFileError(t("Carica un'immagine PNG o JPEG."));
      return;
    }
    if (!isImage && !/\.(svg|dxf)$/i.test(file.name)) {
      setFileError(t("Carica un disegno SVG o DXF."));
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
      if (isImage) {
        setImageUrls((cur) => ({ ...cur, [f.key]: url }));
        setUploads((n) => n + 1);
      }
      setFileNames((cur) => ({ ...cur, [f.key]: file.name }));
      set(f.key, comma >= 0 ? url.slice(comma + 1) : "");
    };
    reader.readAsDataURL(file);
  }

  const missingFile = kind
    ? kind.fields.some((f) => (f.type === "image" || f.type === "file" || f.type === "scan") && f.required && visible(f, values) && !values[f.key])
    : false;

  const request = useMemo<LaserIdeaRequest | null>(() => {
    if (!kind || !machineId || !material || missingFile) return null;
    if (isMap && (wizStep === 0 || !zone.ok)) return null;
    const overrides: Record<string, number> = {};
    for (const [k, v] of Object.entries(ov)) {
      const n = num(v);
      if (n !== undefined) overrides[k] = n;
    }
    return {
      kind: kind.id,
      params: values,
      machine_id: machineId,
      material,
      quality,
      overrides,
      copies: Math.max(1, Math.min(200, Number.parseInt(copies, 10) || 1)),
      ...(sheetMode === "misure" ? { sheet_w: num(sheetW), sheet_h: num(sheetH) } : {}),
      spacing: num(spacing) ?? 3,
      nesting,
      rotate90,
      cut: doCut,
    };
  }, [kind, machineId, material, missingFile, values, quality, ov, copies, sheetMode, sheetW, sheetH, spacing, nesting, rotate90, doCut, isMap, wizStep, zone.ok]);

  useEffect(() => {
    setJob(null);
    if (!request) return;
    let cancelled = false;
    const h = window.setTimeout(async () => {
      setPreviewBusy(true);
      try {
        const r = await api.laserIdeaPreview(request);
        if (cancelled || !alive.current) return;
        setPreview(r);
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

  // l'idea com'è adesso va nel foglio con più oggetti (scheda «Foglio»)
  async function addToSheet() {
    if (!request || !preview || !kind) return;
    setSheetState("busy");
    try {
      const fileKeys = kind.fields.filter((f) => f.type === "image" || f.type === "file").map((f) => f.key);
      const params = await storeBlobs(request.params, fileKeys);
      const thumb = await smallThumb(preview.png_b64);
      const textField = kind.fields.find((f) => f.type === "text" && String(values[f.key] ?? "").trim());
      sheetStore.add({
        title: kind.label,
        subtitle: textField ? String(values[textField.key]) : Object.values(fileNames)[0],
        thumb,
        spec: { kind: request.kind, params, cut: request.cut, copies: request.copies, label: kind.label },
      });
      if (alive.current) setSheetState("done");
    } catch (e) {
      if (alive.current) setSheetState(e instanceof Error ? e.message : String(e));
    }
  }

  async function prepare() {
    if (!request) return;
    setJobBusy(true);
    setJobError("");
    try {
      const j = await api.laserIdeaJob(request);
      if (!alive.current) return;
      setJob(j);
      setGcode(await api.laserGcode(j.id));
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
            <input
              type="file"
              accept={f.type === "image" ? "image/png,image/jpeg,.png,.jpg,.jpeg" : ".svg,.dxf"}
              onChange={(e) => onFile(f, e)}
            />
          </label>
          {fileError && <div className="status-err small">{fileError}</div>}
          {imageUrls[f.key] ? (
            <div className="photo-thumb">
              <img src={imageUrls[f.key]} alt="" />
            </div>
          ) : fileNames[f.key] ? (
            <div className="muted small">{fileNames[f.key]}</div>
          ) : null}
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
  const cutsSomething = kind ? !["prova"].includes(kind.id) : false;
  const bed = machine?.bed as { x?: number; y?: number } | undefined;

  const checklist = useMemo(() => laserChecklist(machine, t), [machine, t]);

  return (
    <>
      <p className="muted">{intro}</p>
      {loadError && <div className="status-err">{loadError}</div>}
      {kind ? (
        <Wizard
          first={kinds.length > 1 ? 2 : 1}
          header={
            kinds.length > 1 && (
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
                      <IdeaThumb process="laser" id={k.id} />{t(k.label)}
                    </button>
                  ))}
                </div>
              </KindStep>
            )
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
                      <MapZoneStep key={kind.id} fields={kind.fields} values={values} set={set} renderField={renderField}>
                        <LocalMapsPanel />
                      </MapZoneStep>
                    ),
                  },
                ]
              : []),
            {
              title: kinds.length > 1 ? t("Cosa incidere") : t(kind.label),
              canNext: !missingFile,
              blockedHint: t("Carica prima il file."),
              content: (
                <>
            {kinds.length === 1 && <div className="muted small">{t(kind.desc)}</div>}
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
              title: t("Macchina e materiale"),
              content: (
                <>
            <label>
              {t("Laser")}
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
                {presets.map((p) => (
                  <option key={p.id} value={p.id}>
                    {t(p.name)}
                  </option>
                ))}
              </select>
            </label>
            {preset && (
              <div className="muted small">
                {t("Incisione: {{p}}% a {{v}} mm/min", { p: preset.engrave.power, v: preset.engrave.speed })}
                {preset.cut
                  ? " · " + t("Taglio: {{p}}% a {{v}} mm/min, {{n}} passate", { p: preset.cut.power, v: preset.cut.speed, n: preset.cut.passes })
                  : " · " + t("non si taglia con il laser a diodo")}
                <br />
                {t("Valori di partenza: per il tuo materiale fai prima la «Prova materiale».")}
              </div>
            )}
            {preset?.fit_note && (
              <div className={preset.blocked ? "error small" : "warn small"} role={preset.blocked ? "alert" : undefined}>
                {preset.blocked ? "⛔ " : "⚠️ "}
                {t(preset.fit_note)}
              </div>
            )}
            {preset?.blocked && request && (
              <div className="muted small">
                {t("Hai un altro laser che lo lavora (per esempio un CO2)? Scarica il file e aprilo nel suo programma.")}
                <BambuSuiteExport
                  getSvg={() => api.laserIdeaSvg(request)}
                  filename={`orcaforge_${request.kind.replace(/[^a-z0-9_-]+/gi, "_").toLowerCase() || "laser"}.svg`}
                />
              </div>
            )}
            {cutsSomething && (
              <label>
                {t("Ritaglia il pezzo con il laser")}
                <div className="seg">
                  <button type="button" className={doCut ? "active" : ""} onClick={() => setDoCut(true)}>
                    {t("Sì")}
                  </button>
                  <button type="button" className={!doCut ? "active" : ""} onClick={() => setDoCut(false)}>
                    {t("Solo incisione")}
                  </button>
                </div>
              </label>
            )}
            <details className="gen-advanced">
              <summary>{t("Potenza, velocità e dettaglio")}</summary>
              <label>
                {t("Dettaglio (distanza fra le righe)")}
                <div className="seg">
                  {(["fine", "normale", "veloce"] as const).map((q) => (
                    <button key={q} type="button" className={quality === q ? "active" : ""} onClick={() => setQuality(q)}>
                      {q === "fine" ? t("Fine (0,08 mm)") : q === "normale" ? t("Normale (0,1 mm)") : t("Veloce (0,15 mm)")}
                    </button>
                  ))}
                </div>
              </label>
              <div className="guided-row">
                {[
                  ["engrave_power", t("Incisione: potenza (%)")],
                  ["engrave_speed", t("Incisione: velocità (mm/min)")],
                  ["cut_power", t("Taglio: potenza (%)")],
                  ["cut_speed", t("Taglio: velocità (mm/min)")],
                  ["cut_passes", t("Taglio: passate")],
                ].map(([k, lab]) => (
                  <label key={k}>
                    {lab}
                    <input
                      type="number"
                      placeholder={t("dal materiale")}
                      value={ov[k] ?? ""}
                      onChange={(e) => setOv((cur) => ({ ...cur, [k]: e.target.value }))}
                    />
                  </label>
                ))}
              </div>
            </details>
                </>
              ),
            },
            {
              title: t("Copie e foglio"),
              content: (
                <>
            <label>
              {t("Quante copie")}
              <input type="number" min={1} max={200} value={copies} onChange={(e) => setCopies(e.target.value)} />
            </label>
            {Number.parseInt(copies, 10) > 1 && (
              <>
                <label>
                  {t("Foglio")}
                  <div className="seg">
                    <button type="button" className={sheetMode === "piano" ? "active" : ""} onClick={() => setSheetMode("piano")}>
                      {bed?.x ? t("Tutto il piano ({{w}} × {{h}} mm)", { w: bed.x, h: bed.y }) : t("Tutto il piano")}
                    </button>
                    <button type="button" className={sheetMode === "misure" ? "active" : ""} onClick={() => setSheetMode("misure")}>
                      {t("Le misure del mio foglio")}
                    </button>
                  </div>
                </label>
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
                <label>
                  {t("Distanza fra i pezzi (mm)")}
                  <input type="number" min={0} max={50} value={spacing} onChange={(e) => setSpacing(e.target.value)} />
                </label>
                <label className="check">
                  <input type="checkbox" checked={nesting} onChange={(e) => setNesting(e.target.checked)} />{" "}
                  {t("Incastra le forme per risparmiare materiale")}
                </label>
                <label className="check">
                  <input type="checkbox" checked={rotate90} onChange={(e) => setRotate90(e.target.checked)} />{" "}
                  {t("Puoi anche girarle di traverso")}
                </label>
              </>
            )}
                </>
              ),
            },
          ]}
          changeNote={t("Se torni a un passo e cambi qualcosa, l'anteprima si aggiorna da sola: poi premi di nuovo «Prepara il lavoro».")}
          final={{
            title: t("Prepara e lavora"),
            content: (
              <>
                <div className="panel guided-step">
                  <h3>
                    <span className="guided-n">{(kinds.length > 1 ? 5 : 4) + (isMap ? 1 : 0)}</span> {t("Prepara il lavoro")}
                  </h3>
              <div className="conn-actions">
                <button className="btn btn-primary" type="button" disabled={!preview || !!previewError || jobBusy} onClick={() => void prepare()}>
                  {jobBusy ? t("Preparo il lavoro…") : t("Prepara il lavoro")}
                </button>
              </div>
              {jobError && <div className="status-err">{jobError}</div>}
                </div>
                {job && job.preview && (
                  <>
                    <div className="panel">
                      <h3>{t("Risultato")}</h3>
                  <div className="status-ok">{t("Lavoro pronto: {{name}}", { name: baseName(job.name) })}</div>
                  <WarningList warnings={job.preview.warnings} />
                    </div>
                <FrameButton jobId={job.id} machineId={machineId} />
                <RotaryPanel
                  jobId={job.id}
                  machineId={machineId}
                  onJob={async (id) => {
                    const j = await api.laserJob(id);
                    setJob(j);
                    setGcode(await api.laserGcode(id));
                  }}
                />
                <RunPanel
                  process="laser"
                  machineId={machineId}
                  jobId={job.id}
                  gcode={gcode}
                  filename={`${baseName(job.name)}${String(machine?.file_extension ?? ".nc")}`}
                  checklist={checklist}
                />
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
                      <img className="laser-idea-view" src={"data:image/png;base64," + preview.png_b64} alt="" />
                      {isMap && <MapZoneView values={values} />}
                      <div className="muted">
                        {t("Lavoro {{w}} × {{h}} mm", { w: preview.width_mm, h: preview.height_mm })}
                        {" · "}
                        {t("circa {{min}} min", { min: Math.max(1, Math.round(preview.est_time_min)) })}
                        {preview.copies > 1 ? " · " + t("{{n}} pezzi sul foglio", { n: preview.placed }) : ""}
                      </div>
                      <div className="muted small">{t("Marrone = inciso, rosso = tagliato, blu = linee incise.")}</div>
                      {preview.notes.map((n) => (
                        <div key={n} className="hint-warn">
                          {t(n)}
                        </div>
                      ))}
                      {request && (
                        <BambuSuiteExport
                          getSvg={() => api.laserIdeaSvg(request)}
                          filename={`orcaforge_${request.kind.replace(/[^a-z0-9_-]+/gi, "_").toLowerCase() || "laser"}.svg`}
                          disabled={!!previewError}
                        />
                      )}
                      {request && kind && kind.id !== "prova" && (
                        <div className="sheet-add">
                          <button
                            className="btn btn-ghost"
                            type="button"
                            onClick={() => void addToSheet()}
                            disabled={previewBusy || !!previewError || sheetState === "busy" || sheetState === "done"}
                          >
                            {sheetState === "done"
                              ? t("Aggiunto al foglio ✓")
                              : sheetState === "busy"
                              ? t("Aggiungo…")
                              : t("Aggiungi al foglio con più oggetti")}
                          </button>
                          {sheetState === "done" ? (
                            <Link className="small" to="/laser?tab=foglio">
                              {t("Vai al foglio")}
                            </Link>
                          ) : (
                            <span className="muted small">
                              {t("Per incidere e tagliare insieme cose diverse sullo stesso foglio.")}
                            </span>
                          )}
                          {sheetState && sheetState !== "busy" && sheetState !== "done" && (
                            <div className="status-err small">{sheetState}</div>
                          )}
                        </div>
                      )}
                    </div>
                  ) : !previewError ? (
                    <div className="empty">
                      <div className="empty-title">{missingFile ? t("Carica il file") : t("Preparo l'anteprima…")}</div>
                      <div className="empty-sub">
                        {missingFile
                          ? t("Al passo 2 scegli una foto o un disegno dal computer: l'anteprima arriva da sola. La foto resta sul tuo PC.")
                          : t("Scegli cosa fare a sinistra: l'anteprima si aggiorna da sola.")}
                      </div>
                    </div>
                  ) : null}
                </div>
              </div>
              {job && job.preview && (
                <>
                  <div className="panel">
                    <h3>{t("Percorso del laser")}</h3>
                    <ToolpathViewer preview={job.preview} mode="laser" />
              {(job.preview as { simplified?: boolean }).simplified && (
                <div className="muted small">{t("Anteprima 3D semplificata (una riga ogni tanto): il file contiene tutte le righe.")}</div>
              )}
                  </div>
            {machine?.bed && (
              <LaserCamera
                machineId={machineId}
                bed={{ x: Number(machine.bed.x), y: Number(machine.bed.y) }}
                jobId={job.id}
                preview={job.preview}
                onJob={async (id) => {
                  const j = await api.laserJob(id);
                  setJob(j);
                  setGcode(await api.laserGcode(id));
                }}
              />
            )}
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
        kinds.length > 1 && (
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
                    <IdeaThumb process="laser" id={k.id} />{t(k.label)}
                  </button>
                ))}
              </div>
            </KindStep>
        )
      )}
    </>
  );
}
