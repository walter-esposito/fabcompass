import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type GalvoState, type MetalMachine, type MetalWork } from "../../api/client";
import { RunPanel, baseName } from "../../components/Guided";
import type { Job } from "../../types";

// Mandare al laser un lavoro dei colori sul metallo o la prova del fuoco
// (2026-12-11, richiesta dell'utente: «invio diretto al B4, verificando
// prima quale testa è inserita»).
// - galvo JCZ (B4): collegamento USB, verifica della lente con un quadrato
//   di luce rossa da misurare, contorno, conferme, avvio. Il motore rifiuta
//   il laser senza lente verificata e senza tutte le conferme; finito il
//   lavoro torna "solo luce rossa". Mai provato sul B4 vero.
// - laser a diodo: un lavoro G-code come gli altri (RunPanel; pausa e stop
//   li fa l'utente).

const CHECK_LABELS: Record<string, string> = {
  occhiali: "Ho gli occhiali per la lunghezza d'onda di questo laser (anche chi è nella stanza)",
  coperchio: "Lo schermo di protezione è montato e nessuno ha le mani sotto la lente",
  fuoco: "Ho messo a fuoco sulla superficie del pezzo (doppia luce rossa o distanziale)",
  lente: "Ho verificato la lente con il quadrato di luce rossa",
  centrato: "Ho controllato con la luce rossa che il contorno stia dentro il pezzo",
  presente: "Resto vicino alla macchina per tutto il lavoro, pronto a premere Stop",
};

const LENSES = [70, 110, 150, 175, 200, 254, 300];

export default function MetalSend({ machine, work, n, title }: { machine: MetalMachine; work: MetalWork; n: number; title: string }) {
  if (machine.galvo && machine.direct === false) return <OwnSoftware machine={machine} n={n} title={title} />;
  return machine.galvo ? (
    <GalvoSend machine={machine} work={work} n={n} title={title} />
  ) : (
    <DiodeSend machine={machine} work={work} n={n} title={title} />
  );
}

// galvo con una scheda che FabCompass non comanda (BSL dei Monport UV):
// niente invio, si usa il programma della macchina
function OwnSoftware({ machine, n, title }: { machine: MetalMachine; n: number; title: string }) {
  const { t } = useTranslation();
  return (
    <div className="panel guided-step">
      <h3>
        <span className="guided-n">{n}</span> {title}
      </h3>
      <div className="status-warn">
        {t("{{m}} ha una scheda che FabCompass non comanda direttamente: il lavoro si avvia dal programma della macchina (per esempio BSLAppSimple o LightBurn).", { m: machine.name })}
      </div>
    </div>
  );
}

function DiodeSend({ machine, work, n, title }: { machine: MetalMachine; work: MetalWork; n: number; title: string }) {
  const { t } = useTranslation();
  const [job, setJob] = useState<Job | null>(null);
  const [gcode, setGcode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = JSON.stringify(work);
  useEffect(() => {
    setJob(null);
    setGcode("");
  }, [key]);

  async function prepare() {
    setBusy(true);
    setError("");
    try {
      const j = await api.metalColorJob(work);
      setJob(j);
      setGcode(await api.laserGcode(j.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const est = (job?.preview as { est_time_min?: number } | undefined)?.est_time_min;
  return (
    <>
      <div className="panel guided-step">
        <h3>
          <span className="guided-n">{n}</span> {title}
        </h3>
        <button className="btn btn-primary" disabled={busy} onClick={() => void prepare()}>
          {busy ? t("Preparo…") : t("Prepara il lavoro per {{m}}", { m: machine.name })}
        </button>
        {job && est !== undefined && <div className="muted small">{t("circa {{min}} min", { min: Math.max(1, Math.round(est)) })}</div>}
        {error && <div className="status-err">{error}</div>}
      </div>
      {job && (
        <RunPanel
          process="laser"
          machineId={machine.id}
          jobId={job.id}
          gcode={gcode}
          filename={`${baseName(job.name)}.nc`}
          checklist={[
            t("Occhiali di protezione per il laser blu (445-455 nm) per te e per chi è nella stanza"),
            t("Fuoco fatto sulla superficie del pezzo"),
            t("Pezzo fermo e piatto, aria accesa, niente di infiammabile vicino"),
          ]}
        />
      )}
    </>
  );
}

function GalvoSend({ machine, work, n, title }: { machine: MetalMachine; work: MetalWork; n: number; title: string }) {
  const { t } = useTranslation();
  const [st, setSt] = useState<GalvoState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [checks, setChecks] = useState<string[]>([]);
  const [measured, setMeasured] = useState("");
  const [lensOk, setLensOk] = useState(!!machine.lens?.lens_checked);
  const [lensMsg, setLensMsg] = useState("");
  const [suggest, setSuggest] = useState<number | null>(null);
  const timer = useRef<number | null>(null);
  const needed = Object.keys(CHECK_LABELS).filter((c) => !(work.what === "fuoco" && c === "fuoco"));

  async function refresh() {
    try {
      setSt(await api.galvoState(machine.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }
  useEffect(() => {
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [machine.id]);
  useEffect(() => {
    if (!st?.connected) return;
    timer.current = window.setInterval(() => void refresh(), 1000);
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [st?.connected, machine.id]);

  async function run(fn: () => Promise<GalvoState>) {
    setBusy(true);
    setError("");
    try {
      setSt(await fn());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function checkLens() {
    const v = Number(measured.replace(",", "."));
    setBusy(true);
    setError("");
    try {
      const r = await api.metalLensCheck(machine.id, v);
      setSt(r.state);
      setLensOk(r.ok);
      setSuggest(r.suggest);
      setLensMsg(
        r.ok
          ? t("Lente giusta: il quadrato misura {{m}} mm.", { m: v })
          : t("Il quadrato misura {{m}} mm invece di 50: nel profilo c'è una lente da {{l}} mm, ma sembra montata una da circa {{s}} mm.", {
              m: v,
              l: r.lens_mm,
              s: r.suggest ?? "?",
            }),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function useLens(mm: number) {
    setLensOk(false);
    setLensMsg(t("Ora uso la lente da {{l}} mm: ridisegna il quadrato e misuralo di nuovo.", { l: mm }));
    setSuggest(null);
    setMeasured("");
    await run(() => api.metalLensUse(machine.id, mm));
  }

  const job = st?.job;
  const running = job?.phase === "running";
  const drv = st?.driver;

  return (
    <div className="panel guided-step galvo">
      <h3>
        <span className="guided-n">{n}</span> {title}
      </h3>
      <div className="status-warn">
        {t("Invio diretto al {{m}}: provato solo con il laser simulato. La prima volta resta vicino alla macchina e prova su un ritaglio.", { m: machine.name })}
      </div>

      {!st?.connected && drv && drv.present && drv.ok === false && (
        <div className="status-warn">
          {t("La scheda del laser ha ancora il driver di EZCAD: va cambiato una volta con Zadig (WinUSB). Trovi i passi nella scheda «Cristallo».")}
        </div>
      )}
      {!st?.connected && drv && drv.present === false && (
        <div className="muted">{t("Collega il laser al PC con il cavo USB e accendilo, poi premi «Controlla di nuovo».")}</div>
      )}

      {st?.connected && (
        <div>
          {st.sim ? t("Collegato al laser simulato (prova senza macchina).") : t("Collegato. Scheda {{s}}.", { s: st.info?.serial ?? "" })}{" "}
          {st.fire ? t("Laser abilitato per il lavoro in corso.") : t("Solo luce rossa: il laser non può accendersi.")}
          {st.lens_mm ? " " + t("Lente: {{l}} mm.", { l: st.lens_mm }) : ""}
          {st.sim && st.sim_state && (
            <div className="muted small">
              {t("Simulazione: {{j}} movimenti degli specchi, {{f}} righe marcate.", { j: st.sim_state.jumps, f: st.sim_state.marked ?? 0 })}
            </div>
          )}
        </div>
      )}

      <div className="row-buttons">
        {!st?.connected ? (
          <>
            <button className="btn btn-primary" disabled={busy || !(drv?.ok ?? true)} onClick={() => void run(() => api.galvoConnect(machine.id, false))}>
              {t("Collega")}
            </button>{" "}
            <button className="btn btn-secondary" disabled={busy} onClick={() => void refresh()}>
              {t("Controlla di nuovo")}
            </button>{" "}
            <button className="btn btn-ghost" disabled={busy} onClick={() => void run(() => api.galvoConnect(machine.id, true))}>
              {t("Prova senza macchina")}
            </button>
          </>
        ) : (
          <>
            <button className="btn btn-danger" onClick={() => void run(() => api.galvoStop(machine.id))}>
              {t("Stop")}
            </button>{" "}
            <button className="btn btn-ghost" disabled={busy || running} onClick={() => void run(() => api.galvoDisconnect(machine.id))}>
              {t("Scollega")}
            </button>
          </>
        )}
      </div>

      {st?.connected && (
        <>
          <h4>{t("a. Che lente è montata?")}</h4>
          <p className="muted small">
            {t("La lente decide quanto è grande il campo e quanto vanno veloci le righe: se nel profilo c'è una lente diversa da quella montata, il disegno esce più grande o più piccolo e i colori cambiano. La luce rossa disegna un quadrato di 50 mm: appoggia un righello sul piano e misuralo.")}
          </p>
          <div className="guided-row">
            <button className="btn btn-secondary" disabled={busy || running} onClick={() => void run(() => api.metalLensSquare(machine.id))}>
              {t("Disegna il quadrato di 50 mm")}
            </button>
            <label>
              {t("Lato misurato (mm)")}
              <input value={measured} inputMode="decimal" onChange={(e) => setMeasured(e.target.value)} />
            </label>
            <button className="btn btn-primary" disabled={busy || !measured} onClick={() => void checkLens()}>
              {t("Controlla")}
            </button>
          </div>
          {lensMsg && <div className={lensOk ? "status-ok" : "status-warn"}>{lensMsg}</div>}
          {suggest && (
            <div className="guided-row">
              <span className="small">{t("Che lente c'è? (è scritta sul barilotto, per esempio F=150)")}</span>
              {LENSES.map((l) => (
                <button
                  key={l}
                  className={Math.abs(l - suggest) <= 15 ? "btn btn-primary" : "btn btn-ghost"}
                  disabled={busy}
                  onClick={() => void useLens(l)}
                >
                  {l} mm
                </button>
              ))}
            </div>
          )}
          {!lensMsg && lensOk && machine.lens?.lens_checked && (
            <div className="muted small">{t("Lente verificata il {{d}}. Se l'hai cambiata, rifai il quadrato.", { d: machine.lens.lens_checked })}</div>
          )}

          <h4>{t("b. Dove cadrà il lavoro")}</h4>
          <button
            className="btn btn-secondary"
            disabled={busy || running}
            onClick={() => void run(() => api.metalGalvoFrame(work))}
          >
            {st.tracing ? t("Luce rossa accesa") : t("Mostra il contorno con la luce rossa")}
          </button>
          <div className="muted small">{t("Il lavoro è centrato nella lente: sposta il pezzo finché il rettangolo sta tutto dentro, lontano dai bordi.")}</div>

          <h4>{t("c. Avvia")}</h4>
          {needed.map((c) => (
            <label key={c} className="check">
              <input
                type="checkbox"
                checked={checks.includes(c)}
                onChange={(e) => setChecks((cur) => (e.target.checked ? [...cur, c] : cur.filter((x) => x !== c)))}
              />{" "}
              {t(CHECK_LABELS[c])}
            </label>
          ))}
          <button
            className="btn btn-primary"
            disabled={busy || running || !lensOk || needed.some((c) => !checks.includes(c))}
            title={lensOk ? undefined : t("Prima verifica la lente con il quadrato di luce rossa.")}
            onClick={() => void run(() => api.metalGalvoStart({ ...work, confirmations: checks, sim: !!st.sim }))}
          >
            {t("Avvia il laser")}
          </button>
        </>
      )}

      {job && job.phase !== "idle" && job.kind === "colori" && (
        <div className={job.phase === "error" ? "status-err" : "status-warn"}>
          {running &&
            t("In corso: «{{c}}» ({{l}} di {{L}}), {{d}} righe su {{n}}.", {
              c: job.current ?? "",
              l: (job.layer ?? 0) + 1,
              L: job.layers ?? 1,
              d: job.done ?? 0,
              n: job.points ?? 0,
            })}
          {job.phase === "done" && t("Lavoro finito. Il collegamento è tornato solo luce rossa.")}
          {job.phase === "stopped" && t("Lavoro fermato.")}
          {job.phase === "error" && t("Lavoro interrotto: {{e}}", { e: job.error ?? "" })}
        </div>
      )}
      {error && <div className="status-err">{error}</div>}
    </div>
  );
}
