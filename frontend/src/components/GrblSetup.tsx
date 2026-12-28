import { useEffect, useState } from "react";
import { ask } from "../ask";
import { useTranslation } from "react-i18next";
import { api, type GrblCheck, type GrblInfo, type GrblPort, type GrblRead } from "../api/client";
import { readinessChanged } from "./Readiness";

// Laser e CNC Grbl via USB (2026-12-12): scegli la porta (COM3…), FabCompass
// legge le impostazioni della macchina ($$) e spiega cosa non va, con la
// correzione proposta. Si nasconde da solo sulle macchine che non sono Grbl
// via USB (l'engine risponde 422). Engine: services/cnc/grbl_setup.py.

const ICON: Record<GrblCheck["level"], string> = { ok: "✓", warn: "⚠", info: "ℹ" };

function tweakText(tw: GrblInfo["tweaks"]): string {
  const parts: string[] = [];
  if (tw.bed?.x || tw.bed?.y) parts.push(`area ${tw.bed?.x ?? "?"} x ${tw.bed?.y ?? "?"} mm`);
  if (tw.laser?.s_max) parts.push(`potenza massima S${tw.laser.s_max}`);
  if (tw.laser?.max_speed) parts.push(`velocità ${tw.laser.max_speed} mm/min`);
  if (tw.spindle?.max_rpm) parts.push(`mandrino ${tw.spindle.max_rpm} giri/min`);
  return parts.join(", ");
}

export default function GrblSetup({ machineId, compact = false }: { machineId: string; compact?: boolean }) {
  const { t } = useTranslation();
  const [info, setInfo] = useState<GrblInfo | null>(null);
  const [ports, setPorts] = useState<GrblPort[]>([]);
  const [port, setPort] = useState("");
  const [read, setRead] = useState<GrblRead | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setInfo(null);
    setPort("");
    setRead(null);
    setErr(null);
    api
      .grblInfo(machineId)
      .then((r) => {
        setInfo(r);
        setRead(r.last);
        setPort((p) => r.port || p);
      })
      .catch(() => setInfo(null));
  }, [machineId]);

  useEffect(() => {
    if (info) void loadPorts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [info !== null]);

  if (!info) return null;

  async function loadPorts() {
    try {
      const r = await api.grblPorts();
      setPorts(r.ports);
      setPort((p) => p || r.ports.find((x) => x.usb)?.device || "");
    } catch {
      setPorts([]);
    }
  }

  async function run(fn: () => Promise<GrblRead | { last: GrblRead | null; tweaks: GrblInfo["tweaks"] }>) {
    setBusy(true);
    setErr(null);
    try {
      const r = await fn();
      readinessChanged();
      if ("tweaks" in r) {
        setInfo((i) => (i ? { ...i, tweaks: r.tweaks } : i));
        if (r.last) setRead(r.last);
      } else {
        setRead(r);
        setInfo((i) => (i ? { ...i, port: r.port } : i));
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function fix(c: GrblCheck) {
    const f = c.fix;
    if (!f) return;
    if (f.kind === "machine") {
      const ok = await ask(
        t("FabCompass scrive ${{k}}={{v}} nella memoria della macchina. Si può sempre rimettere com'era (${{k}}={{old}}). Procedo?", {
          k: f.key,
          v: f.value,
          old: read?.settings?.[String(f.key)] ?? "?",
        }),
      );
      if (ok) void run(() => api.grblSetting(machineId, f.key, f.value));
    } else {
      void run(() => api.grblAdopt(machineId, f.patch));
    }
  }

  const tweaks = tweakText(info.tweaks);
  const body = (
    <>
      <ol className="small">
        <li>{t("Collega il cavo USB fra la macchina e il PC e accendi la macchina.")}</li>
        <li>
          {t(
            "Chiudi LightBurn, LaserGRBL o il programma del produttore: se sono aperti tengono occupata la porta.",
          )}
        </li>
        <li>
          {t(
            "Scegli la porta e premi «Collega e controlla»: FabCompass legge le impostazioni della macchina, senza muoverla e senza accendere il laser.",
          )}
        </li>
      </ol>
      <div className="guided-row">
        <label>
          {t("Porta USB")}
          <select value={port} onChange={(e) => setPort(e.target.value)}>
            <option value="">{ports.length ? t("Scegli…") : t("Nessuna porta trovata")}</option>
            {ports.map((p) => (
              <option key={p.device} value={p.device}>
                {p.device} — {p.description}
              </option>
            ))}
          </select>
        </label>
        <button className="btn btn-secondary" disabled={busy} onClick={() => void loadPorts()}>
          {t("Aggiorna l'elenco")}
        </button>
        <button className="btn btn-primary" disabled={busy || !port} onClick={() => void run(() => api.grblConnect(machineId, port))}>
          {busy ? t("Controllo…") : t("Collega e controlla")}
        </button>
      </div>
      {!ports.length && (
        <div className="muted small">
          {t(
            "Se non compare nessuna porta, manca il driver del cavo USB (di solito CH340 o CP210x): lo trovi sul sito del produttore della macchina. Dopo averlo installato, scollega e ricollega il cavo.",
          )}
        </div>
      )}
      {err && <div className="status-warn">{err}</div>}
      {read && !read.ok && <div className="status-warn">{read.detail}</div>}
      {read?.ok && (
        <div className="grbl-checks">
          <div className="status-ok">
            {t("Collegata su {{p}}: risponde Grbl {{v}}.", { p: read.port, v: read.version ?? "" })}
          </div>
          {read.alarm && (
            <div className="status-warn">
              {t(
                "La macchina è in allarme ({{a}}): di solito basta fare l'homing (tasto con la casetta) oppure spegnerla e riaccenderla.",
                { a: read.alarm },
              )}
            </div>
          )}
          <ul className="grbl-check-list">
            {(read.checks ?? []).map((c) => (
              <li key={c.id} className={`grbl-check grbl-check-${c.level}`}>
                <span className="grbl-check-icon" aria-hidden="true">
                  {ICON[c.level]}
                </span>
                <div>
                  <strong>{t(c.title)}</strong>
                  <div className="small">{t(c.text)}</div>
                  {c.fix && (
                    <button className="btn btn-secondary btn-small" disabled={busy} onClick={() => fix(c)}>
                      {t(c.fix.label)}
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
          <button className="btn btn-secondary btn-small" disabled={busy} onClick={() => void run(() => api.grblProbe(machineId))}>
            {t("Controlla di nuovo")}
          </button>
        </div>
      )}
      {tweaks && (
        <div className="muted small">
          {t("FabCompass usa le misure della tua macchina: {{w}}.", { w: tweaks })}{" "}
          <button className="btn-link" disabled={busy} onClick={() => void run(() => api.grblClearTweaks(machineId))}>
            {t("Torna alle misure del profilo")}
          </button>
        </div>
      )}
    </>
  );

  if (compact) {
    return (
      <details className="guided-help" open={!info.port}>
        <summary>
          <strong>{t("Collegamento USB")}</strong>{" "}
          {info.port ? t("(porta {{p}})", { p: info.port }) : t("(scegli la porta prima di inviare)")}
        </summary>
        {body}
      </details>
    );
  }
  return <div className="grbl-setup">{body}</div>;
}
