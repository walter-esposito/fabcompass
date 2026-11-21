import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type QueueItem } from "../../api/client";

// Coda di stampa della stampante (2026-11-21): compare solo se ci sono
// stampe in coda. La prossima parte SOLO quando l'utente conferma che il
// piatto e' libero.

export const QUEUE_CHANGED = "orcaforge:queue";

function fmtMin(m: number | null | undefined): string {
  if (!m) return "";
  const h = Math.floor(m / 60);
  const mm = Math.round(m % 60);
  return h ? `${h} h ${mm} min` : `${mm} min`;
}

export default function QueuePanel({ machineId, idle }: { machineId: string; idle: boolean }) {
  const { t } = useTranslation();
  const [items, setItems] = useState<QueueItem[]>([]);
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = useCallback(() => {
    api
      .queue()
      .then((q) => setItems(q.queues[machineId] ?? []))
      .catch(() => setItems([]));
  }, [machineId]);

  useEffect(() => {
    load();
    window.addEventListener(QUEUE_CHANGED, load);
    const id = window.setInterval(load, 15000);
    return () => {
      window.removeEventListener(QUEUE_CHANGED, load);
      window.clearInterval(id);
    };
  }, [load]);

  async function next() {
    setBusy(true);
    setErr("");
    try {
      await api.queueNext(machineId);
      setMsg(t("Stampa avviata."));
      setSure(false);
      load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!items.length) return null;
  return (
    <div className="queue">
      <strong>{t("In coda: {{n}}", { n: items.length })}</strong>
      <ol className="queue-list">
        {items.map((it, i) => (
          <li key={it.job_id}>
            <span>
              {it.name.replace(/^fdm_[0-9a-f]{8}_/, "")}
              <span className="muted small">
                {" "}
                {fmtMin(it.est_time_min)}
                {it.filament_g?.length ? ` · ${Math.round(it.filament_g.reduce((a, b) => a + b, 0))} g` : ""}
              </span>
            </span>
            <span className="queue-actions">
              {i > 0 && (
                <button type="button" className="mat-link" title={t("Più su")} onClick={() => void api.queueMove(machineId, it.job_id, -1).then(load)}>
                  ↑
                </button>
              )}
              <button type="button" className="mat-link" onClick={() => void api.queueRemove(it.job_id).then(load)}>
                {t("Togli")}
              </button>
            </span>
          </li>
        ))}
      </ol>
      {idle ? (
        <div className="queue-next">
          <label className="small queue-check">
            <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />
            {t("Ho tolto il pezzo di prima: il piatto è libero e pulito")}
          </label>
          <button type="button" className="btn btn-primary" disabled={!sure || busy} onClick={() => void next()}>
            {busy ? t("Avvio…") : t("Avvia la prossima")}
          </button>
        </div>
      ) : (
        <div className="muted small">{t("Quando la stampante ha finito potrai avviare la prossima da qui.")}</div>
      )}
      {msg && <div className="status-ok">✓ {msg}</div>}
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}
