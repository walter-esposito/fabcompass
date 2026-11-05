import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { MachineProfile, Material, Tool } from "../../types";
import ConnectionsPanel from "../connections/ConnectionsPanel";

export default function ProfilesPage() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api.machines(), api.tools(), api.materials()])
      .then(([m, tl, mat]) => {
        setMachines(m);
        setTools(tl);
        setMaterials(mat);
      })
      .catch((e) =>
        setError(
          e instanceof Error
            ? e.message
            : t("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`."),
        ),
      );
  }, [t]);

  return (
    <section className="page">
      <h1>{t("Profili")}</h1>
      {error && <div className="error">{error}</div>}
      <div className="grid3">
        <div className="panel">
          <h3>{t("Macchine")}</h3>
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
          <h3>{t("Utensili")}</h3>
          <ul>
            {tools.map((tool) => (
              <li key={tool.id}>
                {tool.name} <span className="muted">{tool.diameter} mm</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="panel">
          <h3>{t("Materiali")}</h3>
          <ul>
            {materials.map((m) => (
              <li key={m.id}>
                {m.name}{" "}
                {m.safe ? (
                  <span className="muted">{m.thickness} mm</span>
                ) : (
                  <span className="error">{t("non sicuro")}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      </div>
      <h2 className="conn-title">{t("Connessioni")}</h2>
      <ConnectionsPanel />
    </section>
  );
}