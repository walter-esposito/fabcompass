import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type SetupStatus } from "../../api/client";
import { ON_THIS_PC } from "../../desktopLinks";
import ClaudeInstall from "./ClaudeInstall";
import "./guida.css";

// Guida al primo avvio (beta con installatore, 2026-11-30).
// Si apre da sola la prima volta (chiave in localStorage) e si riapre
// dalla Guida con l'evento "orcaforge:setup". Tre passi: avvisi di Windows
// (SmartScreen, firewall), programmi esterni (OrcaSlicer, OpenSCAD,
// Claude Code) con il controllo di cosa c'e', poi da dove partire.

const KEY = "orcaforge.setup.v1";
export const OPEN_SETUP_EVENT = "orcaforge:setup";

function seen(): boolean {
  try {
    // dal telefono i controlli del PC non servono
    return !ON_THIS_PC || window.localStorage.getItem(KEY) === "done";
  } catch {
    return true; // senza storage non la riproponiamo a ogni pagina
  }
}

function markSeen() {
  try {
    window.localStorage.setItem(KEY, "done");
  } catch {
    /* niente */
  }
}

export function openSetup() {
  window.dispatchEvent(new Event(OPEN_SETUP_EVENT));
}

type Tool = {
  name: string;
  need: string;
  path: string | null;
  url: string;
  how: string;
  extra?: string;
};

export default function FirstRun() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState(1);
  const [st, setSt] = useState<SetupStatus | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const check = useCallback(async () => {
    setBusy(true);
    try {
      setSt(await api.setup());
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    if (!seen()) setOpen(true);
    const onOpen = () => {
      setStep(1);
      setOpen(true);
      void check(); // anche se era gia' aperta: ricontrolla
    };
    window.addEventListener(OPEN_SETUP_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_SETUP_EVENT, onOpen);
  }, [check]);

  useEffect(() => {
    if (open) void check();
  }, [open, check]);

  function close() {
    markSeen();
    setOpen(false);
  }

  if (!open) return null;

  const mac = st ? st.platform === "darwin" : /Mac/.test(navigator.userAgent);
  const tools: Tool[] = st
    ? [
        {
          name: "OrcaSlicer",
          need: "Serve per la stampa 3D (gratuito). Per CNC e laser non serve.",
          path: st.orcaslicer,
          url: st.orcaslicer_url,
          how: mac
            ? "Scarica il file per Mac (.dmg), aprilo e trascina OrcaSlicer nella cartella Applicazioni. Poi aprilo una volta."
            : "Scarica il file che finisce con «Windows_Installer» (.exe), installalo lasciando la cartella proposta.",
        },
        {
          name: "OpenSCAD",
          need: "Facoltativo (gratuito): per i modelli con le misure modificabili e per far disegnare i pezzi all'IA.",
          path: st.openscad,
          url: st.openscad_url,
          how: mac
            ? "Scarica la versione per macOS e trascina OpenSCAD nella cartella Applicazioni. Poi aprilo una volta."
            : "Scarica la versione per Windows (Installer) e installala lasciando la cartella proposta.",
        },
        {
          name: "Claude Code",
          need: "Facoltativo: descrivi a parole il pezzo o il disegno e Claude lo prepara. Richiede un abbonamento Claude a pagamento (Pro o superiore). In alternativa, gratis: un'IA sul tuo PC con Ollama o LM Studio, da scegliere nella chat.",
          path: st.claude,
          url: st.claude_url,
          how: "",
          extra: st.claude && !st.claude_logged_in ? "Installato, ma manca l'accesso: lo fai la prima volta che lo usi da «Descrivilo e lo disegna l'IA»." : undefined,
        },
      ]
    : [];

  return (
    <div className="intent-modal-back" onClick={close}>
      <div
        className="intent-modal firstrun"
        role="dialog"
        aria-modal="true"
        aria-labelledby="firstrun-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="firstrun-head">
          <span className="overline">
            {t("Primo avvio")} · {step}/3
          </span>
          <button type="button" className="link-btn" onClick={close}>
            {t("Chiudi")}
          </button>
        </div>

        {step === 1 && (
          <>
            <h2 id="firstrun-title">{t("Benvenuto in FabCompass")}</h2>
            <p>
              {t("Un solo programma per CNC, laser e stampanti 3D, guidato passo passo. È gratis, per sempre. In tre passi controlliamo che sul PC ci sia tutto.")}
            </p>
            {mac ? (
              <>
                <div className="firstrun-note">
                  <strong>{t("Il Mac non voleva aprire FabCompass?")}</strong>
                  <p>
                    {t("È normale per i programmi senza la firma a pagamento di Apple. FabCompass è open source: il codice è pubblico. Per aprirlo avevi premuto «Apri comunque» in Impostazioni di Sistema → Privacy e sicurezza.")}
                  </p>
                </div>
                <div className="firstrun-note">
                  <strong>{t("Il Mac chiede il permesso per la rete locale?")}</strong>
                  <p>
                    {t("Rispondi «Consenti»: serve a trovare e controllare le stampanti e il laser in rete. Se avevi detto di no, lo cambi in Impostazioni di Sistema → Privacy e sicurezza → Rete locale.")}
                  </p>
                </div>
              </>
            ) : (
              <>
                <div className="firstrun-note">
                  <strong>{t("Windows ha mostrato «PC protetto da Windows»?")}</strong>
                  <p>
                    {t("È normale per i programmi nuovi che non hanno ancora una firma digitale a pagamento. FabCompass è open source: il codice è pubblico. Per installarlo avevi premuto «Ulteriori informazioni» e poi «Esegui comunque».")}
                  </p>
                </div>
                <div className="firstrun-note">
                  <strong>{t("Windows chiede il permesso per la rete?")}</strong>
                  <p>
                    {t("Rispondi «Consenti» sulle reti private (quella di casa): serve a trovare e controllare le stampanti e il laser in rete. FabCompass non è raggiungibile da altri computer, a meno che tu apra l'accesso dal telefono in «Server e telefono».")}
                  </p>
                </div>
              </>
            )}
          </>
        )}

        {step === 2 && (
          <>
            <h2 id="firstrun-title">{t("I programmi che servono")}</h2>
            <p className="muted">
              {t("Per la CNC e il laser FabCompass fa tutto da solo. Per alcune cose usa programmi gratuiti già pronti: installali dal loro sito e premi «Controlla di nuovo».")}
            </p>
            {err && <div className="hint-warn small">{t("Non riesco a controllare:")} {err}</div>}
            {!st && !err && <p className="muted">{t("Controllo…")}</p>}
            <ul className="firstrun-tools">
              {tools.map((x) => (
                <li key={x.name} className={x.path ? "ok" : "missing"}>
                  <div className="firstrun-tool-head">
                    <span className={x.path ? "badge badge-ok" : "badge badge-warn"}>
                      {x.path ? t("Pronto") : t("Manca")}
                    </span>
                    <strong>{x.name}</strong>
                  </div>
                  <div className="muted small">{t(x.need)}</div>
                  {x.extra && <div className="hint-warn small">{t(x.extra)}</div>}
                  {x.name === "Claude Code" && st && (
                    <ClaudeInstall platform={st.platform} claude={Boolean(st.claude)} bash={Boolean(st.bash)} />
                  )}
                  {!x.path && x.how && (
                    <div className="small">
                      <a href={x.url} target="_blank" rel="noreferrer">
                        {t("Scarica {{name}}", { name: x.name })} ↗
                      </a>{" "}
                      — {t(x.how)}
                    </div>
                  )}
                </li>
              ))}
            </ul>
            <button type="button" className="btn btn-secondary" onClick={() => void check()} disabled={busy}>
              {busy ? t("Controllo…") : t("Controlla di nuovo")}
            </button>
          </>
        )}

        {step === 3 && (
          <>
            <h2 id="firstrun-title">{t("Da dove partire")}</h2>
            <ul className="firstrun-go">
              <li>
                <Link to="/profiles" onClick={close}>
                  {t("Aggiungi le tue macchine")} →
                </Link>
                <div className="muted small">
                  {t("Scegli dall'elenco la tua CNC, il tuo laser o la tua stampante: le impostazioni sono già pronte.")}
                </div>
              </li>
              <li>
                <Link to="/accademia" onClick={close}>
                  {t("Prima volta con una macchina? L'Accademia")} →
                </Link>
                <div className="muted small">
                  {t("Piccoli progetti di prova con spiegazioni, un passo alla volta.")}
                </div>
              </li>
              <li>
                <Link to="/guida" onClick={close}>
                  {t("La Guida rapida")} →
                </Link>
                <div className="muted small">
                  {t("Idee pronte, regole d'oro e collegamento delle stampanti. Da lì puoi riaprire questa finestra.")}
                </div>
              </li>
            </ul>
          </>
        )}

        <div className="firstrun-foot">
          {step > 1 ? (
            <button type="button" className="btn btn-secondary" onClick={() => setStep(step - 1)}>
              ← {t("Indietro")}
            </button>
          ) : (
            <span />
          )}
          {step < 3 ? (
            <button type="button" className="btn btn-primary" onClick={() => setStep(step + 1)}>
              {t("Avanti")} →
            </button>
          ) : (
            <button type="button" className="btn btn-primary" onClick={close}>
              {t("Ho finito")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
