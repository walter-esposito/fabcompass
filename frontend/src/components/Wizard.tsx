import { useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Step } from "./Guided";

// Pagine a passi (2026-11-25, richiesta dell'utente, prima sulle idee «Dalle
// foto», poi su tutte le schede FDM / CNC / Laser): i passi stanno in alto,
// uno alla volta; si va avanti con «Avanti», si torna con «Indietro» o
// cliccando il passo. L'ultimo passo (anteprima e stampa / invio) mostra in
// cima «Cambia: …» per tornare ai passi prima senza perdersi.
// Tutti i passi restano montati (nascosti): file caricati, aiuto con l'IA e
// modelli facoltativi non ripartono da capo cambiando passo.

// «Cambia: la foto»: minuscola solo la prima lettera (non le sigle come «QR»)
function lower(s: string): string {
  return /^[A-Z][A-Z]/.test(s) ? s : s.charAt(0).toLowerCase() + s.slice(1);
}

export interface WizardStep {
  /** nome breve nella barra in alto (e nel titolo del riquadro) */
  title: string;
  content: ReactNode;
  /** se false «Avanti» è spento e i passi dopo non si possono aprire */
  canNext?: boolean;
  /** perché non si può andare avanti (accanto al bottone spento) */
  blockedHint?: string;
  /** immagine piccola nella barra (es. la foto scelta: resta in vista) */
  thumb?: string;
  /** spiegazione sotto il titolo del riquadro */
  help?: ReactNode;
  /** il contenuto ha già il suo riquadro numerato (es. «Stampalo»): niente cornice */
  bare?: boolean;
  /** passo largo, senza l'anteprima a destra (es. la mappa per scegliere la zona) */
  wide?: boolean;
  /** testo del bottone al posto di «Avanti» */
  nextLabel?: string;
  /** sotto «Avanti» (cose in più, es. stampe già fatte): «Avanti» resta in vista */
  after?: ReactNode;
}

export default function Wizard({
  steps,
  final,
  first = 1,
  header,
  aside,
  finishLabel,
  onFinal,
  onEnterFinal,
  changeNote,
  resetKey,
  goTo,
  onStep,
}: {
  steps: WizardStep[];
  /** ultimo passo: anteprima e stampa, oppure invio alla macchina */
  final: { title: string; content: ReactNode };
  /** numero del primo passo (2 se sopra c'è «Cosa vuoi fare») */
  first?: number;
  /** sopra la barra dei passi (es. la scelta dell'idea) */
  header?: ReactNode;
  /** a destra: anteprima che resta in vista */
  aside?: ReactNode;
  /** testo del bottone che porta all'ultimo passo la prima volta */
  finishLabel?: string;
  /** chiamato la prima volta che si arriva all'ultimo passo (es. crea il 3D) */
  onFinal?: () => void;
  /** chiamato ogni volta che si apre l'ultimo passo (anche tornandoci) */
  onEnterFinal?: () => void;
  /** frase in cima all'ultimo passo */
  changeNote?: string;
  /** cambia (es. nuova idea): si riparte dal primo passo */
  resetKey?: string | number;
  /** porta a un passo da fuori (indice; steps.length = ultimo passo) */
  goTo?: { step: number; seq: number };
  /** quale passo si vede (indice; steps.length = ultimo passo) */
  onStep?: (i: number) => void;
}) {
  const { t } = useTranslation();
  const [cur, setCur] = useState(0);
  const [reached, setReached] = useState(false);
  const top = useRef<HTMLDivElement>(null);
  const last = steps.length;

  useEffect(() => {
    setCur(0);
    setReached(false);
  }, [resetKey]);

  useEffect(() => {
    if (goTo) open(Math.max(0, Math.min(last, goTo.step)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [goTo?.seq]);

  // passo i apribile se tutti quelli prima permettono di andare avanti
  const okUpTo = (i: number) => steps.slice(0, i).every((s) => s.canNext !== false);
  const reachable = (i: number) => (i === last ? reached || okUpTo(last) : okUpTo(i));
  const shown = Math.min(cur, last);
  useEffect(() => {
    onStep?.(shown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown, resetKey]);
  const side = steps[shown]?.wide ? undefined : aside;

  function open(i: number) {
    if (i === last && !reached) {
      setReached(true);
      onFinal?.();
    } else if (i === last && cur !== last) {
      onEnterFinal?.();
    }
    setCur(i);
    // il passo nuovo comincia in cima: se la pagina era scesa, risale
    const el = top.current;
    if (el && el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: "start", behavior: "smooth" });
  }

  const labels = [...steps.map((s) => s.title), final.title];

  const nav = (i: number) => {
    const s = steps[i];
    const blocked = s.canNext === false;
    const toFinal = i === last - 1;
    return (
      <div className="wizard-nav">
        {i > 0 && (
          <button type="button" className="btn btn-ghost" onClick={() => open(i - 1)}>
            {t("Indietro")}
          </button>
        )}
        <button type="button" className="btn btn-primary" disabled={blocked} onClick={() => open(i + 1)}>
          {toFinal ? (reached ? t("Vai a: {{what}}", { what: lower(final.title) }) : finishLabel ?? t("Avanti")) : s.nextLabel ?? t("Avanti")}
        </button>
        {blocked && s.blockedHint && <span className="muted small">{s.blockedHint}</span>}
      </div>
    );
  };

  return (
    <div className="gen-wizard" ref={top}>
      {header}
      <ol className="wizard-steps">
        {labels.map((label, i) => (
          <li key={i}>
            <button
              type="button"
              className={
                i === shown
                  ? "wizard-step active"
                  : i < shown || (i === last && reached)
                    ? "wizard-step done"
                    : "wizard-step"
              }
              disabled={!reachable(i)}
              aria-current={i === shown ? "step" : undefined}
              onClick={() => open(i)}
            >
              <span className="guided-n">{first + i}</span> {label}
              {i < last && steps[i].thumb && <img className="wizard-step-thumb" src={steps[i].thumb} alt="" />}
            </button>
          </li>
        ))}
      </ol>
      <div className={side ? "gen-layout" : "wizard-body"}>
        <div className="gen-controls">
          {steps.map((s, i) => (
            <div key={i} style={i === shown ? undefined : { display: "none" }}>
              {s.bare ? (
                <>
                  {s.content}
                  {nav(i)}
                  {s.after}
                </>
              ) : (
                <Step n={first + i} title={s.title} help={s.help}>
                  {s.content}
                  {nav(i)}
                  {s.after}
                </Step>
              )}
            </div>
          ))}
          {shown === last && (
            <>
              <div className="panel wizard-change">
                <div className="muted small">
                  {changeNote ?? t("Se torni a un passo e cambi qualcosa, l'anteprima si aggiorna da sola.")}
                </div>
                <div className="wizard-nav">
                  {steps.map((s, i) => (
                    <button key={i} type="button" className="btn btn-ghost" onClick={() => open(i)}>
                      {t("Cambia: {{what}}", { what: lower(s.title) })}
                    </button>
                  ))}
                </div>
              </div>
              {final.content}
            </>
          )}
        </div>
        {side}
      </div>
    </div>
  );
}
