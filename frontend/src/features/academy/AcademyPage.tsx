import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ask } from "../../ask";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import {
  LESSONS,
  LEVELS,
  TRACKS,
  XP_DONE,
  XP_MADE,
  XP_QUIZ,
  type Lesson,
  type TrackId,
} from "./lessons";
import SlideDeck from "./slides/SlideDeck";
import "./academy.css";

// Accademia (2026-11-01): percorsi a lezioni brevi con file di prova,
// quiz e punti per imparare le basi di CNC, laser e stampa 3D ed essere
// sempre piu' autonomi. Progressi salvati nel browser (localStorage).

const STORAGE_KEY = "orcaforge.accademia.v1";
const TRACK_KEY = "orcaforge.accademia.percorso";

/** Il percorso aperto l'ultima volta: si riparte da lì. */
function lastTrack(): TrackId {
  const saved = localStorage.getItem(TRACK_KEY);
  return TRACKS.find((tr) => tr.id === saved)?.id ?? "base";
}

// Ordine in cui mostrare le risposte di una domanda: mescolato (nei dati la
// giusta è quasi sempre la prima) ma sempre uguale per la stessa domanda,
// così le risposte salvate (indici dei dati) restano valide.
function optionOrder(question: string, n: number): number[] {
  let h = 2166136261;
  for (let i = 0; i < question.length; i++) {
    h ^= question.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  const order = Array.from({ length: n }, (_, i) => i);
  for (let i = n - 1; i > 0; i--) {
    h = Math.imul(h ^ (h >>> 15), 2246822507) >>> 0;
    const j = h % (i + 1);
    [order[i], order[j]] = [order[j], order[i]];
  }
  return order;
}

// Guide esterne per chi inizia con la CNC (dalla lista awesome-makera,
// link verificati il 2026-11-14).
const CNC_GUIDES: { title: string; url: string; what: string }[] = [
  {
    title: "Makera Wiki – Getting Started",
    url: "https://wiki.makera.com/en/GettingStarted",
    what: "La guida ufficiale per iniziare: cosa serve sapere prima di fresare il primo pezzo.",
  },
  {
    title: "How to Set the Speeds & Feeds for Your CNC Projects",
    url: "https://www.instructables.com/How-to-Set-the-Speeds-Feeds-for-Your-CNC-Projects/",
    what: "Guida passo passo di Makera per scegliere giri del mandrino e velocità di avanzamento.",
  },
  {
    title: "CNC Machining A to Z",
    url: "https://github.com/Carvera-Community/cnc_a_to_z",
    what: "Il manuale della community per principianti: dalla fresa al fissaggio del pezzo, tutto spiegato da zero.",
  },
  {
    title: "Workholding Techniques for Small CNC Machines",
    url: "https://www.makera.com/blogs/article/best-workholding-techniques-for-small-cnc-machines",
    what: "Come bloccare il pezzo: morse, staffe, piastre e nastro biadesivo.",
  },
  {
    title: "Makera Z1 & Z1 Pro – How To's (video)",
    url: "https://www.youtube.com/playlist?list=PL7zu0ucQCuYQphHaGfYE3FWDDg4winQFE",
    what: "Brevi video ufficiali sull'uso pratico della Z1.",
  },
  {
    title: "Makera Wiki",
    url: "https://wiki.makera.com/",
    what: "Manuali ufficiali, risoluzione dei problemi e manutenzione.",
  },
];

interface LessonProgress {
  answers: Record<number, number>; // domanda -> risposta scelta (l'ultima)
  firstTry: Record<number, boolean>; // domanda -> giusta al primo colpo?
  done: boolean;
  made: boolean;
}

type Progress = Record<string, LessonProgress>;

const EMPTY: LessonProgress = { answers: {}, firstTry: {}, done: false, made: false };

function loadProgress(): Progress {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Progress) : {};
  } catch {
    return {};
  }
}

function lessonXp(p: LessonProgress | undefined): number {
  if (!p) return 0;
  const quiz = Object.values(p.firstTry).filter(Boolean).length * XP_QUIZ;
  return quiz + (p.done ? XP_DONE : 0) + (p.made ? XP_MADE : 0);
}

function levelOf(xp: number) {
  let idx = 0;
  LEVELS.forEach((l, i) => {
    if (xp >= l.min) idx = i;
  });
  const next = LEVELS[idx + 1];
  return { name: LEVELS[idx].name, next, idx };
}

export default function AcademyPage() {
  const { t } = useTranslation();
  const [progress, setProgress] = useState<Progress>(loadProgress);
  const [track, setTrack] = useState<TrackId | null>(lastTrack);
  const [openId, setOpenId] = useState<string | null>(null);
  // blocco appena aperto: quello sopra si chiude e sposta la pagina, quindi
  // lo si riporta in vista
  const show = useRef<string | null>(null);
  useLayoutEffect(() => {
    const el = show.current && document.getElementById(show.current);
    show.current = null;
    if (!el) return;
    const top = el.getBoundingClientRect().top;
    if (top < 60 || top > window.innerHeight * 0.4) el.scrollIntoView({ block: "start" });
  }, [track, openId]);
  // /accademia?lesson=fdm-7 (ricerca "Cosa vuoi fare?"): apre la lezione
  const [sp] = useSearchParams();
  const linkLesson = sp.get("lesson");
  useEffect(() => {
    const l = LESSONS.find((x) => x.id === linkLesson);
    if (l) {
      show.current = `lesson-${l.id}`;
      setTrack(l.track);
      setOpenId(l.id);
    }
  }, [linkLesson]);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(progress));
  }, [progress]);

  useEffect(() => {
    if (track) localStorage.setItem(TRACK_KEY, track);
  }, [track]);

  const totalXp = useMemo(
    () => LESSONS.reduce((sum, l) => sum + lessonXp(progress[l.id]), 0),
    [progress],
  );
  const level = levelOf(totalXp);

  function update(id: string, patch: (p: LessonProgress) => LessonProgress) {
    setProgress((cur) => ({ ...cur, [id]: patch(cur[id] ?? EMPTY) }));
  }

  const badges = TRACKS.flatMap((tr) => {
    const ls = LESSONS.filter((l) => l.track === tr.id);
    const done = ls.filter((l) => progress[l.id]?.done).length;
    const out: string[] = [];
    if (done >= 1) out.push(t("Primo passo · {{track}}", { track: t(tr.title) }));
    if (done === ls.length) out.push(`${t(tr.badge)} 🏅`);
    if (ls.every((l) => progress[l.id]?.made)) out.push(t("Mani in pasta · {{track}}", { track: t(tr.title) }));
    return out;
  });

  return (
    <section className="page">
      <header className="page-head">
        <div>
          <div className="overline">{t("Inizio")}</div>
          <h1>{t("Accademia")}</h1>
          <p className="sub">
            {t("Impara le basi con piccoli progetti di prova: ogni lezione spiega un concetto, apre il file già pronto o lo strumento giusto e finisce con un quiz. Guadagni punti, sblocchi la lezione successiva e, se realizzi davvero il pezzo, ottieni un bonus.")}
          </p>
        </div>
      </header>

      <div className="panel academy-score">
        <div>
          <div className="academy-level">{t(level.name)}</div>
          <div className="muted">
            {t("{{xp}} punti", { xp: totalXp })}
            {level.next
              ? t(" · {{n}} al livello {{name}}", { n: level.next.min - totalXp, name: t(level.next.name) })
              : t(" · livello massimo!")}
          </div>
          <div className="academy-bar">
            <div
              style={{
                width: `${
                  level.next
                    ? Math.round(
                        ((totalXp - LEVELS[level.idx].min) / (level.next.min - LEVELS[level.idx].min)) * 100,
                      )
                    : 100
                }%`,
              }}
            />
          </div>
        </div>
        <div className="academy-badges">
          {badges.length === 0 ? (
            <span className="muted">{t("Completa la prima lezione per la tua prima medaglia.")}</span>
          ) : (
            badges.map((b) => (
              <span key={b} className="badge badge-ok">
                {b}
              </span>
            ))
          )}
        </div>
      </div>

      <div className="academy-track-cards">
        {TRACKS.map((tr) => {
          const ls = LESSONS.filter((l) => l.track === tr.id);
          const done = ls.filter((l) => progress[l.id]?.done).length;
          const on = track === tr.id;
          return (
            <Fragment key={tr.id}>
              <button
                id={`track-${tr.id}`}
                type="button"
                aria-expanded={on}
                className={`panel academy-track-card academy-track-${tr.id}${on ? " academy-track-on" : ""}`}
                onClick={() => {
                  if (!on) show.current = `track-${tr.id}`;
                  setTrack(on ? null : tr.id);
                  setOpenId(null);
                }}
              >
                <div className="overline">{t(tr.badge)}</div>
                <div className="academy-track-title">{t(tr.title)}</div>
                <div className="muted small">
                  {done}/{ls.length} {t("lezioni completate")}
                </div>
              </button>
              {on && (
                <div className="academy-track-body">
                  <p className="muted">{t(tr.intro)}</p>

                  {ls.map((lesson, i) => {
                    const p = progress[lesson.id];
                    // aperta da un link ("Impara prima"): si legge anche se non ancora sbloccata
                    const unlocked = i === 0 || !!progress[ls[i - 1].id]?.done || lesson.id === linkLesson;
                    return (
                      <LessonCard
                        key={lesson.id}
                        n={i + 1}
                        lesson={lesson}
                        route={tr.route}
                        progress={p ?? EMPTY}
                        unlocked={unlocked}
                        open={openId === lesson.id}
                        onToggle={() => {
                          if (openId !== lesson.id) show.current = `lesson-${lesson.id}`;
                          setOpenId(openId === lesson.id ? null : lesson.id);
                        }}
                        onUpdate={(fn) => update(lesson.id, fn)}
                      />
                    );
                  })}

                  {tr.id === "cnc" && (
                    <div className="panel academy-links">
                      <h3>{t("Per saperne di più")}</h3>
                      <p className="muted small">
                        {t("Guide scelte dalla lista della community «awesome-makera». Sono in inglese: il traduttore del browser funziona bene.")}
                      </p>
                      <ul>
                        {CNC_GUIDES.map((g) => (
                          <li key={g.url}>
                            <a href={g.url} target="_blank" rel="noopener noreferrer">
                              {g.title} ↗
                            </a>
                            <div className="muted small">{t(g.what)}</div>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </Fragment>
          );
        })}
      </div>

      <div className="panel">
        <button
          className="btn btn-danger"
          onClick={() => {
            void ask(t("Azzerare tutti i progressi dell'Accademia?")).then((ok) => ok && setProgress({}));
          }}
        >
          {t("Azzera i progressi")}
        </button>
      </div>
    </section>
  );
}

function LessonCard({
  n,
  lesson,
  route,
  progress,
  unlocked,
  open,
  onToggle,
  onUpdate,
}: {
  n: number;
  lesson: Lesson;
  route: string;
  progress: LessonProgress;
  unlocked: boolean;
  open: boolean;
  onToggle: () => void;
  onUpdate: (fn: (p: LessonProgress) => LessonProgress) => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState("");
  const allCorrect = lesson.quiz.every((q, qi) => progress.answers[qi] === q.correct);
  const xp = lessonXp(progress);
  const maxXp = lesson.quiz.length * XP_QUIZ + XP_DONE + XP_MADE;

  async function openSample() {
    if (!lesson.sample) return;
    setOpening(true);
    setError("");
    try {
      const file = await api.academySample(lesson.sample);
      navigate(route, {
        state: {
          incoming: {
            file,
            meta: {
              source: "Accademia FabCompass",
              title: t("Lezione: {{title}}", { title: t(lesson.title) }),
              license: t("file di prova FabCompass, uso libero"),
            },
          },
        },
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setOpening(false);
    }
  }

  function answer(qi: number, choice: number) {
    onUpdate((p) => ({
      ...p,
      answers: { ...p.answers, [qi]: choice },
      // il punteggio conta solo il primo tentativo
      firstTry: qi in p.firstTry ? p.firstTry : { ...p.firstTry, [qi]: choice === lesson.quiz[qi].correct },
    }));
  }

  return (
    <div id={`lesson-${lesson.id}`} className={`panel academy-lesson${progress.done ? " academy-done" : ""}${unlocked ? "" : " academy-locked"}`}>
      <button className="academy-head" onClick={onToggle} disabled={!unlocked}>
        <span className={`guided-n${progress.done ? " academy-n-done" : unlocked ? "" : " academy-n-locked"}`}>
          {progress.done ? "✓" : unlocked ? n : "🔒"}
        </span>
        <span className="academy-title">{t(lesson.title)}</span>
        <span className="muted">
          {t("{{min}} min · {{xp}}/{{max}} punti", { min: lesson.minutes, xp, max: maxXp })}
        </span>
      </button>
      {!unlocked && <div className="academy-lock-hint">{t("Completa la lezione precedente per sbloccarla.")}</div>}
      {open && unlocked && (
        <div className="academy-body">
          <p>
            <strong>{t("Obiettivo:")}</strong> {t(lesson.goal)}
          </p>
          <SlideDeck id={lesson.id} />
          <details className="academy-more">
            <summary>{t("Leggi tutti i dettagli")}</summary>
            <ul>
              {lesson.learn.map((x) => (
                <li key={x}>{t(x)}</li>
              ))}
            </ul>
          </details>
          <h4>{t("Prova")}</h4>
          <ol>
            {lesson.steps.map((x) => (
              <li key={x}>{t(x)}</li>
            ))}
          </ol>
          <div className="conn-actions">
            {lesson.sample && (
              <button className="btn btn-secondary" onClick={() => void openSample()} disabled={opening}>
                {opening ? t("Apro il file…") : t("Apri il file di prova nella pagina guidata")}
              </button>
            )}
            {lesson.tool && (
              <button className="btn btn-secondary" onClick={() => navigate(lesson.tool!.to)}>
                {t(lesson.tool.label)} →
              </button>
            )}
          </div>
          {error && <div className="status-err">{error}</div>}

          <h4>{t("Quiz")}</h4>
          {lesson.quiz.map((q, qi) => {
            const chosen = progress.answers[qi];
            const answered = chosen !== undefined;
            return (
              <div key={q.q} className="academy-q">
                <div>
                  <strong>{t(q.q)}</strong>
                </div>
                {optionOrder(q.q, q.options.length).map((oi) => {
                  const opt = q.options[oi];
                  return (
                  <label
                    key={opt}
                    className={`guided-radio${
                      answered && oi === chosen ? (oi === q.correct ? " academy-right" : " academy-wrong") : ""
                    }`}
                  >
                    <input
                      type="radio"
                      name={`${lesson.id}-${qi}`}
                      checked={chosen === oi}
                      onChange={() => answer(qi, oi)}
                    />
                    <span>{t(opt)}</span>
                  </label>
                  );
                })}
                {answered &&
                  (chosen === q.correct ? (
                    <div className="academy-q-ok">
                      {t("Giusto")}
                      {progress.firstTry[qi] ? t(" (+{{xp}} punti)", { xp: XP_QUIZ }) : ""}. {t(q.explain)}
                    </div>
                  ) : (
                    <div className="academy-q-err">{t("Non proprio: riprova.")}</div>
                  ))}
              </div>
            );
          })}

          <div className="conn-actions">
            <button
              className="btn btn-primary"
              onClick={() => onUpdate((p) => ({ ...p, done: true }))}
              disabled={!allCorrect || progress.done}
            >
              {progress.done ? t("Lezione completata ✓") : t("Completa la lezione (+{{xp}} punti)", { xp: XP_DONE })}
            </button>
          </div>
          {!allCorrect && <div className="muted">{t("Rispondi correttamente a tutte le domande per completarla.")}</div>}

          <div className="academy-make">
            <strong>{t("Sfida pratica (bonus +{{xp}}):", { xp: XP_MADE })}</strong> {t(lesson.make)}
            <label className="guided-radio">
              <input
                type="checkbox"
                checked={progress.made}
                disabled={!progress.done}
                onChange={(e) => onUpdate((p) => ({ ...p, made: e.target.checked }))}
              />
              <span>{t("L'ho realizzato davvero sulla macchina")}</span>
            </label>
          </div>
        </div>
      )}
    </div>
  );
}