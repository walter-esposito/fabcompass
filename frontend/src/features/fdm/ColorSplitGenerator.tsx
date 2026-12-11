import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type ColorSplitMode, type ColorSplitPreview, type ColorSplitNote, type ColorSplitStep } from "../../api/client";
import Wizard from "../../components/Wizard";
import BusyIndicator from "../../components/BusyIndicator";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";
import type { FdmMachine } from "./types";

// Un colore per pezzo (2026-12-09): un modello a più colori diventa un pezzo
// per colore, da stampare con un filamento solo (niente cambi, niente spurgo,
// anche su una stampante a un colore) e poi montare. La geometria (sedi,
// tenoni, gioco) la fa il motore: services/fdm/colorsplit.py.

const SCALES = [50, 75, 100, 125, 150, 200];

// da dove si infila un pezzo incassato (motore: _insert_dir)
const FROM: Record<string, string> = {
  alto: "dall'alto",
  basso: "da sotto",
  destra: "da destra",
  sinistra: "da sinistra",
  dietro: "da dietro",
  davanti: "da davanti",
};

function Swatch({ hex }: { hex: string }) {
  return <span className="cs-swatch" style={{ background: hex }} aria-hidden="true" />;
}

export default function ColorSplitGenerator() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [scale, setScale] = useState(100);
  const [preview, setPreview] = useState<ColorSplitPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [exploded, setExploded] = useState(true);
  const [plate, setPlate] = useState<{ ext: number; plate: number } | null>(null);
  const [done, setDone] = useState<Record<string, boolean>>({});
  // come si stampa (2026-12-10): un piatto per colore, o tutti i colori
  // insieme sulle multicolore (un oggetto alla volta / strato per strato)
  const [mode, setMode] = useState<"colore" | ColorSplitMode>("colore");
  const [mixedPlate, setMixedPlate] = useState(0);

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

  // la divisione si rifà a ogni cambio di modello, stampante o misura
  useEffect(() => {
    if (files.length === 0 || !machineId) {
      setPreview(null);
      return;
    }
    let alive = true;
    setBusy(true);
    setError("");
    setPreview(null);
    setPlate(null);
    setDone({});
    api
      .colorsplitPreview(files, machineId, scale / 100)
      .then((p) => {
        if (!alive) return;
        setPreview(p);
        setPlate(p.colors[0] ? { ext: p.colors[0].ext, plate: 0 } : null);
        setMode(p.mixed.oggetti ? "oggetti" : "colore");
        setMixedPlate(0);
      })
      .catch((e) => alive && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => alive && setBusy(false));
    return () => {
      alive = false;
    };
  }, [files, machineId, scale]);

  const byExt = useMemo(() => {
    const m = new Map<number, ColorSplitPreview["colors"][number]>();
    for (const c of preview?.colors ?? []) m.set(c.ext, c);
    return m;
  }, [preview]);
  const nameOf = (ext?: number) => (ext !== undefined && byExt.has(ext) ? t(byExt.get(ext)!.name) : "?");
  const intoNames = (s: ColorSplitStep) => s.into.map((e) => nameOf(e)).join(t(" e "));

  function stepText(s: ColorSplitStep): string {
    const name = nameOf(s.piece);
    if (s.how === "base") return t("Parti dal pezzo {{name}}: è la base su cui si monta il resto.", { name });
    if (s.how === "press")
      return t("Infila il pezzo {{name}} nelle sue sedi nel pezzo {{into}}, {{from}}: entra a pressione.", {
        name,
        into: intoNames(s),
        from: t(FROM[s.from ?? ""] ?? "dall'alto"),
      });
    if (s.how === "tenon")
      return t("Appoggia il pezzo {{name}} sul pezzo {{into}}: il dente entra nella sua sede e lo tiene al posto giusto.", {
        name,
        into: intoNames(s),
      });
    if (s.how === "glue")
      return t("Incolla il pezzo {{name}} al pezzo {{into}}, dove si toccano.", { name, into: intoNames(s) });
    return t("Il pezzo {{name}} non tocca gli altri: è un oggetto a sé.", { name });
  }

  function noteText(n: ColorSplitNote): string {
    const piece = nameOf(n.piece);
    const into = nameOf(n.into);
    switch (n.code) {
      case "painted":
        return t("Una parte del colore {{piece}} è dipinta su superfici curve o in zone troppo sottili (circa {{area}} mm²): lì non ci sta una piastrina, esce del colore del pezzo sotto. Puoi ritoccarla dopo con un pennarello o un colore acrilico.", {
          piece,
          area: n.area ?? 0,
        });
      case "inlay": {
        const names = (n.pieces ?? []).map((e) => nameOf(e));
        if (names.length === 1)
          return t("Il colore {{piece}} era dipinto sulle facce piatte del modello: è diventato piastrine di 1-2 mm che entrano a pressione nella loro sede, a filo con la superficie.", {
            piece: names[0],
          });
        return t("I colori {{pieces}} erano dipinti sulle facce piatte del modello: sono diventati piastrine di 1-2 mm che entrano a pressione nella loro sede, a filo con la superficie.", {
          pieces: names.join(t(" e ")),
        });
      }
      case "layers":
        return t("Dove un colore è dipinto su un'intera faccia orizzontale (il fondo, il piano) o a fasce tutt'attorno (le strisce di un cono), il modello è tagliato a strati: ogni strato è un pezzo, uniti con dente e incavo o, se le pareti sono sottili, con la colla.");
      case "small":
        return t("{{count}} dettagli {{piece}} sono troppo piccoli per stamparli e maneggiarli da soli: restano del colore {{into}}. Puoi colorarli dopo con un pennarello o un colore acrilico.", {
          count: n.count ?? 1,
          piece,
          into,
        });
      case "glue":
        return t("I pezzi {{piece}} e {{into}} si toccano solo di lato o su una superficie curva: lì non c'è un incastro, si incollano.", { piece, into });
      case "glue_too":
        return t("Fra i pezzi {{piece}} e {{into}} le pareti sono sottili: il dente c'è solo in alcuni punti, metti anche un velo di colla.", { piece, into });
      case "blocked":
        return t("Il pezzo {{piece}} è racchiuso nel pezzo {{into}} e non si può infilare da nessuna parte: va incollato e potrebbe non entrare. Se succede, taglia il modello in due con «Dimensione e divisione».", {
          piece,
          into,
        });
      default:
        return "";
    }
  }

  const parts = useMemo(
    () =>
      (preview?.assembled ?? []).map((a) => ({
        stlB64: exploded ? a.exploded_b64 : a.stl_b64,
        colorHex: a.hex,
      })),
    [preview, exploded],
  );
  const plates = (preview?.colors ?? []).flatMap((c) =>
    c.plates.map((p, i) => ({ c, p, i, key: `${c.ext}-${i}` })),
  );
  const cur = plates.find((x) => plate && x.c.ext === plate.ext && x.i === plate.plate);
  const totalGrams = (preview?.colors ?? []).reduce((s, c) => s + c.grams, 0);
  const mixedPlates = mode === "colore" ? [] : (preview?.mixed[mode] ?? []);
  const mp = mixedPlates[mixedPlate];
  const mpParts = useMemo(
    () => (mp ? mp.groups.map((g) => ({ stlB64: g.stl_b64, colorHex: byExt.get(g.ext)?.hex ?? "#888" })) : []),
    [mp, byExt],
  );
  const singlePlates = plates.length;
  const modeChoices: { id: "colore" | ColorSplitMode; label: string; desc: string }[] = preview
    ? [
        {
          id: "colore",
          label: t("Un piatto per colore"),
          desc: t("{{n}} piatti, un filamento alla volta. Va bene su ogni stampante.", { n: singlePlates }),
        },
        ...(preview.mixed.oggetti
          ? [
              {
                id: "oggetti" as const,
                label: t("Tutti i colori insieme, un oggetto alla volta"),
                desc: t("{{n}} piatti. La stampante finisce i pezzi di un colore e passa al successivo: un cambio filamento per colore.", {
                  n: preview.mixed.oggetti.length,
                }),
              },
            ]
          : []),
        ...(preview.mixed.strati
          ? [
              {
                id: "strati" as const,
                label: t("Tutti i colori insieme, strato per strato"),
                desc: t("{{n}} piatti con i pezzi vicini: la testina cambia a ogni strato, senza spurgo perché ogni colore ha la sua testina.", {
                  n: preview.mixed.strati.length,
                }),
              },
            ]
          : []),
      ]
    : [];

  return (
    <Wizard
      steps={[
        {
          title: t("Il modello a colori"),
          help: t("Carica un modello a più colori: FabCompass lo divide in un pezzo per colore. Ogni pezzo si stampa con un filamento solo, senza cambi colore e senza spreco di plastica, anche su una stampante a un colore. Poi i pezzi si incastrano."),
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
                {t("Modello a colori")}
                <input
                  type="file"
                  multiple
                  accept=".3mf,.stl,.obj"
                  onChange={(e) => setFiles(Array.from(e.target.files ?? []))}
                />
              </label>
              <p>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() =>
                    api
                      .colorsplitSample()
                      .then((f) => setFiles([f]))
                      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
                  }
                >
                  {t("Non hai un modello? Prova con l'esempio (targhetta a tre colori)")}
                </button>
              </p>
              {files.length > 0 && (
                <p className="small">
                  {t("Modello: {{names}}", { names: files.map((f) => f.name).join(", ") })}
                </p>
              )}
              <p className="muted small">
                {t("Va bene un progetto .3mf con una parte per colore (Bambu Studio, OrcaSlicer, PrusaSlicer, molti modelli di MakerWorld), oppure più file STL scelti insieme, uno per colore, come li danno molti autori.")}
              </p>
              {files.length > 1 && (
                <p className="muted small">
                  {t("{{n}} file: ognuno diventa un colore. Il colore vero lo scegli tu quando stampi ogni pezzo.", { n: files.length })}
                </p>
              )}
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
              <details>
                <summary>{t("Perché dividere per colori?")}</summary>
                <p className="small">
                  {t("Con più colori in una stampa sola, la stampante cambia filamento a ogni strato: ci mette di più e butta plastica nello spurgo, a volte più di quella del pezzo. Stampando un colore alla volta non c'è nessun cambio: ogni pezzo esce pulito e veloce, e ti basta una stampante con un solo filamento.")}
                </p>
                <p className="small">
                  {t("Conviene con modelli a zone di colore grandi: insegne, scritte, portachiavi, personaggi a blocchi. Non conviene con colori a puntini o righe sottili: quei pezzi sarebbero troppo piccoli da montare.")}
                </p>
                <p className="small">
                  {t("Vanno bene sia i modelli con una parte per colore sia quelli dipinti con il pennello di Bambu Studio o OrcaSlicer: il colore dipinto su una faccia piatta diventa una piastrina da incastrare, quello su un'intera faccia orizzontale o a fasce tutt'attorno diventa uno strato. Le macchie di colore su superfici curve restano del colore del pezzo, da ritoccare.")}
                </p>
              </details>
            </>
          ),
          canNext: !!preview && !busy,
          blockedHint: error || (busy ? t("Divido il modello…") : t("Carica il modello.")),
        },
        {
          title: t("I pezzi"),
          help: t("Un pezzo (o un gruppo di pezzi) per colore. Le sedi e i denti per montarli li ha già fatti FabCompass, con un piccolo gioco perché entrino senza forzare."),
          content: preview ? (
            <>
              <ul className="cs-colors">
                {preview.colors.map((c) => (
                  <li key={c.ext}>
                    <Swatch hex={c.hex} /> <strong>{t(c.name)}</strong>{" "}
                    <span className="muted small">
                      {c.pieces === 1 ? t("1 pezzo") : t("{{n}} pezzi", { n: c.pieces })} ·{" "}
                      {t("circa {{g}} g", { g: c.grams })} ·{" "}
                      {c.plates.length === 1 ? t("1 piatto") : t("{{n}} piatti", { n: c.plates.length })}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="muted small">
                {t("Misura del modello montato: {{x}} × {{y}} × {{z}} mm · circa {{g}} g di filamento in tutto, senza spurgo.", {
                  x: preview.size[0],
                  y: preview.size[1],
                  z: preview.size[2],
                  g: Math.round(totalGrams),
                })}
              </p>
              {preview.notes.length > 0 && (
                <div className="status-warn">
                  <ul>
                    {preview.notes.map((n, i) => (
                      <li key={i}>{noteText(n)}</li>
                    ))}
                  </ul>
                </div>
              )}
              <details>
                <summary>{t("Come si uniscono i pezzi")}</summary>
                <ul className="small">
                  <li>{t("A pressione: un colore incassato in un altro (per esempio le scritte nella base) entra nella sua sede.")}</li>
                  <li>{t("Piastrina: un colore dipinto su una faccia piatta diventa una piastrina sottile che entra a pressione nella sua sede, a filo con la superficie. Nei pezzi sottili attraversa tutto lo spessore, come un puzzle.")}</li>
                  <li>{t("A strati: un fondo dipinto o una fascia tutt'attorno diventa una fetta del modello, impilata sulle altre con dente e incavo (o incollata, se le pareti sono sottili).")}</li>
                  <li>{t("Con il dente: dove un colore appoggia sull'altro, sotto c'è un dente e nell'altro pezzo il suo incavo. Tiene i pezzi al posto giusto.")}</li>
                  <li>{t("Con la colla: dove i pezzi si toccano solo di lato o su una curva non c'è spazio per un incastro.")}</li>
                </ul>
              </details>
            </>
          ) : busy ? (
            <BusyIndicator label={t("Divido il modello…")} />
          ) : null,
          canNext: !!preview && !busy,
        },
        {
          title: t("Come si monta"),
          content: preview ? (
            <>
              <ol>
                {preview.steps.map((s, i) => (
                  <li key={i}>
                    <Swatch hex={byExt.get(s.piece)?.hex ?? "#888"} /> {stepText(s)}
                  </li>
                ))}
              </ol>
              <p className="muted small">
                {t("Prova a secco prima di incollare. Se un pezzo entra troppo duro, passa una lima o carta vetrata fine sul dente; se balla, una goccia di colla. Il gioco usato è {{c}} mm per lato.", { c: preview.clear })}
              </p>
              <p className="muted small">
                {t("Il gioco giusto dipende dalla stampante: con la")}{" "}
                <Link to="/fdm?tab=calibra&idea=incastri">{t("Prova degli incastri")}</Link>{" "}
                {t("FabCompass lo regola sulla tua.")}
              </p>
            </>
          ) : (
            <BusyIndicator label={t("Divido il modello…")} />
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
              {modeChoices.length > 1 && (
                <>
                  <p className="small">{t("La tua stampante ha più colori: puoi stampare i pezzi di colori diversi sullo stesso piatto.")}</p>
                  <div className="calib-choices">
                    {modeChoices.map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        className={mode === m.id ? "calib-choice is-on" : "calib-choice"}
                        onClick={() => {
                          setMode(m.id);
                          setMixedPlate(0);
                        }}
                      >
                        <strong>{m.label}</strong>
                        <span className="small muted">{m.desc}</span>
                      </button>
                    ))}
                  </div>
                  {mode === "oggetti" && (
                    <p className="muted small">
                      {t("Fra un gruppo e l'altro FabCompass lascia lo spazio per la testina, così scendendo non urta i pezzi già finiti; solo l'ultimo gruppo stampato può essere più alto della barra della testina. Per questo sul piatto ne stanno meno.")}
                    </p>
                  )}
                  {!preview?.mix.toolchanger && (
                    <p className="muted small">
                      {t("«Strato per strato» non c'è: con un ugello solo (AMS o cambio filamento) cambierebbe filamento a ogni strato, con lo spreco che dividere per colori evita.")}
                    </p>
                  )}
                </>
              )}
              {mode !== "colore" && (
                <>
                  <div className="calib-choices">
                    {mixedPlates.map((pl, i) => (
                      <button
                        key={i}
                        type="button"
                        className={mixedPlate === i ? "calib-choice is-on" : "calib-choice"}
                        onClick={() => setMixedPlate(i)}
                      >
                        <strong>
                          {t("Piatto {{n}}", { n: i + 1 })} {done[`${mode}-${i}`] ? "✓" : ""}
                        </strong>
                        <span className="small muted">
                          {pl.colors.map((e) => (
                            <Swatch key={e} hex={byExt.get(e)?.hex ?? "#888"} />
                          ))}{" "}
                          {pl.size[0]} × {pl.size[1]} mm
                        </span>
                      </button>
                    ))}
                  </div>
                  {mp && (
                    <>
                      <StlPreview stlB64={mp.groups[0]?.stl_b64 ?? ""} parts={mpParts} zUp />
                      {mp.tall && (
                        <p className="muted small">
                          {t("Un gruppo è più alto della barra della testina: lo slicer lo stampa per ultimo.")}
                        </p>
                      )}
                      <label className="small">
                        <input
                          type="checkbox"
                          checked={!!done[`${mode}-${mixedPlate}`]}
                          onChange={(e) => setDone((d) => ({ ...d, [`${mode}-${mixedPlate}`]: e.target.checked }))}
                        />{" "}
                        {t("Questo piatto l'ho già stampato")}
                      </label>
                    </>
                  )}
                </>
              )}
              {mode === "colore" && (
              <>
              <p className="muted small">
                {t("Un piatto per colore: carica il filamento di quel colore, prepara e stampa. Poi passa al piatto dopo.")}
              </p>
              <div className="calib-choices">
                {plates.map(({ c, p, i, key }) => (
                  <button
                    key={key}
                    type="button"
                    className={cur?.key === key ? "calib-choice is-on" : "calib-choice"}
                    onClick={() => setPlate({ ext: c.ext, plate: i })}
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
              {cur && (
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
                    <a className="btn btn-ghost" href={`data:model/stl;base64,${cur.p.stl_b64}`} download={cur.p.filename}>
                      {t("Scarica la STL ({{name}})", { name: cur.p.filename })}
                    </a>
                  </details>
                </>
              )}
              </>
              )}
            </div>
            {mode !== "colore" && mp && preview && (
              <GeneratorPrint
                colorMix={false}
                key={`${preview.id}-${mode}-${mixedPlate}`}
                step={5}
                fixedMachineId={machineId}
                ready={!busy}
                notReadyHint={t("Aspetta la divisione.")}
                colors={mp.colors.map((e) => byExt.get(e)?.hex ?? "#888")}
                colorLabels={mp.colors.map((e, i) => t("filamento {{n}}: {{name}}", { n: i + 1, name: nameOf(e) }))}
                colorNote={t("Carica i filamenti negli slot (o nelle testine) indicati: la stampante stampa tutti i pezzi di un colore e poi passa al successivo.")}
                title={t("Stampa il piatto {{n}}", { n: mixedPlate + 1 })}
                createJob={(mid, fp) => api.colorsplitJob(preview.id, 0, mixedPlate, mid, fp, mode)}
              />
            )}
            {mode === "colore" && cur && preview && (
              <GeneratorPrint
                colorMix={false}
                key={`${preview.id}-${cur.key}`}
                step={5}
                fixedMachineId={machineId}
                ready={!busy}
                notReadyHint={t("Aspetta la divisione.")}
                colors={null}
                title={t("Stampa il piatto {{name}}", { name: t(cur.c.name) })}
                createJob={(mid, fp) => api.colorsplitJob(preview.id, cur.c.ext, cur.i, mid, fp)}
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
                  <StlPreview stlB64={preview.assembled[0]?.stl_b64 ?? ""} parts={parts} zUp />
                  <label className="small">
                    <input type="checkbox" checked={exploded} onChange={(e) => setExploded(e.target.checked)} />{" "}
                    {t("Pezzi separati (esploso)")}
                  </label>
                </div>
              ) : busy ? (
                <BusyIndicator label={t("Divido il modello…")} />
              ) : (
                <p className="muted">{t("Carica un modello a colori per vedere i pezzi.")}</p>
              )}
            </div>
          </div>
        </div>
      }
    />
  );
}
