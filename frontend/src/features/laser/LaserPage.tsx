import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { useDeepLink } from "../../components/deepLink";
import { Trans, useTranslation } from "react-i18next";
import ToolTabs from "../../components/ToolTabs";
import ImageToLines, { type TracePreview } from "../../components/ImageToLines";
import ClaudeChat from "../fdm/ClaudeChat";
import NestShapes from "../../components/NestShapes";
import { api } from "../../api/client";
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
  WarningList,
  Why,
  baseName,
  useIncomingFile,
} from "../../components/Guided";
import Wizard from "../../components/Wizard";
import BusyIndicator from "../../components/BusyIndicator";
// ToolpathViewer vive ancora in features/cnc: in fase 1 si sposterà in ui/ condivisa.
import ToolpathViewer from "../cnc/ToolpathViewer";
import CrystalPanel from "./CrystalPanel";
import GalvoPhotoPanel from "./GalvoPhotoPanel";
import MetalColorPanel from "./MetalColorPanel";
import FocusPanel from "./FocusPanel";
import ConnectPanel from "./ConnectPanel";
import BoxGenerator from "./BoxGenerator";
import FrameButton from "./FrameButton";
import RotaryPanel from "./RotaryPanel";
import LaserCamera from "./LaserCamera";
import LaserIdeas from "./LaserIdeas";
import SheetPanel from "./SheetPanel";
import "./laser.css";
import "../fdm/fdm.css";
import MissingMachineLink from "../profiles/MissingMachineLink";

// Laser guidato (2026-11-01): stessi passi della CNC, linguaggio per chi
// non ha mai usato un laser. Materiali non sicuri (es. PVC: libera gas
// tossici e corrosivi) BLOCCANO la generazione.

type LaserOp = "engrave_2d" | "profile";

const OP_INFO: Record<LaserOp, { title: string; what: string; feedKey: string }> = {
  engrave_2d: {
    title: "Incidi le linee",
    what: "Il laser segue le linee del disegno con poca potenza: marca la superficie senza attraversarla.",
    feedKey: "engrave",
  },
  profile: {
    title: "Taglia la forma",
    what:
      "Il laser segue il contorno lentamente e a piena potenza per attraversare il materiale. Il bordo viene compensato dello spessore del raggio (kerf), fori compresi.",
    feedKey: "profile",
  },
};

interface OpState {
  enabled: boolean;
  power: number;
  feed: number;
}

function recommended(op: LaserOp, tool: Tool | undefined, machine: MachineProfile | undefined) {
  const base = Number(machine?.laser?.default_power ?? 50);
  const power = op === "profile" ? 100 : Math.min(base, 60);
  const feed = tool?.feeds?.[OP_INFO[op].feedKey] ?? (op === "profile" ? 200 : 1500);
  return { power, feed };
}

export default function LaserPage() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [machineId, setMachineId] = useState("");
  const [materialId, setMaterialId] = useState("");
  const [tab, setTab] = useState<"disegno" | "casse" | "foto" | "idee" | "foglio" | "prova" | "cristallo" | "metallo" | "fuoco" | "collega">("disegno");
  // scheda Foto: laser a portale (G-code) o galvo a fibra (invio diretto)
  const [photoKind, setPhotoKind] = useState<"portale" | "galvo">("portale");
  const idea = useDeepLink(["disegno", "casse", "foto", "idee", "foglio", "prova", "cristallo", "metallo", "fuoco", "collega"] as const, setTab);
  const [origin, setOrigin] = useState<"bottom_left" | "design">("bottom_left");
  const [file, setFile] = useState<File | null>(null);
  // anteprima della foto trasformata in linee (ImageToLines), nel riquadro grande
  const [tracePrev, setTracePrev] = useState<TracePreview | null>(null);
  const [sourceMeta, setSourceMeta] = useState<SiteFileMeta | null>(null);
  const [ops, setOps] = useState<Record<LaserOp, OpState>>({
    engrave_2d: { enabled: true, power: 0, feed: 0 },
    profile: { enabled: false, power: 0, feed: 0 },
  });
  const [job, setJob] = useState<Job | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  // Materiale scelto dalla guida Materiali ("Usalo nel laser")
  const location = useLocation();
  const wantedMaterial = (location.state as { materialId?: string } | null)?.materialId;

  // File aperto dalla Cerca ("Apri nella ..."): arriva gia' scelto al passo 1.
  useIncomingFile(({ file: f, meta }) => {
    setFile(f);
    setSourceMeta(meta ?? null);
    setJob(null);
  });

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
    api.tools().then((tl) => setTools(tl.filter((x) => x.type === "laser"))).catch(() => undefined);
    api
      .materials()
      .then((all) => {
        const list = all.filter((m) => !m.processes?.length || m.processes.includes("laser"));
        setMaterials(list);
        setMaterialId(
          (list.find((x) => x.id === wantedMaterial) ?? list.find((x) => x.safe) ?? list[0])?.id ?? "",
        );
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const machine = machines.find((m) => m.id === machineId);
  const material = materials.find((m) => m.id === materialId);
  // utensile laser della macchina: quello col nome del marchio, altrimenti il primo
  const tool =
    tools.find((t) => machine && t.name.toLowerCase().includes(machine.brand.toLowerCase())) ??
    tools[0];

  // consigliati ricalcolati al cambio macchina (potenza/velocita' dipendono dal laser)
  useEffect(() => {
    if (!machine) return;
    setOps((cur) => ({
      engrave_2d: { ...cur.engrave_2d, ...recommended("engrave_2d", tool, machine) },
      profile: { ...cur.profile, ...recommended("profile", tool, machine) },
    }));
  }, [machine, tool]);

  const enabled = (Object.keys(ops) as LaserOp[]).filter((op) => ops[op].enabled);
  const unsafe = material && !material.safe;

  // Impostazioni con cui e' stato generato il percorso: se l'utente torna
  // indietro e cambia potenza, materiale, origine... il percorso vecchio non
  // deve restare pronto per l'invio (si rigenera tornando all'ultimo passo).
  const settingsKey = JSON.stringify([
    file ? [file.name, file.size, file.lastModified] : null,
    machineId,
    materialId,
    origin,
    tool?.id ?? "",
    enabled.map((op) => [op, ops[op].power, ops[op].feed]),
  ]);
  const jobKey = useRef<string | null>(null);
  useEffect(() => {
    if (!job || busy || jobKey.current === null || jobKey.current === settingsKey) return;
    jobKey.current = null;
    setJob(null);
    setGcode("");
    setShowGcode(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settingsKey]);

  async function generate() {
    if (!file || !machineId || enabled.length === 0 || unsafe) return;
    setBusy(true);
    setError("");
    setJob(null);
    setGcode("");
    const plan: JobPlan = {
      operations: enabled.map((op) => ({
        type: op,
        tool_id: tool?.id,
        power: ops[op].power,
        feed: ops[op].feed,
      })),
      material_id: materialId || undefined,
      origin,
    };
    try {
      const j = await api.createGuidedJob("laser", file, machineId, plan);
      jobKey.current = settingsKey;
      setJob(j);
      setGcode(await api.laserGcode(j.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const checklist = useMemo(
    () => [
      machine?.laser?.wavelength_nm
        ? t("Indosso occhiali di protezione specifici per questo laser ({{nm}} nm): gli occhiali normali NON proteggono.", { nm: machine.laser.wavelength_nm })
        : t("Indosso occhiali di protezione specifici per questo laser: gli occhiali normali NON proteggono."),
      t("Ho messo a fuoco il laser sulla superficie del materiale (distanza indicata dal produttore)."),
      origin === "bottom_left"
        ? t("Ho posizionato il laser sull'angolo in basso a sinistra del materiale e impostato lì lo zero.")
        : t("Ho impostato lo zero nel punto che corrisponde allo zero del disegno."),
      t("Aspirazione accesa o finestra aperta: il fumo del taglio è irritante."),
      t("Il materiale è sicuro per il laser (niente PVC, vinile o similpelle sintetica) e il piano sotto è resistente al calore."),
      t("Non lascio il laser incustodito e ho un estintore a portata di mano."),
    ],
    [machine, origin, t],
  );

  const preview = job?.preview ?? null;

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <p className="overline">{t("PRODUZIONE")}</p>
          <h1>{t("Incisione laser")}</h1>
          <p className="sub">
            {tab === "foto"
              ? t("Incidi una foto su legno, cartone, pelle o ardesia: a puntini o a sfumature, con lo sfondo tolto se vuoi.")
              : tab === "idee"
              ? t("Portachiavi, targhette, sottobicchieri, segnalibri, scritte piene e i tuoi disegni: con copie e incastro sul foglio.")
              : tab === "foglio"
              ? t("Metti insieme oggetti diversi (idee, foto e i tuoi disegni) sullo stesso foglio: FabCompass li incastra da solo per usare meno materiale.")
              : tab === "prova"
              ? t("Prima di un lavoro nuovo prova potenza e velocità su un ritaglio dello stesso materiale.")
              : tab === "collega"
              ? t("La prima volta con un laser a diodo via USB: scegli la porta, FabCompass legge le impostazioni della macchina e ti dice cosa sistemare.")
              : tab === "fuoco"
              ? t("Mettere a fuoco il laser passo passo, con la prova a rampa che dice di quanto spostare la testa.")
              : tab === "metallo"
              ? t("Immagini a colori sull'acciaio inox o sul titanio con un laser a fibra MOPA o un diodo potente: prima la griglia di prova, poi i tuoi colori.")
              : tab === "cristallo"
              ? t("Una foto dentro un blocco di cristallo K9, a puntini, con un laser verde o UV collegato direttamente: niente EZCAD.")
              : tab === "casse"
              ? t("Crea una scatola a incastro dalle misure in millimetri: il disegno dei pezzi si aggiorna da solo e da lì prepari il taglio laser.")
              : t("Incidi o taglia legno, compensato, cartone, plexiglass… da un disegno 2D: 1 file → 2 operazioni → 3 anteprima → 4 invio. I valori consigliati sono già compilati.")}
          </p>
        </div>
      </div>
      <ToolTabs
        label={t("Strumenti laser")}
        value={tab}
        onChange={setTab}
        items={[
          { id: "disegno", label: "Dal tuo disegno", thumb: "tool-laser-disegno" },
          { id: "idee", label: "Idee e scritte", thumb: "laser-targhetta" },
          { id: "foto", label: "Foto", thumb: "laser-foto" },
          { id: "foglio", label: "Foglio con più oggetti", thumb: "laser-foglio" },
          { id: "casse", label: "Casse", thumb: "laser-scatola" },
          { id: "prova", label: "Prova materiale", thumb: "laser-prova" },
          { id: "cristallo", label: "Cristallo", thumb: "laser-cristallo" },
          { id: "metallo", label: "Colori sul metallo", thumb: "laser-metallo-colori" },
          { id: "fuoco", label: "Fuoco del laser", thumb: "laser-fuoco" },
          { id: "collega", label: "Collega il laser", thumb: "laser-collega" },
        ]}
      />

      {tab === "foto" ? (
        <>
          <div className="panel guided-step">
            <div className="muted small">{t("Che laser usi?")}</div>
            <div className="row-buttons">
              <button className={photoKind === "portale" ? "btn btn-primary" : "btn btn-ghost"} onClick={() => setPhotoKind("portale")}>
                {t("A portale (diodo, CO2)")}
              </button>{" "}
              <button className={photoKind === "galvo" ? "btn btn-primary" : "btn btn-ghost"} onClick={() => setPhotoKind("galvo")}>
                {t("Galvo a fibra (ComMarker B4 e simili)")}
              </button>
            </div>
          </div>
          {photoKind === "galvo" ? (
            <GalvoPhotoPanel />
          ) : (
            <LaserIdeas key="foto" only={["foto"]} intro={t("Carica una foto: l'anteprima mostra come verrà incisa. Le foto con un soggetto ben illuminato e lo sfondo semplice vengono meglio.")} />
          )}
        </>
      ) : tab === "idee" ? (
        <LaserIdeas
          key={`idee-${idea ?? ""}`}
          initialKind={idea}
          only={["portachiavi", "targhetta", "sottobicchiere", "segnalibro", "stencil", "scritta", "disegno", "*"]}
          intro={t("Scegli un'idea, scrivi il testo, scegli il materiale: potenza e velocità sono già pronte.")}
        />
      ) : tab === "foglio" ? (
        <SheetPanel />
      ) : tab === "prova" ? (
        <LaserIdeas key="prova" only={["prova"]} intro={t("Ogni casella è incisa con una potenza (righe) e una velocità (colonne) diverse: guarda quale viene meglio e usa quei valori.")} />
      ) : tab === "cristallo" ? (
        <CrystalPanel />
      ) : tab === "metallo" ? (
        <MetalColorPanel />
      ) : tab === "fuoco" ? (
        <FocusPanel />
      ) : tab === "collega" ? (
        <ConnectPanel />
      ) : tab === "casse" ? <BoxGenerator /> : (
        <>
        {/* Passi in alto, uno alla volta (2026-11-25): disegno, laser,
            materiale, operazioni, zero; poi genera e lavora. */}
        <Wizard
          header={
            <details className="panel guided-intro">
              <summary>{t("Non ho mai usato un laser: cosa devo sapere?")}</summary>
              <ul>
                <li>
                  <Trans i18nKey="laser.intro1" defaults="<b>Potenza e velocità decidono tutto:</b> veloce e poca potenza = incisione leggera; lento e piena potenza = taglio. Prova sempre su un ritaglio dello stesso materiale." components={{ b: <strong /> }} />
                </li>
                <li>
                  <Trans i18nKey="laser.intro2" defaults="<b>Messa a fuoco:</b> il raggio deve essere a fuoco sulla superficie, altrimenti non incide e non taglia." components={{ b: <strong /> }} />
                </li>
                <li>
                  <Trans i18nKey="laser.intro3" defaults="<b>Sicurezza prima di tutto:</b> occhiali specifici, aspirazione, mai incustodito. Alcuni materiali (PVC, vinile) liberano gas tossici: vietati." components={{ b: <strong /> }} />
                </li>
                <li>
                  <Trans i18nKey="laser.intro4" defaults="<b>Il file giusto è un disegno 2D</b> (DXF o SVG in millimetri)." components={{ b: <strong /> }} />
                </li>
              </ul>
            </details>
          }
          steps={[
            {
              title: t("Il disegno"),
              help: t("DXF (da Fusion 360, LibreCAD, FreeCAD…) o SVG (da Inkscape, Illustrator…): le misure vengono lette in millimetri."),
              canNext: !!file,
              blockedHint: t("Carica prima un disegno."),
              content: (
                <>
          <Why>
            <Trans
              i18nKey="laser.whyColors"
              defaults="Usa linee <red>rosse</red> per ciò che va tagliato e <blu>blu</blu> per ciò che va inciso: ogni operazione lavora solo sulle sue linee. Le linee di altri colori vengono usate da entrambe. L'incisione viene sempre fatta prima del taglio, così il pezzo non si sposta."
              components={{ red: <span style={{ color: "var(--err)" }} />, blu: <span style={{ color: "var(--info)" }} /> }}
            />
          </Why>
          <input
            ref={fileInputRef}
            type="file"
            accept=".dxf,.svg"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setSourceMeta(null);
            }}
          />
          {file && sourceMeta && <SourceBanner meta={sourceMeta} fileName={file.name} />}
          {file && !sourceMeta && <div className="muted">{t("File scelto: {{name}}", { name: file.name })}</div>}
          <NestShapes
            file={file}
            sheet={machine?.bed ? { x: Number(machine.bed.x), y: Number(machine.bed.y) } : undefined}
            defaultSpacing={3}
            onUse={(f) => {
              setFile(f);
              setSourceMeta(null);
            }}
          />
          <ImageToLines
              onPreview={setTracePrev}
            onUse={(f) => {
              setFile(f);
              setSourceMeta(null);
            }}
          />
          <details className="img2lines claude-draw">
            <summary>{t("Non hai il disegno? Descrivilo e lo disegna l'IA")}</summary>
            <ClaudeChat
              area="laser"
              onDrawing={(f) => {
                setFile(f);
                setSourceMeta(null);
              }}
            />
          </details>
                </>
              ),
            },
            {
              title: t("Il laser"),
              canNext: !!machineId,
              content: (
                <>
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            {machines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
          <MissingMachineLink />
          {machine && (
            <div className="muted">
              {t("Area di lavoro {{x}} × {{y}} mm · potenza {{w}} W", {
                x: machine.bed.x,
                y: machine.bed.y,
                w: machine.laser?.max_power_w ?? "?",
              })}
              {machine.laser?.wavelength_nm ? ` · ${machine.laser.wavelength_nm} nm` : ""}
            </div>
          )}
                </>
              ),
            },
            {
              title: t("Materiale"),
              canNext: !unsafe,
              blockedHint: t("Questo materiale non si può lavorare con il laser."),
              content: (
                <>
          <select value={materialId} onChange={(e) => setMaterialId(e.target.value)}>
            {materials.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
                {m.safe ? "" : t(" ⚠ vietato")}
              </option>
            ))}
          </select>
          {unsafe && (
            <div className="status-warn">
              ⚠ {material?.notes || t("Materiale non sicuro per il laser.")} {t("La generazione è bloccata.")}
            </div>
          )}
          {!unsafe && material?.notes && <div className="muted">{material.notes}</div>}
          <div className="muted">
            {t("Non conosci il materiale?")}{" "}
            <a href="/materiali" target="_blank" rel="noreferrer">{t("Guida materiali ↗")}</a>
          </div>
                </>
              ),
            },
            {
              title: t("Cosa vuoi fare"),
              canNext: enabled.length > 0,
              blockedHint: t("Scegli almeno un'operazione."),
              content: (
                <>
          {(Object.keys(OP_INFO) as LaserOp[]).map((op) => {
            const st = ops[op];
            return (
              <div key={op} className={st.enabled ? "guided-op guided-op-on" : "guided-op"}>
                <label className="guided-op-head">
                  <input
                    type="checkbox"
                    checked={st.enabled}
                    onChange={(e) =>
                      setOps((cur) => ({ ...cur, [op]: { ...cur[op], enabled: e.target.checked } }))
                    }
                  />
                  <strong>{t(OP_INFO[op].title)}</strong>
                </label>
                <div className="muted">{t(OP_INFO[op].what)}</div>
                {st.enabled && (
                  <>
                    <div className="laser-power">
                      <label>
                        {t("Potenza (%)")}
                        <input
                          type="range"
                          min={1}
                          max={100}
                          value={st.power}
                          onChange={(e) =>
                            setOps((cur) => ({
                              ...cur,
                              [op]: {
                                ...cur[op],
                                power: Math.max(1, Math.min(100, Number(e.target.value) || 1)),
                              },
                            }))
                          }
                        />
                      </label>
                      <span className="laser-power-readout">{st.power}%</span>
                    </div>
                    <div className="guided-row">
                      <label>
                        {t("Velocità (mm/min)")}
                        <input
                          type="number"
                          min={10}
                          step={50}
                          value={st.feed}
                          onChange={(e) =>
                            setOps((cur) => ({
                              ...cur,
                              [op]: { ...cur[op], feed: Number(e.target.value) || 10 },
                            }))
                          }
                        />
                      </label>
                    </div>
                  </>
                )}
              </div>
            );
          })}
          <Why>
            {t("I valori di partenza sono prudenti. Se l'incisione è troppo chiara aumenta la potenza o abbassa la velocità; se il taglio non attraversa, abbassa la velocità. Ogni materiale e ogni laser sono diversi: fai una prova su un ritaglio.")}
          </Why>
                </>
              ),
            },
            {
              title: t("Lo zero"),
              content: (
                <>
          <label className="guided-radio">
            <input
              type="radio"
              checked={origin === "bottom_left"}
              onChange={() => setOrigin("bottom_left")}
            />
            <span>
              <Trans i18nKey="laser.origin1" defaults="<b>Angolo in basso a sinistra del materiale</b> (consigliato)." components={{ b: <strong /> }} />
            </span>
          </label>
          <label className="guided-radio">
            <input type="radio" checked={origin === "design"} onChange={() => setOrigin("design")} />
            <span>
              <Trans i18nKey="laser.origin2" defaults="<b>Coordinate del disegno</b> (per chi ha già posizionato il disegno nel CAD)." components={{ b: <strong /> }} />
            </span>
          </label>
                </>
              ),
            },
          ]}
          finishLabel={t("Genera il percorso laser")}
          onFinal={() => void generate()}
          onEnterFinal={() => {
            if (file && !job && !busy) void generate();
          }}
          changeNote={t("Se torni a un passo e cambi qualcosa, il percorso si rigenera da solo quando torni qui.")}
          final={{
            title: t("Genera e lavora"),
            content: (
              <>
                <div className="panel guided-step">
                  <h3>
                    <span className="guided-n">6</span> {t("Il percorso laser")}
                  </h3>
              <button
                className="btn btn-primary"
                onClick={generate}
                disabled={busy || !file || !machineId || enabled.length === 0 || !!unsafe}
              >
                {busy ? t("Calcolo del percorso…") : job ? t("Genera di nuovo il percorso") : t("Genera il percorso laser")}
              </button>
              {error && (
                <div className="status-err">
                  {error}
                  <div className="small">
                    {t("Se l'errore si ripete, riavvia FabCompass e riprova.")}
                  </div>
                </div>
              )}
                </div>
                {job && preview && (
                  <>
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
              {busy && !(job && preview) ? (
                <div className="panel">
                  <BusyIndicator label={t("Calcolo del percorso…")} />
                </div>
              ) : (
                <>
            {!(job && preview) && tracePrev ? (
              <div className="panel trace-stage">
                <h3>{t("Anteprima delle linee")}</h3>
                <img src={`data:image/png;base64,${tracePrev.png}`} alt={t("Linee trovate")} />
                <div className="muted">{tracePrev.info}</div>
                <div className="muted small">{t("Regola a sinistra finché le linee arancioni seguono bene il disegno, poi premi «Usa queste linee».")}</div>
              </div>
            ) : !(job && preview) ? (
              <div className="fdm-stage-empty">
                <p className="empty-title">{t("Nessun percorso laser generato")}</p>
                <p className="empty-sub">{file ? t("Disegno caricato: {{name}}. Vai avanti con i passi (laser, materiale, operazioni, zero) e alla fine premi «Genera il percorso laser»: l'anteprima apparirà qui.", { name: file.name }) : t("Carica un disegno DXF/SVG (passo 1): l'anteprima del percorso comparirà qui.")}</p>
                {!file && (
                  <button className="btn btn-primary" onClick={() => fileInputRef.current?.click()}>
                    {t("Scegli il disegno")}
                  </button>
                )}
              </div>
            ) : (
              <>
              <div className="panel">
                <h3>{t("Risultato")}</h3>
                <div className="status-ok">{t("Percorso laser generato: {{name}}", { name: baseName(job.name) })}</div>
                <div className="muted">
                  {preview.bounds &&
                    t("Percorso {{w}} × {{h}} mm · ", { w: preview.bounds.width, h: preview.bounds.height })}
                  {t("circa {{min}} min", { min: Math.max(1, Math.round(preview.est_time_min ?? 0)) })}
                </div>
                <WarningList warnings={preview.warnings} />
              </div>
              <div className="panel">
                <h3>{t("Anteprima")}</h3>
                <ToolpathViewer preview={preview} mode="laser" />
                <div className="legend">
                  <span className="legend-item">
                    <span className="legend-swatch legend-swatch-laser-on" /> {t("laser acceso")}
                  </span>
                  <span className="legend-item">
                    <span className="legend-swatch legend-swatch-rapid" /> {t("spostamento a vuoto")}
                  </span>
                </div>
              </div>
              </>
            )}
                </>
              )}
              {job && preview && (
                <>
            {machine?.bed && (
              <LaserCamera
                machineId={machineId}
                bed={{ x: Number(machine.bed.x), y: Number(machine.bed.y) }}
                jobId={job.id}
                preview={preview}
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
              {showGcode && <pre className="gcode">{gcode}</pre>}
            </div>
                </>
              )}
            </div>
          }
        />
        </>
      )}
    </section>
  );
}