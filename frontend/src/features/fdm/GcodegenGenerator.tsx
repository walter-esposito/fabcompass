import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import Wizard from "../../components/Wizard";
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
  // Stampante: il pezzo va al centro del suo piatto (e si controlla che
  // ci stia); il file parte con l'homing e finisce alzando l'ugello.
  const [machines, setMachines] = useState<{ id: string; name: string }[]>([]);
  const [machineId, setMachineId] = useState("");
  useEffect(() => {
    let on = true;
    api
      .machines()
      .then((m) => {
        if (!on) return;
        const fdm = m.filter((x) => x.process === "fdm").map((x) => ({ id: x.id, name: x.name }));
        setMachines(fdm);
        setMachineId((cur) => cur || fdm[0]?.id || "");
      })
      .catch(() => undefined);
    return () => {
      on = false;
    };
  }, []);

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
      ...(machineId ? { machine_id: machineId } : {}),
    }),
    [shape, x, y, z, layer, inset, infillSpacing, infillAngle, printSpeed, travelSpeed, hotend, bed, machineId],
  );

  // Parametri con cui e' stato generato il file: se l'utente torna indietro
  // e cambia misure o temperature, il G-code vecchio non resta scaricabile
  // (si rigenera tornando all'ultimo passo).
  const genFor = useRef<GcodegenParams | null>(null);
  useEffect(() => {
    if (!preview || genFor.current === null || genFor.current === params) return;
    genFor.current = null;
    setPreview(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  async function generate() {
    setBusy(true);
    setError("");
    try {
      const r = await api.gcodegenPreview(params);
      if (!alive.current) return;
      genFor.current = params;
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
    <Wizard
      header={
        <p className="muted">
          {t("Scegli la forma e le misure: FabCompass crea direttamente il file per la stampante (G-code), senza passare dallo slicer. Scaricalo e, per inviarlo alla stampante, aprilo dalla pagina Importa.")}
        </p>
      }
      steps={[
        {
          title: t("La stampante"),
          canNext: !!machineId,
          content: (
            <>
            <label>
              {t("Stampante")}
              <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
                {machines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            </label>
            <div className="muted small">
              {t("Il pezzo viene messo al centro del piatto di questa stampante. Il file parte con l'azzeramento degli assi (homing) e alla fine spegne il riscaldamento e alza l'ugello.")}
            </div>
            </>
          ),
        },
        {
          title: t("Forma e misure"),
          content: (
            <>
            <label>
              {t("Forma")}
              <select value={shape} onChange={(e) => setShape(e.target.value as "cubo" | "cilindro")}>
                <option value="cubo">{t("Cubo")}</option>
                <option value="cilindro">{t("Cilindro")}</option>
              </select>
            </label>
            {shape === "cilindro" && (
              <div className="muted">
                {t("Per il cilindro X è il diametro (Y viene ignorato ma deve essere maggiore di 0).")}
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
            </>
          ),
        },
      ]}
      finishLabel={t("Genera G-code")}
      onFinal={() => void generate()}
      onEnterFinal={() => {
        if (!preview && !busy) void generate();
      }}
      changeNote={t("Se torni a un passo e cambi qualcosa, poi premi «Genera di nuovo».")}
      final={{
        title: t("Il file per la stampante"),
        content: (
          <>
            <div className="panel guided-step">
              <h3>
                <span className="guided-n">3</span> {t("Genera il G-code")}
              </h3>
              <button className="btn btn-primary" type="button" onClick={() => void generate()} disabled={busy}>
                {busy ? t("Generazione in corso…") : preview ? t("Genera di nuovo") : t("Genera G-code")}
              </button>
              {error && (
                <div className="status-err">
                  {error}
                  <div className="small">{t("Se l'errore si ripete, riavvia FabCompass e riprova.")}</div>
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
                  <div className="small">{t("Se l'errore si ripete, riavvia FabCompass e riprova.")}</div>
                </div>
              )}
            </div>
            <div className="muted">
              {t("Nota: il G-code generato può essere importato dalla pagina \"Importa\" per creare un job macchina (scegli la stampante e carica questo file .gcode).")}
            </div>
          </>
        ),
      }}
    />
  );
}
