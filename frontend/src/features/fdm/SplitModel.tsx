import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type SplitCheck, type SplitResult } from "../../api/client";

// Dimensione del pezzo e divisione (2026-11-21, misura scelta 2026-12-07):
// il modello si può ingrandire o rimpicciolire; se diventa (o è già) più
// grande del piatto, FabCompass lo divide in pezzi che ci stanno, con i fori
// per i perni di allineamento. Ogni pezzo si stampa con il flusso normale.
// Progetti .3mf (MakerWorld ecc., 2026-12-07): la misura cambia dentro il
// progetto (colori e impostazioni restano); si divide solo con un oggetto.

const MARGIN = 10; // come services/fdm/split.py
const MAX_PARTS = 12;
const QUICK = [50, 100, 150, 200, 300];

// Come unire i pezzi (2026-12-07): perni e colla, viti con inserti filettati,
// coda di rondine. La geometria la fa il motore (services/fdm/split.py).
type Joint = "pins" | "inserts" | "dovetail";
const JOINTS: { id: Joint; label: string; desc: string }[] = [
  {
    id: "pins",
    label: "Perni e colla (consigliato)",
    desc: "Il più semplice: stampi anche i perni, li infili nei fori e incolli. Serve solo la colla.",
  },
  {
    id: "inserts",
    label: "Viti con inserti filettati",
    desc: "Più robusto e si può smontare. Servono inserti M3 a caldo, viti M3 e un saldatore per scaldare gli inserti.",
  },
  {
    id: "dovetail",
    label: "Coda di rondine",
    desc: "I pezzi si incastrano facendoli scorrere dall'alto e tengono anche senza colla. Ideale per scatole, pannelli e insegne. Se il modello è più alto del piatto, tra una fila e l'altra ci sono i perni con la colla.",
  },
];

// colla per materiale (materialOf di FilamentPicker)
const GLUE: Record<string, string> = {
  PLA: "Colla cianoacrilica in gel (tipo Attak): fa presa in pochi secondi. Per pezzi grandi o che reggono peso meglio l'epossidica bicomponente, che lascia 5–30 minuti per sistemarli.",
  PETG: "Epossidica bicomponente: sul PETG la cianoacrilica tiene poco.",
  PCTG: "Epossidica bicomponente: sul PCTG la cianoacrilica tiene poco.",
  ABS: "Acetone: scioglie la superficie e salda i pezzi come se fossero uno solo. Usalo con la finestra aperta e lontano da fiamme.",
  ASA: "Acetone: scioglie la superficie e salda i pezzi come se fossero uno solo. Usalo con la finestra aperta e lontano da fiamme.",
  TPU: "Colla per gomma flessibile: le colle rigide si crepano quando il pezzo si piega.",
};
const GLUE_ANY = "Epossidica bicomponente: va bene con quasi tutte le plastiche.";

function b64File(b64: string, name: string): File {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new File([bytes], name, { type: "model/stl" });
}

function fmt(v: number): string {
  return (Math.round(v * 10) / 10).toLocaleString();
}

export default function SplitModel({
  file,
  machineId,
  material,
  onPick,
}: {
  file: File | null;
  machineId: string;
  material?: string;
  onPick: (f: File) => void;
}) {
  const { t } = useTranslation();
  // il file caricato dall'utente (non i pezzi o le versioni ingrandite fatte qui)
  const [source, setSource] = useState<File | null>(null);
  const [base, setBase] = useState<SplitCheck | null>(null);
  const [pct, setPct] = useState(100);
  const [longest, setLongest] = useState("");
  const [res, setRes] = useState<SplitResult | null>(null);
  const [picked, setPicked] = useState("");
  const [applied, setApplied] = useState(100);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(false);
  const [joint, setJoint] = useState<Joint>("pins");
  const ours = useRef(new Set<File>());

  useEffect(() => {
    if (!file || ours.current.has(file)) return;
    setSource(file);
    setBase(null);
    setRes(null);
    setPct(100);
    setApplied(100);
    setPicked("");
    setErr("");
  }, [file]);

  useEffect(() => {
    if (!source || !machineId || !/\.(stl|obj|ply|3mf)$/i.test(source.name)) return;
    let cancelled = false;
    api
      .fdmSplitCheck(source, machineId)
      .then((c) => {
        if (cancelled) return;
        setBase(c);
        // più grande del piatto: il riquadro si apre da solo
        setOpen(c.fits === false);
      })
      .catch(() => !cancelled && setBase(null));
    return () => {
      cancelled = true;
    };
  }, [source, machineId]);

  const k = pct / 100;
  const size = base?.size?.map((v) => v * k) ?? null;
  const bed = base?.bed ?? null;
  useEffect(() => {
    // con il punto: un campo numerico non accetta la virgola (336,6 restava vuoto)
    if (base?.size) setLongest(String(Math.round(Math.max(...base.size) * k * 10) / 10));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, pct]);

  const project = !!source && /\.3mf$/i.test(source.name);
  if (source && project && base && base.fits === null && base.detail) {
    return (
      <div className="split-box">
        <strong>{t("Dimensione del pezzo")}</strong> <span className="muted small">{t(base.detail)}</span>
      </div>
    );
  }
  if (!source || !base?.size || !size || !bed) return null;
  const objects = base.objects ?? 1;

  const fits = size.every((v, i) => v <= bed[i]);
  const parts = size.reduce((n, v, i) => n * Math.max(1, Math.ceil((v - 1e-6) / Math.max(10, bed[i] - MARGIN))), 1);

  function setScale(p: number) {
    const v = Math.max(5, Math.min(2000, Math.round(p)));
    setPct(v);
    setRes(null);
    setErr("");
  }

  function use(f: File, label: string) {
    ours.current.add(f);
    setPicked(label);
    onPick(f);
  }

  async function applyScale() {
    if (!source) return;
    setBusy(true);
    setErr("");
    try {
      if (pct === 100) {
        setApplied(100);
        use(source, "");
        ours.current.delete(source);
      } else {
        const f = await api.fdmScale(source, k);
        setApplied(pct);
        use(f, f.name);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function doSplit() {
    if (!source) return;
    setBusy(true);
    setErr("");
    try {
      setRes(await api.fdmSplit(source, machineId, k, joint));
      setApplied(pct);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className={fits ? "split-box" : "split-box is-warn"} open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        <strong>{t("Dimensione del pezzo")}</strong>{" "}
        <span className="muted small">
          {base.fits === false && pct === 100
            ? t("più grande del piatto: scegli come dividerlo")
            : objects > 1
            ? t("{{n}} oggetti · li ingrandisco o rimpicciolisco tutti insieme", { n: objects })
            : t("{{x}} × {{y}} × {{z}} mm · puoi ingrandirlo anche più del piatto: lo divido in pezzi", {
                x: fmt(size[0]),
                y: fmt(size[1]),
                z: fmt(size[2]),
              })}
        </span>
      </summary>
      <div className="split-scale">
        <label>
          {t("Scala (%)")}
          <input type="number" min={5} max={2000} step={5} value={pct} onChange={(e) => setScale(Number(e.target.value) || 100)} />
        </label>
        <label>
          {t("Lato più lungo (mm)")}
          <input
            type="number"
            min={1}
            value={longest}
            onChange={(e) => setLongest(e.target.value)}
            onBlur={() => {
              const v = Number.parseFloat(longest.replace(",", "."));
              if (v > 0 && base.size) setScale((v / Math.max(...base.size)) * 100);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") (e.target as HTMLInputElement).blur();
            }}
          />
        </label>
        <div className="seg">
          {QUICK.map((q) => (
            <button key={q} type="button" className={pct === q ? "active" : ""} onClick={() => setScale(q)}>
              {q}%
            </button>
          ))}
        </div>
      </div>
      <p className="small">
        {t(
          objects > 1
            ? "L'oggetto più grande a questa misura: {{x}} × {{y}} × {{z}} mm (il piatto è {{bx}} × {{by}} × {{bz}} mm)."
            : "A questa misura: {{x}} × {{y}} × {{z}} mm (il piatto è {{bx}} × {{by}} × {{bz}} mm).",
          {
          x: fmt(size[0]),
          y: fmt(size[1]),
          z: fmt(size[2]),
          bx: bed[0],
          by: bed[1],
          bz: bed[2],
        })}{" "}
        {fits
          ? objects > 1
            ? t("Tutti gli oggetti stanno sul piatto.")
            : t("Sta sul piatto in un pezzo solo.")
          : objects > 1
          ? t("Non sta sul piatto. Posso dividere solo un oggetto alla volta: scegli una misura più piccola, oppure scarica l'oggetto da solo (STL).")
          : parts > MAX_PARTS
          ? t("Servirebbero {{n}} pezzi: troppi (massimo {{max}}). Scegli una misura più piccola.", { n: parts, max: MAX_PARTS })
          : t("Non sta sul piatto: lo divido in {{n}} pezzi da unire dopo la stampa. Scegli qui sotto come unirli.", { n: parts })}{" "}
        {project && fits && t("Colori e impostazioni del progetto restano uguali.")}
      </p>
      {fits ? (
        (pct !== applied || (pct !== 100 && !picked)) && (
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void applyScale()}>
            {busy ? t("Preparo il modello…") : pct === 100 ? t("Torna alla misura originale") : t("Usa questa misura")}
          </button>
        )
      ) : (
        parts <= MAX_PARTS &&
        objects === 1 &&
        !res && (
          <>
            <div className="split-joint" role="radiogroup" aria-label={t("Come unire i pezzi")}>
              <strong className="small">{t("Come unire i pezzi")}</strong>
              {JOINTS.map((j) => (
                <label key={j.id} className={joint === j.id ? "is-on" : ""}>
                  <input type="radio" name="split-joint" checked={joint === j.id} onChange={() => setJoint(j.id)} />
                  <span>
                    <strong>{t(j.label)}</strong>
                    <span className="muted small"> {t(j.desc)}</span>
                  </span>
                </label>
              ))}
            </div>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void doSplit()}>
              {busy ? t("Divido il modello…") : t("Dividi in {{n}} pezzi", { n: parts })}
            </button>
          </>
        )
      )}
      {fits && picked && pct === applied && pct !== 100 && (
        <div className="status-ok small">{t("In uso il modello al {{p}}%: continua con i passi.", { p: pct })}</div>
      )}
      {res && (
        <>
          <strong>{t("Modello diviso in {{n}} pezzi", { n: res.parts.length })}</strong>
          <p className="small muted">
            {res.pins
              ? t("Stampa un pezzo alla volta: scegli il pezzo, poi continua con i passi. Alla fine stampa i perni, infilali nei fori e incolla i pezzi.")
              : t("Stampa un pezzo alla volta: scegli il pezzo, poi continua con i passi. Qui sotto trovi come unirli.")}
          </p>
          <ul className="split-list">
            {res.parts.map((p) => (
              <li key={p.filename} className={picked === p.filename ? "is-on" : ""}>
                <span>
                  <strong>{p.name}</strong>
                  <span className="muted small"> · {p.size.join(" × ")} mm</span>
                </span>
                <button type="button" className="btn btn-ghost" onClick={() => use(b64File(p.stl_b64, p.filename), p.filename)}>
                  {picked === p.filename ? `✓ ${t("Scelto")}` : t("Stampa questo")}
                </button>
              </li>
            ))}
            {res.pins_stl_b64 && (
              <li className={picked === res.pins_filename ? "is-on" : ""}>
                <span>
                  <strong>{t("Perni di allineamento")}</strong>
                  <span className="muted small"> · {t("{{n}} perni da 5 mm (+1 di scorta)", { n: res.pins })}</span>
                </span>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => use(b64File(res.pins_stl_b64!, res.pins_filename), res.pins_filename)}
                >
                  {picked === res.pins_filename ? `✓ ${t("Scelto")}` : t("Stampa questo")}
                </button>
              </li>
            )}
          </ul>
          {res.notes.map((n) => (
            <div key={n} className="muted small">
              {t(n)}
            </div>
          ))}
          <JoinGuide res={res} material={material ?? ""} />
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => {
              setRes(null);
              setPicked("");
            }}
          >
            {t("Cambia il modo di unire i pezzi")}
          </button>
        </>
      )}
      {err && <div className="status-err">{err}</div>}
    </details>
  );
}

function JoinGuide({ res, material }: { res: SplitResult; material: string }) {
  const { t } = useTranslation();
  const joint = (res.joint ?? "pins") as Joint;
  const screws = Object.entries(res.screws ?? {});
  const glue = GLUE[material] ?? GLUE_ANY;
  const steps: string[] = [];
  if (joint === "inserts" && res.inserts) {
    steps.push(
      "Scalda il saldatore (circa 200 °C per il PLA, 230–240 °C per PETG e ABS). Appoggia l'inserto sul foro della faccia di taglio e spingilo dentro piano e dritto, finché è a filo. Lascialo raffreddare.",
    );
    steps.push(
      res.screws_from_below
        ? "Metti la vite nella tasca sotto il pezzo e infilala nel foro verso il taglio (con un po' di nastro sulla chiave non ti cade)."
        : "Infila la vite nel foro sulla superficie del pezzo.",
    );
    steps.push("Accosta i pezzi e stringi con la chiave a L da 2,5 mm, senza forzare: la plastica si spana.");
    steps.push("Per una giunta definitiva metti anche un po' di colla sulle facce prima di stringere.");
  } else if (joint === "dovetail" && res.dovetails) {
    steps.push("Prova l'incastro a secco: fai scendere un pezzo dall'alto sull'altro, i tenoni scorrono nelle scanalature. Se è duro, passa la carta vetrata sui tenoni.");
    if (res.pins) {
      steps.push(
        "Monta una fila alla volta partendo dal basso: ogni pezzo scende dall'alto lungo la coda di rondine del vicino e, sotto, sui perni della fila di sotto.",
      );
      steps.push(
        "La coda di rondine tiene i pezzi della stessa fila, non le file tra loro: fra una fila e l'altra ci sono solo i perni, quindi lì metti sempre la colla.",
      );
    } else {
      steps.push("Senza colla si può smontare; con un filo di colla sulle facce diventa definitivo.");
    }
  }
  if (res.pins) {
    steps.push(
      joint === "pins"
        ? "Prova i perni a secco, senza colla: devono entrare a mano. Se sono stretti, passa la carta vetrata sul perno."
        : joint === "dovetail"
          ? "Prima di appoggiare la fila successiva infila i perni nei fori in cima alla fila di sotto, con la colla."
          : "Dove ci sono i fori per i perni (tagli orizzontali): unisci prima i pezzi dello stesso strato, poi metti uno strato sull'altro con i perni e la colla.",
    );
  }
  if (joint === "pins" || res.pins) {
    steps.push("Passa la carta vetrata fine (grana 120–180) sulle facce di taglio: la colla tiene meglio.");
    steps.push("Metti la colla nei fori e sulle facce, poca vicino ai bordi perché non coli fuori, infila i perni e unisci i pezzi.");
    steps.push("Tienili stretti con nastro di carta o morsetti finché la colla fa presa (l'epossidica: qualche ora prima di caricarli).");
  }
  steps.push("Per nascondere le giunte: stucco per modellismo o epossidica nelle fessure, poi carta vetrata e vernice.");
  return (
    <details className="split-guide" open>
      <summary>
        <strong>{t("Come unire i pezzi")}</strong>
      </summary>
      {joint === "inserts" && res.inserts > 0 && (
        <p className="small">
          {t("Ti servono {{n}} inserti filettati M3 a caldo (lunghi 5–6 mm, diametro esterno circa 4,5 mm) e viti M3 a testa cilindrica con esagono incassato:", { n: res.inserts })}{" "}
          {screws.map(([len, n]) => `${n} × ${len} mm`).join(", ")}.
          {res.screws_from_below > 0 && " " + t("Per stringerle: chiave a L da 2,5 mm.")}
        </p>
      )}
      {joint === "dovetail" && res.dovetails > 0 && (
        <p className="small">{t("{{n}} incastri a coda di rondine: non servono pezzi in più.", { n: res.dovetails })}</p>
      )}
      <p className="small">
        <strong>{t("Colla")}</strong>
        {material && material !== "altro" ? ` (${material})` : ""}: {t(glue)}
      </p>
      <ol className="small">
        {steps.map((st) => (
          <li key={st}>{t(st)}</li>
        ))}
      </ol>
    </details>
  );
}
