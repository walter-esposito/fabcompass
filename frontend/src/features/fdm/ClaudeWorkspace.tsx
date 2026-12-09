import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { FdmMachine } from "./types";
import ClaudeChat from "./ClaudeChat";

// «Non hai il modello? Fallo disegnare a Claude Code» (2026-11-29, idea dal
// video di Thehandymandad: Claude Code + OpenSCAD + CLAUDE.md). FabCompass
// prepara la cartella con il CLAUDE.md scritto dai dati veri delle
// stampanti; Claude disegna, controlla e fa preparare la stampa a FabCompass,
// che la mostra con anteprima e checklist (link /fdm?job=...). Nessuna IA
// dentro FabCompass: Claude Code è dell'utente, OpenSCAD è gratuito.

const MATERIALS = ["PLA", "PETG", "ABS", "ASA", "TPU"];
const EXAMPLE =
  "Fammi una vite M8 lunga 30 mm con il suo dado, per stringere due tavole di legno da 12 mm. Il dado deve avvitarsi a mano sulla vite stampata.";

function Copy({ text }: { text: string }) {
  const { t } = useTranslation();
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="btn btn-ghost"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setDone(true);
          window.setTimeout(() => setDone(false), 1500);
        });
      }}
    >
      {done ? t("Copiato") : t("Copia")}
    </button>
  );
}

export default function ClaudeWorkspace({
  machines,
  machineId,
  onJob,
  onScad,
}: {
  machines: FdmMachine[];
  machineId: string;
  onJob: (jobId: string) => void;
  onScad: (file: File) => void;
}) {
  const { t } = useTranslation();
  const [state, setState] = useState<{ folder: string; exists: boolean; openscad: string | null; openscad_url: string } | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [material, setMaterial] = useState("PLA");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = () =>
    api
      .claudeWorkspace()
      .then(setState)
      .catch(() => undefined);
  useEffect(() => {
    void load();
  }, []);
  // stampanti proposte: quelle delle ultime stampe (le tue davvero), la
  // più recente per prima = quella che Claude usa se non dici altro
  useEffect(() => {
    if (!machines.length) return;
    api
      .fdmJobs()
      .then((js) => {
        const ids: string[] = [];
        for (const j of [...js].sort((a, b) => (b.created || "").localeCompare(a.created || ""))) {
          if ((j.status === "ready" || j.status === "sent") && machines.some((m) => m.id === j.machine_id) && !ids.includes(j.machine_id))
            ids.push(j.machine_id);
          if (ids.length >= 3) break;
        }
        setPicked((cur) => (cur.length ? cur : ids.length ? ids : machineId ? [machineId] : []));
      })
      .catch(() => setPicked((cur) => (cur.length ? cur : machineId ? [machineId] : [])));
  }, [machines, machineId]);

  async function create() {
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const r = await api.claudeWorkspaceCreate(picked, material, window.location.origin);
      setMsg(
        r.backup
          ? t("CLAUDE.md aggiornato. La versione che avevi modificato è salvata in CLAUDE.md.bak.")
          : t("Fatto: la cartella e il CLAUDE.md sono pronti."),
      );
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const folder = state?.folder ?? "";
  const cmd = `cd "${folder}"\nclaude`;

  return (
    <details className="claude-ws">
      <summary>{t("Non hai il modello? Descrivilo e lo disegna Claude")}</summary>
      <ClaudeChat machines={machines} onJob={onJob} onScad={onScad} />
      <details className="claude-expert">
        <summary>{t("Per esperti: le stampanti nel CLAUDE.md e Claude Code dal terminale")}</summary>
      <div className="muted small">
        {t("Scrivi a Claude cosa ti serve: lo disegna in OpenSCAD con le misure modificabili, lo controlla, e FabCompass prepara la stampa con il profilo della tua stampante. Niente CAD da imparare.")}
      </div>

      <ol className="claude-ws-steps">
        <li>
          <strong>{t("OpenSCAD")}</strong>{" "}
          {state?.openscad ? (
            <span className="status-ok small">{t("trovato")}</span>
          ) : (
            <>
              <span className="small">
                {t("non è installato: scaricalo gratis dal")}{" "}
                <a href={state?.openscad_url ?? "https://openscad.org/downloads.html"} target="_blank" rel="noreferrer">
                  {t("sito di OpenSCAD")}
                </a>
                {t(", installalo e poi premi")}
              </span>{" "}
              <button type="button" className="btn btn-ghost" onClick={() => void load()}>
                {t("Controlla di nuovo")}
              </button>
            </>
          )}
        </li>
        <li>
          <strong>{t("Le stampanti da scrivere nel CLAUDE.md")}</strong>
          <div className="muted small">{t("Ho segnato quelle delle tue ultime stampe. La prima spuntata è quella che Claude usa se non gli dici quale.")}</div>
          <div className="claude-ws-machines">
            {machines.map((m) => (
              <label key={m.id} className="check">
                <input
                  type="checkbox"
                  checked={picked.includes(m.id)}
                  onChange={(e) => setPicked((cur) => (e.target.checked ? [...cur, m.id] : cur.filter((x) => x !== m.id)))}
                />{" "}
                {m.name}
              </label>
            ))}
          </div>
          <label>
            {t("Materiale che usi di solito")}
            <div className="seg">
              {MATERIALS.map((x) => (
                <button key={x} type="button" className={material === x ? "active" : ""} onClick={() => setMaterial(x)}>
                  {x}
                </button>
              ))}
            </div>
          </label>
          <button type="button" className="btn btn-primary" disabled={busy || picked.length === 0} onClick={() => void create()}>
            {state?.exists ? t("Aggiorna il CLAUDE.md") : t("Crea la cartella con il CLAUDE.md")}
          </button>
          {msg && <div className="status-ok small">{msg}</div>}
          {err && <div className="status-err small">{err}</div>}
          {state?.exists && (
            <div className="claude-ws-folder">
              <code>{folder}</code>
              <button type="button" className="btn btn-ghost" onClick={() => void api.claudeWorkspaceOpen()}>
                {t("Apri la cartella")}
              </button>
            </div>
          )}
        </li>
        <li>
          <strong>{t("Apri Claude Code nella cartella")}</strong>
          <div className="muted small">{t("In un terminale (PowerShell o Prompt dei comandi) scrivi:")}</div>
          <div className="claude-ws-code">
            <pre>{cmd}</pre>
            <Copy text={cmd} />
          </div>
        </li>
        <li>
          <strong>{t("Chiedi il pezzo")}</strong>
          <div className="muted small">
            {t("Scrivi tre cose: cosa ti serve, le misure che conosci, a cosa serve (così sceglie robustezza e impostazioni). Per esempio:")}
          </div>
          <div className="claude-ws-code">
            <pre>{t(EXAMPLE)}</pre>
            <Copy text={t(EXAMPLE)} />
          </div>
        </li>
        <li>
          <strong>{t("Stampa da FabCompass")}</strong>
          <div className="muted small">
            {t("Quando il pezzo è pronto Claude fa preparare la stampa a FabCompass e ti dà un link: aprilo e trovi anteprima, grammi, costo e checklist. La stampa la avvii tu: Claude non la manda mai da solo. La trovi anche in «Stampe recenti».")}
          </div>
        </li>
      </ol>
      </details>
    </details>
  );
}
