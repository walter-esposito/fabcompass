import { useEffect, useRef, useState } from "react";
import { Trans, useTranslation } from "react-i18next";
import ToolTabs from "../../components/ToolTabs";
import CalibrationPanel from "./CalibrationPanel";
import KitCardGenerator from "./KitCardGenerator";
import ColorSplitGenerator from "./ColorSplitGenerator";
import BrickArtGenerator from "./BrickArtGenerator";
import LayeredGenerator from "./LayeredGenerator";
import SplitModel from "./SplitModel";
import { api, type FdmChecks, type FilamentColor, type FilamentColorsResponse } from "../../api/client";
import type { Preview, SiteFileMeta, SupportType, SupportsMode } from "../../types";
import SupportsToggle from "../../components/SupportsToggle";
import FdmResultViewer from "./FdmResultViewer";
import FilamentPicker, { materialOf } from "./FilamentPicker";
import { RunPanel, SourceBanner, baseName, useIncomingFile } from "../../components/Guided";
import Wizard from "../../components/Wizard";
import "./fdm.css";
import type { FdmJob, FdmMachine } from "./types";
import { useFdmPolling } from "./useFdmPolling";
import QrGenerator from "./QrGenerator";
import CardGenerator from "./CardGenerator";
import CoasterGenerator from "./CoasterGenerator";
import GcodegenGenerator from "./GcodegenGenerator";
import BumpGenerator from "./BumpGenerator";
import PhotoGenerator from "./PhotoGenerator";
import RetroGenerator from "./RetroGenerator";
import PlatePanel from "./PlatePanel";
import ProjectPlates from "./ProjectPlates";
import { projectStore, useProject } from "./projectStore";
import RecentPrints, { printName } from "./RecentPrints";
import ClaudeWorkspace from "./ClaudeWorkspace";
import ScadCustomizer from "./ScadCustomizer";
import { Link, useSearchParams } from "react-router-dom";
import { useDeepLink } from "../../components/deepLink";
import MissingMachineLink from "../profiles/MissingMachineLink";
import MixColor from "./MixColor";
import PurgeChoice from "./PurgeChoice";
import SupportMaterial from "./SupportMaterial";
import { SupportsReminder } from "../../components/Readiness";
import type { MixSpec } from "../../api/client";

// Checklist prima di stampare (guidata, 2026-11-01).
const FDM_CHECKLIST = [
  "Il piatto (la superficie di stampa) è pulito e privo di residui.",
  "È caricato il filamento giusto (materiale e colore) e ce n'è abbastanza per tutta la stampa.",
  "Nulla tocca o ostacola la testina (la punta che posiziona il filamento) o il piatto.",
  "Resto a guardare il primo strato: deve essere ben schiacciato e attaccato al piatto.",
];

export default function FdmPage() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  // file OpenSCAD scelto: le sue misure si cambiano prima di stampare
  const [scadFile, setScadFile] = useState<File | null>(null);
  const [machineId, setMachineId] = useState("");
  const [tab, setTab] = useState<"stampa" | "qr" | "card" | "coaster" | "foto" | "retro" | "piatto" | "gcodegen" | "texture" | "colori" | "calibra" | "kit" | "percolore" | "mattoncini" | "strati">("stampa");
  const idea = useDeepLink(["stampa", "qr", "card", "coaster", "foto", "retro", "piatto", "gcodegen", "texture", "colori", "calibra", "kit", "percolore", "mattoncini", "strati"] as const, setTab);
  const [file, setFile] = useState<File | null>(null);
  const [sourceMeta, setSourceMeta] = useState<SiteFileMeta | null>(null);
  const [supports, setSupports] = useState<SupportsMode>("auto");
  const [supportType, setSupportType] = useState<SupportType>("normal");
  // interfaccia del supporto in un altro filamento ("" = stesso del pezzo)
  const [supportFilament, setSupportFilament] = useState("");
  const [job, setJob] = useState<FdmJob | null>(null);
  // riapri una stampa gia' preparata: la pagina a passi va all'ultimo passo
  const [goTo, setGoTo] = useState<{ step: number; seq: number }>();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [checks, setChecks] = useState<FdmChecks | null>(null);
  const [timedOut, setTimedOut] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  // Profili ufficiali OrcaSlicer della stampante scelta (se disponibili).
  const [presets, setPresets] = useState<{ process: string[]; filament: string[] } | null>(null);
  const [processPreset, setProcessPreset] = useState("");
  const [filamentPreset, setFilamentPreset] = useState("");
  // Colore misto / sfumatura (MixColor, OrcaSlicer 2.5)
  const [mix, setMix] = useState<MixSpec | null>(null);
  // Scelte con cui e' stata preparata la stampa: se dopo si cambia colore
  // misto, materiale, qualita' o supporti, la stampa pronta non vale piu'
  // (prima restava quella vecchia e si inviava a un colore solo).
  const settingsKey = (sup: { mode: SupportsMode; type: SupportType }) =>
    JSON.stringify([machineId, sup.mode, sup.type, presets ? processPreset : "", presets ? filamentPreset : "", mix,
      sup.mode === "on" ? supportFilament : ""]);
  const jobKey = useRef<string | null>(null);
  // Progetto .3mf preparato per una stampante (es. Kobra X): lo si dice,
  // perche' FabCompass usa le impostazioni della stampante scelta qui.
  const [project, setProject] = useState<{ printer: string | null; machine_id: string | null } | null>(null);
  // Progetto su più stampanti: un .3mf con più piatti si apre da solo nel
  // suo elenco (un lavoro = un piatto), gli altri file con il pulsante.
  const plates = useProject();
  const [opening, setOpening] = useState(false);
  async function openProject(f: File) {
    setOpening(true);
    setError("");
    try {
      await projectStore.open(f);
      if (!alive.current) return;
      setFile(null);
      setSourceMeta(null);
      setJob(null);
      setGoTo({ step: 0, seq: Date.now() });
    } catch (e) {
      if (alive.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setOpening(false);
    }
  }
  useEffect(() => {
    setProject(null);
    if (!file || !/\.3mf$/i.test(file.name)) return;
    let cancelled = false;
    api
      .fdmProjectInfo(file)
      .then((p) => {
        if (cancelled || !alive.current) return;
        setProject(p.printer ? p : null);
        if ((p.plates ?? 1) > 1) void openProject(file);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [file]);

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
        setError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova."));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!machineId) return;
    let cancelled = false;
    setPresets(null);
    // una stampa riaperta dall'elenco porta con se' la sua stampante
    setJob((cur) => (cur && cur.machine_id === machineId ? cur : null));
    api
      .fdmPresets(machineId)
      .then((p) => {
        if (cancelled || !alive.current) return;
        if (!p.available) return;
        setPresets({ process: p.process, filament: p.filament });
        setProcessPreset(p.default_process ?? p.process[0] ?? "");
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
    setTimedOut(false);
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
        mix,
        sup.mode === "on" && presets ? supportFilament : undefined,
      );
      if (!alive.current) return;
      jobKey.current = settingsKey(sup);
      setJob(j);
      await poll(j.id, {
        onTimeout: () => setTimedOut(true),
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

  // Riapre una stampa gia' preparata (salvata dal motore): anteprima,
  // G-code e controlli senza rifare la preparazione.
  // /fdm?job=<id>: stampa preparata da fuori (Claude Code, «Disegna un
  // pezzo con Claude Code»): si apre come una stampa recente
  const [sp] = useSearchParams();
  const linkJob = sp.get("job");
  useEffect(() => {
    if (!linkJob) return;
    api
      .fdmJob(linkJob)
      .then((j) => {
        if (j.status === "ready" || j.status === "sent") void openJob(j);
        else setError(j.status === "error" ? (j.error ?? t("La preparazione non è riuscita.")) : t("La stampa è ancora in preparazione: riapri il link fra poco."));
      })
      .catch(() => setError(t("Stampa non trovata: forse è stata tolta dall'elenco.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [linkJob]);

  async function openJob(j: FdmJob) {
    jobKey.current = null;
    setGoTo({ step: 3, seq: Date.now() });
    setError("");
    setTimedOut(false);
    setFile(null);
    setSourceMeta(null);
    setChecks(null);
    setPreview(null);
    setGcode("");
    setMachineId(j.machine_id);
    setJob(j);
    try {
      const [pv, gc] = await Promise.all([api.fdmPreview(j.id), api.fdmGcode(j.id)]);
      if (!alive.current) return;
      setPreview(pv);
      setGcode(gc);
      api
        .fdmChecks(j.id)
        .then((c) => alive.current && setChecks(c))
        .catch(() => undefined);
    } catch (e) {
      if (!alive.current) return;
      setJob(null);
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  // scelte cambiate dopo la preparazione: la stampa pronta si scarta e,
  // tornando all'ultimo passo, si prepara di nuovo da sola
  const currentKey = settingsKey({ mode: supports, type: supportType });
  useEffect(() => {
    if (!file || !job || busy || jobKey.current === null || jobKey.current === currentKey) return;
    jobKey.current = null;
    setJob(null);
    setPreview(null);
    setGcode("");
    setChecks(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentKey]);

  const machine = machines.find((m) => m.id === machineId);
  const jobError =
    job && (job.status === "error" || job.error) ? job.error || t("Slicing fallito.") : "";

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <p className="overline">{t("PRODUZIONE")}</p>
          <h1>{t("Stampa 3D")}</h1>
          <p className="sub">
            {tab === "retro"
              ? t("Insegne, sagome dalle foto, formine per biscotti, timbri, portafoto, vasi, scatole, medagliette e lampade: scegli, personalizza e stampa.")
              : tab === "kit"
              ? t("Un modellino da montare stampato in un colpo solo: i pezzi escono attaccati a una cornice, li stacchi e li incastri senza colla.")
              : tab === "percolore"
              ? t("Un modello a più colori diviso in un pezzo per colore: ogni pezzo si stampa con un filamento solo, senza cambi colore, e poi si monta a incastro.")
              : tab === "mattoncini"
              ? t("Da una foto a un set di piastrine da costruzione: istruzioni strato per strato e i pezzi da stampare, un colore alla volta.")
              : tab === "strati"
              ? t("Un'immagine divisa in lastre una dietro l'altra, infilate in una base con la luce: stampate in 3D o in plexiglass al laser.")
              : tab === "piatto"
              ? t("Metti insieme oggetti diversi (idee di FabCompass e i tuoi file 3D) in una sola stampa: FabCompass li dispone da solo sul piatto della stampante.")
              : tab === "foto"
              ? t("Trasforma una foto in una litofania da guardare in controluce, in un mosaico a colori o in una foto a colori stampata a strati.")
              : tab === "texture"
              ? t("Aggiungi un rilievo (texture) a un modello 3D e scarica la nuova STL.")
              : tab === "coaster"
              ? t("Crea un portachiavi o un coaster 3D stampabile (disco con foro, testo e QR in rilievo) e scaricalo.")
              : tab === "card"
              ? t("Crea un biglietto da visita 3D stampabile (nome, ruolo e QR in rilievo) e scaricalo.")
              : tab === "qr"
                ? t("Crea un QR code 3D stampabile da un testo o un URL e scaricalo.")
                : tab === "gcodegen"
                  ? t("Genera un file G-code per una forma semplice (cubo o cilindro) e scaricalo.")
                : tab === "calibra"
                  ? t("Trova temperatura, flusso, pressure advance e retrazione giusti per il tuo filamento, e adatta gli incastri alla tua stampante, con piccole stampe di prova: i valori restano salvati.")
              : tab === "colori"
                  ? t("Cerca colori di filamento reali (nome, marca, tonalità) e confronta la tinta prima di stampare.")
                  : t("Stampa un oggetto 3D: carica il modello, scegli la stampante e FabCompass prepara il file pronto per la stampa.")}
          </p>
        </div>
      </div>
      <ToolTabs
        label={t("Strumenti di stampa 3D")}
        value={tab === "kit" || tab === "mattoncini" || tab === "strati" ? "retro" : tab}
        onChange={setTab}
        items={[
          { id: "stampa", label: "Stampa un modello", thumb: "tool-stampa" },
          { id: "retro", label: "Idee da stampare", thumb: "fdm-vaso" },
          { id: "piatto", label: "Piatto con più oggetti", thumb: "fdm-piatto" },
          { id: "percolore", label: "Un colore per pezzo", thumb: "tool-colorsplit" },
          { id: "foto", label: "Foto", thumb: "fdm-foto-litofania" },
          { id: "coaster", label: "Portachiavi", thumb: "fdm-portachiavi" },
          { id: "qr", label: "QR 3D", thumb: "tool-qr" },
          { id: "card", label: "Biglietto", thumb: "fdm-biglietto" },
          { id: "texture", label: "Texture", thumb: "tool-texture" },
          { id: "colori", label: "Colori filamento", thumb: "tool-colori" },
          { id: "calibra", label: "Calibra", thumb: "tool-calibra" },
          { id: "gcodegen", label: "G-code (forme semplici)", thumb: "tool-gcodegen" },
        ]}
      />

      {tab === "kit" || tab === "mattoncini" || tab === "strati" ? (
        <button type="button" className="link-btn" onClick={() => setTab("retro")}>
          ← {t("Torna alle idee da stampare")}
        </button>
      ) : null}
      {tab === "retro" ? <RetroGenerator key={idea ?? "retro"} initialKind={idea} onOpenTool={setTab} /> : tab === "piatto" ? <PlatePanel /> : tab === "kit" ? <KitCardGenerator key={idea ?? "kit"} initial={idea} /> : tab === "percolore" ? <ColorSplitGenerator /> : tab === "mattoncini" ? <BrickArtGenerator /> : tab === "strati" ? <LayeredGenerator /> : tab === "foto" ? <PhotoGenerator key={idea ?? "foto"} initialKind={idea} /> : tab === "texture" ? <BumpGenerator /> : tab === "coaster" ? <CoasterGenerator /> : tab === "gcodegen" ? <GcodegenGenerator /> : tab === "card" ? <CardGenerator /> : tab === "qr" ? <QrGenerator /> : tab === "colori" ? <FilamentColorsPanel /> : tab === "calibra" ? <CalibrationPanel initial={idea} /> : (
        <>
          {/* Passi in alto, uno alla volta (2026-11-25): modello, stampante,
              supporti; poi prepara e stampa. */}
          <Wizard
            header={
          <details className="panel guided-intro">
            <summary>{t("Come funziona la stampa 3D? (1 minuto di lettura)")}</summary>
            <ul>
              <li>
                <Trans i18nKey="fdm.intro1" defaults="<b>Si aggiunge materiale invece di toglierlo:</b> la stampante scioglie un filo di plastica (filamento) e costruisce l'oggetto uno strato sopra l'altro." components={{ b: <strong /> }} />
              </li>
              <li>
                <Trans i18nKey="fdm.intro2" defaults="<b>Lo zero lo trova da sola:</b> niente azzeramento manuale, la stampante si calibra da sola e (spesso) livella il piatto in automatico." components={{ b: <strong /> }} />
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
            }
            goTo={goTo}
            steps={[
              {
                title: t("Modello 3D"),
                // stampe gia' preparate: sotto «Avanti» (prima spingevano il bottone
                // fuori vista), finche' non si carica o riapre qualcosa
                after: !file && !job && !plates ? <RecentPrints machines={machines} onOpen={(j) => void openJob(j)} /> : null,
                canNext: (!!file && !opening) || !!job,
                blockedHint: opening
                  ? t("Leggo i piatti del progetto…")
                  : plates
                    ? t("I piatti si preparano qui sopra, ognuno per la sua stampante.")
                    : t("Carica prima un modello."),
                wide: !!plates,
                content: plates ? (
                  <ProjectPlates
                    onOpen={(id) =>
                      void api
                        .fdmJob(id)
                        .then((j) => openJob(j))
                        .catch((e) => setError(e instanceof Error ? e.message : String(e)))
                    }
                  />
                ) : (
                  <>
            <div className="fdm-file">
              <label>
                {t("Modello 3D (.3mf / .stl / .obj / .ply / .scad)")}
                <input
                  type="file"
                  ref={fileInputRef}
                  accept=".3mf,.stl,.obj,.ply,.scad"
                  onChange={(e) => {
                    const f = e.target.files?.[0] ?? null;
                    // .scad (OpenSCAD): prima le misure, poi l'STL diventa il modello
                    if (f && /\.scad$/i.test(f.name)) {
                      setScadFile(f);
                      setFile(null);
                    } else {
                      setScadFile(null);
                      setFile(f);
                    }
                    setSourceMeta(null);
                  }}
                />
              </label>
              <div className="muted">{t("Formati: .3mf, .stl, .obj, .ply e i file OpenSCAD .scad (con le misure modificabili). Le impostazioni di stampa sono sempre quelle della stampante che scegli al passo 2.")}</div>
              {scadFile && (
                <ScadCustomizer
                  file={scadFile}
                  onModel={(stl) => {
                    setFile(stl);
                    setJob(null);
                    setPreview(null);
                    setGcode("");
                    setChecks(null);
                  }}
                />
              )}
              {file && sourceMeta && <SourceBanner meta={sourceMeta} fileName={file.name} />}
              {file && !scadFile && (
                <button type="button" className="btn btn-ghost" disabled={opening} onClick={() => void openProject(file)}>
                  {opening ? t("Leggo i piatti del progetto…") : t("Stampalo su più stampanti")}
                </button>
              )}
              {error && !job && <div className="status-err">{error}</div>}
            </div>
            {!file && !job && !scadFile && (
              <ClaudeWorkspace
                machines={machines}
                machineId={machineId}
                onJob={(id) =>
                  void api
                    .fdmJob(id)
                    .then((j) => openJob(j))
                    .catch((e) => setError(e instanceof Error ? e.message : String(e)))
                }
                onScad={(f) => {
                  setScadFile(f);
                  setFile(null);
                }}
              />
            )}
                  </>
                ),
              },
              {
                title: t("Stampante e impostazioni"),
                canNext: !!machineId,
                blockedHint: t("Scegli prima una stampante."),
                content: (
                  <>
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
            {project?.printer && project.machine_id !== machineId && (
              <div className="hint-warn fdm-project-printer">
                <div>
                  {t("Questo progetto era stato preparato per «{{printer}}». FabCompass lo prepara per la stampante scelta qui sopra ({{name}}), con le sue impostazioni: quelle salvate nel progetto non vengono usate.", {
                    printer: project.printer,
                    name: machine?.name ?? "",
                  })}
                </div>
                {project.machine_id && machines.some((m) => m.id === project.machine_id) && (
                  <button type="button" className="btn btn-secondary" onClick={() => setMachineId(project.machine_id ?? "")}>
                    {t("Usa la {{name}}", { name: machines.find((m) => m.id === project.machine_id)?.name ?? "" })}
                  </button>
                )}
              </div>
            )}
            <SplitModel
              file={file}
              machineId={machineId}
              material={materialOf(filamentPreset)}
              onPick={(f) => {
                setFile(f);
                setSourceMeta(null);
              }}
            />
            <MissingMachineLink />
            {machine && (
              <div className="muted" title={machine.slicer?.env}>
                {t("Area di stampa {{x}} × {{y}} × {{z}} mm · ugello {{nozzle}} mm", {
                  x: machine.bed.x,
                  y: machine.bed.y,
                  z: machine.bed.z,
                  nozzle: machine.nozzle?.diameter ?? "?",
                })}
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
              </div>
            )}
            <FilamentPicker machineId={machineId} value={filamentPreset} onChange={setFilamentPreset} />
            <MixColor machineId={machineId} fileName={file?.name ?? null} onChange={setMix} />
            {mix && machineId && <PurgeChoice machineId={machineId} />}
                  </>
                ),
              },
              {
                title: t("Supporti"),
                content: (
                  <>
            <SupportsToggle
              value={supports}
              onChange={setSupports}
              showTree
              supportType={supportType}
              onSupportTypeChange={setSupportType}
            />
            {supports !== "off" && machineId && !(supports === "on" && supportFilament) && (
              <SupportsReminder machineId={machineId} filament={filamentPreset || undefined} />
            )}
            {supports === "on" && presets && machineId && (
              <SupportMaterial
                machineId={machineId}
                filaments={presets.filament}
                main={filamentPreset}
                fileName={file?.name ?? null}
                value={supportFilament}
                onChange={setSupportFilament}
              />
            )}
            <p className="muted small">
              {t("Il supporto non si stacca, o staccato il sotto viene brutto? Fai la")}{" "}
              <Link to="/fdm?tab=calibra&idea=supporti">{t("Prova dei supporti")}</Link>{" "}
              {t("per la tua stampante e il tuo filamento.")}
            </p>
                  </>
                ),
              },
            ]}
            finishLabel={t("Prepara la stampa")}
            onFinal={() => {
              if (file && !job) void generate();
            }}
            onEnterFinal={() => {
              if (file && !job && !busy) void generate();
            }}
            changeNote={t("Se torni a un passo e cambi qualcosa, poi premi «Prepara di nuovo la stampa».")}
            final={{
              title: t("Prepara e stampa"),
              content: (
                <>
                  <div className="panel guided-step">
                    <h3>
                      <span className="guided-n">4</span> {t("Prepara la stampa")} <span className="muted">{t("con OrcaSlicer")}</span>
                    </h3>
            <button className="btn btn-primary" onClick={() => void generate()} disabled={busy || !file || !machineId}>
              {busy ? t("Preparo la stampa… ({{s}} s)", { s: elapsed }) : job ? t("Prepara di nuovo la stampa") : t("Prepara la stampa")}
            </button>
            {!file && job ? <div className="muted">{t("Stampa già preparata: per rifarla carica di nuovo il modello (passo 1).")}</div> : null}
            {!file && job && mix ? (
              <div className="status-warn">
                {t("Questa stampa era già pronta e non ha il colore misto o la sfumatura che hai scelto: stamperebbe un colore solo. Per usarli carica di nuovo il modello al passo 1 e prepara la stampa.")}
              </div>
            ) : null}
            {job && (
              <div className="fdm-status">
                {job.status === "ready" ? (
                  <span className="fdm-status-badge status-ok">{t("Preparazione completata")}</span>
                ) : job.status === "error" ? (
                  <span className="fdm-status-badge status-err">{t("Errore")}</span>
                ) : (
                  <span className="fdm-status-badge status-warn">{t("In preparazione…")}</span>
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
                  </div>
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
              filename={`${baseName(printName(job.name))}.gcode`}
              checklist={FDM_CHECKLIST.map((s) => t(s))}
              handoffApp={
                machine?.connection?.type === "handoff"
                  ? String(machine.connection.app ?? t("lo slicer del produttore"))
                  : undefined
              }
            />
          )}
                </>
              ),
            }}
            aside={
              <div className="gen-stage">
        {!file && !job ? (
          <div className="fdm-stage-empty">
            <p className="empty-title">{t("Niente da mostrare")}</p>
            <p className="empty-sub">{t("Carica un modello 3D (passo 1), poi vai avanti con i passi: l'anteprima 3D comparirà qui.")}</p>
            <button className="btn btn-primary" onClick={() => fileInputRef.current?.click()}>
              {t("Scegli il modello")}
            </button>
          </div>
        ) : jobError ? (
          <div className="fdm-stage-error">
            <p className="error-icon" aria-hidden="true">⚠</p>
            <p className="error-title">{t("La preparazione non è riuscita")}</p>
            <div className="status-err">{jobError}</div>
            <p className="muted">{t("Cosa puoi provare:")}</p>
            <ul>
              <li>{t("Il modello è più grande dell'area di stampa: scegli una stampante più grande (passo 2) o un file più piccolo.")}</li>
              <li>{t("L'errore riguarda il file: riprova con un altro formato (.3mf o .stl).")}</li>
            </ul>
            <button className="btn btn-secondary" onClick={() => void generate()}>
              {t("Riprova")}
            </button>
          </div>
        ) : job && preview ? (
          <div className="fdm-stage-viewer">
            <div className="status-ok">{t("Preparazione completata: il file è pronto. Scaricalo o completa la checklist sotto per inviare alla stampante.")}</div>
            {!file && (
              <div className="fdm-reopened">
                <span className="muted">{t("Stampa riaperta: {{name}}", { name: printName(job.name) })}</span>
                {plates?.rows.some((r) => r.jobId === job.id) && (
                  <button className="btn btn-secondary" type="button" onClick={() => setGoTo({ step: 0, seq: Date.now() })}>
                    ← {t("Torna ai piatti del progetto")}
                  </button>
                )}
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => {
                    setJob(null);
                    setPreview(null);
                    setGcode("");
                    setChecks(null);
                  }}
                >
                  {t("Chiudi")}
                </button>
              </div>
            )}
            <FdmResultViewer preview={preview} jobId={job.id} machine={machine} />
          </div>
        ) : !job ? (
          <div className="fdm-stage-empty">
            <p className="empty-title">{file?.name}</p>
            <p className="empty-sub">{t("Modello caricato. Premi «Avanti» (a sinistra, sotto il file) per scegliere stampante e supporti; alla fine si prepara la stampa e l'anteprima 3D appare qui.")}</p>
          </div>
        ) : timedOut ? (
          <div className="fdm-stage-error">
            <p className="error-icon" aria-hidden="true">⚠</p>
            <p className="error-title">{t("La preparazione non è riuscita")}</p>
            <p className="muted">{t("Preparazione troppo lunga: il modello è molto grande o l'elaborazione è lenta. Riprova.")}</p>
            <button className="btn btn-secondary" onClick={() => void generate()}>
              {t("Riprova")}
            </button>
          </div>
        ) : (
          <div className="fdm-stage-empty">
            <p className="empty-title">{t("Preparo la stampa…")}</p>
            <p className="muted">{t("A seconda delle dimensioni del modello può richiedere da pochi secondi a qualche minuto.")}</p>
            <div className="fdm-progress" aria-hidden="true">
              <span />
            </div>
            {elapsed > 0 ? <p className="muted">{t("da {{s}} s", { s: elapsed })}</p> : null}
          </div>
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
            }
          />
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
        {busy ? t("Rifaccio la preparazione…") : t("Rifai con i supporti (ad albero)")}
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
  const [translated, setTranslated] = useState("");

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
      setTranslated(r.searched && r.searched.toLowerCase() !== query.trim().toLowerCase() ? r.searched : "");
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
          placeholder={t("Colore o marca (es. nero opaco, Prusament)…")}
          aria-label={t("Cerca colore / brand…")}
        />
        <button className="btn btn-primary" onClick={() => void search()} disabled={busy}>
          {busy ? t("Cercando colori…") : t("Cerca")}
        </button>
      </div>
      {error && <div className="status-err">{error}</div>}
      {!busy && !error && translated && (
        <div className="muted small">{t("La libreria è in inglese: ho cercato «{{q}}».", { q: translated })}</div>
      )}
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

