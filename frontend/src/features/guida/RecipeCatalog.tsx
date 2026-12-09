import { useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import type { Process } from "../../types";
import { GOLDEN_RULES, RECIPES } from "./recipes";

// Guida (2026-11-21): "Cosa vuoi realizzare?" (schede progetto con il
// link al generatore giusto) e "Le regole d'oro" per ogni macchina.

const FILTERS: { id: "tutto" | Process; label: string }[] = [
  { id: "tutto", label: "Tutto" },
  { id: "fdm", label: "Stampa 3D" },
  { id: "laser", label: "Laser" },
  { id: "cnc", label: "CNC" },
];
const PROCESS_LABEL: Record<Process, string> = { fdm: "Stampa 3D", laser: "Laser", cnc: "CNC" };

export function RecipeCatalog() {
  const { t } = useTranslation();
  const [filter, setFilter] = useState<"tutto" | Process>("tutto");
  const list = RECIPES.filter((r) => filter === "tutto" || r.process === filter);
  return (
    <>
      <h2>{t("Cosa vuoi realizzare?")}</h2>
      <p className="muted">
        {t("Progetti pronti, spiegati passo passo: non serve un disegno. Premi «Inizia» e si apre il generatore giusto, con l'idea già scelta.")}
      </p>
      <div className="seg recipe-filter" role="group" aria-label={t("Filtra per macchina")}>
        {FILTERS.map((f) => (
          <button key={f.id} type="button" className={filter === f.id ? "active" : ""} onClick={() => setFilter(f.id)}>
            {t(f.label)}
          </button>
        ))}
      </div>
      <div className="recipes">
        {list.map((r) => (
          <div key={r.id} className={`panel recipe${r.first ? " recipe-first" : ""}`}>
            <Link to={r.to} className="recipe-thumb" tabIndex={-1} aria-hidden="true">
              {/* miniature fatte dai generatori di FabCompass (engine/scripts/make_recipe_thumbs.py) */}
              <img src={`${import.meta.env.BASE_URL}recipes/${r.id}.webp`} alt="" loading="lazy" />
            </Link>
            <div className="recipe-head">
              <span className={`badge badge-${r.process}`}>{t(PROCESS_LABEL[r.process])}</span>
              <span className="badge badge-muted">{t(r.level)}</span>
              <span className="muted small">{t(r.time)}</span>
            </div>
            <h3>{t(r.title)}</h3>
            <div className="muted">{t(r.desc)}</div>
            <div className="recipe-needs">
              <strong>{t("Ti serve:")}</strong> {r.needs.map((n) => t(n)).join(" · ")}
            </div>
            <details className="recipe-steps">
              <summary>{t("Come si fa")}</summary>
              <ol>
                {r.steps.map((s) => (
                  <li key={s}>{t(s)}</li>
                ))}
              </ol>
              <div className="hint-warn">💡 {t(r.tip)}</div>
            </details>
            <Link to={r.to} className="btn btn-primary recipe-go">
              {t("Inizia")} →
            </Link>
          </div>
        ))}
      </div>
    </>
  );
}

export function GoldenRules() {
  const { t } = useTranslation();
  return (
    <>
      <h2>{t("Le regole d'oro")}</h2>
      <p className="muted">{t("Poche cose da ricordare ogni volta: evitano quasi tutti i pezzi rovinati e gli incidenti.")}</p>
      <div className="guided-paths">
        {GOLDEN_RULES.map((g) => (
          <div key={g.process} className="panel guided-path">
            <h3>
              <span className={`badge badge-${g.process}`}>{t(g.title)}</span>
            </h3>
            <ul>
              {g.rules.map((x) => (
                <li key={x}>{t(x)}</li>
              ))}
            </ul>
            <Link to={g.to} className="guided-go">
              {t("Apri")} {t(g.title)} →
            </Link>
          </div>
        ))}
      </div>
    </>
  );
}
