import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type PhotoMode, type PhotoPalette, type PhotoParams, type PhotoPreview, type PhotoSuggest, type PhotoSuggestSpool } from "../../api/client";
import Wizard from "../../components/Wizard";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";
import ImageAssist, { lastSecs } from "./ImageAssist";
import BusyIndicator from "../../components/BusyIndicator";

// quanto ci ha messo l'ultima anteprima (per modo), per la barra
function secsKey(mode: string): string {
  return `orcaforge.photo.secs.${mode}`;
}
function readSecs(mode: string): number | undefined {
  try {
    const v = Number(window.localStorage.getItem(secsKey(mode)));
    return v > 0 ? v : undefined;
  } catch {
    return undefined;
  }
}

// Scheda Foto (2026-11-15, analisi in docs/photo_print.md): da una foto
// PNG/JPEG
// - LITOFANIA: lastra che in controluce mostra la foto (1 filamento, bianco);
// - FOTO A STRATI: rilievo in scala di grigi, il filamento cambia a quote
//   precise dal più scuro al più chiaro (stampante multicolore o cambio a
//   mano con pausa).
// Anteprima automatica: modello 3D leggero + immagine simulata; bobine
// consigliate da Spoolman; 3MF completo da scaricare; "Stampalo".

const AUTO_PREVIEW_MS = 800;
const MAX_MB = 15;

const SIZES = ["60", "80", "100", "150"];
const DEFAULT_COLORS: Record<number, string[]> = {
  2: ["#111111", "#ffffff"],
  3: ["#111111", "#808080", "#ffffff"],
  4: ["#111111", "#555555", "#aaaaaa", "#ffffff"],
};

// Foto a colori CMY + bianco: TD dei filamenti (mm), ricordati fra una
// volta e l'altra; misurati con la stampa di prova a gradini.
const CMY_LAYER = 0.08;
const TD_KEY = "orcaforge.photo.td";
function loadTd(): number[] {
  try {
    const v = JSON.parse(localStorage.getItem(TD_KEY) || "null");
    if (Array.isArray(v) && v.length === 3 && v.every((x) => typeof x === "number" && x > 0)) return v;
  } catch {
    /* niente: valori di partenza */
  }
  return [1.2, 1.2, 1.2];
}

function fmt(n: number): string {
  return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

export default function PhotoGenerator({ initialKind }: { initialKind?: string } = {}) {
  const { t } = useTranslation();
  const [imageB64, setImageB64] = useState("");
  const [imageUrl, setImageUrl] = useState("");
  const [imageName, setImageName] = useState("");
  // foto caricate: rimette da capo l'aiuto con l'IA (ImageAssist)
  const [uploads, setUploads] = useState(0);
  const [fileError, setFileError] = useState("");
  // passi in alto (2026-11-25): l'anteprima 3D si crea la prima volta
  // all'ultimo passo (prima si sceglie tutto); dopo si aggiorna da sola
  const [generated, setGenerated] = useState(false);
  // l'IA sta creando l'immagine: l'anteprima lo mostra
  const [imageBusy, setImageBusy] = useState(false);
  const [mode, setMode] = useState<PhotoMode>(
    initialKind === "colori" || initialKind === "strati" || initialKind === "mosaico" || initialKind === "cmy"
      ? initialKind
      : "litofania",
  );
  // mosaico: colori presi dalla foto (o dalle bobine)
  const [mN, setMN] = useState(4);
  const [mColors, setMColors] = useState<string[]>(["#1a1a1a", "#c8323c", "#e8c547", "#f4f4f0"]);
  const [mPixel, setMPixel] = useState("0.5");
  const [faceDown, setFaceDown] = useState(true);
  const [dither, setDither] = useState(false);
  const [mThick, setMThick] = useState("2");
  const [palette, setPalette] = useState<PhotoPalette | null>(null);
  const [paletteBusy, setPaletteBusy] = useState(false);
  // foto a colori CMY + bianco (luce normale)
  const [cmyColors, setCmyColors] = useState<string[]>(["#f4f4f0", "#00aeef", "#ec008c", "#fff200"]);
  const [td, setTd] = useState<number[]>(loadTd);
  const [calib, setCalib] = useState(false);
  const [stepIn, setStepIn] = useState<string[]>(["", "", ""]);
  // bobine Spoolman scelte per ciano, magenta, giallo: il loro TD (se
  // misurato) si usa da solo e la stampa di prova lo salva su di loro
  const [cmySpools, setCmySpools] = useState<PhotoSuggestSpool[]>([]);
  const [tdFromSpools, setTdFromSpools] = useState(false);
  const [tdSaveMsg, setTdSaveMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [size, setSize] = useState("100");
  const [negative, setNegative] = useState(false);
  // litofania
  const [shape, setShape] = useState<"piatta" | "curva" | "cilindro">("piatta");
  const [standing, setStanding] = useState(true);
  const [withFrame, setWithFrame] = useState(true);
  const [minT, setMinT] = useState("0.8");
  const [maxT, setMaxT] = useState("3.0");
  const [arc, setArc] = useState("120");
  const [lithoColor, setLithoColor] = useState("#ffffff");
  // foto a strati
  const [nColors, setNColors] = useState(3);
  const [colors, setColors] = useState<string[]>(DEFAULT_COLORS[3]);
  const [manual, setManual] = useState(false);
  const [base, setBase] = useState("0.6");
  // litofania a colori: bianco, ciano, magenta, giallo + intensita'
  const [cmyw, setCmyw] = useState<string[]>(["#ffffff", "#00aeef", "#ec008c", "#fff200"]);
  const [colorLayers, setColorLayers] = useState(5);
  const [height, setHeight] = useState("2.4");

  const [preview, setPreview] = useState<PhotoPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [suggest, setSuggest] = useState<PhotoSuggest | null>(null);
  const [suggestBusy, setSuggestBusy] = useState(false);
  const [downloadBusy, setDownloadBusy] = useState(false);

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  function onFile(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setFileError("");
    if (!/\.(png|jpe?g)$/i.test(f.name) && !/^image\/(png|jpeg)$/.test(f.type)) {
      setFileError(t("Carica una foto PNG o JPEG."));
      return;
    }
    if (f.size > MAX_MB * 1024 * 1024) {
      setFileError(t("La foto è troppo grande (massimo {{mb}} MB).", { mb: MAX_MB }));
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result || "");
      const comma = url.indexOf(",");
      setImageB64(comma >= 0 ? url.slice(comma + 1) : "");
      setImageUrl(url);
      setImageName(f.name);
      setUploads((n) => n + 1);
    };
    reader.readAsDataURL(f);
  }

  function chooseColors(n: number) {
    setNColors(n);
    setColors(DEFAULT_COLORS[n]);
    setSuggest(null);
  }

  // mosaico: i colori migliori per questa foto, appena caricata
  useEffect(() => {
    if (mode !== "mosaico" || !imageB64) return;
    let cancelled = false;
    setPaletteBusy(true);
    api
      .photoPalette(imageB64, mN)
      .then((r) => {
        if (cancelled || !alive.current) return;
        setMColors(r.colors);
        setPalette(r);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled && alive.current) setPaletteBusy(false);
      });
    return () => {
      cancelled = true;
    };
  }, [mode, imageB64, mN]);

  async function paletteFromSpools() {
    if (!imageB64) return;
    setPaletteBusy(true);
    try {
      const r = await api.photoPalette(imageB64, mN, true);
      if (alive.current) setPalette(r);
    } catch (e) {
      if (alive.current) setPreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setPaletteBusy(false);
    }
  }

  function saveTd(next: number[]) {
    setTd(next);
    try {
      localStorage.setItem(TD_KEY, JSON.stringify(next));
    } catch {
      /* il browser non salva: resta per questa volta */
    }
  }

  async function applySteps() {
    const measured = stepIn.map((x) => Number.parseInt(x, 10));
    const next = td.map((v, i) =>
      Number.isFinite(measured[i]) && measured[i] > 0 ? Math.round(measured[i] * CMY_LAYER * 100) / 100 : v,
    );
    saveTd(next);
    setTdFromSpools(false);
    setCalib(false);
    setTdSaveMsg(null);
    // anche sulle bobine di Spoolman (solo i colori misurati davvero)
    const jobs = cmySpools
      .map((s, i) => ({ s, i }))
      .filter(({ i }) => Number.isFinite(measured[i]) && measured[i] > 0);
    if (jobs.length === 0) return;
    const res = await Promise.allSettled(jobs.map(({ s, i }) => api.spoolSetTd(s.id, next[i])));
    if (!alive.current) return;
    const bad = res.filter((r) => r.status === "rejected") as PromiseRejectedResult[];
    if (bad.length === 0) {
      setCmySpools((cur) => cur.map((s, i) => (jobs.some((j) => j.i === i) ? { ...s, td: next[i] } : s)));
      setTdSaveMsg({
        ok: true,
        text: t("Salvato anche sulle bobine {{ids}}: la prossima volta i TD arrivano da soli.", {
          ids: jobs.map(({ s }) => s.name || s.material || "").join(", "),
        }),
      });
    } else {
      const reason = bad[0].reason instanceof Error ? bad[0].reason.message : String(bad[0].reason);
      setTdSaveMsg({
        ok: false,
        text: t("Salvato in OrcaForge, ma non sulle bobine: {{e}}", { e: reason }),
      });
    }
  }

  const params = useMemo<PhotoParams | null>(() => {
    if (mode === "cmy" && calib) {
      return { image_b64: "", mode, colors: cmyColors, td, calibration: true };
    }
    if (!imageB64) return null;
    const numM = (s: string): number | undefined => {
      const n = Number.parseFloat(s.replace(",", "."));
      return Number.isFinite(n) ? n : undefined;
    };
    if (mode === "mosaico") {
      return {
        image_b64: imageB64,
        mode,
        width: numM(size),
        colors: mColors,
        pixel: numM(mPixel),
        face_down: faceDown,
        dither,
        thickness: numM(mThick),
        frame: withFrame ? 3 : 0,
      };
    }
    if (mode === "cmy") {
      return { image_b64: imageB64, mode, width: numM(size), colors: cmyColors, td, frame: withFrame ? 3 : 0 };
    }
    const num = (s: string): number | undefined => {
      const n = Number.parseFloat(s.replace(",", "."));
      return Number.isFinite(n) ? n : undefined;
    };
    const common = { image_b64: imageB64, mode, width: num(size), negative };
    if (mode === "litofania") {
      return {
        ...common,
        shape,
        standing,
        frame: withFrame ? 3 : 0,
        min_t: num(minT),
        max_t: num(maxT),
        ...(shape === "curva" ? { arc: num(arc) } : {}),
        litho_color: lithoColor,
      };
    }
    if (mode === "colori") {
      return {
        image_b64: imageB64,
        mode,
        width: num(size),
        colors: cmyw,
        color_layers: colorLayers,
        frame: withFrame ? 3 : 0,
      };
    }
    return { ...common, colors, base: num(base), height: num(height), manual_change: manual };
  }, [imageB64, mode, size, negative, shape, standing, withFrame, minT, maxT, arc, lithoColor, colors, base, height, manual, cmyw, colorLayers, mColors, mPixel, faceDown, dither, mThick, cmyColors, td, calib]);

  useEffect(() => {
    if (!params || !generated) {
      setPreview(null);
      setPreviewError("");
      return;
    }
    let cancelled = false;
    const h = window.setTimeout(async () => {
      setPreviewBusy(true);
      const t0 = Date.now();
      try {
        const r = await api.photoPreview(params);
        try {
          window.localStorage.setItem(secsKey(params.mode), String((Date.now() - t0) / 1000));
        } catch {
          /* niente memoria del browser: la barra mostra solo il tempo */
        }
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
  }, [params, generated]);

  const grams: number[] = preview
    ? Array.isArray(preview.grams)
      ? preview.grams
      : [preview.grams]
    : [];

  async function askSpoolman() {
    setSuggestBusy(true);
    try {
      const r = await api.photoSuggest(mode, mode === "strati" ? nColors : mode === "colori" || mode === "cmy" ? 4 : 2, grams);
      if (alive.current) setSuggest(r);
    } catch (e) {
      if (alive.current)
        setSuggest({ configured: true, error: e instanceof Error ? e.message : String(e), suggestion: [] });
    } finally {
      if (alive.current) setSuggestBusy(false);
    }
  }

  function useSuggestion() {
    if (!suggest || suggest.suggestion.length === 0) return;
    if (mode === "litofania") setLithoColor(suggest.suggestion[0].color);
    else if (mode === "colori") setCmyw(suggest.suggestion.map((s) => s.color));
    else if (mode === "cmy") {
      setCmyColors(suggest.suggestion.map((s) => s.color));
      // bianco, ciano, magenta, giallo: i TD sono di ciano, magenta e giallo
      const cmy = suggest.suggestion.slice(1, 4);
      setCmySpools(cmy);
      setTdSaveMsg(null);
      if (cmy.some((s) => s.td != null)) {
        saveTd(td.map((v, i) => cmy[i]?.td ?? v));
        setTdFromSpools(true);
      } else setTdFromSpools(false);
    }
    else setColors(suggest.suggestion.map((s) => s.color));
  }

  async function download() {
    if (!params) return;
    setDownloadBusy(true);
    try {
      const blob = await api.photoModel(params);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = preview?.filename ?? "foto.3mf";
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setDownloadBusy(false);
    }
  }

  const ready = params !== null && !previewError && preview !== null;
  const printColors =
    mode === "litofania" ? [lithoColor] : mode === "colori" ? cmyw : mode === "mosaico" ? mColors : mode === "cmy" ? cmyColors : colors;
  const labels =
    mode === "litofania"
      ? [t("filamento 1: chiaro (meglio bianco)")]
      : mode === "mosaico"
        ? mColors.map((_c, i) => (i === 0 ? t("filamento 1: lastra e cornice") : t("filamento {{n}}", { n: i + 1 })))
      : mode === "colori" || mode === "cmy"
        ? [t("filamento 1: bianco"), t("filamento 2: ciano"), t("filamento 3: magenta"), t("filamento 4: giallo")]
      : colors.map((_c, i) =>
          i === 0
            ? t("filamento 1: il più scuro (base)")
            : i === colors.length - 1
              ? t("filamento {{n}}: il più chiaro", { n: i + 1 })
              : t("filamento {{n}}", { n: i + 1 }),
        );
  const note =
    mode === "mosaico"
      ? t("Serve una stampante con tanti filamenti quanti i colori (AMS, ACE, più testine). Con la faccia sul piatto i cambi colore sono tutti nei primi 3 strati, poi stampa il primo colore da solo.")
      : mode === "cmy"
        ? calib
          ? t("Stampa di prova: 4 filamenti (bianco, ciano, magenta, giallo), strati da 0,08 mm. Pochi grammi.")
          : t("Serve una stampante a 4 colori. Base bianca, poi strati da 0,08 mm di ciano, magenta e giallo: il colore cambia a ogni strato. Riempimento al 100% (lo imposto io).")
      : mode === "litofania"
      ? t("Litofania: un solo filamento chiaro, strati da 0,12 mm e riempimento al 100% (li imposto io). Si guarda con una luce dietro.")
      : mode === "colori"
        ? t("Serve una stampante a 4 colori (AMS, ACE, 4 testine): nei primi millimetri il colore cambia a ogni strato. Strati da 0,1 mm e riempimento al 100% (li imposto io). Si guarda con una luce dietro.")
      : manual
        ? t("Cambio a mano: carica il filamento 1; la stampante si ferma a ogni cambio colore e tu metti il filamento successivo.")
        : t("Carica i filamenti negli slot nell'ordine indicato: dal più scuro al più chiaro. Strati da 0,12 mm e riempimento al 100% (li imposto io).");

  return (
    <Wizard
      steps={[
        {
          title: t("La foto"),
          canNext: params !== null,
          blockedHint: t("Carica prima una foto."),
          thumb: imageUrl || undefined,
          content: (
            <>
              <label>
                {t("Foto (PNG o JPEG)")}
                <input type="file" accept="image/png,image/jpeg,.png,.jpg,.jpeg" onChange={onFile} />
              </label>
              {fileError && <div className="status-err small">{fileError}</div>}
              {imageUrl && (
                <div className="photo-thumb">
                  <img src={imageUrl} alt="" />
                  <span className="muted small">{imageName}</span>
                </div>
              )}
              <ImageAssist
                key={uploads}
                style="foto"
                onBusy={setImageBusy}
                value={imageB64}
                onChange={(b64, url) => {
                  setImageB64(b64);
                  setImageUrl(url);
                  setImageName(t("Immagine creata con l'IA"));
                }}
              />
              <label>
                {t("Cosa vuoi stampare")}
                <div className="seg">
                  <button type="button" className={mode === "litofania" ? "active" : ""} onClick={() => { setMode("litofania"); setSuggest(null); }}>
                    {t("Litofania")}
                  </button>
                  <button type="button" className={mode === "colori" ? "active" : ""} onClick={() => { setMode("colori"); setSuggest(null); }}>
                    {t("Litofania a colori")}
                  </button>
                  <button type="button" className={mode === "strati" ? "active" : ""} onClick={() => { setMode("strati"); setSuggest(null); }}>
                    {t("Foto a strati (grigi)")}
                  </button>
                  <button type="button" className={mode === "mosaico" ? "active" : ""} onClick={() => { setMode("mosaico"); setSuggest(null); }}>
                    {t("Mosaico a colori")}
                  </button>
                  <button type="button" className={mode === "cmy" ? "active" : ""} onClick={() => { setMode("cmy"); setSuggest(null); }}>
                    {t("Foto a colori (luce normale)")}
                  </button>
                </div>
              </label>
              <div className="muted small">
                {mode === "mosaico"
                  ? t("La foto ridotta a pochi colori pieni (quelli delle tue bobine), stampata come una lastra piatta: effetto illustrazione o poster. Va bene su qualsiasi stampante multicolore.")
                  : mode === "cmy"
                    ? t("Una foto a colori da guardare con la luce normale: su una base bianca, strati sottili di ciano, magenta e giallo si sovrappongono e mescolano i colori. Prima conviene fare la stampa di prova dei filamenti.")
                  : mode === "litofania"
                  ? t("Una lastra sottile che, messa davanti a una luce, mostra la foto: dove la foto è scura la plastica è più spessa. Si stampa con un solo filamento, meglio bianco.")
                  : mode === "colori"
                    ? t("Come la litofania, ma a colori: sotto ci sono strati sottili di ciano, magenta e giallo che colorano la luce, sopra la lastra bianca che fa luci e ombre. Servono 4 filamenti e una stampante multicolore.")
                  : t("Un quadretto in rilievo che si guarda con la luce normale: il filamento cambia a certe altezze, dal più scuro al più chiaro, e più strato chiaro c'è sopra, più il punto è chiaro.")}
              </div>
              <div className="photo-soon">
                <div className="small"><strong>{t("Colori misti (stile FullSpectrum)")}</strong></div>
                <p className="muted small">
                  {t("Per dare a un modello 3D un colore nuovo mescolando due filamenti, o una sfumatura dal basso all'alto, usa la scheda Stampa: «Colore misto o sfumatura».")}{" "}
                  <Link to="/fdm?tab=stampa">{t("Apri la scheda Stampa")} →</Link>
                </p>
              </div>
            </>
          ),
        },
        {
          title: t("Aspetto"),
          content: (
            <>
              {mode === "litofania" && (
                <label>
                  {t("Forma")}
                    <div className="seg">
                      <button type="button" className={shape === "piatta" ? "active" : ""} onClick={() => setShape("piatta")}>
                        {t("Piatta")}
                      </button>
                      <button type="button" className={shape === "curva" ? "active" : ""} onClick={() => setShape("curva")}>
                        {t("Curva")}
                      </button>
                      <button type="button" className={shape === "cilindro" ? "active" : ""} onClick={() => setShape("cilindro")}>
                        {t("Lampada")}
                      </button>
                    </div>
                </label>
              )}
              <div className="guided-row">
                {mode === "strati" && (
                  <label>
                    {t("Quanti colori")}
                    <div className="seg">
                      {[2, 3, 4].map((n) => (
                        <button key={n} type="button" className={nColors === n ? "active" : ""} onClick={() => chooseColors(n)}>
                          {n}
                        </button>
                      ))}
                    </div>
                  </label>
                )}
                <label>
                  {mode === "litofania" && shape === "cilindro" ? t("Giro della lampada") : t("Larghezza")}
                  <select value={size} onChange={(e) => setSize(e.target.value)}>
                    {SIZES.map((s) => (
                      <option key={s} value={s}>
                        {s} mm
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              {mode === "litofania" && shape === "piatta" && (
                <label>
                  {t("Come stamparla")}
                  <div className="seg">
                    <button type="button" className={standing ? "active" : ""} onClick={() => setStanding(true)}>
                      {t("In piedi (più dettaglio)")}
                    </button>
                    <button type="button" className={!standing ? "active" : ""} onClick={() => setStanding(false)}>
                      {t("Sdraiata (più facile)")}
                    </button>
                  </div>
                </label>
              )}
              {mode === "litofania" && (
                <div className="muted small">
                  {shape === "cilindro"
                    ? t("Un cilindro da mettere sopra una lucina LED (mai una lampadina che scalda): la foto gira tutto intorno.")
                    : shape === "curva"
                      ? t("Una lastra ad arco: sta in piedi da sola e si illumina bene con una lucina dietro.")
                      : standing
                        ? t("Stampata in piedi i dettagli sono più fini; ha un piedino per non cadere.")
                        : t("Stampata sdraiata è più facile, ma i passaggi di tono sono un po' a gradini.")}
                </div>
              )}

              {mode === "mosaico" && (
                <>
                  <label>
                    {t("Quanti colori")}
                    <div className="seg">
                      {[2, 3, 4, 5, 6].map((n) => (
                        <button key={n} type="button" className={mN === n ? "active" : ""} onClick={() => setMN(n)}>
                          {n}
                        </button>
                      ))}
                    </div>
                  </label>
                  <div className="muted small">
                    {paletteBusy
                      ? t("Cerco i colori migliori per questa foto…")
                      : t("Colori presi dalla foto (dal più scuro al più chiaro); puoi cambiarli o usare quelli delle tue bobine:")}
                  </div>
                  <div className="guided-row photo-colors">
                    {mColors.map((c, i) => (
                      <label key={i}>
                        {i + 1}
                        <input
                          type="color"
                          value={c}
                          onChange={(e) => setMColors((cs) => cs.map((x, j) => (j === i ? e.target.value : x)))}
                        />
                      </label>
                    ))}
                  </div>
                  <div className="photo-spool">
                    <button className="btn btn-secondary" type="button" onClick={() => void paletteFromSpools()} disabled={paletteBusy || !imageB64}>
                      {t("Scegli fra le mie bobine")}
                    </button>
                    {palette?.configured === false && (
                      <div className="muted small">
                        {t("Non hai ancora bobine con il colore: aggiungile nella pagina")} <Link to="/magazzino">{t("Magazzino")}</Link>.
                      </div>
                    )}
                    {palette?.error_spoolman && <div className="status-err small">{palette.error_spoolman}</div>}
                    {palette?.suggestion && palette.suggestion.length > 0 && (
                      <>
                        <ul className="photo-spool-list">
                          {palette.suggestion.map((s, i) => (
                            <li key={s.id}>
                              <span className="legend-swatch" style={{ background: s.color }} /> <strong>{t("Slot {{n}}", { n: i + 1 })}</strong>:{" "}
                              {[s.vendor, s.material, s.name].filter(Boolean).join(" · ")}
                            </li>
                          ))}
                        </ul>
                        <button className="btn btn-ghost" type="button" onClick={() => setMColors(palette.suggestion!.map((s) => s.color))}>
                          {t("Usa questi colori")}
                        </button>
                      </>
                    )}
                    {palette?.configured && palette.suggestion?.length === 0 && !palette.error_spoolman && (
                      <div className="muted small">{t("Non hai abbastanza bobine di colori diversi.")}</div>
                    )}
                  </div>
                  <label>
                    {t("Lato della foto")}
                    <div className="seg">
                      <button type="button" className={faceDown ? "active" : ""} onClick={() => setFaceDown(true)}>
                        {t("Sul piatto (liscia)")}
                      </button>
                      <button type="button" className={!faceDown ? "active" : ""} onClick={() => setFaceDown(false)}>
                        {t("In alto")}
                      </button>
                    </div>
                  </label>
                  <div className="muted small">
                    {faceDown
                      ? t("La foto nasce sul piatto: viene liscia e lucida come il piatto, e i cambi colore sono solo nei primi strati.")
                      : t("La foto è sulla faccia di sopra: si vede subito, ma la superficie ha le righe degli strati.")}
                  </div>
                </>
              )}
              {mode === "cmy" && (
                <>
                  <div className="muted small">{t("Filamenti (meglio PLA dello stesso tipo; ciano, magenta e giallo un po' trasparenti):")}</div>
                  <div className="guided-row photo-colors">
                    {[t("Bianco"), t("Ciano"), t("Magenta"), t("Giallo")].map((l, i) => (
                      <label key={i}>
                        {l}
                        <input
                          type="color"
                          value={cmyColors[i]}
                          onChange={(e) => setCmyColors((cs) => cs.map((x, j) => (j === i ? e.target.value : x)))}
                        />
                      </label>
                    ))}
                  </div>
                  <div className="photo-calib">
                    <strong>{t("Trasparenza dei filamenti (TD)")}</strong>
                    <div className="muted small">
                      {t("Ciano {{c}} mm · magenta {{m}} mm · giallo {{y}} mm", { c: td[0], m: td[1], y: td[2] })}
                    </div>
                    {tdFromSpools && (
                      <div className="status-ok small">
                        {cmySpools.every((s) => s.td != null)
                          ? t("Presi dalle tue bobine.")
                          : t("In parte presi dalle tue bobine: quelle senza TD vanno misurate con la stampa di prova.")}
                      </div>
                    )}
                    {tdSaveMsg && <div className={`${tdSaveMsg.ok ? "status-ok" : "status-warn"} small`}>{tdSaveMsg.text}</div>}
                    {!calib ? (
                      <button className="btn btn-secondary" type="button" onClick={() => { setCalib(true); setGenerated(true); }}>
                        {t("Misurala con la stampa di prova")}
                      </button>
                    ) : (
                      <>
                        <ol className="muted small">
                          <li>{t("Stampa la prova al passo «Anteprima e stampa» (la vedi già qui a destra): tre file di 12 gradini su base bianca, ciano, magenta e giallo, e a destra di ogni fila un blocco pieno. Poi torna qui con «Cambia: aspetto».")}</li>
                          <li>{t("Guarda ogni fila alla luce normale: conta da sinistra il primo gradino che ha lo stesso colore del blocco pieno (le tacche bianche sono ai gradini 4, 8 e 12).")}</li>
                          <li>{t("Scrivi i tre numeri qui sotto.")}</li>
                        </ol>
                        <div className="guided-row">
                          {[t("Ciano"), t("Magenta"), t("Giallo")].map((l, i) => (
                            <label key={i}>
                              {t("{{c}}: gradino", { c: l })}
                              <input
                                type="number"
                                min={1}
                                max={12}
                                value={stepIn[i]}
                                onChange={(e) => setStepIn((s) => s.map((x, j) => (j === i ? e.target.value : x)))}
                              />
                            </label>
                          ))}
                        </div>
                        <div className="conn-actions">
                          <button className="btn btn-primary" type="button" onClick={() => void applySteps()}>
                            {t("Salva e torna alla foto")}
                          </button>
                          <button className="btn btn-ghost" type="button" onClick={() => setCalib(false)}>
                            {t("Annulla")}
                          </button>
                        </div>
                        <div className="muted small">{t("Se anche il gradino 12 è più chiaro del blocco, scrivi 12: il filamento è molto trasparente.")}</div>
                        <div className="muted small">
                          {cmySpools.length === 3
                            ? t("I valori verranno salvati anche sulle bobine {{ids}}.", {
                                ids: cmySpools.map((s) => s.name || s.material || "").join(", "),
                              })
                            : t("Prima premi «Proponi le mie bobine» e «Usa questi colori»: così i valori vengono salvati anche sulle bobine.")}
                        </div>
                      </>
                    )}
                  </div>
                </>
              )}
              {mode === "colori" && (
                <>
                  <label>
                    {t("Intensità dei colori")}
                    <div className="seg">
                      {[
                        [3, t("Tenui")],
                        [5, t("Normali")],
                        [7, t("Carichi")],
                      ].map(([n, l]) => (
                        <button key={n} type="button" className={colorLayers === n ? "active" : ""} onClick={() => setColorLayers(n as number)}>
                          {l}
                        </button>
                      ))}
                    </div>
                  </label>
                  <div className="muted small">{t("Filamenti (meglio PLA dello stesso tipo, chiari e un po' trasparenti):")}</div>
                  <div className="guided-row photo-colors">
                    {[t("Bianco"), t("Ciano"), t("Magenta"), t("Giallo")].map((l, i) => (
                      <label key={i}>
                        {l}
                        <input
                          type="color"
                          value={cmyw[i]}
                          onChange={(e) => setCmyw((cs) => cs.map((x, j) => (j === i ? e.target.value : x)))}
                        />
                      </label>
                    ))}
                  </div>
                </>
              )}
              {mode === "strati" && (
                <>
                  <div className="muted small">{t("Colori dal più scuro (sotto) al più chiaro (sopra):")}</div>
                  <div className="guided-row photo-colors">
                    {colors.map((c, i) => (
                      <label key={i}>
                        {i + 1}
                        <input
                          type="color"
                          value={c}
                          onChange={(e) => setColors((cs) => cs.map((x, j) => (j === i ? e.target.value : x)))}
                        />
                      </label>
                    ))}
                  </div>
                  <label>
                    {t("Cambio colore")}
                    <div className="seg">
                      <button type="button" className={!manual ? "active" : ""} onClick={() => setManual(false)}>
                        {t("Automatico")}
                      </button>
                      <button type="button" className={manual ? "active" : ""} onClick={() => setManual(true)}>
                        {t("A mano (pausa)")}
                      </button>
                    </div>
                  </label>
                  <div className="muted small">
                    {manual
                      ? t("La stampante si ferma alle altezze indicate e tu cambi il filamento: va bene anche con una stampante a un solo colore.")
                      : t("Per stampanti multicolore (AMS, ACE, più testine): cambia filamento da sola.")}
                  </div>
                </>
              )}

              {mode !== "mosaico" && (
              <div className="photo-spool">
                <button className="btn btn-secondary" type="button" onClick={() => void askSpoolman()} disabled={suggestBusy || !preview}>
                  {suggestBusy ? t("Cerco…") : t("Proponi le mie bobine")}
                </button>
                {suggest && !suggest.configured && (
                  <div className="muted small">
                    {t("Non hai ancora bobine con il colore: aggiungile nella pagina")} <Link to="/magazzino">{t("Magazzino")}</Link>.{" "}
                    {mode === "litofania"
                      ? t("Intanto: usa PLA bianco.")
                      : t("Intanto: usa nero, grigio e bianco dello stesso materiale.")}
                  </div>
                )}
                {suggest?.error && <div className="status-err small">{suggest.error}</div>}
                {suggest && suggest.configured && !suggest.error && suggest.suggestion.length === 0 && (
                  <div className="muted small">
                    {t("Fra le tue bobine non ne trovo abbastanza adatte (servono colori neutri, dal più scuro al più chiaro).")}
                  </div>
                )}
                {suggest && suggest.suggestion.length > 0 && (
                  <>
                    <ul className="photo-spool-list">
                      {suggest.suggestion.slice(0, mode === "litofania" ? 1 : mode === "colori" ? 4 : nColors).map((s, i) => (
                        <li key={s.id}>
                          <span className="legend-swatch" style={{ background: s.color }} />{" "}
                          <strong>{mode === "litofania" ? t("Slot 1") : t("Slot {{n}}", { n: i + 1 })}</strong>:{" "}
                          {[s.vendor, s.material, s.name].filter(Boolean).join(" · ")}
                          {s.remaining_g != null ? ` (${t("restano {{g}} g", { g: Math.round(s.remaining_g) })})` : ""}
                          {s.location ? ` · ${s.location}` : ""}
                          {s.enough === false && <span className="status-warn"> ⚠ {t("potrebbe non bastare")}</span>}
                        </li>
                      ))}
                    </ul>
                    <button className="btn btn-ghost" type="button" onClick={useSuggestion}>
                      {t("Usa questi colori")}
                    </button>
                  </>
                )}
              </div>
              )}

              <details className="gen-advanced">
                <summary>{t("Impostazioni avanzate")}</summary>
                {mode === "litofania" ? (
                  <>
                    <div className="guided-row">
                      <label>
                        {t("Spessore minimo (mm)")}
                        <input type="number" min={0.4} step={0.1} value={minT} onChange={(e) => setMinT(e.target.value)} />
                      </label>
                      <label>
                        {t("Spessore massimo (mm)")}
                        <input type="number" min={1} step={0.1} value={maxT} onChange={(e) => setMaxT(e.target.value)} />
                      </label>
                    </div>
                    {shape === "curva" && (
                      <label>
                        {t("Ampiezza dell'arco (gradi)")}
                        <input type="number" min={30} max={300} step={10} value={arc} onChange={(e) => setArc(e.target.value)} />
                      </label>
                    )}
                    <label className="check">
                      <input type="checkbox" checked={withFrame} onChange={(e) => setWithFrame(e.target.checked)} />{" "}
                      {t("Cornice di 3 mm")}
                    </label>
                    <label>
                      {t("Colore del filamento (per l'anteprima)")}
                      <input type="color" value={lithoColor} onChange={(e) => setLithoColor(e.target.value)} />
                    </label>
                  </>
                ) : mode === "mosaico" ? (
                  <>
                    <label>
                      {t("Dettaglio (lato del tassello)")}
                      <div className="seg">
                        {["0.4", "0.5", "0.8"].map((v) => (
                          <button key={v} type="button" className={mPixel === v ? "active" : ""} onClick={() => setMPixel(v)}>
                            {v.replace(".", ",")} mm
                          </button>
                        ))}
                      </div>
                    </label>
                    <label className="check">
                      <input type="checkbox" checked={dither} onChange={(e) => setDither(e.target.checked)} />{" "}
                      {t("Puntinatura (più sfumature, ma puntini piccoli che a volte non vengono)")}
                    </label>
                    <label>
                      {t("Spessore della lastra (mm)")}
                      <input type="number" min={1} max={10} step={0.2} value={mThick} onChange={(e) => setMThick(e.target.value)} />
                    </label>
                    <label className="check">
                      <input type="checkbox" checked={withFrame} onChange={(e) => setWithFrame(e.target.checked)} />{" "}
                      {t("Cornice di 3 mm")}
                    </label>
                  </>
                ) : mode === "cmy" ? (
                  <>
                    <label className="check">
                      <input type="checkbox" checked={withFrame} onChange={(e) => setWithFrame(e.target.checked)} />{" "}
                      {t("Cornice di 3 mm")}
                    </label>
                    <div className="guided-row">
                      {[t("TD ciano (mm)"), t("TD magenta (mm)"), t("TD giallo (mm)")].map((l, i) => (
                        <label key={i}>
                          {l}
                          <input
                            type="number"
                            min={0.1}
                            max={10}
                            step={0.08}
                            value={td[i]}
                            onChange={(e) => {
                              const v = Number.parseFloat(e.target.value);
                              if (Number.isFinite(v) && v > 0) saveTd(td.map((x, j) => (j === i ? v : x)));
                            }}
                          />
                        </label>
                      ))}
                    </div>
                  </>
                ) : mode === "colori" ? (
                  <label className="check">
                    <input type="checkbox" checked={withFrame} onChange={(e) => setWithFrame(e.target.checked)} />{" "}
                    {t("Cornice di 3 mm")}
                  </label>
                ) : (
                  <div className="guided-row">
                    <label>
                      {t("Base del primo colore (mm)")}
                      <input type="number" min={0.2} step={0.12} value={base} onChange={(e) => setBase(e.target.value)} />
                    </label>
                    <label>
                      {t("Altezza massima (mm)")}
                      <input type="number" min={1} step={0.12} value={height} onChange={(e) => setHeight(e.target.value)} />
                    </label>
                  </div>
                )}
                {(mode === "litofania" || mode === "strati") && (
                  <label className="check">
                    <input type="checkbox" checked={negative} onChange={(e) => setNegative(e.target.checked)} />{" "}
                    {t("Inverti chiari e scuri (negativo)")}
                  </label>
                )}
              </details>
            </>
          ),
        },
      ]}
      finishLabel={t("Crea l'anteprima 3D")}
      onFinal={() => setGenerated(true)}
      final={{
        title: t("Anteprima e stampa"),
        content: (
          <GeneratorPrint
            step={3}
            ready={ready}
            notReadyHint={previewError ? t("Prima correggi l'errore dell'anteprima.") : t("Carica prima una foto (passo 1).")}
            colors={printColors}
            colorLabels={labels}
            colorNote={note}
            createJob={(machineId, fp) => api.photoJob(params!, machineId, fp)}
          />
        ),
      }}
      aside={
        <div className="gen-stage">
          <div className="gen-follow">
            <div className="panel gen-preview">
              <h3>
                {t("Anteprima")}{" "}
                {previewBusy && preview && (
                  <span className="muted small">
                    <span className="busy-spin busy-spin-sm" aria-hidden="true" /> {t("aggiorno…")}
                  </span>
                )}
              </h3>
              {previewError ? <div className="status-err">{previewError}</div> : null}
              {imageBusy ? (
                <BusyIndicator
                  label={t("L'IA sta creando l'immagine…")}
                  expectedS={lastSecs()}
                  hint={t("Quando è pronta, l'immagine prende il posto della foto e puoi andare avanti.")}
                />
              ) : !preview && !previewError && params && imageUrl && (!generated || previewBusy) ? (
                <div className="wizard-photo">
                  {generated ? (
                    <BusyIndicator label={t("Creo l'anteprima 3D…")} expectedS={readSecs(mode)} />
                  ) : (
                    <div className="empty">
                      <div className="empty-title">{t("L'anteprima 3D si crea alla fine")}</div>
                      <div className="empty-sub">
                        {t("Scegli tutto nei passi, poi premi «Crea l'anteprima 3D»: dopo, ogni modifica aggiorna l'anteprima da sola.")}
                      </div>
                    </div>
                  )}
                  <figure>
                    <img src={imageUrl} alt="" />
                    <figcaption className="muted small">{t("La tua foto")}</figcaption>
                  </figure>
                </div>
              ) : !preview && !previewError && generated && previewBusy ? (
                <BusyIndicator label={t("Creo l'anteprima 3D…")} expectedS={readSecs(mode)} />
              ) : preview ? (
                <div style={previewError ? { opacity: 0.4 } : undefined}>
                  <div className="photo-preview">
                    <div>
                      <StlPreview
                        stlB64={preview.stl_b64}
                        parts={
                          (mode === "colori" || mode === "mosaico" || mode === "cmy") && preview.parts_stl_b64
                            ? preview.parts_stl_b64
                                .map((b, i) => ({ stlB64: b, colorHex: (mode === "colori" ? cmyw : mode === "mosaico" ? mColors : cmyColors)[i] }))
                                .filter((x) => x.stlB64 !== "")
                            : [{ stlB64: preview.stl_b64, colorHex: mode === "litofania" ? lithoColor : "#9aa3b2" }]
                        }
                        height="340px"
                        zUp={mode === "litofania" && (shape !== "piatta" || standing)}
                      />
                    </div>
                    <figure>
                      <img src={"data:image/png;base64," + preview.sim_png_b64} alt="" />
                      <figcaption className="muted small">
                        {mode === "litofania" || mode === "colori"
                          ? t("Come apparirà con una luce dietro (simulazione)")
                          : mode === "cmy" && calib
                            ? t("La prova come dovrebbe venire con i TD di adesso")
                            : t("Come apparirà (simulazione approssimata)")}
                      </figcaption>
                    </figure>
                  </div>
                  {mode === "mosaico" && preview.error != null && (
                    <div className={preview.error < 10 ? "status-ok small" : preview.error < 18 ? "muted small" : "hint-warn"}>
                      {preview.error < 10
                        ? t("Colori fedeli alla foto (differenza media {{e}}).", { e: preview.error })
                        : preview.error < 18
                          ? t("Colori abbastanza fedeli (differenza media {{e}}): con un colore in più migliora.", { e: preview.error })
                          : t("Colori lontani dalla foto (differenza media {{e}}): aggiungi colori (2-6) o scegli colori più vicini a quelli della foto.", { e: preview.error })}
                    </div>
                  )}
                  <div className="muted">
                    {t("Pezzo {{w}} × {{d}} × {{h}} mm", { w: preview.width_mm, d: preview.depth_mm, h: preview.height_mm })}
                    {" · "}
                    {mode === "litofania"
                      ? t("circa {{g}} g di filamento", { g: Math.round(grams[0] ?? 0) })
                      : grams.map((g, i) => t("filamento {{n}}: {{g}} g", { n: i + 1, g: Math.max(1, Math.round(g)) })).join(" · ")}
                  </div>
                  {preview.changes && preview.changes.length > 0 && (
                    <ul className="muted small photo-changes">
                      {preview.changes.map((c) => (
                        <li key={c.z}>
                          {manual
                            ? t("a {{z}} mm la stampante si ferma: metti il filamento {{n}}", { z: fmt(c.z), n: c.filament })
                            : t("da {{z}} mm: filamento {{n}}", { z: fmt(c.z), n: c.filament })}
                        </li>
                      ))}
                    </ul>
                  )}
                  <details className="gen-downloads">
                    <summary>{t("Scarica il modello (per usarlo in un altro programma)")}</summary>
                    <button className="btn btn-ghost" type="button" onClick={() => void download()} disabled={downloadBusy}>
                      {downloadBusy ? t("Preparo il file…") : t("3MF completo ({{name}})", { name: preview.filename })}
                    </button>
                  </details>
                </div>
              ) : !previewError ? (
                <div className="empty">
                  <div className="empty-title">{t("Carica una foto")}</div>
                  {mode === "cmy" && (
                    <div className="empty-sub">{t("Per la stampa di prova dei filamenti non serve la foto: premi «Misurala con la stampa di prova».")}</div>
                  )}
                  <div className="empty-sub">{t("Funzionano meglio le foto nitide e ben contrastate, con il soggetto grande. L'anteprima si aggiorna da sola.")}</div>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      }
    />
  );
}
