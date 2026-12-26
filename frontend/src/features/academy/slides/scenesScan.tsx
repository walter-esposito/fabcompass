import { ACC, Dim, FDM, INFO, LINE, MUT, Mark, Txt, lin, mix, range, rnd, seg, type Scene } from "./kit";

// Scene di «Copia un oggetto»: foglio, giri con il telefono, fotogrammi, forma.

const BODY = "M-24,0V-40Q-24,-54 -13,-58V-78Q-13,-92 0,-92T13,-78V-58Q24,-54 24,-40V0Z";
const Thing = ({ x, y, s = 1, c = FDM, o = 1 }: { x: number; y: number; s?: number; c?: string; o?: number }) => (
  <g transform={`translate(${x} ${y}) scale(${s})`} opacity={o}>
    <path d={BODY} fill={c} />
    <path d="M-24,-22H24M-13,-58H13" stroke="#000" strokeOpacity={0.25} strokeWidth={3} />
  </g>
);

// macchie del foglio, già in prospettiva (y 0 = lontano, 1 = vicino)
const Spots = ({ n = 46, k = 1 }: { n?: number; k?: number }) => (
  <>
    {range(n).map((i) => {
      const v = rnd(i * 3 + 1);
      const half = mix(104, 146, v);
      const x = 200 + (rnd(i * 7 + 2) * 2 - 1) * (half - 12);
      const y = mix(140, 196, v);
      const r = (2.5 + rnd(i * 5) * 5) * k;
      return <path key={i} d={`M${x - r},${y}l${r},${-r * 0.5}l${r * 1.2},${r * 0.3}l${-r * 0.8},${r * 0.5}z`} fill={i % 3 ? "#1d1d1d" : "#8a8a8a"} />;
    })}
  </>
);
const SheetTop = "M100,136H300L350,206H50Z";

const Phone = ({ x, y, r = 0, s = 1, c = ACC }: { x: number; y: number; r?: number; s?: number; c?: string }) => (
  <g transform={`translate(${x} ${y}) rotate(${r}) scale(${s})`}>
    <rect x={-13} y={-23} width={26} height={46} rx={5} fill="#11151d" stroke={c} strokeWidth={3} />
    <circle cy={-14} r={3.5} fill={c} />
  </g>
);

const scanSheet: Scene = (p) => {
  const drop = seg(p, 0.35, 0.6);
  return (
    <>
      <path d={SheetTop} fill="#f1f2f4" opacity={seg(p, 0, 0.15)} />
      <g opacity={seg(p, 0.08, 0.3)}>
        <Spots k={seg(p, 0.08, 0.3)} />
      </g>
      <Thing x={200} y={mix(60, 180, drop)} o={seg(p, 0.3, 0.4)} />
      <Dim x1={66} y1={218} x2={186} y2={218} l="100 mm" k={seg(p, 0.65, 0.8)} dx={92} dy={5} />
      <Dim x1={244} y1={180} x2={244} y2={88} l="84,5 mm" c={ACC} k={seg(p, 0.8, 0.95)} dx={10} dy={-20} a="start" />
      <Mark x={352} y={60} m="ok" k={seg(p, 0.88, 1)} r={15} />
    </>
  );
};

const scanWalk: Scene = (p) => {
  const turn = lin(p, 0.04, 0.94) * 2;
  const high = turn >= 1 ? 1 : 0;
  const a = Math.PI / 2 + turn * 2 * Math.PI;
  const E = [
    { cx: 200, cy: 142, rx: 158, ry: 44, c: ACC },
    { cx: 200, cy: 50, rx: 96, ry: 24, c: INFO },
  ];
  const e = E[high];
  const x = e.cx + e.rx * Math.cos(a);
  const y = e.cy + e.ry * Math.sin(a);
  const behind = Math.sin(a) < 0;
  const phone = <Phone x={x} y={y} r={Math.cos(a) * (high ? 34 : 10)} s={0.8 + 0.25 * Math.sin(a)} c={e.c} />;
  const trail = (i: number) => {
    const k = i === 0 ? Math.min(1, turn) : Math.max(0, turn - 1);
    if (k <= 0) return null;
    const q = E[i];
    const pts = range(49)
      .filter((j) => j / 48 <= k)
      .map((j) => {
        const b = Math.PI / 2 + (j / 48) * 2 * Math.PI;
        return `${(q.cx + q.rx * Math.cos(b)).toFixed(1)},${(q.cy + q.ry * Math.sin(b)).toFixed(1)}`;
      });
    return <polyline key={i} points={pts.join(" ")} fill="none" stroke={q.c} strokeWidth={3} strokeDasharray="8 6" />;
  };
  return (
    <>
      <path d="M120,130H280L304,170H96Z" fill="#f1f2f4" />
      <g transform="translate(76 71) scale(0.62 0.48)">
        <Spots n={34} />
      </g>
      {behind && phone}
      {p < 0.96 && <path d={`M${x},${y}L186,104V156H214V104Z`} fill={e.c} opacity={0.13} />}
      <Thing x={200} y={156} s={0.8} />
      {[0, 1].map(trail)}
      {!behind && phone}
      <Mark x={24} y={202} m="1" k={seg(p, 0.02, 0.1)} />
      <Txt x={42} y={207} a="start" b k={seg(p, 0.02, 0.1)}>
        basso
      </Txt>
      <Mark x={24} y={24} m="2" k={seg(p, 0.48, 0.56)} />
      <Txt x={42} y={29} a="start" b k={seg(p, 0.48, 0.56)}>
        dall'alto
      </Txt>
    </>
  );
};

const scanFrames: Scene = (p) => {
  const bad = [2, 5];
  return range(8).map((i) => {
    const x = 14 + (i % 4) * 95;
    const y = 16 + Math.floor(i / 4) * 102;
    const k = seg(p, i * 0.06, i * 0.06 + 0.12);
    const no = bad.includes(i);
    const e = seg(p, 0.6 + i * 0.03, 0.72 + i * 0.03);
    const s = Math.sin((i / 8) * 2 * Math.PI);
    return (
      <g key={i} opacity={k * (no ? mix(1, 0.4, e) : 1)}>
        <rect x={x} y={y} width={87} height={92} rx={6} fill="#20262f" stroke={no ? LINE : ACC} strokeWidth={2} strokeOpacity={mix(0.3, 1, e)} />
        <ellipse cx={x + 43} cy={y + 72} rx={34} ry={9} fill="#f1f2f4" />
        {no ? (
          range(5).map((j) => <Thing key={j} x={x + 31 + j * 6} y={y + 74} s={0.62} o={0.28} />)
        ) : (
          <>
            <Thing x={x + 43} y={y + 74} s={0.62} />
            <path d={`M${x + 43 + s * 9},${y + 30}v14`} stroke="#000" strokeOpacity={0.35} strokeWidth={4} />
          </>
        )}
        <Mark x={x + 74} y={y + 14} m={no ? "no" : "ok"} k={e} r={9} />
      </g>
    );
  });
};

const scanSolid: Scene = (p) => {
  const w = (v: number) => (v < 0.62 ? 24 : 13 * Math.sqrt(Math.max(0, 1 - Math.max(0, (v - 0.86) / 0.14) ** 2)));
  const dots = seg(p, 0.02, 0.4);
  const mesh = seg(p, 0.42, 0.62);
  const full = seg(p, 0.7, 0.88);
  const S = 1.75;
  return (
    <>
      <path d="M90,196H310" stroke={LINE} strokeWidth={3} />
      {range(150).map((i) => {
        if (i / 150 > dots) return null;
        const v = rnd(i * 2 + 5);
        const x = 200 + (rnd(i * 3 + 9) * 2 - 1) * w(v) * S;
        const far = (1 - Math.min(1, dots * 1.5 - i / 150)) * 26;
        return <circle key={i} cx={x + far * (rnd(i) - 0.5)} cy={194 - v * 92 * S + far * (rnd(i + 40) - 0.5)} r={2} fill={INFO} opacity={1 - full} />;
      })}
      <g opacity={mesh * (1 - full * 0.75)} stroke={INFO} strokeWidth={1.2} fill="none">
        {range(12).map((j) => {
          const a = j / 12;
          const b = (j + 1) / 12;
          const [x1, x2] = [w(a) * S, w(b) * S];
          const [y1, y2] = [195 - a * 92 * S, 195 - b * 92 * S];
          return <path key={j} d={`M${200 - x1},${y1}H${200 + x1}L${200 + x2},${y2}M${200 - x1},${y1}L${200 - x2},${y2}L${200},${y1}L${200 + x2},${y2}`} />;
        })}
      </g>
      <Thing x={200} y={195} s={S} o={full} />
      <path d="M158,196H242" stroke={ACC} strokeWidth={6} opacity={seg(p, 0.88, 0.96)} />
      {(
        [
          ["particolari", 0.05, 0.4],
          ["superficie", 0.42, 0.68],
          ["pezzo pieno", 0.7, 1.1],
        ] as const
      ).map(([l, a, b], i) => (
        <g key={l}>
          <Mark x={24} y={50 + i * 34} m={p >= b - 0.02 || p >= 0.99 ? "ok" : String(i + 1)} k={seg(p, a, a + 0.08)} r={10} />
          <Txt x={42} y={55 + i * 34} a="start" b k={seg(p, a, a + 0.08)}>
            {l}
          </Txt>
        </g>
      ))}
      <Txt x={262} y={214} a="start" s={13} c={MUT} k={seg(p, 0.9, 1)}>
        base piatta
      </Txt>
    </>
  );
};

const scanHelp: Scene = (p) => {
  const fix = seg(p, 0.45, 0.72);
  const glint = Math.sin(p * 9) * 9;
  return (
    <>
      <path d="M200,20V206" stroke={LINE} strokeWidth={2} />
      {/* lucido: i riflessi si spostano, poi il talco li spegne */}
      <g transform="translate(100 172) scale(1.35)">
        <path d={BODY} fill={FDM} />
        <g opacity={1 - fix} stroke="#fff" strokeLinecap="round" strokeWidth={4}>
          <path d={`M${glint},-34V-10`} />
          <path d={`M${glint * 0.5},-74V-62`} />
        </g>
        <path d={BODY} fill="#f3efe8" opacity={fix * 0.8} />
        {range(26).map((i) => {
          const f = seg(p, 0.4 + rnd(i) * 0.1, 0.6 + rnd(i) * 0.15);
          return f > 0 && f < 1 ? <circle key={i} cx={(rnd(i * 3) - 0.5) * 50} cy={mix(-112, -80 + rnd(i * 5) * 74, f)} r={1.8} fill="#fff" /> : null;
        })}
      </g>
      {/* tutto uguale: con i puntini c'è qualcosa da seguire */}
      <g transform="translate(300 172) scale(1.35)">
        <path d={BODY} fill="#e9e9ec" />
        {([[-15, -30], [4, -33], [17, -20], [-8, -14], [8, -7], [-6, -68], [6, -78], [4, -52]] as const).map(([x, y], i) => (
          <circle key={i} cx={x} cy={y} r={3 * seg(p, 0.45 + i * 0.03, 0.52 + i * 0.03)} fill={i % 2 ? INFO : ACC} />
        ))}
      </g>
      <Mark x={160} y={60} m={fix < 1 ? "no" : "ok"} k={seg(p, 0.12, 0.25)} r={14} />
      <Mark x={360} y={60} m={fix < 1 ? "no" : "ok"} k={seg(p, 0.12, 0.25)} r={14} />
      <Txt x={100} y={203} b k={seg(p, 0.02, 0.12)}>
        {fix < 0.5 ? "lucido" : "talco o spray"}
      </Txt>
      <Txt x={300} y={203} b k={seg(p, 0.02, 0.12)}>
        {fix < 0.5 ? "tutto uguale" : "puntini o nastro"}
      </Txt>
    </>
  );
};

const scanShadow: Scene = (p) => {
  // un blocco pieno: ogni ripresa toglie quello che sta fuori dal contorno
  const cut = [seg(p, 0.2, 0.4), seg(p, 0.45, 0.65)];
  const done = seg(p, 0.78, 0.9);
  return (
    <>
      <path d="M90,196H310" stroke={LINE} strokeWidth={3} />
      <path d={`M150,196V${mix(28, 34, cut[1])}H250V196Z`} fill={INFO} opacity={0.35 * (1 - cut[1])} />
      <g opacity={cut[1] * 0.35 * (1 - done)}>
        <path transform="translate(200 196) scale(1.8)" d={BODY} fill={INFO} />
      </g>
      <Thing x={200} y={196} s={1.7} c="#e9e9ec" o={mix(0.55, 1, done)} />
      {[0, 1].map((i) => {
        const x = i ? 366 : 34;
        const k = cut[i];
        const e = i ? 243 : 157;
        return (
          <g key={i} opacity={seg(p, i * 0.25, i * 0.25 + 0.1)}>
            <Phone x={x} y={118} r={i ? -8 : 8} c={i ? INFO : ACC} />
            <path d={`M${x + (i ? -16 : 16)},112L${mix(x, e, k)},${mix(112, 44, k)}M${x + (i ? -16 : 16)},122L${mix(x, e, k)},${mix(122, 194, k)}`} stroke={i ? INFO : ACC} strokeWidth={2.5} strokeDasharray="6 5" fill="none" />
          </g>
        );
      })}
      <path transform="translate(200 196) scale(1.75)" d={BODY} fill="none" stroke={ACC} strokeWidth={3} opacity={done} />
      <Mark x={318} y={40} m="ok" k={seg(p, 0.88, 1)} r={14} />
    </>
  );
};

export const SCAN_SCENES = { scanSheet, scanWalk, scanFrames, scanSolid, scanHelp, scanShadow };
