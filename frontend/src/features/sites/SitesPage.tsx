import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import { compatibleProcesses, formatHint, guidedProcesses } from "../../api/formats";
import type {
  MachineProfile,
  Preview,
  Process,
  SiteDetail,
  SiteResult,
  SiteSourceError,
  SupportsMode,
} from "../../types";
import JobCard from "../../components/JobCard";
import MakerablesPanel from "./MakerablesPanel";
import VinishLibrary from "./VinishLibrary";
import SupportsToggle from "../../components/SupportsToggle";
import type { SiteJob } from "./types";
import { useFdmPolling } from "../fdm/useFdmPolling";
import "./sites.css";

// esempi cliccabili sotto la barra (chi non sa cosa scrivere)
const EXAMPLES = ["vaso", "portachiavi", "scatola", "organizer da scrivania", "supporto telefono", "lampada", "gancio", "insegna"];

function sourceLabel(s: string): string {
  if (s === "snapmaker") return "Snapmaker";
  if (s === "makeronline") return "MakerOnline";
  if (s === "thingiverse") return "Thingiverse";
  if (s === "svgrepo") return "SVGRepo";
  if (s === "wikimedia") return "Wikimedia Commons";
  if (s === "makerworld") return "MakerWorld";
  if (s === "vinish") return "vinish.dev";
  return s;
}

// Le 6 fonti della ricerca combinata (riga informativa: la ricerca
// interroga sempre tutte le fonti, l'API non espone il filtro per fonte).
const SOURCES = [
  "snapmaker",
  "makeronline",
  "thingiverse",
  "svgrepo",
  "wikimedia",
  "makerworld",
  "vinish",
] as const;

// Errore 502 "assistito" dell'engine: la detail contiene "Scarica da
// <url> e usa la pagina Importa": non è un errore bloccante ma la
// procedura manuale prevista (login/token sul sito).
function isAssisted(msg: string): boolean {
  return /Scarica da\s+https?:\/\//i.test(msg);
}

// Dimensione file in KB/MB (lista file del pannello dettaglio).
function fmtSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

// URL contenuto in un errore engine (502 MakerOnline: la detail contiene
// hint + URL del sito): usato dal pulsante "apri sito".
function extractUrl(msg: string): string | null {
  const m = msg.match(/https?:\/\/[^\s"'<>]+/i);
  return m ? m[0] : null;
}

// Initials per il placeholder thumbnail (immagine assente o rotta).
function initials(title: string): string {
  const words = title.split(/\s+/).filter((w) => w.length > 0);
  if (words.length === 0) return "?";
  const first = words[0];
  if (words.length === 1) return first.slice(0, 2).toUpperCase();
  return (first.charAt(0) + words[1].charAt(0)).toUpperCase();
}

// Thumbnail 64px del risultato: img con onError -> box placeholder
// con le initials del titolo.
function Thumb({ src, title }: { src: string | null; title: string }) {
  const [broken, setBroken] = useState(false);
  if (!src || broken) {
    return (
      <div className="sites-thumb sites-thumb-ph" aria-hidden="true">
        {initials(title)}
      </div>
    );
  }
  return (
    <img
      className="sites-thumb"
      src={src}
      alt=""
      loading="lazy"
      onError={() => setBroken(true)}
    />
  );
}
// Portali i cui download si sbloccano con una credenziale personale.
const NEEDS_ACCOUNT = new Set(["thingiverse", "makeronline", "makerworld"]);

// Ricerca sul sito nel browser, quando dall'app il sito non risponde
// (rete bloccata dall'anti-bot o troppe richieste): si scarica il file a
// mano e lo si apre da Importa. Le protezioni dei siti non si aggirano.
const BROWSER_SEARCH: Record<string, (q: string) => string> = {
  thingiverse: (q) => `https://www.thingiverse.com/search?q=${encodeURIComponent(q)}&type=things`,
  svgrepo: (q) => `https://www.svgrepo.com/vectors/${encodeURIComponent(q.trim().replace(/\s+/g, "-"))}/`,
  makeronline: (q) => `https://www.makeronline.com/search?keyword=${encodeURIComponent(q)}`,
  snapmaker: (q) => `https://space.snapmaker.com/en/search?keyword=${encodeURIComponent(q)}`,
  wikimedia: (q) =>
    `https://commons.wikimedia.org/w/index.php?search=${encodeURIComponent(q + " filetype:svg")}`,
  makerworld: (q) => `https://makerworld.com/en/search/models?keyword=${encodeURIComponent(q)}`,
  vinish: () => "https://vinish.dev/free-3d-models/categories",
};

const GUIDED_LABEL: Record<Process, string> = {
  fdm: "Apri nella stampa 3D guidata",
  cnc: "Apri nella CNC guidata",
  laser: "Apri nel laser guidato",
};
export default function SitesPage() {
  const { t } = useTranslation();
  // --- Macchine (tutti i processi: il load puo' essere fdm/cnc/laser) ---
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [machinesError, setMachinesError] = useState("");
  // --- Ricerca ---
  const [query, setQuery] = useState("");
  const [lastQuery, setLastQuery] = useState(""); // testo dell'ultima ricerca inviata
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [searching, setSearching] = useState(false);
  const [searchHint, setSearchHint] = useState("");
  const [searchError, setSearchError] = useState("");
  const [results, setResults] = useState<SiteResult[] | null>(null);
  const [sourceErrors, setSourceErrors] = useState<SiteSourceError[]>([]);
  // --- Dettaglio + "Scarica e carica" ---
  const [selected, setSelected] = useState<SiteResult | null>(null);
  const [detail, setDetail] = useState<SiteDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [fileId, setFileId] = useState("");
  const [machineId, setMachineId] = useState("");
  const [supports, setSupports] = useState<SupportsMode>("auto");
  const [loadBusy, setLoadBusy] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [descExpanded, setDescExpanded] = useState(false);
  // Apertura nel percorso guidato (CNC/Laser/Stampa 3D)
  const navigate = useNavigate();
  const [openBusy, setOpenBusy] = useState<Process | null>(null);
  const [openError, setOpenError] = useState("");
  const [openProc, setOpenProc] = useState<Process | null>(null);
  // --- Card job (job creato dal load) ---
  const [job, setJob] = useState<SiteJob | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [gcode, setGcode] = useState("");

  // Polling + contatore secondi del draft FDM (hook condiviso, come
  // FdmPage/ImportPage).
  const { poll, elapsed, resetElapsed } = useFdmPolling();

  // Guardia unmount: blocca ogni update di stato dopo l'abbandono della
  // pagina (StrictMode-safe: al rimount lo stato riparte da zero).
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // Macchine (tutti i processi): necessarie al select del load.
  useEffect(() => {
    api
      .machines()
      .then((m) => {
        if (!alive.current) return;
        setMachines(m);
      })
      .catch(() => {
        if (!alive.current) return;
        setMachinesError(
          t("Il motore di calcolo non risponde: riavvia FabCompass e riprova."),
        );
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Dettaglio: fetch al click sul risultato. StrictMode-safe con
  // `cancelled` (doppio mount: la prima cleanup scarta il primo fetch).
  useEffect(() => {
    if (!selected) {
      setDetail(null);
      setDetailError("");
      setFileId("");
      setMachineId("");
      setJob(null);
      setPreview(null);
      setGcode("");
      resetElapsed();
      setLoadError("");
      setDescExpanded(false);
      return;
    }
    let cancelled = false;
    setDetailLoading(true);
    setDetailError("");
    setDetail(null);
    setFileId("");
    setMachineId("");
    setJob(null);
    setPreview(null);
    setGcode("");
    resetElapsed();
    setLoadError("");
    setDescExpanded(false);
    api
      .sitesDetail(selected.source, selected.id)
      .then((d) => {
        if (cancelled) return;
        setDetail(d);
        // Default: primo file della lista.
        setFileId(d.files[0] ? d.files[0].id : "");
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        setDetailError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selected, resetElapsed]);

  // Selezione macchina: tiene solo le macchine compatibili col formato
  // del file selezionato; se la scelta corrente non e' compatibile (o
  // e' vuota), default alla prima macchina compatibile.
  useEffect(() => {
    if (!detail || fileId === "") return;
    const f = detail.files.find((x) => x.id === fileId);
    if (!f) return;
    const procs = compatibleProcesses(f.format);
    const compat = machines.filter((m) => procs.includes(m.process));
    if (compat.length === 0) return;
    if (!compat.some((m) => m.id === machineId)) {
      setMachineId(compat[0].id);
    }
  }, [detail, fileId, machines, machineId]);
  // CNC/laser (201): pronto subito. Detail + preview + gcode dagli
  // endpoint processuali (la preview non e' mai nel body del job).
  async function loadReady(process: Process, id: string): Promise<void> {
    const [detailJob, pv, gc] = await Promise.all([
      api.importJob(process, id),
      api.importPreview(process, id),
      api.importGcode(process, id),
    ]);
    if (!alive.current) return;
    setJob(detailJob);
    setPreview(pv);
    setGcode(gc);
  }

  // "Scarica e carica" -> POST /api/sites/{source}/{id}/load.
  async function load() {
    if (!detail || fileId === "" || machineId === "" || loadBusy) return;
    setLoadBusy(true);
    setLoadError("");
    setJob(null);
    setPreview(null);
    setGcode("");
    resetElapsed();
    try {
      // Supporti: solo per le macchine FDM (per cnc/laser il parametro
      // va omesso, l'engine lo ignora).
      const sel = machines.find((m) => m.id === machineId);
      const r = await api.sitesLoad(
        detail.source,
        detail.id,
        machineId,
        fileId,
        sel?.process === "fdm" ? supports : undefined,
      );
      if (!alive.current) return;
      const j = r.job;
      setJob(j);
      if (j.status === "draft") {
        // FDM: 202, slicing in background.
        await poll(j.id, {
          onTimeout: () =>
            setLoadError(t("Preparazione troppo lunga: il modello è molto grande o l'elaborazione è lenta. Riprova.")),
          onError: (message) => setLoadError(message),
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
        await loadReady(r.process, j.id);
      }
    } catch (e) {
      if (!alive.current) return;
      setLoadError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setLoadBusy(false);
    }
  }
  // "Apri nella ... guidata": scarica il file tramite l'engine e apre la
  // pagina del processo con il file gia' scelto (materiale, operazioni,
  // supporti e valori consigliati si scelgono li', come per un file
  // proprio).
  async function openGuided(proc: Process) {
    if (!detail || fileId === "" || openBusy) return;
    setOpenBusy(proc);
    setOpenProc(proc);
    setOpenError("");
    try {
      const { file, meta } = await api.sitesFile(detail.source, detail.id, proc, fileId);
      if (!alive.current) return;
      navigate(`/${proc}`, { state: { incoming: { file, meta } } });
    } catch (e) {
      if (!alive.current) return;
      setOpenError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setOpenBusy(null);
    }
  }

  // Download automatico non possibile (login/token sul sito): l'utente
  // scarica il file dalla pagina del progetto e lo sceglie qui; si apre
  // la pagina guidata con i metadati del progetto (titolo/autore/licenza).
  function openManual(proc: Process, file: File | undefined) {
    if (!file || !detail) return;
    navigate(`/${proc}`, {
      state: {
        incoming: {
          file,
          meta: {
            source: detail.source,
            title: detail.title,
            author: detail.author,
            license: detail.license,
            url: detail.url,
          },
        },
      },
    });
  }

  // Ricerca combinata: vuoto/short (<2 caratteri) -> hint inline senza
  // richiesta; errori per-source -> chip di warning (risultati parziali
  // comunque mostrati); 502 con tutte le fonti fallite -> pannello
  // errore con la detail.
  // /cerca?q=... (ricerca "Cosa vuoi fare?"): cerca subito
  const [sp] = useSearchParams();
  const linkQ = sp.get("q");
  useEffect(() => {
    if (linkQ && linkQ.trim().length >= 2) {
      setQuery(linkQ);
      void doSearch(linkQ);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [linkQ]);

  async function doSearch(override?: string) {
    if (searching) return;
    const q = (override ?? query).trim();
    if (q.length < 2) {
      setSearchHint(t("La ricerca richiede almeno 2 caratteri."));
      return;
    }
    setSearchHint("");
    setLastQuery(q);
    setSearching(true);
    setSearchError("");
    setResults(null);
    setSourceErrors([]);
    setSelected(null);
    setPage(1);
    setHasMore(false);
    try {
      const r = await api.sitesSearch(q, 1);
      if (!alive.current) return;
      setResults(r.results);
      setSourceErrors(r.errors);
      setHasMore(Boolean(r.has_more));
    } catch (e) {
      if (!alive.current) return;
      setSearchError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setSearching(false);
    }
  }

  // Pagina successiva della stessa ricerca, aggiunta in fondo (senza doppioni).
  async function loadMore() {
    if (loadingMore || !lastQuery) return;
    setLoadingMore(true);
    try {
      const next = page + 1;
      const r = await api.sitesSearch(lastQuery, next);
      if (!alive.current) return;
      setResults((prev) => {
        const seen = new Set((prev ?? []).map((x) => `${x.source}:${x.id}`));
        return [...(prev ?? []), ...r.results.filter((x) => !seen.has(`${x.source}:${x.id}`))];
      });
      setSourceErrors(r.errors);
      setPage(next);
      setHasMore(Boolean(r.has_more));
    } catch (e) {
      if (!alive.current) return;
      setSearchError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setLoadingMore(false);
    }
  }
  // --- Derivati ---
  const selectedFile = detail
    ? detail.files.find((f) => f.id === fileId) ?? null
    : null;
  const compatMachines = selectedFile
    ? machines.filter((m) =>
        compatibleProcesses(selectedFile.format).includes(m.process),
      )
    : [];
  const selectedMachine = machines.find((m) => m.id === machineId);
  const guided = selectedFile ? guidedProcesses(selectedFile.format) : [];
  const openErrorUrl =
    openError !== "" ? (extractUrl(openError) ?? detail?.url ?? selected?.url ?? null) : null;
  const openAssisted = openError !== "" ? isAssisted(openError) : false;
  const jobError = job?.error ?? "";
  // Card job visibile solo a job pronto: il FDM draft (slicing in corso)
  // mostra solo il contatore sul pulsante del load.
  const cardReady = job !== null && jobError === "" && job.status !== "draft";
  const slicing = loadBusy && job?.status === "draft";
  const loadErrorUrl =
    loadError !== ""
      ? (extractUrl(loadError) ?? detail?.url ?? selected?.url ?? null)
      : null;
  const loadAssisted = loadError !== "" ? isAssisted(loadError) : false;
  const descText = detail?.description ?? "";
  const descLong = descText.length > 400;
  const licenseIsNc = (detail?.license ?? "").toUpperCase().includes("NC");
  const detailUrl = detail?.url ?? selected?.url ?? null;
  return (
    <section className="page">
      <div className="page-head">
        <div>
          <p className="overline">{t("Risorse")}</p>
          <h1>{t("Cerca nei portali")}</h1>
          <p className="sub">
            {t("Cerca un progetto su Snapmaker Space, MakerOnline, Thingiverse, SVGRepo, Wikimedia Commons (disegni SVG con licenza libera, senza account) e MakerWorld (assistito), scegli il file e aprilo nella pagina guidata giusta: i modelli 3D (STL, 3MF) vanno alla stampa 3D, i disegni 2D (DXF, SVG) alla CNC o al laser.")}
          </p>
        </div>
      </div>

      {/* ---------------- BARRA DI RICERCA ---------------- */}
      <div className="panel">
        <div className="sites-searchbar">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") doSearch();
            }}
            placeholder={t("Cerca un modello (es. vaso, lampada, intaglio)")}
            aria-label={t("Ricerca")}
          />
          <button className="btn btn-primary" onClick={() => void doSearch()} disabled={searching}>
            {searching ? t("Ricerca in corso…") : t("Cerca")}
          </button>
        </div>
        <div className="sites-sources">
          <span className="sites-sources-label">{t("Fonti:")}</span>
          {SOURCES.map((s) => (
            <span key={s} className={`sites-badge sites-badge--${s}`}>
              {sourceLabel(s)}
            </span>
          ))}
        </div>
        {searchHint && <p className="sites-hint status-warn">{searchHint}</p>}
        {searching && <p className="muted">{t("Ricerca in corso…")}</p>}
        {results === null && !searching && (
          <div className="sites-examples">
            <span className="muted small">{t("Prova con:")}</span>
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                type="button"
                className="sites-example"
                onClick={() => {
                  setQuery(t(ex));
                  void doSearch(t(ex));
                }}
              >
                {t(ex)}
              </button>
            ))}
            <span className="muted small sites-examples-intent">
              {t("Non sai cosa cercare?")} <Link to="/guida">{t("Descrivi la tua idea in «Cosa vuoi fare?»")}</Link>
            </span>
          </div>
        )}
      </div>

      {/* Errore totale della ricerca (502 se tutte le fonti falliscono). */}
      {searchError && (
        <div className="panel">
          <h3>{t("Errore ricerca")}</h3>
          <div className="status-err">{searchError}</div>
        </div>
      )}

      {/* ---------------- RISULTATI + DETTAGLIO ---------------- */}
      {(results !== null || sourceErrors.length > 0 || selected !== null) && (
        <div className="sites-layout">
          <div className="sites-results-col">
            {sourceErrors.map((e) => (
              <span key={e.source} className="sites-warn">
                {t("{{source}} non disponibile: {{error}}", { source: sourceLabel(e.source), error: e.error })}
                {NEEDS_ACCOUNT.has(e.source) && (e.kind === undefined || e.kind === "auth") && (
                  <>
                    {" "}
                    <Link to="/account">{t("Configura in Account portali")}</Link>
                  </>
                )}
                {(e.kind === "blocked" || e.kind === "rate_limited") && BROWSER_SEARCH[e.source] && (
                  <span className="muted sites-warn-help">
                    {e.kind === "blocked"
                      ? t(" Non dipende da FabCompass né dalla chiave: il sito considera sospetta la rete da cui sei collegato (capita con reti aziendali, pubbliche o dati mobili). Da casa di solito funziona.")
                      : t(" Il sito accetta poche ricerche automatiche alla volta.")}{" "}
                    {t("Intanto puoi")}{" "}
                    <a href={BROWSER_SEARCH[e.source](lastQuery || query)} target="_blank" rel="noopener noreferrer">
                      {t("cercare \"{{q}}\" su {{source}} nel browser", { q: lastQuery || query, source: sourceLabel(e.source) })}
                    </a>
                    {t(", scaricare il file e aprirlo da")} <Link to="/importa">{t("Importa")}</Link>.
                  </span>
                )}
              </span>
            ))}
            {results !== null && results.length === 0 && (
              <div className="empty">
                <div className="empty-title">{t("Nessun risultato")}</div>
                <div className="empty-sub">
                  {t("Nessun risultato per \"{{q}}\" sulle fonti.", { q: lastQuery || query })}
                </div>
                <div className="conn-actions empty-actions">
                  <button className="btn btn-secondary" onClick={() => void doSearch()} disabled={searching}>
                    {t("Riprova la ricerca")}
                  </button>
                </div>
              </div>
            )}
            {results !== null && results.length > 0 && (
              <ul className="sites-results">
                {results.map((r) => (
                  <li
                    key={`${r.source}:${r.id}`}
                    className={`sites-row${
                      selected &&
                      selected.source === r.source &&
                      selected.id === r.id
                        ? " sites-row-selected"
                        : ""
                    }`}
                    onClick={() => setSelected(r)}
                  >
                    <Thumb src={r.thumbnail} title={r.title} />
                    <div className="sites-row-main">
                      <a
                        className="sites-row-title"
                        href={r.url}
                        target="_blank"
                        rel="noreferrer"
                        title={r.title}
                        onClick={(e) => e.stopPropagation()}
                      >
                        {r.title}
                      </a>
                      <div className="sites-row-meta">
                        <span
                          className={`sites-badge sites-badge--${r.source}`}
                        >
                          {sourceLabel(r.source)}
                        </span>
                        {r.kind === "laser_vector" && (
                          <span className="chip">{t("Laser")}</span>
                        )}
                        {r.author !== null && <span>{r.author}</span>}
                        {r.downloads !== null && (
                          <span>{t("{{n}} download", { n: r.downloads })}</span>
                        )}
                        {r.license !== null && (
                          <span className="badge-license">{r.license}</span>
                        )}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {results !== null && results.length > 0 && (
              <div className="sites-more">
                <span className="muted">
                  {t("{{n}} risultati", { n: results.length })}{page > 1 ? t(" (pagina {{page}})", { page }) : ""}
                </span>
                {hasMore ? (
                  <button className="btn btn-ghost" onClick={() => void loadMore()} disabled={loadingMore}>
                    {loadingMore ? t("Carico altri…") : t("Mostra altri risultati")}
                  </button>
                ) : (
                  <span className="muted">{t("Non ci sono altri risultati.")}</span>
                )}
              </div>
            )}
          </div>
          {/* ------------- PANNELLO DETTAGLIO (colonna destra) ------------- */}
          <aside className="sites-detail">
            {!detailLoading && !detailError && !detail && (
              <div className="empty">
                <div className="empty-title">{t("Nessun progetto selezionato")}</div>
                <div className="empty-sub">
                  {t("Scegli un progetto dalla lista per vedere i file e caricarlo in macchina.")}
                </div>
              </div>
            )}
            {detailLoading && (
              <div className="panel">
                <span className="muted">{t("Caricamento progetto…")}</span>
              </div>
            )}
            {detailError && (
              <div className="panel">
                <h3>{t("Dettaglio progetto")}</h3>
                <div className="status-err">{detailError}</div>
              </div>
            )}
            {detail && (
              <>
                <div className="panel">
                  <div className="sites-detail-head">
                    <span
                      className={`sites-badge sites-badge--${detail.source}`}
                    >
                      {sourceLabel(detail.source)}
                    </span>
                    <span className="sites-detail-title">{detail.title}</span>
                  </div>
                  {detail.author !== null && (
                    <div className="muted">{t("Autore: {{author}}", { author: detail.author })}</div>
                  )}
                  {detail.license !== null && (
                    <span
                      className={`badge-license${
                        licenseIsNc ? " badge-license-nc" : ""
                      }`}
                    >
                      {detail.license}
                      {licenseIsNc ? t(" — uso non commerciale") : ""}
                    </span>
                  )}
                  {(detail.tags ?? []).length > 0 && (
                    <div>
                      {(detail.tags ?? []).map((tag) => (
                        <span key={tag} className="chip">
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}
                  {descText !== "" && (
                    <>
                      <pre
                        className={`sites-desc${
                          !descLong || descExpanded
                            ? " sites-desc-expanded"
                            : ""
                        }`}
                      >
                        {descText}
                      </pre>
                      {descLong && (
                        <button
                          className="btn btn-ghost"
                          type="button"
                          onClick={() => setDescExpanded(!descExpanded)}
                        >
                          {descExpanded ? t("Riduci") : t("Leggi tutto")}
                        </button>
                      )}
                    </>
                  )}
                  {detailUrl !== null && (
                    <div className="source-block">
                      <a
                        href={detailUrl}
                        target="_blank"
                        rel="noreferrer"
                      >
                        {detailUrl}
                      </a>
                    </div>
                  )}
                </div>

                <div className="panel">
                  <h3>{t("File")}</h3>
                  <ul className="filelist sites-files">
                    {detail.files.map((f) => (
                      <li key={f.id}>
                        <label>
                          <input
                            type="radio"
                            name="sites-file"
                            checked={fileId === f.id}
                            onChange={() => setFileId(f.id)}
                            disabled={loadBusy}
                          />
                          <span className="file-name" title={f.name}>
                            {f.name}
                          </span>
                          <span className="file-meta">
                            {f.size !== null ? fmtSize(f.size) : ""}
                            {f.size !== null && f.format !== ""
                              ? " · "
                              : ""}
                            {f.format !== ""
                              ? f.format.toUpperCase()
                              : ""}
                          </span>
                        </label>
                      </li>
                    ))}
                  </ul>

                  <div className="form-section">
                    <h3>{t("Cosa vuoi farne?")}</h3>
                    {selectedFile && (
                      <div className="muted">{formatHint(selectedFile.format)}</div>
                    )}
                    {guided.length > 0 && (
                      <div className="conn-actions">
                        {guided.map((proc) => (
                          <button
                            key={proc}
                            className="btn btn-primary"
                            onClick={() => void openGuided(proc)}
                            disabled={openBusy !== null || loadBusy}
                          >
                            {openBusy === proc ? t("Scarico il file…") : t(GUIDED_LABEL[proc])}
                          </button>
                        ))}
                      </div>
                    )}
                    {guided.length > 0 && (
                      <div className="muted">
                        {t("Si apre la pagina guidata con il file già caricato: scegli lì materiale, operazioni o supporti, con i valori consigliati.")}
                      </div>
                    )}
                    {openError && (
                      <div className={openAssisted ? "send-box send-box-warn" : "send-box send-box-err"}>
                        <div className={openAssisted ? "status-warn" : "status-err"}>{openError}</div>
                        {openErrorUrl !== null && (
                          <button
                            className="btn btn-ghost sites-openbtn"
                            type="button"
                            onClick={() => window.open(openErrorUrl, "_blank", "noopener")}
                          >
                            {t("Apri {{source}}", { source: sourceLabel(detail.source) })}
                          </button>
                        )}
                        {NEEDS_ACCOUNT.has(detail.source) && (
                          <div className="muted">
                            {t("Per scaricare direttamente da qui la prossima volta:")}{" "}
                            <Link to="/account">{t("Account portali")}</Link>.
                          </div>
                        )}
                        {openProc && (
                          <label className="sites-manual">
                            {t("Ho scaricato il file dal sito: sceglilo per continuare")}
                            <input
                              type="file"
                              accept={openProc === "fdm" ? ".3mf,.stl,.obj,.ply" : ".dxf,.svg"}
                              onChange={(e) => openManual(openProc, e.target.files?.[0])}
                            />
                          </label>
                        )}
                      </div>
                    )}
                  </div>
                  <details
                    className="form-section"
                    open={guided.length === 0 && compatMachines.length > 0}
                  >
                    <summary>
                      {guided.length > 0
                        ? t("Oppure carica subito con i valori predefiniti (per esperti)")
                        : t("Carica in macchina")}
                    </summary>
                    <label>
                      {selectedFile
                        ? t("Macchina (formato {{fmt}})", { fmt: selectedFile.format.toUpperCase() })
                        : t("Macchina")}
                      <select
                        value={machineId}
                        onChange={(e) => setMachineId(e.target.value)}
                        disabled={loadBusy || compatMachines.length === 0}
                      >
                        {(["fdm", "cnc", "laser"] as Process[]).map((proc) => {
                          const group = compatMachines.filter(
                            (m) => m.process === proc,
                          );
                          if (group.length === 0) return null;
                          return (
                            <optgroup key={proc} label={proc.toUpperCase()}>
                              {group.map((m) => (
                                <option key={m.id} value={m.id}>
                                  {m.name} · bed {m.bed.x}×{m.bed.y}×
                                  {m.bed.z}
                                </option>
                              ))}
                            </optgroup>
                          );
                        })}
                      </select>
                    </label>
                    {machinesError && (
                      <div className="status-err">{machinesError}</div>
                    )}
                    {machines.length > 0 && compatMachines.length === 0 && (
                      <div className="status-err">
                        {t("Nessuna macchina compatibile con questo formato file.")}
                      </div>
                    )}
                    {selectedMachine && (
                      <div className="machine-line">
                        <span
                          className={`badge badge-${selectedMachine.process}`}
                        >
                          {selectedMachine.process}
                        </span>
                        <span className="muted">
                          {selectedMachine.brand} {selectedMachine.model} ·
                          bed {selectedMachine.bed.x}×{selectedMachine.bed.y}
                          ×{selectedMachine.bed.z} mm
                        </span>
                      </div>
                    )}
                    {selectedMachine?.process === "fdm" && (
                      <SupportsToggle
                        value={supports}
                        onChange={setSupports}
                      />
                    )}
                    <button
                      className={guided.length > 0 ? "btn btn-secondary" : "btn btn-primary"}
                      onClick={load}
                      disabled={
                        loadBusy ||
                        fileId === "" ||
                        machineId === "" ||
                        compatMachines.length === 0
                      }
                    >
                      {loadBusy
                        ? slicing
                          ? t("Preparo la stampa… ({{s}} s)", { s: elapsed })
                          : t("Scaricando e preparando…")
                        : t("Scarica e carica")}
                    </button>
                    {loadError && (
                      <div className={loadAssisted ? "send-box send-box-warn" : "send-box send-box-err"}>
                        <div className={loadAssisted ? "status-warn" : "status-err"}>{loadError}</div>
                        {loadErrorUrl !== null && (
                          <button
                            className="btn btn-ghost sites-openbtn"
                            type="button"
                            onClick={() =>
                              window.open(loadErrorUrl, "_blank", "noopener")
                            }
                          >
                            {t("Apri {{source}}", { source: sourceLabel(detail.source) })}
                          </button>
                        )}
                      </div>
                    )}
                  </details>
                </div>
              </>
            )}
          </aside>
        </div>
      )}
      {/* ---------------- RIGA JOB ---------------- */}
      {job && (
        <p className="muted">
          {t("Lavoro: {{name}} · {{process}} · {{status}}", {
            name: job.name,
            process: job.process,
            status: job.status,
          })}
        </p>
      )}

      {/* Errore slicing del job FDM dopo il load */}
      {jobError && (
        <div className="panel">
          <h3>{t("Errore OrcaSlicer")}</h3>
          <div className="status-err">{jobError}</div>
        </div>
      )}

      {/* ---------------- JOB CARD (job pronto) ---------------- */}
      {cardReady && job && detail && (
        <JobCard
          key={job.id}
          job={job}
          preview={preview}
          gcode={gcode}
          onRefreshGcode={async () =>
            setGcode(await api.importGcode(job.process, job.id))
          }
          source={{
            head: (
              <div className="sites-detail-head">
                <span
                  className={`sites-badge sites-badge--${detail.source}`}
                >
                  {sourceLabel(detail.source)}
                </span>
                <span className="sites-detail-title">{detail.title}</span>
              </div>
            ),
            url: detailUrl,
            author: detail.author,
            license: detail.license,
            tags: detail.tags ?? [],
          }}
        />
      )}
      {/* ---------------- LIBRERIA VINISH.DEV ---------------- */}
      <VinishLibrary
        selectedId={selected?.source === "vinish" ? selected.id : null}
        onPick={(r) => {
          setSelected(r);
          window.setTimeout(() => document.querySelector(".sites-detail")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
        }}
      />
      {/* ---------------- PORTALI ASSISTITI ---------------- */}
      <h2 className="sites-assisted-title">{t("Altri portali: li apri nel browser")}</h2>
      <p className="muted small sites-assisted-sub">
        {t("Questi siti non permettono la ricerca automatica: cerchi e scarichi tu dal browser, poi FabCompass prepara il file per la tua macchina.")}
      </p>
      <div className="sites-assisted">
      <MakerablesPanel />

      {/* ---------------- MAKERWORLD (ASSISTITO, STATICO) ---------------- */}
      <div className="panel sites-mw">
        <div className="sites-mw-head">
          <h3>{t("MakerWorld")}</h3>
          <span className="badge badge-warn">{t("Assistito")}</span>
        </div>
        <p>
          {t("La ricerca automatica su MakerWorld non è possibile in app (protezione Cloudflare del sito). Apri MakerWorld nel browser, scarica il file del modello e usa la pagina Importa per caricarlo nella macchina.")}
        </p>
        <button
          className="btn btn-ghost"
          type="button"
          onClick={() => window.open("https://makerworld.com/it/", "_blank", "noopener")}
        >
          {t("Apri MakerWorld")}
        </button>
      </div>
      </div>

    </section>
  );
}