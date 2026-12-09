import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { FdmJob, FdmMachine } from "./types";

// Stampe preparate di recente (2026-11-21): il motore le salva su disco,
// quindi restano anche dopo un riavvio. Si riaprono (anteprima, invio,
// download) senza rifare la preparazione, o si tolgono dall'elenco.
const SHOW = 8;

// "fdm_<id>_gatto.3mf" -> "gatto.3mf" (prefisso tecnico del motore)
export function printName(name: string): string {
  return name.replace(/^(fdm|imp)_[0-9a-f]{6,}_/i, "");
}

export default function RecentPrints({
  machines,
  onOpen,
}: {
  machines: FdmMachine[];
  onOpen: (job: FdmJob) => void;
}) {
  const { t, i18n } = useTranslation();
  const [jobs, setJobs] = useState<FdmJob[] | null>(null);
  const [all, setAll] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .fdmJobs()
      .then((js) => {
        if (!alive) return;
        setJobs(
          js
            .filter((j) => j.status === "ready" || j.status === "sent")
            .sort((a, b) => (b.created || "").localeCompare(a.created || "")),
        );
      })
      .catch(() => alive && setJobs([]));
    return () => {
      alive = false;
    };
  }, []);

  if (!jobs || jobs.length === 0) return null;

  async function remove(j: FdmJob) {
    setErr("");
    try {
      await api.deleteFdmJob(j.id);
      setJobs((cur) => (cur ?? []).filter((x) => x.id !== j.id));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  function when(iso: string): string {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleString(i18n.language, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }

  const shown = all ? jobs : jobs.slice(0, SHOW);
  return (
    <div className="fdm-recent">
      <p className="fdm-recent-title">{t("Oppure riapri una stampa già preparata")}</p>
      <p className="muted small">
        {t("Restano salvate anche se chiudi FabCompass: la riapri senza rifare la preparazione.")}
      </p>
      <ul>
        {shown.map((j) => (
          <li key={j.id}>
            <div className="fdm-recent-name">
              <strong>{printName(j.name)}</strong>
              <span className="muted small">
                {[machines.find((m) => m.id === j.machine_id)?.name ?? j.machine_id, when(j.created)]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            </div>
            <div className="fdm-recent-actions">
              <button className="btn btn-secondary" type="button" onClick={() => onOpen(j)}>
                {t("Apri")}
              </button>
              <button
                className="btn btn-ghost"
                type="button"
                title={t("Togli dall'elenco e cancella il file preparato")}
                onClick={() => void remove(j)}
              >
                {t("Togli")}
              </button>
            </div>
          </li>
        ))}
      </ul>
      {jobs.length > SHOW && (
        <button className="btn btn-ghost" type="button" onClick={() => setAll((v) => !v)}>
          {all ? t("Mostra meno") : t("Mostrale tutte ({{n}})", { n: jobs.length })}
        </button>
      )}
      {err && <div className="status-err small">{err}</div>}
    </div>
  );
}
