import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type FdmChecks, type Overview, type QueueItem } from "../../api/client";
import { compatibleProcesses } from "../../api/formats";
import type { Preview, SiteDetail, SiteResult } from "../../types";
import type { FdmJob } from "../fdm/types";
import type { Spool } from "../fdm/SpoolMapping";
import ProjectPlates from "../fdm/ProjectPlates";
import { projectStore, useProject } from "../fdm/projectStore";
import StartSheet from "../queue/StartSheet";
import { cleanName, errText, fmtMin, grams, rememberSlot } from "../queue/overview";
import { filamentPreset, qualityPreset, type Quality } from "./presets";

// Dal file (o da un modello trovato online) alla stampa, in tre schermate:
// modello, scelte, avvio o coda.

const QUALITIES: [Quality, string][] = [
  ["draft", "Bozza"],
  ["normal", "Normale"],
  ["fine", "Fine"],
  ["strong", "Resistente"],
];
const MATERIALS = ["PLA", "PETG", "TPU", "ABS", "ASA"];
const PREP = "fabcompass.phone.prep";
const PRINTER = "fabcompass.phone.printer";

// resta in memoria passando da una sezione all'altra
let draftFile: File | null = null;

/** Modello pronto da un'altra pagina: «Stampa» si apre già sulle scelte. */
export function openInPrintTab(f: File) {
  draftFile = f;
  store(PREP, "");
}

/** Stampa già in preparazione (una calibrazione): «Stampa» si apre su quella. */
export function openPrepared(jobId: string) {
  draftFile = null;
  store(PREP, jobId);
}

function stored(key: string): string {
  try {
    return localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}
function store(key: string, v: string) {
  try {
    if (v) localStorage.setItem(key, v);
    else localStorage.removeItem(key);
  } catch {
    /* archivio del browser non disponibile */
  }
}

function PickModel({ onFile }: { onFile: (f: File) => void }) {
  const { t } = useTranslation();
  const [q, setQ] = useState("");
  const [results, setResults] = useState<SiteResult[] | null>(null);
  const [detail, setDetail] = useState<SiteDetail | null>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const seq = useRef(0);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  async function search() {
    if (q.trim().length < 2) return;
    const n = ++seq.current;
    setBusy("search");
    setErr("");
    setDetail(null);
    try {
      const r = await api.sitesSearch(q.trim(), 1, 12);
      if (n === seq.current) setResults(r.results.filter((x) => x.kind === "3d_model"));
    } catch (e) {
      if (n === seq.current) setErr(errText(e));
    } finally {
      if (n === seq.current) setBusy("");
    }
  }
  async function open(r: SiteResult) {
    const n = ++seq.current;
    setBusy(`${r.source}${r.id}`);
    setErr("");
    try {
      const d = await api.sitesDetail(r.source, r.id);
      if (n === seq.current) setDetail(d);
    } catch (e) {
      if (n === seq.current) setErr(errText(e));
    } finally {
      if (n === seq.current) setBusy("");
    }
  }
  async function take(d: SiteDetail, id: string) {
    setBusy(id);
    setErr("");
    try {
      const { file } = await api.sitesFile(d.source, d.id, "fdm", id);
      if (alive.current) onFile(file);
    } catch (e) {
      if (alive.current) setErr(errText(e));
    } finally {
      if (alive.current) setBusy("");
    }
  }

  if (detail) {
    const files = detail.files.filter((f) => compatibleProcesses(f.format).includes("fdm"));
    return (
      <>
        <button type="button" className="m-back" onClick={() => setDetail(null)}>
          ‹ {t("Risultati")}
        </button>
        <h1>{detail.title}</h1>
        <p className="muted">{[detail.author, detail.license].filter(Boolean).join(" · ")}</p>
        {err && <div className="status-err">{err}</div>}
        {files.length > 0 ? (
          <>
            <h2>{t("Quale file stampi?")}</h2>
            {files.map((f) => (
              <button key={f.id} type="button" className="m-link" disabled={busy !== ""} onClick={() => void take(detail, f.id)}>
                <span className="q-name">{f.name}</span>
                <span className="muted">{busy === f.id ? t("Scarico…") : f.format.toUpperCase()}</span>
              </button>
            ))}
          </>
        ) : (
          <p>{t("Questo progetto non ha file stampabili (STL, 3MF o OBJ).")}</p>
        )}
        {detail.url && (
          <a href={detail.url} target="_blank" rel="noreferrer">
            {t("Vedi la pagina del modello")}
          </a>
        )}
      </>
    );
  }
  return (
    <>
      <h1>{t("Nuova stampa")}</h1>
      {/* niente «accept»: su iPhone nasconderebbe STL e 3MF */}
      <label className="btn btn-primary m-upload">
        {t("Scegli un file dal telefono")}
        <small>STL · 3MF · OBJ</small>
        <input
          type="file"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (!f) return;
            if (!/\.(stl|3mf|obj|ply)$/i.test(f.name)) setErr(t("«{{n}}» non è un modello 3D: servono STL, 3MF o OBJ.", { n: f.name }));
            else onFile(f);
          }}
        />
      </label>
      <Link to="/m/copia" className="m-link">
        {t("Copia un oggetto con un video")} <span aria-hidden="true">›</span>
      </Link>
      <form
        className="m-search"
        onSubmit={(e) => {
          e.preventDefault();
          (document.activeElement as HTMLElement | null)?.blur();
          void search();
        }}
      >
        <input type="search" enterKeyHint="search" value={q} placeholder={t("Oppure cerca un modello online")} aria-label={t("Cerca un modello online")} onChange={(e) => setQ(e.target.value)} />
        <button type="submit" className="btn btn-secondary" disabled={busy === "search"}>
          {busy === "search" ? "…" : t("Cerca")}
        </button>
      </form>
      {err && <div className="status-err">{err}</div>}
      {busy === "search" && <p className="muted">{t("Cerco nei siti di modelli…")}</p>}
      {results && !results.length && busy !== "search" && <p className="muted">{t("Nessun modello trovato: prova con un'altra parola.")}</p>}
      <div className="m-results">
        {(results ?? []).map((r) => (
          <button key={`${r.source}${r.id}`} type="button" className="m-result" disabled={busy !== ""} onClick={() => void open(r)}>
            {r.thumbnail ? <img src={r.thumbnail} alt="" loading="lazy" referrerPolicy="no-referrer" onError={(e) => (e.currentTarget.style.visibility = "hidden")} /> : <span className="m-noimg" />}
            <span className="q-name">{busy === `${r.source}${r.id}` ? t("Apro…") : r.title}</span>
          </button>
        ))}
      </div>
    </>
  );
}

function Field({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="m-field">
      <legend>{title}</legend>
      <div className="m-chips">{children}</div>
    </fieldset>
  );
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" className={on ? "m-chip on" : "m-chip"} aria-pressed={on} onClick={onClick}>
      {children}
    </button>
  );
}

type Presets = Awaited<ReturnType<typeof api.fdmPresets>>;

function Options({ file, data, onJob, onBack, onProject }: { file: File; data: Overview; onJob: (j: FdmJob) => void; onBack: () => void; onProject: () => void }) {
  const { t } = useTranslation();
  const printers = data.machines.filter((m) => m.process === "fdm");
  const [printer, setPrinter] = useState(() => {
    const last = stored(PRINTER);
    return printers.some((p) => p.id === last) ? last : (printers[0]?.id ?? "");
  });
  const [presets, setPresets] = useState<Presets | null>(null);
  const [spools, setSpools] = useState<Spool[]>([]);
  // «slot:N» = bobina caricata, altrimenti un materiale
  const [fil, setFil] = useState("");
  const [quality, setQuality] = useState<Quality>("normal");
  const [supports, setSupports] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!printer) return;
    let alive = true;
    setPresets(null);
    setSpools([]);
    setFil("");
    setErr("");
    void Promise.all([
      api.fdmPresets(printer),
      api
        .printerFilaments(printer)
        .then((r) => r.filaments.filter((s) => s.type))
        .catch(() => [] as Spool[]),
    ])
      .then(([p, s]) => {
        if (!alive) return;
        setPresets(p);
        setSpools(s);
        setFil(s.length ? `slot:${s[0].slot}` : "PLA");
      })
      .catch((e) => alive && setErr(errText(e)));
    return () => {
      alive = false;
    };
  }, [printer]);

  const spool = spools.find((s) => `slot:${s.slot}` === fil);
  const type = spool?.type ?? fil;
  const process = presets?.available ? qualityPreset(presets.process, presets.default_process, quality) : null;
  const filament = presets?.available ? filamentPreset(presets.filament, presets.default_filament, type) : null;
  const noProfile = !!presets?.available && !!type && !filament;

  async function prepare() {
    setBusy(true);
    setErr("");
    try {
      const j = await api.createFdmJob(file, printer, supports ? "on" : "off", supports ? "tree" : undefined, {
        process: process ?? undefined,
        filament: filament ?? undefined,
      });
      store(PRINTER, printer);
      if (spool) rememberSlot(j.id, String(spool.slot));
      onJob(j);
    } catch (e) {
      setErr(errText(e));
      setBusy(false);
    }
  }

  return (
    <>
      <button type="button" className="m-back" onClick={onBack}>
        ‹ {t("Cambia modello")}
      </button>
      <h1 className="q-name">{file.name}</h1>
      {printers.length > 1 && (
        <button type="button" className="m-link" onClick={onProject}>
          {t("Stampalo su più stampanti")} <span aria-hidden="true">›</span>
        </button>
      )}
      {!printers.length && (
        <p>
          {t("Nessuna stampante 3D fra le tue macchine.")} <Link to="/profiles">{t("Aggiungile dai Profili")}</Link>
        </p>
      )}
      <Field title={t("Stampante")}>
        {printers.map((p) => (
          <Chip key={p.id} on={p.id === printer} onClick={() => setPrinter(p.id)}>
            {p.name}
          </Chip>
        ))}
      </Field>
      {!presets && !err && printer && <p className="muted">{t("Leggo le bobine caricate…")}</p>}
      {presets && (
        <>
          <Field title={spools.length ? t("Bobina caricata") : t("Materiale")}>
            {spools.length
              ? spools.map((s) => (
                  <Chip key={String(s.slot)} on={fil === `slot:${s.slot}`} onClick={() => setFil(`slot:${s.slot}`)}>
                    <i className="q-dot" style={{ background: s.color ?? "transparent" }} />
                    <span>
                      {s.type}
                      <small>{s.label}</small>
                    </span>
                  </Chip>
                ))
              : MATERIALS.map((x) => (
                  <Chip key={x} on={fil === x} onClick={() => setFil(x)}>
                    {x}
                  </Chip>
                ))}
          </Field>
          {noProfile && <div className="status-err">{t("Non trovo un profilo per {{m}}: prepara questa stampa dalla pagina completa Stampa 3D.", { m: type })}</div>}
          {presets.available && (
            <Field title={t("Qualità")}>
              {QUALITIES.filter(([k]) => qualityPreset(presets.process, presets.default_process, k)).map(([k, label]) => (
                <Chip key={k} on={quality === k} onClick={() => setQuality(k)}>
                  {t(label)}
                </Chip>
              ))}
            </Field>
          )}
          <Field title={t("Supporti")}>
            <Chip on={!supports} onClick={() => setSupports(false)}>
              {t("Senza")}
            </Chip>
            <Chip on={supports} onClick={() => setSupports(true)}>
              {t("Con supporti")}
            </Chip>
          </Field>
          <p className="muted small">{t("Se non sai, lascia «Senza»: controllo io se servono.")}</p>
        </>
      )}
      {err && <div className="status-err">{err}</div>}
      <button type="button" className="btn btn-primary q-wide" disabled={!presets || busy || noProfile} onClick={() => void prepare()}>
        {busy ? t("Carico il modello…") : t("Prepara la stampa")}
      </button>
    </>
  );
}

function Prepared({ jobId, data, refresh, onRetry, onReset }: { jobId: string; data: Overview; refresh: () => void; onRetry: (() => void) | null; onReset: () => void }) {
  const { t } = useTranslation();
  const [job, setJob] = useState<FdmJob | null>(null);
  const [checks, setChecks] = useState<FdmChecks | null>(null);
  const [pv, setPv] = useState<Preview | null>(null);
  const [gone, setGone] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [start, setStart] = useState<QueueItem | null>(null);
  const [done, setDone] = useState<"queued" | "started" | "">("");
  const ready = job?.status === "ready" || job?.status === "sent";

  // si riprende da dove era anche se il telefono si e' bloccato nel mezzo
  useEffect(() => {
    let id = 0;
    let stop = false;
    let miss = 0;
    const loop = async () => {
      try {
        const j = await api.fdmJob(jobId);
        if (stop) return;
        miss = 0;
        setJob(j);
        if (j.status === "ready" || j.status === "sent") {
          api
            .fdmPreview(jobId)
            .then((p) => !stop && setPv(p))
            .catch(() => undefined);
          api
            .fdmChecks(jobId)
            .then((c) => !stop && setChecks(c))
            .catch(() => undefined);
          return;
        }
        if (j.status !== "draft") return;
      } catch (e) {
        if (stop) return;
        if (++miss > 5) {
          setGone(errText(e));
          return;
        }
      }
      id = window.setTimeout(() => void loop(), 1500);
    };
    void loop();
    return () => {
      stop = true;
      window.clearTimeout(id);
    };
  }, [jobId]);
  const closeStart = useCallback(() => setStart(null), []);

  const m = data.machines.find((x) => x.id === job?.machine_id);
  const free = m?.status.state === "idle";

  async function queue(then: "queued" | "start") {
    if (!job) return;
    setBusy(true);
    setErr("");
    try {
      const r = await api.queueAdd(job.id);
      refresh();
      const item = Object.values(r.queues)
        .flat()
        .find((i) => i.job_id === job.id);
      if (then === "start" && item) setStart(item);
      else setDone("queued");
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  }

  const inProject = !!useProject()?.rows.some((r) => r.jobId === jobId);
  const again = (
    <button type="button" className="btn btn-secondary q-wide" onClick={onReset}>
      {inProject ? t("Torna ai piatti del progetto") : t("Nuova stampa")}
    </button>
  );
  if (gone || (job && !ready && job.status !== "draft"))
    return (
      <>
        <h1>{t("Preparazione non riuscita")}</h1>
        <div className="status-err">{gone || job?.error || t("Il modello non si è potuto preparare.")}</div>
        {onRetry && (
          <button type="button" className="btn btn-primary q-wide" onClick={onRetry}>
            {t("Cambia le scelte")}
          </button>
        )}
        {again}
      </>
    );
  if (!job || !ready)
    return (
      <>
        <h1>{t("Preparo la stampa…")}</h1>
        <div className="q-bar m-wait">
          <span />
        </div>
        <p className="muted">{t("Di solito ci vuole meno di un minuto. Puoi anche chiudere: la ritrovi qui.")}</p>
      </>
    );
  const g = grams(pv?.filament_g);
  // nelle prove di calibrazione le parti sospese sono volute
  const test = /_prova_[a-z]+\./.test(job.name);
  const needs = !test && checks && !checks.supports_enabled && checks.overhangs?.needs_support;
  return (
    <>
      <h1>{done === "started" ? t("Stampa avviata") : done === "queued" ? t("Messa in coda") : t("Pronta")}</h1>
      <div className="q-card">
        <span className="q-name">{cleanName(job.name)}</span>
        <div className="m-facts">
          <div>
            <span>{t("Tempo")}</span>
            <strong>{fmtMin(pv?.est_time_min) || "—"}</strong>
          </div>
          <div>
            <span>{t("Filamento")}</span>
            <strong>{g ? `${g} g` : "—"}</strong>
          </div>
        </div>
        <span className="muted">{m?.name}</span>
      </div>
      {!done && needs && (
        <div className="m-alert">
          {t("Questo pezzo ha parti sospese nel vuoto: senza supporti potrebbe venire male.")}
          {onRetry && (
            <button type="button" className="btn btn-secondary" onClick={onRetry}>
              {t("Rifai scegliendo «Con supporti»")}
            </button>
          )}
        </div>
      )}
      {err && <div className="status-err">{err}</div>}
      {done === "" && (
        <>
          <button type="button" className={free ? "btn btn-primary q-wide" : "btn btn-secondary q-wide"} disabled={!free || busy} onClick={() => void queue("start")}>
            {free ? t("Avvia ora") : t("Stampante non libera")}
          </button>
          <button type="button" className={free ? "btn btn-secondary q-wide" : "btn btn-primary q-wide"} disabled={busy} onClick={() => void queue("queued")}>
            {t("Metti in coda")}
          </button>
        </>
      )}
      {done === "queued" && (
        <Link to="/m/code" className="btn btn-primary q-wide">
          {t("Vedi le code")}
        </Link>
      )}
      {done !== "" && test && <p>{t("Quando è finita, tocca l'ingranaggio accanto alla stampante: scegli il pezzo venuto meglio e il valore resta salvato.")}</p>}
      {done === "started" && m && (
        <Link to={`/m/macchine/${encodeURIComponent(m.id)}`} className="btn btn-primary q-wide">
          {t("Guarda la stampante")}
        </Link>
      )}
      {again}
      {start && m && (
        <StartSheet
          machineId={m.id}
          item={start}
          onClose={closeStart}
          onStarted={() => {
            setDone("started");
            refresh();
          }}
        />
      )}
    </>
  );
}

export default function PrintTab({ data, refresh }: { data: Overview; refresh: () => void }) {
  const [file, setFileState] = useState<File | null>(draftFile);
  const [jobId, setJobId] = useState(() => stored(PREP));
  const { t } = useTranslation();
  const plates = useProject();
  const [opening, setOpening] = useState(false);
  const [err, setErr] = useState("");
  function setFile(f: File | null) {
    draftFile = f;
    setFileState(f);
    setErr("");
  }
  async function openProject(f: File) {
    setOpening(true);
    setErr("");
    try {
      await projectStore.open(f);
      setFile(null);
    } catch (e) {
      setErr(errText(e));
    } finally {
      setOpening(false);
    }
  }
  // un progetto con più piatti va al suo elenco: un piatto per stampante
  useEffect(() => {
    if (!file || !/\.3mf$/i.test(file.name)) return;
    let alive = true;
    setOpening(true);
    api
      .fdmProjectInfo(file)
      .then((p) => {
        if (!alive) return;
        if ((p.plates ?? 1) > 1) void openProject(file);
        else setOpening(false);
      })
      .catch(() => alive && setOpening(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [file]);
  function setPrep(id: string) {
    store(PREP, id);
    setJobId(id);
  }
  if (jobId)
    return (
      <Prepared
        key={jobId}
        jobId={jobId}
        data={data}
        refresh={refresh}
        onRetry={file ? () => setPrep("") : null}
        onReset={() => {
          setFile(null);
          setPrep("");
        }}
      />
    );
  if (file && opening) return <p className="muted">{t("Leggo i piatti del progetto…")}</p>;
  if (file)
    return (
      <>
        {err && <div className="status-err">{err}</div>}
        <Options file={file} data={data} onJob={(j) => setPrep(j.id)} onBack={() => setFile(null)} onProject={() => void openProject(file)} />
      </>
    );
  if (plates) return <ProjectPlates onOpen={setPrep} />;
  return <PickModel onFile={setFile} />;
}
