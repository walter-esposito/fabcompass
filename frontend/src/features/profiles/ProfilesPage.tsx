import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { MachineProfile, Material, Tool } from "../../types";
import ConnectionsPanel from "../connections/ConnectionsPanel";
import AddMachine from "./AddMachine";
import "./profiles.css";

export default function ProfilesPage() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [error, setError] = useState("");

  async function removeMachine(m: MachineProfile) {
    if (!window.confirm(t("Togliere «{{name}}» dalle tue macchine?", { name: m.name }))) return;
    try {
      await api.deleteMachine(m.id);
      setMachines((cur) => cur.filter((x) => x.id !== m.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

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
            : t("Il motore di calcolo non risponde: riavvia OrcaForge e riprova."),
        ),
      );
  }, [t]);

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <p className="overline">{t("Sistema")}</p>
          <h1>{t("Profili macchina/utensili/materiali")}</h1>
          <p className="sub">
            {t("Le macchine che OrcaForge conosce, con utensili e materiali. Qui sotto puoi aggiungere la tua stampante, il tuo laser o la tua CNC.")}
          </p>
        </div>
      </div>
      {error && <div className="panel"><div className="status-err">{error}</div></div>}
      <AddMachine
        onAdded={(m) => setMachines((cur) => [...cur.filter((x) => x.id !== m.id), m])}
      />
      <div className="grid3">
        <div className="panel">
          <h3>{t("Macchine")}</h3>
          <table>
            <thead>
              <tr>
                <th>{t("Processo")}</th>
                <th>{t("Macchina")}</th>
              </tr>
            </thead>
            <tbody>
              {machines.map((m) => (
                <tr key={m.id}>
                  <td>
                    <span className={`badge badge-${m.process}`}>{m.process}</span>
                  </td>
                  <td>
                    {m.name}
                    <div className="muted small">
                      {m.model} · {m.gcode_dialect}
                      {m.process === "cnc"
                        ? ` · max ${m.spindle?.max_rpm ?? "?"} rpm`
                        : ""}
                      {m.process === "laser"
                        ? ` · laser max ${m.laser?.max_power_w ?? "?"} W`
                        : ""}
                    </div>
                    {m.user_added === true && (
                      <div className="profile-user">
                        <span className="badge badge-muted">{t("Aggiunta da te")}</span>
                        <button type="button" className="btn btn-ghost small" onClick={() => void removeMachine(m)}>
                          {t("Togli")}
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="panel">
          <h3>{t("Utensili")}</h3>
          <table>
            <thead>
              <tr>
                <th>{t("Nome")}</th>
                <th>{t("Diametro")}</th>
              </tr>
            </thead>
            <tbody>
              {tools.map((tool) => (
                <tr key={tool.id}>
                  <td>{tool.name}</td>
                  <td className="muted">{tool.diameter} mm</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="panel">
          <h3>{t("Materiali")}</h3>
          <table>
            <thead>
              <tr>
                <th>{t("Materiale")}</th>
                <th>{t("Spessore")}</th>
                <th>{t("Stato")}</th>
              </tr>
            </thead>
            <tbody>
              {materials.map((m) => (
                <tr key={m.id}>
                  <td>{m.name}</td>
                  <td className="muted">{m.thickness} mm</td>
                  <td>
                    {m.safe ? (
                      <span className="badge badge-ok">{t("Sicuro")}</span>
                    ) : (
                      <span className="badge badge-no">{t("Non sicuro")}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <h2 className="conn-title">{t("Connessioni")}</h2>
      <ConnectionsPanel />
    </section>
  );
}