import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";
import { Trans, useTranslation } from "react-i18next";
import { api, type CncMachineStatus, type PcbParams, type PcbPreviewResponse } from "../../api/client";
import "./cnc.css";
import type {
  Job,
  JobPlan,
  MachineProfile,
  Material,
  SiteFileMeta,
  Tool,
} from "../../types";
import {
  RunPanel,
  SourceBanner,
  Step,
  WarningList,
  Why,
  baseName,
  useIncomingFile,
} from "../../components/Guided";
import ToolpathViewer from "./ToolpathViewer";
import { OP_INFO, recommend, toolsFor, type CncOp, type OpSettings } from "./recommend";

// CNC guidata (2026-11-01): pensata per chi viene dalla stampa 3D o dal
// laser e non ha mai usato una fresatrice. Un passo alla volta:
// macchina -> disegno -> materiale -> cosa fare (con valori consigliati
// e spiegati, modificabili in "Avanzate") -> origine -> genera ->
// avvisi + anteprima -> checklist di sicurezza -> scarica / invia.

// Ordine di esecuzione: il ritaglio sempre per ULTIMO, altrimenti il
// pezzo e' gia' staccato e si muove mentre lo incidi o lo fori.
const OPS: CncOp[] = ["engrave_2d", "drill", "profile"];

interface OpState extends OpSettings {
  enabled: boolean;
  custom: boolean; // true = l'utente ha modificato i valori consigliati
}

﻿// Numero mm da campo testo (accetta sia il punto che la virgola).
function parseMm(value: string): number {
  const n = Number.parseFloat(value.replace(",", "."));
  return Number.isFinite(n) ? n : NaN;
}

// Tab PCB (2026-11-07): generatore di basette PCB (engine pcbgen): misure +
// fori + tracce (file SVG in mm o test pattern) -> anteprima SVG
// (POST /api/cnc/pcb) -> job CNC reale (POST /api/cnc/pcb/job, pipeline
// profile/drill/engrave_2d, subito ready) mostrato con lo stesso
// meccanismo del flusso guidato (Risultato + anteprima 3D + RunPanel +
// G-code).
function PcbTab({
  machines,
  machineId,
  setMachineId,
}: {
  machines: MachineProfile[];
  machineId: string;
  setMachineId: (id: string) => void;
}) {
  const { t } = useTranslation();
  // Misure come testo, default dal contratto pcbgen.
  const [width, setWidth] = useState("60");
  const [height, setHeight] = useState("40");
  const [radius, setRadius] = useState("2");
  const [holeDiameter, setHoleDiameter] = useState("3");
  const [holes, setHoles] = useState<[string, string][]>([]);
  const [testPattern, setTestPattern] = useState(false);
  const [traceSvg, setTraceSvg] = useState<string | null>(null);
  const [traceName, setTraceName] = useState("");
  // Import da file KiCad: file scelto + layer (F.Cu default) e stato in
  // volo; l'errore di import va in previewError (stessa area errori del
  // 422 dell'anteprima).
  const [kicadFile, setKicadFile] = useState<File | null>(null);
  const [kicadLayer, setKicadLayer] = useState("F.Cu");
  const [kicadBusy, setKicadBusy] = useState(false);

  const [preview, setPreview] = useState<PcbPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");

  const [jobId, setJobId] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [jobGcode, setJobGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobError, setJobError] = useState("");

  const machine = machines.find((m) => m.id === machineId);
  const jobPreview = job?.preview ?? null;

  // Parametri: misure/raggio/diametro finiti; righe foro incomplete
  // ignorate (contratto pcbgen). Il test pattern vale solo senza SVG.
  const params = useMemo<PcbParams | null>(() => {
    const w = parseMm(width);
    const h = parseMm(height);
    const r = parseMm(radius);
    const d = parseMm(holeDiameter);
    if (![w, h, r, d].every(Number.isFinite) || w <= 0 || h <= 0) return null;
    const list: [number, number][] = [];
    for (const [x, y] of holes) {
      const px = parseMm(x);
      const py = parseMm(y);
      if (Number.isFinite(px) && Number.isFinite(py)) list.push([px, py]);
    }
    return {
      width_mm: w,
      height_mm: h,
      corner_radius_mm: r,
      hole_diameter_mm: d,
      holes: list,
      trace_svg: traceSvg ?? undefined,
      test_pattern: traceSvg ? false : testPattern,
    };
  }, [width, height, radius, holeDiameter, holes, testPattern, traceSvg]);

  // Raggio massimo = min(w, h) / 2 (vincolo pcbgen).
  const maxRadius = useMemo(() => {
    const w = parseMm(width);
    const h = parseMm(height);
    return Number.isFinite(w) && Number.isFinite(h) && w > 0 && h > 0
      ? Math.min(w, h) / 2
      : 150;
  }, [width, height]);

  // Se cambiano le misure cambia maxRadius: ri-clampa il raggio, altrimenti
  // il campo potrebbe tenere un valore oltre il nuovo max e l'invio darebbe 422.
  useEffect(() => {
    setRadius((cur) => {
      const n = parseMm(cur);
      return Number.isFinite(n) && n > maxRadius ? String(maxRadius) : cur;
    });
  }, [maxRadius]);

  function addHole() {
    setHoles((cur) => [...cur, ["", ""]]);
  }

  function patchHole(i: number, which: 0 | 1, value: string) {
    setHoles((cur) =>
      cur.map((row, j) => {
        if (j !== i) return row;
        const next: [string, string] = which === 0 ? [value, row[1]] : [row[0], value];
        return next;
      }),
    );
  }

  function removeHole(i: number) {
    setHoles((cur) => cur.filter((_row, j) => j !== i));
  }

  // Anteprima: POST /api/cnc/pcb; 422 -> detail dell'errore (già estratto
  // da http/parseError di client.ts), mostrato come nelle altre pagine.
  async function doPreview() {
    if (!params) return;
    setPreviewLoading(true);
    setPreviewError("");
    try {
      setPreview(await api.pcbPreview(params));
    } catch (e) {
      setPreview(null);
      setPreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      setPreviewLoading(false);
    }
  }

  // Import da file KiCad (POST /api/cnc/pcb/kicad): precompila il form
  // dai params restituiti (misure/raggio/diametro/fori in formato testo
  // come gli input, trace_svg dal layer) e mostra subito l'anteprima
  // restituita (stessa forma di PcbPreviewResponse, warnings di import
  // inclusi). Sostituisce l'eventuale SVG manuale caricato prima; il
  // form resta modificabile e il test pattern resta disabilitato (c'è la
  // trace importata, comportamento esistente).
  async function doKicadImport(file: File, layer: string) {
    setKicadBusy(true);
    setPreviewError("");
    try {
      const res = await api.pcbKiCad(file, layer);
      setKicadFile(file);
      const p = res.params;
      setWidth(String(p.width_mm));
      setHeight(String(p.height_mm));
      setRadius(String(p.corner_radius_mm));
      setHoleDiameter(String(p.hole_diameter_mm));
      setHoles(
        (p.holes ?? []).map(([x, y]) => [String(x), String(y)] as [string, string]),
      );
      setTestPattern(false);
      setTraceSvg(p.trace_svg ?? "");
      setTraceName(
        t("importato: {{name}}", {
          name: `${file.name} (${Math.max(1, Math.ceil(file.size / 1024))} kB)`,
        }),
      );
      setPreview(res.preview);
    } catch (e) {
      setPreview(null);
      setPreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      setKicadBusy(false);
    }
  }

  // Job: POST /api/cnc/pcb/job (201 {job_id}, subito ready) poi
  // dettaglio/preview/G-code dagli endpoint esistenti /api/cnc/jobs/{id}.
  // Se la creazione riesce ma la lettura fallisce, il job_id resta in stato:
  // il pannello lo mostra con l'errore e "Riprova a leggerlo" rilancia solo la
  // lettura di quel job (niente job orfano invisibile, nessun job duplicato).
  async function startJob() {
    if (!params || !machineId) return;
    setJobBusy(true);
    setJobError("");
    setJobId("");
    setJob(null);
    setJobGcode("");
    setShowGcode(false);
    let id = "";
    try {
      const created = await api.pcbJob(params, machineId);
      id = created.job_id;
      setJobId(id);
    } catch (e) {
      setJobError(e instanceof Error ? e.message : String(e));
      setJobBusy(false);
      return;
    }
    await readJob(id);
  }

  // Rilegge un job gia' creato (dettaglio + G-code) senza crearne uno nuovo:
  // lo usa "Riprova a leggerlo" se la lettura iniziale e' fallita.
  async function readJob(id: string) {
    setJobBusy(true);
    setJobError("");
    setJob(null);
    setJobGcode("");
    setShowGcode(false);
    try {
      const j = await api.job(id);
      setJob(j);
      setJobGcode(await api.gcode(j.id));
    } catch (e) {
      setJobError(e instanceof Error ? e.message : String(e));
    } finally {
      setJobBusy(false);
    }
  }

  const checklist = useMemo(
    () => [
      t("Il materiale è fissato bene al piano (morsetti, viti o biadesivo) e i morsetti sono lontani dal percorso della fresa."),
      t("Ho montato l'utensile giusto ben serrato nella pinza e verificato il diametro sul foro di prova."),
      t("Ho occhiali di protezione, aspirazione/aria accesa, capelli e maniche raccolti, mani lontane dalla fresa."),
      t("So dov'è il pulsante di arresto e resto vicino alla macchina durante il lavoro."),
    ],
    [t],
  );

  const ready = params !== null && machineId !== "";

  return (
    <>
      {machines.length === 0 && (
        <div className="status-warn">{t("Nessuna macchina CNC disponibile: aggiungi un profilo CNC in Profili.")}</div>
      )}

      <div className="grid2">
        <div className="panel">
          <h3>{t("Generatore di basette PCB")}</h3>
          <p className="muted">
            {t("Basetta 2D da misure: il contorno e i fori vengono fresati (taglio + trapano) e le tracce incise. Le tracce si caricano da un file SVG in millimetri, oppure si usa il test pattern per provare la macchina.")}
          </p>

          <div className="guided-row">
            <label>
              {t("Larghezza basetta (mm)")}
              <input type="number" min={20} max={300} value={width} onChange={(e) => setWidth(e.target.value)} />
            </label>
            <label>
              {t("Altezza basetta (mm)")}
              <input type="number" min={20} max={300} value={height} onChange={(e) => setHeight(e.target.value)} />
            </label>
          </div>
          <div className="guided-row">
            <label>
              {t("Raggio angoli (mm)")}
              <input type="number" min={0} max={maxRadius} step={0.1} value={radius} onChange={(e) => setRadius(e.target.value)} />
            </label>
            <label>
              {t("Diametro fori (mm)")}
              <input type="number" min={1.5} max={8} step={0.1} value={holeDiameter} onChange={(e) => setHoleDiameter(e.target.value)} />
            </label>
          </div>

          <div className="muted">
            {t("Fori: coordinate del centro in millimetri (angolo in basso a sinistra = 0,0; Y verso l'alto). Le righe incomplete vengono ignorate.")}
          </div>
          {holes.map(([x, y], i) => (
            <div className="guided-row" key={i}>
              <label>
                {t("Foro {{n}} X (mm)", { n: i + 1 })}
                <input type="number" step={0.1} value={x} onChange={(e) => patchHole(i, 0, e.target.value)} />
              </label>
              <label>
                {t("Foro {{n}} Y (mm)", { n: i + 1 })}
                <input type="number" step={0.1} value={y} onChange={(e) => patchHole(i, 1, e.target.value)} />
              </label>
              <button className="btn btn-ghost" type="button" onClick={() => removeHole(i)}>
                {t("Rimuovi foro")}
              </button>
            </div>
          ))}
          <button className="btn btn-secondary" type="button" onClick={addHole}>
            {t("Aggiungi foro")}
          </button>

          <label className="cnc-pcb-file">
            {t("Tracce (SVG)")}
            <input
              type="file"
              accept=".svg"
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = ""; // permette di ricaricare lo stesso file
                if (!f) return;
                const reader = new FileReader();
                reader.onload = () => {
                  const txt = String(reader.result ?? "");
                  if (!txt.trim()) return; // file vuoto: nessun cambio di stato
                  setTraceSvg(txt);
                  setTraceName(f.name);
                  setPreview(null);
                  setPreviewError("");
                };
                reader.onerror = () => setPreviewError(t("Errore di lettura del file SVG"));
                reader.readAsText(f);
              }}
            />
          </label>
          {traceName !== "" && (
            <div className="muted">
              {t("SVG caricato: {{name}}", { name: traceName })}{" "}
              <button
                className="btn btn-ghost"
                type="button"
                onClick={() => {
                  setTraceSvg(null);
                  setTraceName("");
                  setPreview(null);
                  setPreviewError("");
                }}
              >
                {t("Rimuovi file")}
              </button>
            </div>
          )}

          <div className="form-section">
            <strong>{t("Importa da file KiCad")}</strong>{" "}
            <span className="muted">
              {t("Importa le misure e le tracce da un file KiCad (.kicad_pcb): il contorno, i fori e le tracce del layer scelto (F.Cu o B.Cu) precompilano il form.")}
            </span>
          </div>
          <div className="guided-row">
            <label className="cnc-pcb-file">
              {t("File KiCad (.kicad_pcb)")}
              <input
                type="file"
                accept=".kicad_pcb"
                disabled={kicadBusy}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = ""; // permette di ricaricare lo stesso file
                  if (!f) return;
                  setKicadFile(f);
                  setPreview(null);
                  setPreviewError("");
                  void doKicadImport(f, kicadLayer);
                }}
              />
            </label>
            <label>
              {t("Layer (F.Cu / B.Cu)")}
              <select
                value={kicadLayer}
                disabled={kicadBusy}
                onChange={(e) => {
                  const l = e.target.value;
                  setKicadLayer(l);
                  if (kicadFile) void doKicadImport(kicadFile, l);
                }}
              >
                <option value="F.Cu">F.Cu</option>
                <option value="B.Cu">B.Cu</option>
              </select>
            </label>
          </div>
          {kicadFile !== null && (
            <div className="muted">
              {t("File KiCad: {{name}}", { name: kicadFile.name })}{" "}
              <button className="btn btn-ghost" type="button" onClick={() => setKicadFile(null)}>
                {t("Rimuovi file")}
              </button>
            </div>
          )}
          {kicadBusy && <div className="muted">{t("Importo la basetta…")}</div>}

          <label className="cnc-check-row">
            <input
              type="checkbox"
              checked={testPattern && traceSvg === null}
              disabled={traceSvg !== null}
              onChange={(e) => setTestPattern(e.target.checked)}
            />
            <span>{t("Test pattern")}</span>
          </label>
          <div className="muted">
            {t("Test pattern: 3 elementi di prova (linea, L, cerchio) per verificare taglio e incisione prima di caricare tracce vere (usato solo senza file SVG).")}
          </div>
          {traceSvg !== null && <div className="muted">{t("Con un file SVG il test pattern viene ignorato.")}</div>}

          <button className="btn btn-primary" onClick={doPreview} disabled={params === null || previewLoading}>
            {previewLoading ? t("Genero l'anteprima…") : t("Genera anteprima")}
          </button>
          {params === null && (
            <span className="muted"> {t("Imposta le misure e premi \"Genera anteprima\" per vedere la basetta.")}</span>
          )}
          {previewError !== "" && <div className="status-err">{previewError}</div>}
        </div>

        <div className="panel">
          <h3>{t("Anteprima")}</h3>
          {preview !== null && (
            <div className="muted">
              {preview.filename} · {t("Basetta {{w}} × {{h}} mm", { w: preview.width_mm, h: preview.height_mm })}
            </div>
          )}
          <div className="cnc-pcb-preview">
            {previewLoading && preview === null && <div className="muted">{t("Calcolo della basetta…")}</div>}
            {kicadBusy && preview === null && <div className="muted">{t("Importo la basetta…")}</div>}
            {preview === null && !previewLoading && previewError === "" && (
              <div className="empty">
                <div className="empty-title">{t("Nessuna anteprima")}</div>
                <div className="empty-sub">{t("Imposta le misure e premi \"Genera anteprima\" per vedere la basetta.")}</div>
              </div>
            )}
            {preview !== null && (
              <div className="cnc-pcb-svg"
                // L'SVG dell'engine ha width/height in mm e viewBox 1:1:
                // le sostituisco con 100%/auto per fare il contenitore.
                dangerouslySetInnerHTML={{
                  __html: preview.svg.replace(
                    /width="[^"]*mm"\s+height="[^"]*mm"/,
                    'width="100%" height="auto"',
                  ),
                }}
              />
            )}
          </div>
          {preview !== null && <WarningList warnings={preview.warnings} />}
        </div>
      </div>

      <div className="panel">
        <label>
          {t("Macchina (CNC)")}
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            {machines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        {machine !== undefined && (
          <div className="muted">
            {t("Area di lavoro {{x}} × {{y}} mm, corsa Z {{z}} mm", {
              x: machine.bed.x,
              y: machine.bed.y,
              z: machine.bed.z,
            })}
          </div>
        )}
        <button className="btn btn-secondary" onClick={startJob} disabled={!ready || jobBusy}>
          {jobBusy ? t("Preparo il lavoro…") : t("Prepara il lavoro")}
        </button>
        {!ready && <span className="muted"> {t("Imposta le misure e scegli una macchina CNC.")}</span>}
        {jobError !== "" && <div className="status-err">{jobError}</div>}
      </div>

      {jobId !== "" && (
        <div className="panel">
          <h3>{t("Lavoro pronto")}</h3>
          <div>
            <strong>{jobId}</strong>{" "}
            <span className="muted">
              {job !== null
                ? t("lavoro pronto: qui sotto trovi il percorso, l'anteprima 3D e l'invio alla macchina.")
                : jobBusy
                  ? t("preparazione del lavoro in corso…")
                  : t("Il lavoro {{id}} è stato creato ma non riesco a rileggerlo.", { id: jobId })}
            </span>
          </div>
          {job === null && !jobBusy && (
            <button className="btn btn-ghost" onClick={() => readJob(jobId)}>
              {t("Riprova a leggerlo")}
            </button>
          )}
        </div>
      )}

      {job !== null && jobPreview !== null && (
        <>
          <div className="panel">
            <h3>{t("Risultato")}</h3>
            <div className="muted">
              {jobPreview.bounds &&
                t("percorso utensile {{w}} × {{h}} mm (da X{{minx}} Y{{miny}} a X{{maxx}} Y{{maxy}}) · ", {
                  w: jobPreview.bounds.width,
                  h: jobPreview.bounds.height,
                  minx: jobPreview.bounds.min_x,
                  miny: jobPreview.bounds.min_y,
                  maxx: jobPreview.bounds.max_x,
                  maxy: jobPreview.bounds.max_y,
                })}
              {t("circa {{min}} min", { min: Math.max(1, Math.round(jobPreview.est_time_min ?? 0)) })}
            </div>
            <WarningList warnings={jobPreview.warnings} />
          </div>
          <div className="grid2">
            <div className="panel">
              <h3>{t("Anteprima 3D")}</h3>
              <ToolpathViewer preview={jobPreview} mode="cnc" />
              <div className="legend">
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-rapid" /> {t("spostamento a vuoto")}
                </span>
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-cut" /> {t("taglio")}
                </span>
              </div>
            </div>
            <RunPanel
              process="cnc"
              machineId={machineId}
              jobId={job.id}
              gcode={jobGcode}
              filename={`${baseName(job.name)}${String(machine?.file_extension ?? ".nc")}`}
              checklist={checklist}
            />
          </div>
          <div className="panel">
            <button className="btn btn-ghost" onClick={() => setShowGcode((v) => !v)}>
              {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
            </button>
            {showGcode && <pre className="gcode">{jobGcode}</pre>}
          </div>
        </>
      )}
    </>
  );
}

// Tab Macchina (2026-11-09): pannello di controllo per la Makera Z1
// (protocollo framed TCP). Stato live (GET /status) + comandi
// (pause/resume/stop/clear-alarm/home) + override feed/mandrino. Le altre
// macchine (es. Grbl) restituiscono 502 dall'engine: il motivo (già in
// italiano, via parseError) viene mostrato come errore.
function MachineTab({
  machines,
  machineId,
  setMachineId,
}: {
  machines: MachineProfile[];
  machineId: string;
  setMachineId: (id: string) => void;
}) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<CncMachineStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Override come testo (10..1000 %); vuoto = non inviato.
  const [feedOverride, setFeedOverride] = useState("");
  const [spindleOverride, setSpindleOverride] = useState("");

  const machine = machines.find((m) => m.id === machineId);

  // Cambio macchina: lo stato letto dell'altra macchina non vale qui.
  useEffect(() => {
    setStatus(null);
    setError("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [machineId]);

  // Formatta un valore (1 decimale) o "–" se assente/non valido.
  const fmt = (v: number | undefined): string =>
    typeof v === "number" && Number.isFinite(v) ? v.toFixed(1) : "–";

  // Refresh: GET /status (nessun body).
  async function doRefresh() {
    if (machineId === "") return;
    setBusy(true);
    setError("");
    try {
      setStatus(await api.cncMachineStatus(machineId));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  // Comando macchina (POST senza body); poi riletto lo stato: lo stop/home
  // richiedono tempo e l'esito si vede qui (l'errore 502 mostra il motivo).
  async function doCommand(fn: () => Promise<unknown>) {
    if (machineId === "") return;
    setBusy(true);
    setError("");
    try {
      await fn();
      setStatus(await api.cncMachineStatus(machineId));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  // Override feed/mandrino: almeno uno richiesto (10..1000 %, il firmware
  // fa il clamp); poi riletto lo stato per confermare i nuovi valori.
  async function doOverrides() {
    if (machineId === "") return;
    const f = feedOverride.trim() === "" ? undefined : Number.parseInt(feedOverride, 10);
    const s = spindleOverride.trim() === "" ? undefined : Number.parseInt(spindleOverride, 10);
    if (f === undefined && s === undefined) {
      setError(t("Inserisci almeno una regolazione (avanzamento o mandrino, 10..1000 %)."));
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.cncMachineOverrides(machineId, f, s);
      setStatus(await api.cncMachineStatus(machineId));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const hasOverrideInput = feedOverride.trim() !== "" || spindleOverride.trim() !== "";
  // Dot di stato: stato macchina (Run/Idle ok, Hold warn, Alarm/Error err,
  // resto neutro).
  const stateLc = (status?.state ?? "").toLowerCase();
  const dotClass =
    stateLc === "alarm" || stateLc === "error"
      ? " status-dot-err"
      : stateLc === "hold"
        ? " status-dot-warn"
        : stateLc === "run" || stateLc === "idle"
          ? " status-dot-ok"
          : "";

  return (
    <>
      {machines.length === 0 && (
        <div className="status-warn">{t("Nessuna macchina CNC disponibile: aggiungi un profilo CNC in Profili.")}</div>
      )}

      <div className="panel">
        <h3>{t("Macchina")}</h3>
        <p className="muted">
          {t("Pannello di controllo della Makera Z1: stato in tempo reale, comandi e regolazioni della velocità. Per le altre macchine questo pannello non è ancora disponibile.")}
        </p>
        <label>
          {t("Macchina (CNC)")}
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            {machines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        {machine !== undefined && (
          <div className="muted">
            {t("Area di lavoro {{x}} × {{y}} mm, corsa Z {{z}} mm", {
              x: machine.bed.x,
              y: machine.bed.y,
              z: machine.bed.z,
            })}
          </div>
        )}
        <button className="btn btn-secondary" onClick={doRefresh} disabled={busy || machineId === ""}>
          {busy ? t("Aggiorno lo stato…") : t("Aggiorna stato")}
        </button>
      </div>

      <div className="panel">
        <h3>{t("Stato")}</h3>
        {status === null && !busy && error === "" && (
          <div className="empty">
            <div className="empty-title">{t("Nessuno stato letto")}</div>
            <div className="empty-sub">{t('Premi "Aggiorna stato" per leggere la macchina.')}</div>
          </div>
        )}
        {status !== null && (
          <>
            <div className="cnc-machine-state">
              <span className={"status-dot" + dotClass} />
              <span className="cnc-machine-state-name">{status.state}</span>
              <span className="muted">· {status.model ?? "–"}</span>
            </div>
            {status.halt_reason !== null && status.halt_reason !== "" && (
              <div className="status-err">{status.halt_reason}</div>
            )}
            <div className="cnc-machine-stats">
              <div className="cnc-machine-stat">
                <div className="cnc-machine-stat-label">{t("Posizione macchina (MPos, mm)")}</div>
                <div className="cnc-machine-axes">
                  <div>X: {fmt(status.mpos[0])}</div>
                  <div>Y: {fmt(status.mpos[1])}</div>
                  <div>Z: {fmt(status.mpos[2])}</div>
                </div>
              </div>
              {status.progress !== null && (
                <div className="cnc-machine-stat">
                  <div className="cnc-machine-stat-label">{t("Progresso")}</div>
                  <div className="cnc-machine-value">{Math.round(status.progress[0] ?? 0)}%</div>
                </div>
              )}
              <div className="cnc-machine-stat">
                <div className="cnc-machine-stat-label">{t("Velocità di avanzamento (%)")}</div>
                <div className="cnc-machine-value">{fmt(status.feed[2])}%</div>
              </div>
              <div className="cnc-machine-stat">
                <div className="cnc-machine-stat-label">{t("Velocità mandrino (%)")}</div>
                <div className="cnc-machine-value">{fmt(status.spindle[2])}%</div>
              </div>
            </div>
          </>
        )}
        {busy && <div className="muted">{t("Parlo con la macchina…")}</div>}
        {error !== "" && (
          <div className="status-err">
            {error}
            <div className="small">
              {t("Se l'errore si ripete, OrcaForge non riesce a parlare con la macchina: controlla che sia accesa e collegata (USB o Wi-Fi).")}
            </div>
          </div>
        )}
      </div>

      <div className="panel">
        <h3>{t("Comandi")}</h3>
        <div className="cnc-btn-grid">
          <button className="btn btn-secondary" type="button" disabled={busy} onClick={() => void doCommand(() => api.cncMachinePause(machineId))}>
            {t("Pausa")}
          </button>
          <button className="btn btn-secondary" type="button" disabled={busy} onClick={() => void doCommand(() => api.cncMachineResume(machineId))}>
            {t("Riprendi")}
          </button>
          <button className="btn btn-secondary" type="button" disabled={busy} onClick={() => void doCommand(() => api.cncMachineHome(machineId))}>
            {t("Home")}
          </button>
          <button className="btn btn-danger" type="button" disabled={busy} onClick={() => void doCommand(() => api.cncMachineStop(machineId))}>
            {t("Stop")}
          </button>
          <button className="btn btn-danger" type="button" disabled={busy} onClick={() => void doCommand(() => api.cncMachineClearAlarm(machineId))}>
            {t("Libera allarme")}
          </button>
        </div>
        <div>
          <span className="muted">
            {t("Feed o mandrino in percentuale (10..1000); lascialo vuoto per non cambiarlo.")}
          </span>
        </div>
        <div className="guided-row">
          <label>
            {t("Velocità di avanzamento (%)")}
            <input
              type="number"
              min={10}
              max={1000}
              value={feedOverride}
              disabled={busy}
              onChange={(e) => setFeedOverride(e.target.value)}
            />
          </label>
          <label>
            {t("Velocità mandrino (%)")}
            <input
              type="number"
              min={10}
              max={1000}
              value={spindleOverride}
              disabled={busy}
              onChange={(e) => setSpindleOverride(e.target.value)}
            />
          </label>
          <button className="btn btn-secondary" type="button" disabled={busy || !hasOverrideInput} onClick={() => void doOverrides()}>
            {t("Applica le regolazioni")}
          </button>
        </div>
        {!hasOverrideInput && (
          <div className="muted">{t("Inserisci almeno una regolazione (avanzamento o mandrino, 10..1000 %).")}</div>
        )}
      </div>
    </>
  );
}

export default function CncPage() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [machineId, setMachineId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [sourceMeta, setSourceMeta] = useState<SiteFileMeta | null>(null);
  const [materialId, setMaterialId] = useState("");
  const [thickness, setThickness] = useState(3);
  const [origin, setOrigin] = useState<"bottom_left" | "design">("bottom_left");
  const [ops, setOps] = useState<Record<CncOp, OpState>>(() => {
    const blank = { toolId: "", depth: 0, stepdown: 0, feed: 0, custom: false };
    return {
      profile: { ...blank, enabled: true },
      engrave_2d: { ...blank, enabled: false },
      drill: { ...blank, enabled: false },
    };
  });
  const [job, setJob] = useState<Job | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Tab della pagina: flusso guidato (disegno 2D) o generatore basette PCB.
  const [tab, setTab] = useState<"guida" | "pcb" | "macchina">("guida");
  // Materiale scelto dalla guida Materiali ("Usalo nella CNC")
  const location = useLocation();
  const wantedMaterial = (location.state as { materialId?: string } | null)?.materialId;

  // File aperto dalla Cerca ("Apri nella ..."): arriva gia' scelto al passo 2.
  useIncomingFile(({ file: f, meta }) => {
    setFile(f);
    setSourceMeta(meta ?? null);
    setJob(null);
    // Il file in arrivo (Cerca) serve il flusso guidato.
    setTab("guida");
  });

  useEffect(() => {
    api
      .machines()
      .then((m) => {
        const cnc = m.filter((x) => x.process === "cnc");
        setMachines(cnc);
        setMachineId((cur) => cur || cnc[0]?.id || "");
      })
      .catch(() => setError(t("Il motore di calcolo non risponde: riavvia OrcaForge e riprova.")));
    api.tools().then((tl) => setTools(tl.filter((x) => x.type !== "laser"))).catch(() => undefined);
    api
      .materials()
      .then((all) => {
        const list = all.filter((m) => !m.processes?.length || m.processes.includes("cnc"));
        setMaterials(list);
        const first =
          list.find((x) => x.id === wantedMaterial) ?? list.find((x) => x.safe) ?? list[0];
        if (first) {
          setMaterialId(first.id);
          setThickness(first.thickness || 3);
        }
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const machine = machines.find((m) => m.id === machineId);
  const material = materials.find((m) => m.id === materialId);

  // Valori consigliati ricalcolati quando cambiano materiale/spessore/
  // utensili, solo per le operazioni che l'utente non ha personalizzato.
  useEffect(() => {
    if (tools.length === 0) return;
    setOps((cur) => {
      const next = { ...cur };
      for (const op of OPS) {
        if (cur[op].custom) continue;
        const choices = toolsFor(op, tools);
        const tool = choices.find((tl) => tl.id === cur[op].toolId) ?? choices[0];
        const rec = recommend(op, tool, material, thickness, t);
        next[op] = { ...cur[op], ...rec };
      }
      return next;
    });
  }, [tools, material, thickness, t]);

  function patchOp(op: CncOp, patch: Partial<OpState>, custom = true) {
    setOps((cur) => ({ ...cur, [op]: { ...cur[op], ...patch, custom: cur[op].custom || custom } }));
  }

  function resetOp(op: CncOp) {
    const tool = tools.find((tl) => tl.id === ops[op].toolId);
    setOps((cur) => ({
      ...cur,
      [op]: { ...cur[op], ...recommend(op, tool, material, thickness, t), custom: false },
    }));
  }

  function chooseTool(op: CncOp, toolId: string) {
    const tool = tools.find((tl) => tl.id === toolId);
    // cambiare utensile ricalcola i consigliati (velocita'/passate dipendono dalla fresa)
    setOps((cur) => ({
      ...cur,
      [op]: { ...cur[op], ...recommend(op, tool, material, thickness, t), toolId, custom: false },
    }));
  }

  const enabledOps = OPS.filter((op) => ops[op].enabled);
  const unsafe = material && !material.safe;

  async function generate() {
    if (!file || !machineId || enabledOps.length === 0) return;
    setBusy(true);
    setError("");
    setJob(null);
    setGcode("");
    const plan: JobPlan = {
      operations: enabledOps.map((op) => ({
        type: op,
        tool_id: ops[op].toolId,
        depth: ops[op].depth,
        stepdown: ops[op].stepdown,
        feed: ops[op].feed,
      })),
      material_id: materialId || undefined,
      origin,
    };
    try {
      const j = await api.createGuidedJob("cnc", file, machineId, plan);
      setJob(j);
      setGcode(await api.gcode(j.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const checklist = useMemo(() => {
    const toolNames = enabledOps
      .map((op) => tools.find((tl) => tl.id === ops[op].toolId)?.name)
      .filter(Boolean);
    return [
      t("Il materiale è fissato bene al piano (morsetti, viti o biadesivo) e i morsetti sono lontani dal percorso della fresa."),
      t("Ho montato l'utensile giusto ({{tools}}) ben serrato nella pinza.", { tools: toolNames.join(", ") || t("fresa") }) +
        (enabledOps.length > 1
          ? t(" Tra un'operazione e l'altra la macchina si ferma per il cambio utensile.")
          : ""),
      origin === "bottom_left"
        ? t("Ho azzerato X e Y sull'angolo in basso a sinistra del materiale.")
        : t("Ho azzerato X e Y nel punto che corrisponde allo zero del disegno."),
      t("Ho azzerato Z sulla superficie del materiale (sonda, oppure foglio di carta tra fresa e materiale)."),
      t("Ho occhiali di protezione, aspirazione/aria accesa, capelli e maniche raccolti, mani lontane dalla fresa."),
      t("So dov'è il pulsante di arresto e resto vicino alla macchina durante il lavoro."),
    ];
  }, [enabledOps, ops, tools, origin, t]);

  const preview = job?.preview ?? null;

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <p className="overline">{t("PRODUZIONE")}</p>
          <h1>{t("Fresatura CNC")}</h1>
          <p className="sub">
            {tab === "pcb"
              ? t("Progetta una basetta PCB (contorno, fori e piste) dalle misure e preparala per la fresa: contorno e fori vengono fresati, le piste incise.")
              : tab === "macchina"
                ? t("Controlla la macchina: leggi lo stato, invia comandi (pausa, stop, ritorno a casa…) e regola al volo la velocità di avanzamento e del mandrino.")
                : t("Ricava un pezzo da una lastra (legno, MDF, plexiglass…) partendo da un disegno 2D. Segui i passi: i valori consigliati sono già compilati e spiegati.")}
          </p>
        </div>
        <div className="actions">
          <div className="tabs">
            <button type="button" className={tab === "guida" ? "tab tab-active" : "tab"} onClick={() => setTab("guida")}>
              {t("Guidata")}
            </button>
            <button type="button" className={tab === "pcb" ? "tab tab-active" : "tab"} onClick={() => setTab("pcb")}>
              {t("PCB")}
            </button>
            <button type="button" className={tab === "macchina" ? "tab tab-active" : "tab"} onClick={() => setTab("macchina")}>
              {t("Macchina")}
            </button>
          </div>
        </div>
      </div>

      {/* PcbTab resta sempre montato (solo nascosto): misure, fori e SVG
          sopravvivono al cambio tab; la tab guidata non subisce effetti
          (stato in CncPage, render condizionale invariato). */}
      <div style={{ display: tab === "pcb" ? "" : "none" }}>
        <PcbTab machines={machines} machineId={machineId} setMachineId={setMachineId} />
      </div>
      {/* MachineTab resta sempre montato (solo nascosto): lo stato letto
          sopravvive al cambio tab (comandi e override). */}
      <div style={{ display: tab === "macchina" ? "" : "none" }}>
        <MachineTab machines={machines} machineId={machineId} setMachineId={setMachineId} />
      </div>
      {tab === "guida" && (
        <>
      <details className="panel guided-intro">
        <summary>{t("Vengo dalla stampa 3D: cosa cambia con la CNC?")}</summary>
        <ul>
          <li>
            <Trans i18nKey="cnc.intro1" defaults="<b>Si toglie materiale invece di aggiungerlo:</b> la fresa (una punta che gira veloce) scava una lastra fissata al piano." components={{ b: <strong /> }} />
          </li>
          <li>
            <Trans i18nKey="cnc.intro2" defaults="<b>Lo zero lo decidi tu:</b> prima di partire porti la fresa sull'angolo del materiale (X/Y) e sulla sua superficie (Z) e lo &quot;azzeri&quot;. Sulla stampante 3D lo fa l'homing da solo." components={{ b: <strong /> }} />
          </li>
          <li>
            <Trans i18nKey="cnc.intro3" defaults="<b>Profondità e passate:</b> la fresa non scende tutta in una volta, ma a strati (come i layer, al contrario)." components={{ b: <strong /> }} />
          </li>
          <li>
            <Trans i18nKey="cnc.intro4" defaults="<b>Il pezzo va bloccato:</b> se si muove si rovina il lavoro o si rompe la fresa. Non c'è un piatto che &quot;tiene&quot; come il primo layer." components={{ b: <strong /> }} />
          </li>
          <li>
            <Trans i18nKey="cnc.intro5" defaults="<b>Il file giusto è un disegno 2D</b> (DXF o SVG in millimetri), non un modello 3D (STL)." components={{ b: <strong /> }} />
          </li>
        </ul>
      </details>

      <Step n={1} title={t("Scegli la macchina")}>
        <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
          {machines.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </select>
        {machine && (
          <div className="muted">
            {t("Area di lavoro {{x}} × {{y}} mm, corsa Z {{z}} mm · mandrino max {{rpm}} giri/min", {
              x: machine.bed.x,
              y: machine.bed.y,
              z: machine.bed.z,
              rpm: machine.spindle?.max_rpm ?? "?",
            })}
            {typeof machine.work_origin === "string" ? t(" · origine: {{o}}", { o: machine.work_origin }) : ""}
          </div>
        )}
      </Step>

      <Step
        n={2}
        title={t("Carica il disegno")}
        help={t("Un disegno 2D in millimetri: DXF (da Fusion 360, LibreCAD, FreeCAD…) oppure SVG (da Inkscape, Illustrator…).")}
      >
        <div className="cnc-dropzone">
          <input
            type="file"
            accept=".dxf,.svg"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setSourceMeta(null);
            }}
          />
          <div className="cnc-dropzone-caption">{t("Scegli un file DXF/SVG in millimetri")}</div>
        </div>
        {file && sourceMeta && <SourceBanner meta={sourceMeta} fileName={file.name} />}
        {file && !sourceMeta && <div className="muted">{t("File scelto: {{name}}", { name: file.name })}</div>}
        <Why>
          <Trans
            i18nKey="cnc.whyDesign"
            defaults="Ogni forma chiusa diventa un pezzo da ritagliare; le forme dentro un'altra forma sono trattate come fori. Le linee aperte vengono seguite così come sono. Se il rettangolo è fatto di 4 linee separate va bene lo stesso: vengono unite automaticamente.<br/><b>Colori:</b> se nel disegno usi linee <red>rosse</red> per ciò che va ritagliato e <blu>blu</blu> per ciò che va inciso, ogni operazione lavora solo sulle sue linee (come in LightBurn). Le linee di altri colori vengono usate da tutte le operazioni."
            components={{ b: <strong />, br: <br />, red: <span style={{ color: "var(--err)" }} />, blu: <span style={{ color: "var(--info)" }} /> }}
          />
        </Why>
      </Step>

      <Step n={3} title={t("Materiale")}>
        <div className="guided-row">
          <label>
            {t("Materiale")}
            <select
              value={materialId}
              onChange={(e) => {
                setMaterialId(e.target.value);
                const m = materials.find((x) => x.id === e.target.value);
                if (m?.thickness) setThickness(m.thickness);
              }}
            >
              {materials.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                  {m.safe ? "" : " ⚠"}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("Spessore reale (mm)")}
            <input
              type="number"
              min={0.5}
              step={0.1}
              value={thickness}
              onChange={(e) => setThickness(Number(e.target.value) || 0)}
            />
          </label>
        </div>
        {unsafe && <div className="status-warn">⚠ {material?.notes || t("Materiale non sicuro.")}</div>}
        <div className="muted">
          {t("Non conosci il materiale?")}{" "}
          <a href="/materiali" target="_blank" rel="noreferrer">{t("Guida materiali ↗")}</a>
        </div>
        <Why>
          {t("Lo spessore decide la profondità del taglio passante: misuralo con un calibro, le lastre \"da 3 mm\" spesso sono 2,8 o 3,2 mm.")}
        </Why>
      </Step>

      <Step
        n={4}
        title={t("Cosa vuoi fare?")}
        help={t("Puoi sceglierne più di una: vengono eseguite in quest'ordine, con una pausa per cambiare utensile. Il ritaglio è sempre l'ultimo, così il pezzo resta fermo finché non è finito.")}
      >
        {OPS.map((op) => {
          const st = ops[op];
          const choices = toolsFor(op, tools);
          const tool = tools.find((tl) => tl.id === st.toolId);
          const rec = recommend(op, tool, material, thickness, t);
          return (
            <div key={op} className={st.enabled ? "guided-op guided-op-on" : "guided-op"}>
              <label className="guided-op-head">
                <input
                  type="checkbox"
                  checked={st.enabled}
                  onChange={(e) => patchOp(op, { enabled: e.target.checked }, false)}
                />
                <strong>{t(OP_INFO[op].title)}</strong>
              </label>
              <div className="muted">{t(OP_INFO[op].what)}</div>
              {st.enabled && (
                <>
                  <label>
                    {t("Utensile")}
                    <select value={st.toolId} onChange={(e) => chooseTool(op, e.target.value)}>
                      {choices.map((tl) => (
                        <option key={tl.id} value={tl.id}>
                          {tl.name} (⌀ {tl.diameter} mm)
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="guided-rec">
                    {st.custom ? (
                      <>
                        {t("Valori personalizzati.")}{" "}
                        <button className="btn btn-ghost" onClick={() => resetOp(op)}>
                          {t("Torna ai consigliati")}
                        </button>
                      </>
                    ) : (
                      rec.why
                    )}
                  </div>
                  <details className="guided-why">
                    <summary>{t("Avanzate")}</summary>
                    <div className="guided-row">
                      <label>
                        {t("Profondità totale (mm)")}
                        <input
                          type="number"
                          step={0.1}
                          min={0.1}
                          value={st.depth}
                          onChange={(e) => patchOp(op, { depth: Number(e.target.value) || 0 })}
                        />
                      </label>
                      <label>
                        {op === "drill" ? t("Beccata (mm)") : t("Per passata (mm, 0 = una sola)")}
                        <input
                          type="number"
                          step={0.1}
                          min={0}
                          value={st.stepdown}
                          onChange={(e) => patchOp(op, { stepdown: Number(e.target.value) || 0 })}
                        />
                      </label>
                      <label>
                        {op === "drill" ? t("Velocità discesa (mm/min)") : t("Avanzamento (mm/min)")}
                        <input
                          type="number"
                          step={50}
                          min={10}
                          value={st.feed}
                          onChange={(e) => patchOp(op, { feed: Number(e.target.value) || 0 })}
                        />
                      </label>
                    </div>
                  </details>
                </>
              )}
            </div>
          );
        })}
        <div className="guided-op guided-op-off">
          <strong>{t("Svuota un'area (tasca)")}</strong>{" "}
          <span className="badge badge-muted">{t("presto disponibile")}</span>
          <div className="muted">
            {t("Per ora non è supportata: per ribassare un'area usa un altro CAM.")}
          </div>
        </div>
      </Step>

      <Step n={5} title={t("Dove si trova lo zero?")}>
        <label className="guided-radio">
          <input
            type="radio"
            checked={origin === "bottom_left"}
            onChange={() => setOrigin("bottom_left")}
          />
          <span>
            <Trans i18nKey="cnc.origin1" defaults="<b>Angolo in basso a sinistra del materiale</b> (consigliato): il disegno viene spostato in modo che il lavoro parta poco dentro quell'angolo." components={{ b: <strong /> }} />
          </span>
        </label>
        <label className="guided-radio">
          <input type="radio" checked={origin === "design"} onChange={() => setOrigin("design")} />
          <span>
            <Trans i18nKey="cnc.origin2" defaults="<b>Coordinate del disegno</b>: usa lo zero così come è nel file CAD (per chi ha già posizionato il disegno)." components={{ b: <strong /> }} />
          </span>
        </label>
      </Step>

      <div className="panel">
        <button
          className="btn btn-primary"
          onClick={generate}
          disabled={busy || !file || !machineId || enabledOps.length === 0}
        >
          {busy ? t("Calcolo del percorso…") : t("Genera il percorso utensile")}
        </button>
        {!file && <span className="muted"> {t("Carica prima un disegno (passo 2).")}</span>}
        {file && enabledOps.length === 0 && (
          <span className="muted"> {t("Scegli almeno un'operazione (passo 4).")}</span>
        )}
        {error && <div className="status-err">{error}</div>}
      </div>

      {!(job && preview) && (
        <div className="empty">
          <div className="empty-title">{t("Nessun percorso utensile generato")}</div>
          <div className="empty-sub">{t("Carica un DXF/SVG per iniziare")}</div>
        </div>
      )}
      {job && preview && (
        <>
          <div className="panel">
            <h3>{t("Risultato")}</h3>
            <div className="muted">
              {preview.design_size &&
                t("Disegno {{w}} × {{h}} mm · ", { w: preview.design_size.width, h: preview.design_size.height })}
              {preview.bounds &&
                t("percorso utensile {{w}} × {{h}} mm (da X{{minx}} Y{{miny}} a X{{maxx}} Y{{maxy}}) · ", {
                  w: preview.bounds.width,
                  h: preview.bounds.height,
                  minx: preview.bounds.min_x,
                  miny: preview.bounds.min_y,
                  maxx: preview.bounds.max_x,
                  maxy: preview.bounds.max_y,
                })}
              {t("circa {{min}} min", { min: Math.max(1, Math.round(preview.est_time_min ?? 0)) })}
            </div>
            <WarningList warnings={preview.warnings} />
          </div>
          <div className="grid2">
            <div className="panel">
              <h3>{t("Anteprima 3D")}</h3>
              <ToolpathViewer preview={preview} mode="cnc" />
              <div className="legend">
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-rapid" /> {t("spostamento a vuoto")}
                </span>
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-cut" /> {t("taglio")}
                </span>
              </div>
            </div>
            <RunPanel
              process="cnc"
              machineId={machineId}
              jobId={job.id}
              gcode={gcode}
              filename={`${baseName(job.name)}${String(machine?.file_extension ?? ".nc")}`}
              checklist={checklist}
            />
          </div>
          <div className="panel">
            <button className="btn btn-ghost" onClick={() => setShowGcode((v) => !v)}>
              {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
            </button>
            {showGcode && <pre className="gcode">{gcode}</pre>}
          </div>
        </>
      )}
        </>
      )}
    </section>
  );
}
