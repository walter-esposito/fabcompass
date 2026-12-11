import { useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type CalibInfo,
  type CalibRequest,
  type CalibSpec,
  type CalibTest,
  type CalibValues,
  type JointFit,
  type JointKey,
} from "../../api/client";
import { Step } from "../../components/Guided";
import Wizard from "../../components/Wizard";
import GeneratorPrint from "./GeneratorPrint";
import type { FdmMachine } from "./types";

// Calibrazioni guidate (2026-11-21): quattro prove in ordine. FabCompass
// prepara la stampa di prova, l'utente sceglie il pezzo venuto meglio e il
// valore resta salvato per quella stampante e quel filamento: tutte le
// stampe dopo lo usano da sole.

interface TestInfo {
  id: CalibTest;
  title: string;
  why: string;
  look: string;
  key?: keyof CalibValues;
  fmt: (v: number) => string;
}

const TESTS: TestInfo[] = [
  {
    id: "temperatura",
    title: "Temperatura",
    why: "Ogni filamento ha la sua temperatura migliore: troppo bassa si stacca fra gli strati, troppo alta fa fili e ponti cadenti.",
    look: "Guarda ogni piano della torre: scegli quello con il ponte più dritto, le pareti lisce e meno fili.",
    key: "temperature",
    fmt: (v) => `${Math.round(v)} °C`,
  },
  {
    id: "flusso",
    title: "Flusso",
    why: "Quanta plastica esce: con troppa la superficie è gonfia, con poca si vedono le righe e i buchi.",
    look: "Passa il dito sulla faccia in alto dei 5 blocchi: scegli quella più liscia e piena, senza righe in rilievo né fessure. Il blocco 1 è quello con il dentino.",
    key: "flow_ratio",
    fmt: (v) => v.toFixed(3),
  },
  {
    id: "pa",
    title: "Pressure advance",
    why: "Corregge la pressione del filo nelle curve e negli angoli: angoli netti invece che gonfi o mangiati.",
    look: "Guarda gli angoli della torre cava: misura con un righello a che altezza (dalla base) sono più netti, né gonfi né arrotondati.",
    key: "pressure_advance",
    fmt: (v) => v.toFixed(4),
  },
  {
    id: "retrazione",
    title: "Retrazione",
    why: "Quanto il filo viene tirato indietro quando la testina si sposta: evita i «capelli» fra un pezzo e l'altro.",
    look: "Fra le due colonnine: scegli il piano più basso senza fili. Più su la retrazione è più lunga, oltre il necessario rallenta e consuma il filo.",
    key: "retraction_length",
    fmt: (v) => `${v.toFixed(1)} mm`,
  },
  {
    // prova degli incastri (2026-12-08): non dipende dal filamento ma dalla
    // stampante; corregge il gioco usato quando si divide un modello
    id: "incastri",
    title: "Incastri",
    why: "Quando un pezzo è più grande del piatto, FabCompass lo divide e lo unisce con perni, coda di rondine o viti con inserti. Ogni stampante stampa i fori un po' più stretti o più larghi: con questa prova le misure si adattano alla tua.",
    look: "Prova a montare ogni incastro e di' come entra.",
    fmt: (v) => `${v > 0 ? "+" : ""}${v.toFixed(2)} mm`,
  },
  {
    // prova dei supporti (2026-12-10): la distanza fra il supporto e il pezzo
    id: "supporti",
    title: "Supporti",
    why: "Fra il supporto e il pezzo c'è un piccolo spazio vuoto. Troppo stretto: il supporto resta incollato e strappa il pezzo. Troppo largo: il pezzo non si appoggia bene e il sotto viene cadente e ruvido. Con questa prova trovi lo spazio giusto per la tua stampante e il tuo filamento.",
    look: "Stacca il supporto da ogni mensolina con le dita (o una pinzetta), poi guarda e tocca il sotto del ripiano. Scegli la mensolina con lo spazio più piccolo che si stacca ancora con le dita: lì il sotto è più liscio. I puntini in cima alla colonna dicono il numero.",
    key: "support_top_z",
    fmt: (v) => `${v.toFixed(2)} mm`,
  },
];

const JOINTS: { key: JointKey; title: string; how: string }[] = [
  {
    key: "pins",
    title: "Perni (blocchetti bassi, 16 mm)",
    how: "Infila un perno nel foro di un blocchetto e unisci l'altro, senza colla. Giusto: entra spingendo con le dita e i pezzi non ballano.",
  },
  {
    key: "dovetail",
    title: "Coda di rondine (4 blocchetti da 22 mm)",
    how: "Fai scendere dall'alto il pezzo con la scanalatura sulla coda dell'altro. Giusto: scorre spingendo, senza martello, e una volta su non ha gioco.",
  },
  {
    key: "inserts",
    title: "Inserto filettato (blocchetti alti, 24 mm)",
    how: "Scalda l'inserto M3 con il saldatore e spingilo nel foro da 4 mm. Giusto: entra dritto e a filo, e la vite M3×30 lo stringe senza farlo girare.",
  },
];

const ANSWERS: { v: -1 | 0 | 1; label: string }[] = [
  { v: 1, label: "Troppo stretto" },
  { v: 0, label: "Giusto" },
  { v: -1, label: "Troppo largo" },
];

function jointsDone(j?: JointFit): boolean {
  return !!j && Object.values(j).some((v) => v !== 0);
}

const MATERIALS = ["PLA", "PETG", "ABS", "ASA", "TPU"];

export default function CalibrationPanel({ initial }: { initial?: string } = {}) {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [filaments, setFilaments] = useState<string[]>([]);
  const [filament, setFilament] = useState("");
  const [material, setMaterial] = useState("PLA");
  const [bowden, setBowden] = useState(false);
  const [info, setInfo] = useState<CalibInfo | null>(null);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState<CalibTest>(() => (TESTS.some((x) => x.id === initial) ? (initial as CalibTest) : "temperatura"));

  useEffect(() => {
    api
      .machines()
      .then((m) => {
        const fdm = (m.filter((x) => x.process === "fdm") as FdmMachine[]).filter(
          (x) => (x as unknown as { slicer?: { system?: unknown } }).slicer?.system,
        );
        setMachines(fdm);
        setMachineId((cur) => cur || fdm[0]?.id || "");
      })
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, []);

  useEffect(() => {
    if (!machineId) return;
    setFilament("");
    api
      .fdmPresets(machineId)
      .then((p) => {
        setFilaments(p.filament);
        setFilament(p.default_filament ?? "");
      })
      .catch(() => setFilaments([]));
  }, [machineId]);

  function reload() {
    if (!machineId) return;
    api
      .calibInfo(machineId, filament || undefined)
      .then((i) => {
        setInfo(i);
        setErr("");
      })
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }
  useEffect(reload, [machineId, filament]); // eslint-disable-line react-hooks/exhaustive-deps

  // il materiale si indovina dal nome del profilo filamento
  useEffect(() => {
    const up = filament.toUpperCase();
    const found = MATERIALS.find((m) => up.includes(m));
    if (found) setMaterial(found);
  }, [filament]);

  const req: Omit<CalibRequest, "test"> = {
    machine_id: machineId,
    material,
    bowden,
    filament_preset: filament || undefined,
  };

  // passi in alto (2026-11-25): stampante e prova, la prova, stampala,
  // quale è venuto meglio
  const setup = (
    <>
      <p className="muted small">
        {t("Calibra una volta per ogni filamento nuovo: i valori trovati restano salvati e FabCompass li usa da solo in tutte le stampe dopo.")}
      </p>
      {machines.length === 0 && !err && (
        <div className="muted">{t("Servono le stampanti con il profilo ufficiale di OrcaSlicer: aggiungi la tua dal catalogo in Profili.")}</div>
      )}
      <div className="guided-row calib-row">
        <label>
          {t("Stampante")}
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            {machines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("Filamento")}
          <select value={filament} onChange={(e) => setFilament(e.target.value)}>
            {filaments.map((f) => (
              <option key={f} value={f}>
                {f}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("Materiale")}
          <select value={material} onChange={(e) => setMaterial(e.target.value)}>
            {MATERIALS.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
        <label className="calib-check">
          <input type="checkbox" checked={bowden} onChange={(e) => setBowden(e.target.checked)} />
          {t("Estrusore bowden (tubo lungo fra motore e testina)")}
        </label>
      </div>
      {err && <div className="status-err">{err}</div>}
      {info && (
        <div className="calib-summary">
          {TESTS.map((ts) => {
            if (ts.id === "incastri") {
              return (
                <button
                  key={ts.id}
                  type="button"
                  className={`calib-chip${open === ts.id ? " is-open" : ""}${jointsDone(info.joints) ? " is-done" : ""}`}
                  onClick={() => setOpen(ts.id)}
                >
                  <span className="calib-chip-n">{TESTS.indexOf(ts) + 1}</span>
                  <span>
                    <strong>{t(ts.title)}</strong>
                    <span className="small">{jointsDone(info.joints) ? `✓ ${t("adattati alla stampante")}` : t("misure di serie")}</span>
                  </span>
                </button>
              );
            }
            const saved = ts.key ? info.saved[ts.key] : undefined;
            const prof = ts.key ? info.profile[ts.key] : undefined;
            return (
              <button
                key={ts.id}
                type="button"
                className={`calib-chip${open === ts.id ? " is-open" : ""}${typeof saved === "number" ? " is-done" : ""}`}
                onClick={() => setOpen(ts.id)}
              >
                <span className="calib-chip-n">{TESTS.indexOf(ts) + 1}</span>
                <span>
                  <strong>{t(ts.title)}</strong>
                  <span className="small">
                    {typeof saved === "number"
                      ? `✓ ${ts.fmt(saved)}`
                      : typeof prof === "number"
                        ? t("profilo: {{v}}", { v: ts.fmt(prof) })
                        : t("da fare")}
                  </span>
                </span>
              </button>
            );
          })}
          {Object.keys(info.saved).some((k) => k !== "updated") && (
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => void api.calibReset(machineId, filament || undefined).then(reload)}
            >
              {t("Torna ai valori del profilo")}
            </button>
          )}
        </div>
      )}
    </>
  );
  const cur = TESTS.find((ts) => ts.id === open);

  return (
    <div className="calib">
      {machineId && cur ? (
        <CalibTestCard
          key={`${cur.id}-${machineId}-${filament}-${material}-${bowden}`}
          ts={cur}
          req={req}
          onSaved={reload}
          setup={setup}
          joints={info?.joints}
        />
      ) : (
        <Step n={1} title={t("Stampante e filamento")}>
          {setup}
        </Step>
      )}
    </div>
  );
}

function CalibTestCard({
  ts,
  req,
  onSaved,
  setup,
  joints,
}: {
  ts: TestInfo;
  req: Omit<CalibRequest, "test">;
  onSaved: () => void;
  setup: ReactNode;
  joints?: JointFit;
}) {
  const { t } = useTranslation();
  const [sp, setSp] = useState<CalibSpec | null>(null);
  const [choice, setChoice] = useState<number | null>(null);
  const [mm, setMm] = useState("");
  const [saved, setSaved] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    api
      .calibSpec({ ...req, test: ts.id })
      .then(setSp)
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function save() {
    const c = ts.id === "pa" ? Number(mm.replace(",", ".")) : choice;
    if (c === null || Number.isNaN(c)) return;
    setErr("");
    try {
      const r = await api.calibSave({ ...req, test: ts.id, choice: c });
      const v = ts.key ? r.value[ts.key] : undefined;
      setSaved(typeof v === "number" ? ts.fmt(v) : "");
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <Wizard
      steps={[
        {
          title: t("Stampante e filamento"),
          content: setup,
        },
        {
          title: t("Prova: {{name}}", { name: t(ts.title) }),
          content: (
            <>
              <p>{t(ts.why)}</p>
              {ts.id === "incastri" && <JointsIntro />}
              {ts.id === "supporti" && <SupportsIntro />}
              {sp && <CalibDrawing sp={sp} />}
            </>
          ),
        },
        {
          title: t("Stampa la prova"),
          bare: true,
          content: (
            <GeneratorPrint
              step={3}
              title={t("Stampa la prova")}
              ready={!!req.machine_id}
              notReadyHint={t("Scegli la stampante.")}
              filamentChoice={false}
              createJob={() => api.calibJob({ ...req, test: ts.id })}
              colors={null}
              colorMix={false}
              fixedMachineId={req.machine_id}
            />
          ),
        },
      ]}
      finishLabel={ts.id === "incastri" ? t("L'ho stampata: prova gli incastri") : t("L'ho stampata: scegli il migliore")}
      changeNote={t("Puoi tornare a un passo per stampare di nuovo la prova o sceglierne un'altra.")}
      final={ts.id === "incastri" ? {
        title: t("Come entrano?"),
        content: <JointsAnswer machineId={req.machine_id} joints={joints} onSaved={onSaved} />,
      } : {
        title: t("Quale è venuto meglio?"),
        content: (
          <div className="panel guided-step">
            <h3>
              <span className="guided-n">4</span> {t("Quale è venuto meglio?")}
            </h3>
            <p>{t(ts.look)}</p>
            {sp && ts.id !== "pa" && sp.values && (
              <div className="calib-choices">
                {sp.values.map((v, i) => (
                  <button
                    key={i}
                    type="button"
                    className={choice === i ? "calib-choice is-on" : "calib-choice"}
                    onClick={() => setChoice(i)}
                  >
                    <span className="small muted">
                      {ts.id === "flusso"
                        ? t("blocco {{n}}", { n: i + 1 })
                        : ts.id === "supporti"
                          ? `${t("mensolina {{n}}", { n: i + 1 })} ${"•".repeat(i + 1)}`
                          : t("piano {{n}}", { n: i + 1 })}
                    </span>
                    <strong>{ts.id === "flusso" ? `${Math.round((v - 1) * 100) > 0 ? "+" : ""}${Math.round((v - 1) * 100)}%` : `${v} ${sp.unit}`}</strong>
                  </button>
                ))}
              </div>
            )}
            {sp && ts.id === "pa" && (
              <label className="calib-mm">
                {t("Altezza misurata dalla base (mm, da 0 a {{h}})", { h: sp.height })}
                <input inputMode="decimal" value={mm} onChange={(e) => setMm(e.target.value)} placeholder="es. 14" />
                {mm && !Number.isNaN(Number(mm.replace(",", "."))) && sp.per_mm !== undefined && (
                  <span className="muted small">
                    {t("= pressure advance {{v}}", {
                      v: Math.min(sp.end ?? 1, (sp.start ?? 0) + sp.per_mm * Number(mm.replace(",", "."))).toFixed(4),
                    })}
                  </span>
                )}
              </label>
            )}
            <div className="conn-actions">
              <button
                type="button"
                className="btn btn-primary"
                disabled={ts.id === "pa" ? !mm : choice === null}
                onClick={() => void save()}
              >
                {t("Salva questo valore")}
              </button>
              {saved && <span className="status-ok">✓ {t("Salvato: {{v}}. Lo uso da ora in tutte le stampe con questo filamento.", { v: saved })}</span>}
            </div>
            {ts.id === "supporti" && (
              <details>
                <summary>{t("Nessuna va bene?")}</summary>
                <ul className="small">
                  <li>{t("Tutte restano incollate, anche la 5: scegli la 5, poi abbassa la temperatura di 5 °C (prova della temperatura) e rifai la prova.")}</li>
                  <li>{t("Tutte si staccano ma il sotto è brutto anche nella 1: scegli la 1 e controlla flusso e raffreddamento; per pezzi importanti usa l'interfaccia in un altro filamento, se la stampante ne ha più di uno.")}</li>
                  <li>{t("Il supporto si stacca dal piatto o cade durante la stampa: pulisci il piatto e rifai la prova.")}</li>
                </ul>
              </details>
            )}
            {err && <div className="status-err">{err}</div>}
          </div>
        ),
      }}
    />
  );
}

// Prova dei supporti: cosa c'è sul piatto.
function SupportsIntro() {
  const { t } = useTranslation();
  return (
    <>
      <p>{t("Sul piatto ci sono 5 mensoline uguali: una colonnina con un ripiano che sporge di 2 cm, sostenuto da un supporto. Cambia solo lo spazio fra il supporto e il ripiano, da 0,10 mm (mensolina 1) a 0,26 mm (mensolina 5).")}</p>
      <p className="muted small">{t("Lo slicer dispone le mensoline come vuole: il numero lo dicono i puntini in cima alla colonna (1 puntino = mensolina 1). Stampa con il filamento che usi di solito: il valore resta salvato per quel filamento.")}</p>
    </>
  );
}

// Prova degli incastri: cosa serve e cosa c'è sul piatto.
function JointsIntro() {
  const { t } = useTranslation();
  return (
    <>
      <p>{t("Sul piatto ci sono tre prove piccole, divise in pezzi con le stesse misure che FabCompass usa per i modelli grandi:")}</p>
      <ul>
        <li>{t("2 blocchetti bassi (16 mm) con un foro: si uniscono con un perno.")}</li>
        <li>{t("4 blocchetti da 22 mm, due file da due: la coda di rondine tiene i pezzi della stessa fila, i perni tengono una fila sopra l'altra.")}</li>
        <li>{t("2 blocchetti alti (24 mm): un inserto filettato e una vite.")}</li>
        <li>{t("4 perni da 5 mm (uno di scorta).")}</li>
      </ul>
      <p className="muted small">
        {t("Per la terza prova servono una vite M3×30 a testa cilindrica, un inserto filettato M3 da inserire a caldo (diametro esterno circa 4,6 mm) e un saldatore. Se non li hai, prova solo perni e coda di rondine.")}
      </p>
    </>
  );
}

function JointsAnswer({ machineId, joints, onSaved }: { machineId: string; joints?: JointFit; onSaved: () => void }) {
  const { t } = useTranslation();
  const [ans, setAns] = useState<Partial<Record<JointKey, -1 | 0 | 1>>>({});
  const [saved, setSaved] = useState<JointFit | null>(null);
  const [err, setErr] = useState("");
  const shown = saved ?? joints;

  async function save() {
    setErr("");
    try {
      const r = await api.calibJoints(machineId, ans);
      setSaved(r.joints);
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }
  async function reset() {
    setErr("");
    try {
      const r = await api.calibJointsReset(machineId);
      setSaved(r.joints);
      setAns({});
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="panel guided-step">
      <h3>
        <span className="guided-n">4</span> {t("Come entrano?")}
      </h3>
      <p>{t("Monta ogni prova senza colla e scegli come entra. Le prove che non hai fatto lasciale vuote.")}</p>
      {JOINTS.map((j) => (
        <div key={j.key} className="calib-joint">
          <strong>{t(j.title)}</strong>
          <p className="muted small">{t(j.how)}</p>
          <div className="calib-choices">
            {ANSWERS.map((a) => (
              <button
                key={a.v}
                type="button"
                className={ans[j.key] === a.v ? "calib-choice is-on" : "calib-choice"}
                onClick={() => setAns((cur) => ({ ...cur, [j.key]: a.v }))}
              >
                <strong>{t(a.label)}</strong>
              </button>
            ))}
          </div>
          {shown && shown[j.key] !== 0 && (
            <span className="muted small">
              {t("Correzione attuale: {{v}} di gioco", { v: `${shown[j.key] > 0 ? "+" : ""}${shown[j.key].toFixed(2)} mm` })}
            </span>
          )}
        </div>
      ))}
      <div className="conn-actions">
        <button type="button" className="btn btn-primary" disabled={Object.keys(ans).length === 0} onClick={() => void save()}>
          {t("Salva")}
        </button>
        {jointsDone(shown) && (
          <button type="button" className="btn btn-ghost" onClick={() => void reset()}>
            {t("Torna alle misure di serie")}
          </button>
        )}
      </div>
      {saved && (
        <div className="status-ok">
          ✓ {t("Salvato. Da ora i modelli divisi per questa stampante usano le misure corrette.")}
          {Object.values(ans).some((v) => v !== 0) && " " + t("Se un incastro non era giusto, stampa di nuovo la prova per controllare.")}
        </div>
      )}
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}

// Disegno della prova con i valori di ogni piano o blocco.
function CalibDrawing({ sp }: { sp: CalibSpec }) {
  const { t } = useTranslation();
  if (sp.test === "incastri") return null;
  if (sp.test === "supporti" && sp.values) {
    return (
      <svg className="calib-svg" viewBox="0 0 330 110" role="img" aria-label={t("Mensoline della prova dei supporti")}>
        {sp.values.map((v, i) => {
          const x = 5 + i * 65;
          return (
            <g key={i}>
              <rect x={x} y="30" width="16" height="60" className="calib-block" />
              <rect x={x} y="30" width="54" height="14" className="calib-block" />
              <rect x={x + 18} y={50} width="34" height="40" className="calib-base" />
              {Array.from({ length: i + 1 }, (_, k) => (
                <rect key={k} x={x + 1 + k * 3} y="25" width="2" height="4" className="calib-nub" />
              ))}
              <text x={x + 27} y="104" textAnchor="middle" className="calib-dim">{`${i + 1}: ${v.toFixed(2)} ${sp.unit}`}</text>
            </g>
          );
        })}
      </svg>
    );
  }
  if (sp.test === "flusso" && sp.values) {
    return (
      <svg className="calib-svg" viewBox="0 0 330 90" role="img" aria-label={t("Blocchi della prova del flusso")}>
        <rect x="5" y="62" width="320" height="6" className="calib-base" />
        {sp.values.map((v, i) => (
          <g key={i}>
            <rect x={5 + i * 66} y="30" width="56" height="32" className="calib-block" />
            <text x={33 + i * 66} y="51" textAnchor="middle">{`${Math.round((v - 1) * 100) > 0 ? "+" : ""}${Math.round((v - 1) * 100)}%`}</text>
            <text x={33 + i * 66} y="84" textAnchor="middle" className="calib-dim">{i + 1}</text>
          </g>
        ))}
        <rect x="11" y="22" width="10" height="8" className="calib-nub" />
        <text x="26" y="18" className="calib-dim">{t("dentino = blocco 1")}</text>
      </svg>
    );
  }
  if (sp.test === "pa") {
    const ticks = [0, 10, 20, 30, 40];
    return (
      <svg className="calib-svg" viewBox="0 0 240 200" role="img" aria-label={t("Torre della prova pressure advance")}>
        <rect x="70" y="20" width="90" height="160" className="calib-block calib-hollow" />
        <rect x="60" y="180" width="110" height="8" className="calib-base" />
        {ticks.map((mm) => {
          const y = 180 - mm * 4;
          const v = Math.min(sp.end ?? 0.1, (sp.start ?? 0) + (sp.per_mm ?? 0) * mm);
          return (
            <g key={mm}>
              <line x1="165" x2="175" y1={y} y2={y} className="calib-tick" />
              <text x="180" y={y + 4} className="calib-dim">{`${mm} mm = ${v.toFixed(3)}`}</text>
            </g>
          );
        })}
      </svg>
    );
  }
  const vals = sp.values ?? [];
  const h = 18;
  const top = 10;
  const H = top + vals.length * h + 20;
  return (
    <svg className="calib-svg" viewBox={`0 0 260 ${H}`} role="img" aria-label={t("Torre della prova")}>
      {vals
        .map((v, i) => ({ v, i }))
        .reverse()
        .map(({ v, i }, k) => {
          const y = top + k * h;
          return (
            <g key={i}>
              {sp.test === "retrazione" ? (
                <>
                  <rect x="40" y={y} width="22" height={h - 2} className="calib-block" />
                  <rect x="120" y={y} width="22" height={h - 2} className="calib-block" />
                </>
              ) : (
                <>
                  <rect x="40" y={y + 6} width="14" height={h - 8} className="calib-block" />
                  <rect x="80" y={y + 6} width="14" height={h - 8} className="calib-block" />
                  <rect x="40" y={y} width="54" height="6" className="calib-block" />
                  <rect x="94" y={y} width="30" height={h - 2} className="calib-block" />
                </>
              )}
              <text x="160" y={y + 12} className="calib-dim">{`${t("piano {{n}}", { n: i + 1 })}: ${v} ${sp.unit}`}</text>
            </g>
          );
        })}
      <rect x="30" y={top + vals.length * h} width="124" height="6" className="calib-base" />
    </svg>
  );
}
