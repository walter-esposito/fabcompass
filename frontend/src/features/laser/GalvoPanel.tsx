import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type CrystalParams, type GalvoState } from "../../api/client";

// Collegamento diretto ai laser galvo con scheda JCZ / EZCAD2 (2026-12-06):
// niente EZCAD o LightBurn. Engine: services/laser/galvo (protocollo dal
// driver balormk di MeerK40t, MIT). Di serie il collegamento è "solo luce
// rossa": il motore rifiuta ogni comando laser finché non parte un lavoro
// cristallo con tutte le conferme (e solo con laser verdi o UV).

const CHECKS: { id: string; label: string }[] = [
  { id: "occhiali", label: "Ho gli occhiali per la lunghezza d'onda di questo laser (anche chi è nella stanza)" },
  { id: "coperchio", label: "Il coperchio di protezione è chiuso e nessuno ha le mani sotto la lente" },
  { id: "fuoco", label: "Ho messo a fuoco sulla faccia superiore del blocco" },
  { id: "centrato", label: "Ho controllato con la luce rossa che il contorno stia dentro il blocco" },
  { id: "presente", label: "Resto vicino alla macchina per tutto il lavoro, pronto a premere Stop" },
];

export default function GalvoPanel({
  machineId,
  bounds,
  params,
  canEngrave,
  blocked,
}: {
  machineId: string;
  bounds: { x0: number; y0: number; x1: number; y1: number } | null;
  params: CrystalParams | null;
  canEngrave: boolean;
  blocked: string[];
}) {
  const { t } = useTranslation();
  const [st, setSt] = useState<GalvoState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [checks, setChecks] = useState<string[]>([]);
  const [power, setPower] = useState("60");
  const [dwell, setDwell] = useState("80");
  const [freq, setFreq] = useState("30");
  const timer = useRef<number | null>(null);

  async function refresh() {
    try {
      setSt(await api.galvoState(machineId));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => {
    setSt(null);
    setChecks([]);
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [machineId]);

  // aggiornamento continuo mentre è collegato
  useEffect(() => {
    if (!st?.connected) return;
    timer.current = window.setInterval(() => void refresh(), 1000);
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [st?.connected, machineId]);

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

  const drv = st?.driver;
  const job = st?.job;
  const running = job?.phase === "running";

  return (
    <div className="panel guided-step galvo">
      <h3>
        <span className="guided-n">4</span> {t("Collega il laser (senza EZCAD)")}
      </h3>

      {!st?.connected && drv && drv.present === false && (
        <div className="muted">{t("Collega il laser al PC con il cavo USB e accendilo, poi premi «Controlla di nuovo».")}</div>
      )}
      {!st?.connected && drv && drv.present && drv.ok === false && (
        <div className="status-warn">
          <div>
            {t("Ho trovato la scheda del laser, ma ha il driver di EZCAD ({{d}}): FabCompass parla con la scheda solo con il driver WinUSB. Si cambia una volta, così:", {
              d: drv.driver ?? "?",
            })}
          </div>
          <ol>
            <li>{t("Scarica Zadig da zadig.akeo.ie (è gratuito; è il programma che si usa anche per LightBurn e MeerK40t).")}</li>
            <li>{t("Apri Zadig e scegli Options → List All Devices.")}</li>
            <li>{t("Nell'elenco scegli la scheda del laser: è quella con USB ID 9588 9899 (spesso si chiama USBLMCV2 o «LMC»).")}</li>
            <li>{t("A destra della freccia scegli WinUSB e premi «Replace Driver». Aspetta la fine.")}</li>
            <li>{t("Torna qui e premi «Controlla di nuovo», poi «Collega».")}</li>
          </ol>
          <details>
            <summary>{t("Per tornare a usare EZCAD")}</summary>
            <ol>
              <li>{t("Apri Gestione dispositivi di Windows, tasto destro sulla scheda del laser → Disinstalla dispositivo, e spunta «Tenta di rimuovere il driver».")}</li>
              <li>{t("Scollega e ricollega il cavo USB: Windows rimette il driver di EZCAD. Se non lo fa, installalo dalla cartella «Driver» di EZCAD.")}</li>
            </ol>
            <div className="muted small">{t("Mentre c'è il driver WinUSB, EZCAD non vede il laser; con il driver di EZCAD, FabCompass non lo vede.")}</div>
          </details>
        </div>
      )}
      {!st?.connected && drv && drv.present && drv.ok && (
        <div className="muted">{t("Scheda trovata con il driver giusto ({{d}}): premi «Collega».", { d: drv.driver ?? "" })}</div>
      )}

      {st?.connected ? (
        <div>
          <div>
            {st.sim
              ? t("Collegato al laser simulato (prova senza macchina).")
              : t("Collegato. Scheda {{s}}.", { s: st.info?.serial ?? "" })}{" "}
            {st.fire ? t("Laser abilitato per il lavoro in corso.") : t("Solo luce rossa: il laser non può accendersi.")}
          </div>
          {st.sim && st.sim_state && (
            <div className="muted small">
              {t("Simulazione: {{j}} movimenti degli specchi, {{f}} puntini laser.", { j: st.sim_state.jumps, f: st.sim_state.fired })}
            </div>
          )}
        </div>
      ) : null}

      <div className="row-buttons">
        {!st?.connected && (
          <>
            <button className="btn btn-primary" disabled={busy || !(drv?.ok ?? true)} onClick={() => void run(() => api.galvoConnect(machineId, false))}>
              {t("Collega")}
            </button>{" "}
            <button className="btn btn-secondary" disabled={busy} onClick={() => void refresh()}>
              {t("Controlla di nuovo")}
            </button>{" "}
            <button className="btn btn-ghost" disabled={busy} onClick={() => void run(() => api.galvoConnect(machineId, true))}>
              {t("Prova senza macchina")}
            </button>
          </>
        )}
        {st?.connected && (
          <>
            <button
              className="btn btn-secondary"
              disabled={busy || !bounds || running}
              title={bounds ? undefined : t("Fai prima l'anteprima: la luce rossa mostra dove cadranno i puntini.")}
              onClick={() => bounds && void run(() => api.galvoFrame(machineId, { ...bounds, seconds: 30 }))}
            >
              {st.tracing ? t("Luce rossa accesa (30 s)") : t("Mostra il contorno con la luce rossa")}
            </button>{" "}
            <button className="btn btn-danger" onClick={() => void run(() => api.galvoStop(machineId))}>
              {t("Stop")}
            </button>{" "}
            <button className="btn btn-ghost" disabled={busy || running} onClick={() => void run(() => api.galvoDisconnect(machineId))}>
              {t("Scollega")}
            </button>
          </>
        )}
      </div>
      {st?.connected && (
        <div className="muted small">{t("La luce rossa ripassa il contorno: sposta il blocco finché il rettangolo sta tutto dentro la faccia, lontano dai bordi.")}</div>
      )}

      {job && job.phase !== "idle" && (
        <div className={job.phase === "error" ? "status-err" : "status-warn"}>
          {job.phase === "running" &&
            t("Incisione: piano {{l}} di {{L}}, {{d}} puntini su {{n}}.", { l: (job.layer ?? 0) + 1, L: job.layers ?? 1, d: job.done ?? 0, n: job.points ?? 0 })}
          {job.phase === "done" && t("Lavoro finito.")}
          {job.phase === "stopped" && t("Lavoro fermato.")}
          {job.phase === "error" && t("Lavoro interrotto: {{e}}", { e: job.error ?? "" })}
        </div>
      )}

      {st?.connected && (
        <details className="crystal-engrave">
          <summary>{t("Incidi il cristallo")}</summary>
          {!canEngrave ? (
            <div className="error small">
              {blocked.length > 0 ? blocked.map((b, i) => <div key={i}>{t(b)}</div>) : t("Fai prima l'anteprima.")}
            </div>
          ) : (
            <>
              <div className="row">
                <label>
                  {t("Potenza (%)")}
                  <input value={power} inputMode="decimal" onChange={(e) => setPower(e.target.value)} />
                </label>
                <label>
                  {t("Durata del puntino (µs)")}
                  <input value={dwell} inputMode="numeric" onChange={(e) => setDwell(e.target.value)} />
                </label>
                <label>
                  {t("Frequenza (kHz)")}
                  <input value={freq} inputMode="decimal" onChange={(e) => setFreq(e.target.value)} />
                </label>
              </div>
              <div className="muted small">{t("Prima volta? Prova su un blocco di scarto con una foto piccola: se i puntini sono deboli aumenta la durata, se il vetro si crepa abbassa la potenza.")}</div>
              {CHECKS.map((c) => (
                <label key={c.id} className="check">
                  <input
                    type="checkbox"
                    checked={checks.includes(c.id)}
                    onChange={(e) => setChecks((cur) => (e.target.checked ? [...cur, c.id] : cur.filter((x) => x !== c.id)))}
                  />{" "}
                  {t(c.label)}
                </label>
              ))}
              <button
                className="btn btn-primary"
                disabled={busy || running || !params || checks.length < CHECKS.length}
                onClick={() =>
                  params &&
                  void run(() =>
                    api.galvoCrystalStart(machineId, {
                      ...params,
                      power: Number(power.replace(",", ".")),
                      dwell_us: Math.round(Number(dwell)),
                      freq_khz: Number(freq.replace(",", ".")),
                      confirmations: checks,
                      sim: !!st?.sim,
                    }),
                  )
                }
              >
                {t("Avvia l'incisione")}
              </button>
            </>
          )}
        </details>
      )}
      {error && <div className="status-err">{error}</div>}
    </div>
  );
}
