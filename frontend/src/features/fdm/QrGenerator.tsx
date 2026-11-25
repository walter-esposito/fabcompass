import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type FdmPreviewColor, type QrParams, type QrPreview } from "../../api/client";
import Wizard from "../../components/Wizard";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";
import QrHint from "./QrHint";
import PlateOptions from "./PlateOptions";

// Generatore QR 3D (FDM), flusso per principianti: 1) cosa codificare,
// 2) aspetto (rilievo basso a 2 colori = piu' leggibile, oppure alto),
// anteprima automatica, 3) "Stampalo" (GeneratorPrint, a 1 o 2 colori).
// Engine: POST /api/fdm/qr/preview e /api/fdm/qr/job (piastra base di
// spessore "base" + moduli scuri alti fino a "height").

const AUTO_PREVIEW_MS = 700;

export default function QrGenerator() {
  const { t } = useTranslation();

  const [text, setText] = useState("");
  const [relief, setRelief] = useState<"basso" | "alto">("basso");
  const [twoColors, setTwoColors] = useState(true);
  const [baseColor, setBaseColor] = useState("#ffffff");
  const [featureColor, setFeatureColor] = useState("#111111");
  // Avanzate (default dell'engine: modulo 2, zona bianca 4, base 2).
  const [cell, setCell] = useState("2");
  const [quiet, setQuiet] = useState("4");
  const [base, setBase] = useState("2");
  const [customHeight, setCustomHeight] = useState("");
  // Faccia del QR sul piatto (pezzo capovolto, quadratini a filo; solo a
  // 2 colori) e copie sul piatto.
  const [faceDown, setFaceDown] = useState(false);
  const [copies, setCopies] = useState(1);
  // supporto facoltativo: la targhetta si infila in piedi (2026-11-25)
  const [stand, setStand] = useState(false);
  function chooseColors(two: boolean) {
    setTwoColors(two);
    if (!two) setFaceDown(false);
  }
  function chooseFaceDown(v: boolean) {
    setFaceDown(v);
    if (v) setTwoColors(true);
  }

  const [preview, setPreview] = useState<QrPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const params = useMemo<QrParams | null>(() => {
    const trimmed = text.trim();
    if (!trimmed) return null;
    const num = (s: string): number | undefined => {
      const n = Number.parseFloat(s.replace(",", "."));
      return Number.isFinite(n) ? n : undefined;
    };
    const b = num(base) ?? 2;
    const q = Number.parseInt(quiet, 10);
    const h = num(customHeight) ?? (relief === "basso" ? b + 1 : b + 10);
    return {
      text: trimmed,
      height: h,
      cell: num(cell),
      quiet: Number.isFinite(q) ? q : undefined,
      base: b,
      ...(stand ? { stand: true } : {}),
    };
  }, [text, relief, cell, quiet, base, customHeight, stand]);

  const colorFields: FdmPreviewColor = useMemo(
    () => ({
      mode: "rilievo",
      ...(twoColors ? { color: true, base_color: baseColor, feature_color: featureColor } : { color: false }),
      ...(faceDown && twoColors ? { face_down: true } : {}),
      ...(copies > 1 ? { copies } : {}),
    }),
    [twoColors, baseColor, featureColor, faceDown, copies],
  );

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
        const r = await api.qrPreview({ ...params, ...colorFields });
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

  const stlUrl = preview ? "data:application/octet-stream;base64," + preview.stl_b64 : "";
  const colorStem = preview ? preview.filename.replace(/\.stl$/i, "") : "";
  const ready = params !== null && !previewError;

  return (
    <Wizard
      steps={[
        {
          title: t("Cosa codificare"),
          canNext: text.trim() !== "",
          blockedHint: t("Scrivi prima un link o un testo."),
          content: (
            <>
              <label>
                {t("Link o testo")}
                <textarea
                  rows={3}
                  value={text}
                  placeholder={t("es. https://www.miosito.it oppure la password del Wi-Fi")}
                  onChange={(e) => setText(e.target.value)}
                />
              </label>
              <div className="muted small">
                {t("Più il testo è corto, più i quadratini sono grandi e il QR si legge meglio.")}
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
                  {t("Quadratini")}
                  <div className="seg">
                    <button type="button" className={relief === "basso" ? "active" : ""} onClick={() => setRelief("basso")}>
                      {t("Rilievo basso")}
                    </button>
                    <button type="button" className={relief === "alto" ? "active" : ""} onClick={() => setRelief("alto")}>
                      {t("Rilievo alto")}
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
              <div className="muted small">
                {relief === "basso"
                  ? t("Rilievo basso (1 mm): stampato a 2 colori a contrasto (chiaro sotto, scuro sopra) si legge benissimo col telefono.")
                  : t("Rilievo alto (10 mm): effetto scultura; a un colore si legge solo con una luce radente.")}
              </div>
              {twoColors && (
                <div className="guided-row">
                  <label>
                    {t("Colore base")}
                    <input type="color" value={baseColor} onChange={(e) => setBaseColor(e.target.value)} />
                  </label>
                  <label>
                    {t("Colore quadratini")}
                    <input type="color" value={featureColor} onChange={(e) => setFeatureColor(e.target.value)} />
                  </label>
                </div>
              )}
              <QrHint hasQr={twoColors} twoColors baseColor={baseColor} featureColor={featureColor} />
              <PlateOptions faceDown={faceDown} onFaceDown={chooseFaceDown} copies={copies} onCopies={setCopies} />
              <label>
                {t("Supporto per tenerlo in piedi")}
                <div className="seg">
                  <button type="button" className={!stand ? "active" : ""} onClick={() => setStand(false)}>
                    {t("Nessuno")}
                  </button>
                  <button type="button" className={stand ? "active" : ""} onClick={() => setStand(true)}>
                    {t("Stampa anche il supporto")}
                  </button>
                </div>
              </label>
              {stand && (
                <div className="muted small">
                  {t("Una base con una fessura, stampata accanto al QR: la targhetta ci si infila in piedi, un po' inclinata all'indietro. La fessura tiene solo il bordo bianco, il codice resta tutto visibile.")}
                </div>
              )}

              <details className="gen-advanced">
                <summary>{t("Impostazioni avanzate")}</summary>
                <div className="guided-row">
                  <label>
                    {t("Lato quadratino (mm)")}
                    <input type="number" min={0.5} step={0.5} value={cell} onChange={(e) => setCell(e.target.value)} />
                  </label>
                  <label>
                    {t("Bordo bianco (quadratini)")}
                    <input type="number" min={0} step={1} value={quiet} onChange={(e) => setQuiet(e.target.value)} />
                  </label>
                </div>
                <div className="guided-row">
                  <label>
                    {t("Spessore base (mm)")}
                    <input type="number" min={0.5} step={0.5} value={base} onChange={(e) => setBase(e.target.value)} />
                  </label>
                  <label>
                    {t("Altezza totale (mm)")}
                    <input
                      type="number"
                      min={0.5}
                      step={0.5}
                      value={customHeight}
                      placeholder={t("automatica")}
                      onChange={(e) => setCustomHeight(e.target.value)}
                    />
                  </label>
                </div>
                <div className="muted small">
                  {t("Il bordo bianco attorno al QR serve al telefono per riconoscerlo: lascia almeno 4 quadratini.")}
                </div>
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
            notReadyHint={previewError ? t("Prima correggi l'errore dell'anteprima.") : t("Scrivi prima un link o un testo (passo 1).")}
            colors={twoColors ? [baseColor, featureColor] : null}
            createJob={(machineId, fp) => api.qrJob({ ...params!, ...colorFields }, machineId, fp)}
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
                        ...(preview.stand_stl_b64 ? [{ stlB64: preview.stand_stl_b64, colorHex: baseColor }] : []),
                      ]}
                      zUp={!!preview.stand_stl_b64}
                    />
                  ) : preview.stand_stl_b64 ? (
                    <StlPreview
                      stlB64={preview.stl_b64}
                      parts={[
                        { stlB64: preview.stl_b64, colorHex: "#9aa3b2" },
                        { stlB64: preview.stand_stl_b64, colorHex: "#9aa3b2" },
                      ]}
                      zUp
                    />
                  ) : (
                    <StlPreview stlB64={preview.stl_b64} />
                  )}
                  <div className="muted">
                    {t("Pezzo {{w}} × {{d}} × {{h}} mm", { w: preview.width_mm, d: preview.depth_mm, h: preview.height_mm })}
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
                  <div className="empty-title">{t("Scrivi un link o un testo")}</div>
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
