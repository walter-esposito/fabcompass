import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type GrblStream } from "../api/client";

// Durante il lavoro (2026-11-21): macchine Grbl via USB (laser Mecpow, CNC
// 3018). Avanzamento, posizione, pausa/riprendi, STOP sempre visibile e
// velocita'/potenza al volo.

export default function GrblLive({ machineId, process }: { machineId: string; process: "laser" | "cnc" }) {
  const { t } = useTranslation();
  const [s, setS] = useState<GrblStream | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    const tick = () =>
      api
        .grblStream(machineId)
        .then((r) => alive && setS(r.stream))
        .catch(() => undefined);
    tick();
    const id = window.setInterval(tick, 500);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [machineId]);

  async function ctrl(cmd: string) {
    setErr("");
    try {
      setS((await api.grblControl(machineId, cmd)).stream);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  if (!s) return null;
  const running = s.state === "invio" || s.state === "in pausa" || s.state === "connessione";
  const pct = Math.round(s.progress * 100);
  return (
    <div className="grbl-live">
      <div className="grbl-live-head">
        <strong>
          {s.state === "finito"
            ? t("Lavoro finito")
            : s.state === "fermato"
              ? t("Fermato")
              : s.state === "errore"
                ? t("Fermato per un errore")
                : s.state === "in pausa"
                  ? t("In pausa")
                  : t("Sto lavorando…")}
        </strong>
        <span className="muted small">
          {t("{{a}} di {{n}} righe", { a: s.acked, n: s.total })}
          {s.mpos ? ` · X${s.mpos[0].toFixed(1)} Y${s.mpos[1].toFixed(1)} Z${s.mpos[2].toFixed(1)}` : ""}
        </span>
      </div>
      <div className="grbl-bar">
        <i style={{ width: `${pct}%` }} />
      </div>
      {running && (
        <>
          <div className="conn-actions">
            <button type="button" className="btn btn-danger" onClick={() => void ctrl("stop")}>
              ■ {t("STOP")}
            </button>
            {s.state === "in pausa" ? (
              <button type="button" className="btn btn-primary" onClick={() => void ctrl("resume")}>
                ▶ {t("Riprendi")}
              </button>
            ) : (
              <button type="button" className="btn btn-secondary" onClick={() => void ctrl("pause")}>
                ❚❚ {t("Pausa")}
              </button>
            )}
          </div>
          {s.overrides !== false && (
          <div className="grbl-ov">
            <span className="small">
              {t("Velocità {{v}}%", { v: s.feed_ov ?? 100 })}
            </span>
            <button type="button" className="btn btn-ghost" onClick={() => void ctrl("feed-")}>−10%</button>
            <button type="button" className="btn btn-ghost" onClick={() => void ctrl("feed0")}>100%</button>
            <button type="button" className="btn btn-ghost" onClick={() => void ctrl("feed+")}>+10%</button>
            <span className="small">
              {process === "laser" ? t("Potenza {{v}}%", { v: s.power_ov ?? 100 }) : t("Giri {{v}}%", { v: s.power_ov ?? 100 })}
            </span>
            <button type="button" className="btn btn-ghost" onClick={() => void ctrl("power-")}>−10%</button>
            <button type="button" className="btn btn-ghost" onClick={() => void ctrl("power0")}>100%</button>
            <button type="button" className="btn btn-ghost" onClick={() => void ctrl("power+")}>+10%</button>
          </div>
          )}
          <div className="muted small">
            {t("La pausa ferma i movimenti; lo STOP ferma tutto subito (poi rifai lo zero se vuoi ripartire).")}
          </div>
        </>
      )}
      {s.error && <div className="status-err">{s.error}</div>}
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}
