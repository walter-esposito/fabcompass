import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ACC, Arrow, BLUE, Dim, FDM, INFO, LINE, MUT, Mark, Nozzle, OK, PAN, RED, STEEL, STEEL_D, TXT, Txt, WARN, WOOD, WOOD_D, hsl, lin, mix, range, rnd, seg, str, type P2, type Scene } from "./kit";

// Scene degli oggetti: mattoncini, ingranaggi, mappe, orologi, tessuti…

const Brick = ({ x, y, n = 2, c }: { x: number; y: number; n?: number; c: string }) => (
  <g transform={`translate(${x} ${y})`}>
    {range(n).map((i) => (
      <rect key={i} x={7 + i * 30} y={-7} width={16} height={8} fill={c} stroke="#0b0e14" strokeOpacity={0.4} />
    ))}
    <rect width={n * 30} height={22} fill={c} stroke="#0b0e14" strokeOpacity={0.5} />
  </g>
);

const bricks: Scene = (p) => {
  const L: [number, number, number, string][] = [
    [80, 0, 4, BLUE],
    [200, 0, 4, "#22c55e"],
    [80, 1, 2, "#facc15"],
    [140, 1, 4, RED],
    [260, 1, 2, BLUE],
    [80, 2, 3, "#22c55e"],
    [170, 2, 3, "#facc15"],
    [260, 2, 2, RED],
  ];
  return (
    <>
      <rect x={60} y={184} width={280} height={12} fill={STEEL_D} />
      {L.map(([x, r, n, c], i) => {
        const k = seg(p, i * 0.1, i * 0.1 + 0.16);
        return k > 0 ? <Brick key={i} x={x} y={mix(10, 162 - r * 22, k)} n={n} c={c} /> : null;
      })}
      <Dim x1={80} y1={92} x2={110} y2={92} l="8 mm" k={seg(p, 0.88, 1)} />
    </>
  );
};

const kitcard: Scene = (p) => {
  const o = seg(p, 0.2, 0.45);
  const j = seg(p, 0.55, 0.9);
  const tree = "M0,-56L22,-20H12L34,16H10V34H-10V16H-34L-12,-20H-22Z";
  return (
    <>
      <rect x={20} y={36} width={170} height={150} rx={8} fill="none" stroke={FDM} strokeWidth={10} />
      <path d="M105,36V186" stroke={FDM} strokeWidth={5} />
      {[62, 148].map((x) => (
        <g key={x}>
          <path d={tree} transform={`translate(${x} 120)`} fill="#0b0e14" stroke={LINE} strokeDasharray="4 3" />
          <path d={`M${x},186v-26M${x - 34},130h${x < 100 ? -8 : 0}M${x + 34},130h${x > 100 ? 4 : 0}`} stroke={FDM} strokeWidth={3} opacity={1 - o} />
        </g>
      ))}
      <g transform={`translate(${mix(62, 300, o)} 120)`}>
        <path d={tree} fill="#22c55e" stroke="#14532d" />
        <path d="M0,-12V34" stroke="#0b0e14" strokeWidth={4} />
      </g>
      <g transform={`translate(${mix(148, 300, o)} ${mix(120, mix(64, 120, j), o)}) scale(${mix(1, 0.35, j)} 1)`} opacity={1}>
        <path d={tree} fill="#4ade80" stroke="#14532d" />
      </g>
      <Mark x={366} y={60} m="ok" k={seg(p, 0.9, 1)} r={14} />
    </>
  );
};

const lightArt: Scene = (p) => {
  const on = seg(p, 0.6, 0.85);
  const T = ["M0,120V60L40,30L80,66L120,24V120Z", "M0,120V92Q40,66 80,92T120,84V120Z", "M18,120V74H26V120M70,120V62H80V120M96,120V80H102V120M0,110H120V120H0Z"];
  return (
    <>
      <path d="M40,178H330L360,204H70Z" fill="#4b3621" />
      {range(3).map((i) => {
        const k = seg(p, i * 0.17, i * 0.17 + 0.25);
        return (
          <g key={i} transform={`translate(${70 + i * 62} ${mix(-150, 34 + i * 10, k)})`}>
            <rect width={140} height={140} rx={4} fill={on > 0 ? "#fde68a" : "#dbeafe"} fillOpacity={mix(0.13, 0.24, on)} stroke={on > 0.3 ? "#fcd34d" : "#93c5fd"} strokeWidth={2} />
            <path d={T[i]} transform="translate(10 12)" fill={on > 0.3 ? ["#fcd34d", "#f59e0b", "#7c2d12"][i] : ["#94a3b8", "#64748b", "#334155"][i]} opacity={0.92} />
          </g>
        );
      })}
      <path d="M58,190H346" stroke={on > 0.1 ? "#fef08a" : "#6b7280"} strokeWidth={6} strokeDasharray="8 8" />
      <Txt x={352} y={50} b c={on > 0.5 ? "#fde047" : MUT}>
        {on > 0.5 ? "accesa" : "spenta"}
      </Txt>
    </>
  );
};

const gearPath = (z: number, m: number) => {
  const r = (z * m) / 2;
  let d = "";
  for (let i = 0; i < z; i++) {
    const a = (i / z) * 2 * Math.PI;
    const s = (2 * Math.PI) / z;
    const q = (rr: number, f: number) => `${(rr * Math.cos(a + f * s)).toFixed(1)},${(rr * Math.sin(a + f * s)).toFixed(1)}`;
    d += `${i ? "L" : "M"}${q(r - m * 1.15, -0.36)}L${q(r, -0.24)}L${q(r + m * 0.9, -0.1)}L${q(r + m * 0.9, 0.1)}L${q(r, 0.24)}L${q(r - m * 1.15, 0.36)}`;
  }
  return `${d}Z`;
};
const G12 = gearPath(12, 8);
const G24 = gearPath(24, 8);
const gears: Scene = (p, o) => {
  const a = p * 720;
  return (
    <>
      <g transform={o.dist ? "translate(44 46) scale(0.78)" : ""}>
      <g transform={`translate(94 112) rotate(${a})`}>
        <path d={G12} fill={ACC} stroke="#7c2d12" />
        <circle r={9} fill="#0b0e14" />
        <circle cx={28} r={5} fill="#fff" />
      </g>
      <g transform={`translate(238 112) rotate(${-a / 2 + 7.5 + 180})`}>
        <path d={G24} fill={FDM} stroke="#4c1d95" />
        <circle r={11} fill="#0b0e14" />
        <circle cx={-70} r={6} fill="#fff" />
      </g>
      {o.dist && <Dim x1={94} y1={112} x2={238} y2={112} l="" k={seg(p, 0.3, 0.5)} c="#fff" />}
      </g>
      {o.dist ? (
        <Txt x={200} y={26} b s={17} k={seg(p, 0.35, 0.55)}>
          (12 + 24) × 2 ÷ 2 = 36 mm
        </Txt>
      ) : (
        <>
          <Txt x={352} y={38} s={13} c={MUT}>
            giri
          </Txt>
          <Txt x={378} y={66} b s={22} a="end" c={ACC}>
            {(p * 2).toFixed(1).replace(".", ",")}
          </Txt>
          <Txt x={378} y={196} b s={22} a="end" c={FDM}>
            {p.toFixed(1).replace(".", ",")}
          </Txt>
        </>
      )}
    </>
  );
};

const snake: Scene = (p) => {
  const n = 9;
  const amp = 0.62 * seg(p, 0.25, 0.6);
  let x = 48;
  let y = 112;
  const pts: [number, number, number][] = [];
  for (let i = 0; i < n; i++) {
    const a = amp * Math.sin(p * 13 - i * 0.9);
    pts.push([x, y, a]);
    x += 34 * Math.cos(a);
    y += 34 * Math.sin(a);
  }
  return (
    <>
      {pts.map(([q, r, a], i) => (
        <g key={i} transform={`translate(${q} ${r}) rotate(${(a * 180) / Math.PI})`}>
          <rect x={0} y={-16 + i * 0.9} width={30} height={32 - i * 1.8} rx={9} fill={i === 0 ? OK : hsl(150 - i * 3, 55, 46)} />
          <circle cx={33} r={8 - i * 0.3} fill={hsl(150, 50, 34)} opacity={i === n - 1 ? 0 : 1} />
          {i === 0 && (
            <>
              <circle cx={8} cy={-6} r={3} fill="#0b0e14" />
              <circle cx={8} cy={6} r={3} fill="#0b0e14" />
            </>
          )}
        </g>
      ))}
    </>
  );
};

const dice: Scene = (p) => {
  const k = seg(p, 0.05, 0.55);
  const pips: P2[] = [[-1, -1], [1, -1], [0, 0], [-1, 1], [1, 1]];
  const e = seg(p, 0.6, 0.8);
  return (
    <>
      <g transform={`translate(${mix(-40, 130, k)} ${120 - Math.abs(Math.sin(k * Math.PI * 2.5)) * 60 * (1 - k)}) rotate(${k * 720})`}>
        <rect x={-46} y={-46} width={92} height={92} rx={14} fill={FDM} />
        {pips.map(([x, y], i) => (
          <circle key={i} cx={x * 25} cy={y * 25} r={9} fill="#fff" />
        ))}
      </g>
      <g opacity={e} transform="translate(290 112)">
        <polygon points={str(range(6).map((i) => [70 * Math.sin((i * Math.PI) / 3), -70 * Math.cos((i * Math.PI) / 3)] as P2))} fill={ACC} />
        <polygon points="0,-40 36,24 -36,24" fill="#fb923c" stroke="#7c2d12" strokeWidth={2} />
        <path d="M0,-40V-70M36,24L61,35M-36,24L-61,35M0,-40L61,-35M0,-40L-61,-35M36,24L61,-35M-36,24L-61,-35M36,24L0,70M-36,24L0,70" stroke="#7c2d12" strokeWidth={2} />
        <text y={12} fontSize={26} fontWeight={800} textAnchor="middle" fill="#fff">
          20
        </text>
      </g>
      <Txt x={130} y={206} b k={e}>
        6 facce: 5 + 2 = 7
      </Txt>
      <Txt x={290} y={206} b k={e}>
        20 facce
      </Txt>
    </>
  );
};

const HILL = range(41).map((i) => {
  const u = i / 40;
  return 0.75 * Math.exp(-(((u - 0.42) / 0.11) ** 2)) + 0.5 * Math.exp(-(((u - 0.68) / 0.09) ** 2)) + 0.16 * Math.sin(u * 9) ** 2;
});
const terrain: Scene = (p) => {
  const ex = mix(1, 3, seg(p, 0.3, 0.8));
  return (
    <>
      {range(6).map((r) => {
        const pts: P2[] = HILL.map((h, i) => [60 + r * 8 + i * 6.4, 122 + r * 12 - h * 27 * ex * (1 - Math.abs(r - 2.5) * 0.17)]);
        return <polygon key={r} points={`${str(pts)} ${60 + r * 8 + 256},${200} ${60 + r * 8},${200}`} fill={hsl(140 - r * 4, 32, 24 + r * 5)} stroke={hsl(140, 40, 50)} strokeWidth={1.2} />;
      })}
      <Txt x={352} y={42} s={24} b c={ACC} a="end">
        {`×${ex.toFixed(0)}`}
      </Txt>
      <Txt x={48} y={40} a="start" c={MUT}>
        esagerazione
      </Txt>
    </>
  );
};

const city: Scene = (p, o) => {
  const B: [number, number, number][] = [
    [0, 0, 34], [1, 0, 54], [3, 0, 26], [0, 1, 22], [3, 1, 62], [4, 1, 30], [0, 3, 40], [1, 3, 24], [3, 3, 34], [4, 3, 50], [1, 4, 30], [4, 4, 20],
  ];
  const iso = (c: number, r: number, z = 0): P2 => [200 + (c - r) * 32, 62 + (c + r) * 15 - z];
  const road = lin(p, 0.05, 0.35);
  const water = seg(p, 0.3, 0.45);
  const quad = (a: P2, b: P2, c: P2, d: P2) => str([a, b, c, d]);
  return (
    <>
      <polygon points={quad(iso(-0.2, -0.2), iso(5.2, -0.2), iso(5.2, 5.2), iso(-0.2, 5.2))} fill={o.wood ? WOOD : "#3f4b3c"} stroke={LINE} />
      <polygon points={quad(iso(0, 4.0), iso(0.7, 4.0), iso(0.7, 5.2), iso(0, 5.2))} fill={BLUE} opacity={water} />
      <path d={`M${iso(2.4, -0.2)}L${[mix(iso(2.4, -0.2)[0], iso(2.4, 5.2)[0], road), mix(iso(2.4, -0.2)[1], iso(2.4, 5.2)[1], road)]}M${iso(-0.2, 2.4)}L${[mix(iso(-0.2, 2.4)[0], iso(5.2, 2.4)[0], road), mix(iso(-0.2, 2.4)[1], iso(5.2, 2.4)[1], road)]}`} stroke={o.wood ? "#2a1608" : "#e5e7eb"} strokeWidth={9} />
      {B.map(([c, r, h], i) => {
        const z = h * seg(p, 0.42 + i * 0.035, 0.58 + i * 0.035);
        if (z <= 0) return null;
        const q = 0.75;
        return (
          <g key={i} stroke="#0b0e14" strokeWidth={0.6}>
            <polygon points={quad(iso(c, r + q), iso(c + q, r + q), iso(c + q, r + q, z), iso(c, r + q, z))} fill="#b45309" />
            <polygon points={quad(iso(c + q, r), iso(c + q, r + q), iso(c + q, r + q, z), iso(c + q, r, z))} fill="#7c2d12" />
            <polygon points={quad(iso(c, r, z), iso(c + q, r, z), iso(c + q, r + q, z), iso(c, r + q, z))} fill={ACC} />
          </g>
        );
      })}
    </>
  );
};

// scelta della zona: il riquadro si sposta sull'isola e si allarga
const mapzone: Scene = (p) => {
  const go = seg(p, 0.1, 0.42);
  const grow = seg(p, 0.5, 0.78);
  const half = mix(34, 72, grow);
  const x = mix(84, 212, go) - half;
  const y = mix(70, 112, go) - half;
  const s = half * 2;
  const isle = "M150 92C158 62 196 50 226 58C262 66 280 92 270 122C262 152 226 172 196 164C166 158 142 126 150 92Z";
  return (
    <>
      <rect x={20} y={10} width={360} height={205} rx={8} fill="#24506e" />
      <path d={isle} fill="#6f8f52" stroke={LINE} />
      <path d="M178 118C192 88 222 82 246 100C240 128 206 146 178 118Z" fill="#8fa86c" />
      <path d="M158 104C186 124 228 138 268 116M206 58C202 92 212 128 200 164" stroke="#e5e7eb" strokeWidth={3} fill="none" />
      <path d={`M20 10H380V215H20ZM${x} ${y}V${y + s}H${x + s}V${y}Z`} fill="#0b0e14" fillRule="evenodd" opacity={0.55} />
      <rect x={x} y={y} width={s} height={s} fill="none" stroke={ACC} strokeWidth={3} />
      {[[x, y], [x + s, y], [x, y + s], [x + s, y + s]].map(([cx, cy], i) => (
        <circle key={i} cx={cx} cy={cy} r={6} fill={ACC} stroke="#fff" strokeWidth={2} />
      ))}
    </>
  );
};

const gridfin: Scene = (p) => {
  const it: [number, number, number, number, string][] = [
    [0, 0, 2, 1, ACC],
    [2, 0, 1, 2, BLUE],
    [0, 1, 1, 1, OK],
    [1, 1, 1, 1, "#facc15"],
    [3, 0, 2, 2, FDM],
  ];
  const S = 58;
  return (
    <>
      <rect x={48} y={40} width={S * 5 + 14} height={S * 2 + 14} rx={6} fill="#3b2f25" stroke={WOOD_D} strokeWidth={4} />
      {range(10).map((i) => (
        <rect key={i} x={57 + (i % 5) * S} y={49 + Math.floor(i / 5) * S} width={S - 4} height={S - 4} rx={8} fill="none" stroke={STEEL_D} strokeWidth={2} />
      ))}
      {it.map(([c, r, w, h, col], i) => {
        const k = seg(p, 0.1 + i * 0.14, 0.3 + i * 0.14);
        return (
          <g key={i} opacity={k} transform={`translate(${57 + c * S} ${49 + r * S - (1 - k) * 50})`}>
            <rect width={w * S - 4} height={h * S - 4} rx={8} fill={col} />
            <rect x={6} y={6} width={w * S - 16} height={h * S - 16} rx={5} fill="#0b0e14" opacity={0.45} />
          </g>
        );
      })}
      <Dim x1={55} y1={190} x2={55 + S} y2={190} l="42 mm" k={seg(p, 0.02, 0.15)} dy={20} />
    </>
  );
};

const ebox: Scene = (p) => {
  const b = seg(p, 0.15, 0.45);
  const l = seg(p, 0.55, 0.85);
  return (
    <>
      <path d="M70,190V110H82V178H318V110H330V190Z" fill={FDM} />
      <rect x={318} y={134} width={12} height={20} fill="#0b0e14" />
      {[104, 288].map((x) => (
        <rect key={x} x={x - 6} y={158} width={12} height={20} fill={FDM} />
      ))}
      <g transform={`translate(0 ${(1 - b) * -80})`} opacity={seg(p, 0.05, 0.15)}>
        <rect x={92} y={150} width={214} height={8} fill="#15803d" />
        <rect x={150} y={138} width={50} height={12} fill="#111827" stroke={STEEL_D} />
        <rect x={286} y={136} width={24} height={14} fill={STEEL} />
        <rect x={98} y={142} width={12} height={8} fill={STEEL} />
        <rect x={282} y={146} width={0} height={4} fill={STEEL} />
        <path d="M104,134V150M99,134h10" stroke={STEEL} strokeWidth={4} opacity={b} />
      </g>
      <g transform={`translate(0 ${(1 - l) * -60})`} opacity={seg(p, 0.45, 0.6)}>
        <rect x={66} y={98} width={268} height={12} rx={2} fill={ACC} />
      </g>
      <Arrow x1={384} y1={144} x2={338} y2={144} k={seg(p, 0.85, 0.97)} />
    </>
  );
};

const clock: Scene = (p, o) => {
  const a = p * 360;
  const cx = o.wrist ? 200 : 140;
  const e = seg(p, 0.1, 0.5);
  return (
    <>
      {o.wrist && <path d="M150,-10H250L240,36H160ZM160,190H240L250,235H150Z" fill="#5b3a21" stroke="#3b2413" />}
      <circle cx={cx} cy={112} r={90} fill={o.wrist ? STEEL : WOOD} stroke={o.wrist ? STEEL_D : WOOD_D} strokeWidth={3} />
      <circle cx={cx} cy={112} r={o.wrist ? 76 : 84} fill={o.wrist ? "#1e3a5f" : WOOD} />
      {o.wrist &&
        range(36).map((i) => {
          const q = (i * Math.PI) / 18;
          return <path key={i} d={`M${cx},112L${cx + 74 * e * Math.cos(q)},${112 + 74 * e * Math.sin(q)}`} stroke="#3b6ea5" strokeWidth={1.2} />;
        })}
      {range(12).map((i) => {
        const q = (i * Math.PI) / 6 - Math.PI / 2;
        return <path key={i} d={`M${cx + 60 * Math.cos(q)},${112 + 60 * Math.sin(q)}L${cx + 71 * Math.cos(q)},${112 + 71 * Math.sin(q)}`} stroke={o.wrist ? "#fff" : "#3b2413"} strokeWidth={i % 3 ? 3 : 7} opacity={i / 12 < e ? 1 : 0} />;
      })}
      {o.wrist && (
        <>
          <rect x={cx + 34} y={104} width={20} height={16} fill="#fff" />
          <text x={cx + 44} y={117} fontSize={13} fontWeight={700} textAnchor="middle" fill="#0b0e14">
            25
          </text>
        </>
      )}
      <g opacity={seg(p, 0.45, 0.6)}>
        <path d={`M${cx},112V72`} stroke={o.wrist ? "#fff" : "#3b2413"} strokeWidth={6} strokeLinecap="round" transform={`rotate(${300 + a / 12} ${cx} 112)`} />
        <path d={`M${cx},112V56`} stroke={o.wrist ? "#fff" : "#3b2413"} strokeWidth={4} strokeLinecap="round" transform={`rotate(${50 + a / 2} ${cx} 112)`} />
      </g>
      <circle cx={cx} cy={112} r={5} fill={ACC} />
      {!o.wrist && (
        <g transform={`translate(${mix(60, 0, seg(p, 0.15, 0.5))} 0)`}>
          <rect x={300} y={82} width={26} height={60} fill="#374151" stroke={STEEL_D} />
          <rect x={276} y={106} width={24} height={12} fill="#d6a545" />
          <rect x={282} y={52} width={10} height={120} fill={WOOD} stroke={WOOD_D} opacity={0.85} />
          <Txt x={304} y={196} b s={13}>
            perno 8 mm
          </Txt>
        </g>
      )}
    </>
  );
};

const lamp: Scene = (p) => {
  const on = seg(p, 0.55, 0.8);
  return (
    <>
      <rect width={400} height={225} fill="#fde68a" opacity={on * 0.08} />
      <path d="M200,0V44" stroke={STEEL_D} strokeWidth={3} />
      <circle cx={200} cy={104} r={26} fill={on > 0.1 ? "#fef3c7" : "#6b7280"} />
      <path d="M150,44H250L300,184H100Z" fill={hsl(38, 50, mix(40, 62, on))} fillOpacity={0.88} />
      {range(5).map((r) =>
        range(5 + r).map((c) => {
          const w = 100 + (r + 0.6) * 20;
          const k = lin(p, r * 0.08, r * 0.08 + 0.1);
          return <circle key={`${r}-${c}`} cx={200 - w / 2 + 14 + (c * (w - 28)) / (4 + r)} cy={64 + r * 26} r={6 * k} fill={on > 0.1 ? "#fffbeb" : "#111827"} />;
        }),
      )}
      {on > 0 && range(9).map((i) => <circle key={i} cx={40 + i * 40} cy={207 - rnd(i) * 10} r={8} fill="#fde68a" opacity={on * 0.45} />)}
      <Mark x={346} y={44} m="ok" k={seg(p, 0.8, 0.95)} />
      <Txt x={346} y={76} b>
        solo LED
      </Txt>
    </>
  );
};

// Descrivi → disegna: il testo diventa un pezzo quotato
const describe: Scene = (p) => {
  const w1 = "scatolina 60 × 40 × 25";
  const w2 = "con coperchio, per le viti";
  const k = lin(p, 0.02, 0.45);
  const d = seg(p, 0.55, 0.85);
  const show = (s: string, a: number, b: number) => (
    <tspan>
      {[...s].slice(0, Math.round(lin(k, a, b) * s.length)).join("")}
    </tspan>
  );
  return (
    <>
      <path d="M16,16H384V78H60L44,94V78H16Z" fill={PAN} stroke={ACC} strokeWidth={2} />
      <DescribeText w1={w1} w2={w2} show={show} />
      <g transform="translate(200 158)" fill="none" stroke={FDM} strokeWidth={3} strokeLinejoin="round" strokeDasharray={600} strokeDashoffset={600 * (1 - d)}>
        <path d="M-70,-6L0,-34L70,-6L0,22ZM-70,-6V24L0,54V22M70,-6V24L0,54" fill={d > 0.9 ? "rgba(167,139,250,.25)" : "none"} />
      </g>
      <Txt x={112} y={208} b s={15} c={INFO} k={seg(p, 0.85, 0.97)}>
        60
      </Txt>
      <Txt x={288} y={208} b s={15} c={INFO} k={seg(p, 0.85, 0.97)}>
        40
      </Txt>
      <Txt x={290} y={164} b s={15} c={INFO} k={seg(p, 0.85, 0.97)}>
        25
      </Txt>
    </>
  );
};
function DescribeText({ w1, w2, show }: { w1: string; w2: string; show: (s: string, a: number, b: number) => ReactNode }) {
  const { t } = useTranslation();
  return (
    <>
      <text x={32} y={42} fontSize={16} fill={TXT}>
        {show(t(w1), 0, 0.5)}
      </text>
      <text x={32} y={65} fontSize={16} fill={TXT}>
        {show(t(w2), 0.5, 1)}
      </text>
    </>
  );
}

const fabric: Scene = (p) => {
  const A = 22 * seg(p, 0.35, 0.7);
  const f = (x: number) => A * Math.sin(x / 36 + p * 7);
  return (
    <>
      {range(6).map((r) =>
        range(11).map((c) => {
          const x = 54 + c * 29;
          const y = 32 + r * 27 + f(x) * (0.35 + r * 0.13);
          const k = seg(p, (r + c) * 0.015, (r + c) * 0.015 + 0.1);
          return <rect key={`${r}-${c}`} x={x - 15} y={y - 14} width={34} height={31} rx={7} fill="none" stroke={(r + c) % 2 ? FDM : ACC} strokeWidth={5} opacity={k} />;
        }),
      )}
    </>
  );
};

const tulle: Scene = (p) => {
  const base = seg(p, 0.02, 0.22);
  const net = seg(p, 0.3, 0.52);
  const top = seg(p, 0.62, 0.88);
  const X = [70, 142, 214, 286];
  return (
    <>
      <rect x={40} y={176} width={320} height={12} rx={3} fill="#3a4250" />
      {X.map((x) => (
        <rect key={x} x={x} y={176 - 18 * base} width={46} height={18 * base} fill={FDM} />
      ))}
      <path d={`M${mix(420, 40, net)},155H${mix(780, 360, net)}`} stroke="#fff" strokeWidth={4} strokeDasharray="4 4" />
      {X.map((x) => (
        <rect key={x} x={x} y={153 - 30 * top} width={46} height={30 * top} rx={4} fill={ACC} />
      ))}
      {p < 0.26 && <Nozzle x={mix(70, 330, (p * 8) % 1)} y={158} />}
      {p >= 0.6 && p < 0.9 && <Nozzle x={mix(70, 330, (p * 8) % 1)} y={153 - 30 * top} />}
      <g opacity={p > 0.26 && p < 0.6 ? 1 : 0}>
        <circle cx={200} cy={60} r={28} fill={WARN} />
        <path d="M191,48V72M209,48V72" stroke="#0b0e14" strokeWidth={7} />
      </g>
      <Txt x={200} y={212} b>
        {p < 0.28 ? "2 strati" : p < 0.6 ? "pausa: stendi il tulle" : "il resto si salda attraverso"}
      </Txt>
    </>
  );
};

const pin: Scene = (p) => {
  const j = seg(p, 0.05, 0.3);
  const s = seg(p, 0.35, 0.6);
  const b = seg(p, 0.68, 0.95);
  return (
    <>
      <g transform={`translate(${(1 - j) * -24} 0)`}>
        <rect x={20} y={40} width={84} height={130} fill={FDM} />
        {[0, 2, 4].map((i) => (
          <rect key={i} x={98} y={42 + i * 26} width={28} height={24} rx={5} fill={FDM} stroke="#4c1d95" />
        ))}
      </g>
      <g transform={`translate(${(1 - j) * 24} 0)`}>
        <rect x={120} y={40} width={84} height={130} fill={ACC} />
        {[1, 3].map((i) => (
          <rect key={i} x={98} y={42 + i * 26} width={28} height={24} rx={5} fill={ACC} stroke="#7c2d12" />
        ))}
      </g>
      <path d={`M112,${mix(-140, 34, s)}V${mix(-4, 178, s)}`} stroke="#fff" strokeWidth={5} strokeLinecap="round" />
      <Txt x={112} y={206} s={13} b>
        filamento 1,75
      </Txt>
      <g transform="translate(300 150)">
        <rect x={-70} y={-7} width={64} height={14} rx={3} fill={FDM} />
        <g transform={`rotate(${-95 * b})`}>
          <rect x={6} y={-7} width={64} height={14} rx={3} fill={ACC} />
        </g>
        <circle r={12} fill={STEEL_D} />
        <circle r={4} fill="#fff" />
      </g>
      <Txt x={300} y={206} s={13} c={MUT}>
        di lato: si piega
      </Txt>
    </>
  );
};

const bag: Scene = (p) => {
  const k = seg(p, 0.35, 0.9);
  const h = (1 - k) * 62;
  // la croce si chiude: i lati salgono
  return (
    <>
      <g opacity={1 - seg(p, 0.75, 0.95)}>
        <rect x={150} y={82} width={100} height={60} fill="#7c5cd6" stroke="#0b0e14" />
        <polygon points={`150,82 250,82 ${250 - k * 6},${82 - h} ${150 + k * 6},${82 - h}`} fill={FDM} stroke="#0b0e14" />
        <polygon points={`150,142 250,142 ${250 - k * 6},${142 + h} ${150 + k * 6},${142 + h}`} fill={FDM} stroke="#0b0e14" />
        <polygon points={`150,82 150,142 ${150 - h},${142 - k * 4} ${150 - h},${82 + k * 4}`} fill={ACC} stroke="#0b0e14" />
        <polygon points={`250,82 250,142 ${250 + h},${142 - k * 4} ${250 + h},${82 + k * 4}`} fill={ACC} stroke="#0b0e14" />
      </g>
      <g opacity={seg(p, 0.75, 0.95)} transform="translate(0 10)">
        <path d="M150,84Q200,-14 250,84" fill="none" stroke="#4c1d95" strokeWidth={9} />
        <polygon points="120,84 240,84 240,184 120,184" fill={FDM} stroke="#0b0e14" />
        <polygon points="240,84 284,64 284,160 240,184" fill={ACC} stroke="#0b0e14" />
        <polygon points="120,84 164,64 284,64 240,84" fill="#2b2140" stroke="#0b0e14" />
      </g>
    </>
  );
};

const dress: Scene = (p) => {
  const k = lin(p, 0.05, 0.6) * 6;
  const e = seg(p, 0.65, 0.9);
  const P: [string, number, number][] = [
    ["M84,60L130,60V110H74Z", 1, -1],
    ["M134,60L180,60L190,110H134Z", 2, -1],
    ["M72,114H130V158H62Z", 3, 0],
    ["M134,114H191L202,158H134Z", 4, 0],
    ["M60,162H130V206H50Z", 5, 1],
    ["M134,162H203L214,206H134Z", 6, 1],
  ];
  return (
    <>
      <path d="M100,16H164L172,56H92Z" fill={ACC} opacity={0.9} />
      {P.map(([d, n], i) => {
        const a = Math.max(0, Math.min(1, k - i));
        const x = i % 2 ? 1 : -1;
        return (
          <g key={n} opacity={a} transform={`translate(${x * 7 * (1 - e)} ${((i >> 1) - 1) * 5 * (1 - e)})`}>
            <path d={d} fill={FDM} stroke={e > 0.9 ? FDM : "#0b0e14"} />
            <Txt x={i % 2 ? 160 : 104} y={[92, 142, 190][i >> 1]} b c="#fff" k={1 - e * 0.6}>
              {String(n)}
            </Txt>
          </g>
        );
      })}
      <g opacity={e} fill="none" stroke="#fde68a" strokeWidth={3}>
        {range(7).map((i) => (
          <circle key={i} cx={132} cy={68 + i * 21} r={6} />
        ))}
      </g>
      <rect x={250} y={50} width={120} height={100} rx={6} fill="#3a4250" stroke={LINE} />
      <rect x={268} y={64} width={84} height={72} fill={FDM} opacity={0.9} />
      <Txt x={302} y={174} b a="end">
        piatto
      </Txt>
      <Txt x={312} y={174} b a="start">
        {`${Math.min(6, Math.floor(k) + 1)}/6`}
      </Txt>
      <Txt x={310} y={196} s={13} c="#fde68a" k={e}>
        poi gli anellini
      </Txt>
    </>
  );
};

const belt: Scene = (p, o) => {
  if (o.spiral) {
    const n = 44;
    const k = lin(p, 0.02, 0.6) * n;
    const u = seg(p, 0.65, 0.95);
    return (
      <>
        {range(n).map((i) => {
          if (i > k) return null;
          const a = i * 0.42;
          const r = 88 - i * 1.6;
          const x = mix(200 + r * Math.cos(a), 24 + i * 8.2, u);
          const y = mix(112 + r * Math.sin(a), 120 + 10 * Math.sin(i / 4), u);
          return <rect key={i} x={-14} y={-6} width={mix(30, 8, u)} height={12} rx={4} fill={i % 2 ? FDM : ACC} transform={`translate(${x} ${y}) rotate(${mix(((a * 180) / Math.PI + 90) % 360, 0, u)})`} />;
        })}
      </>
    );
  }
  const k = seg(p, 0.1, 0.65);
  const n = 22;
  const e = seg(p, 0.7, 0.9);
  return (
    <>
      {range(n).map((i) => {
        const a = Math.PI * 0.62 + (i / n) * Math.PI * 1.88;
        const x = mix(22 + i * 16.5, 200 + 118 * Math.cos(a), k);
        const y = mix(112, 106 + 66 * Math.sin(a), k);
        const an = mix(0, ((Math.atan2(66 * Math.cos(a), -118 * Math.sin(a)) * 180) / Math.PI + 360) % 360, k);
        return (
          <g key={i} transform={`translate(${x} ${y}) rotate(${an})`}>
            <rect x={-12} y={-14} width={mix(15, 24, k)} height={28} rx={4} fill={FDM} stroke="#0b0e14" />
            <circle cx={mix(3, 12, k)} r={2.5} fill="#fff" />
          </g>
        );
      })}
      <g opacity={k} transform={`translate(${mix(395, 184, k)} ${mix(112, 173, k)})`}>
        <rect x={-26} y={-20} width={52} height={40} rx={6} fill={ACC} stroke="#7c2d12" strokeWidth={2} />
        <circle r={6 + 4 * Math.sin(e * Math.PI)} fill="#fff" />
      </g>
    </>
  );
};

const SOLE = "M20,60C10,20 50,0 96,6C140,12 170,24 214,16C256,8 284,30 280,60C276,92 236,100 200,90C160,80 130,94 90,100C44,106 28,92 20,60Z";
const shoe: Scene = (p) => {
  const g = lin(p, 0.05, 0.5);
  const s = seg(p, 0.55, 0.85);
  return (
    <g transform="translate(50 74)">
      <clipPath id="slp">
        <path d={SOLE} />
      </clipPath>
      <path d={SOLE} fill="#312a4d" stroke={FDM} strokeWidth={4} />
      <g clipPath="url(#slp)" stroke={FDM} fill="none" strokeWidth={3}>
        {range(12).map((i) => (i / 12 < g ? <path key={i} d={`M${i * 26},-4q14,14 0,28t0,28t0,28t0,28`} /> : null))}
      </g>
      <g opacity={s}>
        <path d={`M196,${mix(-60, 6, s)}Q176,${mix(-40, 50, s)} 196,${mix(-20, 98, s)}L232,${mix(-20, 100, s)}Q222,${mix(-40, 50, s)} 232,${mix(-60, 4, s)}Z`} fill={ACC} stroke="#7c2d12" strokeWidth={2} />
        <circle cx={212} cy={6} r={4} fill="#fff" opacity={seg(p, 0.85, 1)} />
        <circle cx={212} cy={96} r={4} fill="#fff" opacity={seg(p, 0.85, 1)} />
      </g>
    </g>
  );
};

// Piastrina della tenda: si piega, entra nella fessura, scende e gira
const Tile = ({ c }: { c: string }) => (
  <g>
    <path fillRule="evenodd" d="M-26,-40H26V40H-26ZM-3,-22H3V10A11,11 0 1 1 -3,10Z" fill={c} stroke="#0b0e14" />
  </g>
);
const curtain: Scene = (p) => {
  const k = seg(p, 0.15, 0.5);
  const d = seg(p, 0.5, 0.68);
  const r = seg(p, 0.72, 0.92);
  return (
    <>
      <g transform="translate(110 70) scale(1.25)">
        <Tile c={FDM} />
      </g>
      <g transform={`translate(${mix(40, 110, k)} ${mix(74, 96, d)}) scale(${mix(0.18, 1.25, r)} 1.25)`}>
        <path d="M-26,0H26V72H-26Z" fill={ACC} stroke="#0b0e14" />
        <rect x={-9} y={-5} width={18} height={10} rx={3} fill="#fde68a" />
      </g>
      {range(4).map((c) =>
        range(5).map((q) => {
          const a = seg(p, 0.3 + q * 0.1, 0.45 + q * 0.1);
          return <rect key={`${c}-${q}`} x={236 + c * 36 + Math.sin(p * 9 + q * 0.7) * q * 1.4} y={30 + q * 35} width={31} height={32} rx={3} fill={hsl(262 + ((c + q) % 3) * 40, 60, 62)} opacity={a} />;
        }),
      )}
      <rect x={228} y={18} width={154} height={8} rx={3} fill={WOOD} />
    </>
  );
};


export const THING_SCENES = { bricks, kitcard, lightArt, gears, snake, dice, terrain, city, mapzone, gridfin, ebox, clock, lamp, describe, fabric, tulle, pin, bag, dress, belt, shoe, curtain };
