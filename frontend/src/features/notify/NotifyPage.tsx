import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type NotifyInfo } from "../../api/client";
import { errText, useOverview } from "../queue/overview";
import { eventPath, eventText } from "./Alerts";
import { pushOff, pushOn, pushStatus, type PushState } from "./push";
import { markSeen, refreshNotify, setNotify, useNotify } from "./useNotify";
import "./notify.css";

// Notifiche (2027-01-01): attivarle su questo telefono, scegliere cosa sapere,
// il controllo spaghetti che parte da solo e gli ultimi avvisi.

const KINDS: [string, string, string][] = [
  ["finished", "Lavoro finito", "Stampa, CNC o laser: puoi togliere il pezzo."],
  ["problem", "Problemi e pause", "Errori, filo finito, cambio colore, utensile da cambiare."],
  ["spaghetti", "Spaghetti", "La fotocamera vede la stampa che si rovina."],
  ["lost", "Macchina sparita", "Non risponde più da 5 minuti mentre lavorava."],
];

function Switch({ on, label, hint, disabled, onChange }: { on: boolean; label: string; hint?: string; disabled?: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="nt-switch">
      <span>
        <strong>{label}</strong>
        {hint && <small>{hint}</small>}
      </span>
      <input type="checkbox" role="switch" checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <i aria-hidden="true" />
    </label>
  );
}

function ThisDevice({ info, run }: { info: NotifyInfo; run: (f: () => Promise<unknown>) => Promise<void> }) {
  const { t } = useTranslation();
  const [st, setSt] = useState<{ state: PushState; id?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const key = info.key;
  useEffect(() => {
    let alive = true;
    pushStatus(key)
      .then((s) => alive && setSt(s))
      .catch(() => alive && setSt({ state: "unsupported" }));
    return () => {
      alive = false;
    };
  }, [key]);

  const act = (f: () => Promise<void>) => {
    setBusy(true);
    setSaid("");
    void run(f).finally(() => setBusy(false));
  };
  if (!st) return <p className="muted">{t("Controllo lo stato…")}</p>;
  switch (st.state) {
    case "desktop":
      return (
        <p>
          {t("Su questo PC gli avvisi compaiono dentro FabCompass. Per averli sul telefono apri FabCompass dal telefono, tocca la campanella e premi «Attiva le notifiche».")}{" "}
          <Link to="/server">{t("Collega il telefono")}</Link>
        </p>
      );
    case "install":
      return (
        <ol className="nt-steps">
          <li>{t("In Safari premi Condividi (il quadrato con la freccia).")}</li>
          <li>{t("Scegli «Aggiungi alla schermata Home».")}</li>
          <li>{t("Apri FabCompass dalla nuova icona e torna qui. Serve iOS 16.4 o più recente.")}</li>
        </ol>
      );
    case "insecure":
      return (
        <p>
          {t("Le notifiche funzionano solo con l'indirizzo sicuro (https) di Tailscale.")} <Link to="/server">{t("Vedi come si fa")}</Link>
        </p>
      );
    case "unsupported":
      return <p>{t("Questo browser non riceve notifiche. Su iPhone serve iOS 16.4 o più recente, su Android usa Chrome.")}</p>;
    case "denied":
      return <p className="nt-warn">{t("Le hai bloccate. Nelle impostazioni del telefono apri Notifiche → FabCompass e consentile, poi riapri questa pagina.")}</p>;
    case "off":
      return (
        <button type="button" className="btn btn-primary nt-wide" disabled={busy} onClick={() => act(async () => setSt(await pushOn(key)))}>
          🔔 {busy ? t("Un momento…") : t("Attiva le notifiche")}
        </button>
      );
    case "on":
      return (
        <>
          <p className="nt-ok">✓ {t("Attive su questo dispositivo, anche con FabCompass chiuso.")}</p>
          <div className="nt-row">
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  const { error } = await api.notifyTest(st.id ?? "");
                  setSaid(error ? t("Non è partita: {{e}}", { e: t(error) }) : t("Inviata: arriva fra qualche secondo."));
                })
              }
            >
              {t("Manda una prova")}
            </button>
            <button
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await pushOff(st.id);
                  setSt({ state: "off" });
                })
              }
            >
              {t("Disattiva")}
            </button>
          </div>
          {said && <p role="status">{said}</p>}
        </>
      );
  }
}

function Spaghetti({ info, run }: { info: NotifyInfo; run: (f: () => Promise<unknown>) => Promise<void> }) {
  const { t } = useTranslation();
  const { data } = useOverview(15000);
  const printers = (data?.machines ?? []).filter((m) => m.kind === "printer" && m.process === "fdm");
  const model = info.model;
  useEffect(() => {
    if (!model.running) return;
    const id = window.setInterval(() => void refreshNotify(), 2000);
    return () => window.clearInterval(id);
  }, [model.running]);
  if (!model.ready)
    return (
      <>
        <p>{t("FabCompass guarda la stampa con la fotocamera e ti avvisa. Le foto restano sul tuo PC.")}</p>
        {model.running ? (
          <p className="muted" role="status">
            {t("Scarico il modello… {{d}} di {{t}} MB", { d: Math.round(model.done / 1e6), t: model.total ? Math.round(model.total / 1e6) : "?" })}
          </p>
        ) : (
          <button type="button" className="btn btn-primary" onClick={() => void run(async () => { await api.watchDownload(); await refreshNotify(); })}>
            {t("Scarica il modello (circa 200 MB, una volta sola)")}
          </button>
        )}
        {model.error && <div className="status-err">{model.error}</div>}
      </>
    );
  return (
    <>
      <p>{t("Parte da solo a ogni stampa. Tieni accesa la luce: al buio la fotocamera non vede.")}</p>
      {data && !printers.length && <p className="muted">{t("Nessuna stampante collegata in rete.")}</p>}
      {printers.map((m) => {
        const w = info.watch[m.id] ?? { on: false, pause: false };
        const now = info.watching[m.id];
        const set = (on: boolean, pause: boolean) => void run(async () => setNotify(await api.notifyWatch(m.id, on, pause)));
        return (
          <div key={m.id} className="nt-printer">
            <Switch
              on={w.on}
              label={m.name ?? m.id}
              hint={!now ? undefined : now.error ? t(now.error) : now.state === "allarme" ? t("Sembra che la stampa si stia rovinando") : now.state === "in pausa" ? t("Stampa messa in pausa") : t("La sto guardando: {{n}} controlli", { n: now.checks })}
              onChange={(v) => set(v, w.pause)}
            />
            {w.on && <Switch on={w.pause} label={t("Mettila anche in pausa")} hint={t("Solo quando è quasi sicuro.")} onChange={(v) => set(true, v)} />}
          </div>
        );
      })}
      <p className="muted small">{t("È un aiuto, non una garanzia: può sbagliare o accorgersene tardi.")}</p>
    </>
  );
}

export default function NotifyPage({ phone = false }: { phone?: boolean }) {
  const { t, i18n } = useTranslation();
  const { info } = useNotify();
  const [err, setErr] = useState("");
  const [fresh] = useState(() => Number(localStorage.getItem("fabcompass.avvisi.visti") ?? 0));
  const last = info?.events[0]?.id;
  useEffect(() => {
    if (last) markSeen();
  }, [last]);
  async function run(f: () => Promise<unknown>) {
    setErr("");
    try {
      await f();
    } catch (e) {
      setErr(errText(e));
    }
  }
  if (!info) return <p className="muted">{t("Controllo lo stato…")}</p>;
  const when = (s: number) => {
    const d = new Date(s * 1000);
    const hm = d.toLocaleTimeString(i18n.language, { hour: "2-digit", minute: "2-digit" });
    return d.toDateString() === new Date().toDateString() ? hm : `${d.toLocaleDateString(i18n.language, { day: "numeric", month: "short" })} ${hm}`;
  };
  return (
    <div className="nt">
      <h1>{t("Notifiche")}</h1>
      {err && <div className="status-err" role="alert">{t(err)}</div>}
      <section className="panel">
        <h2>{phone ? t("Su questo telefono") : t("Su questo dispositivo")}</h2>
        <ThisDevice info={info} run={run} />
      </section>
      <section className="panel">
        <h2>{t("Ultimi avvisi")}</h2>
        {!info.events.length && <p className="muted">{t("Ancora nessuno. Qui compaiono stampe finite, pause ed errori.")}</p>}
        <ul className="nt-list">
          {info.events.slice(0, 20).map((e) => {
            const x = eventText(e, i18n.language);
            return (
              <li key={e.id} className={e.id > fresh ? "nt-new" : ""}>
                <Link to={eventPath(e, phone)}>
                  <strong>{x.title}</strong>
                  <time>{when(e.t)}</time>
                  <span>{x.body}</span>
                </Link>
              </li>
            );
          })}
        </ul>
        {info.events.length > 0 && (
          <button type="button" className="btn btn-ghost" onClick={() => void run(async () => setNotify(await api.notifyClear()))}>
            {t("Svuota l'elenco")}
          </button>
        )}
      </section>
      <section className="panel">
        <h2>{t("Controllo spaghetti")}</h2>
        <Spaghetti info={info} run={run} />
      </section>
      <section className="panel">
        <h2>{t("Di cosa ti avviso")}</h2>
        {KINDS.map(([k, label, hint]) => (
          <Switch key={k} on={info.kinds[k] !== false} label={t(label)} hint={t(hint)} onChange={(v) => void run(async () => setNotify(await api.notifyKind(k, v)))} />
        ))}
      </section>
      {info.devices.length > 0 && (
        <section className="panel">
          <h2>{t("Dispositivi che le ricevono")}</h2>
          {info.devices.map((d) => (
            <div key={d.id} className="nt-dev">
              <span>
                <strong>{d.name}</strong>
                <small>{d.error ? t(d.error) : t("dal {{d}}", { d: d.added })}</small>
              </span>
              <button type="button" className="btn btn-ghost" onClick={() => void run(async () => setNotify(await api.notifyRemove(d.id)))}>
                {t("Togli")}
              </button>
            </div>
          ))}
        </section>
      )}
      <p className="muted small">
        {t("Gli avvisi partono dal PC: deve restare acceso con FabCompass aperto e collegato a internet. Il testo viaggia cifrato: Apple e Google lo consegnano ma non lo leggono.")}{" "}
        <Link to="/accademia?lesson=fdm-32">{t("Guarda come si fa (slide animate)")}</Link>
      </p>
    </div>
  );
}
