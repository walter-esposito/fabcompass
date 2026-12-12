import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type CncMachineStatus } from "../../api/client";
import Wizard from "../../components/Wizard";
import { readinessChanged } from "../../components/Readiness";

// Primi movimenti guidati con la Z1 (2026-11-25, richiesta dell'utente: chi
// non ha mai usato una CNC fa i primi movimenti accompagnato). Passi:
// controlli prima di muovere, la luce (prova che FabCompass parla con la
// macchina), alza la fresa, X e Y a passi grandi e lenti, Z giu' solo nella
// parte alta della corsa, ritorno all'origine. Usa gli stessi comandi della
// scheda (jog limitato alla corsa, G53 Z-2, home): niente di nuovo sulla
// macchina, cambia solo la guida.

const DONE_KEY = "orcaforge.cnc.firstMoves.done";
const STEP = 10; // mm per pressione: movimenti ben visibili
const FEED = 300; // velocita' "Lenta" della scheda
// Z: si scende al massimo fino a 30 mm sotto l'origine (coordinate macchina:
// home ~ -1, corsa fino a -102): lontano dal piano e dai morsetti.
const Z_FLOOR = -31;

export function firstMovesDone(): boolean {
  try {
    return window.localStorage.getItem(DONE_KEY) === "1";
  } catch {
    return false;
  }
}

type Axis = "x" | "y" | "z";

export default function FirstMoves({
  machineId,
  status,
  busy,
  run,
}: {
  machineId: string;
  status: CncMachineStatus | null;
  busy: boolean;
  run: (fn: () => Promise<unknown>) => void;
}) {
  const { t } = useTranslation();
  const [checks, setChecks] = useState<boolean[]>([false, false, false, false]);
  const [lightTried, setLightTried] = useState(false);
  const [raised, setRaised] = useState(false);
  const [moved, setMoved] = useState<Set<string>>(new Set());
  const [zMoves, setZMoves] = useState(0);
  const [homed, setHomed] = useState(false);

  const stateLc = (status?.state ?? "").toLowerCase();
  const ready = stateLc === "idle" && !busy;
  const mz = status?.mpos?.[2];
  const light = !!status?.outputs?.light;

  function jog(axis: Axis, dir: 1 | -1) {
    run(() => api.cncMachineJog(machineId, { [axis]: dir * STEP, feed: FEED }));
    if (axis === "z") setZMoves((n) => n + 1);
    else setMoved((s) => new Set(s).add(`${axis}${dir}`));
  }

  const fmt = (v: number | undefined) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(1) : "–");
  const pos = (
    <div className="first-moves-pos">
      {(["X", "Y", "Z"] as const).map((a, i) => (
        <span key={a}>
          <b>{a}</b> {fmt(status?.mpos?.[i])}
        </span>
      ))}
      <span className="muted small">{t("mm, posizione macchina")}</span>
    </div>
  );
  const waitHint = !ready && (
    <div className="muted small">
      {stateLc === "alarm"
        ? t("La macchina è in allarme: in alto premi «Sblocca dopo l'allarme» e poi «Vai all'origine macchina».")
        : t("Aspetta che la macchina sia ferma e pronta: i pulsanti si accendono da soli.")}
    </div>
  );
  const CHECKS = [
    t("La Z1 è accesa, all'accensione è andata all'origine da sola e la luce di stato sul mandrino è blu fissa (ferma, pronta)."),
    t("Il pulsante di arresto di emergenza è collegato dietro e sbloccato (si sblocca girandolo in senso orario). Anche il Pulsante Principale della macchina ferma tutto."),
    t("Sotto la fresa non c'è niente: niente pezzi, morsetti alti, attrezzi o mani nell'area di lavoro."),
    t("Ho gli occhiali di protezione e resto vicino alla macchina, con la mano pronta su STOP."),
  ];

  return (
    <Wizard
      steps={[
        {
          title: t("Prima di muovere"),
          help: t("Cinque minuti per imparare a muovere la macchina senza rischi: la fresa resta ferma (non gira) e non tocca niente."),
          canNext: checks.every(Boolean),
          blockedHint: t("Spunta tutte le voci."),
          content: (
            <div className="first-moves-checks">
              {CHECKS.map((c, i) => (
                <label key={i} className="check">
                  <input
                    type="checkbox"
                    checked={checks[i]}
                    onChange={(e) => setChecks((cur) => cur.map((v, j) => (j === i ? e.target.checked : v)))}
                  />{" "}
                  {c}
                </label>
              ))}
            </div>
          ),
        },
        {
          title: t("La luce"),
          help: t("Il primo comando non muove niente: accendi e spegni la luce di lavoro. Se la luce risponde, FabCompass sta parlando con la tua Z1."),
          canNext: lightTried,
          blockedHint: t("Prova prima la luce."),
          content: (
            <>
              <button
                type="button"
                className={"btn " + (light ? "btn-primary" : "btn-secondary")}
                disabled={busy}
                onClick={() => {
                  setLightTried(true);
                  run(() => api.cncMachineOutput(machineId, "light", !light));
                }}
              >
                {light ? t("Luce accesa: spegnila") : t("Accendi la luce")}
              </button>
              {lightTried && <div className="status-ok small">{t("Bene: la macchina risponde. Si va avanti.")}</div>}
            </>
          ),
        },
        {
          title: t("Alza la fresa"),
          help: t("Prima di ogni spostamento la fresa sta in alto: così passa sopra a pezzi e morsetti. «Alza la fresa» la porta quasi in cima."),
          canNext: raised,
          blockedHint: t("Premi «Alza la fresa»."),
          content: (
            <>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={!ready}
                onClick={() => {
                  setRaised(true);
                  run(() => api.cncMachineSafeZ(machineId));
                }}
              >
                {t("Alza la fresa")}
              </button>
              {waitHint}
              {pos}
              <div className="muted small">
                {t("Questi numeri sono la posizione della macchina: all'origine valgono circa 0, e scendono (diventano negativi) man mano che la fresa si allontana dall'origine.")}
              </div>
            </>
          ),
        },
        {
          title: t("Avanti e indietro (X e Y)"),
          help: t("Ogni pressione sposta la fresa di 10 mm, piano. Guarda la macchina mentre premi: X+ porta la fresa verso destra, Y+ verso il retro (rispetto al piano)."),
          canNext: moved.size >= 2,
          blockedHint: t("Prova almeno due direzioni."),
          content: (
            <>
              <div className="cnc-jog-xy first-moves-pad">
                <span />
                <button className="btn btn-secondary" disabled={!ready} onClick={() => jog("y", 1)}>Y+</button>
                <span />
                <button className="btn btn-secondary" disabled={!ready} onClick={() => jog("x", -1)}>X−</button>
                <span className="cnc-jog-center muted small">10 mm</span>
                <button className="btn btn-secondary" disabled={!ready} onClick={() => jog("x", 1)}>X+</button>
                <span />
                <button className="btn btn-secondary" disabled={!ready} onClick={() => jog("y", -1)}>Y−</button>
                <span />
              </div>
              {waitHint}
              {pos}
              <div className="muted small">
                {t("Vicino ai bordi la fresa si ferma da sola al limite della corsa: non va in allarme. Se qualcosa non ti piace premi STOP in alto.")}
              </div>
            </>
          ),
        },
        {
          title: t("Su e giù (Z)"),
          help: t("Z− fa scendere la fresa verso il piano, Z+ la fa salire. Qui puoi scendere solo nella parte alta (fino a 30 mm), lontano dal piano."),
          canNext: zMoves >= 2,
          blockedHint: t("Scendi e risali almeno una volta."),
          content: (
            <>
              <div className="cnc-jog-z first-moves-z">
                <button className="btn btn-secondary" disabled={!ready} onClick={() => jog("z", 1)}>
                  {t("Z+ (su)")}
                </button>
                <button
                  className="btn btn-secondary"
                  disabled={!ready || mz === undefined || mz - STEP < Z_FLOOR}
                  onClick={() => jog("z", -1)}
                >
                  {t("Z− (giù)")}
                </button>
              </div>
              {waitHint}
              {pos}
              {mz !== undefined && mz - STEP < Z_FLOOR && (
                <div className="muted small">{t("Per la prova basta così: risali con Z+.")}</div>
              )}
              <div className="muted small">
                {t("Quando lavorerai davvero, vicino al pezzo userai passi piccoli (1 o 0,1 mm) nel riquadro «Sposta la fresa». Per lo zero Z sul pezzo c'è la sonda: la trovi qui sotto.")}
              </div>
            </>
          ),
        },
      ]}
      finishLabel={t("Ultimo passo")}
      final={{
        title: t("Torna all'origine"),
        content: (
          <div className="panel">
            <p>
              {t("«Vai all'origine» riporta la macchina al punto di partenza: alza la fresa e cerca i finecorsa, come all'accensione. Va fatto anche dopo uno STOP o un allarme.")}
            </p>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!ready}
              onClick={() => {
                setHomed(true);
                run(() => api.cncMachineHome(machineId));
                try {
                  window.localStorage.setItem(DONE_KEY, "1");
                } catch {
                  /* niente memoria del browser */
                }
                // controlli prima dell'uso: prime mosse fatte su questa macchina
                void api.readinessMark(machineId, "prime_mosse", true).then(readinessChanged).catch(() => undefined);
              }}
            >
              {t("Vai all'origine")}
            </button>
            {waitHint}
            {homed && (
              <div className="status-ok">
                {t("Fatto! Hai mosso la Z1 in tutte le direzioni. Prossimo passo: la sonda, per trovare lo zero del pezzo (riquadro «La sonda della Z1»).")}
              </div>
            )}
          </div>
        ),
      }}
    />
  );
}
