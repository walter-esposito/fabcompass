import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, type CardLine, type CardParams, type CardPreview, type FdmPreviewColor } from "../../api/client";
import Wizard from "../../components/Wizard";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";
import LetteringChoice, { type Lettering } from "./LetteringChoice";
import QrHint from "./QrHint";
import FontChoice, { fontHint } from "./FontChoice";
import InkPreview from "./InkPreview";
import ImageAssist from "./ImageAssist";
import PlateOptions from "./PlateOptions";

// Generatore biglietto da visita 3D (FDM), flusso per principianti:
// 1) cosa scrivere (nome, ruolo, QR; righe in piu' a richiesta),
// 2) aspetto (colori; misure e dettagli in "Impostazioni avanzate"),
// anteprima automatica, 3) "Stampalo" (GeneratorPrint, a 1 o 2 colori).
// Engine: POST /api/fdm/card/preview e /api/fdm/card/job.

const AUTO_PREVIEW_MS = 700;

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

  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [qr, setQr] = useState("");
  const [width, setWidth] = useState("85.6");
  const [height, setHeight] = useState("54.0");
  const [base, setBase] = useState("2.0");
  const [emboss, setEmboss] = useState("1.0");
  // 4 mm: nome e QR insieme ci stanno molto piu' spesso (6 mm era troppo).
  const [font, setFont] = useState("4.0");
  const [fontFace, setFontFace] = useState("classico");
  const [charSpacing, setCharSpacing] = useState("1.0");
  const [lines, setLines] = useState([
    { text: "", size: "4", icon: "", align: "" },
    { text: "", size: "4", icon: "", align: "" },
    { text: "", size: "4", icon: "", align: "" },
    { text: "", size: "4", icon: "", align: "" },
  ]);
  const [shownLines, setShownLines] = useState(0);
  const [iconB64, setIconB64] = useState("");
  const [iconPreviewUrl, setIconPreviewUrl] = useState("");
  // icone caricate: rimette da capo l'aiuto con l'IA (ImageAssist)
  const [iconUploads, setIconUploads] = useState(0);
  const [flat, setFlat] = useState(false);
  // Scritte in rilievo o a filo (dentro la base, liscio; solo a 2 colori).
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
  const [twoColors, setTwoColors] = useState(false);
  const [baseColor, setBaseColor] = useState("#e0e0e0");
  const [featureColor, setFeatureColor] = useState("#111111");

  const [preview, setPreview] = useState<CardPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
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
      ...(fontFace !== "classico" ? { font_face: fontFace } : {}),
      char_spacing: num(charSpacing),
      ...(cardLines.length > 0 ? { lines: cardLines } : {}),
      ...(iconB64 !== "" ? { icon_b64: iconB64 } : {}),
      ...(inlay ? { inlay: true } : {}),
      auto_fit: true,
    };
  }, [name, role, qr, width, height, base, emboss, font, fontFace, charSpacing, lines, iconB64, inlay]);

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
        const r = await api.cardPreview({ ...params, ...colorFields });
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
    setIconUploads((n) => n + 1);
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

  const ready = params !== null && !previewError;
  const stlUrl = preview ? "data:application/octet-stream;base64," + preview.stl_b64 : "";
  const colorStem = preview ? preview.filename.replace(/\.stl$/i, "") : "";

  return (
    <Wizard
      steps={[
        {
          title: t("Cosa scrivere"),
          content: (
            <>
              <label>
                {t("Nome")}
                <input type="text" value={name} placeholder={fontFace === "classico" ? t("es. MARIO ROSSI") : t("es. Mario Rossi")} onChange={(e) => setName(e.target.value)} />
              </label>
              <label>
                {t("Ruolo")}
                <input type="text" value={role} placeholder={fontFace === "classico" ? t("es. FOTOGRAFO") : t("es. Fotografo")} onChange={(e) => setRole(e.target.value)} />
              </label>
              <label>
                {t("QR code (facoltativo)")}
                <input type="text" value={qr} placeholder={t("es. il tuo sito o il tuo contatto")} onChange={(e) => setQr(e.target.value)} />
              </label>
              <FontChoice value={fontFace} onChange={setFontFace} />
              <div className="muted small">{fontHint(fontFace, t)}</div>
              {lines.slice(0, shownLines).map((l, i) => (
                <div className="gen-line" key={i}>
                  <div className="guided-row">
                    <label>
                      {t("Riga {{n}}", { n: i + 1 })}
                      <input type="text" value={l.text} placeholder={t("es. telefono o email")} onChange={(e) => setLine(i, { text: e.target.value })} />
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
                  </div>
                  <div className="guided-row">
                    <label>
                      {t("Dimensione (mm)")}
                      <select value={l.size} onChange={(e) => setLine(i, { size: e.target.value })}>
                        {LINE_SIZES.map((sz) => (
                          <option key={sz} value={sz}>
                            {sz}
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
                </div>
              ))}
              {shownLines < lines.length && (
                <button className="btn btn-ghost" type="button" onClick={() => setShownLines((n) => n + 1)}>
                  {t("+ Aggiungi una riga (telefono, email…)")}
                </button>
              )}
            </>
          ),
        },
        {
          title: t("Aspetto"),
          content: (
            <>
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
              <div className="muted small">
                {t("Misura carta di credito (85,6 × 54 mm). Con 2 colori a contrasto scritte e QR si leggono molto meglio.")}
              </div>
              <QrHint hasQr={qr.trim() !== ""} twoColors={twoColors && !flat} baseColor={baseColor} featureColor={featureColor} />
              <LetteringChoice
                lettering={lettering}
                onLettering={chooseLettering}
                emboss={emboss}
                onEmboss={setEmboss}
                twoColors={twoColors}
              />
              <PlateOptions faceDown={faceDown} onFaceDown={chooseFaceDown} copies={copies} onCopies={setCopies} />

              <details className="gen-advanced">
                <summary>{t("Impostazioni avanzate")}</summary>
                <div className="guided-row">
                  <label>
                    {t("Larghezza (mm)")}
                    <input type="number" min={1} step={0.1} value={width} onChange={(e) => setWidth(e.target.value)} />
                  </label>
                  <label>
                    {t("Altezza (mm)")}
                    <input type="number" min={1} step={0.1} value={height} onChange={(e) => setHeight(e.target.value)} />
                  </label>
                </div>
                <div className="guided-row">
                  <label>
                    {t("Carattere (mm)")}
                    <input type="number" min={2} step={0.5} value={font} onChange={(e) => setFont(e.target.value)} />
                  </label>
                  <label>
                    {t("Spazio tra le lettere (mm)")}
                    <input type="number" min={0} max={5} step={0.1} value={charSpacing} onChange={(e) => setCharSpacing(e.target.value)} />
                  </label>
                </div>
                <div className="guided-row">
                  <label>
                    {t("Spessore base (mm)")}
                    <input type="number" min={0.5} step={0.5} value={base} onChange={(e) => setBase(e.target.value)} />
                  </label>
                </div>
                <label>
                  {t("Icona o logo a sinistra (PNG, JPEG o SVG)")}
                  <input type="file" accept=".png,.jpg,.jpeg,.svg,image/png,image/jpeg,image/svg+xml" onChange={(e) => void onIconFile(e)} />
                </label>
                <ImageAssist
                  key={iconUploads}
                  style="disegno"
                  value={iconB64}
                  onChange={(b64, url) => {
                    setIconB64(b64);
                    setIconPreviewUrl(url);
                  }}
                />
                {iconPreviewUrl !== "" && (
                  <div className="guided-row" style={{ alignItems: "center" }}>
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
                {iconB64 !== "" && !iconPreviewUrl.startsWith("data:image/svg") && (
                  <InkPreview imageB64={iconB64} sizeMm={14} />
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
            notReadyHint={previewError ? t("Prima correggi l'errore dell'anteprima.") : t("Scrivi prima il nome o un QR (passo 1).")}
            colors={twoColors && !flat ? [baseColor, featureColor] : null}
            createJob={(machineId, fp) => api.cardJob({ ...params!, ...colorFields }, machineId, fp)}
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
              {previewError && <div className="status-err">{previewError}</div>}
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
                    {t("Pezzo {{w}} × {{d}} × {{h}} mm", { w: preview.width_mm, d: preview.depth_mm, h: preview.height_mm })}
                  </div>
                  {preview.auto_fit && (
                    <div className="muted small">
                      {t("Per far stare tutto ho rimpicciolito:")}{" "}
                      {[
                        preview.auto_fit.font !== preview.auto_fit.font_was &&
                          t("carattere {{f}} mm (era {{fw}})", { f: preview.auto_fit.font, fw: preview.auto_fit.font_was }),
                        preview.auto_fit.qr_cell !== preview.auto_fit.qr_cell_was &&
                          t("quadratini del QR {{c}} mm (erano {{cw}})", { c: preview.auto_fit.qr_cell, cw: preview.auto_fit.qr_cell_was }),
                      ]
                        .filter(Boolean)
                        .join(", ")}
                      {". "}
                      {t("Se preferisci, accorcia il testo o scegli un biglietto più grande in «Impostazioni avanzate».")}
                    </div>
                  )}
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
                  <div className="empty-title">{t("Scrivi il nome (o un QR)")}</div>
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
