import { useEffect, useRef, useState } from "react";
import { api, type FdmChecks } from "../../api/client";
import type { Preview, SiteFileMeta, SupportType, SupportsMode } from "../../types";
import SupportsToggle from "../../components/SupportsToggle";
import ToolpathViewer from "../cnc/ToolpathViewer";
import { RunPanel, SourceBanner, baseName, useIncomingFile } from "../../components/Guided";
import type { FdmJob, FdmMachine } from "./types";
import { useFdmPolling } from "./useFdmPolling";

// Checklist prima di stampare (guidata, 2026-11-01).
const FDM_CHECKLIST = [
  "Il piatto è pulito (niente polvere o ditate: si pulisce con alcol isopropilico) e libero da stampe precedenti.",
  "È caricato il filamento giusto (materiale e colore) e ce n'è abbastanza per tutta la stampa.",
  "Nulla ostacola i movimenti della testina e del piatto.",
  "Resto a guardare il primo strato: deve essere ben schiacciato e attaccato al piatto.",
];

export default function FdmPage() {
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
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
        setError("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`.");
      });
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
          setError("Timeout nello slicing (lavorazione non completata)."),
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
    job && (job.status === "error" || job.error) ? job.error || "Slicing fallito." : "";
  const layers = (preview as (Preview & { layers?: number[] }) | null)?.layers;

  return (
    <section className="page">
      <h1>FDM</h1>
      <p className="muted">
        Stampa un oggetto 3D: carica il modello, scegli la stampante e se servono i supporti.
        OrcaForge lo "affetta" in strati (slicing) con OrcaSlicer e prepara il file per la
        stampante.
      </p>
      <details className="panel guided-intro">
        <summary>Vengo dalla CNC o dal laser: cosa cambia con la stampa 3D?</summary>
        <ul>
          <li>
            <strong>Si aggiunge materiale invece di toglierlo:</strong> la stampante scioglie un
            filo di plastica (filamento) e costruisce l'oggetto uno strato sopra l'altro.
          </li>
          <li>
            <strong>Lo zero lo trova da sola:</strong> niente azzeramento manuale, la stampante
            fa l'homing e (spesso) livella il piatto in automatico.
          </li>
          <li>
            <strong>Il file giusto è un modello 3D</strong> (.3mf o .stl), non un disegno 2D.
          </li>
          <li>
            <strong>Supporti:</strong> le parti "a sbalzo" nel vuoto hanno bisogno di
            un'impalcatura che poi si stacca. In dubbio lascia "auto".
          </li>
          <li>
            <strong>Il primo strato è tutto:</strong> se non si attacca bene al piatto la stampa
            fallisce. Osservalo nei primi minuti.
          </li>
        </ul>
      </details>

      <div className="panel">
        <label>
          Stampante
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
            Bed {machine.bed.x}×{machine.bed.y}×{machine.bed.z} mm · nozzle{" "}
            {machine.nozzle?.diameter ?? "?"} mm · slicer:{" "}
            {machine.slicer?.executable ?? "OrcaSlicer"}
            {machine.slicer?.env ? ` (variabile ${machine.slicer.env})` : ""}
          </div>
        )}
        {presets && (
          <div className="guided-presets">
            <label>
              Qualità di stampa
              <select value={processPreset} onChange={(e) => setProcessPreset(e.target.value)}>
                {presets.process.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </label>
            <div className="muted">
              Il numero è l'altezza dello strato: 0.20 "Standard" va bene quasi sempre; valori
              più piccoli = più dettagli ma più lento, più grandi ("Draft") = più veloce e
              grezzo. "Strength" fa pezzi più robusti.
            </div>
            <label>
              Filamento
              <select value={filamentPreset} onChange={(e) => setFilamentPreset(e.target.value)}>
                {presets.filament.map((f) => (
                  <option key={f} value={f}>
                    {f}
                  </option>
                ))}
              </select>
            </label>
            <div className="muted">
              Scegli il materiale che caricherai (PLA, PETG, TPU…): imposta temperature e
              velocità giuste. Se non conosci la marca, usa "Generic" del materiale. Non sai
              quale materiale? Vedi la sezione Materiali.
            </div>
          </div>
        )}
        <SupportsToggle
          value={supports}
          onChange={setSupports}
          showTree
          supportType={supportType}
          onSupportTypeChange={setSupportType}
        />
        <label>
          Modello 3D (.3mf / .stl / .obj / .ply)
          <input
            type="file"
            accept=".3mf,.stl,.obj,.ply"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setSourceMeta(null);
            }}
          />
        </label>
        {file && sourceMeta && <SourceBanner meta={sourceMeta} fileName={file.name} />}
        <button onClick={() => void generate()} disabled={busy || !file || !machineId}>
          {busy ? `Sto sliceando… (${elapsed}s)` : "Genera G-code (OrcaSlicer)"}
        </button>
        {error && <div className="error">{error}</div>}
      </div>

      {jobError && (
        <div className="panel">
          <h3>Errore OrcaSlicer</h3>
          <div className="error">{jobError}</div>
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
        <div className="grid2">
          <div className="panel">
            <h3>
              Preview 3D{" "}
              <span className="muted">
                {preview.est_time_min ?? 0} min stimati
                {layers ? ` · ${layers.length} layer` : ""} · stato {job.status}
              </span>
            </h3>
            <ToolpathViewer preview={preview} />
            <div className="legend">
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-rapid" /> travel
              </span>
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-cut" /> estrusione
              </span>
            </div>
          </div>
          <RunPanel
            process="fdm"
            machineId={job.machine_id}
            jobId={job.id}
            gcode={gcode}
            filename={`${baseName(job.name)}.gcode`}
            checklist={FDM_CHECKLIST}
            handoffApp={
              machine?.connection?.type === "handoff"
                ? String(machine.connection.app ?? "lo slicer del produttore")
                : undefined
            }
          />
        </div>
      )}
      {job && !jobError && preview && (
        <div className="panel">
          <button className="mini" onClick={() => setShowGcode((v) => !v)}>
            {showGcode ? "Nascondi G-code" : "Mostra G-code (per esperti)"}
          </button>
          {showGcode && <pre className="gcode">{gcode}</pre>}
        </div>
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
  const where =
    info.from_mm !== null && info.to_mm !== null
      ? info.from_mm === info.to_mm
        ? `a ${info.from_mm} mm d'altezza`
        : `tra ${info.from_mm} e ${info.to_mm} mm d'altezza`
      : "";
  return (
    <div className="panel overhang-warning">
      <h3>⚠ Ci sono parti sospese senza supporti</h3>
      <p>
        Circa <strong>{Math.round(info.area_mm2)} mm²</strong> del pezzo ({info.percent}% della
        superficie) sono rivolti verso il basso e poggiano sul vuoto {where} (pezzo alto{" "}
        {info.height_mm} mm). I supporti sono spenti: la stampante le stamperebbe in aria e
        verrebbero fuori fili, un pezzo a metà o un groviglio.
      </p>
      <p className="muted">
        I supporti ad albero (tree) sono un'impalcatura sottile che sorregge quelle parti e
        poi si stacca a mano: un po' di materiale e tempo in più. Se invece sono solo ponti
        corti tra due pareti, spesso si stampano bene anche senza.
      </p>
      <button onClick={onFix} disabled={busy}>
        {busy ? "Sto rifacendo lo slicing…" : "Rifai con i supporti (ad albero)"}
      </button>
    </div>
  );
}
