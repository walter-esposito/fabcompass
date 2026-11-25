import { useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type CalibInfo,
  type CalibRequest,
  type CalibSpec,
  type CalibTest,
  type CalibValues,
} from "../../api/client";
import { Step } from "../../components/Guided";
import Wizard from "../../components/Wizard";
import GeneratorPrint from "./GeneratorPrint";
import type { FdmMachine } from "./types";

// Calibrazioni guidate (2026-11-21): quattro prove in ordine. OrcaForge
// prepara la stampa di prova, l'utente sceglie il pezzo venuto meglio e il
// valore resta salvato per quella stampante e quel filamento: tutte le
// stampe dopo lo usano da sole.

interface TestInfo {
  id: CalibTest;
  title: string;
  why: string;
  look: string;
  key: keyof CalibValues;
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
];

const MATERIALS = ["PLA", "PETG", "ABS", "ASA", "TPU"];

export default function CalibrationPanel() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [filaments, setFilaments] = useState<string[]>([]);
  const [filament, setFilament] = useState("");
  const [material, setMaterial] = useState("PLA");
  const [bowden, setBowden] = useState(false);
  const [info, setInfo] = useState<CalibInfo | null>(null);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState<CalibTest>("temperatura");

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
        {t("Calibra una volta per ogni filamento nuovo: i valori trovati restano salvati e OrcaForge li usa da solo in tutte le stampe dopo.")}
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
            const saved = info.saved[ts.key];
            const prof = info.profile[ts.key];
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
        <CalibTestCard key={`${cur.id}-${machineId}-${filament}-${material}-${bowden}`} ts={cur} req={req} onSaved={reload} setup={setup} />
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
}: {
  ts: TestInfo;
  req: Omit<CalibRequest, "test">;
  onSaved: () => void;
  setup: ReactNode;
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
      const v = r.value[ts.key];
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
              fixedMachineId={req.machine_id}
            />
          ),
        },
      ]}
      finishLabel={t("L'ho stampata: scegli il migliore")}
      changeNote={t("Puoi tornare a un passo per stampare di nuovo la prova o sceglierne un'altra.")}
      final={{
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
                      {ts.id === "flusso" ? t("blocco {{n}}", { n: i + 1 }) : t("piano {{n}}", { n: i + 1 })}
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
            {err && <div className="status-err">{err}</div>}
          </div>
        ),
      }}
    />
  );
}

// Disegno della prova con i valori di ogni piano o blocco.
function CalibDrawing({ sp }: { sp: CalibSpec }) {
  const { t } = useTranslation();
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
