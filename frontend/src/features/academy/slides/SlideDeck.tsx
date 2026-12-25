import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { DECKS } from "./decks";
import { SCENES } from "./scenes";
import "./slides.css";

// Slide animate della lezione: partono da sole, si fermano con un tocco, si
// scorrono col dito o con le frecce. Con le animazioni ridotte resta il
// disegno finale e si va avanti a mano.

const PLAY_MS = 5200; // durata dell'animazione
const readMs = (chars: number) => 1200 + chars * 32; // poi il tempo per leggere

const lessMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export default function SlideDeck({ id }: { id: string }) {
  const { t } = useTranslation();
  const slides = DECKS[id] ?? [];
  const [still] = useState(lessMotion);
  const [i, setI] = useState(0);
  const [ms, setMs] = useState(still ? PLAY_MS : 0);
  const [playing, setPlaying] = useState(!still);
  const [seen, setSeen] = useState(true); // sullo schermo?
  const box = useRef<HTMLDivElement>(null);
  const touch = useRef<{ x: number; y: number } | null>(null);
  const swiped = useRef(false);

  const slide = slides[i];
  const h = slide ? t(slide.h) : "";
  const d = slide?.d ? t(slide.d) : "";
  const total = PLAY_MS + readMs(h.length + d.length);
  const last = i === slides.length - 1;
  const ended = last && ms >= total;

  useEffect(() => {
    const el = box.current;
    if (!el || !("IntersectionObserver" in window)) return;
    const io = new IntersectionObserver(([e]) => setSeen(e.isIntersecting), { threshold: 0.4 });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (!playing || !seen) return;
    let raf = 0;
    let before = performance.now();
    const tick = (now: number) => {
      const dt = now - before;
      // 30 disegni al secondo bastano, e il telefono scalda meno
      if (dt >= 31) {
        before = now;
        // dopo una pausa del browser non si salta avanti
        setMs((v) => Math.min(total, v + Math.min(dt, 100)));
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, seen, total, i]);

  useEffect(() => {
    if (!playing || ms < total) return;
    if (last) setPlaying(false);
    else {
      setI(i + 1);
      setMs(0);
    }
  }, [ms, total, playing, last, i]);

  if (!slide) return null;

  function go(n: number) {
    const k = Math.max(0, Math.min(slides.length - 1, n));
    setI(k);
    setMs(still ? PLAY_MS : 0);
    if (!still) setPlaying(true);
  }
  function toggle() {
    if (ended) go(0);
    else if (still || ms >= total) {
      setMs(0);
      setPlaying(true);
    } else setPlaying((v) => !v);
  }

  const p = Math.min(1, ms / PLAY_MS);
  const label = playing ? t("Pausa") : ended ? t("Rivedi dall'inizio") : t("Riproduci");
  return (
    <div
      className="sl"
      ref={box}
      role="group"
      aria-roledescription={t("slide animate")}
      aria-label={t("Slide {{n}} di {{tot}}", { n: i + 1, tot: slides.length })}
      onKeyDown={(e) => {
        if (e.key === "ArrowRight") go(i + 1);
        else if (e.key === "ArrowLeft") go(i - 1);
        else return;
        e.preventDefault();
      }}
    >
      <div className="sl-bars">
        {slides.map((s, n) => (
          <button key={n} type="button" onClick={() => go(n)} aria-label={`${n + 1}. ${t(s.h)}`} aria-current={n === i ? "step" : undefined}>
            <span>
              <i style={{ width: `${n < i ? 100 : n > i ? 0 : still ? 100 : (ms / total) * 100}%` }} />
            </span>
          </button>
        ))}
      </div>
      <div
        className="sl-stage"
        onTouchStart={(e) => {
          touch.current = { x: e.touches[0].clientX, y: e.touches[0].clientY };
          swiped.current = false;
        }}
        onTouchEnd={(e) => {
          const a = touch.current;
          touch.current = null;
          if (!a) return;
          const dx = e.changedTouches[0].clientX - a.x;
          if (Math.abs(dx) > 45 && Math.abs(dx) > 1.5 * Math.abs(e.changedTouches[0].clientY - a.y)) {
            swiped.current = true;
            go(i + (dx < 0 ? 1 : -1));
          }
        }}
        onClick={() => {
          if (!swiped.current) toggle();
          swiped.current = false;
        }}
      >
        <svg viewBox="0 0 400 225" role="img" aria-label={`${h}. ${d}`}>
          {SCENES[slide.s](p, slide.o ?? {})}
        </svg>
        {!playing && !still && <span className="sl-paused" aria-hidden="true">{ended ? "↻" : "▶"}</span>}
      </div>
      <div className="sl-foot">
        <button type="button" className="sl-btn" onClick={() => go(i - 1)} disabled={i === 0} aria-label={t("Slide precedente")}>
          ‹
        </button>
        <div className="sl-text">
          <strong>{h}</strong>
          {d && <span>{d}</span>}
        </div>
        <button type="button" className="sl-btn" onClick={toggle} aria-label={label} title={label}>
          {playing ? "❚❚" : ended ? "↻" : "▶"}
        </button>
        <button type="button" className="sl-btn" onClick={() => go(i + 1)} disabled={last} aria-label={t("Slide successiva")}>
          ›
        </button>
      </div>
    </div>
  );
}
