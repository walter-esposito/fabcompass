import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

// Attrezzi di disegno delle slide animate dell'Accademia. Ogni scena è una
// funzione del tempo p (0 → 1): lo stesso p dà sempre lo stesso disegno, così
// si può mettere in pausa, tornare indietro e controllare i fotogrammi. A p = 1
// deve restare il disegno che spiega il concetto (è quello che vede chi ha le
// animazioni ridotte). Tela: 400 × 225.

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type O = any;
export type Scene = (p: number, o: O) => ReactNode;
export type P2 = [number, number];

export const WOOD = "#d9b98a";
export const WOOD_D = "#a8834f";
export const WALNUT = "#7a5230";
export const CUT = "#3b2a18";
export const STEEL = "#b8c0cc";
export const STEEL_D = "#7c8796";
export const BED = "#3a4250";
export const ACC = "var(--accent)";
export const OK = "var(--ok)";
export const ERR = "var(--err)";
export const WARN = "var(--warn)";
export const INFO = "var(--info)";
export const FDM = "var(--fdm)";
export const TXT = "var(--text)";
export const MUT = "var(--muted)";
export const PAN = "var(--panel-2)";
export const LINE = "var(--border-strong)";
export const RED = "#ff3b30";
export const BLUE = "#3b82f6";

export const clamp = (x: number) => Math.max(0, Math.min(1, x));
export const lin = (p: number, a: number, b: number) => clamp((p - a) / (b - a));
export const seg = (p: number, a: number, b: number) => {
  const x = lin(p, a, b);
  return x * x * (3 - 2 * x);
};
export const mix = (a: number, b: number, k: number) => a + (b - a) * k;
export const range = (n: number) => Array.from({ length: n }, (_, i) => i);
// numero «a caso» ma sempre uguale
export const rnd = (i: number) => {
  const x = Math.sin(i * 127.1 + 11.7) * 43758.5453;
  return x - Math.floor(x);
};

export const rectPts = (x: number, y: number, w: number, h: number): P2[] => [
  [x, y + h],
  [x + w, y + h],
  [x + w, y],
  [x, y],
];
export const circPts = (cx: number, cy: number, r: number, n = 48): P2[] =>
  range(n).map((i) => [cx + r * Math.cos((i / n) * 2 * Math.PI), cy + r * Math.sin((i / n) * 2 * Math.PI)]);
export const starPts = (cx: number, cy: number, r: number): P2[] =>
  range(10).map((i) => {
    const a = -Math.PI / 2 + (i * Math.PI) / 5;
    const q = i % 2 ? r * 0.45 : r;
    return [cx + q * Math.cos(a), cy + q * Math.sin(a)];
  });
export const str = (pts: P2[]) => pts.map((q) => `${q[0].toFixed(1)},${q[1].toFixed(1)}`).join(" ");

// Percorre una linea chiusa: dove sono arrivato e il pezzo già disegnato.
export function walk(pts: P2[], k: number, closed = true): { at: P2; done: string } {
  const all = closed ? [...pts, pts[0]] : pts;
  const len = all.slice(1).map((q, i) => Math.hypot(q[0] - all[i][0], q[1] - all[i][1]));
  let left = len.reduce((a, b) => a + b, 0) * clamp(k);
  const out: P2[] = [all[0]];
  for (let i = 0; i < len.length; i++) {
    if (left >= len[i]) {
      out.push(all[i + 1]);
      left -= len[i];
    } else {
      const f = left / len[i];
      out.push([mix(all[i][0], all[i + 1][0], f), mix(all[i][1], all[i + 1][1], f)]);
      break;
    }
  }
  return { at: out[out.length - 1], done: str(out) };
}

export function Txt({ x, y, s = 14, c = TXT, b, a = "middle", k = 1, children }: { x: number; y: number; s?: number; c?: string; b?: boolean; a?: "start" | "middle" | "end"; k?: number; children: string }) {
  const { t, i18n } = useTranslation();
  if (k <= 0) return null;
  const w = t(children);
  return (
    <text x={x} y={y} fontSize={s} fill={c} fontWeight={b ? 700 : 500} textAnchor={a} opacity={k}>
      {i18n.language?.startsWith("it") ? w : w.replace(/(\d),(\d)/g, "$1.$2")}
    </text>
  );
}

// Quota con le due frecce
export function Dim({ x1, y1, x2, y2, l, c = TXT, k = 1, dx = 0, dy = -6, a = "middle" }: { x1: number; y1: number; x2: number; y2: number; l: string; c?: string; k?: number; dx?: number; dy?: number; a?: "start" | "middle" | "end" }) {
  if (k <= 0) return null;
  const an = Math.atan2(y2 - y1, x2 - x1);
  const tip = (x: number, y: number, d: number) =>
    `M${x + 7 * Math.cos(d + 0.45)},${y + 7 * Math.sin(d + 0.45)}L${x},${y}L${x + 7 * Math.cos(d - 0.45)},${y + 7 * Math.sin(d - 0.45)}`;
  return (
    <g opacity={k}>
      <path d={`M${x1},${y1}L${x2},${y2}${tip(x1, y1, an)}${tip(x2, y2, an + Math.PI)}`} stroke={c} strokeWidth={1.6} fill="none" />
      <Txt x={(x1 + x2) / 2 + dx} y={(y1 + y2) / 2 + dy} c={c} b a={a}>
        {l}
      </Txt>
    </g>
  );
}

export function Arrow({ x1, y1, x2, y2, c = ACC, k = 1, w = 3 }: { x1: number; y1: number; x2: number; y2: number; c?: string; k?: number; w?: number }) {
  if (k <= 0) return null;
  const x = mix(x1, x2, k);
  const y = mix(y1, y2, k);
  const an = Math.atan2(y2 - y1, x2 - x1) + Math.PI;
  return (
    <path
      d={`M${x1},${y1}L${x},${y}M${x + 9 * Math.cos(an + 0.5)},${y + 9 * Math.sin(an + 0.5)}L${x},${y}L${x + 9 * Math.cos(an - 0.5)},${y + 9 * Math.sin(an - 0.5)}`}
      stroke={c}
      strokeWidth={w}
      strokeLinecap="round"
      strokeLinejoin="round"
      fill="none"
    />
  );
}

export type MarkKind = "ok" | "no" | "warn" | "opt" | string;
// Bollino: ✓, ✗, !, ○ oppure un numero
export function Mark({ x, y, m, k = 1, r = 12 }: { x: number; y: number; m: MarkKind; k?: number; r?: number }) {
  if (k <= 0) return null;
  const c = m === "ok" ? OK : m === "no" ? ERR : m === "warn" ? WARN : m === "opt" ? "var(--faint)" : ACC;
  const pop = k < 1 ? k * (1 + 0.5 * Math.sin(k * Math.PI)) : 1;
  return (
    <g transform={`translate(${x} ${y}) scale(${(pop * r) / 12})`}>
      <circle r={12} fill={m === "opt" ? "none" : c} stroke={c} strokeWidth={2} />
      {m === "ok" && <path d="M-5.5,0.5L-1.5,4.5L6,-4" stroke="#0b0e14" strokeWidth={3} fill="none" strokeLinecap="round" strokeLinejoin="round" />}
      {m === "no" && <path d="M-4.5,-4.5L4.5,4.5M4.5,-4.5L-4.5,4.5" stroke="#0b0e14" strokeWidth={3} strokeLinecap="round" />}
      {m === "warn" && <path d="M0,-6.5L0,1.5M0,6L0,6.2" stroke="#0b0e14" strokeWidth={3} strokeLinecap="round" />}
      {!["ok", "no", "warn", "opt"].includes(m) && (
        <text y={5} fontSize={14} fontWeight={800} textAnchor="middle" fill="#0b0e14">
          {m}
        </text>
      )}
    </g>
  );
}

// Fresa vista di lato: la punta sta in (x, y)
export function Mill({ x, y, kind = "flat", w = 16, spin = 0, top = -20 }: { x: number; y: number; kind?: "flat" | "v" | "drill" | "ball" | "face"; w?: number; spin?: number; top?: number }) {
  const r = w / 2;
  const h = kind === "v" ? Math.max(44, r * 1.73 + 8) : 44;
  const s = ((spin * 60) % 12) - 12;
  const body =
    kind === "v"
      ? `M${-r},${-h}V${-r * 1.73}L0,0L${r},${-r * 1.73}V${-h}Z`
      : kind === "drill"
        ? `M${-r},${-h}V${-r * 0.6}L0,0L${r},${-r * 0.6}V${-h}Z`
        : kind === "ball"
          ? `M${-r},${-h}V${-r}A${r},${r} 0 0 0 ${r},${-r}V${-h}Z`
          : `M${-r},${-h}V0H${r}V${-h}Z`;
  const id = `ml${kind}${w}`;
  return (
    <g transform={`translate(${x} ${y})`}>
      <clipPath id={id}>
        <path d={body} />
      </clipPath>
      <rect x={-19} y={top - y} width={38} height={Math.max(0, y - top - h - 14)} rx={3} fill="#566070" />
      <path d={`M-13,${-h - 16}H13L9,${-h}H-9Z`} fill={STEEL_D} />
      <path d={body} fill={STEEL} stroke={STEEL_D} />
      <g clipPath={`url(#${id})`} stroke={STEEL_D} strokeWidth={2.5}>
        {range(7).map((i) => (
          <path key={i} d={`M${-r - 2},${-h + i * 12 + s + 12}L${r + 2},${-h + i * 12 + s}`} />
        ))}
      </g>
    </g>
  );
}

// Fresa vista dall'alto
export function MillTop({ x, y, r = 14, spin = 0 }: { x: number; y: number; r?: number; spin?: number }) {
  return (
    <g transform={`translate(${x} ${y}) rotate(${spin * 360})`}>
      <circle r={r} fill={STEEL} stroke="#fff" strokeWidth={1.5} />
      <path d={`M0,${-r}A${r / 2},${r / 2} 0 0 1 0,0A${r / 2},${r / 2} 0 0 0 0,${r}`} stroke={STEEL_D} strokeWidth={2.5} fill="none" />
    </g>
  );
}

// Testa laser con il raggio fino a y2
export function Laser({ x, y, y2, c = BLUE, on = true }: { x: number; y: number; y2: number; c?: string; on?: boolean }) {
  return (
    <g>
      {on && (
        <>
          <path d={`M${x - 5},${y}L${x},${y2}L${x + 5},${y}Z`} fill={c} opacity={0.45} />
          <path d={`M${x},${y}V${y2}`} stroke={c} strokeWidth={2.5} />
          <circle cx={x} cy={y2} r={5} fill="#fff" opacity={0.9} />
          <circle cx={x} cy={y2} r={9} fill={c} opacity={0.35} />
        </>
      )}
      <path d={`M${x - 17},${y - 46}H${x + 17}V${y - 12}L${x + 7},${y}H${x - 7}L${x - 17},${y - 12}Z`} fill="#566070" stroke={STEEL_D} />
      <rect x={x - 17} y={y - 34} width={34} height={5} fill={ACC} />
    </g>
  );
}

// Ugello della stampante: la punta sta in (x, y)
export function Nozzle({ x, y, c = FDM, s = 1 }: { x: number; y: number; c?: string; s?: number }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${s})`}>
      <rect x={-3} y={-52} width={6} height={14} fill={c} />
      <rect x={-14} y={-40} width={28} height={20} rx={2} fill="#566070" />
      <path d="M-10,-20H10V-12L3,0H-3L-10,-12Z" fill="#d6a545" stroke="#8d6a22" />
    </g>
  );
}

export function Board({ x = 60, y = 120, w = 280, h = 60, c = WOOD, s = WOOD_D }: { x?: number; y?: number; w?: number; h?: number; c?: string; s?: string }) {
  return (
    <g>
      <rect x={x} y={y} width={w} height={h} fill={c} stroke={s} />
      {h > 30 &&
        range(3).map((i) => (
          <path key={i} d={`M${x + 6},${y + (h * (i + 1)) / 4}q${w / 4},${i % 2 ? 5 : -5} ${w / 2 - 6},0t${w / 2 - 6},0`} stroke={s} opacity={0.35} fill="none" />
        ))}
    </g>
  );
}

// Bollino e didascalia sotto un riquadro
export const Cap = ({ x, m, k, children }: { x: number; m: MarkKind; k: number; children: string }) => (
  <>
    <Mark x={x + 18} y={192} m={m} k={k} r={9} />
    <Txt x={x + 33} y={197} a="start" s={13} b>
      {children}
    </Txt>
  </>
);

export const Panel = ({ x, w, k = 1, children }: { x: number; w: number; k?: number; children?: ReactNode }) => (
  <g opacity={k}>
    <rect x={x} y={14} width={w} height={197} rx={10} fill={PAN} stroke={LINE} opacity={0.75} />
    {children}
  </g>
);

export const hsl = (h: number, s = 70, l = 55) => `hsl(${h.toFixed(0)} ${s}% ${l}%)`;
