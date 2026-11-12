import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type GcodegenParams, type GcodegenPreview } from "../../api/client";

// Generatore G-code nativo FDM (FullControl, 2026-11-06): da forma
// (cubo/cilindro) e misure l'engine (modulo fullcontrol_gcode + libreria
// FullControl) genera il G-code completo in codice, senza OrcaSlicer e
// senza job. "Genera G-code" -> POST /api/fdm/gcodegen/preview (200
// {gcode, lines, layers, x_range, y_range, z_range, filename}, 422 col
// motivo in {detail}). Il file .gcode si scarica (data: URL) e, se si
// vuole un job macchina, si importa dalla pagina Importa.

// Numero da campo testo (virgola italiana ok): vuoto o non numerico ->
// undefined, l'engine applica il suo default.
function num(s: string): number | undefined {
  const n = Number.parseFloat(s.replace(",", "."));
  return Number.isFinite(n) ? n : undefined;
}

export default function GcodegenGenerator() {
  const { t } = useTranslation();

  // Parametri come testo col default dell'engine nel campo (cubo
  // 20x20x20, layer 0.2, rifilo 1.0, infill 0.4 @ 45, velocita'
  // 1000/3000 mm/min, extrusore 210, piano 60).
  const [shape, setShape] = useState<"cubo" | "cilindro">("cubo");
  const [x, setX] = useState("20");
  const [y, setY] = useState("20");
  const [z, setZ] = useState("20");
  const [layer, setLayer] = useState("0.2");
  const [inset, setInset] = useState("1.0");
  const [infillSpacing, setInfillSpacing] = useState("0.4");
  const [infillAngle, setInfillAngle] = useState("45");
  const [printSpeed, setPrintSpeed] = useState("1000");
  const [travelSpeed, setTravelSpeed] = useState("3000");
  const [hotend, setHotend] = useState("210");
  const [bed, setBed] = useState("60");

  const [preview, setPreview] = useState<GcodegenPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Guardia unmount: blocca gli update di stato dopo l'abbandono della
  // pagina.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // Parametri per l'engine: i campi vuoti o non numerici restano assenti
  // e l'engine applica i suoi default.
  const params = useMemo<GcodegenParams>(
    () => ({
      shape,
      x: num(x),
      y: num(y),
      z: num(z),
      layer: num(layer),
      inset: num(inset),
      infill_spacing: num(infillSpacing),
      infill_angle: num(infillAngle),
      print_speed: num(printSpeed),
      travel_speed: num(travelSpeed),
      hotend: num(hotend),
      bed: num(bed),
    }),
    [shape, x, y, z, layer, inset, infillSpacing, infillAngle, printSpeed, travelSpeed, hotend, bed],
  );

  async function generate() {
    setBusy(true);
    setError("");
    try {
      const r = await api.gcodegenPreview(params);
      if (!alive.current) return;
      setPreview(r);
    } catch (e) {
      // 422 con motivo in {detail}: parseError lo trasforma nel
      // messaggio dell'Error, mostrato cosi' com'e' in .error.
      if (!alive.current) return;
      setPreview(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  // data: URL per il download (G-code piccolo: forme semplici).
  const gcodeUrl = preview
    ? "data:text/plain;charset=utf-8," + encodeURIComponent(preview.gcode)
    : "";

  return (
    <>
      <div className="panel">
        <h3>{t("Generatore G-code nativo (FullControl)")}</h3>
        <p className="muted">
          {t("Scegli la forma e le misure: l'engine genera il G-code completo in codice (niente OrcaSlicer, niente slicing). Scarica il file .gcode e, se vuoi un job macchina, importalo dalla pagina Importa.")}
        </p>

        <label>
          {t("Forma")}
          <select value={shape} onChange={(e) => setShape(e.target.value as "cubo" | "cilindro")}>
            <option value="cubo">{t("Cubo")}</option>
            <option value="cilindro">{t("Cilindro")}</option>
          </select>
        </label>
        {shape === "cilindro" && (
          <div className="muted">
            {t("Per il cilindro X è il diametro: l'engine usa solo X (Y deve comunque essere > 0).")}
          </div>
        )}

        <div className="guided-row">
          <label>
            {t("X (mm)")}
            <input type="number" min={0.1} step={0.5} value={x} onChange={(e) => setX(e.target.value)} />
          </label>
          <label>
            {t("Y (mm)")}
            <input type="number" min={0.1} step={0.5} value={y} onChange={(e) => setY(e.target.value)} />
          </label>
          <label>
            {t("Altezza (mm)")}
            <input type="number" min={0.1} step={0.5} value={z} onChange={(e) => setZ(e.target.value)} />
          </label>
        </div>
        <div className="guided-row">
          <label>
            {t("Altezza layer (mm)")}
            <input type="number" min={0.02} step={0.02} value={layer} onChange={(e) => setLayer(e.target.value)} />
          </label>
          <label>
            {t("Rifilo (mm)")}
            <input type="number" min={0.1} step={0.1} value={inset} onChange={(e) => setInset(e.target.value)} />
          </label>
          <label>
            {t("Passo infill (mm)")}
            <input type="number" min={0.1} step={0.1} value={infillSpacing} onChange={(e) => setInfillSpacing(e.target.value)} />
          </label>
        </div>
        <div className="guided-row">
          <label>
            {t("Angolo infill (gradi)")}
            <input type="number" min={0} max={90} step={5} value={infillAngle} onChange={(e) => setInfillAngle(e.target.value)} />
          </label>
          <label>
            {t("Velocità stampa (mm/min)")}
            <input type="number" min={1} step={50} value={printSpeed} onChange={(e) => setPrintSpeed(e.target.value)} />
          </label>
          <label>
            {t("Velocità a vuoto (mm/min)")}
            <input type="number" min={1} step={100} value={travelSpeed} onChange={(e) => setTravelSpeed(e.target.value)} />
          </label>
        </div>
        <div className="guided-row">
          <label>
            {t("Extrusore (°C)")}
            <input type="number" min={1} step={1} value={hotend} onChange={(e) => setHotend(e.target.value)} />
          </label>
          <label>
            {t("Piano (°C)")}
            <input type="number" min={1} step={1} value={bed} onChange={(e) => setBed(e.target.value)} />
          </label>
        </div>
        <div className="muted">
          {t("Default: cubo 20×20×20, layer 0.2, rifilo 1.0, infill 0.4 @ 45°, velocità 1000 (stampa) / 3000 (a vuoto) mm/min, extrusore 210°C, piano 60°C. I campi vuoti usano il valore di default.")}
        </div>

        <button className="btn btn-primary" type="button" onClick={() => void generate()} disabled={busy}>
          {busy ? t("Generazione in corso…") : t("Genera G-code")}
        </button>
        {error && (
          <div className="status-err">
            {error}
            <div className="small">{t("Se l'errore persiste: verifica che l'engine sia in esecuzione (python -m uvicorn app.main:app) e riprova.")}</div>
          </div>
        )}
      </div>

      <div className="panel">
        <h3>{t("Risultato")}</h3>
        {preview ? (
          <div>
            <div className="status-ok">
              {t("{{lines}} righe · {{layers}} layer · X {{xmin}}–{{xmax}} · Y {{ymin}}–{{ymax}} · Z {{zmin}}–{{zmax}} mm", {
                lines: preview.lines,
                layers: preview.layers,
                xmin: preview.x_range[0],
                xmax: preview.x_range[1],
                ymin: preview.y_range[0],
                ymax: preview.y_range[1],
                zmin: preview.z_range[0],
                zmax: preview.z_range[1],
              })}
            </div>
            <a className="btn btn-secondary" href={gcodeUrl} download={preview.filename}>
              {t("Scarica il G-code ({{name}})", { name: preview.filename })}
            </a>
            <pre className="gcode">{preview.gcode}</pre>
          </div>
        ) : (
          <div className="empty">
            <div className="empty-title">{t("Nessun G-code generato")}</div>
            <div className="empty-sub">{t("Premi \"Genera G-code\" per vedere il file completo, le statistiche e il pulsante di download.")}</div>
          </div>
        )}
        {error && (
          <div className="status-err">
            {error}
            <div className="small">{t("Se l'errore persiste: verifica che l'engine sia in esecuzione (python -m uvicorn app.main:app) e riprova.")}</div>
          </div>
        )}
      </div>

      <div className="muted">
        {t("Nota: il G-code generato può essere importato dalla pagina \"Importa\" per creare un job macchina (scegli la stampante e carica questo file .gcode).")}
      </div>
    </>
  );
}
