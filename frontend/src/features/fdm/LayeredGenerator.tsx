import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type LayeredPreview } from "../../api/client";
import Wizard from "../../components/Wizard";
import BusyIndicator from "../../components/BusyIndicator";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";
import ImageAssist from "./ImageAssist";
import type { FdmMachine } from "./types";

// Quadro a strati con la luce (2026-12-10, services/fdm/layered.py):
// un'immagine divisa per toni in 2-5 lastre che si infilano una dietro
// l'altra in una base; sotto, una striscia LED illumina il bordo delle
// lastre. Lastre e base stampate, oppure solo la base per lastre di
// plexiglass fatte al laser (idee laser «Quadro a strati»).

const LAYERS = [2, 3, 4, 5];
const SIZES = [60, 80, 100, 120, 150];
const SPACINGS = [6, 8, 10, 12];

function b64ToFile(b64: string, name: string): File {
  return new File([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], name, { type: "model/stl" });
}

function readB64(f: File): Promise<string> {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(",")[1] ?? "");
    r.onerror = () => rej(r.error);
    r.readAsDataURL(f);
  });
}

export default function LayeredGenerator() {
  const { t } = useTranslation();
  const [imageB64, setImageB64] = useState("");
  const [imageName, setImageName] = useState("");
  const [uploads, setUploads] = useState(0);
  const [aiBusy, setAiBusy] = useState(false);
  const [background, setBackground] = useState<"tieni" | "togli">("tieni");
  const [layers, setLayers] = useState(3);
  const [size, setSize] = useState(100);
  const [spacing, setSpacing] = useState(8);
  const [plates, setPlates] = useState<"stampate" | "plexiglass">("stampate");
  const [acrylicT, setAcrylicT] = useState(3);
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [preview, setPreview] = useState<LayeredPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pick, setPick] = useState(0);
  const [view, setView] = useState<"montato" | "piatto">("montato");

  useEffect(() => {
    api
      .machines()
      .then((m) => setMachines(m.filter((x) => x.process === "fdm") as FdmMachine[]))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!imageB64) {
      setPreview(null);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      setBusy(true);
      setError("");
      api
        .layeredPreview({
          image_b64: imageB64,
          layers,
          size,
          spacing,
          background,
          plates,
          acrylic_t: acrylicT,
          machine_id: machineId || undefined,
        })
        .then((p) => {
          if (!alive) return;
          setPreview(p);
          setPick(0);
        })
        .catch((e) => {
          if (!alive) return;
          setPreview(null);
          setError(e instanceof Error ? e.message : String(e));
        })
        .finally(() => alive && setBusy(false));
    }, 400);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [imageB64, layers, size, spacing, background, plates, acrylicT, machineId]);

  const prints = preview?.prints ?? [];
  const cur = prints[Math.min(pick, Math.max(0, prints.length - 1))];
  const stlB64 = view === "montato" || !cur ? preview?.assembled_stl_b64 ?? "" : cur.stl_b64;
  const stlUrl = useMemo(() => (cur ? `data:model/stl;base64,${cur.stl_b64}` : ""), [cur]);
  const d = preview?.dims;

  const label = (p: { what: string; plates: number[] }) =>
    p.what === "base"
      ? t("La base")
      : p.plates.length > 1
        ? t("Lastre {{a}}–{{b}}", { a: p.plates[0], b: p.plates[p.plates.length - 1] })
        : t("Lastra {{n}}", { n: p.plates[0] });

  return (
    <Wizard
      steps={[
        {
          title: t("L'immagine"),
          help: t("L'immagine viene divisa per toni in più lastre, una dietro l'altra: dietro le parti chiare, davanti le più scure. Le lastre si infilano in una base con una striscia LED che le illumina da sotto."),
          content: (
            <>
              <label>
                {t("Immagine")}
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    setImageName(f.name);
                    setImageB64(await readB64(f));
                    setUploads((u) => u + 1);
                  }}
                />
              </label>
              {imageB64 && <img className="brick-photo" src={`data:image;base64,${imageB64}`} alt={imageName || t("Immagine")} />}
              <ImageAssist
                key={uploads}
                style="disegno"
                value={imageB64}
                onBusy={setAiBusy}
                onChange={(b64) => {
                  setImageB64(b64);
                  setImageName("ia.png");
                }}
              />
              <div className="calib-choices">
                <button
                  type="button"
                  className={background === "tieni" ? "calib-choice is-on" : "calib-choice"}
                  onClick={() => setBackground("tieni")}
                >
                  <strong>{t("Tieni lo sfondo")}</strong>
                  <span className="small muted">{t("Per disegni e loghi su fondo bianco: il bianco resta vuoto.")}</span>
                </button>
                <button
                  type="button"
                  className={background === "togli" ? "calib-choice is-on" : "calib-choice"}
                  onClick={() => setBackground("togli")}
                >
                  <strong>{t("Togli lo sfondo")}</strong>
                  <span className="small muted">{t("Per le foto: resta solo il soggetto (un'auto, una persona, un animale).")}</span>
                </button>
              </div>
              <p className="muted small">
                {t("Vengono meglio le immagini con forme nette e pochi toni ben separati: un'auto, un logo, un personaggio, un paesaggio in controluce.")}
              </p>
            </>
          ),
          canNext: !!imageB64 && !aiBusy,
          blockedHint: t("Scegli un'immagine o creala con l'IA."),
        },
        {
          title: t("Lastre e misure"),
          content: (
            <>
              <div className="calib-choices">
                <button
                  type="button"
                  className={plates === "stampate" ? "calib-choice is-on" : "calib-choice"}
                  onClick={() => setPlates("stampate")}
                >
                  <strong>{t("Stampo lastre e base")}</strong>
                  <span className="small muted">{t("Lastre sottili con il disegno in rilievo, in filamento bianco o trasparente.")}</span>
                </button>
                <button
                  type="button"
                  className={plates === "plexiglass" ? "calib-choice is-on" : "calib-choice"}
                  onClick={() => setPlates("plexiglass")}
                >
                  <strong>{t("Lastre di plexiglass al laser, stampo la base")}</strong>
                  <span className="small muted">{t("Lastre trasparenti incise: si illuminano dal bordo. Servono un laser CO2 o UV.")}</span>
                </button>
              </div>
              <label>
                {t("Quante lastre")}
                <select value={layers} onChange={(e) => setLayers(Number(e.target.value))}>
                  {LAYERS.map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
                <span className="muted small">{t("Più lastre = più profondità e più toni, ma ognuna ha meno disegno.")}</span>
              </label>
              <label>
                {t("Lato più lungo dell'immagine")}
                <select value={size} onChange={(e) => setSize(Number(e.target.value))}>
                  {SIZES.map((s) => (
                    <option key={s} value={s}>
                      {s} mm
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("Distanza fra le lastre")}
                <select value={spacing} onChange={(e) => setSpacing(Number(e.target.value))}>
                  {SPACINGS.map((s) => (
                    <option key={s} value={s}>
                      {s} mm
                    </option>
                  ))}
                </select>
              </label>
              {plates === "plexiglass" && (
                <label>
                  {t("Spessore del plexiglass (misuralo con il calibro)")}
                  <input
                    type="number"
                    min={1}
                    max={6}
                    step={0.1}
                    value={acrylicT}
                    onChange={(e) => setAcrylicT(Number(e.target.value) || 3)}
                  />
                </label>
              )}
              <label>
                {t("Stampante (per la grandezza dei piatti)")}
                <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
                  <option value="">{t("Piatto da 18 cm (va bene per tutte)")}</option>
                  {machines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
              </label>
              {preview && (
                <div className="layered-layers">
                  <figure>
                    <img src={`data:image/png;base64,${preview.composite_png_b64}`} alt={t("Toni")} />
                    <figcaption className="small muted">{t("I toni: chiaro = dietro, scuro = davanti")}</figcaption>
                  </figure>
                  {preview.layer_pngs_b64.map((b, i) => (
                    <figure key={i}>
                      <img src={`data:image/png;base64,${b}`} alt={t("Lastra {{n}}", { n: i + 1 })} />
                      <figcaption className="small muted">
                        {i === 0
                          ? t("Lastra {{n}} (dietro)", { n: i + 1 })
                          : i === preview.layer_pngs_b64.length - 1
                            ? t("Lastra {{n}} (davanti)", { n: i + 1 })
                            : t("Lastra {{n}}", { n: i + 1 })}
                      </figcaption>
                    </figure>
                  ))}
                </div>
              )}
              {preview && preview.notes.length > 0 && (
                <div className="status-warn">
                  <ul>
                    {preview.notes.map((n, i) => (
                      <li key={i}>{t(n)}</li>
                    ))}
                  </ul>
                </div>
              )}
              {plates === "plexiglass" && (
                <p className="muted small">
                  {t("Le lastre le prepari in Laser → Idee → «Quadro a strati: le lastre», con la stessa immagine, lo stesso numero di lastre e la stessa grandezza: le misure combaciano.")}{" "}
                  <Link to="/laser?tab=idee&idea=quadro_lastre">{t("Apri le lastre al laser")}</Link>
                </p>
              )}
            </>
          ),
          canNext: !!preview && !busy,
          blockedHint: error || t("Aspetta l'anteprima."),
        },
        {
          title: t("Cosa serve e come si monta"),
          content: d ? (
            <>
              <ul>
                <li>
                  {t("Una striscia LED a 5 V con la presa USB, lunga al massimo {{l}} mm e larga fino a 10 mm (le trovi già tagliate, anche a luce calda o colorata).", {
                    l: Math.round(d.channel_w - 2),
                  })}
                </li>
                {plates === "stampate" ? (
                  <li>{t("Filamento bianco o naturale/trasparente per le lastre (la luce deve passare), quello che vuoi per la base.")}</li>
                ) : (
                  <li>
                    {t("{{n}} lastre di plexiglass trasparente da {{t}} mm, {{w}} × {{h}} mm, fatte al laser.", {
                      n: d.n,
                      t: d.plate_t,
                      w: d.plate_w,
                      h: d.plate_h,
                    })}
                  </li>
                )}
              </ul>
              <ol>
                <li>{t("Stampa la base (esce capovolta: le fessure sono sul piatto, niente supporti).")}</li>
                {plates === "stampate" && <li>{t("Stampa le lastre, distese, con il rilievo verso l'alto: il numero è in basso, sulla parte che entra nella fessura.")}</li>}
                <li>{t("Infila la striscia LED nel canale da dietro, con i LED verso l'alto, e fai uscire il cavo dietro.")}</li>
                <li>{t("Infila le lastre: la 1 nella fessura dietro, l'ultima davanti (i numeri sono anche accanto alle fessure).")}</li>
                <li>{t("Accendi al buio: le lastre si illuminano dal bordo di sotto.")}</li>
              </ol>
              <p className="muted small">
                {t("Base {{w}} × {{d}} × {{h}} mm, lastre {{pw}} × {{ph}} mm. Se una lastra balla nella fessura, una goccia di colla a caldo sotto la tiene ferma e si toglie facilmente.", {
                  w: d.base_w,
                  d: d.base_d,
                  h: d.base_h,
                  pw: d.plate_w,
                  ph: d.plate_h,
                })}
              </p>
            </>
          ) : (
            <BusyIndicator label={t("Preparo il quadro…")} />
          ),
        },
      ]}
      finishLabel={t("Stampa")}
      final={{
        title: t("Stampa"),
        content: (
          <>
            <div className="panel guided-step">
              <h3>{t("Cosa stampi adesso?")}</h3>
              <div className="calib-choices">
                {prints.map((p, i) => (
                  <button
                    key={i}
                    type="button"
                    className={pick === i ? "calib-choice is-on" : "calib-choice"}
                    onClick={() => {
                      setPick(i);
                      setView("piatto");
                    }}
                  >
                    <strong>{label(p)}</strong>
                    <span className="small muted">
                      {p.size[0]} × {p.size[1]} mm
                    </span>
                  </button>
                ))}
              </div>
            </div>
            <GeneratorPrint
              key={`${preview?.id ?? ""}-${pick}`}
              step={5}
              ready={preview !== null && !busy && !!cur}
              notReadyHint={t("Aspetta l'anteprima.")}
              colors={null}
              fixedMachineId={machineId || undefined}
              createJob={(mid, fp) => (preview ? api.layeredJob(preview.id, pick, mid, fp) : Promise.reject(new Error("")))}
              mixModel={{
                name: cur?.filename ?? "quadro_strati.stl",
                get: () => (cur ? b64ToFile(cur.stl_b64, cur.filename) : null),
              }}
            />
          </>
        ),
      }}
      aside={
        <div className="gen-stage">
          <div className="gen-follow">
            <div className="panel gen-preview">
              <h3>
                {t("Anteprima")}{" "}
                {busy && preview && (
                  <span className="muted small">
                    <span className="busy-spin busy-spin-sm" aria-hidden="true" /> {t("aggiorno…")}
                  </span>
                )}
              </h3>
              {error && <div className="status-err">{error}</div>}
              {preview ? (
                <div>
                  <div className="brick-nav">
                    <button type="button" className={view === "montato" ? "btn" : "btn btn-ghost"} onClick={() => setView("montato")}>
                      {t("Montato")}
                    </button>
                    <button type="button" className={view === "piatto" ? "btn" : "btn btn-ghost"} onClick={() => setView("piatto")}>
                      {cur ? label(cur) : t("Da stampare")}
                    </button>
                  </div>
                  <StlPreview stlB64={stlB64} />
                  {view === "piatto" && prints.length > 1 && (
                    <div className="brick-nav">
                      <button type="button" className="btn btn-ghost" disabled={pick === 0} onClick={() => setPick((c) => c - 1)}>
                        ‹
                      </button>
                      <strong>{t("{{n}} di {{tot}}", { n: pick + 1, tot: prints.length })}</strong>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={pick >= prints.length - 1}
                        onClick={() => setPick((c) => c + 1)}
                      >
                        ›
                      </button>
                    </div>
                  )}
                  {cur && (
                    <details className="gen-downloads">
                      <summary>{t("Scarica il modello (per usarlo in un altro programma)")}</summary>
                      <a className="btn btn-ghost" href={stlUrl} download={cur.filename}>
                        {t("Scarica la STL ({{name}})", { name: cur.filename })}
                      </a>
                    </details>
                  )}
                </div>
              ) : busy ? (
                <BusyIndicator label={t("Preparo il quadro…")} />
              ) : (
                <p className="muted">{t("Scegli un'immagine per vedere il quadro.")}</p>
              )}
            </div>
          </div>
        </div>
      }
    />
  );
}
