import { ACC, BED, BLUE, FDM, LINE, Mark, Nozzle, PAN, Txt, mix, range, seg, type Scene } from "./kit";

// Scene del progetto su più stampanti: i piatti che si dividono fra le
// macchine e quello troppo grande che cambia stampante.

const COLORS = [FDM, BLUE, ACC];

const Part = ({ x, y, i, h = 30 }: { x: number; y: number; i: number; h?: number }) =>
  i === 1 ? (
    <circle cx={x} cy={y - h / 2} r={h / 2} fill={COLORS[1]} />
  ) : (
    <rect x={x - (i ? 12 : 20)} y={y - h} width={i ? 24 : 40} height={h} rx={i ? 4 : 2} fill={COLORS[i]} />
  );

const Printer = ({ x, w = 96 }: { x: number; w?: number }) => (
  <g>
    <path d={`M${x - w / 2},186V94H${x + w / 2}V186`} fill="none" stroke={LINE} strokeWidth={5} strokeLinejoin="round" />
    <rect x={x - w / 2 + 8} y={180} width={w - 16} height={8} rx={3} fill={BED} />
  </g>
);

const projectSplit: Scene = (p) => (
  <>
    {range(3).map((i) => {
      const x = 72 + i * 128;
      const go = seg(p, 0.16 + i * 0.1, 0.4 + i * 0.1);
      const grow = seg(p, 0.6, 0.92);
      const px = mix(148 + i * 52, x, go);
      const py = mix(54, 180, go);
      return (
        <g key={i}>
          <Printer x={x} />
          <rect x={126 + i * 52} y={16} width={44} height={44} rx={6} fill={PAN} stroke={LINE} strokeWidth={2} />
          <g opacity={go >= 1 ? 0.25 : 1}>
            <Part x={px} y={py} i={i} />
          </g>
          {go >= 1 && <Part x={x} y={180} i={i} h={mix(4, 40, grow)} />}
          {go >= 1 && grow < 1 && <Nozzle x={x + Math.sin(p * 60 + i) * 14} y={180 - mix(4, 40, grow)} />}
          <Mark x={x} y={206} m="ok" k={seg(p, 0.92, 1)} r={10} />
        </g>
      );
    })}
  </>
);

const projectFit: Scene = (p) => {
  const go = seg(p, 0.5, 0.72);
  const x = mix(104, 288, go);
  return (
    <>
      <Printer x={104} w={104} />
      <Printer x={288} w={176} />
      <rect x={x - 62} y={mix(152, 158, go) - Math.sin(go * Math.PI) * 60} width={124} height={22} rx={3} fill={FDM} />
      <Mark x={104} y={66} m="no" k={seg(p, 0.2, 0.34)} r={13} />
      <Mark x={288} y={66} m="ok" k={seg(p, 0.76, 0.9)} r={13} />
      <Txt x={104} y={212} s={13}>
        Piccola
      </Txt>
      <Txt x={288} y={212} s={13}>
        Grande
      </Txt>
    </>
  );
};

export const PROJECT_SCENES = { projectSplit, projectFit };
