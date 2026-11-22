import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type BumpParams, type BumpPreview } from "../../api/client";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";

// Bump mesh (fdm/bumpmesh, 2026-11-06): da una mesh STL (ASCII o binario) o
// OBJ l'engine sposta ogni vertice lungo la propria normale di un'altezza
// data (displacement) secondo una texture periodica (griglia/scacchi/punti)
// e una proiezione (planar XY / triplanar) e restituisce una nuova STL ASCII
// in rilievo. Strumento generatore/preview: NON crea job (l'utente scarica
// l'STL e, se vuole un job macchina, la importa col flusso esistente di
// import). "Applica texture" -> POST /api/fdm/bump/preview (multipart: campo
// "file" + campi form texture/height/scale/projection, tutti opzionali col
// default dell'engine) -> 200 {stl_b64, vertices, triangles, filename}, 413
// se troppo grande, 422 col motivo in {detail} (file assente/vuoto o non
// valido, texture/projection non ammesse, height/scale <= 0, mesh vuota).
// La STL si scarica (data: URL) e, se si vuole un job macchina, si importa
// dalla pagina Importa.

// Numero da campo testo (virgola italiana ok): vuoto o non numerico ->
// undefined, l'engine applica il suo default.
function num(s: string): number | undefined {
  const n = Number.parseFloat(s.replace(",", "."));
  return Number.isFinite(n) ? n : undefined;
}

export default function BumpGenerator() {
  const { t } = useTranslation();

  // Parametri come testo col default dell'engine nel campo (texture griglia,
  // altezza 1.0 mm, scala 0.02, proiezione triplanar); i campi vuoti o non
  // numerici restano assenti e l'engine applica i suoi default.
  const [file, setFile] = useState<File | null>(null);
  const [texture, setTexture] = useState<"griglia" | "scacchi" | "punti">("griglia");
  const [height, setHeight] = useState("0.6");
  // Grandezza del motivo in mm (l'engine vuole la scala = 1/grandezza).
  const [patternMm, setPatternMm] = useState("5");
  const [projection, setProjection] = useState<"planar" | "triplanar">("triplanar");

  const [preview, setPreview] = useState<BumpPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Guardia unmount: blocca gli update di stato dopo l'abbandono della pagina.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // Parametri per l'engine: i campi vuoti o non numerici restano assenti.
  const params = useMemo<BumpParams>(
    () => ({
      texture,
      height: num(height),
      scale: (() => {
        const p = num(patternMm);
        return p && p > 0 ? 1 / p : undefined;
      })(),
      projection,
    }),
    [texture, height, patternMm, projection],
  );

  async function applyTexture() {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const r = await api.bumpPreview(file, params);
      if (!alive.current) return;
      setPreview(r);
    } catch (e) {
      // 422 con motivo in {detail}: parseError lo trasforma nel messaggio
      // dell'Error, mostrato cosi' com'e' in .error.
      if (!alive.current) return;
      setPreview(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  // data: URL per il download (STL ASCII in base64 dall'engine).
  const stlUrl = preview ? "data:application/octet-stream;base64," + preview.stl_b64 : "";

  return (
    <>
      <div className="panel">
        <h3>{t("Generatore texture in rilievo (bump mesh)")}</h3>
        <p className="muted">
          {t("Carica un modello STL o OBJ e scegli la texture: OrcaForge aggiunge il rilievo sulla superficie e ti dà la nuova STL da scaricare.")}
        </p>

        <label>
          {t("Modello (STL ASCII/binario o OBJ)")}
          <input
            type="file"
            accept=".stl,.obj"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setPreview(null);
              setError("");
            }}
          />
        </label>
        {file && <div className="muted">{file.name}</div>}

        <div className="guided-row">
          <label>
            {t("Texture")}
            <select value={texture} onChange={(e) => setTexture(e.target.value as "griglia" | "scacchi" | "punti")}>
              <option value="griglia">{t("Griglia (nervature)")}</option>
              <option value="scacchi">{t("Scacchiera")}</option>
              <option value="punti">{t("Punti")}</option>
            </select>
          </label>
          <label>
            {t("Profondità del rilievo (mm)")}
            <select value={height} onChange={(e) => setHeight(e.target.value)}>
              <option value="0.3">{t("Leggero · 0,3 mm")}</option>
              <option value="0.6">{t("Medio · 0,6 mm")}</option>
              <option value="1.0">{t("Marcato · 1 mm")}</option>
            </select>
          </label>
          <label>
            {t("Grandezza del motivo (mm)")}
            <select value={patternMm} onChange={(e) => setPatternMm(e.target.value)}>
              <option value="2">{t("Fine · 2 mm")}</option>
              <option value="5">{t("Medio · 5 mm")}</option>
              <option value="10">{t("Grande · 10 mm")}</option>
            </select>
          </label>
        </div>
        <label>
          {t("Dove applicarla")}
          <select value={projection} onChange={(e) => setProjection(e.target.value as "planar" | "triplanar")}>
            <option value="triplanar">{t("Su tutti i lati (consigliato)")}</option>
            <option value="planar">{t("Vista dall'alto (sopra e sotto)")}</option>
          </select>
        </label>
        <div className="muted small">
          {t("Il rilievo si sposta di qualche decimo di mm sulla superficie: le misure del pezzo crescono un poco. Con un motivo fine il file diventa più pesante e serve un po' più di tempo.")}
        </div>

        <button className="btn btn-primary" type="button" onClick={() => void applyTexture()} disabled={busy || !file}>
          {busy ? t("Applicazione in corso…") : t("Applica texture")}
        </button>
        {error && (
          <div className="status-err">
            {error}
            <div className="small">{t("Se l'errore si ripete, riavvia OrcaForge e riprova.")}</div>
          </div>
        )}
      </div>

      <div className="panel">
        <h3>{t("Risultato")}</h3>
        {preview ? (
          <div>
            <StlPreview stlB64={preview.stl_b64} />
            <div className="status-ok">
              {t("{{n}} vertici · {{m}} triangoli", { n: preview.vertices, m: preview.triangles })}
            </div>
            <a className="btn btn-secondary" href={stlUrl} download={preview.filename}>
              {t("Scarica la STL ({{name}})", { name: preview.filename })}
            </a>
          </div>
        ) : (
          <div className="empty">
            <div className="empty-title">{t("Nessuna texture applicata")}</div>
            <div className="empty-sub">{t("Carica un modello e premi \"Applica texture\" per vedere le statistiche e il download.")}</div>
          </div>
        )}
        {error && (
          <div className="status-err">
            {error}
            <div className="small">{t("Se l'errore si ripete, riavvia OrcaForge e riprova.")}</div>
          </div>
        )}
      </div>

      <GeneratorPrint
        ready={preview !== null}
        notReadyHint={t("Prima carica un modello e premi «Applica texture».")}
        colors={null}
        createJob={(machineId, fp) => {
          const bin = atob(preview!.stl_b64);
          const bytes = new Uint8Array(bin.length);
          for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
          return api.createFdmJob(new File([bytes], preview!.filename), machineId, undefined, undefined, fp ? { filament: fp } : undefined);
        }}
      />
    </>
  );
}
