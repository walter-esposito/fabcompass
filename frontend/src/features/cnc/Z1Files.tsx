import { useEffect, useRef, useState } from "react";
import { ask } from "../../ask";
import { useTranslation } from "react-i18next";
import { api, type Z1FileEntry, type Z1Play, type Z1Transfer } from "../../api/client";
import type { Job } from "../../types";

// Memoria della Makera Z1 (2026-11-22): i programmi nella scheda SD della
// macchina. Vedere, mandare (dal lavoro preparato o dal PC, con rilettura
// completa del file) ed eliminare. Avvio di un programma (2026-11-23): la macchina si
// muove, quindi prima una lista di controlli da spuntare; poi avanzamento,
// pausa, cambio utensile e STOP nello stesso riquadro.

const ACTIVE: Z1Transfer["phase"][] = ["start", "upload", "verify"];
const PLAYING: Z1Play["phase"][] = ["starting", "running", "paused", "tool", "finishing"];
const RUNNABLE = /\.(nc|gcode|cnc|ngc|tap)$/i;

function clock(s: number): string {
  const m = Math.floor(s / 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
}

function kb(n: number): string {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
}

export default function Z1Files({ machineId }: { machineId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [folder, setFolder] = useState("");
  const [entries, setEntries] = useState<Z1FileEntry[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [jobId, setJobId] = useState("");
  const [transfer, setTransfer] = useState<Z1Transfer | null>(null);
  const [notice, setNotice] = useState("");
  const [play, setPlay] = useState<Z1Play | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [checks, setChecks] = useState<boolean[]>([false, false, false, false]);
  const [playBusy, setPlayBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  async function load(path = folder) {
    setLoading(true);
    setError("");
    try {
      const r = await api.cncFiles(machineId, path);
      setEntries(r.entries);
      setFolder(path);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setOpen(false);
    setEntries(null);
    setFolder("");
    setTransfer(null);
    setNotice("");
    setAsking(null);
    setPlay(null);
    // un programma gia' in corso (avviato prima o da un'altra finestra)
    api
      .cncFilePlayState(machineId)
      .then((p) => {
        if (PLAYING.includes(p.phase)) {
          setPlay(p);
          setOpen(true);
        }
      })
      .catch(() => undefined);
  }, [machineId]);

  // avanzamento del programma in corso
  const playing = play !== null && PLAYING.includes(play.phase);
  useEffect(() => {
    if (!playing) return;
    const h = window.setInterval(() => {
      api
        .cncFilePlayState(machineId)
        .then(setPlay)
        .catch(() => undefined);
    }, 1000);
    return () => window.clearInterval(h);
  }, [playing, machineId]);

  function askPlay(name: string) {
    setChecks([false, false, false, false]);
    setAsking(folder ? `${folder}/${name}` : name);
    setError("");
    setNotice("");
  }

  async function startPlay() {
    if (!asking) return;
    setPlayBusy(true);
    setError("");
    try {
      setPlay(await api.cncFilePlay(machineId, asking));
      setAsking(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPlayBusy(false);
    }
  }

  async function playAction(fn: () => Promise<unknown>) {
    setPlayBusy(true);
    setError("");
    try {
      await fn();
      setPlay(await api.cncFilePlayState(machineId));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPlayBusy(false);
    }
  }

  useEffect(() => {
    if (!open) return;
    void load("");
    api
      .jobs()
      .then((js) => {
        const ready = js.filter((j) => !!j.gcode_path).reverse();
        setJobs(ready);
        setJobId((cur) => cur || ready[0]?.id || "");
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // avanzamento dell'invio (gira nell'engine: la pagina si puo' chiudere)
  const sending = transfer !== null && ACTIVE.includes(transfer.phase);
  useEffect(() => {
    if (!sending) return;
    const h = window.setInterval(() => {
      api
        .cncFileTransfer(machineId)
        .then((tr) => {
          setTransfer(tr);
          if (tr.phase === "done") {
            setNotice(t("Inviato e ricontrollato: {{name}} è nella memoria della macchina.", { name: (tr.path ?? "").split("/").pop() }));
            void load("");
          }
        })
        .catch(() => undefined);
    }, 700);
    return () => window.clearInterval(h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sending, machineId]);

  function existing(name: string): boolean {
    return folder === "" && (entries ?? []).some((e) => !e.dir && e.name.toLowerCase() === name.toLowerCase());
  }

  async function start(fn: () => Promise<Z1Transfer>, name: string) {
    if (existing(name) && !(await ask(t("Nella macchina c'è già «{{name}}». Sostituirlo?", { name })))) return;
    setError("");
    setNotice("");
    try {
      setTransfer(await fn());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  function sanitized(name: string): string {
    let base = name.replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^[._]+|[._]+$/g, "") || "lavoro";
    if (!/\.(nc|gcode|cnc|ngc|tap|txt)$/i.test(base)) base += ".nc";
    return base;
  }

  async function remove(e: Z1FileEntry) {
    const ours = folder === "" && e.name.toLowerCase().startsWith("orcaforge");
    const msg = ours
      ? t("Eliminare «{{name}}» dalla memoria della macchina?", { name: e.name })
      : t("«{{name}}» non è stato mandato da FabCompass: potrebbe servire alla macchina o a Makera Studio (esempi, posizioni). Eliminarlo comunque?", { name: e.name });
    if (!(await ask(msg))) return;
    setError("");
    setNotice("");
    try {
      await api.cncFileDelete(machineId, folder ? `${folder}/${e.name}` : e.name);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  const job = jobs.find((j) => j.id === jobId);
  const pct = transfer?.total ? Math.round(((transfer.done ?? 0) / transfer.total) * 100) : 0;

  return (
    <div className="panel z1-files">
      <div className="conn-actions">
        <h3>{t("Programmi nella macchina")}</h3>
        <button className={"btn " + (open ? "btn-secondary" : "btn-primary")} onClick={() => setOpen((o) => !o)}>
          {open ? t("Chiudi") : t("Mostra i programmi")}
        </button>
        {open && (
          <button className="btn btn-ghost" disabled={loading || sending || playing} onClick={() => void load()}>
            {loading ? t("Leggo…") : t("Rileggi")}
          </button>
        )}
      </div>
      {!open && (
        <div className="muted small">
          {t("I file salvati nella memoria della Z1: puoi mandarne di nuovi, avviarli ed eliminare quelli che non servono.")}
        </div>
      )}


      {asking !== null && (
        <div className="z1-play-ask">
          <h4>{t("Avviare «{{name}}»? La macchina si muoverà.", { name: asking.split("/").pop() })}</h4>
          {[
            t("Sono davanti alla macchina, il coperchio è chiuso e so dov'è il pulsante STOP (qui sopra e sulla macchina)."),
            t("Lo zero del pezzo (X, Y e Z) è impostato per questo programma."),
            t("Il pezzo è fissato bene e c'è montato l'utensile che il programma si aspetta."),
            t("Il percorso è libero: niente attrezzi, morsetti o viti dove passerà la fresa."),
          ].map((label, i) => (
            <label key={i} className="z1-play-check">
              <input
                type="checkbox"
                checked={checks[i]}
                onChange={(e) => setChecks((c) => c.map((v, j) => (j === i ? e.target.checked : v)))}
              />
              {label}
            </label>
          ))}
          <div className="muted small">
            {t("Prima di partire FabCompass controlla che la macchina sia ferma, abbia fatto l'homing e abbia il mandrino spento. Se il file l'ha mandato FabCompass, controlla anche l'utensile.")}
          </div>
          <div className="z1-files-actions">
            <button className="btn btn-primary" disabled={playBusy || checks.some((c) => !c)} onClick={() => void startPlay()}>
              {playBusy ? t("Avvio…") : t("Avvia il programma")}
            </button>
            <button className="btn btn-ghost" disabled={playBusy} onClick={() => setAsking(null)}>
              {t("Annulla")}
            </button>
          </div>
        </div>
      )}

      {play !== null && play.phase !== "none" && (
        <div className={"z1-play" + (playing ? "" : " z1-play-ended")}>
          <h4>
            {play.phase === "starting" && t("Avvio di «{{name}}»…", { name: play.name })}
            {play.phase === "running" && t("In lavorazione: «{{name}}»", { name: play.name })}
            {play.phase === "paused" && t("In pausa: «{{name}}»", { name: play.name })}
            {play.phase === "tool" && t("La macchina aspetta un utensile")}
            {play.phase === "finishing" && t("Sta finendo…")}
            {play.phase === "completed" && t("Finito: «{{name}}»", { name: play.name })}
            {play.phase === "stopped" && t("Fermato con STOP")}
            {play.phase === "failed" && t("Programma interrotto")}
            {play.phase === "unverified" && t("Non so come è andata")}
            {play.phase === "lost" && t("Collegamento perso")}
          </h4>
          {(playing || play.phase === "completed") && (
            <div className="z1-files-progress">
              <progress max={100} value={play.percent ?? 0} />
              <span className="small">
                {Math.round(play.percent ?? 0)}%{play.line ? ` · ${t("riga {{n}}", { n: play.line })}` : ""} · {clock(play.elapsed ?? 0)}
              </span>
            </div>
          )}
          {play.phase === "tool" && (
            <div className="small">
              {play.wait_tool != null
                ? t("Monta l'utensile T{{n}}, poi premi «Utensile montato»: la macchina lo misura e riparte.", { n: play.wait_tool })
                : t("Monta l'utensile richiesto, poi premi «Utensile montato»: la macchina lo misura e riparte.")}
            </div>
          )}
          {play.phase === "stopped" && (
            <div className="small">{t("La macchina è in allarme, com'è normale dopo uno STOP: premi «Sblocca dopo l'allarme» e poi «Vai all'origine».")}</div>
          )}
          {play.error && <div className="status-err">{play.error}</div>}
          {play.overdue && <div className="status-warn small">{t("Ci sta mettendo più del previsto: guarda la macchina.")}</div>}
          {playing && (
            <div className="z1-files-actions">
              <button className="btn btn-danger" onClick={() => void playAction(() => api.cncMachineStop(machineId))}>
                {t("STOP")}
              </button>
              {play.phase === "running" && (
                <button className="btn btn-secondary" disabled={playBusy} onClick={() => void playAction(() => api.cncMachinePause(machineId))}>
                  {t("Pausa")}
                </button>
              )}
              {play.phase === "paused" && (
                <button className="btn btn-primary" disabled={playBusy} onClick={() => void playAction(() => api.cncMachineResume(machineId))}>
                  {t("Riprendi")}
                </button>
              )}
              {play.phase === "tool" && (
                <button className="btn btn-primary" disabled={playBusy} onClick={() => void playAction(() => api.cncToolConfirm(machineId))}>
                  {t("Utensile montato")}
                </button>
              )}
            </div>
          )}
          {playing && (
            <div className="muted small">
              {t("Resta vicino alla macchina. «Pausa» la ferma alla fine del movimento in corso; STOP la ferma subito.")}
            </div>
          )}
          {!playing && (
            <button className="btn btn-ghost" onClick={() => setPlay(null)}>
              {t("Chiudi")}
            </button>
          )}
        </div>
      )}

      {open && (
        <>
          <div className="z1-files-send">
            <div className="small">{t("Manda alla macchina")}</div>
            <div className="z1-files-actions">
              {jobs.length > 0 && (
                <>
                  <label>
                    {t("Lavoro preparato in FabCompass")}
                    <select value={jobId} onChange={(e) => setJobId(e.target.value)} disabled={sending}>
                      {jobs.map((j) => (
                        <option key={j.id} value={j.id}>
                          {j.name} · {j.process.toUpperCase()}
                        </option>
                      ))}
                    </select>
                  </label>
                  <button
                    className="btn btn-primary"
                    disabled={sending || !job}
                    onClick={() => job && void start(() => api.cncFileUploadJob(machineId, job.id), sanitized(`orcaforge-${job.name}`))}
                  >
                    {t("Manda il lavoro")}
                  </button>
                </>
              )}
              <button className="btn btn-secondary" disabled={sending} onClick={() => fileInput.current?.click()}>
                {t("Manda un file dal PC")}
              </button>
              <input
                ref={fileInput}
                type="file"
                accept=".nc,.gcode,.cnc,.ngc,.tap,.txt"
                hidden
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (f) void start(() => api.cncFileUpload(machineId, f), sanitized(f.name));
                }}
              />
            </div>
            {sending && (
              <div className="z1-files-progress">
                <progress max={100} value={pct} />
                <span className="small">
                  {transfer?.phase === "verify" ? t("Ricontrollo il file sulla macchina… {{p}}%", { p: pct }) : t("Invio… {{p}}%", { p: pct })}
                </span>
              </div>
            )}
            {transfer?.phase === "error" && <div className="status-err">{t("Invio non riuscito: {{e}}", { e: transfer.error ?? "" })}</div>}
            {notice !== "" && <div className="status-ok">{notice}</div>}
            <div className="muted small">
              {t("Dopo l'invio FabCompass rilegge tutto il file dalla macchina e lo confronta con l'originale: se una sola lettera è diversa, te lo dice. Circa 30 secondi per ogni MB.")}
            </div>
          </div>

          {error !== "" && <div className="status-err">{error}</div>}

          <div className="z1-files-path small">
            <button className="btn-link" disabled={folder === ""} onClick={() => void load("")}>
              {t("Programmi")}
            </button>
            {folder
              .split("/")
              .filter(Boolean)
              .map((p, i, all) => (
                <span key={i}>
                  {" / "}
                  <button className="btn-link" onClick={() => void load(all.slice(0, i + 1).join("/"))}>
                    {p}
                  </button>
                </span>
              ))}
          </div>

          {entries !== null && entries.length === 0 && <div className="muted small">{t("Cartella vuota.")}</div>}
          {entries !== null && entries.length > 0 && (
            <table className="z1-files-table">
              <tbody>
                {entries.map((e) => (
                  <tr key={(e.dir ? "d:" : "f:") + e.name}>
                    <td>
                      {e.dir ? (
                        <button className="btn-link" onClick={() => void load(folder ? `${folder}/${e.name}` : e.name)}>
                          📁 {e.name}
                        </button>
                      ) : (
                        <span>{e.name}</span>
                      )}
                    </td>
                    <td className="muted small">{e.dir ? "" : kb(e.size)}</td>
                    <td className="muted small">{e.modified ? new Date(e.modified).toLocaleString() : ""}</td>
                    <td className="z1-files-row-actions">
                      {!e.dir && RUNNABLE.test(e.name) && (
                        <button className="btn btn-secondary" disabled={sending || playing || asking !== null} onClick={() => askPlay(e.name)}>
                          {t("Avvia")}
                        </button>
                      )}
                      {!e.dir && (
                        <button className="btn btn-ghost" disabled={sending || playing} onClick={() => void remove(e)}>
                          {t("Elimina")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </div>
  );
}
