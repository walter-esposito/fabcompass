import { useEffect, useState } from "react";
import { ask } from "../../ask";
import { Link, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type Overview, type OverviewMachine } from "../../api/client";
import { ReadinessIcons } from "../../components/Readiness";
import usePrinterLight from "../connections/usePrinterLight";
import { QueueCard, Running, StatePill } from "../queue/QueueBoard";
import { errText, isBusy, useVisible } from "../queue/overview";
import { Gear } from "./CalibPage";
import { LoadedSpools, UsageRow } from "./PrinterFacts";

function Camera({ m }: { m: OverviewMachine }) {
  const { t } = useTranslation();
  const visible = useVisible();
  const [cams, setCams] = useState<{ id: string; name: string }[]>([]);
  const [cam, setCam] = useState("");
  const [nonce, setNonce] = useState(() => Date.now());
  const [state, setState] = useState<"loading" | "live" | "error">("loading");
  const printer = m.kind === "printer";
  useEffect(() => {
    if (!printer) return;
    let alive = true;
    api
      .printerCameras(m.id)
      .then((r) => alive && setCams(r.cameras))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [m.id, printer]);
  const src = printer ? api.cameraStreamUrl(m.id, nonce, cam || undefined) : `${api.cncCameraUrl(m.id, "stream")}?n=${nonce}`;
  function again() {
    setState("loading");
    setNonce(Date.now());
  }
  return (
    <div className="m-cam">
      {/* telefono in tasca: il video si ferma e riparte da solo */}
      {visible && state !== "error" && (
        <img key={src} src={src} alt={t("Telecamera di {{m}}", { m: m.name })} onLoad={() => setState("live")} onError={() => setState("error")} />
      )}
      {state === "loading" && <span className="muted">{t("Apro la telecamera…")}</span>}
      {state === "error" && (
        <button type="button" className="btn btn-secondary" onClick={again}>
          {t("Telecamera non disponibile · Riprova")}
        </button>
      )}
      {cams.length > 1 && (
        <div className="m-cam-pick">
          {cams.map((c, i) => (
            <button
              key={c.id}
              type="button"
              className={(cam || cams[0].id) === c.id ? "m-chip on" : "m-chip"}
              onClick={() => {
                setCam(c.id);
                again();
              }}
            >
              {c.name || i + 1}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Light({ id }: { id: string }) {
  const { t } = useTranslation();
  const { light, busy, toggle } = usePrinterLight(id);
  if (!light?.supported) return null;
  const on = !!light.on;
  return (
    <button type="button" className={on ? "btn btn-secondary m-light on" : "btn btn-secondary m-light"} aria-pressed={on} disabled={busy} onClick={() => void toggle().catch((e) => window.alert(errText(e)))}>
      💡 {on ? t("Luce accesa") : t("Luce spenta")}
    </button>
  );
}

type Cmd = "pause" | "resume" | "stop";

function send(m: OverviewMachine, cmd: Cmd): Promise<unknown> {
  if (m.kind === "printer")
    return cmd === "pause" ? api.printerPause(m.id) : cmd === "resume" ? api.printerResume(m.id) : api.printerCancel(m.id);
  if (m.kind === "makera")
    return cmd === "pause" ? api.cncMachinePause(m.id) : cmd === "resume" ? api.cncMachineResume(m.id) : api.cncMachineStop(m.id);
  if (m.kind === "galvo") return api.galvoStop(m.id);
  return api.grblControl(m.id, cmd);
}

function Controls({ m, refresh }: { m: OverviewMachine; refresh: () => void }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState<Cmd | "">("");
  const [err, setErr] = useState("");
  const st = m.status.state;
  async function run(cmd: Cmd) {
    if (
      cmd === "stop" &&
      !(await ask(
        m.process === "fdm"
          ? t("Fermare la stampa?\n\nLa stampa viene annullata e non si può riprendere: la testina si alza e i riscaldatori si spengono.")
          : t("Fermare il lavoro?\n\nIl lavoro si interrompe e non si può riprendere dallo stesso punto."),
      ))
    )
      return;
    setBusy(cmd);
    setErr("");
    try {
      await send(m, cmd);
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy("");
      refresh();
    }
  }
  if (!isBusy(m.status)) return null;
  return (
    <>
      <div className="m-controls">
        {m.kind !== "galvo" &&
          (st === "paused" ? (
            <button type="button" className="btn btn-primary" disabled={busy !== ""} onClick={() => void run("resume")}>
              ▶ {busy === "resume" ? t("Riprendi…") : t("Riprendi")}
            </button>
          ) : (
            <button type="button" className="btn btn-secondary" disabled={busy !== "" || st !== "printing"} onClick={() => void run("pause")}>
              ❚❚ {busy === "pause" ? t("Pausa…") : t("Pausa")}
            </button>
          ))}
        {/* lo stop resta premibile anche mentre un altro comando aspetta */}
        <button type="button" className="btn m-stop" disabled={busy === "stop" || st === "cancelling"} onClick={() => void run("stop")}>
          ■ {busy === "stop" ? t("Fermo…") : t("Ferma")}
        </button>
      </div>
      {err && <div className="status-err">{err}</div>}
      {m.process !== "fdm" && <p className="muted small">{t("In emergenza usa il pulsante rosso sulla macchina: è più veloce del telefono.")}</p>}
    </>
  );
}

const FULL_PAGE = { fdm: "/fdm", cnc: "/cnc", laser: "/laser" } as const;

export default function MachineDetail({ data, refresh }: { data: Overview; refresh: () => void }) {
  const { t } = useTranslation();
  const { id } = useParams();
  const m = data.machines.find((x) => x.id === id);
  if (!m)
    return (
      <p>
        {t("Macchina non trovata.")} <Link to="/m/macchine">{t("Macchine")}</Link>
      </p>
    );
  const s = m.status;
  return (
    <>
      <Link to="/m/macchine" className="m-back">
        ‹ {t("Macchine")}
      </Link>
      <div className="q-head">
        <h1>{m.name}</h1>
        <span className="m-state">
          <StatePill m={m} />
          <Gear m={m} />
        </span>
      </div>
      {m.kind === "none" && (
        <p className="muted">
          {t("Questa macchina non è collegata a FabCompass.")} <Link to="/profiles">{t("Collegala dai Profili")}</Link>
        </p>
      )}
      {m.camera && s.online && <Camera key={m.id} m={m} />}
      {m.kind !== "none" && <UsageRow key={`u-${m.id}`} id={m.id} fdm={m.process === "fdm"} />}
      <Running m={m} />
      {s.detail && s.state !== "idle" && s.state !== "not_configured" && <p className={s.state === "printing" ? "muted" : "m-alert"}>{t(s.detail)}</p>}
      <Controls m={m} refresh={refresh} />
      {m.kind === "printer" && s.online && (
        <div className="m-facts">
          {typeof s.nozzle_temp === "number" && (
            <div>
              <span>{t("Ugello")}</span>
              <strong>{Math.round(s.nozzle_temp)}°</strong>
            </div>
          )}
          {typeof s.bed_temp === "number" && (
            <div>
              <span>{t("Piatto")}</span>
              <strong>{Math.round(s.bed_temp)}°</strong>
            </div>
          )}
          <Light id={m.id} />
        </div>
      )}
      {m.process !== "fdm" && (
        <section className="m-section">
          <h2>{t("Pronta per lavorare?")}</h2>
          <Link to={`/m/macchine/${encodeURIComponent(m.id)}/calibra`} className="m-link">
            <ReadinessIcons machineId={m.id} />
            <span aria-hidden="true">›</span>
          </Link>
          {typeof s.tool === "number" && <p className="muted">{t("Utensile montato: T{{n}}", { n: s.tool })}</p>}
        </section>
      )}
      {m.kind === "printer" && m.process === "fdm" && s.online && <LoadedSpools key={`s-${m.id}`} id={m.id} />}
      {m.process === "fdm" && (
        <section className="m-section">
          <h2>{t("In coda")}</h2>
          <QueueCard m={m} items={data.queues[m.id] ?? []} refresh={refresh} bare />
        </section>
      )}
      <Link to={FULL_PAGE[m.process] ?? "/guida"} className="m-link">
        {t("Apri la pagina completa")} <span aria-hidden="true">›</span>
      </Link>
    </>
  );
}
