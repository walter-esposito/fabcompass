import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type HeightMapInfo } from "../../api/client";

// Mappa del piano (2026-11-21): per i PCB. La sonda tocca la basetta su una
// griglia, poi FabCompass corregge la Z del lavoro. Serve la sonda (pinza a
// coccodrillo sulla fresa + piastrina o filo sulla basetta).

export default function AutolevelPanel({
  machineId,
  jobId,
  width,
  height,
  onCorrected,
}: {
  machineId: string;
  jobId: string;
  width: number;
  height: number;
  onCorrected: (newJobId: string) => void;
}) {
  const { t } = useTranslation();
  const [info, setInfo] = useState<HeightMapInfo | null>(null);
  const [nx, setNx] = useState(4);
  const [ny, setNy] = useState(3);
  const [busy, setBusy] = useState<"" | "probe" | "apply">("");
  const [err, setErr] = useState("");
  const [done, setDone] = useState("");

  useEffect(() => {
    api
      .cncAutolevel(machineId)
      .then(setInfo)
      .catch(() => setInfo(null));
  }, [machineId]);

  async function probe() {
    setBusy("probe");
    setErr("");
    try {
      setInfo(await api.cncAutolevelProbe(machineId, { width, height, nx, ny }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy("");
    }
  }

  async function apply() {
    setBusy("apply");
    setErr("");
    try {
      const r = await api.cncJobAutolevel(jobId);
      setDone(t("Lavoro corretto: {{n}} movimenti seguono il piano.", { n: r.moves }));
      onCorrected(r.job_id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy("");
    }
  }

  const map = info?.map;
  return (
    <details className="panel autolevel">
      <summary>
        <strong>{t("Mappa del piano")}</strong>{" "}
        <span className="muted small">
          {map
            ? t("misurata il {{d}} · dislivello {{r}} mm", { d: map.measured, r: info?.stats?.range })
            : t("consigliata per i PCB: il rame è sottilissimo")}
        </span>
      </summary>
      <ol className="small">
        <li>{t("Fai lo zero X/Y nell'angolo in basso a sinistra della basetta e lo zero Z sulla superficie.")}</li>
        <li>{t("Collega la sonda: pinza a coccodrillo sulla fresa e l'altro filo sulla basetta (sul rame).")}</li>
        <li>{t("Premi «Misura il piano»: la fresa tocca la basetta in ogni punto della griglia, piano piano.")}</li>
        <li>{t("Togli la sonda, premi «Correggi il lavoro» e invia il lavoro corretto.")}</li>
      </ol>
      <div className="guided-row autolevel-row">
        <label>
          {t("Punti in larghezza")}
          <input type="number" min={2} max={15} value={nx} onChange={(e) => setNx(Number(e.target.value) || 2)} />
        </label>
        <label>
          {t("Punti in altezza")}
          <input type="number" min={2} max={15} value={ny} onChange={(e) => setNy(Number(e.target.value) || 2)} />
        </label>
        <span className="muted small">{t("Area: {{w}} × {{h}} mm", { w: Math.round(width), h: Math.round(height) })}</span>
      </div>
      <div className="conn-actions">
        <button type="button" className="btn btn-secondary" disabled={!!busy} onClick={() => void probe()}>
          {busy === "probe" ? t("Misuro… (non toccare la macchina)") : map ? t("Misura di nuovo") : t("Misura il piano")}
        </button>
        <button type="button" className="btn btn-primary" disabled={!!busy || !map} onClick={() => void apply()}>
          {t("Correggi il lavoro")}
        </button>
      </div>
      {map && <HeatMap xs={map.xs} ys={map.ys} z={map.z} />}
      {done && <div className="status-ok">✓ {done}</div>}
      {err && <div className="status-err">{err}</div>}
    </details>
  );
}

function HeatMap({ xs, ys, z }: { xs: number[]; ys: number[]; z: number[][] }) {
  const flat = z.flat();
  const lo = Math.min(...flat);
  const hi = Math.max(...flat);
  const W = 260;
  const H = Math.max(80, Math.round((W * (ys[ys.length - 1] - ys[0] || 1)) / (xs[xs.length - 1] - xs[0] || 1)));
  const sx = (x: number) => 10 + ((x - xs[0]) / (xs[xs.length - 1] - xs[0] || 1)) * (W - 20);
  const sy = (y: number) => H - 10 - ((y - ys[0]) / (ys[ys.length - 1] - ys[0] || 1)) * (H - 20);
  const col = (v: number) => {
    const k = hi > lo ? (v - lo) / (hi - lo) : 0.5;
    return `hsl(${Math.round(220 - 220 * k)}, 70%, 55%)`;
  };
  return (
    <svg className="autolevel-map" viewBox={`0 0 ${W} ${H}`}>
      {ys.map((y, j) =>
        xs.map((x, i) => (
          <g key={`${i}-${j}`}>
            <circle cx={sx(x)} cy={sy(y)} r={9} fill={col(z[j][i])} />
            <text x={sx(x)} y={sy(y) + 3} textAnchor="middle">{(z[j][i] * 100).toFixed(0)}</text>
          </g>
        )),
      )}
    </svg>
  );
}
