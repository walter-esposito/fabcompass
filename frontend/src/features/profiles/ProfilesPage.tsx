import { useCallback, useEffect, useState } from "react";
import { ask } from "../../ask";
import { Link, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { ConnectionInfo, MachineProfile, Material, Tool } from "../../types";
import { Step } from "../../components/Guided";
import ConnectionsPanel from "../connections/ConnectionsPanel";
import NetworkScan, { CONNECTIONS_CHANGED } from "../connections/NetworkScan";
import AddMachine from "./AddMachine";
import ReadinessPanel from "../../components/Readiness";
import "./profiles.css";

// Profili (2026-12-02, richieste utente): «Le tue macchine» mostra SOLO le
// macchine dell'utente (aggiunte, collegate o scelte: /api/my-machines),
// raggruppate per tipo, con lo stato del collegamento. Per ogni tipo un
// pulsante apre una procedura guidata: scegli il modello -> collegala -> fatto.
// Utensili e materiali (dati per esperti) restano in fondo, richiusi.

type Proc = "fdm" | "cnc" | "laser";

const GROUPS: { id: Proc; title: string; what: string; to: string; open: string; add: string; empty: string }[] = [
  {
    id: "fdm",
    title: "Stampa 3D",
    what: "Prepari le stampe con il profilo giusto; se è collegata in rete la avvii e la segui da qui.",
    to: "/fdm",
    open: "Vai a Stampa 3D",
    add: "Aggiungi una stampante 3D",
    empty: "Non hai ancora aggiunto una stampante 3D.",
  },
  {
    id: "cnc",
    title: "CNC",
    what: "Fresi e incidi legno, plastica e alluminio: FabCompass calcola i percorsi della punta.",
    to: "/cnc",
    open: "Vai alla CNC",
    add: "Aggiungi una CNC",
    empty: "Non hai ancora aggiunto una CNC.",
  },
  {
    id: "laser",
    title: "Laser",
    what: "Incidi foto e disegni, tagli legno sottile e cartone.",
    to: "/laser",
    open: "Vai al laser",
    add: "Aggiungi un laser",
    empty: "Non hai ancora aggiunto un laser.",
  },
];

function statusOf(c: ConnectionInfo | undefined): { label: string; cls: string; hint: string } {
  if (!c) return { label: "Solo file", cls: "badge-muted", hint: "Prepari il file e lo porti alla macchina con la chiavetta." };
  if (c.configured) return { label: "Collegata in rete", cls: "badge-ok", hint: c.host ?? "" };
  if (c.type === "makera" && c.process === "laser")
    return { label: "Con Makera Controller o chiavetta", cls: "badge-muted", hint: c.detail ?? "" };
  if (c.type === "usb") return { label: "Cavo USB o scheda", cls: "badge-muted", hint: "Si usa con il cavo USB o con la scheda di memoria." };
  if (c.type === "handoff") return { label: "Con lo slicer del produttore", cls: "badge-muted", hint: c.detail ?? "" };
  return { label: "Non ancora collegata", cls: "badge-warn", hint: c.detail ?? "" };
}

export default function ProfilesPage() {
  const { t } = useTranslation();
  const { hash, search } = useLocation();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [mine, setMine] = useState<string[] | null>(null);
  const [conns, setConns] = useState<ConnectionInfo[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [error, setError] = useState("");
  const [wizard, setWizard] = useState<Proc | null>(null);

  // dai link «aggiungi la tua macchina» delle altre pagine (#aggiungi,
  // ?catalogo=… dalla ricerca in rete): si apre la procedura per le stampanti 3D
  useEffect(() => {
    if (hash === "#aggiungi" || new URLSearchParams(search).get("catalogo")) setWizard("fdm");
  }, [hash, search]);

  const reload = useCallback(() => {
    void api.listConnections().then((r) => setConns(r.connections)).catch(() => undefined);
    void api.myMachines().then((r) => setMine(r.ids)).catch(() => undefined);
  }, []);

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
            : t("Il motore di calcolo non risponde: riavvia FabCompass e riprova."),
        ),
      );
  }, [t]);

  // stato dei collegamenti e mie macchine: si aggiornano quando si collega
  // una macchina qui (collegarla la aggiunge da sola alle mie macchine)
  useEffect(() => {
    reload();
    window.addEventListener(CONNECTIONS_CHANGED, reload);
    const id = window.setInterval(reload, 15000);
    return () => {
      window.removeEventListener(CONNECTIONS_CHANGED, reload);
      window.clearInterval(id);
    };
  }, [reload]);

  async function removeMachine(m: MachineProfile) {
    if (!(await ask(t("Togliere «{{name}}» dalle tue macchine?", { name: m.name })))) return;
    try {
      if (m.user_added === true) {
        // aggiunta da te: si toglie anche il profilo
        await api.deleteMachine(m.id);
        setMachines((cur) => cur.filter((x) => x.id !== m.id));
      }
      const r = await api.removeMyMachine(m.id);
      setMine(r.ids);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  const connById = new Map(conns.map((c) => [c.machine_id, c]));
  const mineSet = new Set(mine ?? []);
  const goConnect = () => document.getElementById("collega")?.scrollIntoView({ behavior: "smooth", block: "start" });

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <p className="overline">{t("Sistema")}</p>
          <h1>{t("Le tue macchine")}</h1>
          <p className="sub">
            {t("Qui trovi solo le tue macchine: quelle che hai aggiunto o collegato. Per aggiungerne una premi il pulsante del tipo giusto: ti guidiamo noi.")}
          </p>
        </div>
      </div>
      {error && <div className="panel"><div className="status-err">{error}</div></div>}

      <Step
        n={1}
        title={t("Le tue macchine")}
        help={t("«Collegata in rete»: FabCompass le manda il lavoro e la segue da solo. Le altre funzionano lo stesso: prepari il file e lo porti con la chiavetta o con il cavo.")}
      >
        {mine === null && <div className="muted">{t("Caricamento…")}</div>}
        {mine !== null &&
          GROUPS.map((gr) => {
            const list = machines.filter((m) => m.process === gr.id && mineSet.has(m.id));
            return (
              <div key={gr.id} className="prof-group">
                <div className="prof-group-title">
                  <span className={`badge badge-${gr.id}`}>{t(gr.title)}</span>{" "}
                  <span className="muted small">{t(gr.what)}</span>
                  {list.length > 0 && wizard !== gr.id && (
                    <button type="button" className="btn btn-ghost small prof-add" onClick={() => setWizard(gr.id)}>
                      + {t(gr.add)}
                    </button>
                  )}
                </div>
                {list.length === 0 && wizard !== gr.id && (
                  <div className="prof-empty">
                    <span className="muted">{t(gr.empty)}</span>
                    <button type="button" className="btn btn-secondary small" onClick={() => setWizard(gr.id)}>
                      + {t(gr.add)}
                    </button>
                  </div>
                )}
                {wizard === gr.id && (
                  <AddWizard
                    proc={gr.id}
                    machines={machines}
                    mine={mineSet}
                    conns={connById}
                    onMachines={(m) => setMachines((cur) => [...cur.filter((x) => x.id !== m.id), m])}
                    onMine={setMine}
                    onClose={() => {
                      setWizard(null);
                      reload();
                    }}
                  />
                )}
                {list.length > 0 && (
                  <div className="prof-cards">
                    {list.map((m) => {
                      const c = connById.get(m.id);
                      const st = statusOf(c);
                      const canConnect = !!c && !c.configured && c.type !== "usb" && (c.type !== "handoff" || !!m.connection?.lan);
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
                          <ReadinessPanel machineId={m.id} title={t("Controlli")} openIfMissing={false} />
                          {m.process === "laser" && m.gcode_dialect === "grbl_laser" && !m.user_added && (
                            <details className="muted small prof-hint">
                              <summary>{t("Le misure sono giuste per la tua?")}</summary>
                              {t("Area e velocità vengono dal sito del produttore, e i siti non sempre sono d'accordo. Per controllarle: collega il laser con LaserGRBL o LightBurn, apri la console, scrivi $$ e premi Invio. $130 è la larghezza dell'area e $131 la profondità (mm), $110 e $111 le velocità massime (mm/min). Se sono diverse, aggiungi il laser con «Non c'è? Inserisci le sue misure».")}
                            </details>
                          )}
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
                            <button type="button" className="btn btn-ghost small" onClick={() => void removeMachine(m)}>
                              {t("Togli")}
                            </button>
                          </div>
                          {m.user_added === true && <span className="badge badge-muted prof-mine">{t("Aggiunta da te")}</span>}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
      </Step>

      <h2 className="conn-title" id="collega">
        <span className="guided-n">2</span> {t("Collegala in rete")}
      </h2>
      <p className="muted prof-step-help">
        {t("Accendi la macchina sulla stessa rete Wi-Fi del PC e premi «Cerca stampanti in rete»: FabCompass la trova da sola. La Makera Z1 si collega anche dalla pagina CNC.")}
      </p>
      <ConnectionsPanel only={mine ?? []} />

      <details className="panel prof-expert">
        <summary>
          <strong>{t("Utensili e materiali (CNC e laser)")}</strong>{" "}
          <span className="muted small">{t("Le punte e i materiali che FabCompass usa per calcolare velocità e potenze. Non serve toccarli.")}</span>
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

// Procedura guidata «Aggiungi una stampante 3D / una CNC / un laser»:
// 1) scegli il modello (profili già pronti o catalogo / misure a mano),
// 2) collegala (se si può), 3) fatto.
function AddWizard({
  proc,
  machines,
  mine,
  conns,
  onMachines,
  onMine,
  onClose,
}: {
  proc: Proc;
  machines: MachineProfile[];
  mine: Set<string>;
  conns: Map<string, ConnectionInfo>;
  onMachines: (m: MachineProfile) => void;
  onMine: (ids: string[]) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [picked, setPicked] = useState<MachineProfile | null>(null);
  const [other, setOther] = useState(false);
  const [err, setErr] = useState("");
  const ready = machines.filter((m) => m.process === proc && !mine.has(m.id) && m.user_added !== true);

  async function pick(m: MachineProfile) {
    setErr("");
    try {
      const r = await api.addMyMachine(m.id);
      onMine(r.ids);
      setPicked(m);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  const c = picked ? conns.get(picked.id) : undefined;
  const title =
    proc === "fdm" ? t("Aggiungi una stampante 3D") : proc === "cnc" ? t("Aggiungi una CNC") : t("Aggiungi un laser");

  return (
    <div className="prof-wizard">
      <div className="prof-wizard-head">
        <strong>{title}</strong>
        <button type="button" className="btn btn-ghost small" onClick={onClose}>
          {t("Chiudi")}
        </button>
      </div>
      {err && <div className="status-err">{err}</div>}

      {!picked && !other && (
        <>
          <p className="small">
            <span className="guided-n">1</span> {t("Qual è la tua? Toccala.")}
          </p>
          {ready.length > 0 && (
            <div className="prof-pick">
              {ready.map((m) => (
                <button key={m.id} type="button" className="btn btn-secondary" onClick={() => void pick(m)}>
                  {m.name}
                </button>
              ))}
            </div>
          )}
          <button type="button" className="btn btn-ghost small" onClick={() => setOther(true)}>
            {proc === "fdm"
              ? t("Non c'è? Cercala fra le 1000 e più stampanti dei profili ufficiali")
              : t("Non c'è? Inserisci le sue misure")}
          </button>
        </>
      )}

      {!picked && other && (
        <>
          <button type="button" className="btn btn-ghost small" onClick={() => setOther(false)}>
            ← {t("Torna all'elenco")}
          </button>
          {/* Dopo l'aggiunta AddMachine mostra già il passo per collegarla in rete */}
          <AddMachine
            fixedKind={proc}
            onAdded={(m) => {
              onMachines(m);
              void api.myMachines().then((r) => onMine(r.ids)).catch(() => undefined);
            }}
          />
        </>
      )}

      {picked && (
        <>
          <p className="status-ok">✓ {t("Aggiunta: {{name}}.", { name: picked.name })}</p>
          <p className="small">
            <span className="guided-n">2</span> {t("Collegala")}
          </p>
          {c?.type === "makera" ? (
            c.process === "cnc" ? (
              <p>
                {t("Accendi la Z1 e collegala dalla pagina CNC: «Cerca in rete» la trova da sola.")}{" "}
                <Link to="/cnc">{t("Apri la pagina CNC")}</Link>
              </p>
            ) : (
              <p className="muted">{t("Il modulo laser si usa con la stessa Z1: il file si invia con Makera Controller o con la chiavetta.")}</p>
            )
          ) : c?.configured ? (
            <p className="muted">{t("È già collegata in rete.")}</p>
          ) : c?.type === "usb" || !c ? (
            <p className="muted">{t("Si usa con il cavo USB o con la chiavetta / scheda di memoria: non c'è niente da collegare.")}</p>
          ) : c.type === "handoff" ? (
            <>
              <p className="muted">{c.detail}</p>
              {!!picked.connection?.lan && <NetworkScan focus={picked.id} compact />}
            </>
          ) : (
            <>
              <p className="muted">
                {t("Accendila nella stessa rete Wi-Fi del PC e cercala: FabCompass trova l'indirizzo da solo. Puoi farlo anche dopo, al passo 2 di questa pagina.")}
              </p>
              <NetworkScan focus={picked.id} compact />
            </>
          )}
          <p className="small">
            <span className="guided-n">3</span> {t("Fatto: la trovi fra le tue macchine e nella scelta della macchina.")}
          </p>
          <button type="button" className="btn btn-primary" onClick={onClose}>
            {t("Fatto")}
          </button>
        </>
      )}
    </div>
  );
}
