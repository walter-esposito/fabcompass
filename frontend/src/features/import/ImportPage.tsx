import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { MachineProfile, Preview, Process, SupportsMode } from "../../types";
import JobCard from "../../components/JobCard";
import { Step, useIncomingFile } from "../../components/Guided";
import SupportsToggle from "../../components/SupportsToggle";
import type { ImportJob } from "./types";
import { useFdmPolling } from "../fdm/useFdmPolling";
import "./import.css";

// Dimensione file in KB/MB (lista file del form e allegati).
function fmtSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

// Badge stato job: stessa mappatura semantica di JobCard (failed/error →
// .badge-no, done/ready → .badge-ok, sent/running → .badge-warn, resto muted).
function jobStatusClass(status: string): string {
  if (status === "failed" || status === "error") return "badge-no";
  if (status === "done" || status === "ready") return "badge-ok";
  if (status === "running" || status === "sent") return "badge-warn";
  return "badge-muted";
}

const PROC_LABEL: Record<string, string> = { fdm: "Stampa 3D", cnc: "CNC", laser: "Laser" };

export default function ImportPage() {
  const { t } = useTranslation();
  // --- Form (stato senza job) ---
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [machineId, setMachineId] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [title, setTitle] = useState("");
  const [author, setAuthor] = useState("");
  const [license, setLicense] = useState("");
  const [tags, setTags] = useState("");
  const [instructions, setInstructions] = useState("");
  const [finishing, setFinishing] = useState("");
  const [operations, setOperations] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [supports, setSupports] = useState<SupportsMode>("auto");
  // --- Job card (stato con job preparato) ---
  const [job, setJob] = useState<ImportJob | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [gcode, setGcode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // File arrivato da Cerca (es. "File NC" di Makerables): precompila file e
  // metadati del progetto (link, titolo, autore, licenza).
  useIncomingFile(({ file, meta }) => {
    setFiles([file]);
    if (meta?.url) setSourceUrl(meta.url);
    if (meta?.title) setTitle(meta.title);
    if (meta?.author) setAuthor(meta.author);
    if (meta?.license) setLicense(meta.license);
    setJob(null);
  });
  // Polling + contatore secondi del draft FDM (hook condiviso, come FdmPage).
  const { poll, elapsed, resetElapsed } = useFdmPolling();

  // Guardia unmount: blocca ogni update di stato dopo l'abbandono della
  // pagina (StrictMode-safe: al rimount lo stato riparte da zero e il
  // ticker del polling viene sempre smontato nel finally).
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
        // Tutte le macchine, TUTTI i processi (l'import e' multi-processo):
        // nessun filtro client-side, a differenza di CNC/laser/FDM.
        if (!alive.current) return;
        setMachines(m);
        setMachineId((cur) => cur || m[0]?.id || "");
      })
      .catch(() => {
        if (!alive.current) return;
        setError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova."));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // CNC/laser (201): pronto subito. Qui si riprendono detail + preview +
  // gcode dagli endpoint processuali (la preview non e' mai nel body del
  // job).
  async function loadReady(process: Process, id: string): Promise<void> {
    const [detail, pv, gc] = await Promise.all([
      api.importJob(process, id),
      api.importPreview(process, id),
      api.importGcode(process, id),
    ]);
    if (!alive.current) return;
    setJob(detail);
    setPreview(pv);
    setGcode(gc);
  }

  // Submit form -> POST /api/imports/prepare (multipart).
  async function prepare() {
    if (files.length === 0 || !machineId) return;
    setBusy(true);
    setError("");
    setJob(null);
    setPreview(null);
    setGcode("");
    resetElapsed();
    try {
      const form = new FormData();
      form.append("machine_id", machineId);
      // Campi opzionali: si aggiungono solo se compilati.
      if (sourceUrl.trim()) form.append("source_url", sourceUrl.trim());
      if (title.trim()) form.append("title", title.trim());
      if (author.trim()) form.append("author", author.trim());
      if (license.trim()) form.append("license", license.trim());
      if (tags.trim()) form.append("tags", tags.trim());
      if (instructions.trim()) form.append("instructions", instructions.trim());
      if (finishing.trim()) form.append("finishing", finishing.trim());
      if (operations.trim()) form.append("operations", operations.trim());
      // Tutti i file sotto la STESSA chiave "files" (append multipli).
      for (const f of files) form.append("files", f);

      // Supporti: solo per le macchine FDM (per cnc/laser il parametro va
      // omesso, l'engine lo ignora).
      const isFdm =
        machines.find((m) => m.id === machineId)?.process === "fdm";
      const j = await api.importPrepare(form, isFdm ? supports : undefined);
      if (!alive.current) return;
      setJob(j);
      if (j.status === "draft") {
        // FDM: 202, slicing in background.
        await poll(j.id, {
          onTimeout: () =>
            setError(t("Preparazione troppo lunga: il modello è molto grande o l'elaborazione è lenta. Riprova.")),
          onError: (message) => setError(message),
          onDone: async (jd) => {
            if (!alive.current) return;
            setJob(jd);
            if (jd.status === "ready") {
              // Ready: solo ora si caricano preview + gcode.
              const [pv, gc] = await Promise.all([
                api.importPreview("fdm", jd.id),
                api.importGcode("fdm", jd.id),
              ]);
              if (!alive.current) return;
              setPreview(pv);
              setGcode(gc);
            }
          },
        });
      } else {
        // CNC/laser: 201, pronto subito.
        await loadReady(j.process, j.id);
      }
    } catch (e) {
      if (!alive.current) return;
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  const machine = machines.find((m) => m.id === machineId);
  const jobError = job?.error ?? "";
  // Card job visibile solo a job pronto: il FDM draft (slicing in corso)
  // mostra solo il contatore sul pulsante del form.
  const cardReady = job !== null && jobError === "" && job.status !== "draft";
  const slicing = busy && job?.status === "draft";

  return (
    <section className="page">
      <header className="page-head">
        <div>
          <div className="overline">{t("Risorse")}</div>
          <h1>{t("Importa progetto")}</h1>
          <p className="sub">
            {t("Importa un progetto (es. da Makerables) con file, istruzioni e allegati: FabCompass lo prepara per la macchina scelta, ti mostra l'anteprima 3D e da qui puoi provare l'invio o mandarlo davvero alla macchina.")}
          </p>
        </div>
      </header>

      {job && (
        <div className="import-jobline">
          <span className="muted">{t("Lavoro:")}</span>
          <strong>{job.name}</strong>
          <span className={`badge badge-${job.process}`}>{job.process}</span>
          <span className={`badge ${jobStatusClass(job.status)}`}>{job.status}</span>
        </div>
      )}

      {/* ---------------- FORM a passi (2026-11-21) ---------------- */}
      <Step
        n={1}
        title={t("Il file del progetto")}
        help={t("Il file scaricato dal sito: G-code o .nc già pronti, un disegno 2D (DXF) per CNC e laser, un modello 3D (STL, 3MF, OBJ, PLY) per la stampa. Puoi aggiungere anche il PDF delle istruzioni.")}
      >
        <input
          type="file"
          multiple
          accept=".nc,.gcode,.tap,.mpg,.dxf,.stl,.obj,.3mf,.ply,.pdf"
          aria-label={t("File del progetto")}
          onChange={(e) => setFiles(e.target.files ? Array.from(e.target.files) : [])}
        />
        <div className="muted small">{t("Formati: .nc .gcode .tap .mpg .dxf .stl .obj .3mf .ply .pdf")}</div>
        {files.length > 0 && (
          <ul className="filelist">
            {files.map((f, i) => (
              <li key={`${f.name}-${i}`}>
                <span className="file-name" title={f.name}>
                  {f.name}
                </span>
                <span className="file-meta">{fmtSize(f.size)}</span>
                <button
                  className="mini"
                  type="button"
                  onClick={() => setFiles(files.filter((_, idx) => idx !== i))}
                >
                  {t("rimuovi")}
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="muted small">
          {t("Non hai ancora il file?")} <Link to="/cerca">{t("Cercalo nei portali")}</Link>
        </div>
      </Step>

      <Step n={2} title={t("La macchina")}>
        <select value={machineId} onChange={(e) => setMachineId(e.target.value)} aria-label={t("Macchina")}>
          {machines.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name} · {t(PROC_LABEL[m.process] ?? m.process)}
            </option>
          ))}
        </select>
        {machine && (
          <div className="machine-line">
            <span className={`badge badge-${machine.process}`}>{t(PROC_LABEL[machine.process] ?? machine.process)}</span>
            <span className="muted">
              {t("Area di lavoro {{x}} × {{y}} × {{z}} mm", { x: machine.bed.x, y: machine.bed.y, z: machine.bed.z })}
            </span>
          </div>
        )}
        {machine?.process === "fdm" && <SupportsToggle value={supports} onChange={setSupports} />}
        {machine && machine.process !== "fdm" && (
          <details className="guided-why">
            <summary>{t("Opzioni avanzate (solo per i disegni DXF)")}</summary>
            <label>
              {t("Operazioni (separate da virgola)")}
              <input
                value={operations}
                onChange={(e) => setOperations(e.target.value)}
                placeholder={t("default: profile (cnc) / engrave_2d,profile (laser) — usato solo per DXF")}
              />
            </label>
          </details>
        )}
      </Step>

      <Step
        n={3}
        title={
          <>
            {t("Da dove viene")} <span className="muted small">({t("facoltativo")})</span>
          </>
        }
        help={t("Link, autore e licenza restano associati al lavoro: utile per ritrovarlo e per rispettare la licenza. Se arrivi da Cerca sono già compilati.")}
      >
        <div className="form-grid">
          <label>
            {t("URL del progetto")}
            <input
              value={sourceUrl}
              onChange={(e) => setSourceUrl(e.target.value)}
              placeholder="https://www.makerables.com/..."
            />
          </label>
          <label>
            {t("Titolo")}
            <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={t("es. Portamonete in legno")} />
          </label>
          <label>
            {t("Autore")}
            <input value={author} onChange={(e) => setAuthor(e.target.value)} placeholder={t("es. GabrielMaker")} />
          </label>
          <label>
            {t("Licenza")}
            <input value={license} onChange={(e) => setLicense(e.target.value)} placeholder="es. CC BY-NC-ND 4.0" />
          </label>
        </div>
        <details className="guided-why" open={!!(instructions || finishing || tags)}>
          <summary>{t("Istruzioni, finitura e tag")}</summary>
          <div className="form-grid">
            <label>
              {t("Istruzioni (dal progetto o PDF)")}
              <textarea rows={4} value={instructions} onChange={(e) => setInstructions(e.target.value)} />
            </label>
            <label>
              {t("Finitura / post-elaborazione")}
              <textarea rows={4} value={finishing} onChange={(e) => setFinishing(e.target.value)} />
            </label>
            <label className="span2">
              {t("Tag")}
              <input
                value={tags}
                onChange={(e) => setTags(e.target.value)}
                placeholder="es. multiple-tools, finishing-required"
              />
            </label>
          </div>
        </details>
      </Step>

      <div className="panel import-go">
        <button
          className="btn btn-primary"
          onClick={prepare}
          disabled={busy || files.length === 0 || !machineId}
        >
          {busy
            ? slicing
              ? t("Preparo la stampa… ({{s}} s)", { s: elapsed })
              : t("Preparazione…")
            : t("Prepara il lavoro")}
        </button>
        {!busy && files.length === 0 && <span className="muted small">{t("Scegli prima il file (passo 1).")}</span>}
        {error && (
          <div className="import-err">
            <div className="status-err">{error}</div>
            <div className="import-hint">
              {t("Se il progetto non si trova o il download non riesce, scarica il file dal sito e caricalo qui, oppure usa la pagina")}{" "}
              <Link to="/cerca" className="import-link">
                {t("Cerca")}
              </Link>
              {"."}
            </div>
          </div>
        )}
      </div>

      {/* Errore slicing del job FDM importato */}
      {jobError && (
        <div className="panel import-err-panel">
          <h3>{t("Errore OrcaSlicer")}</h3>
          <div className="status-err">{jobError}</div>
          <div className="import-hint">
            {t("Controlla che OrcaSlicer sia installato (variabile ORCASLICER_PATH) e che il file sia valido, poi riprova.")}
          </div>
        </div>
      )}

      {/* ---------------- JOB CARD (job pronto) ---------------- */}
      {cardReady && job && (
        <JobCard
          key={job.id}
          job={job}
          preview={preview}
          gcode={gcode}
          onRefreshGcode={async () =>
            setGcode(await api.importGcode(job.process, job.id))
          }
          source={
            job.source
              ? {
                  head: job.source.title ? (
                    <div className="source-title">{job.source.title}</div>
                  ) : undefined,
                  url: job.source.url,
                  author: job.source.author,
                  license: job.source.license,
                  tags: job.source.tags ?? [],
                }
              : null
          }
        />
      )}
    </section>
  );
}