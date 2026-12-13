// Calibrazione rapida (2026-12-13, richiesta dell'utente: «una stampa con
// poco materiale per tutte le calibrazioni di un filamento nuovo»).
// Due stampe: la torre della temperatura (cambia per tutto il piatto, quindi
// va prima e da sola), poi un piatto con flusso, supporti e retrazione.
// Il pressure advance resta una prova a parte.
import { useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type CalibInfo, type CalibRequest, type CalibSpec, type CalibTest } from "../../api/client";
import Wizard from "../../components/Wizard";
import GeneratorPrint from "./GeneratorPrint";
import CalibFilamentLink from "./CalibFilamentLink";

type Key = "flusso" | "supporti" | "retrazione";

export default function RapidCalibCard({
  req,
  setup,
  info,
  onSaved,
  onOpen,
}: {
  req: Omit<CalibRequest, "test">;
  setup: ReactNode;
  info: CalibInfo | null;
  onSaved: () => void;
  onOpen: (t: CalibTest) => void;
}) {
  const { t } = useTranslation();
  const [sp, setSp] = useState<CalibSpec | null>(null);
  const [pick, setPick] = useState<Record<Key, number | null>>({ flusso: null, supporti: null, retrazione: null });
  const [saved, setSaved] = useState("");
  const [savedN, setSavedN] = useState(0);
  const [err, setErr] = useState("");
  const temp = info?.saved.temperature;

  useEffect(() => {
    api
      .calibSpec({ ...req, test: "rapida" })
      .then(setSp)
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function save() {
    setErr("");
    try {
      const r = await api.calibSaveRapid({ ...req, ...pick });
      const v = r.value;
      const parts = [
        typeof v.flow_ratio === "number" ? t("flusso {{v}}", { v: v.flow_ratio.toFixed(3) }) : "",
        typeof v.support_top_z === "number" ? t("supporti {{v}} mm", { v: v.support_top_z.toFixed(2) }) : "",
        typeof v.retraction_length === "number" ? t("retrazione {{v}} mm", { v: v.retraction_length.toFixed(1) }) : "",
      ].filter(Boolean);
      setSaved(parts.join(", "));
      setSavedN((n) => n + 1);
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  const row = (key: Key, title: string, how: string, values: number[], label: (v: number, i: number) => [string, string]) => (
    <div className="calib-rapid-group">
      <h4>{title}</h4>
      <p className="muted small">{how}</p>
      <div className="calib-choices">
        {values.map((v, i) => {
          const [a, b] = label(v, i);
          return (
            <button
              key={i}
              type="button"
              className={pick[key] === i ? "calib-choice is-on" : "calib-choice"}
              onClick={() => setPick((p) => ({ ...p, [key]: i }))}
            >
              <span className="small muted">{a}</span>
              <strong>{b}</strong>
            </button>
          );
        })}
        <button
          type="button"
          className={pick[key] === null ? "calib-choice is-on" : "calib-choice"}
          onClick={() => setPick((p) => ({ ...p, [key]: null }))}
        >
          <span className="small muted">{t("non salvare")}</span>
          <strong>—</strong>
        </button>
      </div>
    </div>
  );

  return (
    <Wizard
      steps={[
        { title: t("Stampante e filamento"), content: setup },
        {
          title: t("1ª stampa: la temperatura"),
          content: (
            <>
              <p>
                {t("La temperatura cambia per tutto il piatto (l'ugello è uno) e le altre prove dipendono da lei: per questo si stampa prima, da sola, con la torre delle temperature.")}
              </p>
              {typeof temp === "number" ? (
                <div className="status-ok">
                  ✓ {t("Temperatura già trovata per questo filamento: {{v}} °C. Puoi passare al piatto.", { v: Math.round(temp) })}
                </div>
              ) : (
                <div className="status-warn">
                  {t("Per questo filamento la temperatura non è ancora salvata: fai prima la torre delle temperature, poi torna qui.")}{" "}
                  <button type="button" className="btn btn-small" onClick={() => onOpen("temperatura")}>
                    {t("Fai la prova della temperatura")}
                  </button>
                </div>
              )}
              <p className="muted small">
                {t("Il pressure advance non è nel piatto: cambia per tutta la testina e si fa con la sua prova. Alcune stampanti, come molte Bambu Lab, lo calibrano da sole prima di ogni stampa.")}
              </p>
            </>
          ),
        },
        {
          title: t("2ª stampa: il piatto"),
          bare: true,
          content: (
            <>
              <div className="panel guided-step">
                <p>
                  {t("Su un piatto solo: 5 blocchetti per il flusso, 5 mensoline per i supporti e la torre a due colonnine per la retrazione. Circa 25 g di filamento e poco più di un'ora.")}
                </p>
                <p className="muted small">
                  {t("Lo slicer dispone i pezzi come vuole: il numero di ogni blocchetto e di ogni mensolina lo dicono i puntini in cima.")}
                </p>
                {typeof temp !== "number" && (
                  <div className="status-warn small">{t("Senza la prova della temperatura il piatto usa quella del profilo.")}</div>
                )}
              </div>
              <GeneratorPrint
                step={3}
                title={t("Stampa il piatto")}
                ready={!!req.machine_id}
                notReadyHint={t("Scegli la stampante.")}
                filamentChoice={false}
                createJob={() => api.calibJob({ ...req, test: "rapida" })}
                colors={null}
                colorMix={false}
                fixedMachineId={req.machine_id}
              />
            </>
          ),
        },
      ]}
      finishLabel={t("L'ho stampato: scegli i migliori")}
      changeNote={t("Puoi tornare a un passo per stampare di nuovo la prova o sceglierne un'altra.")}
      final={{
        title: t("Scegli i migliori"),
        content: (
          <div className="panel guided-step">
            <h3>
              <span className="guided-n">4</span> {t("Scegli i migliori")}
            </h3>
            {sp?.flow &&
              row(
                "flusso",
                t("Flusso"),
                t("Passa il dito sulla faccia in alto dei 5 blocchetti: scegli quella più liscia e piena, senza righe in rilievo né fessure."),
                sp.flow,
                (v, i) => [
                  `${t("blocco {{n}}", { n: i + 1 })} ${"•".repeat(i + 1)}`,
                  `${Math.round((v - 1) * 100) > 0 ? "+" : ""}${Math.round((v - 1) * 100)}%`,
                ],
              )}
            {sp?.support &&
              row(
                "supporti",
                t("Supporti"),
                t("Stacca il supporto da ogni mensolina con le dita: scegli quella con lo spazio più piccolo che si stacca ancora, lì il sotto è più liscio."),
                sp.support,
                (v, i) => [`${t("mensolina {{n}}", { n: i + 1 })} ${"•".repeat(i + 1)}`, `${v.toFixed(2)} mm`],
              )}
            {sp?.retr &&
              row(
                "retrazione",
                t("Retrazione"),
                t("Fra le due colonnine, contando dal basso (ogni piano è alto 4 mm): scegli il piano più basso senza fili."),
                sp.retr,
                (v, i) => [t("piano {{n}}", { n: i + 1 }), `${v.toFixed(1)} mm`],
              )}
            <div className="conn-actions">
              <button
                type="button"
                className="btn btn-primary"
                disabled={pick.flusso === null && pick.supporti === null && pick.retrazione === null}
                onClick={() => void save()}
              >
                {t("Salva i valori scelti")}
              </button>
              {saved && <span className="status-ok">✓ {t("Salvato: {{v}}. Li uso da ora in tutte le stampe con questo filamento.", { v: saved })}</span>}
            </div>
            {saved && req.machine_id && (
              <CalibFilamentLink
                key={savedN}
                machineId={req.machine_id}
                preset={req.filament_preset ?? ""}
                test="rapida"
                material={req.material ?? "PLA"}
                onLinked={onSaved}
              />
            )}
            {err && <div className="status-err">{err}</div>}
          </div>
        ),
      }}
    />
  );
}
