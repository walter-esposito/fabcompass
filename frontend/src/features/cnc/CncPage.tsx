import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { Job, MachineProfile, Tool } from "../../types";
import ToolpathViewer from "./ToolpathViewer";

const OPS = ["profile", "pocket", "drill", "engrave_2d"];

export default function CncPage() {
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [machineId, setMachineId] = useState("");
  const [ops, setOps] = useState(OPS.join(","));
  const [file, setFile] = useState<File | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [gcode, setGcode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .machines()
      .then((m) => {
        // GET /api/machines restituisce TUTTE le macchine (cnc + laser):
        // filtro client-side solo per il processo cnc.
        const cnc = m.filter((x) => x.process === "cnc");
        setMachines(cnc);
        setMachineId((cur) => cur || cnc[0]?.id || "");
      })
      .catch(() => setError("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`."));
    api.tools().then(setTools).catch(() => undefined);
  }, []);

  async function generate() {
    if (!file || !machineId) return;
    setBusy(true);
    setError("");
    setJob(null);
    setGcode("");
    try {
      const j = await api.createCncJob(file, machineId, ops);
      setJob(j);
      setGcode(await api.gcode(j.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const machine = machines.find((m) => m.id === machineId);

  return (
    <section className="page">
      <h1>CNC</h1>
      <p className="muted">
        Importa un design 2D (DXF/SVG), scegli macchina e operazioni, genera toolpath + G-code.
      </p>

      <div className="panel">
        <label>
          Macchina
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
            Dialetto G-code: {machine.gcode_dialect} · post-processor:{" "}
            {machine.postprocessor} · mandrino max {machine.spindle?.max_rpm ?? "?"} rpm
            {machine.air_assist ? " · air assist on" : ""}
          </div>
        )}
        <label>
          Operazioni (virgola-separate: {OPS.join(", ")})
          <input value={ops} onChange={(e) => setOps(e.target.value)} />
        </label>
        <label>
          File design (.dxf / .svg)
          <input
            type="file"
            accept=".dxf,.svg"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <button onClick={generate} disabled={busy || !file || !machineId}>
          {busy ? "Generazione…" : "Genera toolpath"}
        </button>
        {error && <div className="error">{error}</div>}
      </div>

      <div className="panel">
        <h3>Utensili disponibili</h3>
        <ul>
          {tools.map((t) => (
            <li key={t.id}>
              {t.name} <span className="muted">{t.diameter} mm · max {t.max_rpm} rpm</span>
            </li>
          ))}
        </ul>
      </div>

      {job && (
        <div className="grid2">
          <div className="panel">
            <h3>
              Preview 3D{" "}
              <span className="muted">
                {job.preview?.est_time_min ?? 0} min stimati · stato {job.status}
              </span>
            </h3>
            <ToolpathViewer preview={job.preview ?? undefined} mode="cnc" />
            <div className="legend">
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-rapid" /> a vuoto (G0)
              </span>
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-cut" /> taglio
              </span>
            </div>
          </div>
          <div className="panel">
            <h3>
              G-code
              <button
                className="mini"
                onClick={async () => setGcode(await api.gcode(job.id))}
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