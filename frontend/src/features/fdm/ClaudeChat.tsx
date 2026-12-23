import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type ClaudeArea, type ClaudeRun } from "../../api/client";
import type { FdmMachine } from "./types";
import AiChoice from "./AiChoice";
import ClaudeInstall from "../guida/ClaudeInstall";

// «Descrivi il pezzo e lo disegna Claude» (2026-11-29, richiesta dell'utente:
// chi non è esperto non deve aprire un terminale). FabCompass avvia Claude
// Code dell'utente in sottofondo nella cartella «Pezzi su misura»
// (engine services/claude_runner.py): qui si vedono i passi, la foto del
// pezzo, le domande di Claude (si risponde nella stessa chat) e alla fine
// «Vedi l'anteprima e stampa» o «Cambia le misure» nel file OpenSCAD.
// 2026-11-30: anche Laser e CNC (area): Claude disegna in 2D, FabCompass
// unisce taglio (rosso) e incisione (blu) e «Usa questo disegno» lo porta
// al passo 1 della pagina. Claude non comanda mai la macchina.

const EXAMPLES: Record<ClaudeArea, string[]> = {
  fdm: [
    "Una vite M8 lunga 30 mm con il suo dado, che si avvitino a mano.",
    "Un gancio da parete per appendere un asciugamano, da fissare con due viti da 4 mm.",
    "Una scatolina 60 × 40 × 25 mm con coperchio a incastro.",
  ],
  laser: [
    "Una targhetta 80 × 40 mm con gli angoli arrotondati, due fori da 4 mm e la scritta «FUFFI» incisa.",
    "Un sottobicchiere tondo da 90 mm con una foglia incisa al centro, in compensato da 3 mm.",
    "Un portachiavi a forma di cuore largo 40 mm con il foro per l'anello e le iniziali «W E».",
  ],
  cnc: [
    "Una piastra 100 × 60 mm in alluminio da 5 mm con quattro fori da 5,5 mm agli angoli, a 8 mm dai bordi.",
    "Un'insegna 150 × 50 mm in legno con la scritta «OFFICINA» incisa e il contorno da ritagliare.",
    "Una staffa a L piatta 80 × 50 mm, larga 20 mm, con due asole da 6 × 15 mm.",
  ],
};
const INTRO: Record<ClaudeArea, string> = {
  fdm: "Scrivi cosa ti serve, con le misure che conosci e a cosa serve. Claude lo disegna, lo controlla e FabCompass prepara la stampa: non serve uscire da qui.",
  laser: "Scrivi cosa vuoi tagliare o incidere, con le misure e il materiale. Claude fa il disegno, FabCompass lo controlla (rosso = taglio, blu = incisione) e lo usi qui con un clic.",
  cnc: "Scrivi il pezzo da fresare, con le misure, il materiale e lo spessore. Claude fa il disegno, FabCompass lo controlla (rosso = ritaglio, blu = incisione) e lo usi qui con un clic.",
};
const FOOTER: Record<ClaudeArea, string> = {
  fdm: "Usa il tuo abbonamento Claude. Claude lavora solo nella cartella «Pezzi su misura» e non manda mai in stampa: la stampa la avvii tu.",
  laser: "Usa il tuo abbonamento Claude. Claude lavora solo nella cartella «Disegni laser» e non comanda mai il laser: potenza, velocità e avvio li scegli tu nei passi.",
  cnc: "Usa il tuo abbonamento Claude. Claude lavora solo nella cartella «Disegni CNC» e non comanda mai la fresatrice: frese, profondità e avvio li scegli tu nei passi.",
};
// con l'IA sul PC (AiChoice, 2026-12-15)
const INTRO_LOCAL: Record<ClaudeArea, string> = {
  fdm: "Scrivi cosa ti serve, con le misure che conosci e a cosa serve. L'IA sul tuo PC lo disegna, FabCompass lo controlla e prepara la stampa.",
  laser: "Scrivi cosa vuoi tagliare o incidere, con le misure e il materiale. L'IA sul tuo PC fa il disegno, FabCompass lo controlla (rosso = taglio, blu = incisione) e lo usi qui con un clic.",
  cnc: "Scrivi il pezzo da fresare, con le misure, il materiale e lo spessore. L'IA sul tuo PC fa il disegno, FabCompass lo controlla (rosso = ritaglio, blu = incisione) e lo usi qui con un clic.",
};
const FOOTER_LOCAL: Record<ClaudeArea, string> = {
  fdm: "L'IA gira sul tuo PC: niente abbonamento e niente dati che escono. Lavora solo nella cartella «Pezzi su misura» e non manda mai in stampa: la stampa la avvii tu.",
  laser: "L'IA gira sul tuo PC: niente abbonamento e niente dati che escono. Lavora solo nella cartella «Disegni laser» e non comanda mai il laser.",
  cnc: "L'IA gira sul tuo PC: niente abbonamento e niente dati che escono. Lavora solo nella cartella «Disegni CNC» e non comanda mai la fresatrice.",
};
const POLL_MS = 1000;

// grassetto **così** e `codice` come li scrive Claude, senza asterischi
function Md({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return (
    <>
      {parts.map((p, i) =>
        p.startsWith("**") && p.endsWith("**") ? (
          <strong key={i}>{p.slice(2, -2)}</strong>
        ) : p.startsWith("`") && p.endsWith("`") ? (
          <code key={i}>{p.slice(1, -1)}</code>
        ) : (
          p
        ),
      )}
    </>
  );
}

export default function ClaudeChat({
  area = "fdm",
  machines = [],
  onJob,
  onScad,
  onDrawing,
}: {
  area?: ClaudeArea;
  machines?: FdmMachine[];
  onJob?: (jobId: string) => void;
  onScad?: (file: File) => void;
  onDrawing?: (file: File) => void;
}) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<Awaited<ReturnType<typeof api.claudeStatus>> | null>(null);
  const [history, setHistory] = useState<ClaudeRun[]>([]);
  const [run, setRun] = useState<ClaudeRun | null>(null);
  const [text, setText] = useState("");
  const [err, setErr] = useState("");
  const [now, setNow] = useState(Date.now());
  const logRef = useRef<HTMLDivElement | null>(null);

  const loadStatus = () => api.claudeStatus().then(setStatus).catch(() => undefined);
  useEffect(() => {
    void loadStatus();
  }, []);

  const running = run?.phase === "running";
  useEffect(() => {
    if (!run || !running) return;
    const h = window.setInterval(() => {
      setNow(Date.now());
      api
        .claudeRun(run.id)
        .then(setRun)
        .catch(() => undefined);
    }, POLL_MS);
    return () => window.clearInterval(h);
  }, [run?.id, running]);
  // anche la stampa preparata va seguita finche' non e' pronta
  const waitingJob = !running && run?.job_info?.some((j) => j.status === "draft");
  useEffect(() => {
    if (!run || !waitingJob) return;
    const h = window.setInterval(() => void api.claudeRun(run.id).then(setRun).catch(() => undefined), 2000);
    return () => window.clearInterval(h);
  }, [run?.id, waitingJob]);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight, behavior: "smooth" });
  }, [run?.events.length, history.length]);

  async function send(msg: string) {
    const m = msg.trim();
    if (!m || running) return;
    setErr("");
    try {
      // stampanti: al primo messaggio quelle delle ultime stampe
      let ids: string[] = [];
      if (area === "fdm" && !status?.workspace) {
        const js = await api.fdmJobs().catch(() => []);
        for (const j of [...js].sort((a, b) => (b.created || "").localeCompare(a.created || ""))) {
          if ((j.status === "ready" || j.status === "sent") && machines.some((x) => x.id === j.machine_id) && !ids.includes(j.machine_id))
            ids.push(j.machine_id);
          if (ids.length >= 3) break;
        }
        if (!ids.length && machines[0]) ids = [machines[0].id];
      }
      if (run) setHistory((h) => [...h, run]);
      const r = await api.claudeAsk(m, run?.session ?? null, ids, area);
      setRun(r);
      setText("");
      void loadStatus();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  async function openScad(path: string) {
    try {
      const res = await fetch(api.claudeFileUrl(path));
      const blob = await res.blob();
      onScad?.(new File([blob], path.split("/").pop() || "pezzo.scad", { type: "text/plain" }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  async function useDrawing(path: string) {
    try {
      const res = await fetch(api.claudeFileUrl(path, area));
      if (!res.ok) throw new Error(t("Disegno non trovato: chiedi a Claude di rifarlo."));
      const blob = await res.blob();
      onDrawing?.(new File([blob], path.split("/").pop() || "disegno.svg", { type: "image/svg+xml" }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  function newChat() {
    setHistory([]);
    setRun(null);
    setErr("");
  }

  const local = status?.ai?.provider === "local";
  const missing = status && (!status.openscad || (local ? !status.ai?.model : !status.claude));
  const all = [...history, ...(run ? [run] : [])];
  const job = run?.job_info?.[run.job_info.length - 1];
  const scad = run?.scad?.[0];
  const image = run?.images?.[0];
  const drawing = run?.drawings?.[run.drawings.length - 1];
  const secs = run ? Math.max(0, Math.round(now / 1000 - run.started)) : 0;
  const notLogged = run?.phase === "error" && /accesso|login/i.test(run.error ?? "");

  return (
    <div className="claude-chat">
      <div className="muted small">
        {t(status?.ai?.provider === "local" ? INTRO_LOCAL[area] : INTRO[area])}
      </div>

      <AiChoice onChange={() => void loadStatus()} />

      {status && !local && (!status.claude || (status.platform === "win32" && !status.bash)) && (
        <div className="hint-warn small">
          {t("Serve Claude Code, che richiede un abbonamento Claude a pagamento (Pro o superiore):")}{" "}
          <ClaudeInstall platform={status.platform} claude={Boolean(status.claude)} bash={Boolean(status.bash)} />
          <button type="button" className="link-btn" onClick={() => void loadStatus()}>
            {t("Controlla di nuovo")}
          </button>
        </div>
      )}
      {status && !status.openscad && (
        <div className="hint-warn small">
          {t("Serve anche OpenSCAD (gratuito):")}{" "}
          <a href={status.openscad_url} target="_blank" rel="noreferrer">
            {t("scaricalo dal sito di OpenSCAD")}
          </a>
          {t(", installalo e poi premi")}{" "}
          <button type="button" className="link-btn" onClick={() => void loadStatus()}>
            {t("Controlla di nuovo")}
          </button>
        </div>
      )}
      {status?.claude && !local && (!status.logged_in || notLogged) && (
        <div className="hint-warn small">
          {t("La prima volta Claude Code chiede l'accesso al tuo account Claude: premi il pulsante, si apre una finestra, segui le istruzioni nel browser e poi chiudila.")}{" "}
          <button type="button" className="btn btn-secondary" onClick={() => void api.claudeLogin().then(() => window.setTimeout(loadStatus, 15000))}>
            {t("Accedi a Claude (una volta sola)")}
          </button>
        </div>
      )}

      {all.length > 0 && (
        <div className="claude-log" ref={logRef}>
          {all.map((r) =>
            r.events.map((e, i) => (
              <div key={`${r.id}-${i}`} className={`claude-ev claude-ev-${e.kind}`}>
                {e.kind === "step" ? <>• {t(e.text)}{e.file ? ` (${e.file})` : ""}</> : <Md text={e.text} />}
              </div>
            )),
          )}
          {running && (
            <div className="claude-ev claude-ev-wait">
              <span className="busy-spin busy-spin-sm" aria-hidden="true" /> {run?.provider === "local" ? t("L'IA locale sta lavorando… ({{s}} s)", { s: secs }) : t("Claude sta lavorando… ({{s}} s)", { s: secs })}
            </div>
          )}
          {run?.phase === "error" && <div className="status-err small">{run.error}</div>}
          {run?.phase === "stopped" && <div className="muted small">{t("Fermato.")}</div>}
        </div>
      )}

      {image && (
        <figure className="claude-img">
          <img src={`${api.claudeFileUrl(image, area)}&v=${encodeURIComponent(String(run?.events.length ?? 0))}`} alt="" />
          <figcaption className="muted small">
            {area === "fdm" ? (run?.provider === "local" ? t("La foto del pezzo fatta da FabCompass") : t("La foto del pezzo fatta da Claude per controllarlo")) : t("Il disegno come lo vedrà la macchina: rosso = taglio, blu = incisione")}
          </figcaption>
        </figure>
      )}

      {drawing && !running && onDrawing && (
        <div className="claude-result">
          <button type="button" className="btn btn-primary" onClick={() => void useDrawing(drawing)}>
            {t("Usa questo disegno")}
          </button>
          <span className="muted small">{t("Lo carica qui al passo 1: poi scegli macchina, materiale e operazioni come sempre.")}</span>
        </div>
      )}

      {job && onJob && (
        <div className="claude-result">
          {job.status === "ready" || job.status === "sent" ? (
            <button type="button" className="btn btn-primary" onClick={() => onJob(job.id)}>
              {t("Vedi l'anteprima e stampa")}
            </button>
          ) : job.status === "error" ? (
            <div className="status-err small">{job.error ?? t("La preparazione non è riuscita.")}</div>
          ) : (
            <div className="muted small">
              <span className="busy-spin busy-spin-sm" aria-hidden="true" /> {t("FabCompass sta preparando la stampa…")}
            </div>
          )}
          {scad && !running && onScad && (
            <button type="button" className="btn btn-secondary" onClick={() => void openScad(scad)}>
              {t("Cambia le misure in FabCompass")}
            </button>
          )}
        </div>
      )}

      {all.length === 0 && (
        <div className="claude-examples">
          <span className="muted small">{t("Per esempio:")}</span>
          {EXAMPLES[area].map((x) => (
            <button key={x} type="button" className="btn btn-ghost" onClick={() => setText(t(x))}>
              {t(x)}
            </button>
          ))}
        </div>
      )}

      <div className="claude-input">
        <textarea
          rows={3}
          value={text}
          maxLength={4000}
          disabled={running || !!missing}
          placeholder={all.length ? (local ? t("Rispondi all'IA o chiedi una modifica…") : t("Rispondi a Claude o chiedi una modifica…")) : area === "fdm" ? t("Descrivi il pezzo che ti serve…") : t("Descrivi il disegno che ti serve…")}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void send(text);
          }}
        />
        <div className="conn-actions">
          {running ? (
            <button type="button" className="btn btn-danger" onClick={() => run && void api.claudeStop(run.id).then(setRun)}>
              {t("Ferma")}
            </button>
          ) : (
            <button type="button" className="btn btn-primary" disabled={!text.trim() || !!missing} onClick={() => void send(text)}>
              {all.length ? t("Invia") : t("Disegnalo")}
            </button>
          )}
          {all.length > 0 && !running && (
            <button type="button" className="btn btn-ghost" onClick={newChat}>
              {t("Nuovo pezzo")}
            </button>
          )}
        </div>
      </div>
      {err && <div className="status-err small">{err}</div>}
      <div className="muted small">
        {t(local ? FOOTER_LOCAL[area] : FOOTER[area])}
      </div>
    </div>
  );
}
