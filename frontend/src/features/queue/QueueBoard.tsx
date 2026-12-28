import { useCallback, useEffect, useState } from "react";
import { ask } from "../../ask";
import { useTranslation } from "react-i18next";
import { api, type Overview, type OverviewMachine, type QueueItem } from "../../api/client";
import type { FdmJob } from "../fdm/types";
import { cleanName, endsAt, errText, fmtMin, grams, isBusy, stateLabel } from "./overview";
import Sheet from "./Sheet";
import StartSheet from "./StartSheet";
import "./queue.css";

// Code di stampa (2026-12-24): una scheda per stampante con quello che sta
// facendo e le prossime, in ordine. Usata sul telefono e nella pagina /code.

export function StatePill({ m }: { m: OverviewMachine }) {
  const { t } = useTranslation();
  return <span className={`q-pill q-${m.status.state}`}>{stateLabel(m.status, m.process, t)}</span>;
}

export function Progress({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  return (
    <div className="q-bar" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

export function Running({ m }: { m: OverviewMachine }) {
  const { t, i18n } = useTranslation();
  const s = m.status;
  if (!isBusy(s)) return null;
  const left = s.time_remaining_min;
  return (
    <div className="q-running">
      <div className="q-running-top">
        <span className="q-name">{cleanName(s.file) || t("Lavoro in corso")}</span>
        {typeof s.progress === "number" && <strong className="q-pct">{Math.round(s.progress * 100)}%</strong>}
      </div>
      {typeof s.progress === "number" && <Progress value={s.progress} />}
      {!!left && left > 0 && (
        <div className="q-meta">
          <span>{t("Mancano {{t}}", { t: fmtMin(left) })}</span>
          {s.state === "printing" && <span>{t("Fine {{h}}", { h: endsAt(left, i18n.language) })}</span>}
        </div>
      )}
    </div>
  );
}

function AddSheet({ m, queued, onClose, onChanged }: { m: OverviewMachine; queued: QueueItem[]; onClose: () => void; onChanged: () => void }) {
  const { t } = useTranslation();
  const [jobs, setJobs] = useState<FdmJob[] | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  useEffect(() => {
    let alive = true;
    api
      .fdmJobs()
      .then((r) => alive && setJobs(r))
      .catch((e) => alive && setErr(errText(e)));
    return () => {
      alive = false;
    };
  }, []);
  const inQueue = new Set(queued.map((q) => q.job_id));
  const list = (jobs ?? [])
    .filter((j) => j.machine_id === m.id && (j.status === "ready" || j.status === "sent") && !inQueue.has(j.id))
    .sort((a, b) => (a.created < b.created ? 1 : -1));
  async function add(id: string) {
    setBusy(id);
    setErr("");
    try {
      await api.queueAdd(id);
      onChanged();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy("");
    }
  }
  return (
    <Sheet title={t("Aggiungi alla coda")} onClose={onClose}>
      {err && <div className="status-err">{err}</div>}
      {!jobs && !err && <div className="muted">{t("Carico…")}</div>}
      {jobs && !list.length && <p className="muted">{t("Nessuna altra stampa pronta per questa stampante: preparane una e la ritrovi qui.")}</p>}
      <ul className="q-list">
        {list.map((j) => {
          const g = grams(j.filament_g);
          return (
            <li key={j.id} className="q-row">
              <div className="q-row-main">
                <span className="q-name">{cleanName(j.name)}</span>
                <span className="q-meta">{[fmtMin(j.est_time_min), g ? `${g} g` : ""].filter(Boolean).join(" · ")}</span>
              </div>
              <button type="button" className="btn btn-secondary" disabled={busy !== ""} onClick={() => void add(j.id)}>
                + {t("In coda")}
              </button>
            </li>
          );
        })}
      </ul>
    </Sheet>
  );
}

export function QueueCard({ m, items, refresh, bare = false }: { m: OverviewMachine; items: QueueItem[]; refresh: () => void; bare?: boolean }) {
  const { t, i18n } = useTranslation();
  const [start, setStart] = useState<QueueItem | null>(null);
  const [add, setAdd] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const closeStart = useCallback(() => setStart(null), []);
  const closeAdd = useCallback(() => setAdd(false), []);
  const free = m.status.state === "idle";

  async function run(f: () => Promise<unknown>) {
    setBusy(true);
    setErr("");
    try {
      await f();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
      refresh();
    }
  }

  const queueMin = items.reduce((a, i) => a + (i.est_time_min ?? 0), 0);
  const total = queueMin + (isBusy(m.status) ? m.status.time_remaining_min ?? 0 : 0);
  return (
    <section className={bare ? "q-card q-bare" : "q-card"}>
      {!bare && (
        <>
          <header className="q-head">
            <h2>{m.name}</h2>
            <StatePill m={m} />
          </header>
          <Running m={m} />
        </>
      )}
      {items.length > 0 && (
        <ol className="q-list">
          {items.map((it, i) => {
            const g = grams(it.filament_g);
            return (
              <li key={it.job_id} className="q-row">
                <span className="q-num">{i + 1}</span>
                <div className="q-row-main">
                  <span className="q-name">{cleanName(it.name)}</span>
                  <span className="q-meta">
                    {(it.filaments ?? []).map((f, k) => (
                      <span key={k} className="q-fil">
                        <i style={{ background: f.color ?? "transparent" }} />
                        {f.type}
                      </span>
                    ))}
                    <span>{[fmtMin(it.est_time_min), g ? `${g} g` : ""].filter(Boolean).join(" · ")}</span>
                  </span>
                </div>
                <div className="q-actions">
                  {i > 0 && (
                    <button type="button" className="q-icon" disabled={busy} aria-label={t("Più su")} title={t("Più su")} onClick={() => void run(() => api.queueMove(m.id, it.job_id, -1))}>
                      ↑
                    </button>
                  )}
                  <button
                    type="button"
                    className="q-icon"
                    disabled={busy}
                    aria-label={t("Togli dalla coda")}
                    title={t("Togli dalla coda")}
                    onClick={() => void ask(t("Togliere «{{n}}» dalla coda?", { n: cleanName(it.name) })).then((ok) => ok && void run(() => api.queueRemove(it.job_id)))}
                  >
                    ✕
                  </button>
                  {free && (
                    <button type="button" className={i === 0 ? "q-icon q-play" : "q-icon"} disabled={busy} aria-label={t("Avvia")} title={t("Avvia")} onClick={() => setStart(it)}>
                      ▶
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
      {err && <div className="status-err">{err}</div>}
      <footer className="q-foot">
        <span className="muted">
          {items.length === 0
            ? t("Coda vuota")
            : total > 0
              ? t("{{n}} in coda · tutto finito {{h}}", { n: items.length, h: endsAt(total, i18n.language) })
              : t("{{n}} in coda", { n: items.length })}
        </span>
        <button type="button" className="btn btn-secondary" onClick={() => setAdd(true)}>
          + {t("Aggiungi")}
        </button>
      </footer>
      {start && <StartSheet machineId={m.id} item={start} onClose={closeStart} onStarted={refresh} />}
      {add && <AddSheet m={m} queued={items} onClose={closeAdd} onChanged={refresh} />}
    </section>
  );
}

export default function QueueBoard({ data, refresh }: { data: Overview; refresh: () => void }) {
  const { t } = useTranslation();
  const printers = data.machines.filter((m) => m.process === "fdm");
  if (!printers.length) return <p className="muted">{t("Nessuna stampante 3D fra le tue macchine: aggiungila dalla pagina Profili.")}</p>;
  // prima chi lavora o ha qualcosa in coda
  const weight = (m: OverviewMachine) => (isBusy(m.status) ? 0 : (data.queues[m.id]?.length ?? 0) > 0 ? 1 : 2);
  return (
    <div className="q-board">
      {[...printers]
        .sort((a, b) => weight(a) - weight(b))
        .map((m) => (
          <QueueCard key={m.id} m={m} items={data.queues[m.id] ?? []} refresh={refresh} />
        ))}
    </div>
  );
}
