import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import type { Process } from "../../types";
import {
  LESSONS,
  LEVELS,
  TRACKS,
  XP_DONE,
  XP_MADE,
  XP_QUIZ,
  type Lesson,
} from "./lessons";

// Accademia (2026-11-01): percorsi a lezioni brevi con file di prova,
// quiz e punti per imparare le basi di CNC, laser e stampa 3D ed essere
// sempre piu' autonomi. Progressi salvati nel browser (localStorage).

const STORAGE_KEY = "orcaforge.accademia.v1";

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
  const [progress, setProgress] = useState<Progress>(loadProgress);
  const [track, setTrack] = useState<Process>("cnc");
  const [openId, setOpenId] = useState<string | null>(null);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(progress));
  }, [progress]);

  const totalXp = useMemo(
    () => LESSONS.reduce((sum, l) => sum + lessonXp(progress[l.id]), 0),
    [progress],
  );
  const level = levelOf(totalXp);
  const lessons = LESSONS.filter((l) => l.track === track);
  const trackInfo = TRACKS.find((t) => t.id === track)!;

  function update(id: string, patch: (p: LessonProgress) => LessonProgress) {
    setProgress((cur) => ({ ...cur, [id]: patch(cur[id] ?? EMPTY) }));
  }

  const badges = TRACKS.flatMap((t) => {
    const ls = LESSONS.filter((l) => l.track === t.id);
    const done = ls.filter((l) => progress[l.id]?.done).length;
    const out: string[] = [];
    if (done >= 1) out.push(`Primo passo · ${t.title}`);
    if (done === ls.length) out.push(`${t.badge} 🏅`);
    if (ls.every((l) => progress[l.id]?.made)) out.push(`Mani in pasta · ${t.title}`);
    return out;
  });

  return (
    <section className="page">
      <h1>Accademia</h1>
      <p className="muted">
        Impara le basi con piccoli progetti di prova: ogni lezione spiega un concetto, apre il file
        già pronto nella pagina guidata e finisce con un quiz. Guadagni punti, sblocchi la lezione
        successiva e, se realizzi davvero il pezzo, ottieni un bonus.
      </p>

      <div className="panel academy-score">
        <div>
          <div className="academy-level">{level.name}</div>
          <div className="muted">
            {totalXp} punti
            {level.next ? ` · ${level.next.min - totalXp} al livello ${level.next.name}` : " · livello massimo!"}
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
            <span className="muted">Completa la prima lezione per la tua prima medaglia.</span>
          ) : (
            badges.map((b) => (
              <span key={b} className="badge badge-ok">
                {b}
              </span>
            ))
          )}
        </div>
      </div>

      <div className="seg academy-tracks">
        {TRACKS.map((t) => {
          const ls = LESSONS.filter((l) => l.track === t.id);
          const done = ls.filter((l) => progress[l.id]?.done).length;
          return (
            <button
              key={t.id}
              className={track === t.id ? "active" : ""}
              onClick={() => {
                setTrack(t.id);
                setOpenId(null);
              }}
            >
              {t.title} · {done}/{ls.length}
            </button>
          );
        })}
      </div>
      <p className="muted">{trackInfo.intro}</p>

      {lessons.map((lesson, i) => {
        const p = progress[lesson.id];
        const unlocked = i === 0 || !!progress[lessons[i - 1].id]?.done;
        return (
          <LessonCard
            key={lesson.id}
            n={i + 1}
            lesson={lesson}
            route={trackInfo.route}
            progress={p ?? EMPTY}
            unlocked={unlocked}
            open={openId === lesson.id}
            onToggle={() => setOpenId((cur) => (cur === lesson.id ? null : lesson.id))}
            onUpdate={(fn) => update(lesson.id, fn)}
          />
        );
      })}

      <div className="panel">
        <button
          className="mini"
          onClick={() => {
            if (window.confirm("Azzerare tutti i progressi dell'Accademia?")) setProgress({});
          }}
        >
          Azzera i progressi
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
  const navigate = useNavigate();
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState("");
  const allCorrect = lesson.quiz.every((q, qi) => progress.answers[qi] === q.correct);
  const xp = lessonXp(progress);
  const maxXp = lesson.quiz.length * XP_QUIZ + XP_DONE + XP_MADE;

  async function openSample() {
    setOpening(true);
    setError("");
    try {
      const file = await api.academySample(lesson.sample);
      navigate(route, {
        state: {
          incoming: {
            file,
            meta: {
              source: "Accademia OrcaForge",
              title: `Lezione: ${lesson.title}`,
              license: "file di prova OrcaForge, uso libero",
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
    <div className={`panel academy-lesson${progress.done ? " academy-done" : ""}${unlocked ? "" : " academy-locked"}`}>
      <button className="academy-head" onClick={onToggle} disabled={!unlocked}>
        <span className="guided-n">{progress.done ? "✓" : unlocked ? n : "🔒"}</span>
        <span className="academy-title">{lesson.title}</span>
        <span className="muted">
          {lesson.minutes} min · {xp}/{maxXp} punti
        </span>
      </button>
      {!unlocked && <div className="muted">Completa la lezione precedente per sbloccarla.</div>}
      {open && unlocked && (
        <div className="academy-body">
          <p>
            <strong>Obiettivo:</strong> {lesson.goal}
          </p>
          <h4>Cosa imparerai</h4>
          <ul>
            {lesson.learn.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
          <h4>Prova</h4>
          <ol>
            {lesson.steps.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ol>
          <div className="conn-actions">
            <button onClick={() => void openSample()} disabled={opening}>
              {opening ? "Apro il file…" : "Apri il file di prova nella pagina guidata"}
            </button>
          </div>
          {error && <div className="error">{error}</div>}

          <h4>Quiz</h4>
          {lesson.quiz.map((q, qi) => {
            const chosen = progress.answers[qi];
            const answered = chosen !== undefined;
            return (
              <div key={q.q} className="academy-q">
                <div>
                  <strong>{q.q}</strong>
                </div>
                {q.options.map((opt, oi) => (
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
                    <span>{opt}</span>
                  </label>
                ))}
                {answered &&
                  (chosen === q.correct ? (
                    <div className="conn-ok">
                      Giusto{progress.firstTry[qi] ? ` (+${XP_QUIZ} punti)` : ""}. {q.explain}
                    </div>
                  ) : (
                    <div className="error">Non proprio: riprova.</div>
                  ))}
              </div>
            );
          })}

          <div className="conn-actions">
            <button
              onClick={() => onUpdate((p) => ({ ...p, done: true }))}
              disabled={!allCorrect || progress.done}
            >
              {progress.done ? "Lezione completata ✓" : `Completa la lezione (+${XP_DONE} punti)`}
            </button>
          </div>
          {!allCorrect && <div className="muted">Rispondi correttamente a tutte le domande per completarla.</div>}

          <div className="academy-make">
            <strong>Sfida pratica (bonus +{XP_MADE}):</strong> {lesson.make}
            <label className="guided-radio">
              <input
                type="checkbox"
                checked={progress.made}
                disabled={!progress.done}
                onChange={(e) => onUpdate((p) => ({ ...p, made: e.target.checked }))}
              />
              <span>L'ho realizzato davvero sulla macchina</span>
            </label>
          </div>
        </div>
      )}
    </div>
  );
}
