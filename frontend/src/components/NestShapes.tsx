import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type NestResult } from "../api/client";

// "Incastra i pezzi" (2026-11-21): i pezzi di un disegno SVG/DXF vengono
// ridisposti sul foglio secondo la loro forma (anche ruotati), con i colori
// di taglio e incisione conservati. Compare solo con un disegno caricato.

export default function NestShapes({
  file,
  sheet,
  defaultSpacing,
  onUse,
}: {
  file: File | null;
  sheet?: { x: number; y: number };
  defaultSpacing: number;
  onUse: (f: File) => void;
}) {
  const { t } = useTranslation();
  const [w, setW] = useState(sheet?.x ?? 300);
  const [h, setH] = useState(sheet?.y ?? 200);
  const [spacing, setSpacing] = useState(defaultSpacing);
  const [rotate, setRotate] = useState(true);
  const [res, setRes] = useState<NestResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [used, setUsed] = useState("");

  useEffect(() => {
    if (sheet) {
      setW(sheet.x);
      setH(sheet.y);
    }
  }, [sheet?.x, sheet?.y]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setRes(null);
    setErr("");
  }, [file]);

  if (!file || !/\.(svg|dxf)$/i.test(file.name) || file.name === used) return null;

  async function run() {
    if (!file) return;
    setBusy(true);
    setErr("");
    try {
      setRes(await api.nestDrawing(file, w, h, spacing, rotate));
    } catch (e) {
      setRes(null);
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  function use() {
    if (!res) return;
    const f = new File([res.svg], res.filename, { type: "image/svg+xml" });
    setUsed(res.filename);
    onUse(f);
  }

  return (
    <details className="nest-shapes">
      <summary>{t("Più pezzi nel disegno? Incastrali per usare meno materiale")}</summary>
      <div className="guided-row nest-row">
        <label>
          {t("Foglio largo (mm)")}
          <input type="number" min={10} value={w} onChange={(e) => setW(Number(e.target.value) || 10)} />
        </label>
        <label>
          {t("Foglio alto (mm)")}
          <input type="number" min={10} value={h} onChange={(e) => setH(Number(e.target.value) || 10)} />
        </label>
        <label>
          {t("Distanza fra i pezzi (mm)")}
          <input type="number" min={0} max={50} value={spacing} onChange={(e) => setSpacing(Number(e.target.value) || 0)} />
        </label>
        <label className="nest-check">
          <input type="checkbox" checked={rotate} onChange={(e) => setRotate(e.target.checked)} />
          {t("Anche ruotati")}
        </label>
      </div>
      <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void run()}>
        {busy ? t("Incastro i pezzi…") : t("Incastra i pezzi")}
      </button>
      {err && <div className="status-err">{err}</div>}
      {res && (
        <div className="nest-result">
          <img src={`data:image/svg+xml;utf8,${encodeURIComponent(res.svg.replace("<g ", '<rect width="100%" height="100%" fill="#f4ead8"/><g '))}`} alt={t("Pezzi incastrati")} />
          <div className="small">
            {t("{{n}} pezzi: occupano {{w}} × {{h}} mm (prima {{bw}} × {{bh}} mm).", {
              n: res.placed,
              w: res.used_w,
              h: res.used_h,
              bw: res.before_w,
              bh: res.before_h,
            })}
            {res.left > 0 && <div className="status-warn">{t("{{n}} pezzi non stanno nel foglio: falli su un secondo foglio.", { n: res.left })}</div>}
          </div>
          <button type="button" className="btn btn-primary" onClick={use}>
            {t("Usa questa disposizione")}
          </button>
        </div>
      )}
    </details>
  );
}
