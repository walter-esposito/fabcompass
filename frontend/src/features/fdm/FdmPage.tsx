import { useEffect, useRef, useState } from "react";
import { Trans, useTranslation } from "react-i18next";
import { api, type FdmChecks, type FilamentColor, type FilamentColorsResponse } from "../../api/client";
import type { Preview, SiteFileMeta, SupportType, SupportsMode } from "../../types";
import SupportsToggle from "../../components/SupportsToggle";
import ToolpathViewer from "../cnc/ToolpathViewer";
import { RunPanel, SourceBanner, Step, baseName, useIncomingFile } from "../../components/Guided";
import "./fdm.css";
import type { FdmJob, FdmMachine } from "./types";
import { useFdmPolling } from "./useFdmPolling";
import QrGenerator from "./QrGenerator";
import CardGenerator from "./CardGenerator";
import CoasterGenerator from "./CoasterGenerator";
import GcodegenGenerator from "./GcodegenGenerator";
import BumpGenerator from "./BumpGenerator";

// Checklist prima di stampare (guidata, 2026-11-01).
const FDM_CHECKLIST = [
  "Il piatto è pulito (niente polvere o ditate: si pulisce con alcol isopropilico) e libero da stampe precedenti.",
  "È caricato il filamento giusto (materiale e colore) e ce n'è abbastanza per tutta la stampa.",
  "Nulla ostacola i movimenti della testina e del piatto.",
  "Resto a guardare il primo strato: deve essere ben schiacciato e attaccato al piatto.",
];

export default function FdmPage() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [tab, setTab] = useState<"stampa" | "qr" | "card" | "coaster" | "gcodegen" | "texture" | "colori">("stampa");
  const [file, setFile] = useState<File | null>(null);
  const [sourceMeta, setSourceMeta] = useState<SiteFileMeta | null>(null);
  const [supports, setSupports] = useState<SupportsMode>("auto");
  const [supportType, setSupportType] = useState<SupportType>("normal");
  const [job, setJob] = useState<FdmJob | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [checks, setChecks] = useState<FdmChecks | null>(null);
  // Profili ufficiali OrcaSlicer della stampante scelta (se disponibili).
  const [presets, setPresets] = useState<{ process: string[]; filament: string[] } | null>(null);
  const [processPreset, setProcessPreset] = useState("");
  const [filamentPreset, setFilamentPreset] = useState("");

  // File aperto dalla Cerca ("Apri nella ..."): arriva gia' scelto al passo 2.
  useIncomingFile(({ file: f, meta }) => {
    setFile(f);
    setSourceMeta(meta ?? null);
    setJob(null);
  });
  // Polling + contatore secondi condivisi (useFdmPolling).
  const { poll, elapsed, resetElapsed } = useFdmPolling();

  // Guardia unmount: blocca ogni update di stato dopo che la pagina e'
  // stata abbandonata (niente race che sovrascrive lo stato).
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
        // GET /api/machines restituisce TUTTE le macchine: filtro client-side
        // per il processo fdm (come CNC/laser).
        const fdm = m.filter((x) => x.process === "fdm") as FdmMachine[];
        if (!alive.current) return;
        setMachines(fdm);
        setMachineId((cur) => cur || fdm[0]?.id || "");
      })
      .catch(() => {
        if (!alive.current) return;
        setError(t("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`."));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!machineId) return;
    let cancelled = false;
    setPresets(null);
    setJob(null);
    api
      .fdmPresets(machineId)
      .then((p) => {
        if (cancelled || !alive.current) return;
        if (!p.available) return;
        setPresets({ process: p.process, filament: p.filament });
        setProcessPreset(p.default_process ?? p.process[0] ?? "");
        setFilamentPreset(p.default_filament ?? p.filament[0] ?? "");
      })
      .catch(() => {
        /* niente profili: si usa la configurazione base della stampante */
      });
    return () => {
      cancelled = true;
    };
  }, [machineId]);

  async function generate(sup: { mode: SupportsMode; type: SupportType } = { mode: supports, type: supportType }) {
    if (!file || !machineId) return;
    setBusy(true);
    setError("");
    setChecks(null);
    setJob(null);
    setPreview(null);
    setGcode("");
    resetElapsed();
    try {
      // 202 + status "draft": lo slicing e' asincrono (worker in background).
      // Supporti: ON/OFF/AUTO + tipo (se ON) -> query param dell'engine.
      const j = await api.createFdmJob(
        file,
        machineId,
        sup.mode,
        sup.type,
        presets ? { process: processPreset, filament: filamentPreset } : undefined,
      );
      if (!alive.current) return;
      setJob(j);
      await poll(j.id, {
        onTimeout: () =>
          setError(t("Timeout nello slicing (lavorazione non completata).")),
        onError: (message) => setError(message),
        onDone: async (jd) => {
          if (!alive.current) return;
          setJob(jd);
          if (jd.status === "ready") {
            // La preview NON e' piu' nel body del job: endpoint dedicato;
            // il G-code si carica come oggi.
            const [pv, gc] = await Promise.all([
              api.fdmPreview(jd.id),
              api.fdmGcode(jd.id),
            ]);
            if (!alive.current) return;
            setPreview(pv);
            setGcode(gc);
            // controllo in secondo piano: non blocca la preview
            api
              .fdmChecks(jd.id)
              .then((c) => alive.current && setChecks(c))
              .catch(() => undefined);
          }
        },
      });
    } catch (e) {
      if (!alive.current) return;
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  const machine = machines.find((m) => m.id === machineId);
  const jobError =
    job && (job.status === "error" || job.error) ? job.error || t("Slicing fallito.") : "";
  const layers = (preview as (Preview & { layers?: number[] }) | null)?.layers;
  // Misure per la striscia statistiche del palco: bounds del percorso o misure del disegno.
  const dims = preview?.bounds ?? preview?.design_size ?? null;

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <p className="overline">{t("PRODUZIONE")}</p>
          <h1>{t("Stampa 3D")}</h1>
          <p className="sub">
            {tab === "texture"
              ? t("Applica una texture in rilievo (bump) a un modello 3D: l'engine (bumpmesh) sposta la superficie secondo una texture (griglia/scacchi/punti) e una proiezione (planar/triplanar) e restituisce una nuova STL in rilievo da scaricare; per un job macchina la STL si importa dalla pagina Importa.")
              : tab === "coaster"
              ? t("Genera un portachiavi/coaster 3D stampabile: l'engine crea la STL in codice (disco con foro + testo in rilievo + QR) e poi il job FDM come nel flusso normale.")
              : tab === "card"
              ? t("Genera un biglietto da visita 3D stampabile: l'engine crea la STL in codice (base + nome e ruolo in rilievo + QR) e poi il job FDM come nel flusso normale.")
              : tab === "qr"
                ? t("Genera un QR code 3D stampabile da un testo o un URL: l'engine crea la STL in codice e poi il job FDM come nel flusso normale.")
                : tab === "gcodegen"
                  ? t("Genera il G-code nativo di una forma semplice (cubo/cilindro) in codice, senza OrcaSlicer: l'engine (FullControl) crea il file .gcode completo da scaricare; per un job macchina il file si importa dalla pagina Importa.")
                : tab === "colori"
                  ? t("Colori di filamento reali (nome, marca, tonalità hex) dalla libreria community filamentcolors.xyz: cerca il colore da caricare e confronta la tinta prima di stampare.")
                  : t("Stampa un oggetto 3D: carica il modello, scegli la stampante e se servono i supporti. OrcaForge lo \"affetta\" in strati (slicing) con OrcaSlicer e prepara il file per la stampante.")}
          </p>
        </div>
        <div className="actions">
          <div className="tabs">
            <button type="button" className={tab === "stampa" ? "tab tab-active" : "tab"} onClick={() => setTab("stampa")}>
              {t("Stampa")}
            </button>
            <button type="button" className={tab === "qr" ? "tab tab-active" : "tab"} onClick={() => setTab("qr")}>
              {t("QR 3D")}
            </button>
            <button type="button" className={tab === "card" ? "tab tab-active" : "tab"} onClick={() => setTab("card")}>
              {t("Biglietto")}
            </button>
            <button type="button" className={tab === "coaster" ? "tab tab-active" : "tab"} onClick={() => setTab("coaster")}>
              {t("Portachiavi")}
            </button>
            <button type="button" className={tab === "colori" ? "tab tab-active" : "tab"} onClick={() => setTab("colori")}>
              {t("Colori filamento")}
            </button>
            <button type="button" className={tab === "gcodegen" ? "tab tab-active" : "tab"} onClick={() => setTab("gcodegen")}>
              {t("G-code nativo")}
            </button>
            <button type="button" className={tab === "texture" ? "tab tab-active" : "tab"} onClick={() => setTab("texture")}>
              {t("Texture")}
            </button>
          </div>
        </div>
      </div>

      {tab === "texture" ? <BumpGenerator /> : tab === "coaster" ? <CoasterGenerator /> : tab === "gcodegen" ? <GcodegenGenerator /> : tab === "card" ? <CardGenerator /> : tab === "qr" ? <QrGenerator /> : tab === "colori" ? <FilamentColorsPanel /> : (
        <>
          <div className="fdm-workspace">
            <div className="fdm-controls">
              <details className="panel guided-intro">
                <summary>{t("Vengo dalla CNC o dal laser: cosa cambia con la stampa 3D?")}</summary>
                <ul>
                  <li>
                    <Trans i18nKey="fdm.intro1" defaults="<b>Si aggiunge materiale invece di toglierlo:</b> la stampante scioglie un filo di plastica (filamento) e costruisce l'oggetto uno strato sopra l'altro." components={{ b: <strong /> }} />
                  </li>
                  <li>
                    <Trans i18nKey="fdm.intro2" defaults="<b>Lo zero lo trova da sola:</b> niente azzeramento manuale, la stampante fa l'homing e (spesso) livella il piatto in automatico." components={{ b: <strong /> }} />
                  </li>
                  <li>
                    <Trans i18nKey="fdm.intro3" defaults="<b>Il file giusto è un modello 3D</b> (.3mf o .stl), non un disegno 2D." components={{ b: <strong /> }} />
                  </li>
                  <li>
                    <Trans i18nKey="fdm.intro4" defaults="<b>Supporti:</b> le parti &quot;a sbalzo&quot; nel vuoto hanno bisogno di un'impalcatura che poi si stacca. In dubbio lascia &quot;auto&quot;." components={{ b: <strong /> }} />
                  </li>
                  <li>
                    <Trans i18nKey="fdm.intro5" defaults="<b>Il primo strato è tutto:</b> se non si attacca bene al piatto la stampa fallisce. Osservalo nei primi minuti." components={{ b: <strong /> }} />
                  </li>
                </ul>
              </details>

              <div className={`fdm-step${file ? " is-done" : ""}`}>
                <Step n={1} title={t("Modello 3D")}>
                  <div className="fdm-file">
                    <label>
                      {t("Modello 3D (.3mf / .stl / .obj / .ply)")}
                      <input
                        type="file"
                        accept=".3mf,.stl,.obj,.ply"
                        onChange={(e) => {
                          setFile(e.target.files?.[0] ?? null);
                          setSourceMeta(null);
                        }}
                      />
                    </label>
                    <div className="muted">{t("Formati: .3mf (conserva i profili OrcaSlicer nel file), .stl, .obj, .ply.")}</div>
                    {file && sourceMeta && <SourceBanner meta={sourceMeta} fileName={file.name} />}
                  </div>
                </Step>
              </div>

              <div className={`fdm-step${machineId ? " is-done" : ""}`}>
                <Step n={2} title={t("Stampante e profilo")}>
                  <label>
                    {t("Stampante")}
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
                      {machine.slicer?.env ? t(" (variabile {{env}})", { env: machine.slicer.env }) : ""}
                    </div>
                  )}
                  {presets && (
                    <div className="guided-presets">
                      <label>
                        {t("Qualità di stampa")}
                        <select value={processPreset} onChange={(e) => setProcessPreset(e.target.value)}>
                          {presets.process.map((p) => (
                            <option key={p} value={p}>
                              {p}
                            </option>
                          ))}
                        </select>
                      </label>
                      <div className="muted">
                        {t("Il numero è l'altezza dello strato: 0.20 \"Standard\" va bene quasi sempre; valori più piccoli = più dettagli ma più lento, più grandi (\"Draft\") = più veloce e grezzo. \"Strength\" fa pezzi più robusti.")}
                      </div>
                      <label>
                        {t("Filamento")}
                        <select value={filamentPreset} onChange={(e) => setFilamentPreset(e.target.value)}>
                          {presets.filament.map((f) => (
                            <option key={f} value={f}>
                              {f}
                            </option>
                          ))}
                        </select>
                      </label>
                      <div className="muted">
                        {t("Scegli il materiale che caricherai (PLA, PETG, TPU…): imposta temperature e velocità giuste. Se non conosci la marca, usa \"Generic\" del materiale. Non sai quale materiale? Vedi la sezione Materiali.")}
                      </div>
                    </div>
                  )}
                </Step>
              </div>

              <div className="fdm-step is-done">
                <Step n={3} title={t("Supporti")}>
                  <SupportsToggle
                    value={supports}
                    onChange={setSupports}
                    showTree
                    supportType={supportType}
                    onSupportTypeChange={setSupportType}
                  />
                </Step>
              </div>

              <div className={`fdm-step${job && job.status === "ready" ? " is-done" : ""}`}>
                <Step n={4} title={t("Slicing (OrcaSlicer)")}>
                  <button className="btn btn-primary" onClick={() => void generate()} disabled={busy || !file || !machineId}>
                    {busy ? t("Sto sliceando… ({{s}}s)", { s: elapsed }) : t("Genera G-code (OrcaSlicer)")}
                  </button>
                  {job && (
                    <div className="fdm-status">
                      {job.status === "ready" ? (
                        <span className="fdm-status-badge status-ok">{t("Slicing completato")}</span>
                      ) : job.status === "error" ? (
                        <span className="fdm-status-badge status-err">{t("Errore")}</span>
                      ) : (
                        <span className="fdm-status-badge status-warn">{t("In slicing…")}</span>
                      )}
                      {job.status === "draft" && elapsed > 0 ? (
                        <span className="muted">{t("da {{s}} s", { s: elapsed })}</span>
                      ) : null}
                    </div>
                  )}
                  {job && job.status === "draft" && (
                    <div className="fdm-progress" aria-hidden="true">
                      <span />
                    </div>
                  )}
                  {error && <div className={(!job || job.status === "error") ? "status-err" : "status-warn"}>{error}</div>}
                </Step>
              </div>
            </div>

            <div className="fdm-stage">
              {!file ? (
                <div className="fdm-stage-empty">
                  <p className="empty-title">{t("Niente da mostrare")}</p>
                  <p className="empty-sub">{t("Carica un modello 3D (passo 1) e genera il G-code: la preview 3D comparirà qui.")}</p>
                </div>
              ) : jobError ? (
                <div className="fdm-stage-empty">
                  <p className="empty-title">{t("Errore OrcaSlicer")}</p>
                  <div className="status-err">{jobError}</div>
                </div>
              ) : job && preview ? (
                <div className="fdm-stage-viewer">
                  <div className="fdm-stats">
                    <div className="fdm-stat">
                      <span className="muted">{t("Tempo stimato")}</span>
                      <strong>
                        {preview.est_time_min ?? 0} {t("min")}
                      </strong>
                    </div>
                    <div className="fdm-stat">
                      <span className="muted">{t("Strati")}</span>
                      <strong>{layers ? layers.length : "—"}</strong>
                    </div>
                    <div className="fdm-stat">
                      <span className="muted">{t("Dimensioni")}</span>
                      <strong>{dims ? t("{{w}} × {{h}} mm", { w: dims.width, h: dims.height }) : "—"}</strong>
                    </div>
                    <div className="fdm-stat">
                      <span className="muted">{t("Stato")}</span>
                      <strong>{job.status}</strong>
                    </div>
                  </div>
                  <ToolpathViewer mode="fdm" preview={preview} bed={machine?.bed} />
                  <div className="legend">
                    <span className="legend-item">
                      <span className="legend-swatch legend-swatch-rapid" /> {t("travel")}
                    </span>
                    <span className="legend-item">
                      <span className="legend-swatch legend-swatch-fdm" /> {t("estrusione")}
                    </span>
                  </div>
                </div>
              ) : (
                <div className="fdm-stage-empty">
                  <p className="empty-title">{file.name}</p>
                  <p className="empty-sub">{t("In slicing…")}</p>
                  <div className="fdm-progress" aria-hidden="true">
                    <span />
                  </div>
                  {elapsed > 0 ? <p className="muted">{t("da {{s}} s", { s: elapsed })}</p> : null}
                </div>
              )}
              {job && !jobError && preview && checks?.overhangs?.needs_support && (
                <OverhangWarning
                  info={checks.overhangs}
                  busy={busy}
                  onFix={() => {
                    setSupports("on");
                    setSupportType("tree");
                    void generate({ mode: "on", type: "tree" });
                  }}
                />
              )}
              {job && !jobError && preview && (
                <RunPanel
                  process="fdm"
                  machineId={job.machine_id}
                  jobId={job.id}
                  gcode={gcode}
                  filename={`${baseName(job.name)}.gcode`}
                  checklist={FDM_CHECKLIST.map((s) => t(s))}
                  handoffApp={
                    machine?.connection?.type === "handoff"
                      ? String(machine.connection.app ?? t("lo slicer del produttore"))
                      : undefined
                  }
                />
              )}
              {job && !jobError && preview && (
                <div className="panel">
                  <button className="btn btn-ghost" onClick={() => setShowGcode((v) => !v)}>
                    {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
                  </button>
                  {showGcode && <pre className="gcode">{gcode}</pre>}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}

// Avviso "parti sospese senza supporti" (GET /api/fdm/jobs/{id}/checks):
// con i supporti spenti le superfici rivolte in basso vengono stampate
// nel vuoto e il pezzo esce a meta' o pieno di fili.
function OverhangWarning({
  info,
  busy,
  onFix,
}: {
  info: NonNullable<FdmChecks["overhangs"]>;
  busy: boolean;
  onFix: () => void;
}) {
  const { t } = useTranslation();
  const where =
    info.from_mm !== null && info.to_mm !== null
      ? info.from_mm === info.to_mm
        ? t("a {{from}} mm d'altezza", { from: info.from_mm })
        : t("tra {{from}} e {{to}} mm d'altezza", { from: info.from_mm, to: info.to_mm })
      : "";
  return (
    <div className="panel overhang-warning">
      <h3>{t("⚠ Ci sono parti sospese senza supporti")}</h3>
      <p>
        <Trans
          i18nKey="fdm.overhangBody"
          defaults="Circa <b>{{area}} mm²</b> del pezzo ({{percent}}% della superficie) sono rivolti verso il basso e poggiano sul vuoto {{where}} (pezzo alto {{height}} mm). I supporti sono spenti: la stampante le stamperebbe in aria e verrebbero fuori fili, un pezzo a metà o un groviglio."
          values={{
            area: Math.round(info.area_mm2),
            percent: info.percent,
            where,
            height: info.height_mm,
          }}
          components={{ b: <strong /> }}
        />
      </p>
      <p className="muted">
        {t("I supporti ad albero (tree) sono un'impalcatura sottile che sorregge quelle parti e poi si stacca a mano: un po' di materiale e tempo in più. Se invece sono solo ponti corti tra due pareti, spesso si stampano bene anche senza.")}
      </p>
      <button className="btn btn-secondary" onClick={onFix} disabled={busy}>
        {busy ? t("Sto rifacendo lo slicing…") : t("Rifai con i supporti (ad albero)")}
      </button>
    </div>
  );
}
// Colori filamento (filamentcolors.xyz): ricerca colori filamento FDM reali
// (engine: GET /api/sites/filamentcolors; cache a disco TTL 24h e stale ok).
// Il flusso FDM non ha un campo colore filamento, quindi il pannello e'
// ausiliario: si cerca per nome/marca e si copia l'hex (502 = sito
// irraggiungibile e nessuna cache).
function FilamentColorsPanel() {
  const { t } = useTranslation();
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [searched, setSearched] = useState(false);
  const [error, setError] = useState("");
  const [colors, setColors] = useState<FilamentColor[]>([]);
  const [meta, setMeta] = useState<Pick<FilamentColorsResponse, "from_cache" | "stale" | "fetched_at"> | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Guardia unmount: blocca gli update di stato dopo l'abbandono della pagina.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  async function search() {
    setBusy(true);
    setError("");
    try {
      const r = await api.filamentcolors(query.trim(), 50);
      if (!alive.current) return;
      setColors(r.colors);
      setMeta({ from_cache: r.from_cache, stale: r.stale, fetched_at: r.fetched_at });
      setSearched(true);
    } catch (e) {
      // 502 con detail leggibile (sito irraggiungibile, nessuna cache):
      // mostrato cosi' com'e'.
      if (!alive.current) return;
      setColors([]);
      setMeta(null);
      setSearched(true);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  function flashCopied(id: string) {
    setCopiedId(id);
    window.setTimeout(() => {
      if (alive.current) setCopiedId((cur) => (cur === id ? null : cur));
    }, 1500);
  }

  // Copia l'hex negli appunti; se l'API clipboard non e' disponibile
  // (Tauri/Capacitor) fallback con textarea + execCommand.
  async function copyHex(c: FilamentColor) {
    if (!c.hex) return;
    try {
      await navigator.clipboard.writeText(c.hex);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = c.hex;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
      } finally {
        document.body.removeChild(ta);
      }
    }
    if (!alive.current) return;
    flashCopied(c.id);
  }

  function timeStr(iso: string | null) {
    if (!iso) return "";
    try {
      return new Date(iso).toLocaleString();
    } catch {
      return iso;
    }
  }

  return (
    <div className="panel">
      <h3>{t("Colori filamento")}</h3>
      <p className="muted">
        {t("Cerca colori di filamento reali (nome, marca, tonalità hex) dalla libreria community filamentcolors.xyz: utile per scegliere il colore da caricare e confrontare la tinta prima di stampare; il pulsante Copia hex mette il codice negli appunti.")}
      </p>
      <div className="sites-searchbar">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void search();
          }}
          placeholder={t("Cerca colore / brand…")}
          aria-label={t("Cerca colore / brand…")}
        />
        <button className="btn btn-primary" onClick={() => void search()} disabled={busy}>
          {busy ? t("Cercando colori…") : t("Cerca")}
        </button>
      </div>
      {error && <div className="status-err">{error}</div>}
      {!busy && !error && meta && (meta.from_cache || meta.stale) && (
        <div className="muted">
          {meta.stale
            ? t("Il sito non risponde: mostro i dati in cache (recuperati {{time}}).", { time: timeStr(meta.fetched_at) })
            : t("Dati in cache (recuperati {{time}}).", { time: timeStr(meta.fetched_at) })}
        </div>
      )}
      {!busy && !error && searched && colors.length === 0 && (
        <div className="empty">
          <p className="empty-title">{t("Nessun colore trovato per la ricerca.")}</p>
          <p className="empty-sub">{t("Scrivi un colore o una marca e premi Cerca (ricerca vuota = campione della libreria).")}</p>
        </div>
      )}
      {!searched && !busy && !error && (
        <div className="muted">{t("Scrivi un colore o una marca e premi Cerca (ricerca vuota = campione della libreria).")}</div>
      )}
      {!busy && colors.length > 0 && (
        <div className="fdm-colors-grid">
          {colors.map((c) => (
            <div key={c.id} className="fdm-color-card">
              <div aria-hidden className="fdm-color-swatch" style={{ background: c.hex ?? "var(--muted)" }} />
              <div className="fdm-color-body">
                <div title={c.name} className="fdm-color-name">
                  {c.name}
                  {copiedId === c.id ? <span className="muted"> {t("Copiato")}</span> : null}
                </div>
                {c.brand ? <div className="muted">{c.brand}</div> : null}
                <div className="muted">{c.hex ?? "—"}</div>
              </div>
              {c.hex ? (
                <button className="btn btn-ghost fdm-compact" onClick={() => void copyHex(c)}>
                  {t("Copia hex")}
                </button>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

