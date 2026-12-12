import { useEffect, useRef, useState } from "react";
import Z1Camera from "./Z1Camera";
import Z1Files from "./Z1Files";
import FirstMoves, { firstMovesDone } from "./FirstMoves";
import ReadinessPanel from "../../components/Readiness";
import Z1Probe from "./Z1Probe";
import GuidedJob from "./GuidedJob";
import { useTranslation } from "react-i18next";
import { api, type CncMachineStatus } from "../../api/client";
import type { MachineProfile } from "../../types";

// Controllo manuale della Makera Z1 (scheda "Macchina" della CNC).
// Spunti dal pendant open source makera-z1-pendant (MIT), con i comandi
// verificati sul firmware ufficiale MakeraZ1Firmware:
// - posizione pezzo grande + "Azzera" per asse con "annulla" (G10 L20);
// - spostamento a passi (jog) accorciato ai limiti di corsa: un passo non
//   manda mai la macchina in allarme;
// - "Vai a" con il comando mostrato prima di inviarlo, rifiutato se fuori
//   corsa; "Alza la fresa" (G53 G0 Z-2);
// - luce e aspirazione con lo stato letto dalla macchina;
// - pausa/ripresa immediate e STOP sempre visibili.
// Tutto via REST: ogni azione apre un collegamento breve (la Z1 accetta
// piu' client insieme, anche Makera Studio).

const STEPS = [0.1, 1, 10];
const SPEEDS: { label: string; feed: number }[] = [
  { label: "Lenta", feed: 300 },
  { label: "Normale", feed: 1000 },
];
const POLL_MS = 2000;

type Axis = "x" | "y" | "z";

export default function MachineControl({
  machines,
  machineId,
  setMachineId,
  active,
}: {
  machines: MachineProfile[];
  machineId: string;
  setMachineId: (id: string) => void;
  // false = scheda nascosta: niente aggiornamento automatico.
  active: boolean;
}) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<CncMachineStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [auto, setAuto] = useState(true);
  const [step, setStep] = useState(1);
  const [feed, setFeed] = useState(1000);
  const [gotoVals, setGotoVals] = useState<Record<Axis, string>>({ x: "", y: "", z: "" });
  // Ultimo azzeramento: per "annulla" (valori pezzo precedenti).
  const [lastZero, setLastZero] = useState<Partial<Record<Axis, number>> | null>(null);
  const [feedOverride, setFeedOverride] = useState("");
  const [spindleOverride, setSpindleOverride] = useState("");
  const busyRef = useRef(false);

  const machine = machines.find((m) => m.id === machineId);

  // Collegamento: IP della macchina (null = mai collegata).
  const [conn, setConn] = useState<{ host: string | null; port: number } | null>(null);
  const [editConn, setEditConn] = useState(false);
  const [hostInput, setHostInput] = useState("");
  const [found, setFound] = useState<{ name: string; host: string; port: number; state: string | null }[] | null>(null);
  const [scanning, setScanning] = useState(false);
  const isMakera = (machine?.gcode_dialect ?? "") === "smoothieware";
  // Modello Makera dal profilo (2026-12-06): uscite e telecamera cambiano
  // fra Z1, Carvera e Carvera Air (engine services/cnc/makera_models.py).
  const mk = (machine?.makera ?? {}) as { model?: string; outputs?: string[]; camera?: boolean };
  const outs = mk.outputs ?? ["light", "vacuum", "air", "antistatic", "fan"];
  const short = mk.model === "C1" ? "Carvera" : mk.model === "CA1" ? "Carvera Air" : "Z1";

  useEffect(() => {
    setStatus(null);
    setError("");
    setLastZero(null);
    setConn(null);
    setFound(null);
    setEditConn(false);
    if (machineId === "") return;
    api
      .cncConnection(machineId)
      .then((c) => {
        setConn(c);
        setHostInput(c.host ?? "");
      })
      .catch(() => undefined);
  }, [machineId]);

  async function scan() {
    setScanning(true);
    setError("");
    try {
      setFound((await api.cncDiscover(3)).machines);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setScanning(false);
    }
  }

  async function saveConn(host: string, port = 2222) {
    setError("");
    try {
      setConn(await api.cncSetConnection(machineId, host, port));
      setEditConn(false);
      setFound(null);
      setStatus(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  const connected = !!conn?.host;

  // Aggiornamento automatico (solo con la scheda visibile e senza azioni
  // in corso): la posizione si vede muovere senza premere nulla.
  useEffect(() => {
    if (!active || !auto || machineId === "" || !connected || !isMakera) return;
    let stop = false;
    const tick = async () => {
      if (stop || busyRef.current) return;
      try {
        const st = await api.cncMachineStatus(machineId);
        if (!stop) {
          setStatus(st);
          setError("");
        }
      } catch (e) {
        if (!stop) setError(e instanceof Error ? e.message : String(e));
      }
    };
    void tick();
    const h = window.setInterval(() => void tick(), POLL_MS);
    return () => {
      stop = true;
      window.clearInterval(h);
    };
  }, [active, auto, machineId, connected, isMakera]);

  async function run(fn: () => Promise<CncMachineStatus | unknown>) {
    if (machineId === "" || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError("");
    try {
      const r = await fn();
      const st = r && typeof r === "object" && "state" in (r as object)
        ? (r as CncMachineStatus)
        : await api.cncMachineStatus(machineId);
      setStatus(st);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  // STOP e pausa immediata: partono SEMPRE, anche se un'altra azione e'
  // ancora in corso (collegamento separato: la Z1 accetta piu' client).
  async function urgent(fn: () => Promise<CncMachineStatus | unknown>) {
    if (machineId === "") return;
    setError("");
    try {
      const r = await fn();
      if (r && typeof r === "object" && "state" in (r as object)) setStatus(r as CncMachineStatus);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  const fmt = (v: number | undefined, d = 3): string =>
    typeof v === "number" && Number.isFinite(v) ? v.toFixed(d) : "–";

  const state = status?.state ?? "";
  const stateLc = state.toLowerCase();
  const idle = stateLc === "idle";
  const moving = stateLc === "run" || stateLc === "home" || stateLc === "jog";
  const held = stateLc === "hold" || stateLc === "pause";
  const alarm = stateLc === "alarm";
  const dotClass = alarm ? " status-dot-err" : held ? " status-dot-warn" : idle || moving ? " status-dot-ok" : "";
  const STATE_LABEL: Record<string, string> = {
    idle: t("Ferma, pronta"),
    run: t("In lavorazione"),
    hold: t("In pausa"),
    pause: t("In pausa"),
    alarm: t("Allarme"),
    home: t("Va all'origine"),
    wait: t("In attesa"),
    tool: t("Cambio utensile"),
    sleep: t("A riposo"),
  };
  const canMove = idle && !busy;

  function zero(axes: Axis[]) {
    if (!status) return;
    const prev: Partial<Record<Axis, number>> = {};
    const body: Partial<Record<Axis, number>> = {};
    axes.forEach((a) => {
      prev[a] = status.wpos["xyz".indexOf(a)];
      body[a] = 0;
    });
    setLastZero(prev);
    void run(() => api.cncMachineZero(machineId, body));
  }

  function undoZero() {
    if (!lastZero) return;
    const body = lastZero;
    setLastZero(null);
    void run(() => api.cncMachineZero(machineId, body));
  }

  function jog(axis: Axis, dir: 1 | -1) {
    setLastZero(null);
    void run(() => api.cncMachineJog(machineId, { [axis]: dir * step, feed }));
  }

  const gotoBody: Partial<Record<Axis, number>> = {};
  (["x", "y", "z"] as Axis[]).forEach((a) => {
    const n = Number.parseFloat(gotoVals[a].replace(",", "."));
    if (gotoVals[a].trim() !== "" && Number.isFinite(n)) gotoBody[a] = n;
  });
  const gotoPreview = Object.entries(gotoBody)
    .map(([a, v]) => `${a.toUpperCase()}${(v as number).toFixed(3)}`)
    .join(" ");

  const outputs = status?.outputs ?? {};

  return (
    <div className="cnc-control">
      {machines.length === 0 && (
        <div className="status-warn">{t("Nessuna macchina CNC disponibile: aggiungi un profilo CNC in Profili.")}</div>
      )}

      <div className="panel cnc-control-head">
        <label>
          {t("Macchina (CNC)")}
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            {machines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <div className="cnc-machine-state">
          <span className={"status-dot" + dotClass} />
          <span className="cnc-machine-state-name">
            {status ? STATE_LABEL[stateLc] ?? state : t("Non ancora letta")}
          </span>
          {busy && <span className="muted small">{t("Parlo con la macchina…")}</span>}
        </div>
        <label className="gen-check">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />{" "}
          {t("Aggiorna da solo")}
        </label>
        {!auto && (
          <button className="btn btn-secondary" disabled={busy} onClick={() => void run(() => api.cncMachineStatus(machineId))}>
            {t("Aggiorna stato")}
          </button>
        )}
        {machine !== undefined && (
          <div className="muted small">
            {t("Area di lavoro {{x}} × {{y}} mm, corsa Z {{z}} mm", { x: machine.bed.x, y: machine.bed.y, z: machine.bed.z })}
          </div>
        )}
      </div>

      {error !== "" && (
        <div className="status-err">
          {error}
          <div className="small">
            {t("Se l'errore si ripete, FabCompass non riesce a parlare con la macchina: controlla che sia accesa e collegata (USB o Wi-Fi).")}
          </div>
        </div>
      )}

      {machine !== undefined && !isMakera && (
        <div className="panel">
          <div className="empty">
            <div className="empty-title">{t("Controllo diretto non disponibile per questa macchina")}</div>
            <div className="empty-sub">
              {t("Il controllo da FabCompass (spostamenti, azzeramento, luce…) per ora funziona con le Makera Z1 e Carvera. Per questa macchina usa il suo programma di controllo; da FabCompass puoi preparare e scaricare il file.")}
            </div>
          </div>
        </div>
      )}

      {isMakera && (!connected || editConn) && (
        <div className="panel cnc-connect">
          <h3>{t("Collega la macchina")}</h3>
          <ol className="account-steps">
            <li>{t("Accendi la {{m}} e aspetta che finisca di andare all'origine (si muove da sola all'accensione).", { m: short })}</li>
            <li>{t("Il PC e la {{m}} devono essere sulla stessa rete Wi-Fi (la {{m}} si collega alla rete con l'app Makera).", { m: short })}</li>
            <li>{t("Premi «Cerca in rete» e scegli la tua macchina.")}</li>
          </ol>
          <button className="btn btn-primary" disabled={scanning || machineId === ""} onClick={() => void scan()}>
            {scanning ? t("Cerco… (3 s)") : t("Cerca in rete")}
          </button>
          {found !== null && found.length === 0 && (
            <div className="status-warn">
              {t("Nessuna Makera trovata. Alcuni router o il firewall di Windows bloccano la ricerca: inserisci l'indirizzo IP a mano (lo trovi nell'app Makera o nell'elenco dispositivi del router).")}
            </div>
          )}
          {found !== null && found.length > 0 && (
            <div className="cnc-found">
              {found.map((f) => (
                <button key={`${f.host}:${f.port}`} className="btn btn-secondary" onClick={() => void saveConn(f.host, f.port)}>
                  {f.name} · {f.host}
                  {f.state ? ` · ${f.state}` : ""}
                </button>
              ))}
            </div>
          )}
          <div className="guided-row">
            <label>
              {t("Oppure indirizzo IP")}
              <input type="text" value={hostInput} placeholder="192.168.1.50" onChange={(e) => setHostInput(e.target.value)} />
            </label>
            <button className="btn btn-secondary" disabled={hostInput.trim() === ""} onClick={() => void saveConn(hostInput.trim())}>
              {t("Collega")}
            </button>
            {editConn && (
              <button className="btn btn-ghost" onClick={() => setEditConn(false)}>
                {t("Annulla")}
              </button>
            )}
          </div>
          <div className="muted small">{t("FabCompass può restare collegato insieme a Makera Studio.")}</div>
        </div>
      )}

      {isMakera && connected && !editConn && (
      <>
      <div className="muted small cnc-conn-line">
        {t("Collegata a {{host}}", { host: conn?.host ?? "" })} ·{" "}
        <button className="btn-link" onClick={() => setEditConn(true)}>
          {t("Cambia")}
        </button>
      </div>

      {/* Sicurezza: sempre in alto e sempre visibili. */}
      <div className="panel cnc-safety">
        <button className="btn btn-danger cnc-stop" disabled={machineId === ""} onClick={() => void urgent(() => api.cncMachineStop(machineId))}>
          {t("STOP")}
        </button>
        <button className="btn btn-secondary" disabled={machineId === "" || !(moving || held || busy)} onClick={() => void urgent(() => (held ? api.cncMachineUnhold(machineId) : api.cncMachineHold(machineId)))}>
          {held ? t("Riprendi") : t("Pausa immediata")}
        </button>
        {alarm && (
          <button className="btn btn-secondary" disabled={busy} onClick={() => void run(() => api.cncMachineClearAlarm(machineId))}>
            {t("Sblocca dopo l'allarme")}
          </button>
        )}
        <button className="btn btn-ghost" disabled={busy || !(idle || alarm)} onClick={() => void run(() => api.cncMachineHome(machineId))}>
          {t("Vai all'origine macchina (home)")}
        </button>
        <div className="muted small">
          {alarm
            ? t("In allarme la macchina non si muove: controlla cosa è successo, poi «Sblocca» e di solito «Vai all'origine».")
            : t("STOP ferma tutto subito (poi serve sbloccare). «Pausa immediata» ferma il movimento e permette di riprendere.")}
        </div>
      </div>

      {machineId && <ReadinessPanel machineId={machineId} />}

      {/* Prima volta: primi movimenti guidati (2026-11-25), aperto finche'
          non si arriva in fondo una volta. */}
      <details className="panel first-moves" open={!firstMovesDone()}>
        <summary>{t("Prima volta con la CNC? Primi movimenti guidati")}</summary>
        <FirstMoves machineId={machineId} status={status} busy={busy} run={(fn) => void run(fn)} />
      </details>

      <Z1Probe machineId={machineId} model={mk.model ?? "Z1P"} status={status} busy={busy} run={(fn) => void run(fn)} />

      {/* Lavoro guidato (2026-11-27): sonda, pezzo, zeri, prova in aria, lavoro */}
      <details className="panel first-moves guided-job">
        <summary>{t("Lavoro guidato con la {{m}}: dalla sonda al pezzo finito", { m: short })}</summary>
        <GuidedJob machineId={machineId} outputs={outs} status={status} busy={busy} run={(fn) => void run(fn)} />
      </details>

      {mk.camera !== false && <Z1Camera machineId={machineId} />}

      <Z1Files machineId={machineId} />

      <div className="cnc-control-grid">
        <div className="panel">
          <h3>{t("Posizione")}</h3>
          <div className="cnc-dro">
            {(["x", "y", "z"] as Axis[]).map((a, i) => (
              <div className="cnc-dro-row" key={a}>
                <span className="cnc-dro-axis">{a.toUpperCase()}</span>
                <span className="cnc-dro-work">{fmt(status?.wpos[i])}</span>
                <span className="cnc-dro-mach muted small" title={t("Posizione macchina (MPos, mm)")}>
                  {fmt(status?.mpos[i])}
                </span>
                <button className="btn btn-ghost" disabled={!canMove} onClick={() => zero([a])}>
                  {t("Azzera")}
                </button>
              </div>
            ))}
          </div>
          <div className="cnc-dro-actions">
            <button className="btn btn-secondary" disabled={!canMove} onClick={() => zero(["x", "y"])}>
              {t("Azzera X e Y")}
            </button>
            {lastZero && (
              <button className="btn btn-ghost" disabled={!canMove} onClick={undoZero}>
                {t("Annulla azzeramento")}
              </button>
            )}
          </div>
          <div className="muted small">
            {t("Il numero grande è la posizione rispetto al pezzo (lo «zero» che hai scelto); quello piccolo è la posizione della macchina. Porta la fresa sull'angolo del pezzo e premi «Azzera».")}
          </div>
        </div>

        <div className="panel">
          <h3>{t("Sposta la fresa")}</h3>
          <div className="guided-row">
            <label>
              {t("Passo")}
              <div className="seg">
                {STEPS.map((s) => (
                  <button type="button" key={s} className={step === s ? "active" : ""} onClick={() => setStep(s)}>
                    {s} mm
                  </button>
                ))}
              </div>
            </label>
            <label>
              {t("Velocità")}
              <div className="seg">
                {SPEEDS.map((s) => (
                  <button type="button" key={s.feed} className={feed === s.feed ? "active" : ""} onClick={() => setFeed(s.feed)}>
                    {t(s.label)}
                  </button>
                ))}
              </div>
            </label>
          </div>
          <div className="cnc-jog">
            <div className="cnc-jog-xy">
              <span />
              <button className="btn btn-secondary" disabled={!canMove} onClick={() => jog("y", 1)}>Y+</button>
              <span />
              <button className="btn btn-secondary" disabled={!canMove} onClick={() => jog("x", -1)}>X−</button>
              <span className="cnc-jog-center muted small">{step} mm</span>
              <button className="btn btn-secondary" disabled={!canMove} onClick={() => jog("x", 1)}>X+</button>
              <span />
              <button className="btn btn-secondary" disabled={!canMove} onClick={() => jog("y", -1)}>Y−</button>
              <span />
            </div>
            <div className="cnc-jog-z">
              <button className="btn btn-secondary" disabled={!canMove} onClick={() => jog("z", 1)}>{t("Z+ (su)")}</button>
              <button className="btn btn-secondary" disabled={!canMove} onClick={() => jog("z", -1)}>{t("Z− (giù)")}</button>
              <button className="btn btn-ghost" disabled={!canMove} onClick={() => void run(() => api.cncMachineSafeZ(machineId))}>
                {t("Alza la fresa")}
              </button>
            </div>
          </div>
          <div className="muted small">
            {canMove
              ? t("Vicino al pezzo usa passi piccoli (0.1 mm). Se un passo supera la corsa, la fresa si ferma al limite senza mandare la macchina in allarme.")
              : t("I movimenti si attivano quando la macchina è ferma e pronta.")}
          </div>
        </div>

        <div className="panel">
          <h3>{t("Vai a una posizione")}</h3>
          <div className="guided-row">
            {(["x", "y", "z"] as Axis[]).map((a) => (
              <label key={a}>
                {a.toUpperCase()} (mm)
                <input
                  type="number"
                  step={0.1}
                  value={gotoVals[a]}
                  placeholder={t("invariato")}
                  onChange={(e) => setGotoVals((v) => ({ ...v, [a]: e.target.value }))}
                />
              </label>
            ))}
          </div>
          {gotoPreview && (
            <div className="muted small">
              {t("Comando che invierò: {{cmd}}", { cmd: `G90 G0 ${gotoPreview}` })}
            </div>
          )}
          <button
            className="btn btn-secondary"
            disabled={!canMove || gotoPreview === ""}
            onClick={() => {
              setLastZero(null);
              void run(() => api.cncMachineGoto(machineId, gotoBody));
            }}
          >
            {t("Vai")}
          </button>
          <div className="muted small">
            {t("Le quote sono rispetto allo zero del pezzo. Se la Z deve salire, la fresa sale prima di spostarsi; se deve scendere, scende per ultima.")}
          </div>
        </div>

        <div className="panel">
          <h3>{outs.includes("vacuum") ? t("Luce e aspirazione") : t("Luce e ventola")}</h3>
          <div className="cnc-outputs">
            {outs.includes("light") && <button
              className={"btn " + (outputs.light ? "btn-primary" : "btn-secondary")}
              disabled={busy || machineId === ""}
              onClick={() => void run(() => api.cncMachineOutput(machineId, "light", !outputs.light))}
            >
              {outputs.light ? t("Luce accesa") : t("Luce spenta")}
            </button>}
            {outs.includes("vacuum") && <button
              className={"btn " + (outputs.vacuum ? "btn-primary" : "btn-secondary")}
              disabled={busy || machineId === ""}
              title={mk.model === "C1"
                ? t("Aspiratore della Carvera: tira via polvere e trucioli mentre fresi.")
                : t("Uscita extra della Z1 (Extend output): serve solo se ci hai collegato un aspiratore.")}
              onClick={() => void run(() => api.cncMachineOutput(machineId, "vacuum", !outputs.vacuum))}
            >
              {outputs.vacuum ? t("Aspirazione accesa") : t("Aspirazione spenta")}
            </button>}
            {outs.includes("air") && <button
              className={"btn " + (outputs.air ? "btn-primary" : "btn-secondary")}
              disabled={busy || machineId === ""}
              title={mk.model === "C1"
                ? t("Aria compressa sul pezzo (serve il compressore collegato alla Carvera): tiene via i trucioli dalla fresa.")
                : t("Soffio d'aria dal mandrino sul pezzo: tiene via i trucioli dalla fresa.")}
              onClick={() => void run(() => api.cncMachineOutput(machineId, "air", !outputs.air))}
            >
              {outputs.air ? t("Soffio d'aria acceso") : t("Soffio d'aria spento")}
            </button>}
            {outs.includes("antistatic") && <button
              className={"btn " + (outputs.antistatic ? "btn-primary" : "btn-secondary")}
              disabled={busy || machineId === ""}
              title={t("Ionizzatore antistatico: toglie l'elettricità statica che fa attaccare i trucioli (plastica, acrilico).")}
              onClick={() => void run(() => api.cncMachineOutput(machineId, "antistatic", !outputs.antistatic))}
            >
              {outputs.antistatic ? t("Ionizzatore acceso") : t("Ionizzatore spento")}
            </button>}
            {outs.includes("fan") && <button
              className={"btn " + (outputs.fan ? "btn-primary" : "btn-secondary")}
              disabled={busy || machineId === ""}
              title={t("Ventola della macchina: raffredda l'elettronica e l'interno della {{m}}.", { m: short })}
              onClick={() => void run(() => api.cncMachineOutput(machineId, "fan", !outputs.fan))}
            >
              {outputs.fan ? t("Ventola macchina accesa") : t("Ventola macchina spenta")}
            </button>}
          </div>
          <div className="muted small">{t("Lo stato è quello letto dalla macchina.")}</div>
        </div>

        <div className="panel">
          <h3>{t("Durante la lavorazione")}</h3>
          {status?.progress != null && (
            <div className="cnc-machine-value">{t("Avanzamento {{p}} %", { p: Math.round(status.progress[1] ?? 0) })}</div>
          )}
          <div className="cnc-btn-grid">
            <button className="btn btn-secondary" disabled={busy || stateLc !== "run"} onClick={() => void run(() => api.cncMachinePause(machineId))}>
              {t("Metti in pausa il lavoro")}
            </button>
            <button className="btn btn-secondary" disabled={busy || stateLc !== "pause"} onClick={() => void run(() => api.cncMachineResume(machineId))}>
              {t("Riprendi il lavoro")}
            </button>
          </div>
          <div className="guided-row">
            <label>
              {t("Velocità di avanzamento (%)")}
              <input type="number" min={10} max={1000} value={feedOverride} placeholder={fmt(status?.feed[2], 0)} onChange={(e) => setFeedOverride(e.target.value)} />
            </label>
            <label>
              {t("Velocità mandrino (%)")}
              <input type="number" min={50} max={200} value={spindleOverride} placeholder={fmt(status?.spindle[2], 0)} onChange={(e) => setSpindleOverride(e.target.value)} />
            </label>
          </div>
          <button
            className="btn btn-secondary"
            disabled={busy || (feedOverride.trim() === "" && spindleOverride.trim() === "")}
            onClick={() =>
              void run(() =>
                api.cncMachineOverrides(
                  machineId,
                  feedOverride.trim() === "" ? undefined : Number.parseInt(feedOverride, 10),
                  spindleOverride.trim() === "" ? undefined : Number.parseInt(spindleOverride, 10),
                ),
              )
            }
          >
            {t("Applica le regolazioni")}
          </button>
          <div className="muted small">
            {t("100 % = velocità prevista dal file. Avanzamento 10–1000 %, mandrino 50–200 % (limiti della macchina). Lascia vuoto per non cambiare.")}
          </div>
        </div>
      </div>
      </>
      )}
    </div>
  );
}
