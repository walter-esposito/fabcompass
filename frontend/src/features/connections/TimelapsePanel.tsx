import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type TimelapseInfo } from "../../api/client";

// Timelapse (2026-11-21): una foto ogni N secondi mentre la stampante
// stampa; a fine stampa FabCompass monta l'animazione. Si puo' avviare
// anche prima della stampa: aspetta che parta.

const INTERVALS = [10, 20, 60];

// onlyCurrent (pagina di invio, 2026-12-06): solo la registrazione di questa
// stampa e, a fine stampa, il suo video; l'archivio completo (tutti i video
// animati uno sotto l'altro) resta nella pagina Collegamenti.
export default function TimelapsePanel({ machineId, onlyCurrent = false }: { machineId: string; onlyCurrent?: boolean }) {
  const { t } = useTranslation();
  const [info, setInfo] = useState<TimelapseInfo | null>(null);
  const [interval, setIntervalS] = useState(20);
  const [err, setErr] = useState("");
  // nome della registrazione vista qui: il video finito ha lo stesso nome
  const [mine, setMine] = useState<string | null>(null);
  // un video alla volta, e solo quando lo si clicca (prima partivano tutti)
  const [playing, setPlaying] = useState<string | null>(null);
  // video grande sopra la pagina (Esc o clic fuori per chiudere)
  const [big, setBig] = useState<string | null>(null);
  useEffect(() => {
    if (!big) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setBig(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [big]);

  const load = useCallback(() => {
    api
      .timelapse(machineId)
      .then((i) => {
        setInfo(i);
        if (i.recording) setMine(i.recording.name);
      })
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
  const videos = (info?.videos ?? []).filter((v) => !onlyCurrent || v.name === mine);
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
        {t("Avvialo anche prima di stampare: parte da solo con la stampa e si ferma alla fine. Tieni FabCompass aperto.")}
      </div>
      {videos.length > 0 && (
        <div className="timelapse-list">
          {videos.map((v) => {
            const url = `/api/timelapse/${encodeURIComponent(v.name)}`;
            return (
              <figure key={v.name}>
                {playing === v.name ? (
                  // lettore vero: pausa, avanti e indietro, schermo intero
                  <video src={url} poster={`${url}/poster`} controls autoPlay playsInline />
                ) : (
                  <button
                    type="button"
                    className="timelapse-play"
                    onClick={() => setPlaying(v.name)}
                    aria-label={t("Guarda il timelapse")}
                  >
                    <img src={`${url}/poster`} alt={t("Timelapse")} loading="lazy" />
                    <span className="timelapse-icon" aria-hidden="true">
                      ▶
                    </span>
                  </button>
                )}
                <figcaption className="small">
                  {v.created} · {t("{{n}} foto", { n: v.frames })} ·{" "}
                  <button
                    type="button"
                    className="mat-link"
                    onClick={() => {
                      setPlaying(null);
                      setBig(v.name);
                    }}
                  >
                    {t("Ingrandisci")}
                  </button>{" "}
                  ·{" "}
                  <a href={`${url}?download=1`} download={`${v.name}.mp4`}>
                    {t("Scarica (MP4)")}
                  </a>{" "}
                  ·{" "}
                  <button type="button" className="mat-link" onClick={() => void api.timelapseDelete(v.name).then(load)}>
                    {t("Elimina")}
                  </button>
                </figcaption>
              </figure>
            );
          })}
        </div>
      )}
      {big && (
        <div className="timelapse-big-back" onClick={() => setBig(null)}>
          <div
            className="timelapse-big"
            role="dialog"
            aria-modal="true"
            aria-label={t("Timelapse")}
            onClick={(e) => e.stopPropagation()}
          >
            <button type="button" className="timelapse-big-close" onClick={() => setBig(null)} aria-label={t("Chiudi")}>
              ✕
            </button>
            <video
              src={`/api/timelapse/${encodeURIComponent(big)}`}
              poster={`/api/timelapse/${encodeURIComponent(big)}/poster`}
              controls
              autoPlay
              playsInline
            />
          </div>
        </div>
      )}
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}
