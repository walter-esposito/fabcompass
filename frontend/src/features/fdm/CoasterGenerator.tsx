import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, type FdmPreviewColor, type CoasterParams, type CoasterPreview } from "../../api/client";
import { RunPanel, baseName } from "../../components/Guided";
import type { FdmJob, FdmMachine } from "./types";
import { useFdmPolling } from "./useFdmPolling";
import StlPreview from "./StlPreview";

// Generatore portachiavi/coaster 3D (FDM): da testo e (opzionale) QR/URL
// l'engine (modulo coaster3d + segno) genera l'STL in codice (disco con
// foro centrale + testo in rilievo + QR). "Genera anteprima" ->
// POST /api/fdm/coaster/preview (200 {stl_b64, ...} o 422 col motivo);
// "Avvia job" -> POST /api/fdm/coaster/job (202 draft) e poi lo stesso
// polling del flusso FDM (useFdmPolling) fino a ready/error.

// Checklist prima di stampare: stesse voci del flusso FDM (chiavi i18n
// esistenti, duplicate qui per non accoppiare il componente a FdmPage).
const FDM_CHECKLIST = [
  "Il piatto è pulito (niente polvere o ditate: si pulisce con alcol isopropilico) e libero da stampe precedenti.",
  "È caricato il filamento giusto (materiale e colore) e ce n'è abbastanza per tutta la stampa.",
  "Nulla ostacola i movimenti della testina e del piatto.",
  "Resto a guardare il primo strato: deve essere ben schiacciato e attaccato al piatto.",
];

// Icone dot-matrix opzionali accanto al testo (stesso set del biglietto,
// modulo card_icons dell'engine): valore = nome icona, vuoto = nessuna.
const COASTER_ICONS: { value: string; label: string }[] = [
  { value: "telefono", label: "Telefono" },
  { value: "email", label: "Email" },
  { value: "casa", label: "Casa" },
  { value: "palazzo", label: "Palazzo" },
  { value: "globo", label: "Globo" },
  { value: "stella", label: "Stella" },
  { value: "posizione", label: "Posizione" },
];

export default function CoasterGenerator() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [engineError, setEngineError] = useState("");

  // Testo e QR/URL come testo; misure come testo col default nel campo:
  // campo vuoto o non numerico = default dell'engine (diametro 50, spessore
  // 3, foro 6, rilievo 1, carattere 5). Il foro 0 = disco pieno (senza foro).
  const [text, setText] = useState("");
  const [qr, setQr] = useState("");
  const [diameter, setDiameter] = useState("50.0");
  const [thickness, setThickness] = useState("3.0");
  const [hole, setHole] = useState("6.0");
  const [emboss, setEmboss] = useState("1.0");
  const [font, setFont] = useState("5.0");
  // Posizione del foro: offset in mm del centro foro dal centro del disco
  // (0,0 = foro centrato, default dell'engine).
  const [holeX, setHoleX] = useState("0");
  const [holeY, setHoleY] = useState("0");
  // Forma/posizione del testo e grafiche opzionali (engine coaster3d,
  // 2026-11-07): il quadrato usa il lato invece del diametro; icona =
  // glifo dot-matrix; logo = PNG stampato in rilievo in una zona quadrata.
  const [shape, setShape] = useState<"tondo" | "quadrato">("tondo");
  const [side, setSide] = useState("50.0");
  const [textPos, setTextPos] = useState<"lato" | "sopra" | "sotto">("lato");
  const [icona, setIcona] = useState("");
  const [logoB64, setLogoB64] = useState("");
  const [logoSize, setLogoSize] = useState("15.0");
  // Campi colore/modo (engine PreviewColorIn): rilievo (default) = STL
  // completa, piano = solo la base piatta (altezza ridotta); colore = 3MF
  // a 2 colori (rilievo) o PNG del disegno piatto (piano).
  const [mode, setMode] = useState<"rilievo" | "piano">("rilievo");
  const [color, setColor] = useState(false);
  const [baseColor, setBaseColor] = useState("#e0e0e0");
  const [featureColor, setFeatureColor] = useState("#111111");

  const [preview, setPreview] = useState<CoasterPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");

  const [job, setJob] = useState<FdmJob | null>(null);
  const [jobGcode, setJobGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobError, setJobError] = useState("");
  const { poll, elapsed, resetElapsed } = useFdmPolling();

  // Guardia unmount: blocca gli update di stato dopo l'abbandono della pagina.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // Macchine FDM: stessa selezione di FdmPage (filtro client-side per
  // process "fdm" su GET /api/machines, che restituisce tutte le macchine).
  useEffect(() => {
    api
      .machines()
      .then((m) => {
        const fdm = m.filter((x) => x.process === "fdm") as FdmMachine[];
        if (!alive.current) return;
        setMachines(fdm);
        setMachineId((cur) => cur || fdm[0]?.id || "");
      })
      .catch(() => {
        if (!alive.current) return;
        setEngineError(t("Engine non raggiungibile: avvia `python -m uvicorn app.main:app`."));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Parametri per l'engine: i campi testo vuoti restano assenti e le misure
  // vuote o non numeriche lasciano i default dell'engine. Senza testo non
  // c'è nulla da generare (niente anteprima).
  const params = useMemo<CoasterParams | null>(() => {
    const textT = text.trim();
    if (!textT) return null;
    const num = (s: string): number | undefined => {
      const n = Number.parseFloat(s.replace(",", "."));
      return Number.isFinite(n) ? n : undefined;
    };
    return {
      text: textT,
      ...(qr.trim() ? { qr: qr.trim() } : {}),
      diameter: num(diameter),
      thickness: num(thickness),
      hole: num(hole),
      emboss: num(emboss),
      font: num(font),
      hole_x_mm: num(holeX),
      hole_y_mm: num(holeY),
      shape,
      side: shape === "quadrato" ? num(side) : undefined,
      text_pos: textPos,
      ...(icona !== "" ? { icona } : {}),
      ...(logoB64 !== "" ? { logo_b64: logoB64, logo_size: num(logoSize) } : {}),
    };
  }, [text, qr, diameter, thickness, hole, emboss, font, holeX, holeY, shape, side, textPos, icona, logoB64, logoSize]);

  async function generatePreview() {
    if (!params) return;
    setPreviewBusy(true);
    setPreviewError("");
    try {
      const pc: FdmPreviewColor = {
        mode,
        ...(color
          ? { color: true, base_color: baseColor, feature_color: featureColor }
          : { color: false }),
      };
      const r = await api.coasterPreview({ ...params, ...pc });
      if (!alive.current) return;
      setPreview(r);
    } catch (e) {
      if (!alive.current) return;
      setPreview(null);
      setPreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setPreviewBusy(false);
    }
  }

  // 202 draft + worker in background (stesso contratto di POST
  // /api/fdm/jobs): si polla fino a ready/error col polling condiviso.
  async function startJob() {
    if (!params || !machineId) return;
    setJobBusy(true);
    setJobError("");
    setJob(null);
    setJobGcode("");
    setShowGcode(false);
    resetElapsed();
    try {
      const j = await api.coasterJob(params, machineId);
      if (!alive.current) return;
      setJob(j);
      await poll(j.id, {
        onTimeout: () => setJobError(t("Timeout nello slicing (lavorazione non completata).")),
        onError: (message) => setJobError(message),
        onDone: async (jd) => {
          if (!alive.current) return;
          setJob(jd);
          if (jd.status === "ready") {
            const gc = await api.fdmGcode(jd.id);
            if (!alive.current) return;
            setJobGcode(gc);
          } else {
            setJobError(jd.error ?? t("La generazione del job è fallita."));
          }
        },
      });
    } catch (e) {
      if (!alive.current) return;
      setJobError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setJobBusy(false);
    }
  }

  // Logo PNG: si legge come data URL e si passa all'engine in base64 puro.
  function onLogoFile(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (!alive.current) return;
      const dataUrl = String(reader.result ?? "");
      const comma = dataUrl.indexOf(",");
      if (comma >= 0) setLogoB64(dataUrl.slice(comma + 1));
    };
    reader.readAsDataURL(f);
  }

  const machine = machines.find((m) => m.id === machineId);
  const ready = params !== null && machineId !== "";
  const stlUrl = preview ? "data:application/octet-stream;base64," + preview.stl_b64 : "";
  // Nome file 3MF/PNG: stesso stem della STL con estensione .3mf/.png.
  const colorStem = preview ? preview.filename.replace(/\.stl$/i, "") : "";

  return (
    <>
      {engineError && (
        <div className="status-err">
          {engineError}
          <div className="small">{t("Verifica che l'engine sia in esecuzione sul PC, poi riprova.")}</div>
        </div>
      )}
      {machines.length === 0 && !engineError && (
        <div className="status-warn">{t("Nessuna stampante FDM disponibile: aggiungi un profilo FDM in Profili.")}</div>
      )}

      <div className="grid2">
        <div className="panel">
          <h3>{t("Generatore portachiavi 3D")}</h3>
          <p className="muted">
            {t("Inserisci il testo e, se vuoi, un QR/URL: l'engine genera il portachiavi in codice (disco con foro + testo in rilievo + QR). I campi vuoti usano il valore di default.")}
          </p>

          <label>
            {t("Testo")}
            <input type="text" value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          <label>
            {t("QR / URL")}
            <input type="text" value={qr} onChange={(e) => setQr(e.target.value)} />
          </label>
          <div className="muted">
            {t("Il contenuto del QR sul portachiavi: un URL, un testo o un codice (facoltativo).")}
          </div>

          <div className="guided-row">
            <label>
              {t("Diametro (mm)")}
              <input type="number" min={1} step={0.5} value={diameter} onChange={(e) => setDiameter(e.target.value)} />
            </label>
            <label>
              {t("Spessore (mm)")}
              <input type="number" min={0.5} step={0.5} value={thickness} onChange={(e) => setThickness(e.target.value)} />
            </label>
          </div>
          <div className="guided-row">
            <label>
              {t("Foro (mm)")}
              <input type="number" min={0} step={0.5} value={hole} onChange={(e) => setHole(e.target.value)} />
            </label>
            <label>
              {t("Rilievo (mm)")}
              <input type="number" min={0.2} step={0.2} value={emboss} onChange={(e) => setEmboss(e.target.value)} />
            </label>
            <label>
              {t("Carattere (mm)")}
              <input type="number" min={2} step={0.5} value={font} onChange={(e) => setFont(e.target.value)} />
            </label>
          </div>
          <div className="guided-row">
            <label>
              {t("Foro X (mm)")}
              <input type="number" step={1} value={holeX} onChange={(e) => setHoleX(e.target.value)} />
            </label>
            <label>
              {t("Foro Y (mm)")}
              <input type="number" step={1} value={holeY} onChange={(e) => setHoleY(e.target.value)} />
            </label>
          </div>
          <div className="muted">
            {t("0,0 = foro al centro. Con testo o QR al centro sposta il foro sul bordo: per diametro 80 usa ad esempio Y = -35.")}
          </div>
          <div className="muted">
            {t("Default: diametro 50, spessore 3, foro 6, rilievo 1, carattere 5. Il foro a 0 lascia il disco pieno (senza foro).")}
          </div>
          <div className="muted">
            {t("Il testo in rilievo supporta A-Z, 0-9 e i segni spazio, . , - ( ) / @ & + ; : ! ? ' (niente accenti): l'engine riporta il carattere in causa.")}
          </div>
          <div className="guided-row">
            <label>
              {t("Forma")}
              <select value={shape} onChange={(e) => setShape(e.target.value as "tondo" | "quadrato")}>
                <option value="tondo">{t("Tondo")}</option>
                <option value="quadrato">{t("Quadrato")}</option>
              </select>
            </label>
            <label style={shape === "quadrato" ? undefined : { opacity: 0.55 }}>
              {t("Lato (mm)")}
              <input
                type="number"
                min={20}
                max={150}
                step={1}
                value={side}
                disabled={shape !== "quadrato"}
                onChange={(e) => setSide(e.target.value)}
              />
            </label>
            <label>
              {t("Posizione del testo")}
              <select value={textPos} onChange={(e) => setTextPos(e.target.value as "lato" | "sopra" | "sotto")}>
                <option value="lato">{t("Lato")}</option>
                <option value="sopra">{t("Sopra")}</option>
                <option value="sotto">{t("Sotto")}</option>
              </select>
            </label>
          </div>
          {shape === "quadrato" && (
            <div className="muted">{t("Col quadrato il diametro viene ignorato: conta il lato.")}</div>
          )}
          <div className="guided-row">
            <label>
              {t("Icona")}
              <select value={icona} onChange={(e) => setIcona(e.target.value)}>
                <option value="">{t("Nessuna")}</option>
                {COASTER_ICONS.map((ic) => (
                  <option key={ic.value} value={ic.value}>
                    {t(ic.label)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("Logo (PNG)")}
              <input type="file" accept=".png" onChange={(e) => onLogoFile(e)} />
            </label>
          </div>
          {icona !== "" && (
            <div className="muted">
              {t("Icona: glifo dot-matrix stampato in rilievo accanto al testo (lo stesso set del biglietto).")}
            </div>
          )}
          {logoB64 !== "" && (
            <div>
              <div className="guided-row" style={{ alignItems: "center" }}>
                <img
                  src={"data:image/png;base64," + logoB64}
                  alt={t("Logo")}
                  style={{ width: 56, height: 56, objectFit: "contain", border: "1px solid var(--border)", borderRadius: 6 }}
                />
                <button className="btn btn-ghost" onClick={() => setLogoB64("")}>
                  {t("Rimuovi")}
                </button>
              </div>
              <label>
                {t("Dimensione logo (mm)")}
                <input
                  type="number"
                  min={2}
                  max={40}
                  step={0.5}
                  value={logoSize}
                  onChange={(e) => setLogoSize(e.target.value)}
                />
              </label>
              <div className="muted">
                {t("Logo: PNG stampato in rilievo in una zona quadrata di lato indicato (2..40 mm, default 15).")}
              </div>
            </div>
          )}


          <div className="guided-row">
            <label>
              {t("Modalità")}
              <select
                value={mode}
                onChange={(e) => setMode(e.target.value as "rilievo" | "piano")}
              >
                <option value="rilievo">{t("Rilievo")}</option>
                <option value="piano">{t("Piano")}</option>
              </select>
            </label>
            <label>
              {t("Colore")}
              <select
                value={color ? "si" : "no"}
                onChange={(e) => setColor(e.target.value === "si")}
              >
                <option value="no">{t("No")}</option>
                <option value="si">{t("Sì")}</option>
              </select>
            </label>
          </div>
          {color && (
            <div className="guided-row">
              <label>
                {t("Colore base")}
                <input type="color" value={baseColor} onChange={(e) => setBaseColor(e.target.value)} />
              </label>
              <label>
                {t("Colore QR / testo")}
                <input type="color" value={featureColor} onChange={(e) => setFeatureColor(e.target.value)} />
              </label>
            </div>
          )}
          <div className="muted">
            {t("Modalità piano = solo la base piatta (senza rilievo): la STL resta piatta e l'altezza si riduce.")}
          </div>
          <button className="btn btn-primary" onClick={() => void generatePreview()} disabled={!ready || previewBusy}>
            {previewBusy ? t("Calcolo dell'anteprima…") : t("Genera anteprima")}
          </button>
          {previewError && (
            <div className="status-err">
              {previewError}
              <div className="small">{t("Verifica il testo e le misure: i campi vuoti o non numerici usano i default dell'engine.")}</div>
            </div>
          )}
        </div>

        <div className="panel" style={{ background: "var(--panel-2)" }}>
          <h3>{t("Anteprima")}</h3>
          {preview ? (
            <div>
              {preview.base_stl_b64 && preview.features_stl_b64 ? (
                <>
                  <StlPreview
                    stlB64={preview.stl_b64}
                    parts={[
                      { stlB64: preview.base_stl_b64, colorHex: baseColor },
                      { stlB64: preview.features_stl_b64, colorHex: featureColor },
                    ]}
                  />
                  <div className="muted">
                    {t("Anteprima a 2 colori: la base e il rilievo (QR/testo) sono mostrati con i due colori scelti (stessa suddivisione del 3MF).")}
                  </div>
                </>
              ) : (
                <StlPreview stlB64={preview.stl_b64} />
              )}
              <div className="muted">
                {t("Pezzo {{w}} × {{d}} × {{h}} mm", {
                  w: preview.width_mm,
                  d: preview.depth_mm,
                  h: preview.height_mm,
                })}
              </div>
              <a className="btn btn-secondary" href={stlUrl} download={preview.filename}>
                {t("Scarica la STL ({{name}})", { name: preview.filename })}
              </a>
              {preview.color_3mf_b64 && (
                <div>
                  <a
                    className="btn btn-secondary"
                    href={"data:application/octet-stream;base64," + preview.color_3mf_b64}
                    download={colorStem + ".3mf"}
                  >
                    {t("Scarica 3MF a colori ({{name}})", { name: colorStem + ".3mf" })}
                  </a>
                  <div className="muted">
                    {t("Il 3MF si stampa in 2 colori con FDM multicolore (2 filamenti: base + QR/testo).")}
                  </div>
                </div>
              )}
              {preview.png_b64 && (
                <div>
                  <img
                    src={"data:image/png;base64," + preview.png_b64}
                    alt={preview.filename}
                    style={{ maxWidth: "100%", border: "1px solid var(--border)", borderRadius: 8 }}
                  />
                  <a
                    className="btn btn-secondary"
                    href={"data:image/png;base64," + preview.png_b64}
                    download={colorStem + ".png"}
                  >
                    {t("Scarica PNG ({{name}})", { name: colorStem + ".png" })}
                  </a>
                  <div className="muted">
                    {t("Il PNG è il disegno piatto a colori (base + QR/testo) per la stampa in 2D.")}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="empty">
              <div className="empty-title">{t("Nessuna anteprima")}</div>
              <div className="empty-sub">{t("Imposta il testo e premi \"Genera anteprima\" per vedere le dimensioni e scaricare la STL.")}</div>
            </div>
          )}
          {previewError && (
            <div className="status-err">
              {previewError}
              <div className="small">{t("Verifica il testo e le misure: i campi vuoti o non numerici usano i default dell'engine.")}</div>
            </div>
          )}
        </div>
      </div>

      <div className="panel">
        <label>
          {t("Macchina (FDM)")}
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            {machines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        {machine && (
          <div className="muted">
            {t("Bed {{x}}×{{y}}×{{z}} mm · nozzle {{nozzle}} mm · slicer: {{slicer}}", {
              x: machine.bed.x,
              y: machine.bed.y,
              z: machine.bed.z,
              nozzle: machine.nozzle?.diameter ?? "?",
              slicer: machine.slicer?.executable ?? "OrcaSlicer",
            })}
          </div>
        )}
        <button className="btn btn-secondary" onClick={() => void startJob()} disabled={!ready || jobBusy}>
          {jobBusy ? t("Sto sliceando… ({{s}}s)", { s: elapsed }) : t("Avvia job")}
        </button>
        {!ready && <span className="muted"> {t("Imposta il testo e scegli una stampante.")}</span>}
        {jobError && (
          <div className="status-err">
            {jobError}
            <div className="small">{t("Verifica i parametri e la macchina, poi riprova.")}</div>
          </div>
        )}
      </div>

      {job && (
        <div className="panel">
          <h3>
            {t("Job")} <span className="muted">{t(" · stato {{status}}", { status: job.status })}</span>
          </h3>
          <div className="muted">
            {t("Id job: {{id}}", { id: job.id })} · {machine?.name ?? job.machine_id}
          </div>
          {job.status === "ready" && jobGcode && (
            <div className="status-ok">
              {t("G-code pronto: {{n}} righe", { n: jobGcode.split("\n").length })}
            </div>
          )}
        </div>
      )}

      {job && job.status === "ready" && jobGcode && (
        <>
          <RunPanel
            process="fdm"
            machineId={job.machine_id}
            jobId={job.id}
            gcode={jobGcode}
            filename={baseName(job.name) + ".gcode"}
            checklist={FDM_CHECKLIST.map((s) => t(s))}
          />
          <div className="panel">
            <button className="btn btn-ghost" onClick={() => setShowGcode((v) => !v)}>
              {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
            </button>
            {showGcode && <pre className="gcode">{jobGcode}</pre>}
          </div>
        </>
      )}
    </>
  );
}
