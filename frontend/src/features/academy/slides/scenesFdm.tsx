import { ACC, Arrow, BED, BLUE, Cap, Dim, ERR, FDM, INFO, LINE, MUT, Mark, Nozzle, OK, PAN, Panel, RED, STEEL, STEEL_D, TXT, Txt, WARN, hsl, lin, mix, range, rnd, seg, str, type P2, type Scene } from "./kit";

// Scene della stampa 3D: strati, supporti, calibrazioni, colori, bobine.

const Bed = ({ x = 50, w = 300, y = 190 }: { x?: number; w?: number; y?: number }) => <rect x={x} y={y} width={w} height={12} rx={3} fill={BED} stroke={LINE} />;

type Row = [number, number][];
const SHAPES: Record<string, (v: number) => Row> = {
  cube: () => [[140, 260]],
  tee: (v) => (v > 0.72 ? [[110, 290]] : [[175, 225]]),
  hook: (v) => (v < 0.25 ? [[130, 270]] : [[130, 165]]),
  bridge: (v) => (v > 0.8 ? [[120, 280]] : [[120, 155], [245, 280]]),
  ramp: (v) => [[130, 200 + v * 100]],
  steps: (v) => [[200 - (v < 0.34 ? 75 : v < 0.67 ? 50 : 25), 200 + (v < 0.34 ? 75 : v < 0.67 ? 50 : 25)]],
};

// Il pezzo cresce uno strato alla volta. shape, support, dim
const build: Scene = (p, o) => {
  const f = SHAPES[o.shape ?? "cube"];
  const n: number = o.n ?? 15;
  const h = 132 / n;
  const k = lin(p, 0.02, 0.8) * n;
  const i = Math.min(n - 1, Math.floor(k));
  const u = Math.min(1, k - i);
  const e = seg(p, 0.84, 0.97);
  const rows = range(i + 1);
  const cur = f(i / (n - 1));
  const tot = cur.reduce((a, [s, q]) => a + q - s, 0);
  let left = tot * u;
  let nx = cur[0][0];
  const now: Row = [];
  for (const [s, q] of cur) {
    if (left <= 0) break;
    const d = Math.min(q - s, left);
    now.push([s, s + d]);
    nx = s + d;
    left -= d;
  }
  return (
    <>
      <Bed />
      {o.support &&
        rows.map((r) =>
          r / (n - 1) <= 0.72 ? (
            <g key={`s${r}`} stroke={WARN} strokeWidth={2} opacity={0.75}>
              {[114, 130, 146, 162, 238, 254, 270, 286].map((x) => (
                <path key={x} d={`M${x},${190 - r * h}v${-h}`} />
              ))}
            </g>
          ) : null,
        )}
      {rows.map((r) =>
        (r === i ? now : f(r / (n - 1))).map(([s, q], j) => {
          const air = o.fail && r / (n - 1) > 0.72 && o.shape === "tee";
          return air ? (
            <g key={`${r}-${j}`}>
              <rect x={175} y={190 - (r + 1) * h} width={Math.max(0, Math.min(q, 225) - 175)} height={h - 1} rx={h / 2 - 0.5} fill={FDM} />
              {q > 230 &&
                range(5).map((z) => <path key={z} d={`M${230 + z * 11},${190 - (r + 0.5) * h}q6,${20 + rnd(z + r) * 34} ${-4 + rnd(z) * 10},${40 + rnd(z * 3 + r) * 40}M${170 - z * 11},${190 - (r + 0.5) * h}q-6,${20 + rnd(z + r) * 34} ${4 - rnd(z) * 10},${40 + rnd(z * 3 + r) * 40}`} stroke={ERR} strokeWidth={3} fill="none" opacity={0.8} />)}
            </g>
          ) : (
            <rect key={`${r}-${j}`} x={s} y={190 - (r + 1) * h} width={q - s} height={h - 1} rx={h / 2 - 0.5} fill={o.two && r / (n - 1) > 0.6 ? ACC : FDM} />
          );
        }),
      )}
      {p < 0.82 && <Nozzle x={nx} y={190 - (i + 1) * h} />}
      {o.dim && <Dim x1={140} y1={48} x2={260} y2={48} l={o.dim} k={e} />}
      {o.dim && <Dim x1={280} y1={190} x2={280} y2={58} l={o.dim} k={e} dx={10} dy={5} a="start" />}
      {o.mark && <Mark x={334} y={40} m={o.mark} k={e} r={16} />}
      {o.label && (
        <Txt x={60} y={40} a="start" b k={e}>
          {o.label}
        </Txt>
      )}
    </>
  );
};

const firstLayer: Scene = (p) => {
  const T: [string, string, string][] = [
    ["no", "troppo lontano", "non si attacca"],
    ["ok", "giusto", "schiacciato bene"],
    ["no", "troppo vicino", "graffia"],
  ];
  return T.map(([m, a, b], i) => {
    const x = 8 + i * 130;
    const k = lin(p, 0.05, 0.7);
    const gap = [26, 11, 4][i];
    return (
      <g key={a}>
        <Panel x={x} w={124} />
        <Bed x={x + 8} w={108} y={136} />
        {range(5).map((j) => {
          const q = x + 22 + j * 20;
          if (j / 5 > k) return null;
          return i === 0 ? <circle key={j} cx={q} cy={130} r={6} fill={FDM} /> : <rect key={j} x={q - (i === 1 ? 10 : 11)} y={136 - gap + (i === 1 ? 2 : 0)} width={i === 1 ? 20 : 22} height={i === 1 ? 9 : 4} rx={i === 1 ? 4 : 1} fill={FDM} />;
        })}
        <Nozzle x={x + 22 + 80 * k} y={136 - gap} s={0.85} />
        <Mark x={x + 62} y={36} m={m} k={seg(p, 0.7, 0.9)} />
        <Txt x={x + 62} y={172} b>
          {a}
        </Txt>
        <Txt x={x + 62} y={194} s={13} c={MUT}>
          {b}
        </Txt>
      </g>
    );
  });
};

const level: Scene = (p) => {
  const n = 12;
  const k = lin(p, 0.02, 0.85) * n;
  const iso = (c: number, r: number, z: number): P2 => [200 + (c - r * 1.33) * 46, 52 + (c + r * 1.33) * 20 + z];
  const z = (i: number) => 9 * Math.sin(i * 1.7);
  const i = Math.min(n - 1, Math.floor(k));
  const u = Math.min(1, k - i);
  const at = iso(i % 4, Math.floor(i / 4), z(i));
  return (
    <>
      <polygon points={str([iso(-0.6, -0.5, 14), iso(3.6, -0.5, 14), iso(3.6, 2.5, 14), iso(-0.6, 2.5, 14)])} fill={BED} stroke={LINE} />
      {range(n).map((j) => {
        const [x, y] = iso(j % 4, Math.floor(j / 4), z(j));
        const on = j < i || p > 0.85;
        const nb = [j % 4 < 3 ? j + 1 : -1, j + 4].filter((q) => q >= 0 && q < n && (q < i || p > 0.85));
        return on ? (
          <g key={j}>
            {nb.map((q) => {
              const b = iso(q % 4, Math.floor(q / 4), z(q));
              return <path key={q} d={`M${x},${y}L${b[0]},${b[1]}`} stroke={INFO} strokeWidth={2} />;
            })}
            <circle cx={x} cy={y} r={6} fill={z(j) < -3 ? RED : z(j) > 3 ? BLUE : OK} />
          </g>
        ) : null;
      })}
      {p < 0.86 && <Nozzle x={at[0]} y={at[1] - 26 * Math.abs(Math.cos(u * Math.PI))} s={0.9} />}
    </>
  );
};

const overhang: Scene = (p) => {
  const T: [number, string, string][] = [
    [30, "30°", "ok"],
    [45, "45°", "ok"],
    [70, "70°", "warn"],
    [90, "90°", "no"],
  ];
  return (
    <>
      <Bed x={14} w={372} y={176} />
      {T.map(([a, l, m], i) => {
        const x = 34 + i * 96;
        const n = 10;
        const k = lin(p, 0.05, 0.75) * n;
        const dx = (Math.tan((Math.min(a, 78) * Math.PI) / 180) * 5.2);
        return (
          <g key={l}>
            {range(n).map((j) => {
              if (j > k) return null;
              const bad = a > 60 && j > 5;
              const top = a === 90 ? (j > 7 ? 50 : 0) : a === 70 ? Math.max(0, j - 5) * 10 : (j * dx * 10) / 10;
              return (
                <g key={j}>
                  <rect x={x} y={176 - (j + 1) * 10} width={22 + top} height={9} rx={4} fill={FDM} />
                  {bad && top > 12 && <path d={`M${x + 22 + top - 8},${172 - j * 10}q5,${a === 90 ? 26 : 9} -5,${a === 90 ? 40 : 14}`} stroke={a === 90 ? ERR : WARN} strokeWidth={3.5} fill="none" />}
                </g>
              );
            })}
            <Txt x={x + 28} y={208} b s={16}>
              {l}
            </Txt>
            <Mark x={x + 28} y={44} m={m} k={seg(p, 0.75, 0.92)} />
          </g>
        );
      })}
    </>
  );
};

// Spazio fra supporto e pezzo: gap = small | ok | big, oppure i tre insieme
const gap: Scene = (p) => {
  const T: [string, string, string, number][] = [
    ["no", "troppo poco", "si incolla", 0],
    ["ok", "giusto", "si stacca", 6],
    ["no", "troppo", "viene cadente", 20],
  ];
  return T.map(([m, a, b, g], i) => {
    const x = 8 + i * 130;
    const off = seg(p, 0.45, 0.8);
    const dy = i === 1 ? off * 34 : i === 2 ? off * 10 : 4 * Math.sin(off * 40) * (off > 0 && off < 1 ? 1 : 0);
    return (
      <g key={a}>
        <Panel x={x} w={124} />
        <path d={i === 2 ? `M${x + 16},50H${x + 108}V74q-8,${14 * seg(p, 0.1, 0.4)} -15,3t-15,4t-16,2t-15,5t-16,-2t-15,-9Z` : `M${x + 16},50H${x + 108}V76H${x + 16}Z`} fill={FDM} />
        <g transform={`translate(0 ${dy})`}>
          <rect x={x + 22} y={76 + g} width={80} height={6} fill={WARN} />
          {range(6).map((j) => (
            <path key={j} d={`M${x + 26 + j * 14.4},${82 + g}V${138 - dy}`} stroke={WARN} strokeWidth={2.5} />
          ))}
        </g>
        <Bed x={x + 12} w={100} y={138} />
        <Mark x={x + 62} y={32} m={m} k={seg(p, 0.75, 0.92)} r={10} />
        <Txt x={x + 62} y={174} b>
          {a}
        </Txt>
        <Txt x={x + 62} y={195} s={13} c={MUT}>
          {b}
        </Txt>
      </g>
    );
  });
};

const supports: Scene = (p) => {
  const k = seg(p, 0.05, 0.6);
  return (
    <>
      <Panel x={8} w={188} />
      <Panel x={204} w={188} />
      <Bed x={24} w={156} y={160} />
      <Bed x={220} w={156} y={160} />
      <g opacity={k}>
        {range(10).map((j) => (
          <path key={j} d={`M${42 + j * 13.4},160V${160 - 84 * k}`} stroke={WARN} strokeWidth={2.5} />
        ))}
        <path d="M38,73H166" stroke={WARN} strokeWidth={5} opacity={seg(p, 0.55, 0.65)} />
        <path d={`M298,160V${160 - 40 * k}M298,130Q296,108 ${298 - 34 * k},${130 - 32 * k}M298,130Q300,108 ${298 + 34 * k},${130 - 32 * k}M298,122V${122 - 14 * k}`} stroke={WARN} strokeWidth={7} fill="none" strokeLinecap="round" />
      </g>
      <rect x={34} y={44} width={136} height={24} fill={FDM} opacity={seg(p, 0.6, 0.75)} />
      <path d="M240,68Q298,136 356,68L346,40H250Z" fill={FDM} opacity={seg(p, 0.6, 0.75)} />
      <Txt x={102} y={194} b>
        normale: piatti
      </Txt>
      <Txt x={298} y={194} b>
        ad albero: curve
      </Txt>
    </>
  );
};

// Interfaccia in un altro filamento: distanza zero, si stacca da sola
const iface: Scene = (p) => {
  const k = seg(p, 0.05, 0.4);
  const off = seg(p, 0.6, 0.9);
  return (
    <>
      <Bed y={186} />
      <g transform={`translate(0 ${off * 18})`}>
        {range(11).map((j) => (
          <path key={j} d={`M${108 + j * 18},${186 - off * 18}V${186 - 78 * k}`} stroke={WARN} strokeWidth={3} />
        ))}
        <rect x={100} y={96} width={200 * seg(p, 0.35, 0.5)} height={11} fill={INFO} />
      </g>
      <rect x={90} y={52 - off * 8} width={220} height={43} fill={FDM} opacity={seg(p, 0.45, 0.6)} />
      <Txt x={200} y={79 - off * 8} b c="#0b0e14" k={seg(p, 0.5, 0.6)}>
        pezzo in PLA
      </Txt>
      <Arrow x1={352} y1={120} x2={308} y2={104 + off * 14} c={INFO} k={seg(p, 0.5, 0.65)} />
      <Txt x={360} y={140} b c={INFO} k={seg(p, 0.5, 0.65)}>
        PETG
      </Txt>
      <Mark x={50} y={74} m="ok" k={seg(p, 0.88, 1)} r={16} />
    </>
  );
};

const layerBreak: Scene = (p) => {
  const f = seg(p, 0.2, 0.45);
  const br = seg(p, 0.45, 0.7);
  return (
    <>
      <Panel x={8} w={188} />
      <Panel x={204} w={188} />
      {range(12).map((j) => (
        <rect key={j} x={84} y={36 + j * 10} width={36} height={9} rx={4} fill={FDM} transform={j < 6 ? `translate(${br * 16} ${br * -4}) rotate(${br * 16} 120 96)` : ""} />
      ))}
      <Arrow x1={36} y1={56} x2={78 + br * 12} y2={56} k={f} c={ERR} w={5} />
      {range(5).map((j) => (
        <rect key={j} x={280 + j * 8} y={36} width={7} height={119} rx={3} fill={FDM} />
      ))}
      <Arrow x1={232} y1={56} x2={274} y2={56} k={f} c={ERR} w={5} />
      <Cap x={8} m="no" k={seg(p, 0.65, 0.8)}>
        fra gli strati: rompe
      </Cap>
      <Cap x={204} m="ok" k={seg(p, 0.65, 0.8)}>
        lungo i fili: tiene
      </Cap>
    </>
  );
};

const tempTower: Scene = (p) => {
  const T = ["230°", "220°", "210°", "200°", "190°"];
  const k = lin(p, 0.02, 0.75) * 5;
  const e = seg(p, 0.8, 0.95);
  return (
    <>
      <Bed x={80} w={240} y={200} />
      {range(5).map((j) => {
        const y = 200 - (j + 1) * 37;
        const a = seg(k, j, j + 0.9);
        const best = j === 2;
        return (
          <g key={j} opacity={a}>
            <path d={`M150,${y + 1}H250V${y + 36}H222V${y + 14}H178V${y + 36}H150Z`} fill={hsl(28 - j * 5, 85, 58 - j * 3)} />
            {j < 2 && range(3 - j).map((z) => <path key={z} d={`M178,${y + 20 + z * 5}Q200,${y + 27 + z * 5} 222,${y + 19 + z * 5}`} stroke={hsl(28, 80, 70)} strokeWidth={1.3} fill="none" />)}
            {j > 2 && <path d={`M152,${y + 22}h24M224,${y + 22}h24`} stroke="#0b0e14" strokeWidth={2} strokeDasharray="6 3" />}
            <Txt x={132} y={y + 24} a="end" b c={best && e > 0.5 ? OK : TXT}>
              {T[j]}
            </Txt>
            <Txt x={268} y={y + 24} a="start" s={13} c={MUT} k={e}>
              {["fili", "qualche filo", "la più bella", "opaca", "strati deboli"][j]}
            </Txt>
          </g>
        );
      })}
      <rect x={144} y={87} width={112} height={40} rx={5} fill="none" stroke={OK} strokeWidth={4} opacity={e} />
    </>
  );
};

const caliper: Scene = (p, o) => {
  const k = seg(p, 0.1, 0.6);
  const w = 110;
  const gapX = mix(180, w, k);
  const L = 200 - w / 2;
  return (
    <>
      <rect x={L} y={104} width={w} height={84} fill={o.c ?? FDM} />
      {range(8).map((j) => (
        <path key={j} d={`M${L},${114 + j * 10}h${w}`} stroke="#0b0e14" opacity={0.25} />
      ))}
      <rect x={40} y={50} width={330} height={26} rx={3} fill={STEEL} stroke={STEEL_D} />
      {range(30).map((j) => (
        <path key={j} d={`M${50 + j * 10.6},76v${j % 5 ? -6 : -11}`} stroke="#374151" />
      ))}
      <path d={`M${L},76V150L${L - 22},120V50H${L}Z`} fill={STEEL} stroke={STEEL_D} />
      <g transform={`translate(${L + gapX} 0)`}>
        <path d="M0,76V150L22,120V40H90V84H22Z" fill={STEEL} stroke={STEEL_D} />
        <rect x={30} y={46} width={54} height={24} rx={3} fill="#c7d8c0" />
        <Txt x={57} y={63} s={13} b c="#0b0e14">
          {(o.v * (gapX / w)).toFixed(1).replace(".", ",")}
        </Txt>
      </g>
      <Txt x={200} y={24} b s={15} c={ACC} k={seg(p, 0.65, 0.85)}>
        {o.l ?? "misura vera"}
      </Txt>
    </>
  );
};

const strings: Scene = (p) => {
  const one = (x: number, ok: boolean) => {
    const k = lin(p, 0.02, 0.8) * 10;
    const i = Math.floor(k);
    const u = k - i;
    const nx = i % 2 ? mix(x + 134, x + 44, u) : mix(x + 44, x + 134, u);
    return (
      <g>
        <Panel x={x} w={186} />
        <Bed x={x + 14} w={158} y={170} />
        {range(Math.min(10, i + 1)).map((j) => (
          <g key={j}>
            <rect x={x + 26} y={160 - j * 10} width={34} height={9} rx={4} fill={FDM} />
            <rect x={x + 120} y={160 - j * 10} width={34} height={9} rx={4} fill={FDM} />
            {!ok && <path d={`M${x + 60},${164 - j * 10}Q${x + 90},${172 - j * 10 + rnd(j) * 8} ${x + 120},${164 - j * 10}`} stroke="#ddd6fe" strokeWidth={1.4} fill="none" />}
          </g>
        ))}
        {p < 0.8 && <Nozzle x={nx} y={158 - Math.min(9, i) * 10} s={0.8} />}
        {ok && p < 0.8 && <Arrow x1={nx + 22} y1={130 - i * 10} x2={nx + 22} y2={104 - i * 10} k={Math.sin(u * Math.PI)} c={OK} />}
        <Cap x={x} m={ok ? "ok" : "no"} k={seg(p, 0.8, 0.95)}>
          {ok ? "ritiro giusto" : "ritiro scarso: fili"}
        </Cap>
      </g>
    );
  };
  return (
    <>
      {one(8, false)}
      {one(206, true)}
    </>
  );
};

// Più colori e spurgo
const purge: Scene = (p) => {
  const n = 9;
  const k = lin(p, 0.02, 0.9) * n;
  const col = [FDM, ACC];
  const one = (x: number, multi: boolean) => (
    <g>
      <Panel x={x} w={188} />
      <Bed x={x + 14} w={160} y={160} />
      {range(n).map((j) =>
        j <= k ? (
          <g key={j}>
            <rect x={x + 28} y={150 - j * 10} width={36} height={9} fill={col[0]} />
            <rect x={x + 64} y={150 - j * 10} width={36} height={9} fill={col[1]} />
            {(!multi || j < 1) && <rect x={x + 124} y={150 - j * 10} width={40} height={9} rx={2} fill={col[j % 2]} opacity={0.85} />}
          </g>
        ) : null,
      )}
      {!multi ? <Nozzle x={x + (Math.floor(k * 3) % 3 === 0 ? 46 : Math.floor(k * 3) % 3 === 1 ? 144 : 82)} y={150 - Math.min(n - 1, Math.floor(k)) * 10} c={col[Math.floor(k) % 2]} s={0.7} /> : [0, 1].map((q) => <Nozzle key={q} x={x + 46 + q * 36} y={150 - Math.min(n - 1, Math.floor(k)) * 10 - (Math.floor(k * 2) % 2 === q ? 0 : 12)} c={col[q]} s={0.7} />)}
      <Txt x={x + 144} y={186} s={13} c={multi ? OK : ERR} b k={seg(p, 0.5, 0.7)}>
        {multi ? "quasi zero" : "spurgo"}
      </Txt>
      <Txt x={x + 94} y={205} b>
        {multi ? "più testine" : "un ugello solo"}
      </Txt>
    </g>
  );
  return (
    <>
      {one(8, false)}
      {one(204, true)}
    </>
  );
};

const relief: Scene = (p) => {
  const k = seg(p, 0.15, 0.7);
  const one = (x: number, up: boolean) => (
    <g>
      <Panel x={x} w={188} />
      <rect x={x + 18} y={104} width={152} height={44} fill={FDM} />
      {[34, 74, 114].map((q) => (
        <rect key={q} x={x + q} y={up ? 104 - 20 * k : 104} width={28} height={up ? 20 * k : 16 * k} fill={ACC} />
      ))}
      <g transform={`translate(${x + 94} 66)`}>
        <text textAnchor="middle" fontSize={34} fontWeight={900} fill={ACC} stroke={up ? "#7c2d12" : "none"} strokeWidth={up ? 1.5 : 0} opacity={k}>
          CIAO
        </text>
      </g>
      <Txt x={x + 94} y={176} b>
        {up ? "in rilievo" : "a filo"}
      </Txt>
      <Txt x={x + 94} y={197} s={13} c={MUT}>
        {up ? "sporge, si sente" : "liscia, due colori"}
      </Txt>
    </g>
  );
  return (
    <>
      {one(8, true)}
      {one(204, false)}
    </>
  );
};

// Litofania: più spessa dove la foto è scura
const HEART = ["..XX.XX..", ".XXXXXXX.", ".XXXXXXX.", "..XXXXX..", "...XXX...", "....X...."];
const litho: Scene = (p) => {
  const on = seg(p, 0.55, 0.85);
  return (
    <>
      <circle cx={54} cy={104} r={26} fill={on > 0.2 ? "#fde68a" : "#4b5563"} />
      <path d="M44,130h20v14h-20Z" fill={STEEL_D} />
      {range(5).map((i) => (
        <path key={i} d={`M88,${64 + i * 20}H${mix(88, 146, on)}`} stroke="#fde68a" strokeWidth={3} opacity={on * 0.8} />
      ))}
      <path d={`M152,20${range(19).map((i) => `H${152 + 8 + (i > 3 && i < 14 ? 16 * Math.sin(((i - 3) / 11) * Math.PI) : 0) * seg(p, 0.05, 0.45)}V${20 + (i + 1) * 9.6}`).join("")}H152Z`} fill="#e5e7eb" stroke={STEEL_D} />
      <rect x={216} y={20} width={166} height={182} rx={6} fill="#e5e7eb" opacity={mix(0.75, 1, on)} />
      {HEART.map((r, y) => [...r].map((c, x) => (c === "X" ? <rect key={`${x}-${y}`} x={227 + x * 16} y={54 + y * 18} width={16.5} height={18.5} fill="#1f2937" opacity={mix(0.06, 0.85, on)} /> : null)))}
      <Txt x={299} y={44} s={13} b c="#1f2937">
        {on > 0.5 ? "luce accesa" : "luce spenta"}
      </Txt>
    </>
  );
};

// Mosaico: dalla foto ai pochi colori delle bobine. bricks = bottoncini
const mosaic: Scene = (p, o) => {
  const n = 12;
  const k = lin(p, 0.15, 0.85) * n;
  const pal = [BLUE, "#facc15", "#22c55e", ACC];
  const pix = (x: number, y: number) => {
    const sun = Math.hypot(x - 8.5, y - 3) < 2.2;
    if (sun) return 1;
    if (y > 7.5 + 1.6 * Math.sin(x / 2.2)) return 2;
    if (y > 5.4 && y < 8 && x > 1.5 && x < 5.5) return 3;
    return 0;
  };
  const S = 15;
  return (
    <>
      <defs>
        <linearGradient id="msk" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1d4ed8" />
          <stop offset="1" stopColor="#93c5fd" />
        </linearGradient>
      </defs>
      <g transform="translate(110 22)">
        <rect width={180} height={180} fill="url(#msk)" />
        <circle cx={135} cy={52} r={32} fill="#fde047" />
        <path d="M0,122Q46,96 90,122T180,112V180H0Z" fill="#15803d" />
        <path d="M30,84L56,64L82,84V122H30Z" fill="#ea580c" />
        {range(n * n).map((i) => {
          const x = i % n;
          const y = Math.floor(i / n);
          if (x > k) return null;
          const c = pal[pix(x, y)];
          return (
            <g key={i}>
              <rect x={x * S} y={y * S} width={S} height={S} fill={c} stroke="#0b0e14" strokeWidth={0.6} />
              {o.bricks && <circle cx={x * S + S / 2} cy={y * S + S / 2} r={4.6} fill={c} stroke="#0b0e14" strokeOpacity={0.45} />}
            </g>
          );
        })}
        <path d={`M${Math.min(180, k * S)},-6V186`} stroke="#fff" strokeWidth={2} opacity={p < 0.86 ? 1 : 0} />
      </g>
      {pal.map((c, i) => (
        <g key={c} transform={`translate(346 ${46 + i * 44})`} opacity={seg(p, 0.05 + i * 0.05, 0.2 + i * 0.05)}>
          <circle r={16} fill={c} />
          <circle r={5} fill="#0b0e14" />
        </g>
      ))}
    </>
  );
};

const cmy: Scene = (p) => {
  const cs: [string, number, number][] = [
    ["#00b7eb", 170, 86],
    ["#ec008c", 230, 86],
    ["#fff200", 200, 136],
  ];
  return (
    <>
      <rect x={90} y={14} width={220} height={197} rx={8} fill="#fff" />
      <g style={{ isolation: "isolate" }}>
        {cs.map(([c, x, y], i) => {
          const k = seg(p, i * 0.2, i * 0.2 + 0.3);
          return <circle key={c} cx={x} cy={mix(-60, y, k)} r={52} fill={c} style={{ mixBlendMode: "multiply" }} opacity={0.95} />;
        })}
      </g>
      {["ciano", "magenta", "giallo"].map((n, i) => (
        <Txt key={n} x={i === 1 ? 354 : 46} y={i === 2 ? 180 : 80} b c={cs[i][0]} k={seg(p, i * 0.2 + 0.1, i * 0.2 + 0.3)}>
          {n}
        </Txt>
      ))}
    </>
  );
};

const td: Scene = (p) => {
  const cs = ["#00b7eb", "#ec008c", "#facc15"];
  const best = [6, 8, 5];
  const e = seg(p, 0.75, 0.95);
  return (
    <>
      {cs.map((c, r) => (
        <g key={c}>
          {range(12).map((i) => {
            const k = seg(p, i * 0.05, i * 0.05 + 0.12);
            return (
              <g key={i} opacity={k}>
                <rect x={18 + i * 25} y={24 + r * 62} width={24} height={40} fill="#fff" />
                <rect x={18 + i * 25} y={24 + r * 62} width={24} height={40} fill={c} opacity={Math.min(1, (i + 1) / best[r])} />
              </g>
            );
          })}
          <rect x={330} y={24 + r * 62} width={52} height={40} fill={c} />
          <rect x={16 + (best[r] - 1) * 25} y={21 + r * 62} width={28} height={46} rx={4} fill="none" stroke="#fff" strokeWidth={4} opacity={e} />
        </g>
      ))}
      <Txt x={168} y={213} b s={15} k={e}>
        il primo uguale al blocco
      </Txt>
    </>
  );
};

const spool: Scene = (p, o) => {
  const k = seg(p, 0.1, 0.8);
  const g = Math.round(mix(1000, 760, k));
  const r = mix(66, 56, k);
  return (
    <>
      <g transform={`translate(110 112) rotate(${p * 500})`}>
        <circle r={78} fill="none" stroke={STEEL_D} strokeWidth={6} />
        <circle r={r} fill={ACC} />
        {range(4).map((i) => (
          <circle key={i} r={r - 7 - i * 9} fill="none" stroke="#7c2d12" opacity={0.5} />
        ))}
        <circle r={22} fill={PAN} stroke={STEEL_D} strokeWidth={4} />
        <path d="M-18,0H18M0,-18V18" stroke={STEEL_D} strokeWidth={4} />
      </g>
      <path d={`M176,${112 - r * 0.3}Q240,50 292,64`} stroke={ACC} strokeWidth={4} fill="none" />
      <Nozzle x={292} y={118} c={ACC} />
      {range(3).map((i) => (
        <rect key={i} x={262} y={150 - i * 9} width={Math.max(0, 60 * lin(p, i * 0.28, i * 0.28 + 0.28))} height={8} rx={4} fill={ACC} />
      ))}
      <rect x={236} y={176} width={140} height={32} rx={6} fill={PAN} stroke={LINE} />
      <Txt x={306} y={198} b s={18} c={k >= 1 ? OK : TXT}>
        {`${g} g`}
      </Txt>
      {o.cal && <Mark x={110} y={112} m="ok" k={seg(p, 0.8, 0.95)} r={18} />}
    </>
  );
};

// Un colore per pezzo: si montano con dente e incavo
const split: Scene = (p) => {
  const a = seg(p, 0.3, 0.6);
  const b = seg(p, 0.55, 0.85);
  return (
    <>
      <path d="M60,150H140V166H160V150H240V166H260V150H340V196H60Z" fill={FDM} />
      <g transform={`translate(0 ${(1 - a) * -44})`}>
        <path d="M80,100H165V118H185V100H215V118H235V100H320V148H258V163H242V148H158V163H142V148H80Z" fill={ACC} />
      </g>
      <g transform={`translate(0 ${(1 - b) * -44})`} opacity={seg(p, 0.1, 0.3)}>
        <path d="M130,56H270V98H233V115H217V98H183V115H167V98H130Z" fill="#facc15" />
      </g>
      <Mark x={356} y={60} m="ok" k={seg(p, 0.88, 1)} r={16} />
      <Txt x={40} y={80} s={13} c={MUT} a="start" k={1 - b}>
        dente
      </Txt>
    </>
  );
};

const gapLayer: Scene = (p) => {
  // giochi piccoli stampati: buono e piede d'elefante
  const k = lin(p, 0.05, 0.65);
  const e = seg(p, 0.7, 0.9);
  const one = (x: number, ok: boolean) => (
    <g>
      <Panel x={x} w={188} />
      <Bed x={x + 14} w={160} y={158} />
      {range(10).map((j) => {
        if (j / 10 > k) return null;
        const w = !ok && j < 2 ? 13 - j * 4 : 0;
        return (
          <g key={j}>
            <rect x={x + 26} y={148 - j * 10} width={56 + w} height={9} rx={3} fill={FDM} />
            <rect x={x + 100 - w} y={148 - j * 10} width={56 + w} height={9} rx={3} fill={ACC} />
          </g>
        );
      })}
      {!ok && <circle cx={x + 91} cy={150} r={20} fill="none" stroke={ERR} strokeWidth={3} opacity={e} />}
      {ok && <Dim x1={x + 82} y1={44} x2={x + 100} y2={44} l="0,45 mm" k={e} />}
      <Cap x={x} m={ok ? "ok" : "no"} k={e}>
        {ok ? "restano liberi" : "schiacciato: saldati"}
      </Cap>
    </g>
  );
  return (
    <>
      {one(8, false)}
      {one(204, true)}
    </>
  );
};

const quality: Scene = (p) => {
  const T = ["temperatura", "flusso", "pressure advance", "ritiro", "supporti"];
  return T.map((s, i) => {
    const k = seg(p, i * 0.17, i * 0.17 + 0.2);
    return (
      <g key={s} opacity={mix(0.2, 1, k)}>
        <rect x={16 + i * 26} y={164 - i * 36} width={360 - i * 52} height={32} rx={6} fill={hsl(262 - i * 12, 55, 48 + i * 4)} />
        <Mark x={36 + i * 26} y={180 - i * 36} m={String(i + 1)} k={k} r={11} />
        <Txt x={208} y={185 - i * 36} b s={15} c="#fff">
          {s}
        </Txt>
      </g>
    );
  });
};

export const FDM_SCENES = { build, firstLayer, level, overhang, gap, supports, iface, layerBreak, tempTower, caliper, strings, purge, relief, litho, mosaic, cmy, td, spool, split, gapLayer, quality };
