import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type FacingParams, type FacingPreview } from "../../api/client";
import { RunPanel, baseName } from "../../components/Guided";
import Wizard from "../../components/Wizard";
import type { Job, MachineProfile } from "../../types";
import ToolpathViewer from "./ToolpathViewer";

// Spianatura (facing): pezzo grezzo o piano di sacrificio a spessore
// preciso, senza CAM. Engine: POST /api/cnc/facing/preview (anteprima
// automatica) e /api/cnc/facing/job (lavoro pronto). Idee da
// face-to-thickness (z1-macros, MIT) e cnc-facing (MPL-2.0): passate
// uguali, discese fuori dal pezzo, avviso sui morsetti.

// Valori di partenza per materiale (fresa a taglienti dritti da 3.175 mm;
// alluminio: valori Makera per fresa metallo in 6061).
const MATERIALS: { id: string; label: string; rpm: number; feed: number; plunge: number; pass: number }[] = [
  { id: "legno", label: "Legno / MDF / compensato", rpm: 10000, feed: 800, plunge: 200, pass: 0.5 },
  { id: "plastica", label: "Plastica (acrilico, POM, PVC)", rpm: 10000, feed: 600, plunge: 150, pass: 0.3 },
  { id: "alluminio", label: "Alluminio", rpm: 12000, feed: 500, plunge: 200, pass: 0.2 },
];
const TOOLS = [3.175, 6, 6.35, 12];
const CHECKLIST = [
  "Il pezzo è bloccato bene e non si muove; morsetti e viti stanno sotto lo spessore finale o fuori dalla zona di lavoro.",
  "Ho azzerato X e Y sull'angolo anteriore sinistro del pezzo e Z sulla superficie superiore (scheda «Macchina»).",
  "La fresa è montata e stretta; occhiali addosso e aspirazione pronta.",
  "Resto vicino alla macchina durante la prima passata, con la mano vicina allo STOP.",
];
const AUTO_MS = 600;

export default function FacingTab({
  machines,
  machineId,
  setMachineId,
  onGoMachine,
}: {
  machines: MachineProfile[];
  machineId: string;
  setMachineId: (id: string) => void;
  onGoMachine: () => void;
}) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<"grezzo" | "sacrificio">("grezzo");
  const [material, setMaterial] = useState("legno");
  const [width, setWidth] = useState("100");
  const [length, setLength] = useState("60");
  const [stock, setStock] = useState("12");
  const [final, setFinal] = useState("10");
  const [tool, setTool] = useState("3.175");
  // Avanzate: vuoto = valore del materiale.
  const [stepover, setStepover] = useState("60");
  const [passDepth, setPassDepth] = useState("");
  const [feed, setFeed] = useState("");
  const [rpm, setRpm] = useState("");

  const [preview, setPreview] = useState<FacingPreview | null>(null);
  const [busyPreview, setBusyPreview] = useState(false);
  const [error, setError] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [busyJob, setBusyJob] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const machine = machines.find((m) => m.id === machineId);
  const mat = MATERIALS.find((m) => m.id === material) ?? MATERIALS[0];

  // Piano di sacrificio: tutta l'area di lavoro, si toglie poco.
  function chooseKind(k: "grezzo" | "sacrificio") {
    setKind(k);
    if (k === "sacrificio" && machine) {
      setWidth(String(Math.max(10, machine.bed.x - 20)));
      setLength(String(Math.max(10, machine.bed.y - 20)));
      setMaterial("legno");
    }
  }

  const params = useMemo<FacingParams | null>(() => {
    const n = (s: string) => {
      const v = Number.parseFloat(s.replace(",", "."));
      return Number.isFinite(v) ? v : undefined;
    };
    const w = n(width), l = n(length), sh = n(stock), fh = n(final), d = n(tool);
    if (!machineId || w === undefined || l === undefined || sh === undefined || fh === undefined || d === undefined) return null;
    return {
      machine_id: machineId,
      width: w,
      length: l,
      stock_height: sh,
      final_height: fh,
      tool_dia: d,
      stepover_pct: n(stepover) ?? 60,
      pass_depth: n(passDepth) ?? mat.pass,
      feed: n(feed) ?? mat.feed,
      plunge_feed: mat.plunge,
      rpm: Math.round(n(rpm) ?? mat.rpm),
    };
  }, [machineId, width, length, stock, final, tool, stepover, passDepth, feed, rpm, mat]);

  useEffect(() => {
    setJob(null);
    if (!params) {
      setPreview(null);
      return;
    }
    let cancelled = false;
    const h = window.setTimeout(async () => {
      setBusyPreview(true);
      try {
        const r = await api.facingPreview(params);
        if (cancelled || !alive.current) return;
        setPreview(r);
        setError("");
      } catch (e) {
        if (cancelled || !alive.current) return;
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled && alive.current) setBusyPreview(false);
      }
    }, AUTO_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(h);
    };
  }, [params]);

  async function prepare() {
    if (!params) return;
    setBusyJob(true);
    setError("");
    try {
      const { job_id } = await api.facingJob(params);
      const [j, gc] = await Promise.all([api.job(job_id), api.gcode(job_id)]);
      if (!alive.current) return;
      setJob(j);
      setGcode(gc);
    } catch (e) {
      if (alive.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setBusyJob(false);
    }
  }

  const s = preview?.summary;
  const minutes = s ? Math.max(1, Math.round(s.est_time_min)) : 0;

  return (
    <Wizard
      steps={[
        {
          title: t("Cosa spiani"),
          content: (
            <>
          <div className="seg">
            <button type="button" className={kind === "grezzo" ? "active" : ""} onClick={() => chooseKind("grezzo")}>
              {t("Un pezzo grezzo")}
            </button>
            <button type="button" className={kind === "sacrificio" ? "active" : ""} onClick={() => chooseKind("sacrificio")}>
              {t("Il piano di sacrificio")}
            </button>
          </div>
          <div className="muted small">
            {kind === "grezzo"
              ? t("Rende piatta la faccia superiore e porta il pezzo allo spessore che vuoi.")
              : t("Il piano di sacrificio (la tavola di MDF sotto i pezzi) va spianato ogni tanto: così è parallelo alla macchina e i pezzi tagliati vengono di spessore uniforme. Togli poco: 0,3–0,5 mm.")}
          </div>
          <label>
            {t("Macchina (CNC)")}
            <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
              {machines.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("Materiale")}
            <select value={material} onChange={(e) => setMaterial(e.target.value)}>
              {MATERIALS.map((m) => (
                <option key={m.id} value={m.id}>
                  {t(m.label)}
                </option>
              ))}
            </select>
          </label>
            </>
          ),
        },
        {
          title: t("Misure"),
          canNext: !!params,
          blockedHint: t("Controlla le misure: lo spessore da ottenere deve essere più basso di quello di adesso."),
          content: (
            <>
          <div className="guided-row">
            <label>
              {t("Larghezza X (mm)")}
              <input type="number" min={1} step={0.1} value={width} onChange={(e) => setWidth(e.target.value)} />
            </label>
            <label>
              {t("Profondità Y (mm)")}
              <input type="number" min={1} step={0.1} value={length} onChange={(e) => setLength(e.target.value)} />
            </label>
          </div>
          <div className="guided-row">
            <label>
              {t("Spessore adesso (mm)")}
              <input type="number" min={0.1} step={0.05} value={stock} onChange={(e) => setStock(e.target.value)} />
            </label>
            <label>
              {t("Spessore da ottenere (mm)")}
              <input type="number" min={0} step={0.05} value={final} onChange={(e) => setFinal(e.target.value)} />
            </label>
          </div>
          <div className="muted small">
            {t("Misura lo spessore col calibro in più punti e usa il valore più alto: la precisione del risultato dipende da questa misura. Per arrivare al centesimo, la prima volta lascia 0,2 mm in più, poi misura e ripassa.")}
          </div>
            </>
          ),
        },
        {
          title: t("Fresa"),
          content: (
            <>
          <label>
            {t("Diametro della fresa (mm)")}
            <select value={TOOLS.includes(Number(tool)) ? tool : "altro"} onChange={(e) => e.target.value !== "altro" && setTool(e.target.value)}>
              {TOOLS.map((d) => (
                <option key={d} value={String(d)}>
                  {d === 3.175 ? t("3,175 mm (1/8\", quella della Z1)") : `${d} mm`}
                </option>
              ))}
              <option value="altro">{t("Altro…")}</option>
            </select>
          </label>
          {!TOOLS.includes(Number(tool)) && (
            <input type="number" min={0.5} step={0.1} value={tool} onChange={(e) => setTool(e.target.value)} />
          )}
          <div className="muted small">
            {t("Usa una fresa a taglienti dritti (flat end). Più è grande, meno righe servono e prima finisci.")}
          </div>
          <details className="gen-advanced">
            <summary>{t("Impostazioni avanzate")}</summary>
            <div className="guided-row">
              <label>
                {t("Passo laterale (% del diametro)")}
                <input type="number" min={10} max={90} step={5} value={stepover} onChange={(e) => setStepover(e.target.value)} />
              </label>
              <label>
                {t("Profondità per passata (mm)")}
                <input type="number" min={0.05} step={0.05} value={passDepth} placeholder={String(mat.pass)} onChange={(e) => setPassDepth(e.target.value)} />
              </label>
            </div>
            <div className="guided-row">
              <label>
                {t("Avanzamento (mm/min)")}
                <input type="number" min={10} step={50} value={feed} placeholder={String(mat.feed)} onChange={(e) => setFeed(e.target.value)} />
              </label>
              <label>
                {t("Giri mandrino")}
                <input type="number" min={1000} step={500} value={rpm} placeholder={String(mat.rpm)} onChange={(e) => setRpm(e.target.value)} />
              </label>
            </div>
            <div className="muted small">{t("Lascia vuoto per usare i valori consigliati per il materiale.")}</div>
          </details>
            </>
          ),
        },
      ]}
      changeNote={t("Se torni a un passo e cambi qualcosa, l'anteprima si aggiorna da sola: poi premi di nuovo «Prepara il lavoro».")}
      final={{
        title: t("Prepara e lavora"),
        content: (
          <>
            <div className="panel guided-step">
              <h3>
                <span className="guided-n">4</span> {t("Prima di iniziare")}
              </h3>
          <ol className="account-steps">
            <li>{t("Blocca il pezzo sul piano.")}</li>
            <li>{t("Nella scheda «Macchina» porta la fresa sull'angolo anteriore sinistro del pezzo e azzera X e Y.")}</li>
            <li>{t("Abbassa la fresa finché sfiora la superficie (un foglio di carta che si muove a fatica) e azzera Z.")}</li>
          </ol>
          <button className="btn btn-ghost" onClick={onGoMachine}>
            {t("Apri la scheda Macchina")}
          </button>
          <button className="btn btn-primary" disabled={!params || !!error || busyJob} onClick={() => void prepare()}>
            {busyJob ? t("Preparo il lavoro…") : t("Prepara il lavoro")}
          </button>
            </div>
            {job && (
          <RunPanel
            process="cnc"
            machineId={machineId}
            jobId={job.id}
            gcode={gcode}
            filename={`${baseName(job.name)}${String(machine?.file_extension ?? ".nc")}`}
            checklist={CHECKLIST.map((c) => t(c))}
          />
            )}
          </>
        ),
      }}
      aside={
        <div className="gen-stage">
          <div className="gen-follow">
        <div className="panel gen-preview">
          <h3>
            {t("Anteprima")} {busyPreview && <span className="muted small">{t("aggiorno…")}</span>}
          </h3>
          {error && <div className="status-err">{error}</div>}
          {s && (
            <div className="fdm-stats">
              <div className="fdm-stat">
                <span className="muted">{t("Durata stimata")}</span>
                <strong>{minutes} min</strong>
              </div>
              <div className="fdm-stat">
                <span className="muted">{t("Passate")}</span>
                <strong>{t("{{n}} da {{d}} mm", { n: s.passes, d: s.pass_depth_mm })}</strong>
              </div>
              <div className="fdm-stat">
                <span className="muted">{t("Da togliere")}</span>
                <strong>{s.depth_mm} mm</strong>
              </div>
            </div>
          )}
          {preview && <ToolpathViewer preview={preview.preview} mode="cnc" />}
          {preview && (
            <div className="legend">
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-cut" /> {t("taglio")}
              </span>
              <span className="legend-item">
                <span className="legend-swatch legend-swatch-rapid" /> {t("spostamento a vuoto")}
              </span>
            </div>
          )}
          {preview?.warnings.map((w) => (
            <div className="status-warn" key={w}>
              {w}
            </div>
          ))}
        </div>
          </div>
          {job && (
        <div className="panel">
          <button className="btn btn-ghost" onClick={() => setShowGcode((v) => !v)}>
            {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
          </button>
          {showGcode && <pre className="gcode">{gcode}</pre>}
        </div>
          )}
        </div>
      }
    />
  );
}
