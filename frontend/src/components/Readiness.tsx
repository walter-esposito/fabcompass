import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type Readiness as ReadinessData, type ReadinessItem } from "../api/client";
import { remembered } from "../features/fdm/FilamentPicker";

// Controlli prima di usare una macchina (2026-12-13, richiesta dell'utente):
// icone che dicono subito cosa è già fatto (calibrazioni della stampa 3D per
// filamento, collegamento, fuoco del laser, prova del materiale, prime mosse
// della CNC...) e promemoria quando manca qualcosa. Per chi non conosce
// queste cose e per i più distratti.

export const READINESS_CHANGED = "orcaforge:readiness";

/** Da chiamare dopo una prova salvata: le icone si aggiornano. */
export function readinessChanged() {
  window.dispatchEvent(new Event(READINESS_CHANGED));
}

function useReadiness(machineId: string, filament?: string) {
  const [data, setData] = useState<ReadinessData | null>(null);
  const fil = filament || (machineId ? remembered(machineId) : "");
  const load = useCallback(() => {
    if (!machineId) return;
    api
      .readiness(machineId, fil || undefined)
      .then(setData)
      .catch(() => setData(null));
  }, [machineId, fil]);
  useEffect(() => {
    load();
    window.addEventListener(READINESS_CHANGED, load);
    window.addEventListener("focus", load);
    return () => {
      window.removeEventListener(READINESS_CHANGED, load);
      window.removeEventListener("focus", load);
    };
  }, [load]);
  return { data, setData, reload: load };
}

function icon(it: ReadinessItem): { ch: string; cls: string } {
  if (it.status === "done") return { ch: "✓", cls: "is-done" };
  if (it.status === "na") return { ch: "–", cls: "is-na" };
  return it.optional ? { ch: "○", cls: "is-opt" } : { ch: "!", cls: "is-todo" };
}

/** Riga di icone: una per controllo, con il conteggio. */
export function ReadinessIcons({ machineId, filament }: { machineId: string; filament?: string }) {
  const { t } = useTranslation();
  const { data } = useReadiness(machineId, filament);
  if (!data || data.items.length === 0) return null;
  const all = data.total > 0 && data.done === data.total;
  return (
    <span
      className={`readiness-icons${all ? " is-ready" : ""}`}
      title={data.items.map((it) => `${icon(it).ch} ${t(it.label)}`).join("\n")}
    >
      {data.items
        .filter((it) => it.status !== "na")
        .map((it) => (
          <span key={it.id} className={`readiness-dot ${icon(it).cls}`} aria-label={t(it.label)}>
            {icon(it).ch}
          </span>
        ))}
      <span className="readiness-count">
        {all ? t("pronta") : t("{{done}} di {{total}}", { done: data.done, total: data.total })}
      </span>
    </span>
  );
}

/** Elenco completo, con i collegamenti alle prove e «Fatto» per i
 * controlli che FabCompass non vede da solo. */
export default function ReadinessPanel({
  machineId,
  filament,
  title,
  openIfMissing = true,
}: {
  machineId: string;
  filament?: string;
  title?: string;
  openIfMissing?: boolean;
}) {
  const { t } = useTranslation();
  const { data, setData } = useReadiness(machineId, filament);
  const [err, setErr] = useState("");
  if (!data || data.items.length === 0) return null;
  const missing = data.items.filter((it) => it.status === "todo" && !it.optional);
  const all = data.total > 0 && missing.length === 0;

  async function mark(it: ReadinessItem, done: boolean) {
    setErr("");
    try {
      setData(await api.readinessMark(machineId, it.id, done));
      readinessChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <details className={`readiness${all ? " is-ready" : " has-missing"}`} open={openIfMissing && !all}>
      <summary>
        <strong>{title ?? t("Controlli prima di usare la macchina")}</strong>{" "}
        <ReadinessIconsStatic data={data} />
        {!all && (
          <span className="readiness-hint">
            {missing.length === 1
              ? t("manca: {{what}}", { what: t(missing[0].label) })
              : t("mancano {{n}} controlli", { n: missing.length })}
          </span>
        )}
      </summary>
      {data.filament && (
        <p className="muted small">
          {t("Le calibrazioni della stampa 3D valgono per stampante e filamento: qui vedi quelle di «{{f}}».", { f: data.filament })}
        </p>
      )}
      <ul className="readiness-list">
        {data.items.map((it) => (
          <li key={it.id} className={icon(it).cls}>
            <span className={`readiness-dot ${icon(it).cls}`}>{icon(it).ch}</span>
            <span className="readiness-text">
              <strong>{t(it.label)}</strong>
              {it.optional && <span className="muted small"> {t("(facoltativo)")}</span>}
              <span className="muted small"> {it.status === "na" ? t("Non serve per questa macchina.") : t(it.why)}</span>
              {it.done_on && <span className="muted small"> {t("Fatto il {{d}}.", { d: it.done_on })}</span>}
            </span>
            <span className="readiness-actions">
              {it.status !== "na" && it.status !== "done" && (
                <Link className="btn btn-small" to={it.to}>
                  {it.id === "collega" ? t("Collega") : t("Fai la prova")}
                </Link>
              )}
              {it.manual && it.status === "todo" && (
                <button type="button" className="btn btn-small btn-ghost" onClick={() => void mark(it, true)}>
                  {t("Fatto")}
                </button>
              )}
              {it.manual && it.status === "done" && (
                <button type="button" className="btn-link small" onClick={() => void mark(it, false)}>
                  {t("da rifare")}
                </button>
              )}
            </span>
          </li>
        ))}
      </ul>
      {err && <div className="status-err">{err}</div>}
    </details>
  );
}

function ReadinessIconsStatic({ data }: { data: ReadinessData }) {
  const { t } = useTranslation();
  return (
    <span className="readiness-icons">
      {data.items
        .filter((it) => it.status !== "na")
        .map((it) => (
          <span key={it.id} className={`readiness-dot ${icon(it).cls}`} title={t(it.label)}>
            {icon(it).ch}
          </span>
        ))}
      <span className="readiness-count">{t("{{done}} di {{total}}", { done: data.done, total: data.total })}</span>
    </span>
  );
}

/** Promemoria nella scelta dei supporti: manca la prova per questo filamento. */
export function SupportsReminder({ machineId, filament }: { machineId: string; filament?: string }) {
  const { t } = useTranslation();
  const { data } = useReadiness(machineId, filament);
  const it = data?.items.find((x) => x.id === "supporti");
  if (!it || it.status !== "todo") return null;
  return (
    <div className="status-warn readiness-reminder">
      {t("Non hai ancora fatto la prova dei supporti per questa stampante con «{{f}}»: FabCompass usa la distanza del profilo, che non sempre si stacca bene.", {
        f: data?.filament ?? "",
      })}{" "}
      <Link to={it.to}>{t("Fai la prova dei supporti")}</Link>
    </div>
  );
}
