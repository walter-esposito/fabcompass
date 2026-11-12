import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, type CardLine, type CardParams, type CardPreview, type FdmPreviewColor } from "../../api/client";
import { RunPanel, baseName } from "../../components/Guided";
import type { FdmJob, FdmMachine } from "./types";
import { useFdmPolling } from "./useFdmPolling";
import StlPreview from "./StlPreview";

// Generatore biglietto da visita 3D (FDM): da nome, ruolo e (opzionale)
// QR/URL l'engine (modulo card3d + segno) genera l'STL in codice (piastra
// base + testo a matrice 5x7 in rilievo + QR). "Genera anteprima" ->
// POST /api/fdm/card/preview (200 {stl_b64, ...} o 422 col motivo);
// "Avvia job" -> POST /api/fdm/card/job (202 draft) e poi lo stesso
// polling del flusso FDM (useFdmPolling) fino a ready/error.

// Checklist prima di stampare: stesse voci del flusso FDM (chiavi i18n
// esistenti, duplicate qui per non accoppiare il componente a FdmPage).
const FDM_CHECKLIST = [
  "Il piatto è pulito (niente polvere o ditate: si pulisce con alcol isopropilico) e libero da stampe precedenti.",
  "È caricato il filamento giusto (materiale e colore) e ce n'è abbastanza per tutta la stampa.",
  "Nulla ostacola i movimenti della testina e del piatto.",
  "Resto a guardare il primo strato: deve essere ben schiacciato e attaccato al piatto.",
];

// Dimensioni disponibili delle righe aggiuntive (mm): 2..10 in passi di
// 0.5 (l'engine ammette 1.5..10).
const LINE_SIZES = [2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 9.5, 10];

// Icone dot-matrix per riga (engine card_icons.py): 7 nomi; default
// "Nessuna" = icon assente (omessa nel payload).
const LINE_ICONS: { value: string; label: string }[] = [
  { value: "telefono", label: "Telefono" },
  { value: "email", label: "Email" },
  { value: "casa", label: "Casa" },
  { value: "palazzo", label: "Palazzo" },
  { value: "globo", label: "Globo" },
  { value: "stella", label: "Stella" },
  { value: "posizione", label: "Posizione" },
];
// Allineamento riga (engine): default "Centro" = allineamento omesso.
const LINE_ALIGNS: { value: string; label: string }[] = [
  { value: "sinistra", label: "Sinistra" },
  { value: "destra", label: "Destra" },
];

export default function CardGenerator() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [engineError, setEngineError] = useState("");

  // Nome, ruolo e QR/URL come testo; misure come testo col default nel
  // campo: campo vuoto o non numerico = default dell'engine (85.6, 54.0,
  // 2.0, 1.0, 6.0).
  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [qr, setQr] = useState("");
  const [width, setWidth] = useState("85.6");
  const [height, setHeight] = useState("54.0");
  const [base, setBase] = useState("2.0");
  const [emboss, setEmboss] = useState("1.0");
  const [font, setFont] = useState("6.0");
  const [charSpacing, setCharSpacing] = useState("1.0");
  // Righe aggiuntive facoltative (max 4): testo + dimensione (mm, default
  // 4); solo le righe con testo non vuoto sono inviate all'engine come
  // "lines". Icona facoltativa: PNG o SVG in base64 puro (senza prefisso data:)
  // stampato in rilievo in una zona di 14 mm sul lato sinistro.
  const [lines, setLines] = useState([
    { text: "", size: "4", icon: "", align: "" },
    { text: "", size: "4", icon: "", align: "" },
    { text: "", size: "4", icon: "", align: "" },
    { text: "", size: "4", icon: "", align: "" },
  ]);
  const [iconB64, setIconB64] = useState("");
  const [iconPreviewUrl, setIconPreviewUrl] = useState("");
  // Campi colore/modo (engine PreviewColorIn): rilievo (default) = STL
  // completa, piano = solo la base piatta (altezza ridotta); colore = 3MF
  // a 2 colori (rilievo) o PNG del disegno piatto (piano).
  const [mode, setMode] = useState<"rilievo" | "piano">("rilievo");
  const [color, setColor] = useState(false);
  const [baseColor, setBaseColor] = useState("#e0e0e0");
  const [featureColor, setFeatureColor] = useState("#111111");

  const [preview, setPreview] = useState<CardPreview | null>(null);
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
  // vuote o non numeriche lasciano i default dell'engine. Senza nome, ruolo
  // o QR non c'è nulla da generare (niente anteprima).
  const params = useMemo<CardParams | null>(() => {
    const nameT = name.trim();
    const roleT = role.trim();
    const qrT = qr.trim();
    // Righe aggiuntive: solo quelle con testo non vuoto e dimensione
    // valida (campo vuoto o non numerico = esclusa).
    const cardLines: CardLine[] = [];
    for (const l of lines) {
      const lineText = l.text.trim();
      const lineSize = Number.parseFloat(l.size.replace(",", "."));
      if (lineText !== "" && Number.isFinite(lineSize)) {
        cardLines.push({
          text: lineText,
          size_mm: lineSize,
          ...(l.icon !== "" ? { icon: l.icon } : {}),
          ...(l.align !== "" ? { align: l.align } : {}),
        });
      }
    }
    if (!nameT && !roleT && !qrT && iconB64 === "" && cardLines.length === 0)
      return null;
    const num = (s: string): number | undefined => {
      const n = Number.parseFloat(s.replace(",", "."));
      return Number.isFinite(n) ? n : undefined;
    };
    return {
      ...(nameT ? { name: nameT } : {}),
      ...(roleT ? { role: roleT } : {}),
      ...(qrT ? { qr: qrT } : {}),
      width: num(width),
      height: num(height),
      base: num(base),
      emboss: num(emboss),
      font: num(font),
      char_spacing: num(charSpacing),
      ...(cardLines.length > 0 ? { lines: cardLines } : {}),
      ...(iconB64 !== "" ? { icon_b64: iconB64 } : {}),
    };
  }, [name, role, qr, width, height, base, emboss, font, charSpacing, lines, iconB64]);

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
      const r = await api.cardPreview({ ...params, ...pc });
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
      const j = await api.cardJob(params, machineId);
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

  function setLine(i: number, patch: { text?: string; size?: string; icon?: string; align?: string }) {
    setLines((cur) => cur.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  }

  // Icona PNG/SVG: PNG via FileReader in data URL e rimozione del prefisso "data:..."
  // (l'engine attende il base64 puro); SVG letto come testo in base64 puro
  // (stesso contratto API). field resettato per poter ricaricare lo stesso file.
  async function onIconFile(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    if (f.name.toLowerCase().endsWith(".svg")) {
      const text = await f.text();
      if (!alive.current) return;
      const b64 = btoa(unescape(encodeURIComponent(text)));
      setIconB64(b64);
      setIconPreviewUrl("data:image/svg+xml;base64," + b64);
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const s = String(reader.result ?? "");
      const comma = s.indexOf(",");
      if (!alive.current) return;
      setIconB64(comma >= 0 ? s.slice(comma + 1) : s);
      setIconPreviewUrl(s);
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
      {engineError && <div className="status-err">{engineError}</div>}
      {machines.length === 0 && !engineError && (
        <div className="status-warn">{t("Nessuna stampante FDM disponibile: aggiungi un profilo FDM in Profili.")}</div>
      )}

      <div className="grid2">
        <div className="panel">
          <h3>{t("Generatore biglietto da visita 3D")}</h3>
          <p className="muted">
            {t("Inserisci nome e ruolo e, se vuoi, un QR/URL: l'engine genera il biglietto in codice (piastra base + testo in rilievo + QR). I campi vuoti usano il valore di default.")}
          </p>

          <label>
            {t("Nome")}
            <input type="text" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            {t("Ruolo")}
            <input type="text" value={role} onChange={(e) => setRole(e.target.value)} />
          </label>
          <label>
            {t("QR / URL")}
            <input type="text" value={qr} onChange={(e) => setQr(e.target.value)} />
          </label>
          <div className="muted">
            {t("Il contenuto del QR sul biglietto: un URL, un testo o un codice (facoltativo).")}
          </div>

          {lines.map((l, i) => (
            <div className="guided-row" key={i}>
              <label>
                {t("Riga {{n}}", { n: i + 1 })}
                <input type="text" value={l.text} onChange={(e) => setLine(i, { text: e.target.value })} />
              </label>
              <label>
                {t("Dimensione (mm)")}
                <select value={l.size} onChange={(e) => setLine(i, { size: e.target.value })}>
                  {LINE_SIZES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("Icona")}
                <select value={l.icon} onChange={(e) => setLine(i, { icon: e.target.value })}>
                  <option value="">{t("Nessuna")}</option>
                  {LINE_ICONS.map((ic) => (
                    <option key={ic.value} value={ic.value}>
                      {t(ic.label)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("Allineamento")}
                <select value={l.align} onChange={(e) => setLine(i, { align: e.target.value })}>
                  <option value="">{t("Centro")}</option>
                  {LINE_ALIGNS.map((a) => (
                    <option key={a.value} value={a.value}>
                      {t(a.label)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          ))}
          <label>
            {t("Icona (PNG o SVG)")}
            <input type="file" accept=".png,.svg" onChange={(e) => void onIconFile(e)} />
          </label>
          {iconPreviewUrl !== "" && (
            <div className="guided-row">
              <img
                src={iconPreviewUrl}
                alt={t("Icona (PNG o SVG)")}
                style={{ width: 56, height: 56, objectFit: "contain", border: "1px solid var(--border)", borderRadius: "var(--radius)" }}
              />
              <button className="btn btn-ghost" type="button" onClick={() => { setIconB64(""); setIconPreviewUrl(""); }}>
                {t("Rimuovi")}
              </button>
            </div>
          )}
          <div className="muted">
            {t("Icona facoltativa: PNG o SVG, stampata in rilievo in una zona di 14 mm sul lato sinistro.")}
          </div>

          <div className="guided-row">
            <label>
              {t("Larghezza (mm)")}
              <input type="number" min={1} step={0.1} value={width} onChange={(e) => setWidth(e.target.value)} />
            </label>
            <label>
              {t("Altezza card (mm)")}
              <input type="number" min={1} step={0.1} value={height} onChange={(e) => setHeight(e.target.value)} />
            </label>
          </div>
          <div className="guided-row">
            <label>
              {t("Base (mm)")}
              <input type="number" min={0.5} step={0.5} value={base} onChange={(e) => setBase(e.target.value)} />
            </label>
            <label>
              {t("Rilievo (mm)")}
              <input type="number" min={0.2} step={0.2} value={emboss} onChange={(e) => setEmboss(e.target.value)} />
            </label>
            <label>
              {t("Carattere (mm)")}
              <input type="number" min={2} step={0.5} value={font} onChange={(e) => setFont(e.target.value)} />
            </label>
            <label>
              {t("Spaziatura caratteri (mm)")}
              <input type="number" min={0} max={5} step={0.1} value={charSpacing} onChange={(e) => setCharSpacing(e.target.value)} />
            </label>
          </div>
          <div className="muted">
            {t("Default: 85,6 × 54 mm (formato carta di credito), base 2, rilievo 1, carattere 6.")}
          </div>
          <div className="muted">
            {t("Il testo in rilievo supporta A-Z, 0-9 e i segni spazio, . , - ( ) / @ & + ; : ! ? ' (niente accenti): l'engine riporta il carattere in causa.")}
          </div>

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
          <button className="btn btn-primary" type="button" onClick={() => void generatePreview()} disabled={!ready || previewBusy}>
            {previewBusy ? t("Calcolo dell'anteprima…") : t("Genera anteprima")}
          </button>
          {previewError && (
            <div className="status-err">
              {previewError}
              <div className="small">{t("Verifica i campi compilati (caratteri e misure supportati dall'engine) e riprova.")}</div>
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
              <a href={stlUrl} download={preview.filename}>
                {t("Scarica la STL ({{name}})", { name: preview.filename })}
              </a>
              {preview.color_3mf_b64 && (
                <div>
                  <a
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
                    style={{ maxWidth: "100%", border: "1px solid var(--border)", borderRadius: "var(--radius)" }}
                  />
                  <a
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
              <div className="empty-sub">
                {t("Compila i campi e premi \"Genera anteprima\" per vedere le dimensioni e scaricare la STL.")}
              </div>
              <button className="btn btn-secondary" type="button" style={{ marginTop: 12 }} onClick={() => void generatePreview()} disabled={!ready || previewBusy}>
                {t("Genera anteprima")}
              </button>
            </div>
          )}
          {previewError && (
            <div className="status-err">
              {previewError}
              <div className="small">{t("Verifica i campi compilati (caratteri e misure supportati dall'engine) e riprova.")}</div>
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
        <button className="btn btn-secondary" type="button" onClick={() => void startJob()} disabled={!ready || jobBusy}>
          {jobBusy ? t("Sto sliceando… ({{s}}s)", { s: elapsed }) : t("Avvia job")}
        </button>
        {!ready && <span className="muted"> {t("Imposta il nome (o il QR) e scegli una stampante.")}</span>}
        {jobError && (
          <div className="status-err">
            {jobError}
            <div className="small">{t("Se l'errore persiste: verifica l'engine in esecuzione e la stampante selezionata, poi riprova.")}</div>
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
          {job.status === "ready" && jobGcode ? (
            <div className="status-ok">
              {t("G-code pronto: {{n}} righe", { n: jobGcode.split("\n").length })}
            </div>
          ) : job.status !== "error" && job.status !== "failed" ? (
            <div className="status-warn">
              {t("Lavorazione in corso ({{s}} s)…", { s: elapsed })}
            </div>
          ) : null}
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
            <button className="btn btn-ghost" type="button" onClick={() => setShowGcode((v) => !v)}>
              {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
            </button>
            {showGcode && <pre className="gcode">{jobGcode}</pre>}
          </div>
        </>
      )}
    </>
  );
}