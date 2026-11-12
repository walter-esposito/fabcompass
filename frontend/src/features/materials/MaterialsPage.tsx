import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Trans, useTranslation } from "react-i18next";
import type { Process } from "../../types";
import { FAMILIES, MATERIALS, NEEDS, type Fit, type MaterialGuide, type Need } from "./materials";
import "./materials.css";

// Parola del processo usata nelle frasi ("con la stampa 3D", ecc.).
const PROC_WORD: Record<Process, string> = {
  fdm: "la stampa 3D",
  laser: "il laser",
  cnc: "la CNC",
};

// Guida materiali (2026-11-01): per chi non conosce i materiali, cosa ci
// si realizza e come lavorarli con CNC, laser e stampa 3D. Filtri per
// processo ed esigenza, schede richiudibili, collegamento alle pagine
// guidate con il materiale gia' selezionato, quiz finale con medaglia.

const PROCESS_LABEL: Record<Process, string> = { cnc: "CNC", laser: "Laser", fdm: "Stampa 3D" };
const FIT_LABEL: Record<Fit, string> = { si: "Adatto", limitato: "Con limiti", no: "Da evitare" };
const FIT_CLASS: Record<Fit, string> = { si: "badge-ok", limitato: "badge-warn", no: "badge-no" };

const QUIZ_KEY = "orcaforge.materiali.quiz.v1";

const QUIZ: { q: string; options: string[]; correct: number; explain: string }[] = [
  {
    q: "Vuoi incidere un logo su un pannello di plexiglass trasparente con un laser a diodo. Funziona?",
    options: ["Sì, benissimo", "No: la luce blu del diodo attraversa il plexiglass trasparente", "Solo se è spesso"],
    correct: 1,
    explain: "Il diodo lavora solo plexiglass scuro e opaco; per quello trasparente serve un laser CO2.",
  },
  {
    q: "Quale filamento scegli per un supporto da montare in giardino, al sole?",
    options: ["PLA", "ASA", "TPU"],
    correct: 1,
    explain: "L'ASA resiste ai raggi UV e al calore; il PLA al sole si deforma e diventa fragile.",
  },
  {
    q: "Perché il PVC non va mai lavorato al laser?",
    options: ["Perché si scioglie", "Perché libera acido cloridrico, tossico e corrosivo", "Perché è troppo duro"],
    correct: 1,
    explain: "Il cloro contenuto nel PVC diventa acido cloridrico: danneggia polmoni e macchina.",
  },
  {
    q: "Fresando l'alluminio su una CNC da banco rigida, come imposti le passate?",
    options: ["Come per l'MDF, 1 mm", "Piccole, circa 0,2 mm, con aria o lubrificante", "Tutta la profondità in una volta"],
    correct: 1,
    explain: "Il metallo è duro: passate leggere e raffreddamento salvano fresa e macchina.",
  },
  {
    q: "Per fare un circuito stampato con la CNC su basetta ramata, cosa è fondamentale?",
    options: [
      "Il piano perfettamente in bolla (o la mappatura) perché si toglie solo pochi centesimi di rame",
      "Una fresa grande",
      "Tagliare tutto in una passata",
    ],
    correct: 0,
    explain: "Il rame è sottilissimo: un piano storto di pochi decimi fa saltare o tagliare le piste.",
  },
  {
    q: "Devi stampare delle cover morbide antiurto. Quale filamento e come?",
    options: ["PETG, veloce", "TPU, lentamente", "PLA, con ventola spenta"],
    correct: 1,
    explain: "Il TPU è elastico; va stampato lento perché il filo morbido si piega nell'estrusore.",
  },
  {
    q: "Per una lastra di plexiglass alla CNC, quale fresa è meglio?",
    options: ["A un tagliente (monotagliente)", "A 4 taglienti", "Una punta a V"],
    correct: 0,
    explain: "Un solo tagliente scarica bene il truciolo ed evita che la plastica fonda e si incolli.",
  },
];

function Stars({ n }: { n: number }) {
  const { t } = useTranslation();
  return (
    <span className="mat-stars" title={t(["", "Facile", "Media", "Difficile"][n])}>
      {"●".repeat(n)}
      <span className="muted">{"●".repeat(3 - n)}</span>
    </span>
  );
}

export default function MaterialsPage() {
  const { t } = useTranslation();
  const [process, setProcess] = useState<Process | "all">("all");
  const [needs, setNeeds] = useState<Need[]>([]);
  const [query, setQuery] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);

  const list = useMemo(() => {
    const q = query.trim().toLowerCase();
    return MATERIALS.filter((m) => {
      if (process !== "all" && !m.fit[process]) return false;
      if (needs.length && !needs.every((n) => m.needs.includes(n))) return false;
      if (q && !`${m.name} ${m.summary} ${m.uses.join(" ")}`.toLowerCase().includes(q)) return false;
      return true;
    }).sort((a, b) => {
      // prima i materiali adatti al processo scelto, poi con limiti, poi da evitare
      if (process === "all") return 0;
      const rank: Record<Fit, number> = { si: 0, limitato: 1, no: 2 };
      return rank[a.fit[process]!] - rank[b.fit[process]!];
    });
  }, [process, needs, query]);

  function clearFilters() {
    setProcess("all");
    setNeeds([]);
    setQuery("");
  }

  return (
    <section className="page">
      <header className="page-head">
        <div>
          <div className="overline">{t("Inizio")}</div>
          <h1>{t("Materiali")}</h1>
          <p className="sub">
            {t("Non sai quale materiale usare o come trattarlo? Qui trovi cosa ci puoi realizzare, le caratteristiche e come lavorarlo con CNC, laser e stampa 3D, con le cose da evitare. I valori sono indicativi: verifica sempre le indicazioni del produttore e fai una prova su uno scarto.")}
          </p>
        </div>
      </header>

      <div className="panel">
        <div className="seg">
          {(["all", "cnc", "laser", "fdm"] as const).map((p) => (
            <button key={p} className={process === p ? "active" : ""} onClick={() => setProcess(p)}>
              {p === "all" ? t("Tutti") : t(PROCESS_LABEL[p])}
            </button>
          ))}
        </div>
        <div className="mat-needs">
          <span className="muted">{t("Cosa ti serve?")}</span>
          {(Object.keys(NEEDS) as Need[]).map((n) => (
            <button
              key={n}
              className={needs.includes(n) ? "mini mini-active" : "mini"}
              onClick={() => setNeeds((cur) => (cur.includes(n) ? cur.filter((x) => x !== n) : [...cur, n]))}
            >
              {t(NEEDS[n])}
            </button>
          ))}
        </div>
        <input
          className="mat-search"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("Cerca (es. ingranaggi, insegna, esterno…)")}
        />
      </div>

      {list.length === 0 && (
        <div className="empty">
          <div className="empty-title">{t("Nessun materiale con questi filtri.")}</div>
          <div className="empty-sub">{t("Prova a cambiare processo, esigenza o ricerca.")}</div>
          <button className="btn btn-secondary" onClick={clearFilters}>
            {t("Azzera i filtri")}
          </button>
        </div>
      )}

      {FAMILIES.map((fam) => {
        const items = list.filter((m) => m.family === fam);
        if (items.length === 0) return null;
        return (
          <div key={fam}>
            <h2 className="mat-family">{t(fam)}</h2>
            {items.map((m) => (
              <MaterialCard
                key={m.id}
                m={m}
                process={process}
                open={openId === m.id}
                onToggle={() => setOpenId((cur) => (cur === m.id ? null : m.id))}
              />
            ))}
          </div>
        );
      })}

      <MaterialsQuiz />
    </section>
  );
}

function MaterialCard({
  m,
  process,
  open,
  onToggle,
}: {
  m: MaterialGuide;
  process: Process | "all";
  open: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const procs = (Object.keys(m.fit) as Process[]).filter((p) => process === "all" || p === process);
  return (
    <div className="panel mat-card">
      <button className="academy-head" onClick={onToggle}>
        <span className="academy-title">{t(m.name)}</span>
        <Stars n={m.difficulty} />
        {procs.map((p) => (
          <span key={p} className={`badge ${FIT_CLASS[m.fit[p]!]}`}>
            {t(PROCESS_LABEL[p])}: {t(FIT_LABEL[m.fit[p]!])}
          </span>
        ))}
      </button>
      <div className="muted">{t(m.summary)}</div>
      {open && (
        <div className="academy-body">
          <h4>{t("Cosa ci puoi realizzare")}</h4>
          <ul>
            {m.uses.map((x) => (
              <li key={x}>{t(x)}</li>
            ))}
          </ul>
          <h4>{t("Caratteristiche")}</h4>
          <ul>
            {m.props.map((x) => (
              <li key={x}>{t(x)}</li>
            ))}
          </ul>
          {procs.map((p) => (
            <div key={p} className={`mat-how mat-how-${m.fit[p]}`}>
              <h4>
                {t("Con {{proc}} · {{fit}}", {
                  proc: t(PROC_WORD[p]),
                  fit: t(FIT_LABEL[m.fit[p]!]),
                })}
              </h4>
              <ul>
                {(m.how[p] ?? []).map((x) => (
                  <li key={x}>{t(x)}</li>
                ))}
              </ul>
              {(p === "cnc" || p === "laser") && m.engine?.[p] && m.fit[p] !== "no" && (
                <button
                  className="btn btn-secondary"
                  onClick={() => navigate(`/${p}`, { state: { materialId: m.engine![p] } })}
                >
                  {p === "cnc" ? t("Usalo nella CNC guidata") : t("Usalo nel laser guidato")}
                </button>
              )}
              {p === "fdm" && (
                <div className="muted">
                  <Trans
                    i18nKey="materiali.filamento"
                    defaults="Il filamento si sceglie sulla stampante (o nel suo profilo): in <fdm>Stampa 3D</fdm> carica il modello come sempre."
                    components={{
                      fdm: (
                        <a
                          href="/fdm"
                          onClick={(e) => {
                            e.preventDefault();
                            navigate("/fdm");
                          }}
                        />
                      ),
                    }}
                  />
                </div>
              )}
            </div>
          ))}
          {m.safety && (
            <div className="guided-warnings">
              <strong>{t("Sicurezza")}</strong>
              <ul>
                {m.safety.map((x) => (
                  <li key={x}>{t(x)}</li>
                ))}
              </ul>
            </div>
          )}
          {m.finish && (
            <p>
              <strong>{t("Finitura:")}</strong> {t(m.finish)}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function MaterialsQuiz() {
  const { t } = useTranslation();
  const [answers, setAnswers] = useState<Record<number, number>>(() => {
    try {
      return JSON.parse(localStorage.getItem(QUIZ_KEY) ?? "{}") as Record<number, number>;
    } catch {
      return {};
    }
  });
  useEffect(() => {
    localStorage.setItem(QUIZ_KEY, JSON.stringify(answers));
  }, [answers]);
  const correct = QUIZ.filter((q, i) => answers[i] === q.correct).length;

  return (
    <div className="panel guided-step">
      <h3>
        <span className="guided-n">?</span> {t("Mettiti alla prova")} · {correct}/{QUIZ.length}
      </h3>
      {correct === QUIZ.length && <div className="badge badge-ok">{t("Esperto di materiali 🏅")}</div>}
      {QUIZ.map((q, qi) => {
        const chosen = answers[qi];
        return (
          <div key={q.q} className="academy-q">
            <strong>{t(q.q)}</strong>
            {q.options.map((opt, oi) => (
              <label
                key={opt}
                className={`guided-radio${
                  chosen === oi ? (oi === q.correct ? " academy-right" : " academy-wrong") : ""
                }`}
              >
                <input
                  type="radio"
                  name={`matq-${qi}`}
                  checked={chosen === oi}
                  onChange={() => setAnswers((cur) => ({ ...cur, [qi]: oi }))}
                />
                <span>{t(opt)}</span>
              </label>
            ))}
            {chosen !== undefined &&
              (chosen === q.correct ? (
                <div className="mat-q-ok">{t("Giusto.")} {t(q.explain)}</div>
              ) : (
                <div className="mat-q-err">{t("Non proprio: riprova.")}</div>
              ))}
          </div>
        );
      })}
    </div>
  );
}