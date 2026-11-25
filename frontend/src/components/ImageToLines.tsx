import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type TraceResult } from "../api/client";
import ImageAssist from "../features/fdm/ImageAssist";

// "Hai solo una foto o un disegno su carta?" (2026-11-21): l'immagine
// diventa un SVG in millimetri che la pagina usa come un disegno qualsiasi.
// Contorno = bordo delle zone scure; linea centrale = una linea in mezzo ai
// tratti (scritte a mano, schizzi).

function toB64(f: File): Promise<string> {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(",", 2)[1] ?? "");
    r.onerror = () => rej(r.error);
    r.readAsDataURL(f);
  });
}

// Anteprima delle linee: se la pagina passa onPreview, l'immagine va nel
// riquadro grande "Anteprima" della pagina (accanto ai controlli) invece
// che piccola qui sotto (feedback 2026-11-23).
export interface TracePreview {
  png: string;
  info: string;
}

export default function ImageToLines({
  onUse,
  defaultWidth = 100,
  onPreview,
}: {
  onUse: (file: File) => void;
  defaultWidth?: number;
  onPreview?: (p: TracePreview | null) => void;
}) {
  const { t } = useTranslation();
  const [img, setImg] = useState<string>("");
  const [name, setName] = useState("disegno");
  // immagini caricate: rimette da capo l'aiuto con l'IA (ImageAssist)
  const [uploads, setUploads] = useState(0);
  const [mode, setMode] = useState<"contorno" | "centro">("centro");
  const [width, setWidth] = useState(defaultWidth);
  const [detail, setDetail] = useState(0.5);
  const [invert, setInvert] = useState(false);
  const [threshold, setThreshold] = useState(-1);
  // auto: il motore sceglie fra logo (forme piene) e disegno su carta
  const [source, setSource] = useState<"auto" | "logo" | "carta">("auto");
  const [res, setRes] = useState<TraceResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [used, setUsed] = useState(false);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    if (!img) return;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      setBusy(true);
      api
        .traceImage({ image_b64: img, mode, width_mm: width, detail, invert, threshold, source })
        .then((r) => {
          setRes(r);
          setErr("");
          setUsed(false);
        })
        .catch((e) => {
          setRes(null);
          setErr(e instanceof Error ? e.message : String(e));
        })
        .finally(() => setBusy(false));
    }, 400);
    return () => window.clearTimeout(timer.current);
  }, [img, mode, width, detail, invert, threshold, source]);

  const info = res ? t("{{n}} linee · {{w}} × {{h}} mm", { n: res.paths, w: res.width_mm, h: res.height_mm }) : "";
  useEffect(() => {
    onPreview?.(res ? { png: res.preview_png, info } : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [res, info]);
  useEffect(() => () => onPreview?.(null), []); // eslint-disable-line react-hooks/exhaustive-deps

  function use() {
    if (!res) return;
    const f = new File([res.svg], `${name}_${mode === "centro" ? "linea" : "contorno"}.svg`, { type: "image/svg+xml" });
    onUse(f);
    setUsed(true);
  }

  return (
    <details className="img2lines">
      <summary>{t("Hai solo una foto o un disegno su carta? Trasformalo in linee")}</summary>
      <p className="muted small">
        {t("Fotografa il disegno dall'alto, con buona luce e senza ombre. Le parti scure diventano linee.")}
      </p>
      <input
        type="file"
        accept="image/png,image/jpeg,image/webp"
        onChange={async (e) => {
          const f = e.target.files?.[0];
          if (!f) return;
          setName(f.name.replace(/\.[^.]+$/, "") || "disegno");
          setImg(await toB64(f));
          setUploads((n) => n + 1);
        }}
      />
      <ImageAssist
        key={uploads}
        style="disegno"
        value={img}
        onChange={(b64) => {
          setName("disegno-ia");
          setImg(b64);
        }}
      />
      {img && (
        <>
          <div className="seg img2lines-mode" role="group">
            <button type="button" className={mode === "centro" ? "active" : ""} onClick={() => setMode("centro")}>
              {t("Linea centrale")}
            </button>
            <button type="button" className={mode === "contorno" ? "active" : ""} onClick={() => setMode("contorno")}>
              {t("Contorno")}
            </button>
          </div>
          <label>
            {t("Che immagine è?")}
            <div className="seg" role="group">
              <button type="button" className={source === "auto" ? "active" : ""} onClick={() => setSource("auto")}>
                {t("Automatico")}
              </button>
              <button type="button" className={source === "logo" ? "active" : ""} onClick={() => setSource("logo")}>
                {t("Logo o forme piene")}
              </button>
              <button type="button" className={source === "carta" ? "active" : ""} onClick={() => setSource("carta")}>
                {t("Disegno su carta")}
              </button>
            </div>
          </label>
          {source === "auto" && res?.source && (
            <div className="muted small">
              {res.source === "logo"
                ? t("Riconosciuto come logo o forme piene. Se le linee non vanno bene prova «Disegno su carta».")
                : t("Riconosciuto come disegno su carta. Per un logo con zone piene prova «Logo o forme piene».")}
            </div>
          )}
          <div className="muted small">
            {mode === "centro"
              ? t("Una sola linea in mezzo a ogni tratto: per scritte a mano e schizzi da incidere.")
              : t("Il bordo delle zone scure: per forme piene da tagliare o riempire.")}
          </div>
          <div className="guided-row img2lines-row">
            <label>
              {t("Larghezza (mm)")}
              <input type="number" min={5} max={2000} value={width} onChange={(e) => setWidth(Number(e.target.value) || 100)} />
            </label>
            <label>
              {t("Dettaglio")}
              <input type="range" min={0} max={1} step={0.1} value={detail} onChange={(e) => setDetail(Number(e.target.value))} />
            </label>
            <label>
              {t("Soglia")}
              <input
                type="range"
                min={-1}
                max={254}
                value={threshold}
                onChange={(e) => setThreshold(Number(e.target.value))}
              />
              <span className="muted small">{threshold < 0 ? t("automatica") : threshold}</span>
            </label>
            <label className="img2lines-check">
              <input type="checkbox" checked={invert} onChange={(e) => setInvert(e.target.checked)} />
              {t("Disegno chiaro su fondo scuro")}
            </label>
          </div>
          {busy && <div className="muted">{t("Trasformo in linee…")}</div>}
          {err && <div className="status-err">{err}</div>}
          {res && (
            <div className="img2lines-result">
              {onPreview ? (
                <div className="muted small">{info} · {t("le vedi nell'anteprima")}</div>
              ) : (
                <>
                  <img src={`data:image/png;base64,${res.preview_png}`} alt={t("Linee trovate")} />
                  <div className="muted small">{info}</div>
                </>
              )}
              <div className="conn-actions">
                <button type="button" className="btn btn-primary" onClick={use}>
                  {t("Usa queste linee")}
                </button>
                {used && <span className="status-ok">✓ {t("Disegno pronto: continua con i passi sotto.")}</span>}
              </div>
            </div>
          )}
        </>
      )}
    </details>
  );
}
