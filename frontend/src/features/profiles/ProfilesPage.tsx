import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { MachineProfile, Material, Tool } from "../../types";
import ConnectionsPanel from "../connections/ConnectionsPanel";

export default function ProfilesPage() {
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api.machines(), api.tools(), api.materials()])
      .then(([m, t, mat]) => {
        setMachines(m);
        setTools(t);
        setMaterials(mat);
      })
      .catch((e) =>
        setError(
          e instanceof Error
            ? e.message
            : "Engine non raggiungibile: avvia `python -m uvicorn app.main:app`.",
        ),
      );
  }, []);

  return (
    <section className="page">
      <h1>Profili</h1>
      {error && <div className="error">{error}</div>}
      <div className="grid3">
        <div className="panel">
          <h3>Macchine</h3>
          <ul>
            {machines.map((m) => (
              <li key={m.id}>
                <span className={`badge badge-${m.process}`}>{m.process}</span>{" "}
                {m.name}{" "}
                <span className="muted">
                  {m.model} · {m.gcode_dialect}
                  {m.process === "cnc" ? ` · max ${m.spindle?.max_rpm ?? "?"} rpm` : ""}
                  {m.process === "laser"
                    ? ` · laser max ${m.laser?.max_power_w ?? "?"} W`
                    : ""}
                </span>
              </li>
            ))}
          </ul>
        </div>
        <div className="panel">
          <h3>Utensili</h3>
          <ul>
            {tools.map((t) => (
              <li key={t.id}>
                {t.name} <span className="muted">{t.diameter} mm</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="panel">
          <h3>Materiali</h3>
          <ul>
            {materials.map((m) => (
              <li key={m.id}>
                {m.name}{" "}
                {m.safe ? (
                  <span className="muted">{m.thickness} mm</span>
                ) : (
                  <span className="error">non sicuro</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      </div>
      <h2 className="conn-title">Connessioni</h2>
      <ConnectionsPanel />
    </section>
  );
}