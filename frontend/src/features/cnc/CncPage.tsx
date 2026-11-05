import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";
import { Trans, useTranslation } from "react-i18next";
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
  const { t } = useTranslation();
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
      .catch(() => setError(t("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`.")));
    api.tools().then((tl) => setTools(tl.filter((x) => x.type !== "laser"))).catch(() => undefined);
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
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
        const tool = choices.find((tl) => tl.id === cur[op].toolId) ?? choices[0];
        const rec = recommend(op, tool, material, thickness, t);
        next[op] = { ...cur[op], ...rec };
      }
      return next;
    });
  }, [tools, material, thickness, t]);

  function patchOp(op: CncOp, patch: Partial<OpState>, custom = true) {
    setOps((cur) => ({ ...cur, [op]: { ...cur[op], ...patch, custom: cur[op].custom || custom } }));
  }

  function resetOp(op: CncOp) {
    const tool = tools.find((tl) => tl.id === ops[op].toolId);
    setOps((cur) => ({
      ...cur,
      [op]: { ...cur[op], ...recommend(op, tool, material, thickness, t), custom: false },
    }));
  }

  function chooseTool(op: CncOp, toolId: string) {
    const tool = tools.find((tl) => tl.id === toolId);
    // cambiare utensile ricalcola i consigliati (velocita'/passate dipendono dalla fresa)
    setOps((cur) => ({
      ...cur,
      [op]: { ...cur[op], ...recommend(op, tool, material, thickness, t), toolId, custom: false },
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
      .map((op) => tools.find((tl) => tl.id === ops[op].toolId)?.name)
      .filter(Boolean);
    return [
      t("Il materiale è fissato bene al piano (morsetti, viti o biadesivo) e i morsetti sono lontani dal percorso della fresa."),
      t("Ho montato l'utensile giusto ({{tools}}) ben serrato nella pinza.", { tools: toolNames.join(", ") || t("fresa") }) +
        (enabledOps.length > 1
          ? t(" Tra un'operazione e l'altra la macchina si ferma per il cambio utensile.")
          : ""),
      origin === "bottom_left"
        ? t("Ho azzerato X e Y sull'angolo in basso a sinistra del materiale.")
        : t("Ho azzerato X e Y nel punto che corrisponde allo zero del disegno."),
      t("Ho azzerato Z sulla superficie del materiale (sonda, oppure foglio di carta tra fresa e materiale)."),
      t("Ho occhiali di protezione, aspirazione/aria accesa, capelli e maniche raccolti, mani lontane dalla fresa."),
      t("So dov'è il pulsante di arresto e resto vicino alla macchina durante il lavoro."),
    ];
  }, [enabledOps, ops, tools, origin, t]);

  const preview = job?.preview ?? null;

  return (
    <section className="page">
      <h1>CNC</h1>
      <p className="muted">
        {t("Ricava un pezzo da una lastra (legno, MDF, plexiglass…) partendo da un disegno 2D. Segui i passi: i valori consigliati sono già compilati e spiegati.")}
      </p>
      <details className="panel guided-intro">
        <summary>{t("Vengo dalla stampa 3D: cosa cambia con la CNC?")}</summary>
        <ul>
          <li>
            <Trans i18nKey="cnc.intro1" defaults="<b>Si toglie materiale invece di aggiungerlo:</b> la fresa (una punta che gira veloce) scava una lastra fissata al piano." components={{ b: <strong /> }} />
          </li>
          <li>
            <Trans i18nKey="cnc.intro2" defaults="<b>Lo zero lo decidi tu:</b> prima di partire porti la fresa sull'angolo del materiale (X/Y) e sulla sua superficie (Z) e lo &quot;azzeri&quot;. Sulla stampante 3D lo fa l'homing da solo." components={{ b: <strong /> }} />
          </li>
          <li>
            <Trans i18nKey="cnc.intro3" defaults="<b>Profondità e passate:</b> la fresa non scende tutta in una volta, ma a strati (come i layer, al contrario)." components={{ b: <strong /> }} />
          </li>
          <li>
            <Trans i18nKey="cnc.intro4" defaults="<b>Il pezzo va bloccato:</b> se si muove si rovina il lavoro o si rompe la fresa. Non c'è un piatto che &quot;tiene&quot; come il primo layer." components={{ b: <strong /> }} />
          </li>
          <li>
            <Trans i18nKey="cnc.intro5" defaults="<b>Il file giusto è un disegno 2D</b> (DXF o SVG in millimetri), non un modello 3D (STL)." components={{ b: <strong /> }} />
          </li>
        </ul>
      </details>

      <Step n={1} title={t("Scegli la macchina")}>
        <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
          {machines.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </select>
        {machine && (
          <div className="muted">
            {t("Area di lavoro {{x}} × {{y}} mm, corsa Z {{z}} mm · mandrino max {{rpm}} giri/min", {
              x: machine.bed.x,
              y: machine.bed.y,
              z: machine.bed.z,
              rpm: machine.spindle?.max_rpm ?? "?",
            })}
            {typeof machine.work_origin === "string" ? t(" · origine: {{o}}", { o: machine.work_origin }) : ""}
          </div>
        )}
      </Step>

      <Step
        n={2}
        title={t("Carica il disegno")}
        help={t("Un disegno 2D in millimetri: DXF (da Fusion 360, LibreCAD, FreeCAD…) oppure SVG (da Inkscape, Illustrator…).")}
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
        {file && !sourceMeta && <div className="muted">{t("File scelto: {{name}}", { name: file.name })}</div>}
        <Why>
          <Trans
            i18nKey="cnc.whyDesign"
            defaults="Ogni forma chiusa diventa un pezzo da ritagliare; le forme dentro un'altra forma sono trattate come fori. Le linee aperte vengono seguite così come sono. Se il rettangolo è fatto di 4 linee separate va bene lo stesso: vengono unite automaticamente.<br/><b>Colori:</b> se nel disegno usi linee <red>rosse</red> per ciò che va ritagliato e <blu>blu</blu> per ciò che va inciso, ogni operazione lavora solo sulle sue linee (come in LightBurn). Le linee di altri colori vengono usate da tutte le operazioni."
            components={{ b: <strong />, br: <br />, red: <span style={{ color: "#ff5555" }} />, blu: <span style={{ color: "#6f8cff" }} /> }}
          />
        </Why>
      </Step>

      <Step n={3} title={t("Materiale")}>
        <div className="guided-row">
          <label>
            {t("Materiale")}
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
            {t("Spessore reale (mm)")}
            <input
              type="number"
              min={0.5}
              step={0.1}
              value={thickness}
              onChange={(e) => setThickness(Number(e.target.value) || 0)}
            />
          </label>
        </div>
        {unsafe && <div className="error">⚠ {material?.notes || t("Materiale non sicuro.")}</div>}
        <div className="muted">
          {t("Non conosci il materiale?")}{" "}
          <a href="/materiali" target="_blank" rel="noreferrer">{t("Guida materiali ↗")}</a>
        </div>
        <Why>
          {t("Lo spessore decide la profondità del taglio passante: misuralo con un calibro, le lastre \"da 3 mm\" spesso sono 2,8 o 3,2 mm.")}
        </Why>
      </Step>

      <Step
        n={4}
        title={t("Cosa vuoi fare?")}
        help={t("Puoi sceglierne più di una: vengono eseguite in quest'ordine, con una pausa per cambiare utensile. Il ritaglio è sempre l'ultimo, così il pezzo resta fermo finché non è finito.")}
      >
        {OPS.map((op) => {
          const st = ops[op];
          const choices = toolsFor(op, tools);
          const tool = tools.find((tl) => tl.id === st.toolId);
          const rec = recommend(op, tool, material, thickness, t);
          return (
            <div key={op} className={st.enabled ? "guided-op guided-op-on" : "guided-op"}>
              <label className="guided-op-head">
                <input
                  type="checkbox"
                  checked={st.enabled}
                  onChange={(e) => patchOp(op, { enabled: e.target.checked }, false)}
                />
                <strong>{t(OP_INFO[op].title)}</strong>
              </label>
              <div className="muted">{t(OP_INFO[op].what)}</div>
              {st.enabled && (
                <>
                  <label>
                    {t("Utensile")}
                    <select value={st.toolId} onChange={(e) => chooseTool(op, e.target.value)}>
                      {choices.map((tl) => (
                        <option key={tl.id} value={tl.id}>
                          {tl.name} (⌀ {tl.diameter} mm)
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="guided-rec">
                    {st.custom ? (
                      <>
                        {t("Valori personalizzati.")}{" "}
                        <button className="mini" onClick={() => resetOp(op)}>
                          {t("Torna ai consigliati")}
                        </button>
                      </>
                    ) : (
                      rec.why
                    )}
                  </div>
                  <details className="guided-why">
                    <summary>{t("Avanzate")}</summary>
                    <div className="guided-row">
                      <label>
                        {t("Profondità totale (mm)")}
                        <input
                          type="number"
                          step={0.1}
                          min={0.1}
                          value={st.depth}
                          onChange={(e) => patchOp(op, { depth: Number(e.target.value) || 0 })}
                        />
                      </label>
                      <label>
                        {op === "drill" ? t("Beccata (mm)") : t("Per passata (mm, 0 = una sola)")}
                        <input
                          type="number"
                          step={0.1}
                          min={0}
                          value={st.stepdown}
                          onChange={(e) => patchOp(op, { stepdown: Number(e.target.value) || 0 })}
                        />
                      </label>
                      <label>
                        {op === "drill" ? t("Velocità discesa (mm/min)") : t("Avanzamento (mm/min)")}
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
          <strong>{t("Svuota un'area (tasca)")}</strong>{" "}
          <span className="badge badge-muted">{t("presto disponibile")}</span>
          <div className="muted">
            {t("Per ora non è supportata: per ribassare un'area usa un altro CAM.")}
          </div>
        </div>
      </Step>

      <Step n={5} title={t("Dove si trova lo zero?")}>
        <label className="guided-radio">
          <input
            type="radio"
            checked={origin === "bottom_left"}
            onChange={() => setOrigin("bottom_left")}
          />
          <span>
            <Trans i18nKey="cnc.origin1" defaults="<b>Angolo in basso a sinistra del materiale</b> (consigliato): il disegno viene spostato in modo che il lavoro parta poco dentro quell'angolo." components={{ b: <strong /> }} />
          </span>
        </label>
        <label className="guided-radio">
          <input type="radio" checked={origin === "design"} onChange={() => setOrigin("design")} />
          <span>
            <Trans i18nKey="cnc.origin2" defaults="<b>Coordinate del disegno</b>: usa lo zero così come è nel file CAD (per chi ha già posizionato il disegno)." components={{ b: <strong /> }} />
          </span>
        </label>
      </Step>

      <div className="panel">
        <button
          onClick={generate}
          disabled={busy || !file || !machineId || enabledOps.length === 0}
        >
          {busy ? t("Calcolo del percorso…") : t("Genera il percorso utensile")}
        </button>
        {!file && <span className="muted"> {t("Carica prima un disegno (passo 2).")}</span>}
        {file && enabledOps.length === 0 && (
          <span className="muted"> {t("Scegli almeno un'operazione (passo 4).")}</span>
        )}
        {error && <div className="error">{error}</div>}
      </div>

      {job && preview && (
        <>
          <div className="panel">
            <h3>{t("Risultato")}</h3>
            <div className="muted">
              {preview.design_size &&
                t("Disegno {{w}} × {{h}} mm · ", { w: preview.design_size.width, h: preview.design_size.height })}
              {preview.bounds &&
                t("percorso utensile {{w}} × {{h}} mm (da X{{minx}} Y{{miny}} a X{{maxx}} Y{{maxy}}) · ", {
                  w: preview.bounds.width,
                  h: preview.bounds.height,
                  minx: preview.bounds.min_x,
                  miny: preview.bounds.min_y,
                  maxx: preview.bounds.max_x,
                  maxy: preview.bounds.max_y,
                })}
              {t("circa {{min}} min", { min: Math.max(1, Math.round(preview.est_time_min ?? 0)) })}
            </div>
            <WarningList warnings={preview.warnings} />
          </div>
          <div className="grid2">
            <div className="panel">
              <h3>{t("Anteprima 3D")}</h3>
              <ToolpathViewer preview={preview} mode="cnc" />
              <div className="legend">
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-rapid" /> {t("spostamento a vuoto")}
                </span>
                <span className="legend-item">
                  <span className="legend-swatch legend-swatch-cut" /> {t("taglio")}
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
              {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
            </button>
            {showGcode && <pre className="gcode">{gcode}</pre>}
          </div>
        </>
      )}
    </section>
  );
}
