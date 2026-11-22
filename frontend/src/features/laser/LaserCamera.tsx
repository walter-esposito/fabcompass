import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { Preview } from "../../types";

// Fotocamera sopra il piano del laser (2026-11-21): una webcam USB guarda il
// piano. Si calibra una volta cliccando i 4 angoli dell'area di lavoro
// nella foto; poi il contorno del lavoro appare sopra il materiale, si
// trascina dove si vuole e il lavoro viene spostato li'. Tutto nel
// browser: la foto non lascia il PC.

type Pt = [number, number];
const KEY = "orcaforge.laser.camera";
const CORNERS = ["in basso a sinistra (0, 0)", "in basso a destra", "in alto a destra", "in alto a sinistra"];

// omografia (8 parametri) da 4 coppie di punti: mm del piano -> pixel
function homography(src: Pt[], dst: Pt[]): number[] | null {
  const A: number[][] = [];
  const b: number[] = [];
  for (let i = 0; i < 4; i++) {
    const [x, y] = src[i];
    const [u, v] = dst[i];
    A.push([x, y, 1, 0, 0, 0, -u * x, -u * y]);
    b.push(u);
    A.push([0, 0, 0, x, y, 1, -v * x, -v * y]);
    b.push(v);
  }
  // eliminazione di Gauss con pivot
  const n = 8;
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
    if (Math.abs(A[p][c]) < 1e-12) return null;
    [A[c], A[p]] = [A[p], A[c]];
    [b[c], b[p]] = [b[p], b[c]];
    for (let r = 0; r < n; r++) {
      if (r === c) continue;
      const f = A[r][c] / A[c][c];
      for (let k = c; k < n; k++) A[r][k] -= f * A[c][k];
      b[r] -= f * b[c];
    }
  }
  return b.map((v, i) => v / A[i][i]);
}

function apply(h: number[], x: number, y: number): Pt {
  const w = h[6] * x + h[7] * y + 1;
  return [(h[0] * x + h[1] * y + h[2]) / w, (h[3] * x + h[4] * y + h[5]) / w];
}

interface Calib {
  pts: Pt[];
  bed: Pt;
}

function loadCalib(machineId: string): Calib | null {
  try {
    const all = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Record<string, Calib>;
    return all[machineId] ?? null;
  } catch {
    return null;
  }
}

function saveCalib(machineId: string, c: Calib) {
  try {
    const all = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Record<string, Calib>;
    all[machineId] = c;
    localStorage.setItem(KEY, JSON.stringify(all));
  } catch {
    /* niente salvataggio */
  }
}

export default function LaserCamera({
  machineId,
  bed,
  jobId,
  preview,
  onJob,
}: {
  machineId: string;
  bed: { x: number; y: number };
  jobId: string;
  preview: Preview;
  onJob: (id: string) => void;
}) {
  const { t } = useTranslation();
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [open, setOpen] = useState(false);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [calib, setCalib] = useState<Calib | null>(() => loadCalib(machineId));
  const [clicks, setClicks] = useState<Pt[] | null>(null);
  const [off, setOff] = useState<Pt>([0, 0]);
  const drag = useRef<{ start: Pt; off: Pt } | null>(null);
  const clickBuf = useRef<Pt[]>([]);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const H = calib ? homography([[0, 0], [calib.bed[0], 0], [calib.bed[0], calib.bed[1]], [0, calib.bed[1]]], calib.pts) : null;
  const Hinv = calib ? homography(calib.pts, [[0, 0], [calib.bed[0], 0], [calib.bed[0], calib.bed[1]], [0, calib.bed[1]]]) : null;

  async function start() {
    setErr("");
    try {
      const s = await navigator.mediaDevices.getUserMedia({ video: deviceId ? { deviceId: { exact: deviceId } } : true });
      if (video.current) {
        video.current.srcObject = s;
        await video.current.play();
      }
      setStreaming(true);
      const list = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput");
      setDevices(list);
    } catch (e) {
      setErr(t("Fotocamera non disponibile: collegala e consenti l'accesso al browser."));
      void e;
    }
  }

  useEffect(() => {
    const v = video.current;
    return () => {
      const s = v?.srcObject as MediaStream | null;
      s?.getTracks().forEach((tr) => tr.stop());
    };
  }, []);

  // disegno: immagine della fotocamera + contorno del lavoro
  useEffect(() => {
    if (!streaming) return;
    let raf = 0;
    const draw = () => {
      const v = video.current;
      const c = canvas.current;
      if (v && c && v.videoWidth) {
        c.width = v.videoWidth;
        c.height = v.videoHeight;
        const g = c.getContext("2d")!;
        g.drawImage(v, 0, 0);
        g.lineWidth = Math.max(2, c.width / 400);
        if (clicks) {
          g.fillStyle = "#ff6a00";
          clicks.forEach(([x, y]) => {
            g.beginPath();
            g.arc(x, y, g.lineWidth * 3, 0, Math.PI * 2);
            g.fill();
          });
        } else if (H) {
          g.strokeStyle = "rgba(255,255,255,0.6)";
          g.beginPath();
          [[0, 0], [bed.x, 0], [bed.x, bed.y], [0, bed.y], [0, 0]].forEach(([x, y], i) => {
            const [u, w] = apply(H, x, y);
            if (i) g.lineTo(u, w);
            else g.moveTo(u, w);
          });
          g.stroke();
          g.strokeStyle = "#ff6a00";
          const paths = preview.paths.filter((p) => p.laser_on !== false && !p.rapid);
          const step = Math.max(1, Math.floor(paths.length / 400));
          for (let i = 0; i < paths.length; i += step) {
            const pts = paths[i].points;
            g.beginPath();
            pts.forEach(([x, y], k) => {
              const [u, w] = apply(H, x + off[0], y + off[1]);
              if (k) g.lineTo(u, w);
              else g.moveTo(u, w);
            });
            g.stroke();
          }
        }
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [streaming, clicks, H, off, preview, bed.x, bed.y]);

  function toImage(e: React.MouseEvent<HTMLCanvasElement>): Pt {
    const c = canvas.current!;
    const r = c.getBoundingClientRect();
    return [((e.clientX - r.left) * c.width) / r.width, ((e.clientY - r.top) * c.height) / r.height];
  }

  function onDown(e: React.MouseEvent<HTMLCanvasElement>) {
    const p = toImage(e);
    if (clicks) {
      clickBuf.current = [...clickBuf.current, p];
      const next = clickBuf.current;
      if (next.length === 4) {
        const c = { pts: next, bed: [bed.x, bed.y] as Pt };
        saveCalib(machineId, c);
        setCalib(c);
        setClicks(null);
        clickBuf.current = [];
        setMsg(t("Fotocamera calibrata."));
      } else setClicks(next);
      return;
    }
    if (Hinv) drag.current = { start: apply(Hinv, p[0], p[1]), off };
  }

  function onMove(e: React.MouseEvent<HTMLCanvasElement>) {
    if (!drag.current || !Hinv) return;
    const p = toImage(e);
    const [x, y] = apply(Hinv, p[0], p[1]);
    const d = drag.current;
    setOff([d.off[0] + x - d.start[0], d.off[1] + y - d.start[1]]);
  }

  async function moveJob() {
    setErr("");
    try {
      const r = await api.laserOffset(jobId, Math.round(off[0] * 10) / 10, Math.round(off[1] * 10) / 10);
      setOff([0, 0]);
      setMsg(t("Lavoro spostato: ora la prova del riquadro deve cadere dove l'hai messo."));
      onJob(r.job_id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <details className="panel laser-cam" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        <strong>{t("Fotocamera sopra il piano")}</strong>{" "}
        <span className="muted small">{t("vedi dove inciderà e sposta il lavoro sul materiale")}</span>
      </summary>
      {open && (
        <>
          {!streaming ? (
            <div className="conn-actions">
              <span className="small">{t("Serve una webcam USB fissata sopra il laser, che guardi tutto il piano.")}</span>
              <button type="button" className="btn btn-primary" onClick={() => void start()}>
                {t("Accendi la fotocamera")}
              </button>
            </div>
          ) : (
            <div className="conn-actions">
              {devices.length > 1 && (
                <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)}>
                  {devices.map((d) => (
                    <option key={d.deviceId} value={d.deviceId}>
                      {d.label || d.deviceId.slice(0, 8)}
                    </option>
                  ))}
                </select>
              )}
              <button type="button" className="btn btn-ghost" onClick={() => {
                  clickBuf.current = [];
                  setClicks([]);
                }}>
                {calib ? t("Calibra di nuovo") : t("Calibra (4 clic)")}
              </button>
              {calib && (off[0] !== 0 || off[1] !== 0) && (
                <button type="button" className="btn btn-primary" onClick={() => void moveJob()}>
                  {t("Sposta qui il lavoro ({{x}}, {{y}} mm)", { x: off[0].toFixed(1), y: off[1].toFixed(1) })}
                </button>
              )}
            </div>
          )}
          {clicks && (
            <div className="status-warn">
              {t("Clicca nella foto l'angolo del piano {{c}}.", { c: t(CORNERS[clicks.length]) })}
            </div>
          )}
          {streaming && !clicks && !calib && (
            <div className="muted small">{t("Prima calibra: clicca i 4 angoli dell'area di lavoro, nell'ordine che ti chiedo.")}</div>
          )}
          {streaming && calib && !clicks && (
            <div className="muted small">{t("Trascina il contorno arancione sul materiale, poi premi «Sposta qui il lavoro».")}</div>
          )}
          {streaming && (
            <div className="muted small">
              {t("Con la fotocamera lo zero del laser è l'angolo del piano (0, 0), non quello del materiale: fai il ritorno a casa prima di iniziare.")}
            </div>
          )}
          <video ref={video} muted playsInline style={{ display: "none" }} />
          {streaming && (
            <canvas
              ref={canvas}
              className="laser-cam-view"
              onMouseDown={onDown}
              onMouseMove={onMove}
              onMouseUp={() => (drag.current = null)}
              onMouseLeave={() => (drag.current = null)}
            />
          )}
          {msg && <div className="status-ok">✓ {msg}</div>}
          {err && <div className="status-err">{err}</div>}
        </>
      )}
    </details>
  );
}
