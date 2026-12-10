import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type KitCardModel, type KitCardPreview, type KitCustomKind, type KitCustomPreview } from "../../api/client";
import Wizard from "../../components/Wizard";
import BusyIndicator from "../../components/BusyIndicator";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";
import ImageAssist from "./ImageAssist";
import type { FdmMachine } from "./types";

// Kit card da montare (2026-12-08): una carta stampata in un colpo solo con
// tutti i pezzi di un modello piatto, attaccati alla cornice come i pezzi di
// un modellino. Si staccano, si montano a incastro, senza colla.
// Dal 2026-12-09 anche generate: una sagoma (immagine, disegno, testo o IA)
// a croce o con le zampe, o un modello 3D a fette incrociate
// (services/fdm/kitcard_custom.py).

const SCALES = [60, 70, 80, 90, 100, 110, 120, 130, 150];
const SIZES = [50, 60, 70, 80, 90, 100, 120, 150];
const SLICES = [2, 3, 4, 5, 6];

const CUSTOM: { id: KitCustomKind; title: string; desc: string }[] = [
  {
    id: "croce",
    title: "La tua sagoma a croce",
    desc: "Da un'immagine, un disegno, un testo o l'IA: due copie che si incastrano a croce, come l'albero.",
  },
  {
    id: "zampe",
    title: "Il tuo profilo con le zampe",
    desc: "Un animale, un'auto o un personaggio visto di lato, con due paia di zampe da infilare, come il dinosauro.",
  },
  {
    id: "fette",
    title: "Il tuo modello 3D a fette",
    desc: "Un tuo STL, 3MF o OBJ tagliato in fette che si incastrano a griglia, come i modellini di cartone.",
  },
];

// colori per pezzo (2026-12-10): la cornice e ogni gruppo di pezzi con lo
// stesso nome hanno un filamento (servono tanti filamenti quanti colori
// diversi: AMS, cambio testina). Prende il posto del colore misto.
const PALETTE = ["#9aa5b1", "#e53935", "#1e88e5", "#43a047", "#fdd835", "#fb8c00", "#8e24aa", "#212121"];

function readB64(f: File): Promise<string> {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(",")[1] ?? "");
    r.onerror = () => rej(r.error);
    r.readAsDataURL(f);
  });
}

export default function KitCardGenerator({ initial }: { initial?: string }) {
  const { t } = useTranslation();
  const [models, setModels] = useState<KitCardModel[]>([]);
  const [model, setModel] = useState(initial ?? "");
  const [scale, setScale] = useState(100);
  const [preview, setPreview] = useState<KitCardPreview | KitCustomPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // generate
  const [source, setSource] = useState<"immagine" | "testo">("immagine");
  const [imageB64, setImageB64] = useState("");
  const [imageName, setImageName] = useState("");
  const [uploads, setUploads] = useState(0);
  const [text, setText] = useState("");
  const [modelB64, setModelB64] = useState("");
  const [modelName, setModelName] = useState("");
  const [size, setSize] = useState(80);
  const [slices, setSlices] = useState(4);
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [card, setCard] = useState(0);
  const [aiBusy, setAiBusy] = useState(false);
  const [colorMode, setColorMode] = useState<"uno" | "pezzi">("uno");
  const [groupColors, setGroupColors] = useState<Record<string, string>>({});

  const custom = CUSTOM.find((c) => `custom:${c.id}` === model)?.id ?? null;

  useEffect(() => {
    api
      .kitcardModels()
      .then((m) => {
        setModels(m);
        setModel((cur) => (m.some((x) => x.id === cur) || cur.startsWith("custom:") ? cur : m[0]?.id ?? ""));
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
    api
      .machines()
      .then((m) => setMachines(m.filter((x) => x.process === "fdm") as FdmMachine[]))
      .catch(() => undefined);
  }, []);

  const ready = custom
    ? custom === "fette"
      ? !!modelB64
      : source === "immagine"
        ? !!imageB64
        : !!text.trim()
    : !!model;

  useEffect(() => {
    if (!model || !ready) {
      setPreview(null);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(
      () => {
        setBusy(true);
        setError("");
        const req = custom
          ? api.kitcardCustomPreview({
              kind: custom,
              size,
              slices,
              text: custom !== "fette" && source === "testo" ? text : "",
              image_b64: custom !== "fette" && source === "immagine" ? imageB64 : undefined,
              model_b64: custom === "fette" ? modelB64 : undefined,
              model_name: custom === "fette" ? modelName : undefined,
              machine_id: machineId || undefined,
            })
          : api.kitcardPreview(model, scale / 100);
        req
          .then((p) => {
            if (!alive) return;
            setPreview(p);
            setCard(0);
          })
          .catch((e) => {
            if (!alive) return;
            setPreview(null);
            setError(e instanceof Error ? e.message : String(e));
          })
          .finally(() => alive && setBusy(false));
      },
      custom ? 400 : 0,
    );
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [model, scale, custom, size, slices, source, text, imageB64, modelB64, modelName, machineId, ready]);

  const cards = preview && "cards" in preview ? preview.cards : null;
  const cur = cards ? cards[Math.min(card, cards.length - 1)] : null;
  const stlB64 = cur ? cur.stl_b64 : preview?.stl_b64 ?? "";
  const fileName = cur ? cur.filename : preview?.filename ?? "kit_card.stl";
  const groups = useMemo(
    () => (preview ? ["Cornice", ...Array.from(new Set(preview.parts.map((p) => p.name)))] : []),
    [preview],
  );
  const colorOf = (g: string) => groupColors[g] ?? PALETTE[Math.max(0, groups.indexOf(g)) % PALETTE.length];
  const colorMap: Record<string, string> | undefined =
    colorMode === "pezzi" && groups.length > 1 ? Object.fromEntries(groups.map((g) => [g, colorOf(g)])) : undefined;
  // un filamento per ogni colore diverso, con i pezzi che lo usano
  const pieceColors = colorMap
    ? Array.from(new Set(groups.map((g) => colorOf(g).toLowerCase()))).map((hex) => ({
        hex,
        what: groups
          .filter((g) => colorOf(g).toLowerCase() === hex)
          .map((g) => (g === "Cornice" ? t("cornice") : t(g)))
          .join(", "),
      }))
    : null;
  const stlUrl = useMemo(() => (stlB64 ? `data:model/stl;base64,${stlB64}` : ""), [stlB64]);
  const curModel = models.find((m) => m.id === model);
  const notes = preview && "notes" in preview ? preview.notes : [];

  return (
    <Wizard
      steps={[
        {
          title: t("Cosa vuoi montare?"),
          help: t("Una kit card è una carta stampata in un colpo solo: i pezzi sono attaccati alla cornice come in un modellino. Li stacchi e li monti a incastro, senza colla."),
          content: (
            <>
              <h4>{t("Pronte da stampare")}</h4>
              <div className="calib-choices">
                {models.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    className={model === m.id ? "calib-choice is-on" : "calib-choice"}
                    onClick={() => setModel(m.id)}
                  >
                    <strong>{t(m.title)}</strong>
                    <span className="small muted">{t(m.desc)}</span>
                  </button>
                ))}
              </div>
              <h4>{t("Fatte da te")}</h4>
              <div className="calib-choices">
                {CUSTOM.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    className={custom === c.id ? "calib-choice is-on" : "calib-choice"}
                    onClick={() => setModel(`custom:${c.id}`)}
                  >
                    <strong>{t(c.title)}</strong>
                    <span className="small muted">{t(c.desc)}</span>
                  </button>
                ))}
              </div>
              {custom === "fette" && (
                <label>
                  {t("Il tuo modello 3D (STL, 3MF o OBJ)")}
                  <input
                    type="file"
                    accept=".stl,.3mf,.obj"
                    onChange={async (e) => {
                      const f = e.target.files?.[0];
                      if (!f) return;
                      setModelName(f.name);
                      setModelB64(await readB64(f));
                    }}
                  />
                  <span className="muted small">
                    {t("Vengono meglio i modelli pieni e compatti: un animale, un vaso, una testa. Le parti sottili (antenne, dita) spariscono fra una fetta e l'altra.")}
                  </span>
                </label>
              )}
              {custom && custom !== "fette" && (
                <>
                  <div className="calib-choices">
                    <button
                      type="button"
                      className={source === "immagine" ? "calib-choice is-on" : "calib-choice"}
                      onClick={() => setSource("immagine")}
                    >
                      <strong>{t("Un'immagine o un disegno")}</strong>
                      <span className="small muted">{t("Una foto, un logo, un disegno: o creala con l'IA da una frase.")}</span>
                    </button>
                    <button
                      type="button"
                      className={source === "testo" ? "calib-choice is-on" : "calib-choice"}
                      onClick={() => setSource("testo")}
                    >
                      <strong>{t("Un testo")}</strong>
                      <span className="small muted">{t("Un nome o una parola, in lettere piene unite da una barra.")}</span>
                    </button>
                  </div>
                  {source === "immagine" ? (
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
                      {imageB64 && (
                        <img className="brick-photo" src={`data:image;base64,${imageB64}`} alt={imageName || t("Immagine")} />
                      )}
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
                      <p className="muted small">
                        {custom === "zampe"
                          ? t("Serve un profilo visto di lato, con la pancia o il fondo in basso: le zampe si infilano lì.")
                          : t("Vengono meglio le sagome piene, con una parte larga al centro dal basso all'alto: lì passa la fessura.")}
                      </p>
                    </>
                  ) : (
                    <label>
                      {t("Testo")}
                      <input type="text" maxLength={24} value={text} onChange={(e) => setText(e.target.value)} placeholder={t("es. Giulia")} />
                    </label>
                  )}
                </>
              )}
            </>
          ),
          canNext: ready && !aiBusy,
          blockedHint: custom
            ? custom === "fette"
              ? t("Scegli il modello 3D.")
              : source === "testo"
                ? t("Scrivi il testo.")
                : t("Scegli un'immagine o creala con l'IA.")
            : undefined,
        },
        {
          title: t("Dimensione"),
          content: custom ? (
            <>
              <label>
                {t("Lato più lungo del modello montato")}
                <select value={size} onChange={(e) => setSize(Number(e.target.value))}>
                  {SIZES.map((s) => (
                    <option key={s} value={s}>
                      {s} mm
                    </option>
                  ))}
                </select>
              </label>
              {custom === "fette" && (
                <label>
                  {t("Fette per lato")}
                  <select value={slices} onChange={(e) => setSlices(Number(e.target.value))}>
                    {SLICES.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                  <span className="muted small">{t("Più fette = più fedele al modello, ma più pezzi da montare.")}</span>
                </label>
              )}
              <label>
                {t("Stampante (per la grandezza della carta)")}
                <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
                  <option value="">{t("Piatto da 18 cm (va bene per tutte)")}</option>
                  {machines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
              </label>
              {notes.length > 0 && (
                <div className="status-warn">
                  <ul>
                    {notes.map((n, i) => (
                      <li key={i}>{t(n)}</li>
                    ))}
                  </ul>
                </div>
              )}
              <p className="muted small">
                {t("I pezzi sono spessi 2,4 mm e le fessure sono sempre della misura giusta: cambia solo la grandezza delle sagome.")}
              </p>
            </>
          ) : (
            <>
              <label>
                {t("Dimensione del modello")}
                <select value={scale} onChange={(e) => setScale(Number(e.target.value))}>
                  {SCALES.map((s) => (
                    <option key={s} value={s}>
                      {s}%
                    </option>
                  ))}
                </select>
              </label>
              {curModel && (
                <p className="muted small">
                  {t("Montato misura circa {{w}} × {{d}} × {{h}} mm.", {
                    w: Math.round((curModel.size[0] * scale) / 100),
                    d: Math.round((curModel.size[1] * scale) / 100),
                    h: Math.round((curModel.size[2] * scale) / 100),
                  })}
                </p>
              )}
              <p className="muted small">
                {t("I pezzi sono spessi 2,4 mm e le fessure sono sempre della misura giusta: cambia solo la grandezza delle sagome. La carta è pensata per stare anche sul piatto da 18 cm dell'A1 mini.")}
              </p>
            </>
          ),
          canNext: !!preview && !busy,
          blockedHint: error || t("Aspetta l'anteprima."),
        },
        {
          title: t("Come si monta"),
          content: preview ? (
            <>
              <ol>
                {preview.steps.map((s, i) => (
                  <li key={i}>{t(s)}</li>
                ))}
              </ol>
              <p className="muted small">
                {t("I numeri sono stampati sulla cornice accanto a ogni pezzo. Stacca i pezzi piegandoli avanti e indietro, o con un tronchesino, e togli con una lima il residuo dell'attacco.")}
              </p>
              {cards && cards.length > 1 && (
                <p className="muted small">
                  {t("I pezzi stanno su {{n}} carte: i numeri continuano da una carta all'altra.", { n: cards.length })}
                </p>
              )}
              <details>
                <summary>{t("Pezzi sulla carta ({{n}})", { n: preview.parts.length })}</summary>
                <ul className="small">
                  {preview.parts.map((p) => (
                    <li key={p.n}>
                      {p.n}. {t(p.name)} · {p.size[0]} × {p.size[1]} mm
                    </li>
                  ))}
                </ul>
              </details>
            </>
          ) : (
            <BusyIndicator label={t("Preparo la carta…")} />
          ),
        },
      ]}
      finishLabel={t("Stampa la carta")}
      final={{
        title: t("Stampa la carta"),
        content: (
          <>
            {cards && cards.length > 1 && (
              <div className="panel guided-step">
                <h3>{t("Quale carta stampi adesso?")}</h3>
                <div className="calib-choices">
                  {cards.map((c, i) => (
                    <button
                      key={i}
                      type="button"
                      className={card === i ? "calib-choice is-on" : "calib-choice"}
                      onClick={() => setCard(i)}
                    >
                      <strong>{t("Carta {{n}}", { n: i + 1 })}</strong>
                      <span className="small muted">
                        {c.size[0]} × {c.size[1]} mm · {t("pezzi {{list}}", { list: c.parts.join(", ") })}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {groups.length > 1 && (
              <div className="panel guided-step">
                <h3>{t("Colori")}</h3>
                <div className="calib-choices">
                  <button type="button" className={colorMode === "uno" ? "calib-choice is-on" : "calib-choice"}
                    onClick={() => setColorMode("uno")}>
                    <strong>{t("Un colore solo")}</strong>
                    <span className="small muted">{t("Tutta la carta con un filamento: va bene su ogni stampante.")}</span>
                  </button>
                  <button type="button" className={colorMode === "pezzi" ? "calib-choice is-on" : "calib-choice"}
                    onClick={() => setColorMode("pezzi")}>
                    <strong>{t("Un colore per pezzo")}</strong>
                    <span className="small muted">
                      {t("Cornice e pezzi in colori diversi: serve una stampante con più filamenti (AMS, cambio testina).")}
                    </span>
                  </button>
                </div>
                {colorMode === "pezzi" && (
                  <div className="kit-colors">
                    {groups.map((g) => (
                      <label key={g} className="legend-item">
                        <input type="color" value={colorOf(g)}
                          onChange={(e) => setGroupColors((cur) => ({ ...cur, [g]: e.target.value }))} />{" "}
                        {g === "Cornice" ? t("Cornice e attacchi") : t(g)}
                      </label>
                    ))}
                    <div className="muted small">
                      {t("Colori diversi: {{n}}. Dai lo stesso colore a più pezzi se la stampante ha meno filamenti.", {
                        n: pieceColors?.length ?? 1,
                      })}
                    </div>
                  </div>
                )}
              </div>
            )}
            <GeneratorPrint
              key={`${preview && "id" in preview ? preview.id : model}-${card}-${colorMode}`}
              step={cards && cards.length > 1 ? 5 : 4}
              ready={preview !== null && !busy}
              notReadyHint={t("Aspetta l'anteprima.")}
              fixedMachineId={custom && machineId ? machineId : undefined}
              createJob={(mid, fp) =>
                preview && "id" in preview
                  ? api.kitcardCustomJob(preview.id, card, mid, fp, colorMap)
                  : api.kitcardJob(model, scale / 100, mid, fp, colorMap)
              }
              colors={pieceColors ? pieceColors.map((c) => c.hex) : null}
              colorLabels={pieceColors ? pieceColors.map((c, i) => t("filamento {{n}}: {{what}}", { n: i + 1, what: c.what })) : undefined}
              colorNote={t("Carica ogni filamento nello slot col suo numero. I pezzi con lo stesso colore usano lo stesso filamento.")}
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
                  <StlPreview stlB64={stlB64} />
                  {cards && cards.length > 1 && (
                    <div className="brick-nav">
                      <button type="button" className="btn btn-ghost" disabled={card === 0} onClick={() => setCard((c) => c - 1)}>
                        ‹
                      </button>
                      <strong>{t("Carta {{n}} di {{tot}}", { n: card + 1, tot: cards.length })}</strong>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={card >= cards.length - 1}
                        onClick={() => setCard((c) => c + 1)}
                      >
                        ›
                      </button>
                    </div>
                  )}
                  <div className="muted">
                    {t("Carta {{w}} × {{d}} mm · {{n}} pezzi", {
                      w: cur ? cur.size[0] : preview.size[0],
                      d: cur ? cur.size[1] : preview.size[1],
                      n: cur ? cur.parts.length : preview.parts.length,
                    })}
                  </div>
                  <details className="gen-downloads">
                    <summary>{t("Scarica il modello (per usarlo in un altro programma)")}</summary>
                    <a className="btn btn-ghost" href={stlUrl} download={fileName}>
                      {t("Scarica la STL ({{name}})", { name: fileName })}
                    </a>
                  </details>
                </div>
              ) : busy ? (
                <BusyIndicator label={t("Preparo la carta…")} />
              ) : custom ? (
                <p className="muted">{t("Scegli da cosa partire per vedere la carta.")}</p>
              ) : null}
            </div>
          </div>
        </div>
      }
    />
  );
}
