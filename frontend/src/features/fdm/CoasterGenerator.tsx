import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, type FdmPreviewColor, type CoasterParams, type CoasterPreview } from "../../api/client";
import Wizard from "../../components/Wizard";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";
import LetteringChoice, { type Lettering } from "./LetteringChoice";
import QrHint from "./QrHint";
import FontChoice, { fontHint } from "./FontChoice";
import InkPreview from "./InkPreview";
import ImageAssist from "./ImageAssist";
import PlateOptions from "./PlateOptions";
import { useDeepText } from "../../components/deepLink";

// Generatore portachiavi/coaster 3D (FDM), flusso per principianti:
// 1) cosa scrivere (testo + QR facoltativo), 2) aspetto (forma, misura,
// foro, colori; il resto in "Impostazioni avanzate"), anteprima 3D che
// si aggiorna da sola, 3) "Stampalo" (GeneratorPrint, a 1 o 2 colori).
// Engine: POST /api/fdm/coaster/preview e /api/fdm/coaster/job; il foro
// e' in posizione automatica (hole_auto) finche' l'utente non sceglie
// "manuale".

// Icone dot-matrix opzionali accanto al testo (stesso set del biglietto).
const COASTER_ICONS: { value: string; label: string }[] = [
  { value: "telefono", label: "Telefono" },
  { value: "email", label: "Email" },
  { value: "casa", label: "Casa" },
  { value: "palazzo", label: "Palazzo" },
  { value: "globo", label: "Globo" },
  { value: "stella", label: "Stella" },
  { value: "posizione", label: "Posizione" },
];

// Misure pronte: chi inizia sceglie un uso, non un numero.
const SIZES: { value: string; label: string }[] = [
  { value: "40", label: "Piccolo · 40 mm (portachiavi)" },
  { value: "50", label: "Medio · 50 mm" },
  { value: "80", label: "Grande · 80 mm (con QR leggibile)" },
  { value: "100", label: "Sottobicchiere · 100 mm" },
];

const AUTO_PREVIEW_MS = 700;

export default function CoasterGenerator() {
  const { t } = useTranslation();
  const deepText = useDeepText();

  const [text, setText] = useState(deepText ?? "");
  const [qr, setQr] = useState("");
  const [shape, setShape] = useState<"tondo" | "quadrato">("tondo");
  const [size, setSize] = useState("50");
  const [withHole, setWithHole] = useState(true);
  const [holeAuto, setHoleAuto] = useState(true);
  const [twoColors, setTwoColors] = useState(false);
  const [baseColor, setBaseColor] = useState("#e0e0e0");
  const [featureColor, setFeatureColor] = useState("#111111");
  // Avanzate (default dell'engine nel campo).
  const [thickness, setThickness] = useState("3.0");
  const [hole, setHole] = useState("6.0");
  const [emboss, setEmboss] = useState("1.0");
  const [font, setFont] = useState("5.0");
  const [fontFace, setFontFace] = useState("classico");
  const [holeX, setHoleX] = useState("0");
  const [holeY, setHoleY] = useState("0");
  const [textPos, setTextPos] = useState<"lato" | "sopra" | "sotto">("lato");
  const [icona, setIcona] = useState("");
  const [logoB64, setLogoB64] = useState("");
  // loghi caricati: rimette da capo l'aiuto con l'IA (ImageAssist)
  const [logoUploads, setLogoUploads] = useState(0);
  const [logoSize, setLogoSize] = useState("15.0");
  const [flat, setFlat] = useState(false);
  // scritta/QR/logo grandi quanto il pezzo (default): misure calcolate
  const [fill, setFill] = useState(true);
  // Scritte in rilievo (sporgono) o a filo (dentro la base: superficie
  // liscia, i due colori affiancati sugli stessi strati; solo a 2 colori).
  const [lettering, setLettering] = useState<Lettering>("rilievo");
  const inlay = lettering === "filo";

  // Faccia sul piatto (pezzo capovolto) e copie sul piatto.
  const [faceDown, setFaceDown] = useState(false);
  const [copies, setCopies] = useState(1);

  function chooseLettering(v: Lettering) {
    setLettering(v);
    if (v === "filo") {
      setTwoColors(true);
      setFlat(false);
    } else setFaceDown(false);
  }
  function chooseColors(two: boolean) {
    setTwoColors(two);
    if (!two && inlay) setLettering("rilievo");
    if (!two) setFaceDown(false);
  }
  function chooseFaceDown(v: boolean) {
    setFaceDown(v);
    if (v) chooseLettering("filo");
  }

  const [preview, setPreview] = useState<CoasterPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // Con il QR il testo va sotto (sta meglio in un cerchio) se l'utente
  // non ha scelto altro.
  const effectiveTextPos = qr.trim() && textPos === "lato" ? "sotto" : textPos;

  const params = useMemo<CoasterParams | null>(() => {
    const textT = text.trim();
    if (!textT && !qr.trim() && logoB64 === "") return null;
    const num = (s: string): number | undefined => {
      const n = Number.parseFloat(s.replace(",", "."));
      return Number.isFinite(n) ? n : undefined;
    };
    const sz = num(size);
    return {
      text: textT,
      ...(qr.trim() ? { qr: qr.trim() } : {}),
      shape,
      ...(shape === "quadrato" ? { side: sz } : { diameter: sz }),
      thickness: num(thickness),
      hole: withHole ? num(hole) : 0,
      emboss: num(emboss),
      font: num(font),
      ...(fontFace !== "classico" ? { font_face: fontFace } : {}),
      ...(withHole && !holeAuto ? { hole_x_mm: num(holeX), hole_y_mm: num(holeY) } : {}),
      ...(withHole && holeAuto ? { hole_auto: true } : {}),
      text_pos: effectiveTextPos,
      ...(icona !== "" ? { icona } : {}),
      ...(logoB64 !== "" ? { logo_b64: logoB64, logo_size: num(logoSize) } : {}),
      ...(inlay ? { inlay: true } : {}),
      fill,
    };
  }, [text, qr, shape, size, thickness, hole, withHole, holeAuto, emboss, font, fontFace, holeX, holeY, effectiveTextPos, icona, logoB64, logoSize, inlay, fill]);

  const colorFields: FdmPreviewColor = useMemo(
    () => ({
      mode: flat ? "piano" : "rilievo",
      ...(twoColors && !flat
        ? { color: true, base_color: baseColor, feature_color: featureColor }
        : { color: false }),
      ...(faceDown && twoColors && !flat ? { face_down: true } : {}),
      ...(copies > 1 ? { copies } : {}),
    }),
    [flat, twoColors, baseColor, featureColor, faceDown, copies],
  );

  // Anteprima automatica (debounce): niente pulsante da ricordarsi.
  useEffect(() => {
    if (!params) {
      setPreview(null);
      setPreviewError("");
      return;
    }
    let cancelled = false;
    const h = window.setTimeout(async () => {
      setPreviewBusy(true);
      try {
        const r = await api.coasterPreview({ ...params, ...colorFields });
        if (cancelled || !alive.current) return;
        setPreview(r);
        setPreviewError("");
      } catch (e) {
        if (cancelled || !alive.current) return;
        setPreviewError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled && alive.current) setPreviewBusy(false);
      }
    }, AUTO_PREVIEW_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(h);
    };
  }, [params, colorFields]);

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
      setLogoUploads((n) => n + 1);
    };
    reader.readAsDataURL(f);
  }

  const sizes = preview?.sizes;
  const fmtMm = (v: number) => (Math.round(v * 10) / 10).toLocaleString("it-IT");
  const stlUrl = preview ? "data:application/octet-stream;base64," + preview.stl_b64 : "";
  const colorStem = preview ? preview.filename.replace(/\.stl$/i, "") : "";
  const ready = params !== null && !previewError;

  return (
    <Wizard
      steps={[
        {
          title: t("Cosa scrivere"),
          content: (
            <>
              <label>
                {t("Testo")}
                <input
                  type="text"
                  value={text}
                  placeholder={t("es. LUCA")}
                  maxLength={24}
                  onChange={(e) => setText(e.target.value)}
                />
              </label>
              <FontChoice value={fontFace} onChange={setFontFace} />
              <div className="muted small">
                {fontHint(fontFace, t)} {t("Più è corto, più è leggibile.")}{" "}
                {t("Puoi anche caricare un logo o un'immagine in «Impostazioni avanzate» (passo 2).")}
              </div>
              <label>
                {t("QR code (facoltativo)")}
                <input
                  type="text"
                  value={qr}
                  placeholder={t("es. un link: https://…")}
                  onChange={(e) => setQr(e.target.value)}
                />
              </label>
              <div className="muted small">
                {t("Il telefono lo legge inquadrandolo. Per un QR leggibile scegli la misura «Grande» e 2 colori: quadratini scuri su base chiara. Più il testo è corto, più i quadratini sono grandi.")}
              </div>
            </>
          ),
        },
        {
          title: t("Aspetto"),
          content: (
            <>
              <div className="guided-row">
                <label>
                  {t("Forma")}
                  <div className="seg">
                    <button type="button" className={shape === "tondo" ? "active" : ""} onClick={() => setShape("tondo")}>
                      {t("Tondo")}
                    </button>
                    <button type="button" className={shape === "quadrato" ? "active" : ""} onClick={() => setShape("quadrato")}>
                      {t("Quadrato")}
                    </button>
                  </div>
                </label>
                <label>
                  {t("Misura")}
                  <select value={size} onChange={(e) => setSize(e.target.value)}>
                    {SIZES.map((s) => (
                      <option key={s.value} value={s.value}>
                        {t(s.label)}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label>
                {t("Grandezza di scritta, QR e logo")}
                <div className="seg">
                  <button type="button" className={fill ? "active" : ""} onClick={() => setFill(true)}>
                    {t("Riempi il pezzo")}
                  </button>
                  <button type="button" className={!fill ? "active" : ""} onClick={() => setFill(false)}>
                    {t("Su misura")}
                  </button>
                </div>
              </label>
              {fill && sizes && (sizes.font || sizes.qr_cell || sizes.logo_size) ? (
                <div className="muted small">
                  {t("Calcolato per riempire il pezzo:")}{" "}
                  {[
                    sizes.font ? t("lettere alte {{h}} mm", { h: fmtMm(sizes.font * 1.4) }) : "",
                    sizes.qr_cell ? t("quadratini del QR da {{c}} mm", { c: fmtMm(sizes.qr_cell) }) : "",
                    sizes.logo_size ? t("logo da {{s}} mm", { s: fmtMm(sizes.logo_size) }) : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              ) : null}
              {!fill && (
                <div className="muted small">{t("Misure del carattere e del logo in «Impostazioni avanzate».")}</div>
              )}
              {sizes?.small_details && <div className="hint-warn">{sizes.small_details}</div>}
              <div className="guided-row">
                <label>
                  {t("Foro per l'anello")}
                  <div className="seg">
                    <button type="button" className={withHole ? "active" : ""} onClick={() => setWithHole(true)}>
                      {t("Sì")}
                    </button>
                    <button type="button" className={!withHole ? "active" : ""} onClick={() => setWithHole(false)}>
                      {t("No")}
                    </button>
                  </div>
                </label>
                <label>
                  {t("Colori")}
                  <div className="seg">
                    <button type="button" className={!twoColors ? "active" : ""} onClick={() => chooseColors(false)}>
                      {t("1 colore")}
                    </button>
                    <button type="button" className={twoColors ? "active" : ""} onClick={() => chooseColors(true)}>
                      {t("2 colori")}
                    </button>
                  </div>
                </label>
              </div>
              {withHole && holeAuto && (
                <div className="muted small">{t("Il foro viene messo da solo vicino al bordo, lontano dalle scritte.")}</div>
              )}
              <LetteringChoice
                lettering={lettering}
                onLettering={chooseLettering}
                emboss={emboss}
                onEmboss={setEmboss}
                twoColors={twoColors}
              />
              {twoColors && (
                <div className="guided-row">
                  <label>
                    {t("Colore base")}
                    <input type="color" value={baseColor} onChange={(e) => setBaseColor(e.target.value)} />
                  </label>
                  <label>
                    {t("Colore scritte e QR")}
                    <input type="color" value={featureColor} onChange={(e) => setFeatureColor(e.target.value)} />
                  </label>
                </div>
              )}
              {twoColors && (
                <div className="muted small">
                  {t("Serve una stampante multicolore (es. AMS, 4 testine) oppure un cambio filamento manuale all'altezza delle scritte.")}
                </div>
              )}
              <QrHint hasQr={qr.trim() !== ""} twoColors={twoColors && !flat} baseColor={baseColor} featureColor={featureColor} />
              <PlateOptions faceDown={faceDown} onFaceDown={chooseFaceDown} copies={copies} onCopies={setCopies} />

              <details className="gen-advanced">
                <summary>{t("Impostazioni avanzate")}</summary>
                <div className="guided-row">
                  <label>
                    {t("Spessore base (mm)")}
                    <input type="number" min={0.5} step={0.5} value={thickness} onChange={(e) => setThickness(e.target.value)} />
                  </label>
                  <label>
                    {t("Carattere (mm)")}
                    <input type="number" min={2} step={0.5} value={font} disabled={fill} title={fill ? t("Con «Riempi il pezzo» la misura la calcola l'app") : undefined} onChange={(e) => setFont(e.target.value)} />
                  </label>
                </div>
                <div className="guided-row">
                  <label>
                    {t("Misura personalizzata (mm)")}
                    <input type="number" min={20} max={200} step={1} value={size} onChange={(e) => setSize(e.target.value)} />
                  </label>
                  <label>
                    {t("Posizione del testo")}
                    <select value={textPos} onChange={(e) => setTextPos(e.target.value as "lato" | "sopra" | "sotto")}>
                      <option value="lato">{t("Accanto al QR")}</option>
                      <option value="sopra">{t("Sopra")}</option>
                      <option value="sotto">{t("Sotto")}</option>
                    </select>
                  </label>
                </div>
                {withHole && (
                  <>
                    <div className="guided-row">
                      <label>
                        {t("Diametro foro (mm)")}
                        <input type="number" min={1} step={0.5} value={hole} onChange={(e) => setHole(e.target.value)} />
                      </label>
                      <label>
                        {t("Posizione del foro")}
                        <select value={holeAuto ? "auto" : "manuale"} onChange={(e) => setHoleAuto(e.target.value === "auto")}>
                          <option value="auto">{t("Automatica (consigliata)")}</option>
                          <option value="manuale">{t("Manuale")}</option>
                        </select>
                      </label>
                    </div>
                    {!holeAuto && (
                      <>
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
                        <div className="muted small">
                          {t("Distanza del foro dal centro: X verso destra, Y verso l'alto (valori negativi = sinistra/basso).")}
                        </div>
                      </>
                    )}
                  </>
                )}
                <div className="guided-row">
                  <label>
                    {t("Icona accanto al testo")}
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
                    {t("Logo o immagine (PNG o JPEG)")}
                    <input type="file" accept=".png,.jpg,.jpeg,image/png,image/jpeg" onChange={(e) => onLogoFile(e)} />
                  </label>
                </div>
                <ImageAssist key={logoUploads} style="disegno" value={logoB64} onChange={(b64) => setLogoB64(b64)} />
                {logoB64 !== "" && (
                  <div className="guided-row" style={{ alignItems: "center" }}>
                    <img
                      src={"data:image/png;base64," + logoB64}
                      alt={t("Logo")}
                      style={{ width: 56, height: 56, objectFit: "contain", border: "1px solid var(--border)", borderRadius: 6 }}
                    />
                    <label>
                      {t("Dimensione logo (mm)")}
                      <input type="number" min={2} max={90} step={0.5} value={fill && sizes?.logo_size ? String(sizes.logo_size) : logoSize} disabled={fill} title={fill ? t("Con «Riempi il pezzo» la misura la calcola l'app") : undefined} onChange={(e) => setLogoSize(e.target.value)} />
                    </label>
                    <button className="btn btn-ghost" onClick={() => setLogoB64("")}>
                      {t("Rimuovi")}
                    </button>
                  </div>
                )}
                {logoB64 !== "" && (
                  <InkPreview imageB64={logoB64} sizeMm={(fill && sizes?.logo_size) || Number.parseFloat(logoSize.replace(",", ".")) || 15} />
                )}
                {!inlay && (
                  <label className="gen-check">
                    <input type="checkbox" checked={flat} onChange={(e) => setFlat(e.target.checked)} />{" "}
                    {t("Solo la base piatta (senza scritte in rilievo)")}
                  </label>
                )}
              </details>
            </>
          ),
        },
      ]}
      final={{
        title: t("Anteprima e stampa"),
        content: (
          <GeneratorPrint
            step={3}
            ready={ready}
            notReadyHint={previewError ? t("Prima correggi l'errore dell'anteprima.") : t("Scrivi prima un testo o un QR (passo 1), oppure carica un logo.")}
            colors={twoColors && !flat ? [baseColor, featureColor] : null}
            createJob={(machineId, fp) => api.coasterJob({ ...params!, ...colorFields }, machineId, fp)}
          />
        ),
      }}
      aside={

        <div className="gen-stage">
          <div className="gen-follow">
            <div className="panel gen-preview">
              <h3>
                {t("Anteprima")} {previewBusy && <span className="muted small">{t("aggiorno…")}</span>}
              </h3>
              {previewError ? (
                <div className="status-err">{previewError}</div>
              ) : null}
              {preview ? (
                <div style={previewError ? { opacity: 0.4 } : undefined}>
                  {preview.base_stl_b64 && preview.features_stl_b64 ? (
                    <StlPreview
                      stlB64={preview.stl_b64}
                      parts={[
                        { stlB64: preview.base_stl_b64, colorHex: baseColor },
                        { stlB64: preview.features_stl_b64, colorHex: featureColor },
                      ]}
                    />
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
                  <details className="gen-downloads">
                    <summary>{t("Scarica il modello (per usarlo in un altro programma)")}</summary>
                    <a className="btn btn-ghost" href={stlUrl} download={preview.filename}>
                      {t("STL a un colore ({{name}})", { name: preview.filename })}
                    </a>
                    {preview.color_3mf_b64 && (
                      <a
                        className="btn btn-ghost"
                        href={"data:application/octet-stream;base64," + preview.color_3mf_b64}
                        download={colorStem + ".3mf"}
                      >
                        {t("3MF a 2 colori ({{name}})", { name: colorStem + ".3mf" })}
                      </a>
                    )}
                  </details>
                </div>
              ) : !previewError ? (
                <div className="empty">
                  <div className="empty-title">{t("Scrivi un testo o un QR, oppure carica un logo")}</div>
                  <div className="empty-sub">{t("L'anteprima 3D compare qui e si aggiorna da sola a ogni modifica.")}</div>
                </div>
              ) : null}
            </div>
          </div>

        </div>
      }
    />
  );
}
