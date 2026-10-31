import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type { Preview, SupportType, SupportsMode } from "../../types";
import SupportsToggle from "../../components/SupportsToggle";
import ToolpathViewer from "../cnc/ToolpathViewer";
import type { FdmJob, FdmMachine } from "./types";
import { useFdmPolling } from "./useFdmPolling";

export default function FdmPage() {
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [supports, setSupports] = useState<SupportsMode>("auto");
  const [supportType, setSupportType] = useState<SupportType>("normal");
  const [job, setJob] = useState<FdmJob | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [gcode, setGcode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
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

  async function generate() {
    if (!file || !machineId) return;
    setBusy(true);
    setError("");
    setJob(null);
    setPreview(null);
    setGcode("");
    resetElapsed();
    try {
      // 202 + status "draft": lo slicing e' asincrono (worker in background).
      // Supporti: ON/OFF/AUTO + tipo (se ON) -> query param dell'engine.
      const j = await api.createFdmJob(file, machineId, supports, supportType);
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
        Carica un modello 3D (.3mf / .stl / .obj / .ply): l'engine lo slicizza
        con OrcaSlicer CLI in headless e genera G-code + preview 3D layer per layer.
      </p>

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
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <button onClick={generate} disabled={busy || !file || !machineId}>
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
          <div className="panel">
            <h3>
              G-code
              <button
                className="mini"
                onClick={async () => setGcode(await api.fdmGcode(job.id))}
              >
                refresh
              </button>
            </h3>
            <pre className="gcode">{gcode}</pre>
          </div>
        </div>
      )}
    </section>
  );
}