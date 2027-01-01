import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type WatchInfo } from "../../api/client";

// Controllo errori con la fotocamera (2026-11-21): la rete di Obico guarda
// la stampa sul PC e avvisa (o mette in pausa) se vede "spaghetti" o un
// pezzo staccato. Il modello si scarica una volta, su richiesta.

export default function WatchPanel({ machineId }: { machineId: string }) {
  const { t } = useTranslation();
  const [info, setInfo] = useState<WatchInfo | null>(null);
  const [interval, setIntervalS] = useState(30);
  const [autoPause, setAutoPause] = useState(false);
  const [err, setErr] = useState("");

  const load = useCallback(() => {
    api
      .watch(machineId)
      .then(setInfo)
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, [machineId]);

  useEffect(() => {
    load();
    const id = window.setInterval(load, 3000);
    return () => window.clearInterval(id);
  }, [load]);

  async function start() {
    setErr("");
    try {
      await api.watchStart(machineId, interval, autoPause);
      load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  const model = info?.model;
  const w = info?.watch;
  if (!info) return null;
  return (
    <div className="watch">
      {!model?.ready ? (
        <>
          <p className="small">
            {t("FabCompass può guardare la stampa con la fotocamera e avvisarti se vede «spaghetti» o un pezzo staccato. Usa la rete neurale del progetto libero Obico, che gira su questo PC: le foto non escono di casa.")}
          </p>
          {model?.running ? (
            <div className="muted small">
              {t("Scarico il modello… {{d}} di {{t}} MB", {
                d: Math.round((model.done || 0) / 1e6),
                t: model.total ? Math.round(model.total / 1e6) : "?",
              })}
            </div>
          ) : (
            <button type="button" className="btn btn-primary" onClick={() => void api.watchDownload().then(load)}>
              {t("Scarica il modello (circa 200 MB, una volta sola)")}
            </button>
          )}
          {model?.error && <div className="status-err">{model.error}</div>}
        </>
      ) : w ? (
        <>
          <div className={`watch-state watch-${w.state.replace(" ", "-")}`}>
            {w.state === "attesa" && t("In attesa che parta la stampa…")}
            {w.state === "controlla" && t("Controllo la stampa: tutto bene ({{n}} controlli).", { n: w.checks })}
            {w.state === "allarme" && t("⚠ Sembra che la stampa si stia rovinando (dalle {{h}}): guardala subito.", { h: w.alert_at })}
            {w.state === "in pausa" && t("⏸ Stampa messa in pausa: controlla il pezzo prima di riprendere.")}
          </div>
          <div className="watch-bar" title={t("Probabilità di errore")}>
            <i style={{ width: `${Math.min(100, Math.round(w.score * 100))}%` }} />
          </div>
          <button type="button" className="btn btn-ghost" onClick={() => void api.watchStop(machineId).then(load)}>
            {t("Smetti di controllare")}
          </button>
          {w.error && <div className="muted small">{w.error}</div>}
        </>
      ) : (
        <div className="conn-actions">
          <span className="small">{t("Controlla ogni")}</span>
          <div className="seg">
            {[20, 30, 60].map((s) => (
              <button key={s} type="button" className={interval === s ? "active" : ""} onClick={() => setIntervalS(s)}>
                {s} s
              </button>
            ))}
          </div>
          <label className="small watch-check">
            <input type="checkbox" checked={autoPause} onChange={(e) => setAutoPause(e.target.checked)} />
            {t("Metti in pausa da solo se è sicuro")}
          </label>
          <button type="button" className="btn btn-primary" onClick={() => void start()}>
            {t("Avvia il controllo")}
          </button>
        </div>
      )}
      <div className="muted small">
        {t("È un aiuto, non una garanzia: non lasciare la stampante da sola per ore. Tieni FabCompass aperto.")}
      </div>
      {model?.ready && (
        <div className="small">
          <Link to="/notifiche">{t("Fallo partire da solo a ogni stampa, con l'avviso sul telefono")}</Link>
        </div>
      )}
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}
