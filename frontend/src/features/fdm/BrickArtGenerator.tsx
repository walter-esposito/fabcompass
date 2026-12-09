import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type BrickArtPreview, type BrickPart } from "../../api/client";
import Wizard from "../../components/Wizard";
import BusyIndicator from "../../components/BusyIndicator";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";
import ImageAssist from "./ImageAssist";
import type { FdmMachine } from "./types";

// Mattoncini da una foto (2026-12-09): la foto diventa un set di piastrine da
// costruzione compatibili, con le istruzioni strato per strato e i pezzi da
// stampare, un piatto per colore. Il motore è services/fdm/brickart.py.

const WIDTHS = [16, 24, 32, 40, 48, 64, 80, 96, 128, 192];
const FITS: { id: string; label: string }[] = [
  { id: "stretto", label: "Stretto (tengono forte)" },
  { id: "normale", label: "Normale (consigliato)" },
  { id: "morbido", label: "Morbido (si staccano facilmente)" },
  { id: "molto_morbido", label: "Molto morbido (stampante poco precisa)" },
];
const DEFAULT_COLORS = ["#ffffff", "#1a1a1a", "#d32f2f", "#1976d2", "#fbc02d", "#388e3c"];

function Swatch({ hex }: { hex: string }) {
  return <span className="cs-swatch" style={{ background: hex }} aria-hidden="true" />;
}

// gli strati già montati si vedono più scuri, quello del passo resta acceso
function dim(hex: string): string {
  const n = parseInt(hex.slice(1), 16);
  const mix = (v: number) => Math.round(v * 0.45 + 0x30 * 0.55);
  const r = mix((n >> 16) & 255);
  const g = mix((n >> 8) & 255);
  const b = mix(n & 255);
  return `#${((r << 16) | (g << 8) | b).toString(16).padStart(6, "0")}`;
}

export default function BrickArtGenerator() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [photoUrl, setPhotoUrl] = useState("");
  // la foto in base64 per l'aiuto con l'IA («Trasformala in fumetto»)
  const [photoB64, setPhotoB64] = useState("");
  const [uploads, setUploads] = useState(0);
  const [mode, setMode] = useState<"mosaico" | "rilievo" | "nitido">("mosaico");
  const [tile, setTile] = useState(1);
  const [width, setWidth] = useState(24);
  const [nColors, setNColors] = useState(4);
  const [subject, setSubject] = useState(false);
  const [close, setClose] = useState(true);
  const [layers, setLayers] = useState(4);
  const [fit, setFit] = useState("normale");
  const [myColors, setMyColors] = useState(false);
  const [colors, setColors] = useState<string[]>(DEFAULT_COLORS.slice(0, 4));
  const [preview, setPreview] = useState<BrickArtPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [layer, setLayer] = useState(0);
  const [plate, setPlate] = useState<{ color: number; plate: number } | null>(null);
  const [done, setDone] = useState<Record<string, boolean>>({});

  useEffect(() => {
    api
      .machines()
      .then((m) => {
        const fdm = m.filter((x) => x.process === "fdm") as FdmMachine[];
        setMachines(fdm);
        setMachineId((cur) => cur || fdm[0]?.id || "");
      })
      .catch(() => setError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!file) {
      setPhotoUrl("");
      return;
    }
    const url = URL.createObjectURL(file);
    setPhotoUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  const colorKey = myColors ? colors.join(",") : "";

  // il set si rifà a ogni cambio di foto o di scelta (con un attimo di attesa)
  useEffect(() => {
    if (!file || !machineId) {
      setPreview(null);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      setBusy(true);
      setError("");
      api
        .brickartPreview(file, machineId, {
          mode,
          width,
          nColors,
          subject,
          close: !subject && close,
          layers,
          fit,
          colors: colorKey ? colorKey.split(",") : [],
        })
        .then((p) => {
          if (!alive) return;
          setPreview(p);
          setLayer(0);
          setDone({});
          setPlate(p.parts[0] ? { color: p.parts[0].color, plate: 0 } : null);
          setTile(1);
        })
        .catch((e) => alive && setError(e instanceof Error ? e.message : String(e)))
        .finally(() => alive && setBusy(false));
    }, 350);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [file, machineId, mode, width, nColors, subject, close, layers, fit, colorKey]);

  const hexOf = (c: number) => preview?.colors[c] ?? "#888888";
  const nameOf = (c: number) => {
    const p = preview?.parts.find((x) => x.color === c);
    return p ? t(p.name) : "?";
  };
  const partText = (p: BrickPart) =>
    t("{{count}} × piastrina 1×{{len}} {{name}}", { count: p.count, len: p.len, name: nameOf(p.color) });

  const parts3d = useMemo(
    () =>
      (preview?.preview ?? [])
        .filter((pv) => pv.layer <= layer)
        .map((pv) => ({
          stlB64: pv.stl_b64,
          colorHex: pv.layer === layer ? (preview?.colors[pv.color] ?? "#888888") : dim(preview?.colors[pv.color] ?? "#888888"),
        })),
    [preview, layer],
  );
  const allParts3d = useMemo(
    () => (preview?.preview ?? []).map((pv) => ({ stlB64: pv.stl_b64, colorHex: preview?.colors[pv.color] ?? "#888888" })),
    [preview],
  );
  const [showStep, setShowStep] = useState(false);
  const step = preview?.steps[layer];
  const plates = (preview?.parts ?? []).flatMap((c) => c.plates.map((p, i) => ({ c, p, i, key: `${c.color}-${i}` })));
  const cur = plates.find((x) => plate && x.c.color === plate.color && x.i === plate.plate);
  const totalGrams = (preview?.parts ?? []).reduce((s, c) => s + c.grams, 0);
  const sharp = preview?.mode === "nitido";
  const tiles = preview?.tiles ?? [];
  const curTile = tiles.find((x) => x.n === tile);

  return (
    <Wizard
      steps={[
        {
          title: t("La foto"),
          help: t("Scegli una foto: FabCompass la trasforma in un set di piastrine da costruzione compatibili con i mattoncini più diffusi, con le istruzioni strato per strato e i pezzi da stampare, un colore alla volta."),
          content: (
            <>
              <label>
                {t("Stampante")}
                <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
                  {machines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("Foto o disegno")}
                <input
                  type="file"
                  accept="image/*"
                  onChange={(e) => {
                    const f = e.target.files?.[0] ?? null;
                    setFile(f);
                    setPhotoB64("");
                    setUploads((n) => n + 1);
                    if (f) {
                      const r = new FileReader();
                      r.onload = () => setPhotoB64(String(r.result).split(",")[1] ?? "");
                      r.readAsDataURL(f);
                    }
                  }}
                />
              </label>
              {photoUrl && <img className="brick-photo" src={photoUrl} alt={t("La foto scelta")} />}
              <ImageAssist
                key={uploads}
                style="fumetto"
                value={photoB64}
                onChange={(b64) => {
                  setPhotoB64(b64);
                  const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
                  const type = b64.startsWith("/9j/") ? "image/jpeg" : "image/png";
                  setFile(new File([bin], type === "image/jpeg" ? "foto.jpg" : "foto.png", { type }));
                }}
              />
              <p className="muted small">
                {t("Vengono meglio i soggetti semplici e ben illuminati: un logo, un personaggio, un animale, un'icona. Pochi bottoncini di larghezza vogliono dire pochi dettagli.")}
              </p>
              <div className="calib-choices">
                <button
                  type="button"
                  className={mode === "mosaico" ? "calib-choice is-on" : "calib-choice"}
                  onClick={() => setMode("mosaico")}
                >
                  <strong>{t("Mosaico")}</strong>
                  <span className="small muted">{t("Un quadro piatto: due strati, la foto vista dall'alto.")}</span>
                </button>
                <button
                  type="button"
                  className={mode === "rilievo" ? "calib-choice is-on" : "calib-choice"}
                  onClick={() => setMode("rilievo")}
                >
                  <strong>{t("Rilievo")}</strong>
                  <span className="small muted">{t("Le parti in primo piano salgono di qualche strato.")}</span>
                </button>
                <button
                  type="button"
                  className={mode === "nitido" ? "calib-choice is-on" : "calib-choice"}
                  onClick={() => setMode("nitido")}
                >
                  <strong>{t("Nitido")}</strong>
                  <span className="small muted">{t("Piastrelle lisce con la figura stampata a colori: nitida anche piccola. Serve una stampante a più colori.")}</span>
                </button>
              </div>
              <label>
                {t("Larghezza (bottoncini)")}
                <select value={width} onChange={(e) => setWidth(Number(e.target.value))}>
                  {WIDTHS.map((w) => (
                    <option key={w} value={w}>
                      {t("{{w}} bottoncini (circa {{cm}} cm)", { w, cm: ((w * 8) / 10).toFixed(1) })}
                    </option>
                  ))}
                </select>
                {width > 96 ? (
                  <span className="muted small">{t("Enorme (oltre un metro e mezzo con 192): l'anteprima può metterci un minuto e usa fino a 6 GB di memoria, meglio non usare l'IA nel frattempo. Servono tantissimi piatti di stampa.")}</span>
                ) : width > 48 ? (
                  <span className="muted small">{t("Molto grande: l'anteprima può metterci fino a mezzo minuto e servono tanti piatti di stampa.")}</span>
                ) : null}
              </label>
              {mode === "rilievo" && (
                <label>
                  {t("Strati")}
                  <select value={layers} onChange={(e) => setLayers(Number(e.target.value))}>
                    {[3, 4, 5, 6, 8].map((n) => (
                      <option key={n} value={n}>
                        {n}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label className="small">
                <input type="checkbox" checked={subject} onChange={(e) => setSubject(e.target.checked)} />{" "}
                {t("Solo il soggetto (tolgo lo sfondo)")}
              </label>
              {!subject && (
                <label className="small">
                  <input type="checkbox" checked={close} onChange={(e) => setClose(e.target.checked)} />{" "}
                  {t("Avvicina al soggetto (più bottoncini per il viso, meno per lo sfondo)")}
                </label>
              )}
              <label className="small">
                <input type="checkbox" checked={myColors} onChange={(e) => setMyColors(e.target.checked)} />{" "}
                {t("Uso i colori dei miei filamenti")}
              </label>
              {myColors ? (
                <div className="brick-colors">
                  {colors.map((c, i) => (
                    <span key={i} className="brick-color">
                      <input
                        type="color"
                        value={c}
                        aria-label={t("Colore {{n}}", { n: i + 1 })}
                        onChange={(e) => setColors((cs) => cs.map((x, j) => (j === i ? e.target.value : x)))}
                      />
                      {colors.length > 2 && (
                        <button
                          type="button"
                          className="btn btn-ghost"
                          aria-label={t("Togli il colore")}
                          onClick={() => setColors((cs) => cs.filter((_, j) => j !== i))}
                        >
                          ×
                        </button>
                      )}
                    </span>
                  ))}
                  {colors.length < 6 && (
                    <button
                      type="button"
                      className="btn btn-ghost"
                      onClick={() => setColors((cs) => [...cs, DEFAULT_COLORS[cs.length] ?? "#888888"])}
                    >
                      {t("+ colore")}
                    </button>
                  )}
                </div>
              ) : (
                <label>
                  {t("Quanti colori")}
                  <select value={nColors} onChange={(e) => setNColors(Number(e.target.value))}>
                    {[2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((n) => (
                      <option key={n} value={n}>
                        {n}
                      </option>
                    ))}
                  </select>
                  <span className="muted small">
                    {t("Per un ritratto ne servono da 7 a 10: sfondo, pelle, capelli, bocca, vestiti e accessori hanno ognuno il suo colore. Due colori simili puoi stamparli con lo stesso filamento.")}
                  </span>
                </label>
              )}
              <label>
                {t("Incastro")}
                <select value={fit} onChange={(e) => setFit(e.target.value)}>
                  {FITS.map((f) => (
                    <option key={f.id} value={f.id}>
                      {t(f.label)}
                    </option>
                  ))}
                </select>
              </label>
              <details>
                <summary>{t("Si possono usare con i mattoncini veri?")}</summary>
                <p className="small">
                  {t("Sì: passo, bottoncini e altezza sono quelli standard, quindi le piastrine stampate si attaccano anche alle basi e ai mattoncini che hai già. Se tengono troppo o troppo poco, cambia «Incastro» e ristampa un pezzo di prova.")}
                </p>
                <p className="small">
                  {t("Le misure dei mattoncini non sono protette (il brevetto è scaduto da decenni), ma i nomi e i loghi dei marchi sì: per questo qui si chiamano solo «piastrine da costruzione». Se usi la foto di qualcun altro, chiedigli il permesso prima di condividere il set.")}
                </p>
              </details>
            </>
          ),
          canNext: !!preview && !busy,
          blockedHint: error || (busy ? t("Preparo il set…") : t("Scegli una foto.")),
        },
        {
          title: t("I pezzi"),
          help: sharp
            ? t("Le piastrelle da stampare, una per piatto: la figura è sulla faccia, nei primi 3 strati, a 0,5 mm di precisione. Sotto ci sono i fori per infilarle sui bottoncini di una base.")
            : t("Quante piastrine servono per ogni colore. Sono strisce larghe un bottoncino e lunghe da 1 a 8: le giunture sono sfalsate da una riga all'altra, così il quadro sta insieme da solo."),
          content: preview && sharp ? (
            <>
              <ul className="cs-colors">
                {preview.parts.map((c) => (
                  <li key={c.color}>
                    <Swatch hex={c.hex} /> <strong>{t(c.name)}</strong>{" "}
                    <span className="muted small">{t("circa {{g}} g", { g: c.grams })}</span>
                  </li>
                ))}
              </ul>
              <p>
                <strong>{tiles.length === 1 ? t("1 piastrella") : t("{{n}} piastrelle", { n: tiles.length })}</strong>
              </p>
              <ul className="small">
                {tiles.map((x) => (
                  <li key={x.n}>
                    {t("Piastrella {{n}}: {{w}} × {{h}} bottoncini ({{x}} × {{y}} mm)", { n: x.n, w: x.studs[0], h: x.studs[1], x: x.size[0], y: x.size[1] })}
                  </li>
                ))}
              </ul>
              <p className="muted small">
                {t("{{w}} × {{h}} bottoncini · {{x}} × {{y}} mm · circa {{g}} g di filamento in tutto.", {
                  w: preview.studs[0],
                  h: preview.studs[1],
                  x: preview.size[0],
                  y: preview.size[1],
                  g: Math.round(totalGrams),
                })}
              </p>
              {preview.notes.length > 0 && (
                <div className="status-warn">
                  <ul>
                    {preview.notes.map((n, i) => (
                      <li key={i}>{t(n)}</li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          ) : preview ? (
            <>
              <ul className="cs-colors">
                {preview.parts.map((c) => (
                  <li key={c.color}>
                    <Swatch hex={c.hex} /> <strong>{t(c.name)}</strong>{" "}
                    <span className="muted small">
                      {c.pieces === 1 ? t("1 pezzo") : t("{{n}} pezzi", { n: c.pieces })} · {t("circa {{g}} g", { g: c.grams })} ·{" "}
                      {c.plates.length === 1 ? t("1 piatto") : t("{{n}} piatti", { n: c.plates.length })}
                    </span>
                    <div className="small muted">
                      {c.parts.map((p) => t("{{count}} × 1×{{len}}", { count: p.count, len: p.len })).join(" · ")}
                    </div>
                  </li>
                ))}
              </ul>
              <p className="muted small">
                {t("{{w}} × {{h}} bottoncini, {{n}} strati · {{x}} × {{y}} × {{z}} mm · {{pieces}} pezzi · circa {{g}} g di filamento in tutto.", {
                  w: preview.studs[0],
                  h: preview.studs[1],
                  n: preview.layers,
                  x: preview.size[0],
                  y: preview.size[1],
                  z: preview.size[2],
                  pieces: preview.pieces,
                  g: Math.round(totalGrams),
                })}
              </p>
              {preview.notes.length > 0 && (
                <div className="status-warn">
                  <ul>
                    {preview.notes.map((n, i) => (
                      <li key={i}>{t(n)}</li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          ) : busy ? (
            <BusyIndicator label={t("Preparo il set…")} />
          ) : null,
          canNext: !!preview && !busy,
        },
        {
          title: t("Le istruzioni"),
          help: sharp
            ? t("Lo schema mostra dove va ogni piastrella: il numero è quello del piatto da stampare.")
            : t("Uno strato alla volta, dal basso: lo schema mostra dove va ogni piastrina. Le righe nere sono le giunture fra un pezzo e l'altro, in grigio si vede lo strato sotto."),
          content:
            preview && step ? (
              <>
                <div className="brick-nav">
                  <button type="button" className="btn btn-ghost" disabled={layer === 0} onClick={() => setLayer((l) => l - 1)}>
                    ‹ {t("Strato prima")}
                  </button>
                  <strong>
                    {t("Strato {{n}} di {{tot}}", { n: layer + 1, tot: preview.steps.length })}
                  </strong>
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={layer >= preview.steps.length - 1}
                    onClick={() => setLayer((l) => l + 1)}
                  >
                    {t("Strato dopo")} ›
                  </button>
                </div>
                <img
                  className="brick-map"
                  src={`data:image/png;base64,${step.map_png_b64}`}
                  alt={t("Schema dello strato {{n}}", { n: layer + 1 })}
                />
                <ul className="small">
                  {step.parts.map((p, i) => (
                    <li key={i}>
                      <Swatch hex={hexOf(p.color)} /> {partText(p)}
                    </li>
                  ))}
                </ul>
                <p className="muted small">
                  {sharp
                    ? t("Infila le piastrelle sui bottoncini di una base, nella posizione del loro numero. La base può essere una piastra da costruzione che hai già o una fatta di piastrine stampate.")
                    : layer === 0
                    ? t("Il primo strato è la base: le piastrine vanno affiancate. Si tengono insieme quando ci monti sopra lo strato dopo, che va nel verso opposto.")
                    : t("Premi bene ogni piastrina sui bottoncini sotto: deve coprire le giunture dello strato prima.")}
                </p>
                <a
                  className="btn btn-ghost"
                  href={`data:image/png;base64,${step.map_png_b64}`}
                  download={`strato_${layer + 1}.png`}
                >
                  {t("Scarica lo schema (da stampare su carta)")}
                </a>
              </>
            ) : (
              <BusyIndicator label={t("Preparo il set…")} />
            ),
        },
      ]}
      finishLabel={t("Stampa i pezzi")}
      final={{
        title: t("Stampa i pezzi"),
        content: (
          <>
            <div className="panel guided-step">
              <h3>
                <span className="guided-n">4</span> {t("Quale piatto stampi adesso?")}
              </h3>
              <p className="muted small">
                {sharp
                  ? t("Una piastrella per piatto, a più colori: prepara e stampa con tutti i filamenti caricati. Prima di stampare tutto, prova una piastrella e controlla l'incastro sui bottoncini.")
                  : t("Un piatto per colore: carica il filamento di quel colore, prepara e stampa. Prima di stampare tutto, prova un piatto e controlla l'incastro con un mattoncino vero.")}
              </p>
              {sharp && (
                <div className="calib-choices">
                  {tiles.map((x) => (
                    <button
                      key={x.n}
                      type="button"
                      className={tile === x.n ? "calib-choice is-on" : "calib-choice"}
                      onClick={() => setTile(x.n)}
                    >
                      <strong>
                        {t("Piastrella {{n}}", { n: x.n })} {done[`t${x.n}`] ? "✓" : ""}
                      </strong>
                      <span className="small muted">
                        {x.size[0]} × {x.size[1]} mm
                      </span>
                    </button>
                  ))}
                </div>
              )}
              {sharp && curTile && preview && (
                <>
                  <label className="small">
                    <input
                      type="checkbox"
                      checked={!!done[`t${curTile.n}`]}
                      onChange={(e) => setDone((d) => ({ ...d, [`t${curTile.n}`]: e.target.checked }))}
                    />{" "}
                    {t("Questa piastrella l'ho già stampata")}
                  </label>
                  <details className="gen-downloads">
                    <summary>{t("Scarica la piastrella (per usarla in un altro programma)")}</summary>
                    <a className="btn btn-ghost" href={api.brickartTileUrl(preview.id, curTile.n)} download={curTile.filename}>
                      {t("Scarica il 3MF ({{name}})", { name: curTile.filename })}
                    </a>
                  </details>
                </>
              )}
              <div className="calib-choices" hidden={sharp}>
                {plates.map(({ c, p, i, key }) => (
                  <button
                    key={key}
                    type="button"
                    className={cur?.key === key ? "calib-choice is-on" : "calib-choice"}
                    onClick={() => setPlate({ color: c.color, plate: i })}
                  >
                    <strong>
                      <Swatch hex={c.hex} /> {t(c.name)}
                      {c.plates.length > 1 ? ` ${i + 1}/${c.plates.length}` : ""} {done[key] ? "✓" : ""}
                    </strong>
                    <span className="small muted">
                      {p.size[0]} × {p.size[1]} mm
                    </span>
                  </button>
                ))}
              </div>
              {!sharp && cur && preview && (
                <>
                  <label className="small">
                    <input
                      type="checkbox"
                      checked={!!done[cur.key]}
                      onChange={(e) => setDone((d) => ({ ...d, [cur.key]: e.target.checked }))}
                    />{" "}
                    {t("Questo piatto l'ho già stampato")}
                  </label>
                  <details className="gen-downloads">
                    <summary>{t("Scarica il piatto (per usarlo in un altro programma)")}</summary>
                    <a className="btn btn-ghost" href={api.brickartPlateUrl(preview.id, cur.c.color, cur.i)} download={cur.p.filename}>
                      {t("Scarica la STL ({{name}})", { name: cur.p.filename })}
                    </a>
                  </details>
                </>
              )}
            </div>
            {sharp && curTile && preview && (
              <GeneratorPrint
                key={`${preview.id}-t${curTile.n}`}
                step={5}
                fixedMachineId={machineId}
                ready={!busy}
                notReadyHint={t("Aspetta il set.")}
                colors={null}
                title={t("Stampa la piastrella {{n}}", { n: curTile.n })}
                createJob={(mid, fp) => api.brickartTileJob(preview.id, curTile.n, mid, fp)}
              />
            )}
            {!sharp && cur && preview && (
              <GeneratorPrint
                key={`${preview.id}-${cur.key}`}
                step={5}
                fixedMachineId={machineId}
                ready={!busy}
                notReadyHint={t("Aspetta il set.")}
                colors={null}
                title={t("Stampa il piatto {{name}}", { name: t(cur.c.name) })}
                createJob={(mid, fp) => api.brickartJob(preview.id, cur.c.color, cur.i, mid, fp)}
              />
            )}
          </>
        ),
      }}
      aside={
        <div className="gen-stage">
          <div className="gen-follow">
            <div className="panel gen-preview">
              <h3>{t("Anteprima")}</h3>
              {error && <div className="status-err">{error}</div>}
              {preview ? (
                <div>
                  <StlPreview stlB64={preview.preview[0]?.stl_b64 ?? ""} parts={showStep ? parts3d : allParts3d} zUp />
                  <label className="small">
                    <input type="checkbox" checked={showStep} onChange={(e) => setShowStep(e.target.checked)} />{" "}
                    {t("Mostra fino allo strato {{n}}", { n: layer + 1 })}
                  </label>
                </div>
              ) : busy ? (
                <BusyIndicator label={t("Preparo il set…")} />
              ) : (
                <p className="muted">{t("Scegli una foto per vedere il set.")}</p>
              )}
            </div>
          </div>
        </div>
      }
    />
  );
}
