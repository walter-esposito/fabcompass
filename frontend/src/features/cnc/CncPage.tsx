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

export default function CncPage() {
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
  // Materiale scelto dalla guida Materiali ("Usalo nella CNC")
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
        const cnc = m.filter((x) => x.process === "cnc");
        setMachines(cnc);
        setMachineId((cur) => cur || cnc[0]?.id || "");
      })
      .catch(() => setError("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`."));
    api.tools().then((t) => setTools(t.filter((x) => x.type !== "laser"))).catch(() => undefined);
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
        const tool = choices.find((t) => t.id === cur[op].toolId) ?? choices[0];
        const rec = recommend(op, tool, material, thickness);
        next[op] = { ...cur[op], ...rec };
      }
      return next;
    });
  }, [tools, material, thickness]);

  function patchOp(op: CncOp, patch: Partial<OpState>, custom = true) {
    setOps((cur) => ({ ...cur, [op]: { ...cur[op], ...patch, custom: cur[op].custom || custom } }));
  }

  function resetOp(op: CncOp) {
    const tool = tools.find((t) => t.id === ops[op].toolId);
    setOps((cur) => ({
      ...cur,
      [op]: { ...cur[op], ...recommend(op, tool, material, thickness), custom: false },
    }));
  }

  function chooseTool(op: CncOp, toolId: string) {
    const tool = tools.find((t) => t.id === toolId);
    // cambiare utensile ricalcola i consigliati (velocita'/passate dipendono dalla fresa)
    setOps((cur) => ({
      ...cur,
      [op]: { ...cur[op], ...recommend(op, tool, material, thickness), toolId, custom: false },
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
      .map((op) => tools.find((t) => t.id === ops[op].toolId)?.name)
      .filter(Boolean);
    return [
      "Il materiale è fissato bene al piano (morsetti, viti o biadesivo) e i morsetti sono lontani dal percorso della fresa.",
      `Ho montato l'utensile giusto (${toolNames.join(", ") || "fresa"}) ben serrato nella pinza.` +
        (enabledOps.length > 1
          ? " Tra un'operazione e l'altra la macchina si ferma per il cambio utensile."
          : ""),
      origin === "bottom_left"
        ? "Ho azzerato X e Y sull'angolo in basso a sinistra del materiale."
        : "Ho azzerato X e Y nel punto che corrisponde allo zero del disegno.",
      "Ho azzerato Z sulla superficie del materiale (sonda, oppure foglio di carta tra fresa e materiale).",
      "Ho occhiali di protezione, aspirazione/aria accesa, capelli e maniche raccolti, mani lontane dalla fresa.",
      "So dov'è il pulsante di arresto e resto vicino alla macchina durante il lavoro.",
    ];
  }, [enabledOps, ops, tools, origin]);

  const preview = job?.preview ?? null;

  return (
    <section className="page">
      <h1>CNC</h1>
      <p className="muted">
        Ricava un pezzo da una lastra (legno, MDF, plexiglass…) partendo da un disegno 2D.
        Segui i passi: i valori consigliati sono già compilati e spiegati.
      </p>
      <details className="panel guided-intro">
        <summary>Vengo dalla stampa 3D: cosa cambia con la CNC?</summary>
        <ul>
          <li>
            <strong>Si toglie materiale invece di aggiungerlo:</strong> la fresa (una punta che
            gira veloce) scava una lastra fissata al piano.
          </li>
          <li>
            <strong>Lo zero lo decidi tu:</strong> prima di partire porti la fresa sull'angolo
            del materiale (X/Y) e sulla sua superficie (Z) e lo "azzeri". Sulla stampante 3D lo
            fa l'homing da solo.
          </li>
          <li>
            <strong>Profondità e passate:</strong> la fresa non scende tutta in una volta, ma a
            strati (come i layer, al contrario).
          </li>
          <li>
            <strong>Il pezzo va bloccato:</strong> se si muove si rovina il lavoro o si rompe la
            fresa. Non c'è un piatto che "tiene" come il primo layer.
          </li>
          <li>
            <strong>Il file giusto è un disegno 2D</strong> (DXF o SVG in millimetri), non un
            modello 3D (STL).
          </li>
        </ul>
      </details>

      <Step n={1} title="Scegli la macchina">
        <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
          {machines.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </select>
        {machine && (
          <div className="muted">
            Area di lavoro {machine.bed.x} × {machine.bed.y} mm, corsa Z {machine.bed.z} mm ·
            mandrino max {machine.spindle?.max_rpm ?? "?"} giri/min
            {typeof machine.work_origin === "string" ? ` · origine: ${machine.work_origin}` : ""}
          </div>
        )}
      </Step>

      <Step
        n={2}
        title="Carica il disegno"
        help="Un disegno 2D in millimetri: DXF (da Fusion 360, LibreCAD, FreeCAD…) oppure SVG (da Inkscape, Illustrator…)."
      >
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
        <Why>
          Ogni forma chiusa diventa un pezzo da ritagliare; le forme dentro un'altra forma sono
          trattate come fori. Le linee aperte vengono seguite così come sono. Se il rettangolo è
          fatto di 4 linee separate va bene lo stesso: vengono unite automaticamente.
          <br />
          <strong>Colori:</strong> se nel disegno usi linee <span style={{ color: "#ff5555" }}>rosse</span>{" "}
          per ciò che va ritagliato e <span style={{ color: "#6f8cff" }}>blu</span> per ciò che va
          inciso, ogni operazione lavora solo sulle sue linee (come in LightBurn). Le linee di altri
          colori vengono usate da tutte le operazioni.
        </Why>
      </Step>

      <Step n={3} title="Materiale">
        <div className="guided-row">
          <label>
            Materiale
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
            Spessore reale (mm)
            <input
              type="number"
              min={0.5}
              step={0.1}
              value={thickness}
              onChange={(e) => setThickness(Number(e.target.value) || 0)}
            />
          </label>
        </div>
        {unsafe && <div className="error">⚠ {material?.notes || "Materiale non sicuro."}</div>}
        <div className="muted">
          Non conosci il materiale? <a href="/materiali" target="_blank" rel="noreferrer">Guida materiali ↗</a>
        </div>
        <Why>
          Lo spessore decide la profondità del taglio passante: misuralo con un calibro, le lastre
          "da 3 mm" spesso sono 2,8 o 3,2 mm.
        </Why>
      </Step>

      <Step
        n={4}
        title="Cosa vuoi fare?"
        help="Puoi sceglierne più di una: vengono eseguite in quest'ordine, con una pausa per cambiare utensile. Il ritaglio è sempre l'ultimo, così il pezzo resta fermo finché non è finito."
      >
        {OPS.map((op) => {
          const st = ops[op];
          const choices = toolsFor(op, tools);
          const tool = tools.find((t) => t.id === st.toolId);
          const rec = recommend(op, tool, material, thickness);
          return (
            <div key={op} className={st.enabled ? "guided-op guided-op-on" : "guided-op"}>
              <label className="guided-op-head">
                <input
                  type="checkbox"
                  checked={st.enabled}
                  onChange={(e) => patchOp(op, { enabled: e.target.checked }, false)}
                />
                <strong>{OP_INFO[op].title}</strong>
              </label>
              <div className="muted">{OP_INFO[op].what}</div>
              {st.enabled && (
                <>
                  <label>
                    Utensile
                    <select value={st.toolId} onChange={(e) => chooseTool(op, e.target.value)}>
                      {choices.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.name} (⌀ {t.diameter} mm)
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="guided-rec">
                    {st.custom ? (
                      <>
                        Valori personalizzati.{" "}
                        <button className="mini" onClick={() => resetOp(op)}>
                          Torna ai consigliati
                        </button>
                      </>
                    ) : (
                      rec.why
                    )}
                  </div>
                  <details className="guided-why">
                    <summary>Avanzate</summary>
                    <div className="guided-row">
                      <label>
                        Profondità totale (mm)
                        <input
                          type="number"
                          step={0.1}
                          min={0.1}
                          value={st.depth}
                          onChange={(e) => patchOp(op, { depth: Number(e.target.value) || 0 })}
                        />
                      </label>
                      <label>
                        {op === "drill" ? "Beccata (mm)" : "Per passata (mm, 0 = una sola)"}
                        <input
                          type="number"
                          step={0.1}
                          min={0}
                          value={st.stepdown}
                          onChange={(e) => patchOp(op, { stepdown: Number(e.target.value) || 0 })}
                        />
                      </label>
                      <label>
                        {op === "drill" ? "Velocità discesa (mm/min)" : "Avanzamento (mm/min)"}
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
          <strong>Svuota un'area (tasca)</strong>{" "}
          <span className="badge badge-muted">presto disponibile</span>
          <div className="muted">
            Per ora non è supportata: per ribassare un'area usa un altro CAM.
          </div>
        </div>
      </Step>

      <Step n={5} title="Dove si trova lo zero?">
        <label className="guided-radio">
          <input
            type="radio"
            checked={origin === "bottom_left"}
            onChange={() => setOrigin("bottom_left")}
          />
          <span>
            <strong>Angolo in basso a sinistra del materiale</strong> (consigliato): il disegno
            viene spostato in modo che il lavoro parta poco dentro quell'angolo.
          </span>
        </label>
        <label className="guided-radio">
          <input type="radio" checked={origin === "design"} onChange={() => setOrigin("design")} />
          <span>
            <strong>Coordinate del disegno</strong>: usa lo zero così come è nel file CAD (per chi
            ha già posizionato il disegno).
          </span>
        </label>
      </Step>

      <div className="panel">
        <button
          onClick={generate}
          disabled={busy || !file || !machineId || enabledOps.length === 0}
        >
          {busy ? "Calcolo del percorso…" : "Genera il percorso utensile"}
        </button>
        {!file && <span className="muted"> Carica prima un disegno (passo 2).</span>}
        {file && enabledOps.length === 0 && (
          <span className="muted"> Scegli almeno un'operazione (passo 4).</span>
        )}
        {error && <div className="error">{error}</div>}
      </div>

      {job && preview && (
        <>
          <div className="panel">
            <h3>Risultato</h3>
            <div className="muted">
              {preview.design_size &&
                `Disegno ${preview.design_size.width} × ${preview.design_size.height} mm · `}
              {preview.bounds &&
                `percorso utensile ${preview.bounds.width} × ${preview.bounds.height} mm (da X${preview.bounds.min_x} Y${preview.bounds.min_y} a X${preview.bounds.max_x} Y${preview.bounds.max_y}) · `}
              circa {Math.max(1, Math.round(preview.est_time_min ?? 0))} min
            </div>
            <WarningList warnings={preview.warnings} />
          </div>
          <div className="grid2">
            <div className="panel">
              <h3>Anteprima 3D</h3>
              <ToolpathViewer preview={preview} mode="cnc" />
              <div className="legend">
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-rapid" /> spostamento a vuoto
                </span>
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-cut" /> taglio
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
