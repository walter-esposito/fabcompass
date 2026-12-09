import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type KitCardModel, type KitCardPreview } from "../../api/client";
import Wizard from "../../components/Wizard";
import BusyIndicator from "../../components/BusyIndicator";
import StlPreview from "./StlPreview";
import GeneratorPrint from "./GeneratorPrint";

// Kit card da montare (2026-12-08): una carta stampata in un colpo solo con
// tutti i pezzi di un modello piatto, attaccati alla cornice come i pezzi di
// un modellino. Si staccano, si montano a incastro, senza colla.

const SCALES = [60, 70, 80, 90, 100, 110, 120, 130, 150];

export default function KitCardGenerator({ initial }: { initial?: string }) {
  const { t } = useTranslation();
  const [models, setModels] = useState<KitCardModel[]>([]);
  const [model, setModel] = useState(initial ?? "");
  const [scale, setScale] = useState(100);
  const [preview, setPreview] = useState<KitCardPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .kitcardModels()
      .then((m) => {
        setModels(m);
        setModel((cur) => (m.some((x) => x.id === cur) ? cur : m[0]?.id ?? ""));
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  useEffect(() => {
    if (!model) return;
    let alive = true;
    setBusy(true);
    setError("");
    api
      .kitcardPreview(model, scale / 100)
      .then((p) => alive && setPreview(p))
      .catch((e) => {
        if (!alive) return;
        setPreview(null);
        setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => alive && setBusy(false));
    return () => {
      alive = false;
    };
  }, [model, scale]);

  const stlUrl = useMemo(() => (preview ? `data:model/stl;base64,${preview.stl_b64}` : ""), [preview]);
  const cur = models.find((m) => m.id === model);

  return (
    <Wizard
      steps={[
        {
          title: t("Cosa vuoi montare?"),
          help: t("Una kit card è una carta stampata in un colpo solo: i pezzi sono attaccati alla cornice come in un modellino. Li stacchi e li monti a incastro, senza colla."),
          content: (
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
          ),
          canNext: !!model,
        },
        {
          title: t("Dimensione"),
          content: (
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
              {cur && (
                <p className="muted small">
                  {t("Montato misura circa {{w}} × {{d}} × {{h}} mm.", {
                    w: Math.round((cur.size[0] * scale) / 100),
                    d: Math.round((cur.size[1] * scale) / 100),
                    h: Math.round((cur.size[2] * scale) / 100),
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
          <GeneratorPrint
            step={4}
            ready={preview !== null && !busy}
            notReadyHint={t("Aspetta l'anteprima.")}
            colors={null}
            createJob={(machineId, fp) => api.kitcardJob(model, scale / 100, machineId, fp)}
            mixModel={{
              name: preview?.filename ?? "kit_card.stl",
              get: () =>
                preview
                  ? new File([Uint8Array.from(atob(preview.stl_b64), (c) => c.charCodeAt(0))], preview.filename, {
                      type: "model/stl",
                    })
                  : null,
            }}
          />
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
                  <StlPreview stlB64={preview.stl_b64} />
                  <div className="muted">
                    {t("Carta {{w}} × {{d}} mm · {{n}} pezzi", { w: preview.size[0], d: preview.size[1], n: preview.parts.length })}
                  </div>
                  <details className="gen-downloads">
                    <summary>{t("Scarica il modello (per usarlo in un altro programma)")}</summary>
                    <a className="btn btn-ghost" href={stlUrl} download={preview.filename}>
                      {t("Scarica la STL ({{name}})", { name: preview.filename })}
                    </a>
                  </details>
                </div>
              ) : busy ? (
                <BusyIndicator label={t("Preparo la carta…")} />
              ) : null}
            </div>
          </div>
        </div>
      }
    />
  );
}
