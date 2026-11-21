import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type TimelapseInfo } from "../../api/client";

// Timelapse (2026-11-21): una foto ogni N secondi mentre la stampante
// stampa; a fine stampa OrcaForge monta l'animazione. Si puo' avviare
// anche prima della stampa: aspetta che parta.

const INTERVALS = [10, 20, 60];

export default function TimelapsePanel({ machineId }: { machineId: string }) {
  const { t } = useTranslation();
  const [info, setInfo] = useState<TimelapseInfo | null>(null);
  const [interval, setIntervalS] = useState(20);
  const [err, setErr] = useState("");

  const load = useCallback(() => {
    api
      .timelapse(machineId)
      .then(setInfo)
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, [machineId]);

  useEffect(() => {
    load();
    const id = window.setInterval(load, 5000);
    return () => window.clearInterval(id);
  }, [load]);

  async function start() {
    setErr("");
    try {
      await api.timelapseStart(machineId, interval);
      load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  const rec = info?.recording;
  return (
    <div className="timelapse">
      {rec ? (
        <div className="conn-actions">
          <span className="status-ok">
            {rec.state === "registra"
              ? t("● Registro: {{n}} foto (una ogni {{s}} s)", { n: rec.frames, s: rec.interval })
              : t("In attesa che parta la stampa…")}
          </span>
          <button type="button" className="btn btn-ghost" onClick={() => void api.timelapseStop(machineId).then(load)}>
            {t("Ferma e monta il video")}
          </button>
        </div>
      ) : (
        <div className="conn-actions">
          <span className="small">{t("Una foto ogni")}</span>
          <div className="seg">
            {INTERVALS.map((s) => (
              <button key={s} type="button" className={interval === s ? "active" : ""} onClick={() => setIntervalS(s)}>
                {s} s
              </button>
            ))}
          </div>
          <button type="button" className="btn btn-primary" onClick={() => void start()}>
            {t("Avvia il timelapse")}
          </button>
        </div>
      )}
      {rec?.error && <div className="muted small">{rec.error}</div>}
      <div className="muted small">
        {t("Avvialo anche prima di stampare: parte da solo con la stampa e si ferma alla fine. Tieni OrcaForge aperto.")}
      </div>
      {info && info.videos.length > 0 && (
        <div className="timelapse-list">
          {info.videos.map((v) => (
            <figure key={v.name}>
              <img src={`/api/timelapse/${encodeURIComponent(v.name)}`} alt={t("Timelapse")} loading="lazy" />
              <figcaption className="small">
                {v.created} · {t("{{n}} foto", { n: v.frames })} ·{" "}
                <a href={`/api/timelapse/${encodeURIComponent(v.name)}`} download={`${v.name}.webp`}>
                  {t("Scarica")}
                </a>{" "}
                ·{" "}
                <button type="button" className="mat-link" onClick={() => void api.timelapseDelete(v.name).then(load)}>
                  {t("Elimina")}
                </button>
              </figcaption>
            </figure>
          ))}
        </div>
      )}
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}
