import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { pickKind, prefillValues, useDeepText } from "../../components/deepLink";
import { useTranslation } from "react-i18next";
import { api, type RetroField, type RetroKind, type RetroPreview, type RetroRequest } from "../../api/client";
import { KindStep } from "../../components/Guided";
import Wizard, { type WizardStep } from "../../components/Wizard";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";
import OptionalModelGate from "../../components/OptionalModelGate";
import LocalMapsPanel from "../../components/LocalMapsPanel";
import MapZoneStep, { MAP_KINDS, MapZoneView, ZONE_KEYS, useZoneCheck, zoneKey } from "../../components/MapZoneStep";
import ImageAssist, { assistStyle, lastSecs } from "./ImageAssist";
import IdeaThumb from "../../components/IdeaThumb";
import BusyIndicator from "../../components/BusyIndicator";
import TouchUp, { OP_COLOR, TOOL_OP, parseEdits, toField, toMm, type Edit, type Tool } from "./TouchUp";
import type { Vec3 } from "./StlPreview";
import FigureGallery from "./FigureGallery";
import PartColors from "./PartColors";
import { Link } from "react-router-dom";
import { plateStore, smallThumb } from "./plateStore";

// Scheda "Insegne e retrò" (2026-11-20, engine fdm/signs3d): insegna neon,
// portachiavi videogioco, targa, poster "Ricercato", tramonto anni '80,
// insegna da spiaggia, supporto per controller. I campi arrivano
// dall'engine (GET /api/fdm/retro/kinds): un solo componente per tutti.
// Passi: 1 cosa fare, 2 cosa scrivere e aspetto, colori, 3 Stampalo.
// Idee «Dalle foto» (2026-11-25, docs/roadmap.md): pagina a passi
// 1 idea, 2 la foto, 3 forma e misure, 4 colori, 5 Stampalo; i colori in
// una sola scelta (1-4) e, con «Presi dalla foto», campioni da guardare
// (prima i selettori restavano modificabili e l'anteprima dopo li
// sovrascriveva). Dopo «Crea il modello 3D», nel passo finale, «Ritocca il
// modello 3D» (TouchUp.tsx, 2026-11-26) per le idee che hanno i ritocchi.

const AUTO_PREVIEW_MS = 700;
const MAX_MB = 15;
type Values = Record<string, string | number>;

function defaults(k: RetroKind): Values {
  const v: Values = {};
  for (const f of k.fields) v[f.key] = f.default;
  return v;
}

// quanto ci ha messo l'ultima anteprima di questa idea con questo dettaglio
// (per la barra dell'attesa del modello 3D), solo su questo browser
function previewKey(kind: string, values: Values): string {
  return `orcaforge.preview.secs.${kind}.${values.quality ?? ""}`;
}
function readSecs(key: string): number | undefined {
  try {
    const v = Number(window.localStorage.getItem(key));
    return v > 0 ? v : undefined;
  } catch {
    return undefined;
  }
}

function visible(f: RetroField, values: Values): boolean {
  if (!f.show_if) return true;
  return Object.entries(f.show_if).every(([k, opts]) => opts.includes(String(values[k])));
}

// Strumenti con una scheda tutta loro ma elencati fra le idee, nel gruppo
// «Giochi» (2026-12-10, richiesta dell'utente: meno schede in alto).
export type RetroTool = "kit" | "mattoncini" | "strati";
const TOOL_IDEAS: { id: RetroTool; label: string; desc: string; group: string }[] = [
  { id: "kit", label: "Kit card da montare", desc: "Un modellino con i pezzi attaccati alla cornice: li stacchi e li incastri. Pronti o fatti da te.", group: "Giochi" },
  { id: "mattoncini", label: "Mattoncini da una foto", desc: "Da una foto a un set di piastrine da costruzione, con le istruzioni.", group: "Giochi" },
  { id: "strati", label: "Quadro a strati con la luce", desc: "Un'immagine divisa in lastre una dietro l'altra, in una base con la striscia LED.", group: "Arredo e luci" },
];

export default function RetroGenerator({ initialKind, onOpenTool }: { initialKind?: string; onOpenTool?: (t: RetroTool) => void } = {}) {
  const { t } = useTranslation();
  const prefill = useDeepText();
  const [kinds, setKinds] = useState<RetroKind[]>([]);
  const [loadError, setLoadError] = useState("");
  const [kindId, setKindId] = useState("");
  // passo 1 aperto finche' non si sceglie (gia' chiuso se l'idea arriva dal link)
  const [picking, setPicking] = useState(!initialKind);
  const [values, setValues] = useState<Values>({});
  const [colors, setColors] = useState<string[]>([]);
  const [multicolor, setMulticolor] = useState(true);
  const [copies, setCopies] = useState(1);
  const [preview, setPreview] = useState<RetroPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [downloadBusy, setDownloadBusy] = useState(false);
  // aggiunto al piatto con più oggetti (scheda «Piatto»): mostra il link
  const [addedToPlate, setAddedToPlate] = useState(false);
  // anteprime delle immagini caricate (per campo), solo per l'interfaccia
  const [imageUrls, setImageUrls] = useState<Record<string, string>>({});
  // la foto vera caricata (prima del pupazzetto disegnato dall'IA): resta
  // accanto all'anteprima, per vedere da dove si è partiti
  const [originalUrls, setOriginalUrls] = useState<Record<string, string>>({});
  const [fileError, setFileError] = useState("");
  // idee con un modello facoltativo (oggetto 3D da foto): pronto o no
  const [modelReady, setModelReady] = useState(false);
  // quante foto caricate: rimette da capo l'aiuto con l'IA (ImageAssist)
  const [uploads, setUploads] = useState(0);
  // i colori mostrati sono quelli presi dalla foto dall'ultima anteprima
  const [autoColors, setAutoColors] = useState(false);
  // idee da foto: passo mostrato (2 foto, 3 forma, 4 colori, 5 anteprima e
  // stampa) e se il modello 3D è già stato creato: prima di «Crea il modello
  // 3D» niente anteprime (si sceglie tutto, poi si genera una volta sola)
  const [generated, setGenerated] = useState(false);
  // l'IA sta creando l'immagine (aiuto sotto la foto): l'anteprima lo mostra
  const [imageBusy, setImageBusy] = useState(false);
  // ritocchi del modello 3D: cosa fa il clic, pennello (raggio mm) e i
  // ritocchi già nell'anteprima mostrata (gli altri si vedono come sfere)
  const [tool, setTool] = useState<Tool>("vista");
  const [brush, setBrush] = useState(6);
  const [appliedEdits, setAppliedEdits] = useState("");

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    api
      .retroKinds()
      .then((r) => {
        if (!alive.current) return;
        setKinds(r.kinds);
        const first = pickKind(r.kinds, initialKind);
        if (first) {
          choose(first);
          if (prefill) setValues((v) => prefillValues(first, v, prefill));
        }
      })
      .catch(() => {
        if (alive.current) setLoadError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova."));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const kind = kinds.find((k) => k.id === kindId) ?? null;
  // modello facoltativo che serve davvero (pupazzetto: TripoSR solo con la forma "ia")
  const needModel =
    kind?.model &&
    (!kind.model_if ||
      Object.entries(kind.model_if).every(([k, opts]) =>
        opts.includes(String(values[k] ?? kind.fields.find((f) => f.key === k)?.default ?? "")),
      ))
      ? kind.model
      : undefined;
  const photoFlow = kind?.group === "Dalle foto";
  // mappe: finché si sceglie la zona niente anteprima; se la zona cambia,
  // quella di prima non vale più
  const [wizStep, setWizStep] = useState(0);
  const isMap = !!kind && MAP_KINDS.includes(kind.id);
  const zone = useZoneCheck(isMap ? kind?.fields : undefined, values);
  const zoneNow = isMap ? zoneKey(values) : "";
  useEffect(() => {
    if (!zoneNow) return;
    setPreview(null);
    setPreviewError("");
  }, [zoneNow]);

  function choose(k: RetroKind) {
    setKindId(k.id);
    setValues(defaults(k));
    setColors(k.colors.map((c) => c.default));
    setImageUrls({});
    setOriginalUrls({});
    setFileError("");
    setPreview(null);
    setPreviewError("");
    setAutoColors(false);
    setMulticolor(true);
    setGenerated(false);
    setTool("vista");
    setAppliedEdits("");
  }

  function set(key: string, v: string | number) {
    // foto nuova: i ritocchi a mano erano per l'oggetto di prima
    const photo = kind?.fields.some((f) => f.key === key && f.type === "image") && "edits" in values;
    setValues((cur) => ({ ...cur, [key]: v, ...(photo ? { edits: "" } : {}) }));
  }

  // manca un'immagine obbligatoria (fra i campi visibili): niente anteprima
  const missingImage = kind
    ? kind.fields.some((f) => f.type === "image" && f.required && visible(f, values) && !values[f.key])
    : false;

  const request = useMemo<RetroRequest | null>(() => {
    if (!kind || missingImage || (needModel && !modelReady)) return null;
    if (photoFlow && !generated) return null;
    if (isMap && (wizStep === 0 || !zone.ok)) return null;
    return { kind: kind.id, params: values, colors, multicolor, copies };
  }, [kind, values, colors, multicolor, copies, missingImage, modelReady, needModel, photoFlow, generated, isMap, wizStep, zone.ok]);

  useEffect(() => {
    if (!request) return;
    let cancelled = false;
    const h = window.setTimeout(async () => {
      setPreviewBusy(true);
      const t0 = Date.now();
      try {
        const r = await api.retroPreview(request);
        try {
          // solo la prima creazione (gli aggiornamenti dopo sono più veloci)
          if (!preview) window.localStorage.setItem(previewKey(request.kind, request.params), String((Date.now() - t0) / 1000));
        } catch {
          /* niente memoria del browser: la barra mostra solo il tempo */
        }
        if (cancelled || !alive.current) return;
        setPreview(r);
        setPreviewError("");
        setAppliedEdits(String(request.params.edits ?? ""));
        // colori presi dalla foto: li mostro (solo se cambiano, niente giri)
        if (r.colors && r.colors.join() !== colors.join()) setColors(r.colors);
        setAutoColors(!!r.colors);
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request]);

  function onFile(key: string, e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setFileError("");
    if (!/\.(png|jpe?g)$/i.test(f.name) && !/^image\/(png|jpeg)$/.test(f.type)) {
      setFileError(t("Carica un'immagine PNG o JPEG."));
      return;
    }
    if (f.size > MAX_MB * 1024 * 1024) {
      setFileError(t("L'immagine è troppo grande (massimo {{mb}} MB).", { mb: MAX_MB }));
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result || "");
      const comma = url.indexOf(",");
      setImageUrls((cur) => ({ ...cur, [key]: url }));
      setOriginalUrls((cur) => ({ ...cur, [key]: url }));
      set(key, comma >= 0 ? url.slice(comma + 1) : "");
      // foto nuova: l'aiuto con l'IA riparte da questa
      setUploads((n) => n + 1);
    };
    reader.readAsDataURL(f);
  }

  // l'idea com'è adesso va nel piatto con più oggetti (scheda «Piatto»)
  async function addToPlate() {
    if (!request || !preview || !kind) return;
    const thumb = await smallThumb(preview.view_png_b64);
    plateStore.add({
      title: kind.label,
      subtitle: preview.filename.replace(/\.[^.]+$/, "").replace(/_/g, " "),
      thumb,
      spec: {
        source: "idea",
        kind: request.kind,
        params: request.params,
        colors: request.colors,
        multicolor: request.multicolor,
        label: t(kind.label),
        copies: request.copies,
      },
    });
    if (alive.current) setAddedToPlate(true);
  }

  useEffect(() => setAddedToPlate(false), [request]);

  async function download() {
    if (!request) return;
    setDownloadBusy(true);
    try {
      const blob = await api.retroModel(request);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = preview?.filename ?? "pezzo.3mf";
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setDownloadBusy(false);
    }
  }

  function renderField(f: RetroField) {
    const v = values[f.key] ?? f.default;
    if (f.type === "image") {
      return (
        <div key={f.key}>
          <label>
            {t(f.label)}
            <input type="file" accept="image/png,image/jpeg,.png,.jpg,.jpeg" onChange={(e) => onFile(f.key, e)} />
          </label>
          {f.help && <div className="muted small">{t(f.help)}</div>}
          {fileError && <div className="status-err small">{fileError}</div>}
          {imageUrls[f.key] && (
            <div className="photo-thumb">
              <img src={imageUrls[f.key]} alt="" />
            </div>
          )}
          {assistStyle(f.assist) && (
            <ImageAssist
              key={`${kindId}:${f.key}:${uploads}`}
              style={assistStyle(f.assist) ?? undefined}
              onBusy={setImageBusy}
              value={String(values[f.key] || "")}
              onChange={(b64, url) => {
                setImageUrls((cur) => ({ ...cur, [f.key]: url }));
                set(f.key, b64);
              }}
              onDetails={(d) =>
                // i dettagli del pupazzetto nei campi del kit con lo stesso nome
                setValues((cur) => {
                  const nv = { ...cur };
                  for (const [k, v] of Object.entries(d)) {
                    const fd = kind?.fields.find((x) => x.key === k);
                    if (fd?.options?.some((o) => o[0] === v)) nv[k] = v;
                  }
                  return nv;
                })
              }
            />
          )}
        </div>
      );
    }
    if (f.type === "text") {
      return (
        <label key={f.key}>
          {t(f.label)}
          <input type="text" value={String(v)} maxLength={f.max} onChange={(e) => set(f.key, e.target.value)} />
        </label>
      );
    }
    if (f.type === "number") {
      return (
        <label key={f.key}>
          {t(f.label)}
          <input
            type="number"
            min={f.min}
            max={f.max}
            step={f.step}
            value={String(v)}
            onChange={(e) => set(f.key, e.target.value)}
          />
        </label>
      );
    }
    const opts = f.options ?? [];
    if (opts.length <= 4) {
      return (
        <label key={f.key}>
          {t(f.label)}
          <div className="seg">
            {opts.map(([val, lab]) => (
              <button key={val} type="button" className={String(v) === val ? "active" : ""} onClick={() => set(f.key, val)}>
                {t(lab)}
              </button>
            ))}
          </div>
        </label>
      );
    }
    return (
      <label key={f.key}>
        {t(f.label)}
        <select value={String(v)} onChange={(e) => set(f.key, e.target.value)}>
          {opts.map(([val, lab]) => (
            <option key={val} value={val}>
              {t(lab)}
            </option>
          ))}
        </select>
      </label>
    );
  }

  const groups = useMemo(() => {
    const g: { name: string; items: RetroKind[] }[] = [];
    for (const k of kinds) {
      const cur = g.find((x) => x.name === k.group);
      if (cur) cur.items.push(k);
      else g.push({ name: k.group, items: [k] });
    }
    // «Stencil e decorazioni» accanto a «Cucina»: con i gruppi affiancati
    // si recupera una riga (2026-11-25, richiesta dell'utente)
    const st = g.findIndex((x) => x.name === "Stencil e decorazioni");
    const cu = g.findIndex((x) => x.name === "Cucina");
    if (st > cu + 1 && cu >= 0) g.splice(cu + 1, 0, ...g.splice(st, 1));
    if (onOpenTool && g.length && !g.some((x) => x.name === "Giochi")) g.push({ name: "Giochi", items: [] });
    return g;
  }, [kinds, onOpenTool]);

  const shown = kind ? kind.fields.filter((f) => visible(f, values) && !f.hidden) : [];
  const basic = shown.filter((f) => !f.advanced);
  const advanced = shown.filter((f) => f.advanced);
  const ready = request !== null && preview !== null && !previewError;
  // colori in uso: tutti, o i primi N se l'idea ha un campo "quanti colori"
  const nColors = kind
    ? kind.colors_field
      ? Math.max(1, Math.min(kind.colors.length, Number(values[kind.colors_field] ?? kind.fields.find((f) => f.key === kind.colors_field)?.default) || kind.colors.length))
      : kind.colors.length
    : 0;
  const kindColors = kind ? kind.colors.slice(0, nColors) : [];
  const printColors = kind ? (multicolor ? colors.slice(0, nColors) : [colors[0]]) : null;
  const labels = kind
    ? multicolor
      ? kindColors.map((c, i) => t("filamento {{n}}: {{what}}", { n: i + 1, what: t(c.label).toLowerCase() }))
      : [t("filamento 1: tutto il pezzo")]
    : undefined;
  // oggetti di un solo colore (formina, timbro...): niente scelta ne' nota
  const single = (kind?.colors.length ?? 0) <= 1;
  // quanti passi dopo «Cosa vuoi fare» prima di anteprima e stampa
  const wstepCount = (photoFlow ? (single ? 2 : 3) : single ? 1 : 2) + (isMap ? 1 : 0);
  const note = kind && single
    ? ""
    : kind
    ? multicolor
      ? t("Stampa a {{n}} colori: carica i filamenti negli slot da 1 a {{n}} nell'ordine indicato. Con una stampante a un solo colore scegli «Un colore».", { n: nColors })
      : t("Un solo filamento: le scritte e i disegni restano in rilievo, si vedono per l'ombra.")
    : undefined;
  const tall = kind?.id === "controller" || kind?.id === "vaso" || kind?.id === "lampada" || kind?.id === "oggetto3d" || kind?.id === "pupazzetto";

  // idee da foto: pagina a passi, colori in una sola scelta
  const countField = kind?.colors_field ? kind.fields.find((f) => f.key === kind.colors_field) : undefined;
  const paletteField = shown.find((f) => f.key === "palette");
  // pupazzetto: colore di ogni parte (campo nascosto, si sceglie dai quadratini)
  const partsField = kind ? kind.fields.find((f) => f.key === "parti" && visible(f, values)) : undefined;
  const colorKeys = new Set([kind?.colors_field, "palette"]);
  const photoFields = basic.filter((f) => f.type === "image" || f.section === "foto");
  // la foto scelta (caricata o creata con l'IA): resta in vista in ogni passo
  const photoField = kind?.fields.find((f) => f.type === "image" && visible(f, values));
  const photoUrl = photoField && values[photoField.key] ? imageUrls[photoField.key] : undefined;
  const isTouch = (f: RetroField) => (f.section ?? "").startsWith("ritocchi");
  const shapeAll = basic.filter((f) => !photoFields.includes(f) && !colorKeys.has(f.key) && !isTouch(f));
  // pupazzetto a kit: le parti si scelgono dalle miniature (FigureGallery)
  const galleryFields = shapeAll.filter((f) => f.gallery);
  const shapeFields = shapeAll.filter((f) => !f.gallery);
  const touchFields = kind ? kind.fields.filter((f) => isTouch(f) && visible(f, values)) : [];

  // ---- ritocchi a mano: clic sul modello -> [op, x, y, z, r] nel modello
  const frame = preview?.edit_frame ?? null;
  const edits = parseEdits(values.edits);
  const setEdits = (e: Edit[]) => set("edits", e.length ? JSON.stringify(e) : "");
  const r4 = (x: number) => Math.round(x * 10000) / 10000;
  const onPick =
    touchFields.length > 0 && tool !== "vista" && frame && !previewError
      ? (mm: Vec3) => {
          const p = toField(frame, mm);
          setEdits([...edits, [TOOL_OP[tool as Exclude<Tool, "vista">], r4(p[0]), r4(p[1]), r4(p[2]), r4(brush / frame.k)]]);
        }
      : undefined;
  // sfere per i ritocchi non ancora nell'anteprima mostrata
  const applied = new Set(parseEdits(appliedEdits).map((e) => e.join()));
  const marks = frame
    ? edits
        .filter((e) => !applied.has(e.join()))
        .map((e) => ({ p: toMm(frame, [e[1], e[2], e[3]]), r: e[4] * frame.k, color: OP_COLOR[e[0]] ?? "#888" }))
    : undefined;
  const countOpts = kind
    ? Array.from(new Set(["1", ...(countField?.options?.map((o) => o[0]) ?? [String(kind.colors.length)])]))
    : [];
  const curCount = multicolor ? String(nColors) : "1";
  const oneColor = curCount === "1";
  const fromPhoto = !!paletteField && String(values.palette ?? paletteField.default) === "foto" && !oneColor;
  const hasPhoto = !!kind && !missingImage && (!needModel || modelReady);

  function pickCount(n: string) {
    if (countField && (countField.options ?? []).some((o) => o[0] === n)) {
      setMulticolor(true);
      set(countField.key, n);
    } else {
      setMulticolor(n !== "1");
    }
  }

  const photoColors = kind && (
    <>
      <label>
        {t("Quanti colori")}
        <div className="seg seg-wrap">
          {countOpts.map((n) => (
            <button key={n} type="button" className={curCount === n ? "active" : ""} onClick={() => pickCount(n)}>
              {n === "1" ? t("Un colore") : t("{{n}} colori", { n })}
            </button>
          ))}
        </div>
      </label>
      {nColors > 4 && countField?.help && <div className="muted small">{t(countField.help)}</div>}
      {fromPhoto ? (
        <div className="retro-auto-colors">
          <div className="muted small">{t("Colori presi dalla foto:")}</div>
          {autoColors ? (
            <div className="retro-colors">
              {kindColors.map((c, i) => (
                <span key={c.label} className="retro-color">
                  <span className="retro-swatch" style={{ background: colors[i] ?? c.default }} />
                  <span>{`${i + 1}. ${colors[i] ?? c.default}`}</span>
                </span>
              ))}
            </div>
          ) : (
            <div className="muted small">{t("Li vedi qui appena è pronta l'anteprima.")}</div>
          )}
          <button type="button" className="btn btn-ghost" disabled={!autoColors} onClick={() => set("palette", "miei")}>
            {t("Cambiali")}
          </button>
        </div>
      ) : (
        <>
          <div className="retro-colors">
            {(oneColor ? kind.colors.slice(0, 1) : kindColors).map((c, i) => (
              <label key={c.label} className="retro-color">
                <input
                  type="color"
                  value={colors[i] ?? c.default}
                  onChange={(e) => setColors((cur) => cur.map((x, j) => (j === i ? e.target.value : x)))}
                />
                <span>{oneColor ? t("Colore del pezzo") : `${i + 1}. ${t(c.label)}`}</span>
              </label>
            ))}
          </div>
          {paletteField && !oneColor && (
            <button type="button" className="link-btn" onClick={() => set("palette", "foto")}>
              {t("Usa di nuovo i colori presi dalla foto")}
            </button>
          )}
        </>
      )}
      {partsField && !oneColor && (
        <PartColors
          parts={preview?.extra?.parts ?? null}
          colors={colors.slice(0, nColors)}
          value={String(values[partsField.key] ?? "")}
          onChange={(v) => set(partsField.key, v)}
        />
      )}
    </>
  );

  const advancedBox = (
    <details className="gen-advanced">
      <summary>{t("Impostazioni avanzate")}</summary>
      {advanced.map(renderField)}
      <label>
        {t("Copie sul piatto")}
        <input
          type="number"
          min={1}
          max={50}
          value={copies}
          onChange={(e) => setCopies(Math.max(1, Math.min(50, Number.parseInt(e.target.value, 10) || 1)))}
        />
      </label>
    </details>
  );

  const kindStep = (
    <KindStep
      n={1}
      open={picking}
      label={kind ? t(kind.label) : undefined}
      desc={kind ? t(kind.desc) : undefined}
      onReopen={() => setPicking(true)}
    >
      {groups.map((g) => (
        <div key={g.name} className="retro-group">
          <div className="muted small">{t(g.name)}</div>
          <div className="retro-kinds">
            {g.items.map((k) => (
              <button
                key={k.id}
                type="button"
                className={k.id === kindId ? "retro-kind active" : "retro-kind"}
                onClick={() => {
                  if (k.id !== kindId) choose(k);
                  setPicking(false);
                }}
              >
                <IdeaThumb process="fdm" id={k.id} />{t(k.label)}
              </button>
            ))}
            {onOpenTool
              ? TOOL_IDEAS.filter((x) => x.group === g.name).map((x) => (
                  <button key={x.id} type="button" className="retro-kind" title={t(x.desc)} onClick={() => onOpenTool(x.id)}>
                    <IdeaThumb process="fdm" id={"tool_" + x.id} />{t(x.label)}
                  </button>
                ))
              : null}
          </div>
        </div>
      ))}
    </KindStep>
  );

  // pannello di stampa: a destra sotto l'anteprima; nelle idee da foto al
  // passo 5, nella colonna di sinistra (sotto l'anteprima finiva fuori vista)
  const printPanel = (
    <GeneratorPrint
      step={2 + wstepCount}
      ready={ready}
      notReadyHint={
        previewError
          ? t("Prima correggi l'errore dell'anteprima.")
          : needModel && !modelReady
            ? t("Prima scarica il modello (passo 2).")
            : missingImage
            ? t("Carica prima l'immagine (passo 2).")
            : t("Aspetta l'anteprima (passo 2).")
      }
      colors={printColors}
      colorLabels={labels}
      colorNote={note}
      createJob={(machineId, fp) => api.retroJob(request!, machineId, fp)}
    />
  );

  const stage = (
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
          ) : preview ? (
            <div style={previewError ? { opacity: 0.4 } : undefined}>
              <div
                className={`photo-preview${photoField && originalUrls[photoField.key] && originalUrls[photoField.key] !== imageUrls[photoField.key] ? " with-original" : isMap ? " with-zone" : ""}`}
              >
                <div>
                  <StlPreview
                    stlB64={preview.parts[0]?.stl_b64 ?? ""}
                    parts={preview.parts.map((p) => ({ stlB64: p.stl_b64, colorHex: p.color }))}
                    height={touchFields.length ? "420px" : "340px"}
                    zUp={tall}
                    onPick={onPick}
                    marks={marks}
                    keepView={touchFields.length > 0}
                  />
                  {onPick && (
                    <div className="muted small">
                      {t("Clic sul modello: {{what}}. Trascina per girare la vista.", {
                        what: tool === "togli" ? t("togli") : tool === "aggiungi" ? t("aggiungi") : t("liscia"),
                      })}
                    </div>
                  )}
                </div>
                {photoField && originalUrls[photoField.key] && originalUrls[photoField.key] !== imageUrls[photoField.key] && (
                  <figure>
                    <img className="retro-view" src={originalUrls[photoField.key]} alt="" />
                    <figcaption className="muted small">{t("La foto che hai caricato")}</figcaption>
                  </figure>
                )}
                {isMap && <MapZoneView values={values} relief={values.layers === "terreno"} />}
                <figure>
                  <img className="retro-view" src={"data:image/png;base64," + preview.view_png_b64} alt="" />
                  <figcaption className="muted small">
                    {kind?.id === "controller"
                      ? t("La scritta sul davanti")
                      : kind?.id === "oggetto3d" || kind?.id === "pupazzetto"
                      ? t("La foto come la vede il modello")
                      : kind?.id === "lampada"
                        ? t("Come apparirà accesa (simulazione)")
                        : kind?.id === "vaso"
                          ? t("La bocca vista dall'alto")
                          : t("Come apparirà visto dall'alto")}
                  </figcaption>
                </figure>
              </div>
              <div className="muted">
                {t("Pezzo {{w}} × {{d}} × {{h}} mm", { w: preview.width_mm, d: preview.depth_mm, h: preview.height_mm })}
                {preview.sizes.letter_height
                  ? " · " + t("lettere alte {{h}} mm", { h: String(preview.sizes.letter_height).replace(".", ",") })
                  : ""}
              </div>
              {preview.notes.map((n) => (
                <div key={n} className="hint-warn">
                  {t(n)}
                </div>
              ))}
              <div className="plate-add">
                <button className="btn btn-ghost" type="button" onClick={() => void addToPlate()} disabled={previewBusy}>
                  {t("Aggiungi al piatto con più oggetti")}
                </button>
                {addedToPlate && (
                  <span className="small">
                    {t("Aggiunto.")} <Link to="/fdm?tab=piatto">{t("Vai al piatto")}</Link>
                  </span>
                )}
              </div>
              <details className="gen-downloads">
                <summary>{t("Scarica il modello (per usarlo in un altro programma)")}</summary>
                <button className="btn btn-ghost" type="button" onClick={() => void download()} disabled={downloadBusy}>
                  {downloadBusy ? t("Preparo il file…") : t("3MF completo ({{name}})", { name: preview.filename })}
                </button>
                <div className="muted small">
                  {t("Per MakerWorld: apri il 3MF in Bambu Studio, scegli la stampante Bambu e premi «Salva progetto». Quel file si carica come profilo di stampa, con le foto vere del pezzo stampato.")}
                </div>
              </details>
            </div>
          ) : !previewError ? (
            needModel && !modelReady ? (
              <div className="empty">
                <div className="empty-title">{t("Prima scarica il modello")}</div>
                <div className="empty-sub">{t("Al passo 2: si scarica una volta sola, poi l'anteprima arriva da sola.")}</div>
              </div>
            ) : photoFlow && !missingImage && !generated ? (
              <div className="wizard-photo">
                {photoUrl && (
                  <figure>
                    <img src={photoUrl} alt="" />
                    <figcaption className="muted small">{t("La tua foto")}</figcaption>
                  </figure>
                )}
                <div className="empty">
                  <div className="empty-title">{t("Il modello 3D si crea alla fine")}</div>
                  <div className="empty-sub">
                    {t("Scegli forma e colori, poi premi «Crea il modello 3D»: lo creo una volta sola. Dopo, ogni modifica aggiorna l'anteprima da sola.")}
                  </div>
                </div>
              </div>
            ) : photoFlow && !missingImage ? (
              <div className="wizard-photo">
                <BusyIndicator
                  label={t("Creo il modello 3D…")}
                  expectedS={kind ? readSecs(previewKey(kind.id, values)) : undefined}
                  hint={t("Sul tuo PC può volerci qualche minuto, di più con il dettaglio Fine o Massimo.")}
                />
                {photoUrl && (
                  <figure>
                    <img src={photoUrl} alt="" />
                    <figcaption className="muted small">{t("La tua foto")}</figcaption>
                  </figure>
                )}
              </div>
            ) : missingImage ? (
              <div className="empty">
                <div className="empty-title">{t("Carica un'immagine")}</div>
                <div className="empty-sub">
                  {t("Al passo 2 scegli una foto o un disegno dal computer: l'anteprima arriva da sola. La foto resta sul tuo PC.")}
                </div>
              </div>
            ) : (
              <div className="empty">
                <div className="empty-title">{t("Preparo l'anteprima…")}</div>
                <div className="empty-sub">{t("Scegli cosa fare a sinistra: l'anteprima si aggiorna da sola.")}</div>
              </div>
            )
          ) : null}
        </div>
      </div>

    </div>
  );

  // ---- passi in alto, uno alla volta (2026-11-25): idee da foto e non ----
  const wsteps: WizardStep[] = !kind
    ? []
    : photoFlow
      ? [
          {
            title: t("La foto"),
            canNext: hasPhoto,
            blockedHint: needModel && !modelReady ? t("Prima scarica il modello.") : t("Carica prima la foto."),
            thumb: photoUrl,
            content: (
              <>
                {/* sempre montato: sa se il modello facoltativo è già sul PC */}
                {needModel && <OptionalModelGate id={needModel} onReady={setModelReady} />}
                {photoFields.map(renderField)}
              </>
            ),
          },
          {
            title: t("Forma e misure"),
            content: (
              <>
                {shapeFields.map(renderField)}
                {galleryFields.length > 0 && photoField && (
                  <FigureGallery
                    fields={galleryFields}
                    values={values}
                    set={(k, v) => set(k, v)}
                    imageKey={photoField.key}
                  />
                )}
                {advancedBox}
              </>
            ),
          },
          ...(!single ? [{ title: t("Colori"), content: photoColors }] : []),
        ]
      : [
          ...(isMap && kind
            ? [
                {
                  title: t("Scegli la zona"),
                  wide: true,
                  canNext: zone.ok,
                  blockedHint: zone.hint,
                  nextLabel: t("Usa questa zona"),
                  content: (
                    <MapZoneStep key={kind.id} fields={kind.fields} values={values} set={set} renderField={renderField}>
                      {values.layers !== "terreno" && <LocalMapsPanel />}
                    </MapZoneStep>
                  ),
                },
              ]
            : []),
          {
            title: isMap ? t("Misure e aspetto") : t("Cosa scrivere e aspetto"),
            canNext: !missingImage && !(needModel && !modelReady),
            blockedHint: missingImage ? t("Carica prima l'immagine.") : t("Prima scarica il modello."),
            content: (
              <>
                {needModel && <OptionalModelGate id={needModel} onReady={setModelReady} />}
                {basic.filter((f) => !isMap || !ZONE_KEYS.includes(f.key)).map(renderField)}
                {advancedBox}
              </>
            ),
          },
          ...(!single
            ? [
                {
                  title: t("Colori"),
                  content: (
                    <>
                      <div className="seg">
                        <button type="button" className={multicolor ? "active" : ""} onClick={() => setMulticolor(true)}>
                          {t("{{n}} colori", { n: nColors })}
                        </button>
                        <button type="button" className={!multicolor ? "active" : ""} onClick={() => setMulticolor(false)}>
                          {t("Un colore")}
                        </button>
                      </div>
                      <div className="retro-colors">
                        {(multicolor ? kindColors : kind.colors.slice(0, 1)).map((c, i) => (
                          <label key={c.label} className="retro-color">
                            <input
                              type="color"
                              value={colors[i] ?? c.default}
                              onChange={(e) => setColors((cur) => cur.map((x, j) => (j === i ? e.target.value : x)))}
                            />
                            <span>{multicolor ? `${i + 1}. ${t(c.label)}` : t("Colore del pezzo")}</span>
                          </label>
                        ))}
                      </div>
                    </>
                  ),
                },
              ]
            : []),
        ];

  return (
    <>
      {loadError && <div className="status-err">{loadError}</div>}
      {kind ? (
        <Wizard
          first={2}
          header={kindStep}
          resetKey={kind.id}
          onStep={setWizStep}
          steps={wsteps}
          final={{
            title: t("Anteprima e stampa"),
            content:
              touchFields.length > 0 ? (
                <>
                  <TouchUp
                    fields={touchFields}
                    values={values}
                    set={set}
                    renderField={renderField}
                    tool={tool}
                    setTool={setTool}
                    brush={brush}
                    setBrush={setBrush}
                    edits={edits}
                    setEdits={setEdits}
                    ready={!!frame && !previewError}
                  />
                  {printPanel}
                </>
              ) : (
                printPanel
              ),
          }}
          finishLabel={photoFlow ? t("Crea il modello 3D") : undefined}
          onFinal={photoFlow ? () => setGenerated(true) : undefined}
          changeNote={
            photoFlow
              ? t("Il modello 3D è a destra. Se torni a un passo e cambi qualcosa, l'anteprima si aggiorna da sola.")
              : undefined
          }
          aside={stage}
        />
      ) : (
        kindStep
      )}
    </>
  );
}
