import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type FdmPreviewColor, type QrParams, type QrPreview } from "../../api/client";
import { RunPanel, baseName } from "../../components/Guided";
import type { FdmJob, FdmMachine } from "./types";
import { useFdmPolling } from "./useFdmPolling";
import StlPreview from "./StlPreview";

// Generatore QR 3D (FDM): da un testo/URL l'engine (modulo qr3d + segno)
// genera l'STL in codice (piastra base + moduli estrusi). "Genera
// anteprima" -> POST /api/fdm/qr/preview (200 {stl_b64, ...} o 422 col
// motivo); "Avvia job" -> POST /api/fdm/qr/job (202 draft) e poi lo stesso
// polling del flusso FDM (useFdmPolling) fino a ready/error.

// Checklist prima di stampare: stesse voci del flusso FDM (chiavi i18n
// esistenti, duplicate qui per non accoppiare il componente a FdmPage).
const FDM_CHECKLIST = [
  "Il piatto è pulito (niente polvere o ditate: si pulisce con alcol isopropilico) e libero da stampe precedenti.",
  "È caricato il filamento giusto (materiale e colore) e ce n'è abbastanza per tutta la stampa.",
  "Nulla ostacola i movimenti della testina e del piatto.",
  "Resto a guardare il primo strato: deve essere ben schiacciato e attaccato al piatto.",
];

export default function QrGenerator() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [engineError, setEngineError] = useState("");

  // Testo/URL e misure come testo: campo vuoto = default dell'engine
  // (height 12, cell 2, quiet 4, base 2).
  const [text, setText] = useState("");
  const [height, setHeight] = useState("12");
  const [cell, setCell] = useState("2");
  const [quiet, setQuiet] = useState("4");
  const [base, setBase] = useState("2");
  // Campi colore/modo (engine PreviewColorIn): rilievo (default) = STL
  // completa, piano = solo la base piatta (altezza ridotta); colore = 3MF
  // a 2 colori (rilievo) o PNG del disegno piatto (piano).
  const [mode, setMode] = useState<"rilievo" | "piano">("rilievo");
  const [color, setColor] = useState(false);
  const [baseColor, setBaseColor] = useState("#e0e0e0");
  const [featureColor, setFeatureColor] = useState("#111111");

  const [preview, setPreview] = useState<QrPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");

  const [job, setJob] = useState<FdmJob | null>(null);
  const [jobGcode, setJobGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobError, setJobError] = useState("");
  const { poll, elapsed, resetElapsed } = useFdmPolling();

  // Guardia unmount: blocca gli update di stato dopo l'abbandono della pagina.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // Macchine FDM: stessa selezione di FdmPage (filtro client-side per
  // process "fdm" su GET /api/machines, che restituisce tutte le macchine).
  useEffect(() => {
    api
      .machines()
      .then((m) => {
        const fdm = m.filter((x) => x.process === "fdm") as FdmMachine[];
        if (!alive.current) return;
        setMachines(fdm);
        setMachineId((cur) => cur || fdm[0]?.id || "");
      })
      .catch(() => {
        if (!alive.current) return;
        setEngineError(t("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`."));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Parametri per l'engine: i campi vuoti o non numerici restano assenti,
  // l'engine applica i suoi default. Testo vuoto = niente anteprima.
  const params = useMemo<QrParams | null>(() => {
    const trimmed = text.trim();
    if (!trimmed) return null;
    const num = (s: string): number | undefined => {
      const n = Number.parseFloat(s.replace(",", "."));
      return Number.isFinite(n) ? n : undefined;
    };
    const q = Number.parseInt(quiet, 10);
    return {
      text: trimmed,
      height: num(height),
      cell: num(cell),
      quiet: Number.isFinite(q) ? q : undefined,
      base: num(base),
    };
  }, [text, height, cell, quiet, base]);

  async function generatePreview() {
    if (!params) return;
    setPreviewBusy(true);
    setPreviewError("");
    try {
      const pc: FdmPreviewColor = {
        mode,
        ...(color
          ? { color: true, base_color: baseColor, feature_color: featureColor }
          : { color: false }),
      };
      const r = await api.qrPreview({ ...params, ...pc });
      if (!alive.current) return;
      setPreview(r);
    } catch (e) {
      if (!alive.current) return;
      setPreview(null);
      setPreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setPreviewBusy(false);
    }
  }

  // 202 draft + worker in background (stesso contratto di POST
  // /api/fdm/jobs): si polla fino a ready/error col polling condiviso.
  async function startJob() {
    if (!params || !machineId) return;
    setJobBusy(true);
    setJobError("");
    setJob(null);
    setJobGcode("");
    setShowGcode(false);
    resetElapsed();
    try {
      const j = await api.qrJob(params, machineId);
      if (!alive.current) return;
      setJob(j);
      await poll(j.id, {
        onTimeout: () => setJobError(t("Timeout nello slicing (lavorazione non completata).")),
        onError: (message) => setJobError(message),
        onDone: async (jd) => {
          if (!alive.current) return;
          setJob(jd);
          if (jd.status === "ready") {
            const gc = await api.fdmGcode(jd.id);
            if (!alive.current) return;
            setJobGcode(gc);
          } else {
            setJobError(jd.error ?? t("La generazione del job è fallita."));
          }
        },
      });
    } catch (e) {
      if (!alive.current) return;
      setJobError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setJobBusy(false);
    }
  }

  const machine = machines.find((m) => m.id === machineId);
  const ready = params !== null && machineId !== "";
  const stlUrl = preview ? "data:application/octet-stream;base64," + preview.stl_b64 : "";
  // Nome file 3MF/PNG: stesso stem della STL con estensione .3mf/.png.
  const colorStem = preview ? preview.filename.replace(/\.stl$/i, "") : "";

  return (
    <>
      {engineError && (
        <div className="status-err">
          {engineError}
          <div className="small">{t("Verifica che l'engine sia in esecuzione sul PC, poi riprova.")}</div>
        </div>
      )}
      {machines.length === 0 && !engineError && (
        <div className="status-warn">{t("Nessuna stampante FDM disponibile: aggiungi un profilo FDM in Profili.")}</div>
      )}

      <div className="grid2">
        <div className="panel">
          <h3>{t("Generatore QR 3D")}</h3>
          <p className="muted">
            {t("Incolla un testo o un URL e l'engine genera il QR 3D in codice (piastra base + moduli estrusi). I campi vuoti usano il valore di default.")}
          </p>

          <label>
            {t("Testo / URL")}
            <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          <div className="muted">{t("Il contenuto del QR: un URL, un testo o un codice.")}</div>

          <div className="guided-row">
            <label>
              {t("Altezza (mm)")}
              <input type="number" min={0.1} step={0.5} value={height} onChange={(e) => setHeight(e.target.value)} />
            </label>
            <label>
              {t("Modulo (mm)")}
              <input type="number" min={0.5} step={0.5} value={cell} onChange={(e) => setCell(e.target.value)} />
            </label>
            <label>
              {t("Zona silenziosa (moduli)")}
              <input type="number" min={0} step={1} value={quiet} onChange={(e) => setQuiet(e.target.value)} />
            </label>
          </div>
          <div className="guided-row">
            <label>
              {t("Base (mm)")}
              <input type="number" min={0.5} step={0.5} value={base} onChange={(e) => setBase(e.target.value)} />
            </label>
          </div>
          <div className="muted">
            {t("Default: altezza 12, modulo 2, zona silenziosa 4, base 2. L'altezza deve essere maggiore della base.")}
          </div>


          <div className="guided-row">
            <label>
              {t("Modalità")}
              <select
                value={mode}
                onChange={(e) => setMode(e.target.value as "rilievo" | "piano")}
              >
                <option value="rilievo">{t("Rilievo")}</option>
                <option value="piano">{t("Piano")}</option>
              </select>
            </label>
            <label>
              {t("Colore")}
              <select
                value={color ? "si" : "no"}
                onChange={(e) => setColor(e.target.value === "si")}
              >
                <option value="no">{t("No")}</option>
                <option value="si">{t("Sì")}</option>
              </select>
            </label>
          </div>
          {color && (
            <div className="guided-row">
              <label>
                {t("Colore base")}
                <input type="color" value={baseColor} onChange={(e) => setBaseColor(e.target.value)} />
              </label>
              <label>
                {t("Colore QR / testo")}
                <input type="color" value={featureColor} onChange={(e) => setFeatureColor(e.target.value)} />
              </label>
            </div>
          )}
          <div className="muted">
            {t("Modalità piano = solo la base piatta (senza rilievo): la STL resta piatta e l'altezza si riduce.")}
          </div>
          <button className="btn btn-primary" onClick={() => void generatePreview()} disabled={!ready || previewBusy}>
            {previewBusy ? t("Calcolo dell'anteprima…") : t("Genera anteprima")}
          </button>
          {previewError && (
            <div className="status-err">
              {previewError}
              <div className="small">{t("Verifica il testo/URL e i valori: i campi vuoti o non numerici usano i default dell'engine.")}</div>
            </div>
          )}
        </div>

        <div className="panel" style={{ background: "var(--panel-2)" }}>
          <h3>{t("Anteprima")}</h3>
          {preview ? (
            <div>
              {preview.base_stl_b64 && preview.features_stl_b64 ? (
                <>
                  <StlPreview
                    stlB64={preview.stl_b64}
                    parts={[
                      { stlB64: preview.base_stl_b64, colorHex: baseColor },
                      { stlB64: preview.features_stl_b64, colorHex: featureColor },
                    ]}
                  />
                  <div className="muted">
                    {t("Anteprima a 2 colori: la base e il rilievo (QR/testo) sono mostrati con i due colori scelti (stessa suddivisione del 3MF).")}
                  </div>
                </>
              ) : (
                <StlPreview stlB64={preview.stl_b64} />
              )}
              <div className="muted">
                {t("Pezzo {{w}} × {{d}} × {{h}} mm", {
                  w: preview.width_mm,
                  d: preview.depth_mm,
                  h: preview.height_mm,
                })}
              </div>
              <a className="btn btn-secondary" href={stlUrl} download={preview.filename}>
                {t("Scarica la STL ({{name}})", { name: preview.filename })}
              </a>
              {preview.color_3mf_b64 && (
                <div>
                  <a
                    className="btn btn-secondary"
                    href={"data:application/octet-stream;base64," + preview.color_3mf_b64}
                    download={colorStem + ".3mf"}
                  >
                    {t("Scarica 3MF a colori ({{name}})", { name: colorStem + ".3mf" })}
                  </a>
                  <div className="muted">
                    {t("Il 3MF si stampa in 2 colori con FDM multicolore (2 filamenti: base + QR/testo).")}
                  </div>
                </div>
              )}
              {preview.png_b64 && (
                <div>
                  <img
                    src={"data:image/png;base64," + preview.png_b64}
                    alt={preview.filename}
                    style={{ maxWidth: "100%", border: "1px solid var(--border)", borderRadius: 8 }}
                  />
                  <a
                    className="btn btn-secondary"
                    href={"data:image/png;base64," + preview.png_b64}
                    download={colorStem + ".png"}
                  >
                    {t("Scarica PNG ({{name}})", { name: colorStem + ".png" })}
                  </a>
                  <div className="muted">
                    {t("Il PNG è il disegno piatto a colori (base + QR/testo) per la stampa in 2D.")}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="empty">
              <div className="empty-title">{t("Nessuna anteprima")}</div>
              <div className="empty-sub">{t("Imposta il testo e premi \"Genera anteprima\" per vedere le dimensioni e scaricare la STL.")}</div>
            </div>
          )}
          {previewError && (
            <div className="status-err">
              {previewError}
              <div className="small">{t("Verifica il testo/URL e i valori: i campi vuoti o non numerici usano i default dell'engine.")}</div>
            </div>
          )}
        </div>
      </div>

      <div className="panel">
        <label>
          {t("Macchina (FDM)")}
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
            {t("Bed {{x}}×{{y}}×{{z}} mm · nozzle {{nozzle}} mm · slicer: {{slicer}}", {
              x: machine.bed.x,
              y: machine.bed.y,
              z: machine.bed.z,
              nozzle: machine.nozzle?.diameter ?? "?",
              slicer: machine.slicer?.executable ?? "OrcaSlicer",
            })}
          </div>
        )}
        <button className="btn btn-secondary" onClick={() => void startJob()} disabled={!ready || jobBusy}>
          {jobBusy ? t("Sto sliceando… ({{s}}s)", { s: elapsed }) : t("Avvia job")}
        </button>
        {!ready && <span className="muted"> {t("Imposta il testo e scegli una stampante.")}</span>}
        {jobError && (
          <div className="status-err">
            {jobError}
            <div className="small">{t("Verifica i parametri e la macchina, poi riprova.")}</div>
          </div>
        )}
      </div>

      {job && (
        <div className="panel">
          <h3>
            {t("Job")} <span className="muted">{t(" · stato {{status}}", { status: job.status })}</span>
          </h3>
          <div className="muted">
            {t("Id job: {{id}}", { id: job.id })} · {machine?.name ?? job.machine_id}
          </div>
          {job.status === "ready" && jobGcode && (
            <div className="status-ok">
              {t("G-code pronto: {{n}} righe", { n: jobGcode.split("\n").length })}
            </div>
          )}
        </div>
      )}

      {job && job.status === "ready" && jobGcode && (
        <>
          <RunPanel
            process="fdm"
            machineId={job.machine_id}
            jobId={job.id}
            gcode={jobGcode}
            filename={baseName(job.name) + ".gcode"}
            checklist={FDM_CHECKLIST.map((s) => t(s))}
          />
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
