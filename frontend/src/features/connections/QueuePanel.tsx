import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type QueueItem } from "../../api/client";
import { QUEUE_CHANGED } from "../queue/overview";
import StartSheet from "../queue/StartSheet";

// Coda di stampa della stampante (2026-11-21): compare solo se ci sono
// stampe in coda. La prossima parte SOLO quando l'utente conferma che il
// piatto e' libero.

export { QUEUE_CHANGED };

function fmtMin(m: number | null | undefined): string {
  if (!m) return "";
  const h = Math.floor(m / 60);
  const mm = Math.round(m % 60);
  return h ? `${h} h ${mm} min` : `${mm} min`;
}

export default function QueuePanel({ machineId, idle }: { machineId: string; idle: boolean }) {
  const { t } = useTranslation();
  const [items, setItems] = useState<QueueItem[]>([]);
  const [start, setStart] = useState<QueueItem | null>(null);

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

  const sheet = start && (
    <StartSheet machineId={machineId} item={start} onClose={() => setStart(null)} onStarted={load} />
  );
  if (!items.length) return sheet;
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
          <button type="button" className="btn btn-primary" onClick={() => setStart(items[0])}>
            {t("Avvia la prossima")}
          </button>
        </div>
      ) : (
        <div className="muted small">{t("Quando la stampante ha finito potrai avviare la prossima da qui.")}</div>
      )}
      {sheet}
    </div>
  );
}
