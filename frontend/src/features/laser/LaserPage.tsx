import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";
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
  Step,
  WarningList,
  Why,
  baseName,
  useIncomingFile,
} from "../../components/Guided";
// ToolpathViewer vive ancora in features/cnc: in fase 1 si sposterà in ui/ condivisa.
import ToolpathViewer from "../cnc/ToolpathViewer";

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
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [machineId, setMachineId] = useState("");
  const [materialId, setMaterialId] = useState("");
  const [origin, setOrigin] = useState<"bottom_left" | "design">("bottom_left");
  const [file, setFile] = useState<File | null>(null);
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
  // Materiale scelto dalla guida Materiali ("Usalo nel laser")
  const location = useLocation();
  const wantedMaterial = (location.state as { materialId?: string } | null)?.materialId;

  // File aperto dalla Cerca ("Apri nella ..."): arriva gia' scelto al passo 2.
  useIncomingFile(({ file: f, meta }) => {
    setFile(f);
    setSourceMeta(meta ?? null);
    setJob(null);
  });

  useEffect(() => {
    api
      .machines()
      .then((m) => {
        const laser = m.filter((x) => x.process === "laser");
        setMachines(laser);
        setMachineId((cur) => cur || laser[0]?.id || "");
      })
      .catch(() =>
        setError("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`."),
      );
    api.tools().then((t) => setTools(t.filter((x) => x.type === "laser"))).catch(() => undefined);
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
      `Indosso occhiali di protezione specifici per questo laser${
        machine?.laser?.wavelength_nm ? ` (${machine.laser.wavelength_nm} nm)` : ""
      }: gli occhiali normali NON proteggono.`,
      "Ho messo a fuoco il laser sulla superficie del materiale (distanza indicata dal produttore).",
      origin === "bottom_left"
        ? "Ho posizionato il laser sull'angolo in basso a sinistra del materiale e impostato lì lo zero."
        : "Ho impostato lo zero nel punto che corrisponde allo zero del disegno.",
      "Aspirazione accesa o finestra aperta: il fumo del taglio è irritante.",
      "Il materiale è sicuro per il laser (niente PVC, vinile o similpelle sintetica) e il piano sotto è resistente al calore.",
      "Non lascio il laser incustodito e ho un estintore a portata di mano.",
    ],
    [machine, origin],
  );

  const preview = job?.preview ?? null;

  return (
    <section className="page">
      <h1>Laser</h1>
      <p className="muted">
        Incidi o taglia legno, compensato, cartone, plexiglass… partendo da un disegno 2D.
        Segui i passi: potenza e velocità consigliate sono già compilate.
      </p>
      <details className="panel guided-intro">
        <summary>Non ho mai usato un laser: cosa devo sapere?</summary>
        <ul>
          <li>
            <strong>Potenza e velocità decidono tutto:</strong> veloce e poca potenza = incisione
            leggera; lento e piena potenza = taglio. Prova sempre su un ritaglio dello stesso
            materiale.
          </li>
          <li>
            <strong>Messa a fuoco:</strong> il raggio deve essere a fuoco sulla superficie,
            altrimenti non incide e non taglia.
          </li>
          <li>
            <strong>Sicurezza prima di tutto:</strong> occhiali specifici, aspirazione, mai
            incustodito. Alcuni materiali (PVC, vinile) liberano gas tossici: vietati.
          </li>
          <li>
            <strong>Il file giusto è un disegno 2D</strong> (DXF o SVG in millimetri).
          </li>
        </ul>
      </details>

      <Step n={1} title="Scegli il laser">
        <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
          {machines.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </select>
        {machine && (
          <div className="muted">
            Area di lavoro {machine.bed.x} × {machine.bed.y} mm · potenza{" "}
            {machine.laser?.max_power_w ?? "?"} W
            {machine.laser?.wavelength_nm ? ` · ${machine.laser.wavelength_nm} nm` : ""}
          </div>
        )}
      </Step>

      <Step
        n={2}
        title="Carica il disegno"
        help="DXF (da Fusion 360, LibreCAD, FreeCAD…) o SVG (da Inkscape, Illustrator…): le misure vengono lette in millimetri."
      >
        <Why>
          Usa linee <span style={{ color: "#ff5555" }}>rosse</span> per ciò che va tagliato e{" "}
          <span style={{ color: "#6f8cff" }}>blu</span> per ciò che va inciso: ogni operazione
          lavora solo sulle sue linee. Le linee di altri colori vengono usate da entrambe.
          L'incisione viene sempre fatta prima del taglio, così il pezzo non si sposta.
        </Why>
        <input
          type="file"
          accept=".dxf,.svg"
          onChange={(e) => {
            setFile(e.target.files?.[0] ?? null);
            setSourceMeta(null);
          }}
        />
        {file && sourceMeta && <SourceBanner meta={sourceMeta} fileName={file.name} />}
        {file && !sourceMeta && <div className="muted">File scelto: {file.name}</div>}
      </Step>

      <Step n={3} title="Materiale">
        <select value={materialId} onChange={(e) => setMaterialId(e.target.value)}>
          {materials.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
              {m.safe ? "" : " ⚠ vietato"}
            </option>
          ))}
        </select>
        {unsafe && (
          <div className="error">
            ⚠ {material?.notes || "Materiale non sicuro per il laser."} La generazione è bloccata.
          </div>
        )}
        {!unsafe && material?.notes && <div className="muted">{material.notes}</div>}
        <div className="muted">
          Non conosci il materiale? <a href="/materiali" target="_blank" rel="noreferrer">Guida materiali ↗</a>
        </div>
      </Step>

      <Step n={4} title="Cosa vuoi fare?">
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
                <strong>{OP_INFO[op].title}</strong>
              </label>
              <div className="muted">{OP_INFO[op].what}</div>
              {st.enabled && (
                <div className="guided-row">
                  <label>
                    Potenza (%)
                    <input
                      type="number"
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
                  <label>
                    Velocità (mm/min)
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
              )}
            </div>
          );
        })}
        <Why>
          I valori di partenza sono prudenti. Se l'incisione è troppo chiara aumenta la potenza o
          abbassa la velocità; se il taglio non attraversa, abbassa la velocità. Ogni materiale e
          ogni laser sono diversi: fai una prova su un ritaglio.
        </Why>
      </Step>

      <Step n={5} title="Dove si trova lo zero?">
        <label className="guided-radio">
          <input
            type="radio"
            checked={origin === "bottom_left"}
            onChange={() => setOrigin("bottom_left")}
          />
          <span>
            <strong>Angolo in basso a sinistra del materiale</strong> (consigliato).
          </span>
        </label>
        <label className="guided-radio">
          <input type="radio" checked={origin === "design"} onChange={() => setOrigin("design")} />
          <span>
            <strong>Coordinate del disegno</strong> (per chi ha già posizionato il disegno nel CAD).
          </span>
        </label>
      </Step>

      <div className="panel">
        <button
          onClick={generate}
          disabled={busy || !file || !machineId || enabled.length === 0 || !!unsafe}
        >
          {busy ? "Calcolo del percorso…" : "Genera il percorso laser"}
        </button>
        {!file && <span className="muted"> Carica prima un disegno (passo 2).</span>}
        {error && <div className="error">{error}</div>}
      </div>

      {job && preview && (
        <>
          <div className="panel">
            <h3>Risultato</h3>
            <div className="muted">
              {preview.bounds &&
                `Percorso ${preview.bounds.width} × ${preview.bounds.height} mm · `}
              circa {Math.max(1, Math.round(preview.est_time_min ?? 0))} min
            </div>
            <WarningList warnings={preview.warnings} />
          </div>
          <div className="grid2">
            <div className="panel">
              <h3>Anteprima</h3>
              <ToolpathViewer preview={preview} mode="laser" />
              <div className="legend">
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-laser-on" /> laser acceso
                </span>
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-rapid" /> spostamento a vuoto
                </span>
              </div>
            </div>
            <RunPanel
              process="laser"
              machineId={machineId}
              jobId={job.id}
              gcode={gcode}
              filename={`${baseName(job.name)}${String(machine?.file_extension ?? ".nc")}`}
              checklist={checklist}
            />
          </div>
          <div className="panel">
            <button className="mini" onClick={() => setShowGcode((v) => !v)}>
              {showGcode ? "Nascondi G-code" : "Mostra G-code (per esperti)"}
            </button>
            {showGcode && <pre className="gcode">{gcode}</pre>}
          </div>
        </>
      )}
    </section>
  );
}
