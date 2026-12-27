import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type CalibInfo, type CalibRequest, type CalibSpec, type CalibTest, type Overview, type OverviewMachine, type Readiness, type ReadinessItem } from "../../api/client";
import PrestartChoice from "../../components/PrestartChoice";
import { readinessChanged } from "../../components/Readiness";
import CalibFilamentLink from "../fdm/CalibFilamentLink";
import { CalibDrawing, JointsAnswer, TESTS, type TestInfo } from "../fdm/CalibrationPanel";
import { materialOf } from "../fdm/FilamentPicker";
import type { Spool } from "../fdm/SpoolMapping";
import { errText, rememberSlot } from "../queue/overview";
import { filamentPreset } from "./presets";
import { openPrepared } from "./PrintTab";

// Calibrazioni e controlli di una macchina dal telefono (2026-12-27): si
// apre dall'ingranaggio accanto allo stato. Per le stampanti 3D la prova si
// prepara e si avvia da qui; per CNC e laser si vede cosa manca.

const MATERIALS = ["PLA", "PETG", "ABS", "ASA", "TPU"];
const PHONE_TESTS: CalibTest[] = ["temperatura", "flusso", "supporti", "pa", "retrazione", "incastri"];

function Dot({ done, optional }: { done: boolean; optional?: boolean }) {
  return <span className={`readiness-dot ${done ? "is-done" : optional ? "is-opt" : "is-todo"}`}>{done ? "✓" : optional ? "○" : "!"}</span>;
}

/** CNC e laser: cosa è fatto e cosa manca, con le guide. */
function Checks({ m }: { m: OverviewMachine }) {
  const { t, i18n } = useTranslation();
  const [data, setData] = useState<Readiness | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let alive = true;
    api.readiness(m.id).then((d) => alive && setData(d), (e) => alive && setErr(errText(e)));
    return () => {
      alive = false;
    };
  }, [m.id]);
  async function mark(it: ReadinessItem, done: boolean) {
    try {
      setData(await api.readinessMark(m.id, it.id, done));
    } catch (e) {
      setErr(errText(e));
    }
  }
  return (
    <>
      <p className="muted">{t("Falle vicino alla macchina, con gli occhiali e pronto a fermarla.")}</p>
      {err && <div className="status-err">{err}</div>}
      {(data?.items ?? [])
        .filter((it) => it.status !== "na")
        .map((it) => (
          <section key={it.id} className="q-card m-check">
            <div className="m-check-head">
              <Dot done={it.status === "done"} optional={it.optional} />
              <strong>{t(it.label)}</strong>
            </div>
            <span className="muted">{t(it.why)}</span>
            {it.done_on && <small className="muted">{t("Fatto il {{d}}.", { d: new Date(it.done_on + "T12:00").toLocaleDateString(i18n.language) })}</small>}
            <div className="m-check-go">
              {(it.status !== "done" || it.manual) && (
                <Link className="btn btn-secondary" to={it.to}>
                  {it.id === "collega" ? t("Collega") : it.status === "done" ? t("Rivedi") : t("Apri la guida")}
                </Link>
              )}
              {it.manual && (
                <button type="button" className={it.status === "done" ? "btn btn-ghost" : "btn btn-primary"} onClick={() => void mark(it, it.status !== "done")}>
                  {it.status === "done" ? t("Da rifare") : t("Fatto")}
                </button>
              )}
            </div>
          </section>
        ))}
    </>
  );
}

function choiceLabel(test: CalibTest, v: number, i: number, unit: string, t: (k: string, o?: Record<string, unknown>) => string): [string, string] {
  if (test === "flusso") {
    const p = Math.round((v - 1) * 100);
    return [t("blocco {{n}}", { n: i + 1 }), `${p > 0 ? "+" : ""}${p}%`];
  }
  if (test === "supporti") return [t("mensolina {{n}}", { n: i + 1 }), `${v.toFixed(2)} ${unit}`];
  return [t("piano {{n}}", { n: i + 1 }), `${v} ${unit}`];
}

/** Dopo la stampa: quale è venuto meglio. */
function Result({ ts, req, sp, onSaved }: { ts: TestInfo; req: Omit<CalibRequest, "test">; sp: CalibSpec; onSaved: () => void }) {
  const { t } = useTranslation();
  const [choice, setChoice] = useState<number | null>(null);
  const [mm, setMm] = useState("");
  const [saved, setSaved] = useState("");
  const [err, setErr] = useState("");
  const pa = ts.id === "pa";
  const value = pa ? (mm.trim() ? Number(mm.replace(",", ".")) : null) : choice;
  const ok = value !== null && value >= 0 && (!pa || value <= (sp.height ?? 1000));
  async function save() {
    if (value === null) return;
    setErr("");
    try {
      const r = await api.calibSave({ ...req, test: ts.id, choice: value });
      const v = ts.key ? r.value[ts.key] : undefined;
      setSaved(typeof v === "number" ? ts.fmt(v) : "✓");
      onSaved();
    } catch (e) {
      setErr(errText(e));
    }
  }
  return (
    <>
      <p>{t(ts.look)}</p>
      {pa ? (
        <label className="m-input">
          {t("Altezza misurata dalla base (mm, da 0 a {{h}})", { h: sp.height })}
          <input inputMode="decimal" value={mm} onChange={(e) => setMm(e.target.value)} />
        </label>
      ) : (
        <div className="m-chips">
          {(sp.values ?? []).map((v, i) => {
            const [a, b] = choiceLabel(ts.id, v, i, sp.unit, t);
            return (
              <button key={i} type="button" className={choice === i ? "m-chip on" : "m-chip"} aria-pressed={choice === i} onClick={() => setChoice(i)}>
                <span>
                  {b}
                  <small>{a}</small>
                </span>
              </button>
            );
          })}
        </div>
      )}
      {err && <div className="status-err">{err}</div>}
      <button type="button" className="btn btn-primary q-wide" disabled={!ok} onClick={() => void save()}>
        {t("Salva questo valore")}
      </button>
      {saved && (
        <>
          <div className="status-ok">✓ {t("Salvato: {{v}}. Lo uso da ora in tutte le stampe con questo filamento.", { v: saved })}</div>
          <CalibFilamentLink key={saved} machineId={req.machine_id} preset={req.filament_preset ?? ""} test={ts.id} material={req.material ?? "PLA"} onLinked={onSaved} />
        </>
      )}
    </>
  );
}

function Test({ ts, req, slot, info, onSaved, onBack }: { ts: TestInfo; req: Omit<CalibRequest, "test">; slot: number | null | undefined; info: CalibInfo; onSaved: () => void; onBack: () => void }) {
  const { t } = useTranslation();
  const nav = useNavigate();
  const [sp, setSp] = useState<CalibSpec | null>(null);
  const [busy, setBusy] = useState(false);
  const [printed, setPrinted] = useState(false);
  const [err, setErr] = useState("");
  const { machine_id, material, filament_preset } = req;
  useEffect(() => {
    let alive = true;
    api.calibSpec({ machine_id, material, filament_preset, bowden: false, test: ts.id }).then((s) => alive && setSp(s), (e) => alive && setErr(errText(e)));
    return () => {
      alive = false;
    };
  }, [machine_id, material, filament_preset, ts.id]);
  async function prepare() {
    setBusy(true);
    setErr("");
    try {
      const j = await api.calibJob({ ...req, test: ts.id });
      if (slot !== undefined) rememberSlot(j.id, String(slot));
      openPrepared(j.id);
      nav("/m/stampa");
    } catch (e) {
      setErr(errText(e));
      setBusy(false);
    }
  }
  return (
    <>
      <button type="button" className="m-back" onClick={onBack}>
        ‹ {t("Calibrazioni")}
      </button>
      <h1>{t(ts.title)}</h1>
      <p className="muted">{t(ts.why)}</p>
      {err && <div className="status-err">{err}</div>}
      <section className="q-card">
        <h2>1. {t("Stampa la prova")}</h2>
        {sp && !printed && <CalibDrawing sp={sp} label={(v, u) => `${v.toFixed(2)} ${u}`} />}
        <button type="button" className={printed ? "btn btn-secondary q-wide" : "btn btn-primary q-wide"} disabled={busy} onClick={() => void prepare()}>
          {busy ? t("Preparo la prova…") : t("Prepara la prova")}
        </button>
        <span className="muted">{t("Poi vedi tempo e filamento e scegli se avviarla o metterla in coda.")}</span>
      </section>
      <section className="q-card">
        <h2>2. {ts.id === "incastri" ? t("Come entrano?") : t("Quale è venuto meglio?")}</h2>
        {!printed ? (
          <button type="button" className="btn btn-secondary q-wide" onClick={() => setPrinted(true)}>
            {ts.id === "incastri" ? t("L'ho stampata: prova gli incastri") : t("L'ho stampata: scegli il migliore")}
          </button>
        ) : ts.id === "incastri" ? (
          <JointsAnswer machineId={req.machine_id} joints={info.joints} onSaved={onSaved} />
        ) : (
          sp && <Result ts={ts} req={req} sp={sp} onSaved={onSaved} />
        )}
      </section>
    </>
  );
}

function Printer({ m }: { m: OverviewMachine }) {
  const { t } = useTranslation();
  const [q, setQ] = useSearchParams();
  const [spools, setSpools] = useState<Spool[] | null>(null);
  const [presets, setPresets] = useState<{ filament: string[]; default_filament: string | null } | null>(null);
  const [info, setInfo] = useState<CalibInfo | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let alive = true;
    api.fdmPresets(m.id).then((p) => alive && setPresets({ filament: p.filament, default_filament: p.default_filament ?? null }), (e) => alive && setErr(errText(e)));
    api.printerFilaments(m.id).then((r) => alive && setSpools(r.filaments.filter((s) => s.type)), () => alive && setSpools([]));
    return () => {
      alive = false;
    };
  }, [m.id]);

  const fil = q.get("fil") ?? (spools?.length ? `slot:${spools[0].slot}` : "PLA");
  const spool = spools?.find((s) => `slot:${s.slot}` === fil);
  const type = spool?.type ?? (fil.startsWith("slot:") ? "PLA" : fil);
  const base = materialOf(type);
  const preset = presets && spools ? filamentPreset(presets.filament, presets.default_filament, type) : null;
  const load = useCallback(() => {
    if (!preset) return;
    api.calibInfo(m.id, preset).then(
      (i) => {
        setInfo(i);
        setErr("");
      },
      (e) => setErr(errText(e)),
    );
  }, [m.id, preset]);
  useEffect(() => {
    setInfo(null);
    load();
  }, [load]);
  const saved = useCallback(() => {
    readinessChanged();
    load();
  }, [load]);

  const ts = TESTS.find((x) => x.id === q.get("prova"));
  const go = (test: string) => setQ({ fil, ...(test ? { prova: test } : {}) });
  if (ts && info && preset)
    return (
      <Test
        key={`${ts.id}-${preset}`}
        ts={ts}
        info={info}
        slot={spool?.slot}
        req={{ machine_id: m.id, material: MATERIALS.includes(base) ? base : "PLA", bowden: false, filament_preset: preset }}
        onSaved={saved}
        onBack={() => go("")}
      />
    );

  const isDone = (x: TestInfo) =>
    x.id === "incastri" ? Object.values(info?.joints ?? {}).some((v) => v !== 0) : typeof (x.key ? info?.saved[x.key] : undefined) === "number";
  const note = (x: TestInfo) => {
    const v = x.key ? info?.saved[x.key] : undefined;
    if (typeof v === "number") return x.fmt(v);
    return isDone(x) ? t("adattati alla stampante") : x.id === "temperatura" ? t("da fare per prima") : t("da fare");
  };
  return (
    <>
      <Link to={`/m/macchine/${encodeURIComponent(m.id)}`} className="m-back">
        ‹ {m.name}
      </Link>
      <h1>{t("Calibrazioni")}</h1>
      <section className="m-section">
        <h2>{t("Per ogni filamento")}</h2>
        <p className="muted">{t("Si fanno una volta per ogni filamento nuovo. FabCompass usa poi i valori da solo.")}</p>
        {!spools ? (
          <p className="muted">{t("Leggo le bobine caricate…")}</p>
        ) : (
          <div className="m-chips">
            {(spools.length ? spools.map((s) => ({ id: `slot:${s.slot}`, type: s.type, label: s.label, color: s.color })) : MATERIALS.map((x) => ({ id: x, type: x, label: "", color: null }))).map((s) => (
              <button key={s.id} type="button" className={fil === s.id ? "m-chip on" : "m-chip"} aria-pressed={fil === s.id} onClick={() => setQ({ fil: s.id }, { replace: true })}>
                {s.color && <i className="q-dot" style={{ background: s.color }} />}
                <span>
                  {s.type}
                  {s.label && <small>{t(s.label)}</small>}
                </span>
              </button>
            ))}
          </div>
        )}
        {err && <div className="status-err">{t(err)}</div>}
        {presets && spools && !preset && <div className="status-err">{t("Non trovo un profilo per {{m}}: fai la prova dalla pagina completa Stampa 3D.", { m: type })}</div>}
        {preset && !info && !err && <p className="muted">{t("Carico…")}</p>}
        {info &&
          PHONE_TESTS.map((id) => TESTS.find((x) => x.id === id)!).map((x) => (
            <button key={x.id} type="button" className="m-link" onClick={() => go(x.id)}>
              <span className="m-check-head">
                <Dot done={isDone(x)} optional={["pa", "retrazione", "incastri"].includes(x.id)} />
                <span>
                  {t(x.title)}
                  <small className="muted m-note">{note(x)}</small>
                </span>
              </span>
              <span aria-hidden="true">›</span>
            </button>
          ))}
        {info && <small className="muted">{t("! = da fare · ○ = facoltativa · ✓ = fatta")}</small>}
      </section>
      <section className="m-section">
        <h2>{t("Le fa la stampante da sola")}</h2>
        <p className="muted">{t("Quelle accese qui partono all'inizio di ogni stampa avviata da FabCompass.")}</p>
        <PrestartChoice machineId={m.id} />
      </section>
    </>
  );
}

export default function CalibPage({ data }: { data: Overview }) {
  const { t } = useTranslation();
  const { id } = useParams();
  const m = data.machines.find((x) => x.id === id);
  if (!m)
    return (
      <p>
        {t("Macchina non trovata.")} <Link to="/m/macchine">{t("Macchine")}</Link>
      </p>
    );
  if (m.process === "fdm") return <Printer key={m.id} m={m} />;
  return (
    <>
      <Link to={`/m/macchine/${encodeURIComponent(m.id)}`} className="m-back">
        ‹ {m.name}
      </Link>
      <h1>{t("Calibrazioni e controlli")}</h1>
      <Checks key={m.id} m={m} />
    </>
  );
}

/** Ingranaggio accanto allo stato. */
export function Gear({ m }: { m: OverviewMachine }) {
  const { t } = useTranslation();
  return (
    <Link to={`/m/macchine/${encodeURIComponent(m.id)}/calibra`} className="m-gear" aria-label={t("Calibrazioni di {{m}}", { m: m.name })}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="3.2" />
        <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-2.88 1.2V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-2.9-1.2l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.7 1.7 0 0 0-1.2-2.88H3a2 2 0 1 1 0-4h.09a1.7 1.7 0 0 0 1.2-2.9l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.7 1.7 0 0 0 2.88-1.2V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 2.9 1.2l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0 1.2 2.88H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.51 1z" />
      </svg>
    </Link>
  );
}
