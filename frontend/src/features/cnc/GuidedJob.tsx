import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type CncMachineStatus, type Z1Play, type Z1Transfer } from "../../api/client";
import type { Job, Tool } from "../../types";
import Wizard from "../../components/Wizard";
import { toolName } from "./Z1Probe";

// «Lavoro guidato con la Z1» (2026-11-27, richiesta dell'utente: dalla sonda
// al lavoro finito, con il pezzo fissato in modo visuale, la prova in aria e
// la scelta della fresa). Passi:
// 1 il lavoro e la fresa da montare; 2 fissa il pezzo (animazione);
// 3 monta la sonda (M6 T0, «Continua» = M490.2, riconosciuta da |T:0|);
// 4 angolo del pezzo = origine X/Y (puntatore laser della sonda, G10 L20);
// 5 zero Z con la sonda (G38.2: se non tocca l'origine non cambia);
// 6 monta la fresa (M6 T1, misurata dal tastatore automatico);
// 7 prova in aria (stesso lavoro +10 mm, mandrino spento);
// 8 il lavoro vero. I lavori partono dalla memoria della Z1 (invio + play,
// gli stessi controlli di «Programmi nella macchina"). Pausa e STOP sono
// sempre di chi sta alla macchina: qui ci sono anche, ma non si premono da
// soli. Fonti dei comandi: vedi makera_link.tool_change / probe_z.

const POLL_MS = 1000;
const LIFT = 10;
const FEEDS = { lenta: 300, normale: 1000 };
const PLAYING: Z1Play["phase"][] = ["starting", "running", "paused", "tool", "finishing"];
const SENDING: Z1Transfer["phase"][] = ["start", "upload", "verify"];

type Run = { kind: "aria" | "vero"; jobId: string; phase: "prepare" | "send" | "play" | "end"; error?: string };

function isProbe(n: number | undefined): boolean {
  return n === 0 || n === 9999 || (n !== undefined && n >= 999990);
}

export default function GuidedJob({
  machineId,
  outputs = ["light", "vacuum", "air", "antistatic", "fan"],
  status,
  busy,
  run,
}: {
  machineId: string;
  // uscite del modello (Carvera Air: niente aria, niente ionizzatore)
  outputs?: string[];
  status: CncMachineStatus | null;
  busy: boolean;
  run: (fn: () => Promise<unknown>) => void;
}) {
  const { t } = useTranslation();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [jobId, setJobId] = useState("");
  const [bounds, setBounds] = useState<{ width: number; height: number; max_x: number; max_y: number } | null>(null);
  const [checks, setChecks] = useState<boolean[]>([false, false, false, false]);
  const [zeroXY, setZeroXY] = useState(false);
  const [zeroZ, setZeroZ] = useState(false);
  const [airOk, setAirOk] = useState(false);
  const [finalChecks, setFinalChecks] = useState<boolean[]>([false, false, false]);
  // soffio d'aria sul pezzo durante il lavoro (M7): di serie acceso
  const [blow, setBlow] = useState(true);
  const [ionize, setIonize] = useState(false);
  const [job, setRunJob] = useState<Run | null>(null);
  const [transfer, setTransfer] = useState<Z1Transfer | null>(null);
  const [play, setPlay] = useState<Z1Play | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .jobs()
      .then((js) => {
        const ok = js
          .filter((j) => j.process === "cnc" && j.machine_id === machineId && !!j.gcode_path && !j.name.startsWith("aria-"))
          .reverse();
        setJobs(ok);
        setJobId((cur) => cur || ok[0]?.id || "");
      })
      .catch(() => undefined);
    api.tools().then(setTools).catch(() => undefined);
  }, [machineId]);

  const sel = jobs.find((j) => j.id === jobId);
  // frese scritte nel G-code dalle Idee e dalla Spianatura (commento
  // "; FabCompass - fresa piatta da 3.175 mm" / "fresa a V 60°") o nel nome
  const [codeTools, setCodeTools] = useState<Tool[]>([]);
  useEffect(() => {
    setCodeTools([]);
    if (!sel) return;
    const fromText = (txt: string): Tool[] => {
      const out: Tool[] = [];
      for (const m of txt.matchAll(/fresa piatta da ([\d.]+) mm/gi))
        out.push({ id: `flat${m[1]}`, name: m[0], type: "endmill", diameter: Number(m[1]), flute_count: 2 } as Tool);
      for (const m of txt.matchAll(/fresa a V (\d+)/gi))
        out.push({ id: `v${m[1]}`, name: m[0], type: "vbit", diameter: 6, angle: Number(m[1]), flute_count: 1 } as Tool);
      const seen = new Set<string>();
      return out.filter((x) => (seen.has(x.id) ? false : (seen.add(x.id), true)));
    };
    api
      .gcode(sel.id)
      .then((g) => {
        const head = g.split("\n").slice(0, 60).join("\n");
        let found = fromText(head);
        if (!found.length) {
          const m = sel.name.match(/fresa([\d.]+)/i);
          if (m) found = fromText(`fresa piatta da ${m[1]} mm`);
          else if (/_V$/.test(sel.name)) found = fromText("fresa a V 60");
        }
        setCodeTools(found);
      })
      .catch(() => undefined);
  }, [sel]);
  useEffect(() => {
    setBounds(null);
    if (!jobId) return;
    api
      .importPreview("cnc", jobId)
      .then((p) => setBounds(((p as unknown as { bounds?: typeof bounds }).bounds) ?? null))
      .catch(() => undefined);
  }, [jobId]);

  const usedTools = useMemo(() => {
    const ids = Array.from(new Set((sel?.operations ?? []).map((o) => o.tool_id)));
    if (!ids.length) return codeTools;
    return ids.map((id) => tools.find((x) => x.id === id) ?? ({ id, name: id, type: "endmill", diameter: 3 } as Tool));
  }, [sel, tools, codeTools]);
  const depth = Math.max(0, ...(sel?.operations ?? []).map((o) => o.depth || 0));
  const oneTool = usedTools.length <= 1;

  // -- stato della macchina
  const stateLc = (status?.state ?? "").toLowerCase();
  const ready = stateLc === "idle" && !busy && !(job && job.phase !== "end");
  const active = status?.tool?.[0];
  const waitingTool = stateLc === "tool";
  const wpos = status?.wpos ?? [];

  // -- invio + avvio dalla memoria, seguiti fino alla fine
  async function launch(kind: "aria" | "vero") {
    if (!sel) return;
    setError("");
    setPlay(null);
    setTransfer(null);
    try {
      setRunJob({ kind, jobId: sel.id, phase: "prepare" });
      const target = kind === "aria" ? await api.cncAirCut(sel.id, LIFT) : sel;
      setRunJob({ kind, jobId: target.id, phase: "send" });
      setTransfer(await api.cncFileUploadJob(machineId, target.id, undefined, blow && outputs.includes("air"), ionize && outputs.includes("antistatic")));
    } catch (e) {
      setRunJob(null);
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  // invio: quando è ricontrollato parte il programma
  useEffect(() => {
    if (!job || job.phase !== "send") return;
    const h = window.setInterval(async () => {
      try {
        const tr = await api.cncFileTransfer(machineId);
        setTransfer(tr);
        if (tr.phase === "error") {
          setRunJob(null);
          setError(tr.error ?? t("Invio non riuscito."));
        } else if (tr.phase === "done" && tr.path) {
          setRunJob((r) => (r ? { ...r, phase: "play" } : r));
          setPlay(await api.cncFilePlay(machineId, tr.path));
        } else if (!SENDING.includes(tr.phase) && tr.phase !== "done") {
          setRunJob(null);
        }
      } catch (e) {
        setRunJob(null);
        setError(e instanceof Error ? e.message : String(e));
      }
    }, 700);
    return () => window.clearInterval(h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.phase, machineId]);

  // avanzamento del programma
  useEffect(() => {
    if (!job || job.phase !== "play") return;
    const h = window.setInterval(async () => {
      try {
        const p = await api.cncFilePlayState(machineId);
        setPlay(p);
        if (!PLAYING.includes(p.phase)) setRunJob((r) => (r ? { ...r, phase: "end" } : r));
      } catch {
        /* collegamento momentaneo: si riprova */
      }
    }, POLL_MS);
    return () => window.clearInterval(h);
  }, [job, machineId]);

  const finished = (kind: "aria" | "vero") =>
    job?.kind === kind && job.phase === "end" && play?.phase === "completed";
  const runBox = (kind: "aria" | "vero") =>
    job?.kind === kind ? (
      <div className="guided-run">
        {job.phase === "prepare" && <div className="muted small">{t("Preparo il programma…")}</div>}
        {job.phase === "send" && (
          <div className="muted small">
            {t("Lo mando alla macchina e lo ricontrollo…")}{" "}
            {transfer?.total ? `${Math.round(((transfer.done ?? 0) / transfer.total) * 100)}%` : ""}
          </div>
        )}
        {(job.phase === "play" || job.phase === "end") && play && (
          <>
            <div className="guided-progress">
              <div style={{ width: `${Math.max(0, Math.min(100, play.percent ?? 0))}%` }} />
            </div>
            <div className="small">
              {play.phase === "completed"
                ? t("Finito.")
                : play.phase === "stopped"
                  ? t("Fermato.")
                  : play.phase === "failed" || play.phase === "lost" || play.phase === "unverified"
                    ? t("Interrotto: {{why}}", { why: play.error ?? play.phase })
                    : play.phase === "paused"
                      ? t("In pausa.")
                      : t("In corso: {{p}}%", { p: Math.round(play.percent ?? 0) })}
            </div>
            {PLAYING.includes(play.phase) && (
              <div className="conn-actions">
                {play.phase === "paused" ? (
                  <button type="button" className="btn btn-secondary" onClick={() => void api.cncMachineResume(machineId)}>
                    {t("Riprendi")}
                  </button>
                ) : (
                  <button type="button" className="btn btn-secondary" onClick={() => void api.cncMachinePause(machineId)}>
                    {t("Pausa")}
                  </button>
                )}
                <button type="button" className="btn btn-danger" onClick={() => void api.cncMachineStop(machineId)}>
                  STOP
                </button>
              </div>
            )}
          </>
        )}
      </div>
    ) : null;

  // -- frese: cosa montare
  function toolAdvice(x: Tool): string {
    const d = String(x.diameter).replace(".", ",");
    if (x.type === "vbit")
      return t("Punta a V da {{a}}° (per incidere scritte e linee). Nel kit Makera: la punta a V da incisione.", { a: x.angle ?? 60 });
    if (x.type === "drill") return t("Punta da trapano da {{d}} mm (solo fori dritti).", { d });
    if (x.type === "ballnose") return t("Fresa a punta tonda da {{d}} mm (per i rilievi 3D).", { d });
    if (Math.abs(x.diameter - 3) < 0.3)
      return t("Fresa piatta da 3,175 mm (1/8\"), {{f}} taglienti: è quella del kit della Z1. Per legno e plastica.", { f: x.flute_count || 2 });
    return t("Fresa piatta da {{d}} mm, {{f}} taglienti.", { d, f: x.flute_count || 2 });
  }

  // -- pulsantiera semplice (passi 4 e 5)
  const [jogStep, setJogStep] = useState(10);
  const jogFeed = jogStep >= 10 ? FEEDS.normale : FEEDS.lenta;
  const pad = (withZ: boolean) => (
    <div className="guided-pad">
      <div className="seg">
        {[10, 1, 0.1].map((s) => (
          <button key={s} type="button" className={jogStep === s ? "active" : ""} onClick={() => setJogStep(s)}>
            {String(s).replace(".", ",")} mm
          </button>
        ))}
      </div>
      <div className="cnc-jog-xy">
        <span />
        <button className="btn btn-secondary" disabled={!ready} onClick={() => run(() => api.cncMachineJog(machineId, { y: jogStep, feed: jogFeed }))}>Y+</button>
        <span />
        <button className="btn btn-secondary" disabled={!ready} onClick={() => run(() => api.cncMachineJog(machineId, { x: -jogStep, feed: jogFeed }))}>X−</button>
        <span className="cnc-jog-center muted small">{String(jogStep).replace(".", ",")} mm</span>
        <button className="btn btn-secondary" disabled={!ready} onClick={() => run(() => api.cncMachineJog(machineId, { x: jogStep, feed: jogFeed }))}>X+</button>
        <span />
        <button className="btn btn-secondary" disabled={!ready} onClick={() => run(() => api.cncMachineJog(machineId, { y: -jogStep, feed: jogFeed }))}>Y−</button>
        <span />
      </div>
      {withZ && (
        <div className="cnc-jog-z">
          <button className="btn btn-secondary" disabled={!ready} onClick={() => run(() => api.cncMachineJog(machineId, { z: jogStep, feed: jogFeed }))}>
            {t("Z+ (su)")}
          </button>
          <button className="btn btn-secondary" disabled={!ready} onClick={() => run(() => api.cncMachineJog(machineId, { z: -jogStep, feed: jogFeed }))}>
            {t("Z− (giù)")}
          </button>
        </div>
      )}
      <div className="muted small">
        {t("Posizione pezzo: X {{x}} · Y {{y}} · Z {{z}}", {
          x: (wpos[0] ?? NaN).toFixed(1),
          y: (wpos[1] ?? NaN).toFixed(1),
          z: (wpos[2] ?? NaN).toFixed(1),
        })}
      </div>
    </div>
  );

  const toolBox = (want: number, label: string) => {
    const ok = want === 0 ? isProbe(active) : active === want;
    return (
      <>
        <div className={"z1-probe-live" + (ok ? " is-probe" : "")}>
          <span className="muted small">{t("Ora nel mandrino c'è:")}</span> <strong>{status ? toolName(active, t) : t("non letto")}</strong>
          {ok && <div className="status-ok small">{t("Riconosciuto: si va avanti.")}</div>}
        </div>
        {!ok && !waitingTool && (
          <button type="button" className="btn btn-primary" disabled={!ready} onClick={() => run(() => api.cncToolChange(machineId, want))}>
            {label}
          </button>
        )}
        {waitingTool && (
          <div className="status-warn">
            <ToolAnim probe={want === 0} />
            <div>
              {want === 0
                ? t("La macchina aspetta la sonda: tieni il collare, premi la leva, sfila quello che c'è, infila la sonda fino in fondo e rilascia la leva.")
                : t("La macchina aspetta la fresa: togli la sonda (premi la leva), infila la fresa con il codolo dentro per circa 2 cm e rilascia la leva.")}
            </div>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => run(() => api.cncToolConfirm(machineId))}>
              {t("Montata, continua")}
            </button>
            <div className="muted small">
              {want === 0
                ? t("Dopo «Continua» la macchina calibra la sonda da sola (si muove verso il tastatore).")
                : t("Dopo «Continua» la macchina misura la fresa sul tastatore automatico: lo zero Z del pezzo resta giusto.")}
            </div>
          </div>
        )}
        {!ready && !waitingTool && !ok && <div className="muted small">{t("Aspetta che la macchina sia ferma e pronta.")}</div>}
      </>
    );
  };

  const W = bounds ? Math.ceil(bounds.max_x + 3) : null;
  const H = bounds ? Math.ceil(bounds.max_y + 3) : null;

  return (
    <Wizard
      steps={[
        {
          title: t("Il lavoro e la fresa"),
          help: t("Scegli il lavoro preparato in FabCompass: ti dico quanto deve essere grande il pezzo e quale fresa montare."),
          canNext: !!sel && oneTool,
          blockedHint: !sel ? t("Prepara prima un lavoro (Idee, Spianatura, PCB o un tuo disegno).") : t("Per ora la guida fa lavori con una fresa sola."),
          content: (
            <>
              {jobs.length === 0 ? (
                <div className="muted">{t("Nessun lavoro pronto: preparane uno nelle altre schede CNC, poi torna qui.")}</div>
              ) : (
                <label>
                  {t("Lavoro")}
                  <select value={jobId} onChange={(e) => setJobId(e.target.value)}>
                    {jobs.map((j) => (
                      <option key={j.id} value={j.id}>
                        {j.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {sel && (
                <>
                  {W && H && (
                    <div>
                      {t("Pezzo: almeno {{w}} × {{h}} mm", { w: W, h: H })}
                      {depth > 0 && " · " + t("spesso almeno {{d}} mm", { d: String(Math.ceil(depth * 10) / 10).replace(".", ",") })}
                    </div>
                  )}
                  <div className="muted small">
                    {t("L'origine del lavoro è l'angolo in basso a sinistra del pezzo, sulla sua superficie: i passi dopo la mettono lì.")}
                  </div>
                  <h4>{t("Quale fresa montare")}</h4>
                  <ul>
                    {usedTools.map((x) => (
                      <li key={x.id}>
                        <ToolIcon type={x.type} /> {toolAdvice(x)}
                      </li>
                    ))}
                  </ul>
                  {!oneTool && (
                    <div className="hint-warn">
                      {t("Questo lavoro usa {{n}} frese diverse. La guida per ora fa un lavoro con una fresa sola: nelle Idee CNC ogni fresa ha già il suo file.", { n: usedTools.length })}
                    </div>
                  )}
                </>
              )}
            </>
          ),
        },
        {
          title: t("Fissa il pezzo"),
          help: t("Un pezzo che si muove rovina il lavoro e può rompere la fresa: va fissato bene, ma senza mettere niente dove passerà la fresa."),
          canNext: checks.every(Boolean),
          blockedHint: t("Spunta tutte le voci."),
          content: (
            <>
              <ClampAnim w={W} h={H} />
              <div className="first-moves-checks">
                {[
                  t("Il pezzo è appoggiato piatto sul piano e spinto contro la staffa a L, nell'angolo in basso a sinistra (davanti a sinistra)."),
                  t("La staffa a L è fissata con i perni da 4 mm e le viti M5; l'angolo opposto del pezzo è bloccato con i morsetti superiori."),
                  t("Morsetti e viti stanno fuori dal rettangolo rosso (dove lavora la fresa), con qualche millimetro di margine."),
                  t("Se spingo il pezzo con un dito non si muove."),
                ].map((c, i) => (
                  <label key={i} className="check">
                    <input type="checkbox" checked={checks[i]} onChange={(e) => setChecks((cur) => cur.map((v, j) => (j === i ? e.target.checked : v)))} /> {c}
                  </label>
                ))}
              </div>
              <div className="muted small">
                {t("Pezzi sottili o piccoli: va bene anche il nastro biadesivo largo sotto tutto il pezzo (premi forte per qualche secondo).")}
              </div>
            </>
          ),
        },
        {
          title: t("Monta la sonda"),
          help: t("La sonda serve a trovare la superficie del pezzo. La macchina va al cambio utensile e aspetta che tu la monti."),
          canNext: isProbe(active),
          blockedHint: t("Monta la sonda: deve risultare «sonda cablata»."),
          content: toolBox(0, t("Chiedi la sonda (la macchina si muove)")),
        },
        {
          title: t("L'angolo del pezzo (X e Y)"),
          help: t("Porta il puntino laser della sonda esattamente sull'angolo in basso a sinistra del pezzo: quello diventa lo zero X e Y del lavoro."),
          canNext: zeroXY,
          blockedHint: t("Azzera X e Y sull'angolo."),
          content: (
            <>
              <CornerAnim />
              <div className="muted small">
                {t("Il puntino non si vede? Fai doppio clic sul corpo della sonda: si accende il laser. Tieni la sonda qualche centimetro sopra il pezzo: prima passi da 10 mm, vicino all'angolo da 1 e da 0,1 mm.")}
              </div>
              {pad(true)}
              <button
                type="button"
                className="btn btn-primary"
                disabled={!ready || !isProbe(active)}
                onClick={() => {
                  setZeroXY(true);
                  run(() => api.cncMachineZero(machineId, { x: 0, y: 0 }));
                }}
              >
                {t("Il puntino è sull'angolo: azzera X e Y")}
              </button>
              {zeroXY && <div className="status-ok small">{t("Fatto: l'angolo è lo zero X e Y.")}</div>}
            </>
          ),
        },
        {
          title: t("Zero Z con la sonda"),
          help: t("La sonda scende piano finché tocca il pezzo: quel punto diventa lo zero Z (la superficie)."),
          canNext: zeroZ,
          blockedHint: t("Premi «Tocca il pezzo»."),
          content: (
            <>
              <ProbeAnim />
              <button type="button" className="btn btn-secondary" disabled={!ready} onClick={() => run(() => api.cncMachineGoto(machineId, { x: 10, y: 10 }))}>
                {t("Spostati 10 mm dentro il pezzo")}
              </button>
              <div className="muted small">
                {t("Poi abbassa la sonda con Z− finché è 5-10 mm sopra il pezzo (non di più: scende al massimo 30 mm).")}
              </div>
              {pad(true)}
              <button
                type="button"
                className="btn btn-primary"
                disabled={!ready || !isProbe(active)}
                onClick={() =>
                  run(async () => {
                    const r = await api.cncProbeZ(machineId, 30, 150);
                    setZeroZ(true);
                    return r;
                  })
                }
              >
                {t("Tocca il pezzo (la sonda scende piano)")}
              </button>
              {zeroZ && <div className="status-ok small">{t("Zero Z trovato: la sonda è risalita di 5 mm sopra il pezzo.")}</div>}
            </>
          ),
        },
        {
          title: t("Monta la fresa"),
          help: t("Ora al posto della sonda va la fresa del lavoro. Lo zero del pezzo resta: la macchina misura la fresa da sola."),
          canNext: active === 1,
          blockedHint: t("Monta la fresa: deve risultare «la fresa n. 1»."),
          content: (
            <>
              {usedTools[0] && (
                <div>
                  <ToolIcon type={usedTools[0].type} /> {toolAdvice(usedTools[0])}
                </div>
              )}
              {toolBox(1, t("Chiedi la fresa (la macchina si muove)"))}
            </>
          ),
        },
        {
          title: t("Prova in aria"),
          help: t("Lo stesso lavoro {{mm}} mm più in alto e con la fresa ferma: guardi il percorso sopra il pezzo senza tagliare niente.", { mm: LIFT }),
          canNext: airOk,
          blockedHint: t("Fai la prova e conferma che il percorso va bene."),
          content: (
            <>
              <div className="muted small">
                {t("Guarda soprattutto: che stia tutto sopra il pezzo, che non passi sopra a morsetti e viti, che parta dall'angolo giusto. Se qualcosa non va premi STOP.")}
              </div>
              <button type="button" className="btn btn-primary" disabled={!ready || !sel} onClick={() => void launch("aria")}>
                {t("Avvia la prova in aria")}
              </button>
              {runBox("aria")}
              {error && <div className="status-err small">{error}</div>}
              {(finished("aria") || airOk) && (
                <label className="check">
                  <input type="checkbox" checked={airOk} onChange={(e) => setAirOk(e.target.checked)} />{" "}
                  {t("Il percorso è giusto: sopra il pezzo e lontano dai morsetti.")}
                </label>
              )}
            </>
          ),
        },
      ]}
      finishLabel={t("Ultimo passo")}
      final={{
        title: t("Il lavoro vero"),
        content: (
          <div className="panel">
            <div className="first-moves-checks">
              {[
                t("Occhiali di protezione, capelli raccolti, niente maniche larghe vicino alla fresa."),
                t("Aspirazione accesa (o aspirapolvere pronto): i trucioli coprono il pezzo."),
                t("Resto vicino alla macchina per tutto il lavoro, con la mano pronta su STOP."),
              ].map((c, i) => (
                <label key={i} className="check">
                  <input type="checkbox" checked={finalChecks[i]} onChange={(e) => setFinalChecks((cur) => cur.map((v, j) => (j === i ? e.target.checked : v)))} /> {c}
                </label>
              ))}
            </div>
            {outputs.includes("air") && (
              <label className="check">
                <input type="checkbox" checked={blow} onChange={(e) => setBlow(e.target.checked)} />{" "}
                {t("Soffio d'aria sul pezzo durante il lavoro (tiene via i trucioli dalla fresa)")}
              </label>
            )}
            {outputs.includes("antistatic") && (
              <label className="check">
                <input type="checkbox" checked={ionize} onChange={(e) => setIonize(e.target.checked)} />{" "}
                {t("Ionizzatore antistatico durante il lavoro (utile con plastica e acrilico)")}
              </label>
            )}
            {outputs.includes("vacuum") && (
              <>
                <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => run(() => api.cncMachineOutput(machineId, "vacuum", !status?.outputs?.vacuum))}>
                  {status?.outputs?.vacuum ? t("Spegni l'aspirazione") : t("Accendi l'aspirazione")}
                </button>{" "}
              </>
            )}
            <button type="button" className="btn btn-primary" disabled={!ready || !finalChecks.every(Boolean) || !sel} onClick={() => void launch("vero")}>
              {t("Avvia il lavoro vero")}
            </button>
            {runBox("vero")}
              {error && <div className="status-err small">{error}</div>}
            {finished("vero") && (
              <div className="status-ok">
                {t("Fatto! Aspetta che la fresa sia ferma, aspira i trucioli e togli il pezzo. Per un altro pezzo uguale: fissalo nello stesso angolo e riparti dal passo «Zero Z con la sonda».")}
              </div>
            )}
          </div>
        ),
      }}
    />
  );
}

// ------------------------------------------------------------ animazioni

function ClampAnim({ w, h }: { w: number | null; h: number | null }) {
  const { t } = useTranslation();
  // piano visto dall'alto: la staffa a L in basso a sinistra, il pezzo che
  // scivola nell'angolo, i morsetti che scendono sull'angolo opposto
  const pw = 150;
  const ph = 100;
  return (
    <figure className="guided-anim">
      <svg viewBox="0 0 260 190" role="img" aria-label={t("Come fissare il pezzo")}>
        <rect x="5" y="5" width="250" height="180" rx="6" className="ga-bed" />
        {Array.from({ length: 9 }, (_, i) => (
          <line key={i} x1={20 + i * 28} y1="10" x2={20 + i * 28} y2="180" className="ga-slot" />
        ))}
        <g className="ga-stock">
          <rect x="32" y={170 - ph} width={pw} height={ph} rx="2" className="ga-wood" />
          <rect x="38" y={170 - ph + 6} width={pw - 12} height={ph - 12} className="ga-area" />
          <text x={32 + pw / 2} y={170 - ph / 2} className="ga-label">
            {w && h ? `${w} × ${h} mm` : t("pezzo")}
          </text>
        </g>
        <path d="M22 60 L22 180 L190 180 L190 172 L30 172 L30 60 Z" className="ga-bracket" />
        <circle cx="26" cy="80" r="2.4" className="ga-pin" />
        <circle cx="26" cy="150" r="2.4" className="ga-pin" />
        <circle cx="80" cy="176" r="2.4" className="ga-pin" />
        <circle cx="150" cy="176" r="2.4" className="ga-pin" />
        <g className="ga-clamp">
          <rect x={32 + pw - 14} y={170 - ph - 8} width="30" height="12" rx="2" />
          <circle cx={32 + pw + 8} cy={170 - ph - 2} r="3" className="ga-screw" />
        </g>
        <text x="34" y="186" className="ga-small">
          {t("staffa a L")}
        </text>
        <text x="200" y="40" className="ga-small">
          {t("morsetto")}
        </text>
      </svg>
      <figcaption className="muted small">
        {t("Il pezzo scivola contro la staffa a L; il morsetto blocca l'angolo opposto, fuori dalla zona rossa dove lavora la fresa.")}
      </figcaption>
    </figure>
  );
}

function CornerAnim() {
  const { t } = useTranslation();
  return (
    <figure className="guided-anim guided-anim-sm">
      <svg viewBox="0 0 200 120" role="img" aria-label={t("Puntino laser sull'angolo")}>
        <rect x="40" y="10" width="150" height="90" className="ga-wood" />
        <path d="M30 10 L30 110 L190 110 L190 104 L36 104 L36 10 Z" className="ga-bracket" />
        <circle cx="40" cy="100" r="3" className="ga-dot" />
        <text x="46" y="94" className="ga-small">
          X0 Y0
        </text>
      </svg>
      <figcaption className="muted small">{t("Il puntino rosso va sullo spigolo del pezzo, in basso a sinistra.")}</figcaption>
    </figure>
  );
}

function ProbeAnim() {
  const { t } = useTranslation();
  return (
    <figure className="guided-anim guided-anim-sm">
      <svg viewBox="0 0 200 120" role="img" aria-label={t("La sonda tocca il pezzo")}>
        <rect x="20" y="80" width="160" height="30" className="ga-wood" />
        <g className="ga-probe">
          <rect x="92" y="5" width="16" height="40" rx="3" className="ga-probe-body" />
          <rect x="98" y="45" width="4" height="18" className="ga-probe-tip" />
        </g>
        <text x="120" y="76" className="ga-small">
          Z0
        </text>
      </svg>
      <figcaption className="muted small">{t("La sonda scende piano, tocca la superficie e risale: lì è Z0.")}</figcaption>
    </figure>
  );
}

function ToolAnim({ probe }: { probe: boolean }) {
  const { t } = useTranslation();
  return (
    <figure className="guided-anim guided-anim-sm">
      <svg viewBox="0 0 200 120" role="img" aria-label={t("Cambio utensile")}>
        <rect x="80" y="5" width="40" height="35" rx="4" className="ga-spindle" />
        <rect x="88" y="40" width="24" height="10" className="ga-collet" />
        <g className="ga-insert">
          {probe ? (
            <>
              <rect x="92" y="55" width="16" height="30" rx="3" className="ga-probe-body" />
              <rect x="98" y="85" width="4" height="14" className="ga-probe-tip" />
            </>
          ) : (
            <>
              <rect x="96" y="55" width="8" height="26" className="ga-shank" />
              <rect x="96" y="81" width="8" height="18" className="ga-flutes" />
            </>
          )}
        </g>
        <path d="M130 30 L150 30 L150 22" className="ga-lever" />
        <text x="140" y="16" className="ga-small">
          {t("leva")}
        </text>
      </svg>
    </figure>
  );
}

function ToolIcon({ type }: { type: string }) {
  return (
    <svg className="guided-tool-icon" viewBox="0 0 16 32" aria-hidden="true">
      <rect x="5" y="1" width="6" height="16" className="ga-shank" />
      {type === "vbit" ? (
        <path d="M3 17 L13 17 L8 31 Z" className="ga-flutes" />
      ) : type === "drill" ? (
        <path d="M5 17 L11 17 L11 27 L8 31 L5 27 Z" className="ga-flutes" />
      ) : type === "ballnose" ? (
        <path d="M5 17 L11 17 L11 27 A3 3 0 0 1 5 27 Z" className="ga-flutes" />
      ) : (
        <rect x="5" y="17" width="6" height="14" className="ga-flutes" />
      )}
    </svg>
  );
}
