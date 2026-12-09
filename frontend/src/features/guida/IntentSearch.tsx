import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { Process } from "../../types";
import { LESSONS } from "../academy/lessons";
import { keywords, linkWithText, siblings, understand, type Match } from "./intent";
import type { ToolEntry } from "./tools";
import "./guida.css";

// "Cosa vuoi fare?" (2026-11-21): scrivi l'idea con parole tue, FabCompass
// consiglia lo strumento giusto (con la miniatura), la stessa idea con le
// altre macchine e la lezione da fare prima. Niente AI, niente internet.

const LABEL: Record<Process | "all", string> = { fdm: "Stampa 3D", laser: "Laser", cnc: "CNC", all: "Tutte" };
const EXAMPLES = [
  "un regalo con una foto",
  "portachiavi con scritto Marco",
  "un'insegna in legno per la casa",
  "un vaso sfumato",
  "una scatola per le viti",
  "un pezzo di ricambio già pronto",
];

function Thumb({ tool, big }: { tool: ToolEntry; big?: boolean }) {
  const [broken, setBroken] = useState(false);
  const p = tool.process === "all" ? "all" : tool.process;
  return broken ? (
    <div className={`intent-thumb intent-thumb-empty intent-${p}${big ? " big" : ""}`} aria-hidden="true" />
  ) : (
    <img
      className={`intent-thumb${big ? " big" : ""}`}
      src={`${import.meta.env.BASE_URL}recipes/${tool.thumb}.webp`}
      alt=""
      loading="lazy"
      onError={() => setBroken(true)}
    />
  );
}

export default function IntentSearch({ autoFocus, onGo }: { autoFocus?: boolean; onGo?: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [shown, setShown] = useState("");
  const [owned, setOwned] = useState<Process[]>([]);
  const [only, setOnly] = useState<Process | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api
      .machines()
      .then((ms) => setOwned([...new Set(ms.map((m) => m.process))]))
      .catch(() => setOwned([]));
  }, []);
  useEffect(() => {
    const id = setTimeout(() => setShown(q), 150);
    return () => clearTimeout(id);
  }, [q]);
  useEffect(() => {
    if (autoFocus) inputRef.current?.focus();
  }, [autoFocus]);

  const intent = useMemo(() => {
    const words = { fdm: " stampa 3d", laser: " laser", cnc: " cnc" } as const;
    return shown.trim().length >= 3 ? understand(shown + (only ? words[only] : ""), owned) : null;
  }, [shown, owned, only]);

  function go(to: string) {
    onGo?.();
    navigate(to);
  }

  const best: Match | undefined = intent?.results[0];
  const rest = intent?.results.slice(1, 5) ?? [];
  const lesson = best?.tool.lesson ? LESSONS.find((l) => l.id === best.tool.lesson) : undefined;
  const sib = best ? siblings(best.tool) : [];
  // parole per i portali, senza il testo da scrivere sul pezzo
  const searchQ = keywords(intent?.text ? shown.replace(intent.text, " ") : shown) || shown.trim();

  return (
    <div className="intent">
      <label className="intent-label" htmlFor="intent-q">
        {t("Cosa vuoi fare? Scrivilo con parole tue")}
      </label>
      <input
        id="intent-q"
        ref={inputRef}
        className="intent-input"
        type="search"
        value={q}
        placeholder={t("Es. «un portachiavi in legno con scritto Marco»")}
        onChange={(e) => {
          setQ(e.target.value);
          setOnly(null);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && best) go(linkWithText(best.tool, intent?.text));
        }}
      />
      {!intent && (
        <div className="intent-examples">
          <span className="muted small">{t("Prova:")}</span>
          {EXAMPLES.map((ex) => (
            <button key={ex} type="button" className="chip" onClick={() => setQ(t(ex))}>
              {t(ex)}
            </button>
          ))}
        </div>
      )}

      {intent && intent.ambiguous && !only && (
        <div className="intent-ask">
          <span>{t("Con quale macchina lo vuoi fare?")}</span>
          {(["fdm", "laser", "cnc"] as const).map((p) => (
            <button key={p} type="button" className="chip" onClick={() => setOnly(p)}>
              {t(LABEL[p])}
            </button>
          ))}
        </div>
      )}

      {intent && best && (
        <div className="intent-best panel">
          <Thumb tool={best.tool} big />
          <div className="intent-best-body">
            <div className="intent-badges">
              <span className={`badge badge-${best.tool.process}`}>{t(LABEL[best.tool.process])}</span>
              {best.tool.level && <span className="badge badge-muted">{t(best.tool.level)}</span>}
              {best.tool.time && <span className="muted small">{t(best.tool.time)}</span>}
              {intent.confident && <span className="badge badge-ok">{t("Te lo consiglio")}</span>}
            </div>
            <h3>{t(best.tool.title)}</h3>
            <p className="muted">{t(best.tool.desc)}</p>
            {intent.text && best.tool.text && (
              <p className="small">✎ {t("Scriverò «{{text}}» sul pezzo: potrai cambiarlo.", { text: intent.text })}</p>
            )}
            {best.tool.needs && best.tool.needs.length > 0 && (
              <p className="small">
                <strong>{t("Ti serve:")}</strong> {best.tool.needs.map((n) => t(n)).join(" · ")}
              </p>
            )}
            {best.missing && (
              <p className="hint-warn small">
                {t("Serve una macchina «{{p}}» e fra le tue non c'è.", { p: t(LABEL[best.tool.process]) })}{" "}
                <Link to="/profiles#aggiungi" onClick={onGo}>
                  {t("Aggiungila")}
                </Link>
              </p>
            )}
            <div className="conn-actions">
              <button type="button" className="btn btn-primary" onClick={() => go(linkWithText(best.tool, intent.text))}>
                {t("Inizia")} →
              </button>
              {lesson && (
                <button type="button" className="btn btn-ghost" onClick={() => go(`/accademia?lesson=${lesson.id}`)}>
                  {t("Impara prima: {{title}}", { title: t(lesson.title) })}
                </button>
              )}
            </div>
            {sib.length > 0 && (
              <div className="intent-sib small">
                <span className="muted">{t("La stessa idea anche con:")}</span>
                {sib.map((s) => (
                  <button key={s.id} type="button" className="chip" onClick={() => go(linkWithText(s, intent.text))}>
                    {t(LABEL[s.process])}: {t(s.title)}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {intent && rest.length > 0 && (
        <>
          <p className="muted small">{t("Altre idee che possono andare:")}</p>
          <div className="intent-rest">
            {rest.map((m) => (
              <button key={m.tool.id} type="button" className="intent-card" onClick={() => go(linkWithText(m.tool, intent.text))}>
                <Thumb tool={m.tool} />
                <span className={`badge badge-${m.tool.process}`}>{t(LABEL[m.tool.process])}</span>
                <strong>{t(m.tool.title)}</strong>
              </button>
            ))}
          </div>
        </>
      )}

      {intent && (
        <div className={intent.results.length ? "intent-fallback small" : "intent-fallback panel"}>
          {intent.results.length === 0 && (
            <p>{t("Non ho uno strumento pronto per questo. Prova con altre parole (cosa, con che macchina, di che materiale) oppure cerca un modello già fatto.")}</p>
          )}
          <button type="button" className="btn btn-secondary" onClick={() => go(`/cerca?q=${encodeURIComponent(searchQ)}`)}>
            {t("Cerca modelli già pronti per «{{q}}»", { q: searchQ })}
          </button>
        </div>
      )}
    </div>
  );
}
