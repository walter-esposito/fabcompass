import { ACC, BED, ERR, FDM, LINE, MUT, Mark, Nozzle, OK, PAN, TXT, Txt, WARN, mix, range, rnd, seg, type Scene } from "./kit";

// Scene delle notifiche: la stampa che finisce e il controllo spaghetti.

const Phone = ({ x, y, shake = 0 }: { x: number; y: number; shake?: number }) => (
  <g transform={`translate(${x} ${y}) rotate(${shake})`}>
    <rect x={-46} y={-84} width={92} height={168} rx={14} fill="#11151d" stroke={LINE} strokeWidth={4} />
    <rect x={-14} y={-76} width={28} height={6} rx={3} fill={LINE} />
  </g>
);

const phonePing: Scene = (p) => {
  const h = mix(0, 76, seg(p, 0, 0.45));
  const fly = seg(p, 0.48, 0.66);
  const on = seg(p, 0.66, 0.76);
  const ring = p > 0.66 && p < 0.9 ? Math.sin(p * 190) * 4 : 0;
  return (
    <>
      <rect x={36} y={178} width={150} height={10} rx={3} fill={BED} />
      <rect x={76} y={178 - h} width={70} height={h} fill={FDM} />
      {p < 0.47 && <Nozzle x={111 + Math.sin(p * 60) * 28} y={178 - h} />}
      {range(3).map((i) => (
        <path key={i} d={`M${196 + i * 14},${104 - i * 10}q${10 + i * 3},${16 + i * 10} 0,${32 + i * 20}`} fill="none" stroke={ACC} strokeWidth={4} strokeLinecap="round" opacity={fly > 0 && fly < 1 ? seg(fly, i * 0.25, i * 0.25 + 0.3) : 0} />
      ))}
      <Phone x={312} y={112} shake={ring} />
      <g opacity={on} transform={`translate(0 ${mix(-14, 0, on)})`}>
        <rect x={256} y={54} width={112} height={44} rx={10} fill={PAN} stroke={OK} strokeWidth={2} />
        <Mark x={274} y={76} m="ok" k={on} r={10} />
        <Txt x={324} y={81} s={14} b>
          Finito!
        </Txt>
      </g>
    </>
  );
};

const spaghettiEye: Scene = (p, o) => {
  const mess = seg(p, 0.2, 0.7);
  const seen = seg(p, 0.72, 0.84);
  const noodles = range(9).map((i) => {
    const x = 120 + rnd(i) * 80;
    const w = 18 + rnd(i + 20) * 26;
    return `M${x},172q${-w},-${20 + rnd(i + 5) * 30} ${w * 0.4},-${30 + rnd(i + 9) * 26}t${w},${18 - rnd(i + 3) * 30}t${-w * 0.9},${24 + rnd(i + 7) * 16}`;
  });
  return (
    <>
      <rect x={70} y={172} width={180} height={10} rx={3} fill={BED} />
      <g transform={`translate(${mix(0, 34, mess)} 0) rotate(${mix(0, 16, mess)} 190 172)`}>
        <rect x={130} y={130} width={56} height={42} fill={FDM} />
      </g>
      {noodles.map((d, i) => (
        <path key={i} d={d} pathLength={1} strokeDasharray="1 1" strokeDashoffset={1 - seg(mess, i * 0.08, i * 0.08 + 0.36)} fill="none" stroke={FDM} strokeWidth={3} strokeLinecap="round" />
      ))}
      <Nozzle x={158 + Math.sin(p * 46) * 34} y={112} />
      {o.dark && <rect x={50} y={30} width={220} height={164} rx={8} fill="#05070b" opacity={0.86} />}
      <path d="M322,84L210,60V190Z" fill={o.dark ? MUT : ACC} opacity={0.13} />
      <rect x={318} y={66} width={52} height={36} rx={7} fill="#11151d" stroke={o.dark ? MUT : ACC} strokeWidth={3} />
      <circle cx={336} cy={84} r={9} fill="none" stroke={o.dark ? MUT : ACC} strokeWidth={3} />
      {!o.dark && <rect x={92} y={104} width={136} height={76} fill="none" stroke={ERR} strokeWidth={3} strokeDasharray="8 5" opacity={seen} />}
      <Mark x={344} y={138} m={o.dark ? "no" : "warn"} k={seg(p, 0.82, 0.94)} r={16} />
      <Txt x={344} y={178} s={14} b c={o.dark ? TXT : WARN} k={seg(p, 0.85, 0.97)}>
        {o.dark ? "Troppo buio" : "Ti avviso"}
      </Txt>
    </>
  );
};

export const NOTIFY_SCENES = { phonePing, spaghettiEye };
