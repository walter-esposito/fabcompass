import { useEffect, useRef, useState } from "react";
import { ask } from "../ask";
import { useTranslation } from "react-i18next";
import { api, type OptionalModel } from "../api/client";

// Funzioni facoltative con un modello grande (2026-11-23): niente download
// finché l'utente non lo chiede; barra di avanzamento; si può togliere.

export default function OptionalModelGate({ id, onReady, title, text }: { id: string; onReady: (ready: boolean) => void; title?: string; text?: (mb: number) => string }) {
  const { t } = useTranslation();
  const [st, setSt] = useState<OptionalModel | null>(null);
  const [err, setErr] = useState("");
  const timer = useRef<number | null>(null);

  async function refresh() {
    try {
      const s = await api.optionalModel(id);
      setSt(s);
      onReady(s.ready);
      if (s.running) timer.current = window.setTimeout(() => void refresh(), 1000);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => {
    void refresh();
    return () => {
      if (timer.current) window.clearTimeout(timer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  async function start() {
    setErr("");
    try {
      setSt(await api.optionalModelDownload(id));
      timer.current = window.setTimeout(() => void refresh(), 800);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  async function remove() {
    if (!(await ask(text ? t("Li tolgo? Per usare di nuovo questa funzione andranno riscaricati.") : t("Tolgo il modello? Libera {{mb}} MB; per usare di nuovo questa funzione andrà riscaricato.", { mb: st?.mb ?? 0 })))) return;
    try {
      const s = await api.optionalModelRemove(id);
      setSt(s);
      onReady(false);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  if (!st) return err ? <div className="status-err">{err}</div> : null;
  if (st.ready) {
    return (
      <div className="muted small optional-model-ok">
        {text ? t("Programmi installati sul PC.") : t("Modello installato sul tuo PC.")}{" "}
        <button type="button" className="link-btn" onClick={() => void remove()}>
          {t("Toglilo (libera {{mb}} MB)", { mb: st.mb })}
        </button>
      </div>
    );
  }
  const pct = st.total ? Math.round((100 * st.done) / st.total) : 0;
  return (
    <div className="optional-model">
      <div className="optional-model-title">{title ?? t("Funzione facoltativa e sperimentale")}</div>
      <p className="small">
        {text ? text(st.mb) : t("Serve un modello di intelligenza artificiale da {{mb}} MB (licenza {{license}}), scaricato una volta sola. Poi gira sul tuo PC: la foto non esce di casa. Se non ti interessa, puoi ignorare questa idea.", { mb: st.mb, license: st.license })}
      </p>
      {st.blocked ? (
        <div className="status-err">{t(st.blocked)}</div>
      ) : st.running ? (
        <>
          <div className="optional-model-bar">
            <div style={{ width: pct + "%" }} />
          </div>
          <div className="muted small">
            {t("Scarico… {{done}} di {{total}} MB", { done: Math.round(st.done / 1e6), total: st.mb })}
          </div>
        </>
      ) : (
        <button type="button" className="btn btn-primary" onClick={() => void start()}>
          {text ? t("Scarica ({{mb}} MB)", { mb: st.mb }) : t("Scarica il modello ({{mb}} MB)", { mb: st.mb })}
        </button>
      )}
      {(st.error || err) && (
        <div className="status-err small">
          {t("Download non riuscito: controlla la connessione e riprova.")} <span className="muted">({st.error || err})</span>
        </div>
      )}
    </div>
  );
}
