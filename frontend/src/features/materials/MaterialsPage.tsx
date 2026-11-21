import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Trans, useTranslation } from "react-i18next";
import type { Process } from "../../types";
import { FAMILIES, MATERIALS, NEEDS, type Family, type Fit, type MaterialGuide, type Need } from "./materials";
import "./materials.css";

// Guida materiali (2026-11-01, rinnovata 2026-11-21): per chi non conosce i
// materiali, cosa ci si realizza e come lavorarli con CNC, laser e stampa
// 3D. Filtri per macchina ed esigenza, salto per famiglia, schede in
// griglia che si aprono a tutta larghezza, collegamento alle pagine
// guidate con il materiale già scelto, test finale una domanda alla volta.

// Parola del processo usata nelle frasi ("con la stampa 3D", ecc.).
const PROC_WORD: Record<Process, string> = {
  fdm: "la stampa 3D",
  laser: "il laser",
  cnc: "la CNC",
};
const PROCESS_LABEL: Record<Process, string> = { cnc: "CNC", laser: "Laser", fdm: "Stampa 3D" };
const PROC_ORDER: Process[] = ["cnc", "laser", "fdm"];
const FIT_LABEL: Record<Fit, string> = { si: "Adatto", limitato: "Con limiti", no: "Da evitare" };
const FIT_ICON: Record<Fit, string> = { si: "✓", limitato: "!", no: "✕" };
const DIFF_LABEL = ["", "Facile", "Media", "Difficile"];
const FAMILY_ICON: Record<Family, string> = {
  Legni: "🪵",
  Plastiche: "🧊",
  Metalli: "🔩",
  Elettronica: "🔌",
  Altri: "🧩",
  Filamenti: "🧵",
};

const QUIZ_KEY = "orcaforge.materiali.quiz.v2";
// domande per tentativo, pescate a caso dalla raccolta
const ROUND = 8;

// material: scheda da rivedere se la risposta è sbagliata
const QUIZ: { q: string; options: string[]; correct: number; explain: string; material: string }[] = [
  {
    q: "Vuoi incidere un logo su un pannello di plexiglass trasparente con un laser a diodo. Funziona?",
    options: ["Sì, benissimo", "No: la luce blu del diodo attraversa il plexiglass trasparente", "Solo se è spesso"],
    correct: 1,
    explain: "Il diodo lavora solo plexiglass scuro e opaco; per quello trasparente serve un laser CO2.",
    material: "acrilico",
  },
  {
    q: "Quale filamento scegli per un supporto da montare in giardino, al sole?",
    options: ["PLA", "ASA", "TPU"],
    correct: 1,
    explain: "L'ASA resiste ai raggi UV e al calore; il PLA al sole si deforma e diventa fragile.",
    material: "asa",
  },
  {
    q: "Perché il PVC non va mai lavorato al laser?",
    options: ["Perché si scioglie", "Perché libera acido cloridrico, tossico e corrosivo", "Perché è troppo duro"],
    correct: 1,
    explain: "Il cloro contenuto nel PVC diventa acido cloridrico: danneggia polmoni e macchina.",
    material: "pvc",
  },
  {
    q: "Fresando l'alluminio su una CNC da banco rigida, come imposti le passate?",
    options: ["Come per l'MDF, 1 mm", "Piccole, circa 0,2 mm, con aria o lubrificante", "Tutta la profondità in una volta"],
    correct: 1,
    explain: "Il metallo è duro: passate leggere e raffreddamento salvano fresa e macchina.",
    material: "alluminio",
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
    material: "pcb",
  },
  {
    q: "Devi stampare delle cover morbide antiurto. Quale filamento e come?",
    options: ["PETG, veloce", "TPU, lentamente", "PLA, con ventola spenta"],
    correct: 1,
    explain: "Il TPU è elastico; va stampato lento perché il filo morbido si piega nell'estrusore.",
    material: "tpu",
  },
  {
    q: "Per una lastra di plexiglass alla CNC, quale fresa è meglio?",
    options: ["A un tagliente (monotagliente)", "A 4 taglienti", "Una punta a V"],
    correct: 0,
    explain: "Un solo tagliente scarica bene il truciolo ed evita che la plastica fonda e si incolli.",
    material: "acrilico",
  },
  {
    q: "Vuoi fare un portachiavi in similpelle al laser. Va bene?",
    options: ["Sì, come la pelle vera", "No: la similpelle è spesso PVC, che libera gas tossici", "Sì, ma a potenza alta"],
    correct: 1,
    explain: "Solo pelle naturale: la similpelle di solito è PVC e al laser libera acido cloridrico.",
    material: "pelle",
  },
  {
    q: "Con un laser a diodo puoi tagliare una lastra di alluminio?",
    options: ["Sì, con più passate", "No: il diodo non taglia i metalli", "Sì, se è sottile"],
    correct: 1,
    explain: "I metalli riflettono la luce del diodo: per inciderli serve uno spray di marcatura, per tagliarli altre macchine.",
    material: "alluminio",
  },
  {
    q: "Quale filamento ha bisogno di una stampante chiusa per non deformarsi?",
    options: ["PLA", "PETG", "ABS"],
    correct: 2,
    explain: "L'ABS si ritira raffreddandosi: senza una camera chiusa e calda i pezzi si deformano e si staccano.",
    material: "abs",
  },
  {
    q: "Prima di stampare il nylon cosa bisogna fare?",
    options: ["Asciugare la bobina", "Raffreddare il piatto", "Niente di speciale"],
    correct: 0,
    explain: "Il nylon assorbe l'umidità dell'aria: umido fa bolle e pezzi deboli. Va asciugato e conservato all'asciutto.",
    material: "nylon",
  },
  {
    q: "Un filamento con fibra di carbonio (CF) cosa richiede?",
    options: ["Un ugello in acciaio temprato", "Un piatto più freddo", "Una velocità altissima"],
    correct: 0,
    explain: "Le fibre sono abrasive e consumano in fretta gli ugelli in ottone.",
    material: "nylon",
  },
  {
    q: "Il PETG si attacca anche troppo al piatto liscio in PEI. Cosa fai?",
    options: ["Alzo molto la temperatura", "Metto un velo di colla come distaccante", "Stampo senza piatto riscaldato"],
    correct: 1,
    explain: "Sul PEI liscio il PETG può strappare la superficie: un velo di colla lo stacca senza danni.",
    material: "petg",
  },
  {
    q: "Vuoi tagliare al laser un ingranaggio in POM (Delrin). Si può?",
    options: ["Sì, viene precisissimo", "No: bruciando libera formaldeide", "Solo con aria compressa"],
    correct: 1,
    explain: "Il POM va fresato con la CNC, dove dà bordi perfetti; al laser libera fumi tossici.",
    material: "pom",
  },
  {
    q: "Quale materiale è il migliore per il piano sacrificale della CNC?",
    options: ["MDF", "Plexiglass", "Alluminio"],
    correct: 0,
    explain: "L'MDF è economico, omogeneo e piatto: lo puoi spianare e rovinare senza problemi.",
    material: "mdf",
  },
  {
    q: "Compri compensato in un negozio di edilizia per tagliarlo al laser. Cosa può succedere?",
    options: ["Niente, è uguale", "La colla può lasciare punti non tagliati", "Il laser si rompe subito"],
    correct: 1,
    explain: "Meglio il compensato \"per laser\": la colla di quello da edilizia può fermare il taglio.",
    material: "compensato",
  },
  {
    q: "Tagli cartone al laser. Qual è il rischio principale?",
    options: ["Che si bagni", "Che prenda fuoco", "Che la fresa si spezzi"],
    correct: 1,
    explain: "Il cartone brucia in fretta: potenza bassa, velocità alta, aria compressa e mai lasciare il laser da solo.",
    material: "cartone",
  },
  {
    q: "Per un timbro personalizzato al laser che gomma usi?",
    options: ["Qualsiasi gomma", "Solo gomma venduta per laser (laser rubber)", "Gomma da cancellare"],
    correct: 1,
    explain: "Altre gomme possono contenere zolfo o cloro e liberare gas tossici.",
    material: "gomma_timbri",
  },
  {
    q: "Una CNC da banco come la 3018 può fresare l'acciaio?",
    options: ["Sì, piano piano", "No: non ha rigidità e potenza sufficienti", "Sì, con una fresa a V"],
    correct: 1,
    explain: "Rischi di rompere frese e macchina: l'acciaio si lavora in officina o si ordina il taglio laser/plasma.",
    material: "acciaio",
  },
  {
    q: "Su quale materiale anche il laser a diodo fa un'incisione chiara e bella?",
    options: ["Ardesia", "Vetro trasparente", "Acciaio senza spray"],
    correct: 0,
    explain: "L'ardesia diventa chiara dove passa il laser: ottima per sottopentola e targhe.",
    material: "ardesia",
  },
];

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
      if (q && !`${t(m.name)} ${m.name} ${t(m.summary)} ${m.uses.map((u) => t(u)).join(" ")}`.toLowerCase().includes(q))
        return false;
      return true;
    }).sort((a, b) => {
      // prima i materiali adatti alla macchina scelta, poi con limiti, poi da evitare
      if (process === "all") return 0;
      const rank: Record<Fit, number> = { si: 0, limitato: 1, no: 2 };
      return rank[a.fit[process]!] - rank[b.fit[process]!];
    });
  }, [process, needs, query, t]);

  const filtered = process !== "all" || needs.length > 0 || query.trim() !== "";
  function clearFilters() {
    setProcess("all");
    setNeeds([]);
    setQuery("");
  }

  // dal test: apre la scheda del materiale e ci porta lo sguardo
  function review(id: string) {
    clearFilters();
    setOpenId(id);
    window.setTimeout(
      () => document.getElementById(`mat-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" }),
      50,
    );
  }

  const families = FAMILIES.map((fam) => ({ fam, items: list.filter((m) => m.family === fam) })).filter(
    (f) => f.items.length > 0,
  );

  return (
    <section className="page mat-page">
      <header className="page-head">
        <div>
          <div className="overline">{t("Inizio")}</div>
          <h1>{t("Materiali")}</h1>
          <p className="sub">
            {t("Non sai quale materiale usare o come trattarlo? Qui trovi cosa ci puoi realizzare, le caratteristiche e come lavorarlo con CNC, laser e stampa 3D, con le cose da evitare. I valori sono indicativi: verifica sempre le indicazioni del produttore e fai una prova su uno scarto.")}
          </p>
        </div>
      </header>

      <div className="panel mat-filters">
        <div className="mat-filter-row">
          <span className="mat-filter-label">{t("Con quale macchina?")}</span>
          <div className="seg">
            {(["all", ...PROC_ORDER] as const).map((p) => (
              <button key={p} className={process === p ? "active" : ""} onClick={() => setProcess(p)}>
                {p === "all" ? t("Tutte") : t(PROCESS_LABEL[p])}
              </button>
            ))}
          </div>
        </div>
        <div className="mat-filter-row">
          <span className="mat-filter-label">{t("Cosa ti serve?")}</span>
          <div className="mat-chips">
            {(Object.keys(NEEDS) as Need[]).map((n) => (
              <button
                key={n}
                className={needs.includes(n) ? "mat-chip is-on" : "mat-chip"}
                aria-pressed={needs.includes(n)}
                onClick={() => setNeeds((cur) => (cur.includes(n) ? cur.filter((x) => x !== n) : [...cur, n]))}
              >
                {t(NEEDS[n])}
              </button>
            ))}
          </div>
        </div>
        <input
          className="mat-search"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("Cerca (es. ingranaggi, insegna, esterno…)")}
        />
        <div className="mat-filter-foot">
          <span className="muted">
            {t("{{n}} materiali", { n: list.length })}
            {filtered && (
              <>
                {" · "}
                <button className="mat-link" onClick={clearFilters}>
                  {t("Azzera i filtri")}
                </button>
              </>
            )}
          </span>
          <span className="mat-legend">
            {(["si", "limitato", "no"] as Fit[]).map((f) => (
              <span key={f} className={`mat-fit mat-fit-${f}`}>
                <b>{FIT_ICON[f]}</b> {t(FIT_LABEL[f])}
              </span>
            ))}
          </span>
        </div>
      </div>

      {families.length > 1 && (
        <nav className="mat-jump" aria-label={t("Famiglie di materiali")}>
          {families.map(({ fam, items }) => (
            <a
              key={fam}
              href={`#fam-${fam}`}
              onClick={(e) => {
                e.preventDefault();
                document.getElementById(`fam-${fam}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
              }}
            >
              {FAMILY_ICON[fam]} {t(fam)} <span className="muted">{items.length}</span>
            </a>
          ))}
          <a
            href="#mat-quiz"
            onClick={(e) => {
              e.preventDefault();
              document.getElementById("mat-quiz")?.scrollIntoView({ behavior: "smooth", block: "start" });
            }}
          >
            🎯 {t("Test")}
          </a>
        </nav>
      )}

      {list.length === 0 && (
        <div className="empty">
          <div className="empty-title">{t("Nessun materiale con questi filtri.")}</div>
          <div className="empty-sub">{t("Prova a cambiare processo, esigenza o ricerca.")}</div>
          <button className="btn btn-secondary" onClick={clearFilters}>
            {t("Azzera i filtri")}
          </button>
        </div>
      )}

      {families.map(({ fam, items }) => (
        <div key={fam} id={`fam-${fam}`} className="mat-section">
          <h2 className="mat-family">
            <span aria-hidden>{FAMILY_ICON[fam]}</span> {t(fam)}
            <span className="muted mat-family-n">{items.length}</span>
          </h2>
          <div className="mat-grid">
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
        </div>
      ))}

      <MaterialsQuiz onReview={review} />
    </section>
  );
}

function FitPill({ p, fit }: { p: Process; fit: Fit }) {
  const { t } = useTranslation();
  return (
    <span className={`mat-fit mat-fit-${fit}`} title={`${t(PROCESS_LABEL[p])}: ${t(FIT_LABEL[fit])}`}>
      <b>{FIT_ICON[fit]}</b> {t(PROCESS_LABEL[p])}
    </span>
  );
}

function Difficulty({ n }: { n: number }) {
  const { t } = useTranslation();
  return (
    <span className={`mat-diff mat-diff-${n}`}>
      <span className="mat-diff-bars" aria-hidden>
        {[1, 2, 3].map((i) => (
          <i key={i} className={i <= n ? "on" : ""} />
        ))}
      </span>
      {t(DIFF_LABEL[n])}
    </span>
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
  const all = PROC_ORDER.filter((p) => m.fit[p]);
  const procs = all.filter((p) => process === "all" || p === process);
  return (
    <div id={`mat-${m.id}`} className={`mat-card${open ? " is-open" : ""}`}>
      <button className="mat-card-head" onClick={onToggle} aria-expanded={open}>
        <span className="mat-card-title">
          <span className="mat-name">{t(m.name)}</span>
          <span className="mat-chevron" aria-hidden>
            {open ? "▴" : "▾"}
          </span>
        </span>
        <span className="mat-summary">{t(m.summary)}</span>
        <span className="mat-card-meta">
          {all.map((p) => (
            <FitPill key={p} p={p} fit={m.fit[p]!} />
          ))}
          <Difficulty n={m.difficulty} />
        </span>
      </button>
      {open && (
        <div className="mat-body">
          <div className="mat-cols">
            <div>
              <h4>{t("Cosa ci puoi realizzare")}</h4>
              <ul>
                {m.uses.map((x) => (
                  <li key={x}>{t(x)}</li>
                ))}
              </ul>
            </div>
            <div>
              <h4>{t("Caratteristiche")}</h4>
              <ul>
                {m.props.map((x) => (
                  <li key={x}>{t(x)}</li>
                ))}
              </ul>
            </div>
          </div>
          <div className="mat-how-grid">
            {procs.map((p) => (
              <div key={p} className={`mat-how mat-how-${m.fit[p]}`}>
                <h4>
                  <span className={`mat-fit mat-fit-${m.fit[p]}`}>
                    <b>{FIT_ICON[m.fit[p]!]}</b> {t(FIT_LABEL[m.fit[p]!])}
                  </span>{" "}
                  {t("Con {{proc}}", { proc: t(PROC_WORD[p]) })}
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
                    {p === "cnc" ? t("Usalo nella CNC guidata") : t("Usalo nel laser guidato")} →
                  </button>
                )}
                {p === "fdm" && m.fit[p] !== "no" && (
                  <div className="muted small">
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
          </div>
          {m.safety && (
            <div className="mat-safety">
              <strong>⚠ {t("Sicurezza")}</strong>
              <ul>
                {m.safety.map((x) => (
                  <li key={x}>{t(x)}</li>
                ))}
              </ul>
            </div>
          )}
          {m.finish && (
            <p className="mat-finish">
              <strong>{t("Finitura:")}</strong> {t(m.finish)}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ test

interface QuizSave {
  best: number;
  last: number | null;
}

function loadSave(): QuizSave {
  try {
    const s = JSON.parse(localStorage.getItem(QUIZ_KEY) ?? "null") as QuizSave | null;
    if (s && typeof s.best === "number") return s;
  } catch {
    /* niente salvataggio: si parte da zero */
  }
  return { best: 0, last: null };
}

function shuffled(n: number): number[] {
  const a = Array.from({ length: n }, (_, i) => i);
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

function MaterialsQuiz({ onReview }: { onReview: (id: string) => void }) {
  const { t } = useTranslation();
  const [save, setSave] = useState<QuizSave>(loadSave);
  // null = presentazione; numero = domanda corrente; QUIZ.length = risultato
  const [step, setStep] = useState<number | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [orders, setOrders] = useState<number[][]>([]);
  // indici delle domande di questo tentativo
  const [round, setRound] = useState<number[]>(() => QUIZ.map((_, i) => i).slice(0, ROUND));
  const QS = round.map((i) => QUIZ[i]);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    try {
      localStorage.setItem(QUIZ_KEY, JSON.stringify(save));
    } catch {
      /* archivio del browser non disponibile */
    }
  }, [save]);

  function start() {
    const pick = shuffled(QUIZ.length).slice(0, ROUND);
    setRound(pick);
    setOrders(pick.map((i) => shuffled(QUIZ[i].options.length)));
    setPicked([]);
    setStep(0);
  }

  const score = QS.filter((q, i) => picked[i] === q.correct).length;

  function next() {
    const n = (step ?? 0) + 1;
    if (n === QS.length) setSave((s) => ({ best: Math.max(s.best, score), last: score }));
    setStep(n);
    box.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  const head = (
    <div className="mat-quiz-head">
      <span className="mat-quiz-icon" aria-hidden>
        🎯
      </span>
      <div>
        <h3>{t("Mettiti alla prova")}</h3>
        <div className="muted small">
          {t("{{n}} domande a caso sui materiali, circa 2 minuti.", { n: QS.length })}
          {save.last !== null && ` ${t("Miglior risultato: {{best}} su {{n}}.", { best: save.best, n: QS.length })}`}
        </div>
      </div>
      {save.best === QS.length && <span className="badge badge-ok">{t("Esperto di materiali 🏅")}</span>}
    </div>
  );

  if (step === null) {
    return (
      <div className="panel mat-quiz" id="mat-quiz" ref={box}>
        {head}
        <button className="btn btn-primary" onClick={start}>
          {save.last === null ? t("Inizia il test") : t("Rifai il test")}
        </button>
      </div>
    );
  }

  if (step >= QS.length) {
    const wrong = QS.map((q, i) => ({ q, i })).filter(({ q, i }) => picked[i] !== q.correct);
    const msg =
      score === QS.length
        ? t("Perfetto! Conosci bene i materiali.")
        : score >= QS.length - 2
          ? t("Molto bene: rivedi solo questi punti.")
          : t("Ci sei quasi: rivedi questi punti e riprova.");
    return (
      <div className="panel mat-quiz" id="mat-quiz" ref={box}>
        {head}
        <div className="mat-quiz-result">
          <div className="mat-quiz-score">
            {score}
            <span className="muted">/{QS.length}</span>
          </div>
          <div>
            <strong>{msg}</strong>
            {score === QS.length && <div className="badge badge-ok">{t("Esperto di materiali 🏅")}</div>}
          </div>
        </div>
        {wrong.length > 0 && (
          <ul className="mat-quiz-wrong">
            {wrong.map(({ q, i }) => (
              <li key={i}>
                <div>{t(q.q)}</div>
                <div className="mat-quiz-right">✓ {t(q.options[q.correct])}</div>
                <div className="muted small">{t(q.explain)}</div>
                <button className="mat-link" onClick={() => onReview(q.material)}>
                  {t("Rivedi la scheda")} →
                </button>
              </li>
            ))}
          </ul>
        )}
        <button className="btn btn-primary" onClick={start}>
          {t("Rifai il test")}
        </button>
      </div>
    );
  }

  const q = QS[step];
  const chosen = picked[step];
  const answered = chosen !== undefined;
  const order = orders[step] ?? q.options.map((_, i) => i);
  return (
    <div className="panel mat-quiz" id="mat-quiz" ref={box}>
      {head}
      <div className="mat-quiz-progress">
        <span className="small muted">
          {t("Domanda {{i}} di {{n}}", { i: step + 1, n: QS.length })}
        </span>
        <div className="mat-quiz-bar">
          <i style={{ width: `${((step + (answered ? 1 : 0)) / QS.length) * 100}%` }} />
        </div>
      </div>
      <p className="mat-quiz-q">{t(q.q)}</p>
      <div className="mat-quiz-options">
        {order.map((oi, pos) => {
          let cls = "mat-quiz-opt";
          if (answered && oi === q.correct) cls += " is-right";
          else if (answered && oi === chosen) cls += " is-wrong";
          return (
            <button
              key={oi}
              className={cls}
              disabled={answered}
              onClick={() =>
                setPicked((cur) => {
                  const n = [...cur];
                  n[step] = oi;
                  return n;
                })
              }
            >
              <span className="mat-quiz-letter">{"ABC"[pos]}</span>
              <span>{t(q.options[oi])}</span>
            </button>
          );
        })}
      </div>
      {answered && (
        <div className={chosen === q.correct ? "mat-q-ok" : "mat-q-err"}>
          <strong>{chosen === q.correct ? t("Giusto!") : t("Non è questa.")}</strong> {t(q.explain)}
          {chosen !== q.correct && (
            <>
              {" "}
              <button className="mat-link" onClick={() => onReview(q.material)}>
                {t("Rivedi la scheda")} →
              </button>
            </>
          )}
        </div>
      )}
      <div className="mat-quiz-actions">
        <button className="btn btn-ghost" onClick={() => setStep(null)}>
          {t("Esci")}
        </button>
        <button className="btn btn-primary" disabled={!answered} onClick={next}>
          {step + 1 === QS.length ? t("Vedi il risultato") : t("Avanti")} →
        </button>
      </div>
    </div>
  );
}
