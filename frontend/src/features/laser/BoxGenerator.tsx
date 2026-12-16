import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type BoxFlatPreview, type BoxParams } from "../../api/client";
import type { Job, MachineProfile } from "../../types";
import { RunPanel, WarningList, baseName } from "../../components/Guided";
import Wizard from "../../components/Wizard";
// ToolpathViewer e' condiviso col percorso CNC: qui si riusa in modalita' laser.
import ToolpathViewer from "../cnc/ToolpathViewer";
import BambuSuiteExport from "./BambuSuiteExport";
import FrameButton from "./FrameButton";

// Generatore di casse (laser): da larghezza/profondita'/altezza + spessore
// (e kerf + misura dita) l'engine genera la piattina 2D a diti incrociati.
// "Prepara il lavoro" crea il job laser da quella piattina (stessi RunPanel e preview
// 3D del toolpath del flusso disegno). La 3D della cassa assemblata e' in v2.

// Numero mm da campo testo (accetta sia il punto che la virgola).
function parseMm(s: string): number {
  const n = Number.parseFloat(s.replace(",", "."));
  return Number.isFinite(n) ? n : NaN;
}

export default function BoxGenerator() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [machineId, setMachineId] = useState("");
  const [error, setError] = useState("");
  const widthRef = useRef<HTMLInputElement>(null);

  // Misure come testo, cosi' si lascia un campo vuoto = auto.
  const [width, setWidth] = useState("120");
  const [depth, setDepth] = useState("90");
  const [height, setHeight] = useState("50");
  const [thickness, setThickness] = useState("3");
  const [kerf, setKerf] = useState("0.1");
  const [fingerSize, setFingerSize] = useState("");
  const [lid, setLid] = useState(false);
  // Divisori interni (engine boxgen, 2026-11-07): 0 = nessuno; l'UI limita a
  // 12 e l'engine 422 se la cassa non contiene i pannelli. 2026-11-12: layout (Nessuno/Verticali/Orizzontali/Incrociati) -> dividers + dividers_horiz.
  const [layout, setLayout] = useState("Nessuno");
  // Contatori come testo (stesso pattern dei campi misure), default 1.
  const [dividersV, setDividersV] = useState("1");
  const [dividersH, setDividersH] = useState("1");

  const [preview, setPreview] = useState<BoxFlatPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const reqRef = useRef(0);

  const [sheetIdx, setSheetIdx] = useState(0);
  // un lavoro per foglio (la cassa non sta tutta sul piano)
  const [jobs, setJobs] = useState<Job[]>([]);
  const [jobIdx, setJobIdx] = useState(0);
  const job: Job | null = jobs[jobIdx] ?? null;
  const [jobGcode, setJobGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobError, setJobError] = useState("");

  const machine = machines.find((m) => m.id === machineId);

  useEffect(() => {
    api
      .machines()
      .then((m) => {
        // i galvo (B4, UV, Monport) non usano il G-code: solo nella scheda Cristallo
        const laser = m.filter((x) => x.process === "laser" && !x.gcode_dialect.endsWith("_galvo"));
        setMachines(laser);
        setMachineId((cur) => cur || laser[0]?.id || "");
      })
      .catch(() =>
        setError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova.")),
      );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Parametri validi: larghezza/profondita'/altezza/spessore > 0.
  const params = useMemo<BoxParams | null>(() => {
    const w = parseMm(width);
    const d = parseMm(depth);
    const h = parseMm(height);
    const th = parseMm(thickness);
    if ([w, d, h, th].some((n) => !Number.isFinite(n) || n <= 0)) return null;
    const k = parseMm(kerf);
    const f = parseMm(fingerSize);
    const dv = Math.round(parseMm(dividersV));
    const dh = Math.round(parseMm(dividersH));
    return {
      width: w,
      depth: d,
      height: h,
      thickness: th,
      kerf: Number.isFinite(k) ? k : undefined,
      finger_size: Number.isFinite(f) ? f : null,
      lid,
      dividers: layout === "Verticali" || layout === "Incrociati" ? (Number.isFinite(dv) && dv > 0 ? Math.min(12, dv) : 0) : 0,
      dividers_horiz: layout === "Orizzontali" || layout === "Incrociati" ? (Number.isFinite(dh) && dh > 0 ? Math.min(12, dh) : 0) : 0,
    };
  }, [width, depth, height, thickness, kerf, fingerSize, lid, layout, dividersV, dividersH]);

  // Anteprima live: debounce 400 ms + scarto delle risposte vecchie.
  useEffect(() => {
    if (!params) {
      setPreview(null);
      setPreviewError("");
      setPreviewLoading(false);
      return;
    }
    setPreviewLoading(true);
    const id = ++reqRef.current;
    const timer = setTimeout(() => {
      api
        .laserBox(params, machineId)
        .then((r) => {
          if (id !== reqRef.current) return;
          setPreview(r);
          setSheetIdx((i) => Math.min(i, Math.max(0, (r.sheets?.length ?? 1) - 1)));
          setPreviewError("");
        })
        .catch((e) => {
          if (id !== reqRef.current) return;
          setPreviewError(e instanceof Error ? e.message : String(e));
        })
        .finally(() => {
          if (id === reqRef.current) setPreviewLoading(false);
        });
    }, 400);
    return () => clearTimeout(timer);
  }, [params, machineId]);

  // 202: il job e' creato in background; si aspetta fino a ready/failed.
  async function waitForReady(jobId: string, tries = 20, waitMs = 900): Promise<Job> {
    for (let i = 0; i < tries; i++) {
      const j = await api.laserJob(jobId);
      if (j.status === "ready") return j;
      if (j.status === "failed") throw new Error(t("La preparazione non è riuscita."));
      await new Promise((r) => setTimeout(r, waitMs));
    }
    throw new Error(t("Il lavoro non è pronto: riprova."));
  }

  async function startJob() {
    if (!params || !machineId) return;
    setJobBusy(true);
    setJobError("");
    setJobs([]);
    setJobIdx(0);
    setJobGcode("");
    setShowGcode(false);
    try {
      const created = await api.laserBoxJob(params, machineId);
      const ids = created.job_ids?.length ? created.job_ids : [created.job_id];
      const all: Job[] = [];
      for (const id of ids) all.push(await waitForReady(id));
      setJobs(all);
      setJobGcode(await api.laserGcode(all[0].id));
    } catch (e) {
      setJobError(e instanceof Error ? e.message : String(e));
    } finally {
      setJobBusy(false);
    }
  }

  const checklist = useMemo(
    () => [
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
    ],
    [machine, t],
  );

  const ready = params && machineId;
  const sheets = preview?.sheets ?? [];
  const shownIdx = Math.min(sheetIdx, Math.max(0, sheets.length - 1));
  const shown = sheets[shownIdx];

  async function pickJob(i: number) {
    setJobIdx(i);
    setShowGcode(false);
    setJobGcode("");
    try {
      setJobGcode(await api.laserGcode(jobs[i].id));
    } catch (e) {
      setJobError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <>
      {error && <div className="status-err">{error}</div>}
      {machines.length === 0 && !error && (
        <div className="status-warn">{t("Nessun laser disponibile: aggiungi un profilo laser in Profili.")}</div>
      )}
      <Wizard
        steps={[
          {
            title: t("Misure"),
            content: (
              <>
          <p className="muted">
            {t("Misure in millimetri. La piattina (il taglio piatto da cui ricavi la cassa) si aggiorna da sola; 'Misura dita' vuota = dimensione calcolata in automatico.")}
          </p>

          <div className="guided-row">
            <label>
              {t("Larghezza (mm)")}
              <input ref={widthRef} type="number" min={1} value={width} onChange={(e) => setWidth(e.target.value)} />
            </label>
            <label>
              {t("Profondità (mm)")}
              <input type="number" min={1} value={depth} onChange={(e) => setDepth(e.target.value)} />
            </label>
            <label>
              {t("Altezza (mm)")}
              <input type="number" min={1} value={height} onChange={(e) => setHeight(e.target.value)} />
            </label>
          </div>
          <div className="guided-row">
            <label>
              {t("Spessore (mm)")}
              <input type="number" min={0.1} step={0.1} value={thickness} onChange={(e) => setThickness(e.target.value)} />
            </label>
            <label>
              {t("Spessore del taglio – kerf (mm)")}
              <input type="number" min={0} step={0.05} value={kerf} onChange={(e) => setKerf(e.target.value)} />
            </label>
            <label>
              {t("Misura dita (mm, vuoto = auto)")}
              <input type="number" min={1} step={1} value={fingerSize} onChange={(e) => setFingerSize(e.target.value)} />
            </label>
          </div>
          <div className="note status-warn">
            {t("Il kerf (larghezza del taglio del raggio) viene compensato sulla piattina: i pannelli si assemblano a misura senza gioco.")}
          </div>
              </>
            ),
          },
          {
            title: t("Coperchio e divisori"),
            content: (
              <>
          <div className="guided-row">
            <label className="laser-check-row">
              <input type="checkbox" checked={lid} onChange={(e) => setLid(e.target.checked)} />
              <span>{t("Coperchio")}</span>
            </label>
          </div>
          <div className="seg" role="group" aria-label={t("Divisori interni")}>
            {(["Nessuno", "Verticali", "Orizzontali", "Incrociati"] as const).map((l) => (
              <button
                key={l}
                type="button"
                className={`seg-btn${layout === l ? " seg-btn-on" : ""}`}
                onClick={() => setLayout(l)}
              >
                {t(l)}
              </button>
            ))}
          </div>
          {layout === "Verticali" && (
            <div className="guided-row">
              <label>
                {t("Divisori verticali")}
                <input
                  type="number"
                  min={1}
                  max={12}
                  step={1}
                  value={dividersV}
                  onChange={(e) => setDividersV(e.target.value)}
                />
              </label>
            </div>
          )}
          {layout === "Orizzontali" && (
            <div className="guided-row">
              <label>
                {t("Divisori orizzontali")}
                <input
                  type="number"
                  min={1}
                  max={12}
                  step={1}
                  value={dividersH}
                  onChange={(e) => setDividersH(e.target.value)}
                />
              </label>
            </div>
          )}
          {layout === "Incrociati" && (
            <div className="guided-row">
              <label>
                {t("Verticali")}
                <input
                  type="number"
                  min={1}
                  max={12}
                  step={1}
                  value={dividersV}
                  onChange={(e) => setDividersV(e.target.value)}
                />
              </label>
              <label>
                {t("Orizzontali")}
                <input
                  type="number"
                  min={1}
                  max={12}
                  step={1}
                  value={dividersH}
                  onChange={(e) => setDividersH(e.target.value)}
                />
              </label>
            </div>
          )}
          {layout === "Incrociati" && (
            <div className="muted">
              {t("I divisori incrociati si incastrano a croce con incavi a meta' altezza (verticali dal bordo basso, orizzontali da quello alto): il reticolo si assembla senza sovrapposizioni.")}
            </div>
          )}
              </>
            ),
          },
          {
            title: t("Il laser"),
            canNext: !!ready,
            blockedHint: t("Scegli un laser e imposta le misure."),
            content: (
              <>
          <label>
            {t("Macchina (laser)")}
            <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
              {machines.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
          {machine && (
            <div className="muted">
              {t("Area di lavoro {{x}} × {{y}} mm · potenza {{w}} W", {
                x: machine.bed.x,
                y: machine.bed.y,
                w: machine.laser?.max_power_w ?? "?",
              })}
            </div>
          )}
              </>
            ),
          },
        ]}
        changeNote={t("Se torni a un passo e cambi qualcosa, la piattina si aggiorna da sola: poi premi di nuovo «Prepara il lavoro».")}
        final={{
          title: t("Prepara e lavora"),
          content: (
            <>
              <div className="panel guided-step">
                <h3>
                  <span className="guided-n">4</span> {t("Prepara il lavoro")}
                </h3>
            <button className="btn btn-primary" onClick={startJob} disabled={!ready || jobBusy || previewLoading}>
              {jobBusy ? t("Preparo il lavoro…") : t("Prepara il lavoro")}
            </button>
            {!ready && <span className="muted"> {t("Scegli un laser e imposta le misure.")}</span>}
            {jobError && (
              <div className="status-err">
                {jobError}
                <div className="small">
                  {t("Se l'errore si ripete, riavvia FabCompass e riprova.")}
                </div>
              </div>
            )}
              </div>
              {job && job.preview && (
                <>
            <div className="panel">
              <h3>{t("Risultato")}</h3>
              <div className="status-ok">{t("Lavoro pronto: {{name}}", { name: baseName(job.name) })}</div>
              {jobs.length > 1 && (
                <>
                  <div className="muted">
                    {t("Un file per foglio: metti il materiale, taglia, poi passa al foglio dopo.")}
                  </div>
                  <div className="seg" role="group" aria-label={t("Fogli")}>
                    {jobs.map((j, i) => (
                      <button
                        key={j.id}
                        type="button"
                        className={`seg-btn${i === jobIdx ? " seg-btn-on" : ""}`}
                        onClick={() => pickJob(i)}
                      >
                        {t("Foglio {{n}}", { n: i + 1 })}
                      </button>
                    ))}
                  </div>
                </>
              )}
              <div className="muted">
                {job.preview.bounds &&
                  t("Percorso {{w}} × {{h}} mm · ", { w: job.preview.bounds.width, h: job.preview.bounds.height })}
                {t("circa {{min}} min", { min: Math.max(1, Math.round(job.preview.est_time_min ?? 0)) })}
              </div>
              <WarningList warnings={job.preview.warnings} />
            </div>
            <FrameButton jobId={job.id} machineId={machineId} />
            <RunPanel
              process="laser"
              machineId={machineId}
              jobId={job.id}
              gcode={jobGcode}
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
              <h3>{t("Anteprima")}</h3>
              {preview && sheets.length > 1 && (
                <>
                  <div className="status-warn">
                    {t("I pezzi non stanno tutti sul piano del laser: li ho divisi in {{n}} fogli. Taglia un foglio alla volta.", { n: sheets.length })}
                  </div>
                  <div className="seg" role="group" aria-label={t("Fogli")}>
                    {sheets.map((_s, i) => (
                      <button
                        key={i}
                        type="button"
                        className={`seg-btn${i === shownIdx ? " seg-btn-on" : ""}`}
                        onClick={() => setSheetIdx(i)}
                      >
                        {t("Foglio {{n}}", { n: i + 1 })}
                      </button>
                    ))}
                  </div>
                </>
              )}
              {preview && (
                <div className="muted">
                  {t("Piattina {{w}} × {{h}} mm", { w: shown?.width_mm ?? preview.width_mm, h: shown?.height_mm ?? preview.height_mm })}
                  {machine && sheets.length > 0 && ` · ${t("piano {{x}} × {{y}} mm", { x: machine.bed.x, y: machine.bed.y })}`}
                </div>
              )}
              {shown && <div className="small muted">{t("Pezzi: {{list}}", { list: shown.labels.map((l) => t(l)).join(", ") })}</div>}
              <div className="laser-box-preview">
                {previewLoading && !preview && <div className="muted">{t("Calcolo della piattina…")}</div>}
                {!preview && !previewLoading && previewError === "" && (
                  <div className="empty">
                    <div className="empty-title">{t("Nessuna piattina")}</div>
                    <div className="empty-sub">{t("Imposta le dimensioni per vedere la piattina.")}</div>
                    <button
                      type="button"
                      className="btn btn-secondary laser-empty-cta"
                      onClick={() => widthRef.current?.focus()}
                    >
                      {t("Imposta le misure")}
                    </button>
                  </div>
                )}
                {preview && (
                  <img
                    src={`data:image/svg+xml;utf8,${encodeURIComponent(shown?.svg ?? preview.svg)}`}
                    alt={preview.filename}
                    className="laser-box-img"
                  />
                )}
              </div>
              {previewError && <div className="status-err">{previewError}</div>}
              {preview && (
                <BambuSuiteExport
                  getSvg={async () => new Blob([shown?.svg ?? preview.svg], { type: "image/svg+xml" })}
                  filename={
                    sheets.length > 1
                      ? preview.filename.replace(/\.svg$/i, "") + `_foglio${shownIdx + 1}.svg`
                      : preview.filename
                  }
                  disabled={!!previewError}
                />
              )}
            </div>
            </div>
            {job && job.preview && (
              <>
          <div className="panel">
            <h3>{t("Anteprima 3D")}</h3>
            <ToolpathViewer preview={job.preview} mode="laser" />
            <div className="legend">
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-laser-on" /> {t("laser acceso")}
              </span>
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-rapid" /> {t("spostamento a vuoto")}
              </span>
            </div>
          </div>
          <div className="panel">
            <button className="btn btn-ghost" onClick={() => setShowGcode((v) => !v)}>
              {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
            </button>
            {showGcode && <pre className="gcode">{jobGcode}</pre>}
          </div>
              </>
            )}
          </div>
        }
      />
    </>
  );
}
