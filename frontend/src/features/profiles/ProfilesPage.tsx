import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { ConnectionInfo, MachineProfile, Material, Tool } from "../../types";
import { Step } from "../../components/Guided";
import ConnectionsPanel from "../connections/ConnectionsPanel";
import { CONNECTIONS_CHANGED } from "../connections/NetworkScan";
import AddMachine from "./AddMachine";
import "./profiles.css";

// Profili (2026-12-02, richiesta utente: «non vedo la Makera Z1, ma in CNC
// è connessa»): la pagina parte dalle MACCHINE dell'utente, raggruppate per
// tipo, con lo stato del collegamento e cosa ci si può fare; poi aggiungere
// quella che manca e collegarla in rete. Utensili e materiali (dati per
// esperti) restano in fondo, richiusi.

type Proc = "fdm" | "cnc" | "laser";

const GROUPS: { id: Proc; title: string; what: string; to: string; open: string }[] = [
  {
    id: "fdm",
    title: "Stampa 3D",
    what: "Prepari le stampe con il profilo giusto; se è collegata in rete la avvii e la segui da qui.",
    to: "/fdm",
    open: "Vai a Stampa 3D",
  },
  {
    id: "cnc",
    title: "CNC",
    what: "Fresi e incidi legno, plastica e alluminio: OrcaForge calcola i percorsi della punta.",
    to: "/cnc",
    open: "Vai alla CNC",
  },
  {
    id: "laser",
    title: "Laser",
    what: "Incidi foto e disegni, tagli legno sottile e cartone.",
    to: "/laser",
    open: "Vai al laser",
  },
];

function statusOf(c: ConnectionInfo | undefined): { label: string; cls: string; hint: string } {
  if (!c) return { label: "Solo file", cls: "badge-muted", hint: "Prepari il file e lo porti alla macchina con la chiavetta." };
  if (c.configured) {
    return {
      label: "Collegata in rete",
      cls: "badge-ok",
      hint: c.host ? `${c.host}` : "",
    };
  }
  if (c.type === "makera" && c.process === "laser")
    return { label: "Con Makera Controller o chiavetta", cls: "badge-muted", hint: c.detail ?? "" };
  if (c.type === "usb") return { label: "Cavo USB o scheda", cls: "badge-muted", hint: "Si usa con il cavo USB o con la scheda di memoria." };
  if (c.type === "handoff") return { label: "Con lo slicer del produttore", cls: "badge-muted", hint: c.detail ?? "" };
  return { label: "Non ancora collegata", cls: "badge-warn", hint: c.detail ?? "" };
}

export default function ProfilesPage() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [conns, setConns] = useState<ConnectionInfo[]>([]);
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

  // stato dei collegamenti: si aggiorna quando si collega una macchina qui sotto
  useEffect(() => {
    let alive = true;
    const load = () =>
      api
        .listConnections()
        .then((r) => alive && setConns(r.connections))
        .catch(() => undefined);
    load();
    window.addEventListener(CONNECTIONS_CHANGED, load);
    const id = window.setInterval(load, 15000);
    return () => {
      alive = false;
      window.removeEventListener(CONNECTIONS_CHANGED, load);
      window.clearInterval(id);
    };
  }, []);

  const connById = new Map(conns.map((c) => [c.machine_id, c]));
  const goConnect = () => document.getElementById("collega")?.scrollIntoView({ behavior: "smooth", block: "start" });

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <p className="overline">{t("Sistema")}</p>
          <h1>{t("Le tue macchine")}</h1>
          <p className="sub">
            {t("Qui vedi le macchine che OrcaForge conosce, se sono collegate e cosa puoi farci. Se la tua manca la aggiungi al passo 2, e al passo 3 la colleghi in rete.")}
          </p>
        </div>
      </div>
      {error && <div className="panel"><div className="status-err">{error}</div></div>}

      <Step
        n={1}
        title={t("Le tue macchine")}
        help={t("«Collegata in rete»: OrcaForge le manda il lavoro e la segue da solo. Le altre funzionano lo stesso: prepari il file e lo porti con la chiavetta o con il cavo.")}
      >
        {GROUPS.map((gr) => {
          const list = machines.filter((m) => m.process === gr.id);
          if (list.length === 0) return null;
          return (
            <div key={gr.id} className="prof-group">
              <h4 className="prof-group-title">
                <span className={`badge badge-${gr.id}`}>{t(gr.title)}</span>{" "}
                <span className="muted small">{t(gr.what)}</span>
              </h4>
              <div className="prof-cards">
                {list.map((m) => {
                  const c = connById.get(m.id);
                  const st = statusOf(c);
                  const canConnect = !!c && !c.configured && c.type !== "usb" && c.type !== "handoff";
                  return (
                    <div key={m.id} className="prof-card">
                      <div className="prof-card-head">
                        <strong>{m.name}</strong>
                        <span className={`badge ${st.cls}`}>{t(st.label)}</span>
                      </div>
                      <div className="muted small">
                        {m.model}
                        {m.bed ? ` · ${m.bed.x} × ${m.bed.y}${m.bed.z ? ` × ${m.bed.z}` : ""} mm` : ""}
                        {m.process === "laser" && m.laser?.max_power_w ? ` · ${m.laser.max_power_w} W` : ""}
                      </div>
                      {st.hint && <div className="muted small prof-hint">{t(st.hint)}</div>}
                      <div className="prof-actions">
                        <Link className="btn btn-secondary small" to={gr.to}>
                          {t(gr.open)}
                        </Link>
                        {canConnect &&
                          (c?.type === "makera" ? (
                            m.process === "cnc" && (
                              <Link className="btn btn-ghost small" to="/cnc">
                                {t("Collegala dalla pagina CNC")}
                              </Link>
                            )
                          ) : (
                            <button type="button" className="btn btn-ghost small" onClick={goConnect}>
                              {t("Collegala in rete")}
                            </button>
                          ))}
                        {m.user_added === true && (
                          <button type="button" className="btn btn-ghost small" onClick={() => void removeMachine(m)}>
                            {t("Togli")}
                          </button>
                        )}
                      </div>
                      {m.user_added === true && <span className="badge badge-muted prof-mine">{t("Aggiunta da te")}</span>}
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </Step>

      <h2 className="conn-title">
        <span className="guided-n">2</span> {t("Manca la tua macchina? Aggiungila")}
      </h2>
      <p className="muted prof-step-help">
        {t("Scegli il tipo, poi marca e modello: per le stampanti 3D usiamo il profilo ufficiale del produttore. Niente file da scrivere.")}
      </p>
      <AddMachine onAdded={(m) => setMachines((cur) => [...cur.filter((x) => x.id !== m.id), m])} />

      <h2 className="conn-title" id="collega">
        <span className="guided-n">3</span> {t("Collegala in rete")}
      </h2>
      <p className="muted prof-step-help">
        {t("Accendi la macchina sulla stessa rete Wi-Fi del PC e premi «Cerca stampanti in rete»: OrcaForge la trova da sola. La Makera Z1 si collega anche dalla pagina CNC.")}
      </p>
      <ConnectionsPanel />

      <details className="panel prof-expert">
        <summary>
          <strong>{t("Utensili e materiali (CNC e laser)")}</strong>{" "}
          <span className="muted small">{t("Le punte e i materiali che OrcaForge usa per calcolare velocità e potenze. Non serve toccarli.")}</span>
        </summary>
        <div className="grid3">
          <div>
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
          <div>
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
      </details>
    </section>
  );
}
