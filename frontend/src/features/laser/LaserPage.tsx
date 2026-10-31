import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { Job, MachineProfile } from "../../types";
// ToolpathViewer vive ancora in features/cnc: in fase 1 si sposterà in ui/ condivisa.
import ToolpathViewer from "../cnc/ToolpathViewer";

const OPS = ["engrave_2d", "profile"];

export default function LaserPage() {
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [machineId, setMachineId] = useState("");
  const [ops, setOps] = useState(OPS.join(","));
  const [power, setPower] = useState(0); // 0 = default macchina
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
        // filtro client-side solo per il processo laser.
        const laser = m.filter((x) => x.process === "laser");
        setMachines(laser);
        setMachineId((cur) => cur || laser[0]?.id || "");
      })
      .catch(() =>
        setError("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`."),
      );
  }, []);

  async function generate() {
    if (!file || !machineId) return;
    setBusy(true);
    setError("");
    setJob(null);
    setGcode("");
    try {
      const j = await api.createLaserJob(file, machineId, ops, power);
      setJob(j);
      setGcode(await api.laserGcode(j.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const machine = machines.find((m) => m.id === machineId);

  return (
    <section className="page">
      <h1>Laser</h1>
      <p className="muted">
        Importa un design 2D (DXF/SVG), scegli macchina laser e operazioni, genera
        toolpath + G-code (dialetto Grbl laser, LightBurn-compatible: S = potenza %).
      </p>

      <div className="panel">
        <label>
          Macchina laser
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
            {machine.postprocessor} · laser max {machine.laser?.max_power_w ?? "?"} W
            {machine.laser?.wavelength_nm
              ? ` · ${machine.laser.wavelength_nm} nm`
              : ""}
          </div>
        )}
        <label>
          Operazioni (virgola-separate: {OPS.join(", ")})
          <input value={ops} onChange={(e) => setOps(e.target.value)} />
        </label>
        <label>
          Potenza laser (0-100 %) — 0 = default macchina
          <input
            type="number"
            min={0}
            max={100}
            value={power}
            onChange={(e) =>
              setPower(Math.max(0, Math.min(100, Number(e.target.value) || 0)))
            }
          />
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
          {busy ? "Generazione…" : "Genera toolpath laser"}
        </button>
        {error && <div className="error">{error}</div>}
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
            <ToolpathViewer preview={job.preview ?? undefined} mode="laser" />
            <div className="legend">
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-laser-on" /> laser acceso
              </span>
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-rapid" /> a vuoto
              </span>
            </div>
          </div>
          <div className="panel">
            <h3>
              G-code
              <button
                className="mini"
                onClick={async () => setGcode(await api.laserGcode(job.id))}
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