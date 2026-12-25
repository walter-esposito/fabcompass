import { ACC, Arrow, BLUE, BED, Board, CUT, Dim, ERR, INFO, LINE, MUT, Mark, Mill, MillTop, OK, Panel, RED, STEEL, STEEL_D, TXT, Txt, WALNUT, WARN, WOOD, WOOD_D, circPts, lin, mix, range, rectPts, rnd, seg, starPts, str, walk, type P2, type Scene } from "./kit";

// Scene di base (elenchi, barre) e della CNC.

// Righe che compaiono una alla volta: [bollino, testo]
const list: Scene = (p, o) => {
  const it: [string, string][] = o.items;
  const h = Math.min(44, 200 / it.length);
  const y0 = 112 - ((it.length - 1) * h) / 2;
  return it.map(([m, s], i) => {
    const k = seg(p, (i * 0.8) / it.length, (i * 0.8) / it.length + 0.2);
    return (
      <g key={i} opacity={k} transform={`translate(${(1 - k) * 26} 0)`}>
        <rect x={28} y={y0 + i * h - h / 2 + 2.5} width={344} height={h - 5} rx={8} fill="var(--panel-2)" stroke={LINE} />
        <Mark x={50} y={y0 + i * h} m={m} k={k} r={Math.min(12, h / 2 - 5)} />
        <Txt x={72} y={y0 + i * h + 5} a="start" s={s.length > 36 ? Math.max(12.5, (15 * 36) / s.length) : 15}>
          {s}
        </Txt>
      </g>
    );
  });
};

// Barre: [nome, 0..1, valore, colore?]
const bars: Scene = (p, o) => {
  const it: [string, number, string, string?][] = o.items;
  const h = Math.min(52, 190 / it.length);
  const y0 = 112 - ((it.length - 1) * h) / 2;
  return it.map(([n, v, s, c], i) => {
    const k = seg(p, i * 0.15, i * 0.15 + 0.45);
    return (
      <g key={i}>
        <Txt x={20} y={y0 + i * h - 7} a="start">
          {n}
        </Txt>
        <Txt x={380} y={y0 + i * h - 7} a="end" b c={c ?? ACC} k={k}>
          {s}
        </Txt>
        <rect x={20} y={y0 + i * h} width={360} height={12} rx={6} fill="var(--panel-2)" stroke={LINE} />
        <rect x={20} y={y0 + i * h} width={Math.max(12, 360 * v * k)} height={12} rx={6} fill={c ?? ACC} />
      </g>
    );
  });
};

// Fresa (o raggio) che gira attorno, dentro o sopra la linea del disegno
const path: Scene = (p, o) => {
  const k = seg(p, 0.05, 0.75);
  const e = seg(p, 0.78, 0.95);
  const R = o.r ?? 14;
  const laser = !!o.laser;
  const sq = 100;
  const line: P2[] = o.mode === "in" ? circPts(200, 112, 52) : o.mode === "on" ? starPts(200, 116, 76) : rectPts(200 - sq / 2, 112 - sq / 2, sq, sq);
  const way: P2[] = o.mode === "in" ? circPts(200, 112, 52 - R) : o.mode === "on" ? line : rectPts(200 - sq / 2 - R, 112 - sq / 2 - R, sq + 2 * R, sq + 2 * R);
  const w = walk(way, k);
  return (
    <>
      <Board x={70} y={14} w={260} h={197} />
      <polyline points={w.done} fill="none" stroke={CUT} strokeWidth={o.mode === "on" ? 6 : 2 * R} strokeLinejoin="round" strokeLinecap="round" />
      <polygon points={str(line)} fill="none" stroke={o.mode === "on" ? BLUE : RED} strokeWidth={2} />
      <polyline points={w.done} fill="none" stroke="#fff" strokeWidth={1.5} strokeDasharray="5 4" opacity={0.8} />
      {laser ? <circle cx={w.at[0]} cy={w.at[1]} r={6} fill="#fff" stroke={BLUE} strokeWidth={3} /> : <MillTop x={w.at[0]} y={w.at[1]} r={o.mode === "on" ? 6 : R} spin={p * 14} />}
      {o.size && o.mode !== "in" && <Dim x1={150} y1={112} x2={250} y2={112} l={o.size} c="#1b1206" k={e} />}
      {o.size && o.mode === "in" && (
        <g opacity={e}>
          <Dim x1={200} y1={112} x2={200 - 52 + R} y2={112} l="" c="#fff" />
          <circle cx={200} cy={112} r={3} fill="#1b1206" />
          <Txt x={200} y={190} b c="#1b1206">
            {o.size}
          </Txt>
        </g>
      )}
      <Txt x={36} y={110} s={15} b c={ACC} k={e}>
        {o.mode === "in" ? "DENTRO" : o.mode === "on" ? "SOPRA" : "FUORI"}
      </Txt>
    </>
  );
};

const tooSmall: Scene = (p) => {
  const y = 118 - 26 * Math.abs(Math.sin(seg(p, 0, 0.7) * Math.PI * 2.5));
  const k = seg(p, 0.7, 0.9);
  return (
    <>
      <Board y={120} />
      <rect x={191} y={120} width={18} height={60} fill="#0b0e14" />
      <Mill x={200} y={p > 0.7 ? 118 : y} w={34} />
      <Dim x1={191} y1={194} x2={209} y2={194} l="2 mm" dy={20} />
      <Dim x1={183} y1={104} x2={217} y2={104} l="3 mm" dx={46} dy={5} />
      <Mark x={290} y={70} m="no" k={k} r={18} />
    </>
  );
};

const zero: Scene = (p) => {
  const a = seg(p, 0.05, 0.3);
  const z = seg(p, 0.45, 0.8);
  return (
    <>
      <Panel x={10} w={184} />
      <Panel x={206} w={184} />
      <Board x={52} y={48} w={120} h={110} />
      <Arrow x1={52} y1={158} x2={130} y2={158} k={seg(p, 0.2, 0.4)} c={RED} />
      <Arrow x1={52} y1={158} x2={52} y2={80} k={seg(p, 0.2, 0.4)} c={OK} />
      <Txt x={140} y={176} b c={RED} k={a}>
        X
      </Txt>
      <Txt x={36} y={88} b c={OK} k={a}>
        Y
      </Txt>
      <circle cx={52} cy={158} r={7} fill={ACC} stroke="#fff" strokeWidth={2} transform={`translate(${(1 - a) * 60} ${(1 - a) * -60})`} />
      <Txt x={102} y={202} s={13} c={MUT}>
        visto dall'alto
      </Txt>
      <Board x={230} y={128} w={136} h={40} />
      <Mill x={298} y={mix(88, 128, z)} w={14} top={18} />
      <path d="M222,128H374" stroke={INFO} strokeWidth={2} strokeDasharray="5 4" opacity={seg(p, 0.8, 0.95)} />
      <Txt x={350} y={120} b c={INFO} k={seg(p, 0.8, 0.95)}>
        Z = 0
      </Txt>
      <Txt x={298} y={202} s={13} c={MUT}>
        visto di lato
      </Txt>
    </>
  );
};

// Passate: n, passante o no
const passes: Scene = (p, o) => {
  const n: number = o.n ?? 4;
  const tot = o.through ? 66 : 48;
  const d = tot / n;
  const kk = lin(p, 0.03, 0.88) * n;
  const i = Math.min(n - 1, Math.floor(kk));
  const f = Math.min(1, kk - i);
  const x = i % 2 ? mix(300, 100, f) : mix(100, 300, f);
  const y = 110;
  return (
    <>
      <rect x={40} y={170} width={320} height={26} fill="#8b6b45" stroke={WOOD_D} />
      <Board x={60} y={y} w={280} h={60} />
      <rect x={90} y={y} width={220} height={i * d} fill={CUT} />
      <rect x={i % 2 ? x - 10 : 90} y={y + i * d} width={i % 2 ? 310 - x + 10 : x - 80} height={d} fill={CUT} />
      {range(i + 1).map((j) => (
        <path key={j} d={`M90,${y + j * d}H310`} stroke={WOOD} strokeDasharray="3 4" opacity={0.6} />
      ))}
      <Mill x={x} y={y + (i + 1) * d} w={20} spin={p * 12} />
      <Txt x={352} y={40} s={26} b c={ACC} a="end">
        {`${i + 1}/${n}`}
      </Txt>
      {o.through && (
        <Txt x={200} y={214} s={13} c={MUT} k={seg(p, 0.85, 1)}>
          spessore + 0,3 mm
        </Txt>
      )}
    </>
  );
};

const vbit: Scene = (p, o) => {
  const d = mix(6, 48, seg(p, 0.1, 0.8));
  const r = d / 1.73;
  return (
    <>
      <Board x={40} y={128} w={210} h={70} />
      <path d={`M${145 - r},128L145,${128 + d}L${145 + r},128Z`} fill={CUT} />
      <Mill x={145} y={128 + d} kind="v" w={62} spin={p * 8} />
      <Dim x1={262} y1={128} x2={262} y2={128 + d} l={o.deep ?? "più giù"} a="start" dx={10} dy={5} c={INFO} />
      <rect x={290} y={20} width={90} height={80} rx={6} fill={WOOD} stroke={WOOD_D} />
      <path d="M306,60H364" stroke={CUT} strokeWidth={r * 1.3} strokeLinecap="round" />
      <Txt x={335} y={116} s={13} c={ACC} b>
        più larga
      </Txt>
    </>
  );
};

const peck: Scene = (p) => {
  const k = lin(p, 0.05, 0.9) * 4;
  const i = Math.min(3, Math.floor(k));
  const f = Math.min(1, k - i);
  const prev = i * 16;
  const deep = (i + 1) * 16;
  const y = f < 0.5 ? mix(-22, deep, seg(f, 0, 0.5)) : mix(deep, -22, seg(f, 0.5, 1));
  const hole = Math.max(prev, f < 0.5 ? y : deep);
  return (
    <>
      <Board y={118} h={72} />
      <path d={`M190,118V${118 + hole - 6}L200,${118 + hole}L210,${118 + hole - 6}V118Z`} fill="#14100a" />
      <Mill x={200} y={118 + y} kind="drill" w={19} spin={p * 14} />
      {f > 0.5 &&
        range(9).map((j) => {
          const a = Math.PI * (0.12 + (0.76 * j) / 8);
          const q = lin(f, 0.5, 1);
          return <rect key={j} x={200 + Math.cos(a) * 80 * q} y={112 - Math.sin(a) * 50 * q + 46 * q * q} width={6} height={3} fill={WOOD} opacity={1 - q} />;
        })}
      <Arrow x1={282} y1={66} x2={282} y2={104} k={f < 0.5 ? 1 : 0} />
      <Arrow x1={282} y1={104} x2={282} y2={66} k={f >= 0.5 ? 1 : 0} c={OK} />
      <Txt x={300} y={90} a="start" b>
        {f < 0.5 ? "scende" : "scarica"}
      </Txt>
    </>
  );
};

const toolChange: Scene = (p, o) => {
  const out = seg(p, 0.05, 0.28);
  const inn = seg(p, 0.32, 0.55);
  const z = seg(p, 0.6, 0.82);
  return (
    <>
      <Board x={24} y={170} w={150} h={34} />
      <g opacity={1 - out} transform={`translate(${out * -60} ${out * 40})`}>
        <Mill x={98} y={118} kind={o.from ?? "v"} w={26} top={78} />
      </g>
      <g opacity={inn} transform={`translate(${(1 - inn) * 60} ${(1 - inn) * 40 + z * 52})`}>
        <Mill x={98} y={118} kind={o.to ?? "flat"} w={14} top={78} />
      </g>
      <rect x={72} y={16 + z * 52} width={52} height={50} rx={4} fill="#566070" stroke={STEEL_D} />
      <path d="M20,170H178" stroke={INFO} strokeWidth={2} strokeDasharray="5 4" opacity={seg(p, 0.8, 0.9)} />
      <g opacity={seg(p, 0.55, 0.7)}>
        <Mark x={214} y={84} m="ok" />
        <Txt x={234} y={89} a="start" s={15}>
          X e Y: restano
        </Txt>
      </g>
      <g opacity={seg(p, 0.75, 0.9)}>
        <Mark x={214} y={128} m="warn" />
        <Txt x={234} y={133} a="start" s={15} b>
          Z: si rifà
        </Txt>
      </g>
    </>
  );
};

// Portachiavi: prima il blu (incisione), poi il rosso (taglio)
const redBlue: Scene = (p, o) => {
  const star = walk(starPts(222, 112, 40), seg(p, 0.05, 0.42));
  const hole = walk(circPts(132, 112, 12, 24), seg(p, 0.46, 0.56));
  const out = walk(rectPts(100, 54, 200, 116), seg(p, 0.58, 0.86));
  const lift = seg(p, 0.88, 1) * 6;
  const at = p < 0.44 ? star.at : p < 0.57 ? hole.at : out.at;
  const c = p < 0.44 ? BLUE : RED;
  return (
    <>
      <Board x={50} y={20} w={300} h={185} c="#c7a677" />
      <g transform={`translate(${lift} ${-lift})`}>
        <rect x={100} y={54} width={200} height={116} fill={WOOD} stroke={RED} strokeWidth={1} strokeDasharray="4 4" />
        <circle cx={132} cy={112} r={12} fill={p > 0.56 ? "#0b0e14" : "none"} stroke={RED} strokeDasharray="4 4" />
        <polygon points={str(starPts(222, 112, 40))} fill="none" stroke={BLUE} strokeDasharray="4 4" />
        <polyline points={star.done} fill="none" stroke={BLUE} strokeWidth={5} strokeLinejoin="round" />
        {p > 0.46 && <polyline points={hole.done} fill="none" stroke={RED} strokeWidth={5} />}
        {p > 0.58 && <polyline points={out.done} fill="none" stroke={RED} strokeWidth={5} strokeLinejoin="round" />}
      </g>
      {p < 0.88 && (o.laser ? <circle cx={at[0]} cy={at[1]} r={7} fill="#fff" stroke={c} strokeWidth={4} /> : <MillTop x={at[0]} y={at[1]} r={8} spin={p * 14} />)}
      <Mark x={24} y={70} m="1" />
      <Txt x={24} y={98} b s={13} c={BLUE}>
        incidi
      </Txt>
      <Mark x={24} y={136} m="2" k={seg(p, 0.42, 0.5)} />
      <Txt x={24} y={164} b s={13} c={RED} k={seg(p, 0.42, 0.5)}>
        taglia
      </Txt>
    </>
  );
};

const edges: Scene = (p) => {
  const col = (i: number) => 14 + i * 126;
  const zig = (x: number) => range(12).map((j) => `L${x + 10 + j * 8},${78 - (j % 2 ? rnd(j) * 12 : -3)}`).join("");
  const T: [string, string, string][] = [
    ["ok", "pulito", "valori giusti"],
    ["warn", "scheggiato", "avanza più piano"],
    ["no", "bruciato", "avanza più svelto"],
  ];
  return T.map(([m, a, b], i) => {
    const k = seg(p, i * 0.25, i * 0.25 + 0.3);
    const x = col(i);
    return (
      <g key={i} opacity={k}>
        <Panel x={x} w={120} />
        <path d={`M${x + 10},78${i === 1 ? zig(x) : ""}H${x + 110}V138H${x + 10}Z`} fill={WOOD} stroke={WOOD_D} />
        {i === 2 && <path d={`M${x + 10},80H${x + 110}`} stroke="#2a1608" strokeWidth={10} opacity={0.85} />}
        <Mark x={x + 60} y={44} m={m} k={k} />
        <Txt x={x + 60} y={164} b>
          {a}
        </Txt>
        <Txt x={x + 60} y={188} s={13} c={MUT}>
          {b}
        </Txt>
      </g>
    );
  });
};

const chip: Scene = (p) => {
  const row = (y: number, good: boolean) => {
    const x = mix(110, 300, lin(p, 0, 0.95));
    return (
      <g>
        <rect x={86} y={y - 34} width={300} height={68} fill={WOOD} stroke={WOOD_D} />
        <rect x={86} y={y - 14} width={x - 86} height={28} fill={good ? "#4a3520" : "#1d1108"} />
        <MillTop x={x} y={y} spin={p * (good ? 10 : 26)} />
        {range(good ? 9 : 34).map((j) => {
          const age = (p * 3 + j / (good ? 9 : 34)) % 1;
          const a = Math.PI * (0.65 + rnd(j) * 0.7);
          const q = age * (good ? 62 : 44);
          const bx = x - age * 46 + Math.cos(a) * q * 0.6;
          const by = y + Math.sin(a * 2) * q * 0.6;
          return good ? (
            <path key={j} d="M-7,0q3,-7 8,-3t6,2" transform={`translate(${bx} ${by}) rotate(${j * 50 + age * 200})`} stroke="#fff3da" strokeWidth={3} fill="none" opacity={1 - age} />
          ) : (
            <circle key={j} cx={bx} cy={by} r={1.6} fill="#f3e3c4" opacity={1 - age} />
          );
        })}
        <Mark x={30} y={y - 14} m={good ? "ok" : "no"} />
        <Txt x={42} y={y + 18} s={13} b>
          {good ? "trucioli" : "polvere"}
        </Txt>
      </g>
    );
  };
  return (
    <>
      {row(60, false)}
      {row(164, true)}
    </>
  );
};

const pocket: Scene = (p) => {
  const n = 4;
  const k = lin(p, 0.03, 0.85) * n;
  const i = Math.min(n - 1, Math.floor(k));
  const ring = (j: number) => rectPts(176 - j * 20, 104 - j * 20, 48 + j * 40, 16 + j * 40);
  const w = walk(ring(i), k - i);
  return (
    <>
      <Board x={50} y={12} w={300} h={201} />
      <rect x={102} y={30} width={196} height={164} rx={14} fill="none" stroke={RED} strokeWidth={2} />
      {range(i).map((j) => (
        <polygon key={j} points={str(ring(j))} fill={j === 0 ? CUT : "none"} stroke={CUT} strokeWidth={28} strokeLinejoin="round" />
      ))}
      <polyline points={w.done} fill="none" stroke={CUT} strokeWidth={28} strokeLinejoin="round" strokeLinecap="round" />
      {range(i).map((j) => (
        <polygon key={`l${j}`} points={str(ring(j))} fill="none" stroke={ACC} strokeWidth={1.5} strokeDasharray="5 4" />
      ))}
      <polyline points={w.done} fill="none" stroke={ACC} strokeWidth={1.5} strokeDasharray="5 4" />
      <MillTop x={w.at[0]} y={w.at[1]} spin={p * 14} />
    </>
  );
};

const tabs: Scene = (p) => {
  const cut = seg(p, 0.05, 0.6);
  const fly = seg(p, 0.6, 0.95);
  const one = (cx: number, ok: boolean) => {
    const w = walk(rectPts(cx - 48, 60, 96, 96), cut);
    return (
      <g>
        <rect x={cx - 82} y={24} width={164} height={160} fill={WOOD} stroke={WOOD_D} />
        <polyline points={w.done} fill="none" stroke="#0b0e14" strokeWidth={16} strokeLinejoin="round" />
        {ok && cut >= 1 && (
          <g fill={WOOD}>
            <rect x={cx - 8} y={51} width={16} height={18} />
            <rect x={cx - 8} y={147} width={16} height={18} />
            <rect x={cx - 57} y={100} width={18} height={16} />
            <rect x={cx + 39} y={100} width={18} height={16} />
          </g>
        )}
        {ok ? (
          <g stroke={OK} strokeWidth={2} fill="none" opacity={fly}>
            <circle cx={cx} cy={60} r={14} />
            <circle cx={cx} cy={156} r={14} />
            <circle cx={cx - 48} cy={108} r={14} />
            <circle cx={cx + 48} cy={108} r={14} />
          </g>
        ) : (
          cut >= 1 && (
            <>
              <rect x={cx - 48} y={60} width={96} height={96} fill="#0b0e14" />
              <rect x={cx - 40} y={68} width={80} height={80} fill={WOOD} stroke={WOOD_D} transform={`translate(${fly * 26} ${fly * -22}) rotate(${fly * 24} ${cx} 108)`} />
            </>
          )
        )}
        {cut < 1 && <MillTop x={w.at[0]} y={w.at[1]} r={8} spin={p * 14} />}
        <Mark x={cx} y={108} m={ok ? "ok" : "no"} k={fly} r={15} />
      </g>
    );
  };
  return (
    <>
      {one(102, false)}
      {one(298, true)}
      <Txt x={102} y={208} b>
        senza ponticelli
      </Txt>
      <Txt x={298} y={208} b>
        con i ponticelli
      </Txt>
    </>
  );
};

const dogbone: Scene = (p) => {
  const k = seg(p, 0.15, 0.6);
  const e = seg(p, 0.65, 0.85);
  const one = (cx: number, ok: boolean) => (
    <g>
      <rect x={cx - 86} y={16} width={172} height={168} fill={WOOD} stroke={WOOD_D} />
      <rect x={cx - 48} y={52} width={96} height={96} rx={ok ? 0 : 20} fill="#0b0e14" />
      {ok &&
        [
          [-1, 0],
          [1, 0],
          [-1, 1],
          [1, 1],
        ].map(([a, b], i) => <circle key={i} cx={cx + a * 42} cy={58 + b * 84} r={14} fill="#0b0e14" />)}
      <g transform={`translate(0 ${ok ? 0 : (1 - k) * -10}) translate(${cx} 100) scale(${mix(1.35, 1, k)}) translate(${-cx} -100)`} opacity={mix(0.5, 1, k)}>
        <rect x={cx - 46} y={54} width={92} height={92} fill={WALNUT} stroke="#4a2f18" />
      </g>
      {!ok && e > 0 && (
        <g fill={ERR} opacity={e}>
          {[
            [cx - 47, 53, 1, 1],
            [cx + 47, 53, -1, 1],
            [cx - 47, 147, 1, -1],
            [cx + 47, 147, -1, -1],
          ].map(([x, y, a, b], i) => (
            <path key={i} d={`M${x},${y}h${a * 18}q${a * -16},${b * 2} ${a * -18},${b * 18}Z`} />
          ))}
        </g>
      )}
      <Mark x={cx} y={100} m={ok ? "ok" : "no"} k={e} r={15} />
    </g>
  );
  return (
    <>
      {one(102, false)}
      {one(298, true)}
      <Txt x={102} y={208} b>
        angoli tondi
      </Txt>
      <Txt x={298} y={208} b>
        osso di cane
      </Txt>
    </>
  );
};

const facing: Scene = (p) => {
  const x = mix(40, 370, seg(p, 0.05, 0.85));
  const top = (q: number) => 122 + 9 * Math.sin(q / 26) + 5 * Math.sin(q / 11);
  const pts: P2[] = range(57).map((i) => {
    const q = 60 + i * 5;
    return [q, q < x + 24 ? 138 : top(q)];
  });
  return (
    <>
      <polygon points={`${str(pts)} 340,196 60,196`} fill={WOOD} stroke={WOOD_D} />
      <path d="M46,138H354" stroke={INFO} strokeDasharray="5 4" strokeWidth={1.5} />
      <Mill x={x} y={138} kind="face" w={48} spin={p * 12} />
      <Mark x={200} y={170} m="ok" k={seg(p, 0.88, 1)} r={15} />
    </>
  );
};

const inlay: Scene = (p) => {
  const cut = seg(p, 0, 0.3);
  const drop = seg(p, 0.38, 0.6);
  const sand = seg(p, 0.68, 0.95);
  return (
    <>
      <Board x={60} y={130} w={280} h={60} c="#e8cfa4" />
      <rect x={140} y={130} width={120 * cut} height={26} fill={p < 0.5 ? CUT : WALNUT} />
      {cut < 1 && <Mill x={140 + Math.max(9, 120 * cut - 9)} y={156} w={18} spin={p * 12} />}
      {cut >= 1 && (
        <g transform={`translate(0 ${(1 - drop) * -80})`}>
          <rect x={142 + sand * 116} y={116} width={116 - sand * 116} height={16} fill={WALNUT} />
          <rect x={142} y={130} width={116} height={25} fill={WALNUT} stroke="#4a2f18" />
        </g>
      )}
      {sand > 0 && sand < 1 && (
        <g transform={`translate(${142 + sand * 116} 130)`}>
          <rect x={-30} y={-24} width={60} height={24} rx={4} fill={ACC} />
          <rect x={-30} y={-4} width={60} height={4} fill="#5b4636" />
        </g>
      )}
      <Txt x={200} y={30} b k={p < 0.36 ? 1 : 0}>
        1 · la tasca
      </Txt>
      <Txt x={200} y={22} b k={p >= 0.36 && p < 0.66 ? 1 : 0}>
        2 · il tassello
      </Txt>
      <Txt x={200} y={60} b k={p >= 0.66 ? 1 : 0}>
        3 · a filo
      </Txt>
    </>
  );
};

const clampIt: Scene = (p) => {
  const hit = seg(p, 0.1, 0.4);
  const fly = seg(p, 0.4, 0.85);
  const cl = seg(p, 0, 0.25);
  const side = (x: number, ok: boolean) => (
    <g>
      <Panel x={x} w={184} />
      <rect x={x + 12} y={160} width={160} height={18} fill={BED} />
      <g transform={ok ? "" : `translate(${fly * 46} ${fly * -56}) rotate(${fly * 34} ${x + 92} 140)`}>
        <rect x={x + 60} y={124} width={76} height={36} fill={WOOD} stroke={WOOD_D} />
      </g>
      {ok &&
        [x + 40, x + 156].map((c, i) => (
          <g key={i} transform={`translate(0 ${(1 - cl) * -30})`} opacity={cl}>
            <path d={i ? `M${c - 34},112H${c + 4}V160H${c - 8}V124H${c - 34}Z` : `M${c - 4},112H${c + 34}V124H${c + 8}V160H${c - 4}Z`} fill={ACC} />
          </g>
        ))}
      <Mill x={ok ? x + 98 : mix(x + 26, x + 52, hit)} y={ok ? 130 : 146} w={14} spin={p * 14} top={22} />
      <Mark x={x + 156} y={40} m={ok ? "ok" : "no"} k={seg(p, 0.7, 0.9)} />
      <Txt x={x + 92} y={200} b>
        {ok ? "bloccato" : "non bloccato"}
      </Txt>
    </g>
  );
  return (
    <>
      {side(10, false)}
      {side(206, true)}
    </>
  );
};

const board: Scene = (p) => {
  const k1 = seg(p, 0.02, 0.35);
  const g = walk(rectPts(92, 42, 196, 134), seg(p, 0.38, 0.64));
  const c = walk(rectPts(72, 22, 236, 174), seg(p, 0.67, 0.95));
  return (
    <>
      <rect x={72} y={22} width={236} height={174} rx={12} fill={WOOD} stroke={WOOD_D} />
      <clipPath id="bdn">
        <rect x={100} y={60} width={190 * k1} height={90} />
      </clipPath>
      <text x={190} y={124} fontSize={46} fontFamily="Georgia, serif" fontStyle="italic" textAnchor="middle" fill={CUT} clipPath="url(#bdn)">
        Anna
      </text>
      {p > 0.38 && <polyline points={g.done} fill="none" stroke="#b48b55" strokeWidth={9} strokeLinejoin="round" />}
      {p > 0.67 && <polyline points={c.done} fill="none" stroke={RED} strokeWidth={5} strokeLinejoin="round" />}
      {["scritta a V", "canale", "ritaglio"].map((s, i) => (
        <g key={s} opacity={p > [0, 0.38, 0.67][i] ? 1 : 0.25}>
          <Mark x={352} y={46 + i * 62} m={String(i + 1)} />
          <Txt x={352} y={76 + i * 62} s={13} b>
            {s}
          </Txt>
        </g>
      ))}
    </>
  );
};

// Pulsante di emergenza
const stop: Scene = (p) => {
  const k = seg(p, 0.35, 0.5);
  const spin = p < 0.5 ? p * 16 : 8;
  return (
    <>
      <g transform="translate(110 112)">
        <circle r={62} fill="none" stroke={LINE} strokeWidth={3} />
        <g transform={`rotate(${spin * 180})`}>
          {range(3).map((i) => (
            <path key={i} d="M0,0C18,-14 22,-40 4,-56C-10,-40 -8,-14 0,0" fill={STEEL} stroke={STEEL_D} transform={`rotate(${i * 120})`} />
          ))}
        </g>
        <circle r={8} fill={STEEL_D} />
      </g>
      <rect x={236} y={128} width={120} height={56} rx={8} fill={WARN} />
      <rect x={272} y={104} width={48} height={26} fill="#7f1d1d" />
      <g transform={`translate(0 ${k * 12})`}>
        <ellipse cx={296} cy={92} rx={48} ry={20} fill={RED} stroke="#7f1d1d" strokeWidth={2} />
        <text x={296} y={98} fontSize={16} fontWeight={800} textAnchor="middle" fill="#fff">
          STOP
        </text>
      </g>
      <Arrow x1={296} y1={18} x2={296} y2={62} k={seg(p, 0.1, 0.35)} />
      <Mark x={110} y={112} m="ok" k={seg(p, 0.6, 0.8)} r={18} />
    </>
  );
};

// Le tre macchine: aggiunge, taglia, scava
const three: Scene = (p, o) => {
  const a = lin(p, 0, 0.9);
  const n = Math.ceil(a * 9);
  const it: string[] = o.sub ?? ["aggiunge", "taglia fogli", "scava"];
  return (
    <>
      {[10, 139, 268].map((x) => (
        <Panel key={x} x={x} w={122} />
      ))}
      {range(n).map((i) => (
        <rect key={i} x={38} y={138 - i * 8} width={66} height={7} rx={3} fill="var(--fdm)" />
      ))}
      <path d="M61,62h20v12l-7,10h-6l-7,-10Z" fill="#d6a545" transform={`translate(${26 * Math.sin(p * 30)} ${(9 - n) * 8 - 22})`} />
      <rect x={156} y={126} width={88} height={12} fill={WOOD} stroke={WOOD_D} />
      <rect x={156} y={126} width={mix(4, 88, a)} height={5} fill={CUT} />
      <path d={`M${mix(160, 240, a)},60V130`} stroke={BLUE} strokeWidth={3} />
      <rect x={mix(160, 240, a) - 11} y={42} width={22} height={26} rx={3} fill="#566070" />
      <rect x={285} y={92} width={88} height={46} fill={WOOD} stroke={WOOD_D} />
      <rect x={298} y={92} width={mix(10, 62, a)} height={24} fill={CUT} />
      <g transform={`translate(${mix(303, 355, a)} 116)`}>
        <rect x={-6} y={-46} width={12} height={46} fill={STEEL} stroke={STEEL_D} />
        <rect x={-13} y={-76} width={26} height={32} rx={3} fill="#566070" />
      </g>
      {["Stampa 3D", "Laser", "CNC"].map((s, i) => (
        <g key={s}>
          <Txt x={71 + i * 129} y={166} b c={["var(--fdm)", "var(--laser)", "var(--cnc)"][i]}>
            {s}
          </Txt>
          <Txt x={71 + i * 129} y={190} s={13} c={TXT}>
            {it[i]}
          </Txt>
        </g>
      ))}
    </>
  );
};

// Il foro viene largo quanto la punta
const drillSize: Scene = (p) => {
  const k = seg(p, 0.3, 0.7);
  const e = seg(p, 0.75, 0.92);
  return (
    <>
      <Board x={80} y={16} w={240} h={193} />
      <circle cx={200} cy={104} r={66} fill="none" stroke={RED} strokeWidth={2} strokeDasharray="6 5" />
      <circle cx={200} cy={104} r={36 * (k > 0 ? 1 : 0)} fill="#14100a" />
      {p < 0.72 && <MillTop x={200} y={mix(20, 104, seg(p, 0, 0.25))} r={36} spin={p * 12} />}
      <Dim x1={164} y1={104} x2={236} y2={104} l="3 mm" c="#fff" k={e} />
      <Txt x={200} y={192} b s={13} c="#1b1206" k={e}>
        cerchio disegnato: 5 mm
      </Txt>
    </>
  );
};

// Tasca e tassello con lo stesso raggio agli angoli
const sameRadius: Scene = (p) => {
  const w = walk(rectPts(66, 54, 88, 88), seg(p, 0.05, 0.5));
  const k = seg(p, 0.6, 0.9);
  return (
    <>
      <rect x={16} y={14} width={188} height={168} fill="#e8cfa4" stroke={WOOD_D} />
      <rect x={52} y={40} width={116} height={116} fill="none" stroke={RED} strokeDasharray="5 4" />
      <polyline points={w.done} fill="none" stroke={CUT} strokeWidth={36} strokeLinejoin="round" strokeLinecap="round" />
      {p >= 0.5 && <rect x={66} y={54} width={88} height={88} fill={CUT} />}
      {p < 0.52 && <MillTop x={w.at[0]} y={w.at[1]} r={18} spin={p * 14} />}
      <rect x={50} y={38} width={112} height={112} rx={18} fill={WALNUT} stroke="#4a2f18" strokeWidth={2} transform={`translate(${mix(194, 4, k)} ${mix(0, 4, k)})`} />
      <Txt x={110} y={206} b>
        tasca
      </Txt>
      <Txt x={302} y={206} b k={1 - k}>
        tassello
      </Txt>
      <Mark x={302} y={100} m="ok" k={seg(p, 0.88, 1)} r={18} />
    </>
  );
};

// Lo stesso portachiavi nelle tre macchine
const keyrings: Scene = (p) =>
  [
    ["Stampa 3D", "a colori", "var(--fdm)"],
    ["Laser", "inciso", "var(--laser)"],
    ["CNC", "massello", "var(--cnc)"],
  ].map(([a, b, c], i) => {
    const k = seg(p, i * 0.22, i * 0.22 + 0.35);
    const x = 71 + i * 129;
    return (
      <g key={a}>
        <Panel x={x - 61} w={122} />
        <g transform={`translate(${x} ${mix(20, 40, k)}) rotate(${Math.sin(p * 14 + i) * 9 * (1 - p)})`} opacity={k}>
          <circle r={14} fill="none" stroke={STEEL} strokeWidth={4} />
          {i === 2 && <rect x={-29} y={17} width={66} height={86} rx={12} fill={WOOD_D} />}
          <rect x={-33} y={12} width={66} height={86} rx={12} fill={i === 0 ? "var(--fdm)" : i === 1 ? "#e2c698" : WALNUT} stroke={i === 1 ? "#4a2a10" : "none"} strokeWidth={3} />
          <circle cy={23} r={5} fill="#0b0e14" />
          <polygon points={str(starPts(0, 62, 24))} fill={i === 0 ? "#facc15" : i === 1 ? "none" : "#4a2f18"} stroke={i === 1 ? "#4a2a10" : "none"} strokeWidth={3} />
        </g>
        <Txt x={x} y={170} b c={c}>
          {a}
        </Txt>
        <Txt x={x} y={192} s={13}>
          {b}
        </Txt>
      </g>
    );
  });

export const CNC_SCENES = { drillSize, sameRadius, keyrings, list, bars, path, tooSmall, zero, passes, vbit, peck, toolChange, redBlue, edges, chip, pocket, tabs, dogbone, facing, inlay, clampIt, board, stop, three };
