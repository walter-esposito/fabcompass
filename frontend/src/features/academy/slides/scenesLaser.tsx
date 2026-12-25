import { ACC, Arrow, BLUE, Board, Cap, CUT, Dim, ERR, INFO, LINE, Laser, MUT, Mark, OK, PAN, Panel, RED, STEEL, STEEL_D, TXT, Txt, WARN, WOOD, WOOD_D, hsl, lin, mix, range, rectPts, rnd, seg, starPts, str, walk, type P2, type Scene } from "./kit";

// Scene del laser.

const spectrum: Scene = (p) => {
  const it: [string, string, string, string][] = [
    ["355", "UV", "#a855f7", "vetro"],
    ["450", "diodo", BLUE, "legno"],
    ["532", "verde", "#22c55e", "cristallo"],
    ["1064", "fibra", "#b91c1c", "metallo"],
    ["10600", "CO2", "#7f1d1d", "plexiglass"],
  ];
  return it.map(([nm, n, c, m], i) => {
    const k = seg(p, i * 0.16, i * 0.16 + 0.25);
    const x = 44 + i * 78;
    return (
      <g key={nm}>
        <rect x={x - 15} y={16} width={30} height={26} rx={4} fill="#566070" />
        <rect x={x - 3} y={42} width={6} height={88 * k} fill={c} />
        <rect x={x - 9} y={42} width={18} height={88 * k} fill={c} opacity={0.3} />
        <Txt x={x} y={154} b s={15} k={k}>
          {nm}
        </Txt>
        <Txt x={x} y={174} s={13} c={MUT} k={k}>
          {n}
        </Txt>
        <Txt x={x} y={200} s={13} b c={ACC} k={k}>
          {m}
        </Txt>
      </g>
    );
  });
};

// Cosa fa la luce sul materiale: [abs|pass|bounce, nome, colore materiale]
const beams: Scene = (p, o) => {
  const it: [string, string, string][] = o.items;
  const w = 390 / it.length;
  const c = o.c ?? BLUE;
  return it.map(([k, n, col], i) => {
    const x = 5 + i * w + w / 2;
    const a = seg(p, i * 0.2, i * 0.2 + 0.25);
    const b = seg(p, i * 0.2 + 0.25, i * 0.2 + 0.45);
    return (
      <g key={i}>
        <Panel x={x - w / 2 + 4} w={w - 8} />
        <rect x={x - w / 2 + 14} y={112} width={w - 28} height={34} fill={col} stroke={STEEL_D} opacity={k === "pass" ? 0.45 : 1} />
        <path d={`M${x - 24 * (k === "bounce" ? 1 : 0)},28L${mix(x - 24 * (k === "bounce" ? 1 : 0), x, a)},${mix(28, 112, a)}`} stroke={c} strokeWidth={5} />
        {k === "pass" && <path d={`M${x},112V${mix(112, 176, b)}`} stroke={c} strokeWidth={5} />}
        {k === "bounce" && <path d={`M${x},112L${mix(x, x + 26, b)},${mix(112, 40, b)}`} stroke={c} strokeWidth={5} opacity={b > 0 ? 1 : 0} />}
        {k === "abs" && b > 0 && (
          <>
            <path d={`M${x - 8 * b},112L${x},${112 + 24 * b}L${x + 8 * b},112Z`} fill="#160c05" />
            {range(3).map((j) => (
              <circle key={j} cx={x + Math.sin(p * 9 + j * 2) * 9 + 8} cy={104 - ((p * 90 + j * 24) % 62)} r={5} fill="#cbd5e1" opacity={0.3 * b} />
            ))}
          </>
        )}
        <Mark x={x + w / 2 - 22} y={34} m={k === "abs" ? "ok" : "no"} k={b} r={10} />
        <Txt x={x} y={198} b>
          {n}
        </Txt>
      </g>
    );
  });
};

const goggles: Scene = (p) => {
  const a = seg(p, 0.05, 0.35);
  const b = seg(p, 0.45, 0.9);
  return (
    <>
      <rect x={14} y={38} width={56} height={30} rx={4} fill="#566070" />
      <rect x={14} y={150} width={56} height={30} rx={4} fill="#566070" />
      <Txt x={42} y={86} s={13} b c={BLUE}>
        450 nm
      </Txt>
      <Txt x={42} y={198} s={13} b c={ERR}>
        1064 nm
      </Txt>
      <path d={`M70,53H${mix(70, 214, a)}`} stroke={BLUE} strokeWidth={5} />
      <path d={`M70,165H${mix(70, 318, b)}`} stroke={RED} strokeWidth={5} strokeDasharray="9 6" />
      <path d="M216,20q26,92 0,184h20q26,-92 0,-184Z" fill="#f97316" opacity={0.75} stroke="#fdba74" strokeWidth={2} />
      <Txt x={262} y={26} a="start" s={13}>
        190-540 nm OD6+
      </Txt>
      <g transform="translate(340 112)">
        <path d="M-34,0Q0,-34 34,0Q0,34 -34,0Z" fill="#e8ecf4" />
        <circle r={14} fill="#38bdf8" />
        <circle r={6} fill="#0b0e14" />
      </g>
      <Mark x={196} y={34} m="ok" k={seg(p, 0.35, 0.5)} />
      <Mark x={340} y={164} m="no" k={seg(p, 0.85, 1)} />
    </>
  );
};

const focus: Scene = (p, o) => {
  // prima troppo vicino, poi troppo lontano, infine a fuoco
  const y = p < 0.4 ? mix(116, 190, seg(p, 0.05, 0.4)) : mix(190, 152, seg(p, 0.45, 0.8));
  const F = 152;
  const half = (q: number) => 3 + (Math.abs(q - F) / 90) * 34;
  const w = half(y);
  const good = seg(p, 0.8, 0.95);
  const dots = !!o.dots;
  return (
    <>
      <rect x={112} y={10} width={96} height={34} rx={4} fill="#566070" />
      <ellipse cx={160} cy={56} rx={44} ry={10} fill="#93c5fd" opacity={0.7} stroke="#dbeafe" />
      {dots ? (
        <g stroke={RED} strokeWidth={2.5}>
          <path d={`M126,60L${160 - ((F - y) / 90) * 34},${y}`} />
          <path d={`M194,60L${160 + ((F - y) / 90) * 34},${y}`} />
        </g>
      ) : (
        <path d={y < F ? `M122,60H198L${160 + w},${y}H${160 - w}Z` : `M122,60H198L163,${F}L${160 + w},${y}H${160 - w}L157,${F}Z`} fill={BLUE} opacity={0.5} />
      )}
      <rect x={60} y={y} width={200} height={16} fill={WOOD} stroke={WOOD_D} />
      <path d={`M44,${F}H276`} stroke={INFO} strokeDasharray="5 4" />
      <rect x={286} y={52} width={100} height={100} rx={8} fill={WOOD} stroke={WOOD_D} />
      {dots ? (
        <g fill={RED}>
          <circle cx={336 - (w - 3) * 0.9} cy={102} r={6} />
          <circle cx={336 + (w - 3) * 0.9} cy={102} r={6} />
        </g>
      ) : (
        <circle cx={336} cy={102} r={w * 1.5 + 1} fill="#1c0f05" opacity={mix(1, 0.3, Math.min(1, w / 16))} />
      )}
      <Txt x={336} y={42} s={13} c={MUT}>
        il puntino
      </Txt>
      <Txt x={336} y={176} b c={good > 0.5 ? OK : WARN}>
        {good > 0.5 ? "a fuoco" : "sfocato"}
      </Txt>
      <Mark x={336} y={198} m="ok" k={good} r={10} />
    </>
  );
};

const engCut: Scene = (p) => {
  const e = 0.5 + 0.5 * Math.sin(p * 26 - Math.PI / 2);
  const c = seg(p, 0.05, 0.92);
  const done = Math.min(1, p * 8.3);
  return (
    <>
      <Panel x={8} w={188} />
      <Panel x={204} w={188} />
      <Board x={24} y={132} w={156} h={26} />
      <rect x={40} y={132} width={124 * (p > 0.12 ? 1 : done)} height={5} fill={CUT} />
      <Laser x={40 + 124 * e} y={96} y2={134} />
      <Board x={220} y={132} w={156} h={26} />
      <rect x={236} y={132} width={124 * c} height={27} fill="#0b0e14" />
      <Laser x={236 + 124 * c} y={96} y2={158} />
      <Txt x={102} y={182} b>
        incidere
      </Txt>
      <Txt x={102} y={201} s={13} c={MUT}>
        veloce, poca potenza
      </Txt>
      <Txt x={298} y={182} b>
        tagliare
      </Txt>
      <Txt x={298} y={201} s={13} c={MUT}>
        lento, tutta potenza
      </Txt>
    </>
  );
};

const kerf: Scene = (p) => {
  const k = seg(p, 0.05, 0.45);
  const s = seg(p, 0.5, 0.7);
  return (
    <>
      <Board x={50} y={92} w={300} h={70} />
      <rect x={193} y={92} width={14} height={70 * k} fill="#0b0e14" />
      <path d={`M192,92v${70 * k}M208,92v${70 * k}`} stroke="#2a1608" strokeWidth={4} />
      {k < 1 && <Laser x={200} y={58} y2={92 + 70 * k} />}
      <Dim x1={170} y1={78} x2={192} y2={78} l="" k={s} c={ACC} />
      <Dim x1={230} y1={78} x2={208} y2={78} l="" k={s} c={ACC} />
      <Txt x={200} y={52} s={22} b c={ACC} k={s}>
        kerf
      </Txt>
      <Txt x={200} y={192} k={seg(p, 0.7, 0.9)}>
        legno bruciato via: circa 0,1-0,3 mm
      </Txt>
    </>
  );
};

// Griglia di prova: scuro = potenza / velocità. mopa = quadretti colorati
const grid: Scene = (p, o) => {
  const n = 25;
  const done = lin(p, 0.02, 0.75) * n;
  const best = o.mopa ? 12 : 12;
  const e = seg(p, 0.8, 0.95);
  const xy = (i: number): P2 => [130 + (i % 5) * 36, 18 + Math.floor(i / 5) * 34];
  return (
    <>
      <rect x={116} y={8} width={200} height={184} rx={6} fill={o.mopa ? STEEL : WOOD} stroke={o.mopa ? STEEL_D : WOOD_D} />
      {range(n).map((i) => {
        const [x, y] = xy(i);
        const a = Math.max(0, Math.min(1, done - i));
        const pow = (Math.floor(i / 5) + 1) / 5;
        const sp = ((i % 5) + 1) / 5;
        const dark = Math.min(1, (pow / sp) * 0.62);
        const burnt = !o.mopa && pow / sp > 2.2;
        return (
          <g key={i} opacity={a}>
            {burnt && <rect x={x - 3} y={y - 3} width={32} height={32} rx={5} fill="#4a2a10" opacity={0.6} />}
            <rect x={x} y={y} width={26} height={26} rx={2} fill={o.mopa ? hsl(40 + i * 13 - (i % 5) * 4, 62, 50) : "#2a1608"} opacity={o.mopa ? 1 : Math.max(0.1, dark)} />
          </g>
        );
      })}
      <Arrow x1={104} y1={26} x2={104} y2={176} w={2} c={MUT} />
      <Txt x={56} y={106} s={13} c={MUT}>
        {o.mopa ? "durata" : "potenza"}
      </Txt>
      <Arrow x1={126} y1={204} x2={306} y2={204} w={2} c={MUT} />
      <Txt x={352} y={209} s={13} c={MUT}>
        {o.mopa ? "frequenza" : "velocità"}
      </Txt>
      {e > 0 && <rect x={xy(best)[0] - 5} y={xy(best)[1] - 5} width={36} height={36} rx={5} fill="none" stroke={OK} strokeWidth={4} opacity={e} />}
      <Mark x={352} y={100} m="ok" k={e} r={16} />
    </>
  );
};

// Prova del riquadro: il puntino gira, il materiale si sposta finché sta dentro
const frame: Scene = (p, o) => {
  const k = seg(p, 0.45, 0.7);
  const dx = mix(58, 0, k);
  const w = walk(rectPts(120, 58, 160, 104), (p * 3) % 1);
  return (
    <>
      <rect x={20} y={10} width={360} height={205} rx={8} fill="#1b2230" stroke={LINE} />
      <g transform={`translate(${dx} ${dx * 0.35}) rotate(${dx * 0.12} 200 110)`}>
        <rect x={98} y={38} width={204} height={144} fill={WOOD} stroke={WOOD_D} />
      </g>
      <rect x={120} y={58} width={160} height={104} fill="none" stroke={RED} strokeWidth={2} strokeDasharray="6 5" />
      {o.cross && (
        <g stroke={BLUE} strokeWidth={3} opacity={seg(p, 0.75, 0.95)}>
          <path d="M186,110H214M200,96V124M128,66h8M264,66h8M128,154h8M264,154h8" />
        </g>
      )}
      <circle cx={w.at[0]} cy={w.at[1]} r={6} fill="#fff" stroke={RED} strokeWidth={4} />
      <Mark x={350} y={38} m={k > 0.9 ? "ok" : "no"} k={k > 0.9 ? seg(p, 0.7, 0.85) : seg(p, 0.1, 0.25) * (1 - k)} r={15} />
    </>
  );
};

// un'immagine finta: una palla illuminata (0 nero, 1 bianco)
const shade = (u: number, v: number) => {
  const x = (u - 0.5) * 2.7;
  const y = (v - 0.5) * 2.2;
  const r = Math.hypot(x, y);
  if (r > 1) return 0.95;
  const z = Math.sqrt(1 - r * r);
  return Math.max(0.05, 0.12 + 0.88 * (z * 0.5 - x * 0.5 - y * 0.55));
};

const photo: Scene = (p, o) => {
  const rows = 34;
  const cols = 52;
  const k = lin(p, 0.02, 0.9) * rows;
  let d = "";
  for (let r = 0; r < Math.min(rows, Math.floor(k)); r++)
    for (let c = 0; c < cols; c++) {
      const g = shade(c / cols, r / rows);
      const on = o.neg ? g > 0.94 ? false : rnd(r * 97 + c) < g : rnd(r * 97 + c) > g;
      if (on) d += `M${90 + c * 4.3},${20 + r * 5.4}h3.4v4.2h-3.4z`;
    }
  const y = 20 + Math.min(rows, k) * 5.4;
  const x = 90 + (0.5 + 0.5 * Math.sin(p * 90)) * 220;
  return (
    <>
      <rect x={78} y={8} width={246} height={209} rx={4} fill={o.neg ? "#2b3038" : WOOD} stroke={o.neg ? "#4b5563" : WOOD_D} />
      <path d={d} fill={o.neg ? "#e5e7eb" : "#2a1608"} />
      {p < 0.92 && (
        <>
          <path d={`M84,${y}H318`} stroke={BLUE} opacity={0.5} />
          <circle cx={x} cy={y} r={5} fill="#fff" stroke={BLUE} strokeWidth={3} />
        </>
      )}
    </>
  );
};

const dither: Scene = (p) => {
  const names = ["Puntini", "Retino", "Sfumature"];
  return names.map((n, i) => {
    const x = 12 + i * 128;
    const k = lin(p, i * 0.25, i * 0.25 + 0.35);
    let d = "";
    if (i === 0) for (let r = 0; r < 34; r++) for (let c = 0; c < 26; c++) if (rnd(r * 31 + c + 5) > c / 26 && c / 26 < k) d += `M${x + 6 + c * 4.1},${22 + r * 4.4}h3v3h-3z`;
    return (
      <g key={n}>
        <rect x={x} y={14} width={120} height={166} rx={4} fill={WOOD} stroke={WOOD_D} />
        {i === 0 && <path d={d} fill="#2a1608" />}
        {i === 1 && range(80).map((j) => {
          const c = j % 8;
          return c / 8 < k ? <circle key={j} cx={x + 13 + c * 13.4} cy={26 + Math.floor(j / 8) * 15.6} r={7.6 * (1 - c / 8.4)} fill="#2a1608" /> : null;
        })}
        {i === 2 && range(26).map((c) => (c / 26 < k ? <rect key={c} x={x + 6 + c * 4.15} y={20} width={4.4} height={154} fill="#2a1608" opacity={1 - c / 26} /> : null))}
        <Txt x={x + 60} y={204} b>
          {n}
        </Txt>
      </g>
    );
  });
};

const nest: Scene = (p) => {
  const pc = "M0,0H56V20H20V52H0Z";
  const pos: [number, number, number][] = [
    [62, 34, 0],
    [146, 92, 180],
    [160, 34, 0],
    [244, 92, 180],
    [258, 34, 0],
    [342, 92, 180],
    [62, 118, 0],
    [146, 176, 180],
    [160, 118, 0],
    [244, 176, 180],
    [258, 118, 0],
    [342, 176, 180],
  ];
  return (
    <>
      <rect x={46} y={20} width={308} height={186} fill={WOOD} stroke={WOOD_D} />
      {pos.map(([x, y, r], i) => {
        const k = seg(p, i * 0.065, i * 0.065 + 0.18);
        return (
          <path key={i} d={pc} transform={`translate(${x} ${mix(-70, y, k)}) rotate(${r * k})`} fill={i % 2 ? "#f0d9b0" : "#e6c791"} stroke={RED} strokeWidth={2.5} opacity={k} />
        );
      })}
      <Mark x={378} y={40} m="ok" k={seg(p, 0.9, 1)} />
    </>
  );
};

const finger: Scene = (p) => {
  const k = seg(p, 0.1, 0.65);
  const e = seg(p, 0.7, 0.9);
  const one = (cx: number, g: number) => {
    const wob = g > 4 && k >= 1 ? 4 * Math.sin(p * 60) * (1 - e) : 0;
    const d = range(3).map((i) => `V${46 + i * 40 + g / 2}H${cx - 14 + 28}V${46 + i * 40 + 20 - g / 2}H${cx - 14}`).join("");
    return (
      <g>
        <path d={`M${cx - 78},26H${cx + 14}V46H${cx - 14}V66H${cx + 14}V86H${cx - 14}V106H${cx + 14}V126H${cx - 14}V146H${cx + 14}V166H${cx - 78}Z`} fill={WOOD} stroke={WOOD_D} />
        <path d={`M${cx + 78},30H${cx + 14}${d}V${166}H${cx + 78}Z`} transform={`translate(${(1 - k) * 34 + wob} ${wob / 2})`} fill="#b98d55" stroke="#6d4a22" />
      </g>
    );
  };
  return (
    <>
      <Panel x={8} w={188} />
      <Panel x={204} w={188} />
      {one(102, 9)}
      {one(298, 1)}
      <Cap x={8} m="no" k={e}>
        kerf sbagliato: balla
      </Cap>
      <Cap x={204} m="ok" k={e}>
        kerf giusto: tiene
      </Cap>
    </>
  );
};

const galvo: Scene = (p) => {
  const w = walk(starPts(230, 184, 26).map(([x, y]) => [x, 184 + (y - 184) * 0.55] as P2), (p * 2.5) % 1);
  const all = p > 0.4;
  const dx = (w.at[0] - 230) / 26;
  return (
    <>
      <rect x={14} y={36} width={74} height={34} rx={4} fill="#566070" />
      <Txt x={51} y={92} s={13} c={MUT}>
        laser
      </Txt>
      <path d={`M88,53H150L230,53L${230 + dx * 12},104L${w.at[0]},${w.at[1]}`} stroke={RED} strokeWidth={3} fill="none" strokeLinejoin="round" />
      <g transform={`translate(150 53) rotate(${45 + dx * 10})`}>
        <rect x={-22} y={-4} width={44} height={8} rx={2} fill="#dbeafe" stroke={BLUE} />
      </g>
      <g transform={`translate(230 53) rotate(${45 - dx * 12})`}>
        <rect x={-22} y={-4} width={44} height={8} rx={2} fill="#dbeafe" stroke={BLUE} />
      </g>
      <Txt x={190} y={22} s={13} b>
        due specchietti
      </Txt>
      <ellipse cx={230} cy={106} rx={46} ry={9} fill="#93c5fd" opacity={0.7} stroke="#dbeafe" />
      <Txt x={284} y={111} a="start" s={13} c={MUT}>
        lente
      </Txt>
      <path d="M150,206L180,160H280L310,206Z" fill={STEEL} stroke={STEEL_D} />
      <polyline points={all ? str([...starPts(230, 184, 26), starPts(230, 184, 26)[0]].map(([x, y]) => [x, 184 + (y - 184) * 0.55] as P2)) : w.done} fill="none" stroke="#1f2937" strokeWidth={3} />
      <circle cx={w.at[0]} cy={w.at[1]} r={4} fill="#fff" stroke={RED} strokeWidth={2} />
      <Txt x={350} y={190} b c={ACC} k={seg(p, 0.5, 0.7)}>
        velocissimo
      </Txt>
    </>
  );
};

const pulse: Scene = (p) => {
  const row = (y: number, n: number, w: number, deep: number, name: string, sub: string, k: number) => (
    <g opacity={k}>
      <path d={`M20,${y}H230`} stroke={LINE} strokeWidth={2} />
      {range(n).map((i) => ((i + 0.5) / n < lin(p, 0, 0.8) ? <rect key={i} x={24 + (i * 204) / n} y={y - 38} width={w} height={38} fill={ACC} /> : null))}
      <rect x={252} y={y - 30} width={130} height={36} fill={STEEL} stroke={STEEL_D} />
      <path d={`M280,${y - 30}Q317,${y - 30 + deep * 2 * lin(p, 0.1, 0.8)} 354,${y - 30}Z`} fill="#1f2937" />
      <Txt x={24} y={y + 20} a="start" b>
        {name}
      </Txt>
      <Txt x={317} y={y + 24} s={13} c={MUT}>
        {sub}
      </Txt>
    </g>
  );
  return (
    <>
      {row(66, 20, 4, 5, "impulsi corti", "segno fine e chiaro", 1)}
      {row(166, 5, 24, 28, "impulsi lunghi", "incisione profonda", 1)}
    </>
  );
};

const oxide: Scene = (p) => {
  const cs = ["#d4a62a", "#b0413e", "#7e3ea8", "#2f6fd6", "#2fa36b"];
  return (
    <>
      <rect x={30} y={150} width={340} height={44} fill={STEEL} stroke={STEEL_D} />
      <Txt x={200} y={178} c="#1f2937" b>
        acciaio inox
      </Txt>
      {cs.map((c, i) => {
        const k = seg(p, i * 0.15, i * 0.15 + 0.3);
        const h = (8 + i * 9) * k;
        const x = 42 + i * 64;
        return (
          <g key={c}>
            <rect x={x} y={150 - h} width={60} height={h} fill={c} />
            <path d={`M${x + 8},${40}L${x + 28},${150 - h}L${x + 48},${40}`} stroke={c} strokeWidth={3} fill="none" opacity={k} />
          </g>
        );
      })}
      <Arrow x1={60} y1={24} x2={340} y2={24} c={MUT} w={2} k={seg(p, 0.1, 0.9)} />
      <Txt x={200} y={16} s={13} c={MUT}>
        ossido sempre più spesso
      </Txt>
    </>
  );
};

const hinge: Scene = (p) => {
  const cut = lin(p, 0.02, 0.5);
  const b = seg(p, 0.55, 0.95) * 1.5;
  const n = 12;
  let x = 236;
  let y = 176;
  let a = 0;
  const pts: P2[] = [[x, y]];
  const go = (d: number) => {
    x += d * Math.cos(a);
    y -= d * Math.sin(a);
    pts.push([x, y]);
  };
  go(44);
  for (let i = 0; i < n; i++) {
    a += b / n;
    go(5);
  }
  go(44);
  return (
    <>
      <rect x={16} y={24} width={186} height={176} fill={WOOD} stroke={WOOD_D} />
      <g stroke="#120a04" strokeWidth={3}>
        {range(11).map((i) =>
          i / 11 < cut ? (
            <path key={i} d={i % 2 ? `M${66 + i * 8.6},24v34M${66 + i * 8.6},76v72M${66 + i * 8.6},166v34` : `M${66 + i * 8.6},34v72M${66 + i * 8.6},118v72`} />
          ) : null,
        )}
      </g>
      <polyline points={str(pts)} fill="none" stroke={WOOD_D} strokeWidth={14} strokeLinejoin="round" />
      <polyline points={str(pts)} fill="none" stroke={WOOD} strokeWidth={10} strokeLinejoin="round" />
      {pts.slice(1, -1).map(([q, r], i) => (
        <circle key={i} cx={q} cy={r} r={1.8} fill="#120a04" />
      ))}
      <Txt x={300} y={208} b k={seg(p, 0.85, 1)}>
        si piega
      </Txt>
    </>
  );
};

const ramp: Scene = (p) => {
  const k = lin(p, 0.05, 0.7);
  const e = seg(p, 0.75, 0.95);
  return (
    <>
      <path d="M40,130H360V72Z" fill={WOOD} stroke={WOOD_D} />
      {k < 1 && <Laser x={mix(60, 340, k)} y={48} y2={mix(126, 76, k)} />}
      <rect x={40} y={150} width={320} height={52} fill={WOOD} stroke={WOOD_D} />
      {range(56).map((i) => {
        const u = i / 56;
        const w = 1.5 + Math.abs(u - 0.6) * 26;
        return u < k ? <rect key={i} x={60 + u * 280} y={170 - w / 2} width={5.2} height={w} fill="#2a1608" opacity={mix(1, 0.45, Math.abs(u - 0.6) * 1.6)} /> : null;
      })}
      {range(11).map((i) => (
        <path key={i} d={`M${60 + i * 28},190v${i % 5 ? 5 : 9}`} stroke="#2a1608" strokeWidth={1.5} />
      ))}
      <circle cx={228} cy={170} r={15} fill="none" stroke={OK} strokeWidth={3} opacity={e} />
      <Txt x={228} y={144} b c={OK} k={e}>
        qui è a fuoco
      </Txt>
    </>
  );
};

const corner: Scene = (p) => {
  const pts: P2[] = [
    [0, 100],
    [0, 0],
    [100, 0],
  ];
  const k = seg(p, 0.05, 0.75);
  const w = walk(pts, k, false);
  const one = (x: number, ok: boolean) => (
    <g>
      <rect x={x} y={14} width={176} height={150} fill={WOOD} stroke={WOOD_D} />
      <g transform={`translate(${x + 40} 38)`}>
        <polyline points={w.done} fill="none" stroke="#2a1608" strokeWidth={5} strokeLinejoin="round" />
        {!ok && k > 0.45 && <circle r={mix(3, 15, seg(p, 0.35, 0.6))} fill="#120a04" />}
        {k < 1 && <circle cx={w.at[0]} cy={w.at[1]} r={ok ? 5 : 7} fill="#fff" stroke={BLUE} strokeWidth={3} />}
      </g>
      <Mark x={x + 24} y={194} m={ok ? "ok" : "no"} />
      <Txt x={x + 44} y={199} a="start" b s={15}>
        {ok ? "$32=1: pulito" : "$32=0: brucia"}
      </Txt>
    </g>
  );
  return (
    <>
      {one(14, false)}
      {one(210, true)}
    </>
  );
};

const puzzle: Scene = (p) => (
  <>
    <rect x={40} y={52} width={320} height={120} rx={10} fill={WOOD} stroke={WOOD_D} />
    {["L", "U", "C", "A"].map((c, i) => {
      const k = seg(p, 0.1 + i * 0.14, 0.32 + i * 0.14);
      const back = seg(p, 0.78, 0.98);
      const y = -34 * k * (1 - back);
      return (
        <g key={c} fontSize={84} fontWeight={900} textAnchor="middle" fontFamily="Arial, sans-serif">
          <text x={92 + i * 72} y={142} fill="#6d4a22">
            {c}
          </text>
          <text x={92 + i * 72} y={142 + y} fill={[RED, "#facc15", "#22c55e", BLUE][i]} stroke="#0b0e14" strokeWidth={1} opacity={k > 0 ? 1 : 0}>
            {c}
          </text>
        </g>
      );
    })}
  </>
);

// Collegamenti: nodi con i pacchetti che viaggiano. [icona, nome]
const ICON: Record<string, string> = {
  pc: "M-24,-18H24V12H-24ZM-10,20H10M0,12V20",
  laser: "M-24,20V-14H24V20M-8,-14V-2H8V-14M0,-2V18",
  printer: "M-22,20V-20H22V20ZM-22,12H22M-6,-20V-8L0,-1L6,-8V-20",
  cloud: "M-16,12A11,11 0 0 1 -14,-8A15,15 0 0 1 14,-10A11,11 0 0 1 18,12Z",
  spool: "M0,-20A20,20 0 1 0 0.1,-20ZM0,-6A6,6 0 1 0 0.1,-6Z",
  ai: "M0,-22L6,-6L22,0L6,6L0,22L-6,6L-22,0L-6,-6Z",
  part: "M0,-22L20,-11V11L0,22L-20,11V-11ZM-20,-11L0,0L20,-11M0,0V22",
  map: "M-22,-14L-8,-20L8,-14L22,-20V14L8,20L-8,14L-22,20ZM-8,-20V14M8,-14V20",
  chat: "M-22,-16H22V10H-4L-14,20V10H-22Z",
  list: "M-16,-20H16V20H-16ZM-8,-10H8M-8,0H8M-8,10H4",
};
const flow: Scene = (p, o) => {
  const it: [string, string][] = o.nodes;
  const w = 400 / it.length;
  return (
    <>
      {it.slice(1).map((_, i) => {
        const x1 = w * (i + 0.5) + 40;
        const x2 = w * (i + 1.5) - 40;
        const k = seg(p, 0.12 + i * 0.25, 0.3 + i * 0.25);
        return (
          <g key={i}>
            <path d={`M${x1},100H${mix(x1, x2, k)}`} stroke={LINE} strokeWidth={4} strokeLinecap="round" />
            {k >= 1 &&
              range(3).map((j) => {
                const u = (p * 2.4 + j / 3) % 1;
                return <circle key={j} cx={mix(x1, x2, u)} cy={100} r={5} fill={ACC} opacity={Math.sin(u * Math.PI)} />;
              })}
          </g>
        );
      })}
      {it.map(([ic, n], i) => {
        const k = seg(p, i * 0.25, i * 0.25 + 0.2);
        return (
          <g key={i} opacity={k}>
            <circle cx={w * (i + 0.5)} cy={100} r={38} fill={PAN} stroke={ACC} strokeWidth={2} />
            <path d={ICON[ic]} transform={`translate(${w * (i + 0.5)} 100)`} fill="none" stroke={TXT} strokeWidth={3} strokeLinejoin="round" strokeLinecap="round" />
            <Txt x={w * (i + 0.5)} y={164} b>
              {n}
            </Txt>
          </g>
        );
      })}
    </>
  );
};

// Poca potenza, giusta, troppa
const power3: Scene = (p) => {
  const T: [string, string, number, number][] = [
    ["no", "poca", 26, 3],
    ["ok", "giusta", 52, 4],
    ["no", "troppa", 52, 13],
  ];
  return T.map(([m, n, d, w], i) => {
    const x = 71 + i * 129;
    const k = seg(p, 0.05 + i * 0.12, 0.6 + i * 0.12);
    return (
      <g key={n}>
        <Panel x={x - 61} w={122} />
        <rect x={x - 48} y={102} width={96} height={50} fill={WOOD} stroke={WOOD_D} />
        {i === 2 && <path d={`M${x - 26 * k},102H${x + 26 * k}L${x + 18 * k},${102 + 50 * k}H${x - 18 * k}Z`} fill="#4a2a10" opacity={0.75} />}
        <rect x={x - w} y={102} width={w * 2} height={d * k} fill="#0b0e14" />
        <Laser x={x} y={76} y2={102 + d * k} on={k < 1} />
        <Mark x={x + 40} y={36} m={m} k={seg(p, 0.75, 0.92)} r={11} />
        <Txt x={x} y={182} b>
          {n}
        </Txt>
      </g>
    );
  });
};

export const LASER_SCENES = { power3, spectrum, beams, goggles, focus, engCut, kerf, grid, frame, photo, dither, nest, finger, galvo, pulse, oxide, hinge, ramp, corner, puzzle, flow };
