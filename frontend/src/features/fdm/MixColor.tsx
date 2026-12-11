import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type MixInfo, type MixSpec } from "../../api/client";

// Colori misti e sfumature (OrcaSlicer 2.5, stile FullSpectrum, 2026-11-21):
// le testine stampano strati sottilissimi alternati e da lontano si vede
// un colore nuovo, oppure un colore che sfuma dal basso verso l'alto.

type Mode = "off" | "mix" | "gradient";
const DEFAULT_COLORS = ["#FFFFFF", "#E53935", "#1E88E5", "#FDD835"];

export default function MixColor({
  machineId,
  fileName,
  onChange,
}: {
  machineId: string;
  fileName: string | null;
  onChange: (spec: MixSpec | null) => void;
}) {
  const { t } = useTranslation();
  const [info, setInfo] = useState<MixInfo | null>(null);
  const [mode, setMode] = useState<Mode>("off");
  const [colors, setColors] = useState<string[]>(DEFAULT_COLORS);
  const [a, setA] = useState(2);
  const [b, setB] = useState(3);
  const [ratio, setRatio] = useState(50); // % del primo colore
  const [from, setFrom] = useState(90); // sfumatura: % del primo colore in basso
  const [to, setTo] = useState(10); // ... e in cima
  const [shown, setShown] = useState<Record<string, string> | null>(null);

  useEffect(() => {
    setInfo(null);
    if (!machineId) return;
    let alive = true;
    api
      .fdmMixing(machineId)
      .then((i) => alive && setInfo(i))
      .catch(() => alive && setInfo({ available: false, tools: 0, detail: null }));
    return () => {
      alive = false;
    };
  }, [machineId]);

  // Colori delle testine: quelli caricati davvero nella stampante scelta.
  // Al cambio di stampante si riparte dai colori di esempio, poi si
  // leggono i suoi (senza connessione restano gli esempi, modificabili).
  const [fromPrinter, setFromPrinter] = useState(false);
  useEffect(() => {
    setColors(DEFAULT_COLORS);
    setFromPrinter(false);
    if (!machineId) return;
    let alive = true;
    api
      .printerFilaments(machineId)
      .then((r) => {
        if (!alive) return;
        const loaded = r.filaments
          .filter((f) => !f.external && f.slot != null)
          .sort((x, y) => (x.slot ?? 0) - (y.slot ?? 0))
          .map((f) => (f.color && /^#[0-9a-f]{6}$/i.test(f.color) ? f.color.toUpperCase() : null));
        if (!loaded.some((c) => c)) return;
        setColors(DEFAULT_COLORS.map((d, i) => loaded[i] ?? d));
        setFromPrinter(true);
      })
      .catch(() => {
        /* stampante non collegata: restano i colori di esempio */
      });
    return () => {
      alive = false;
    };
  }, [machineId]);

  const tools = Math.min(4, Math.max(2, info?.tools ?? 2));
  const okFile = !fileName || /\.(stl|obj)$/i.test(fileName);
  // solo stampanti a piu' testine: con l'AMS sarebbe un cambio per strato
  const usable = !!info?.available && !!info?.toolchanger && okFile;
  const spec: MixSpec | null =
    !usable || mode === "off" || a === b || a > tools || b > tools
      ? null
      : {
          colors: colors.slice(0, tools),
          components: [a, b],
          ratios: [ratio / 100, 1 - ratio / 100],
          gradient: mode === "gradient",
          range: [from / 100, to / 100],
          sublayer: true,
        };
  const key = JSON.stringify(spec);

  useEffect(() => {
    onChange(spec);
    if (!spec) {
      setShown(null);
      return;
    }
    let alive = true;
    api
      .fdmMixPreview(spec)
      .then((p) => alive && setShown(p))
      .catch(() => alive && setShown(null));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (!info) return null;
  if (!info.available || !info.toolchanger) {
    return (
      <details className="mix-box">
        <summary>{t("Colore misto o sfumatura")}</summary>
        <p className="muted small">{t(info.detail ?? "Non disponibile per questa stampante.")}</p>
      </details>
    );
  }

  const swatch =
    shown && mode === "gradient"
      ? `linear-gradient(to top, ${shown.bottom}, ${shown.middle}, ${shown.top})`
      : shown?.mixed;

  return (
    <div className="mix-box">
      <strong>{t("Colore misto o sfumatura")}</strong>
      <p className="muted small">
        {t("Le testine stampano strati sottilissimi di due colori alternati: da vicino vedi righe fini, da mezzo metro un colore nuovo. Con la sfumatura il colore cambia dal basso verso l'alto. Si vede sulle pareti: la faccia in cima mostra l'ultimo strato.")}
      </p>
      {!okFile && <div className="hint-warn small">{t("Funziona con un modello STL o OBJ (un pezzo di un colore).")}</div>}
      {okFile && (
        <>
          <div className="seg" role="group">
            {(
              [
                ["off", "Un colore"],
                ["mix", "Colore misto"],
                ["gradient", "Sfumatura"],
              ] as const
            ).map(([m, label]) => (
              <button key={m} type="button" className={mode === m ? "active" : ""} onClick={() => setMode(m)}>
                {t(label)}
              </button>
            ))}
          </div>
          {mode !== "off" && (
            <>
              <div className="mix-tools">
                <span className="small">
                  {fromPrinter
                    ? t("Colori caricati nelle testine (letti dalla stampante):")
                    : t("Colori caricati nelle testine (di esempio: scegli quelli che hai caricato):")}
                </span>
                {colors.slice(0, tools).map((c, i) => (
                  <label key={i} className="mix-tool">
                    <span className="small">{t("Testina {{n}}", { n: i + 1 })}</span>
                    <input
                      type="color"
                      value={c}
                      onChange={(e) => setColors((cur) => cur.map((x, k) => (k === i ? e.target.value.toUpperCase() : x)))}
                    />
                  </label>
                ))}
              </div>
              <div className="mix-pick">
                <label>
                  {mode === "gradient" ? t("Colore in basso") : t("Primo colore")}
                  <select value={a} onChange={(e) => setA(Number(e.target.value))}>
                    {colors.slice(0, tools).map((_, i) => (
                      <option key={i} value={i + 1}>
                        {t("Testina {{n}}", { n: i + 1 })}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {mode === "gradient" ? t("Colore in cima") : t("Secondo colore")}
                  <select value={b} onChange={(e) => setB(Number(e.target.value))}>
                    {colors.slice(0, tools).map((_, i) => (
                      <option key={i} value={i + 1}>
                        {t("Testina {{n}}", { n: i + 1 })}
                      </option>
                    ))}
                  </select>
                </label>
                {swatch && (
                  <div className="mix-swatch" style={{ background: swatch }} title={t("Colore che vedrai da lontano")} />
                )}
              </div>
              {a === b && <div className="hint-warn small">{t("Scegli due testine diverse.")}</div>}
              {mode === "mix" ? (
                <label>
                  {t("Quanto del primo colore: {{n}}%", { n: ratio })}
                  <input type="range" min={10} max={90} step={5} value={ratio} onChange={(e) => setRatio(Number(e.target.value))} />
                </label>
              ) : (
                <>
                  <label>
                    {t("In basso: {{n}}% del primo colore", { n: from })}
                    <input type="range" min={0} max={100} step={5} value={from} onChange={(e) => setFrom(Number(e.target.value))} />
                  </label>
                  <label>
                    {t("In cima: {{n}}% del primo colore", { n: to })}
                    <input type="range" min={0} max={100} step={5} value={to} onChange={(e) => setTo(Number(e.target.value))} />
                  </label>
                </>
              )}
              <ul className="muted small">
                <li>{t("Carica nelle testine i colori indicati qui sopra, nello stesso ordine.")}</li>
                <li>{t("Rende meglio con filamenti opachi e colori chiari; i colori scuri coprono più dei chiari.")}</li>
                {info.detail && <li>{t(info.detail)}</li>}
                <li>{t("Ci vuole più tempo: ogni strato si stampa in due parti, con un cambio di testina.")}</li>
              </ul>
            </>
          )}
        </>
      )}
    </div>
  );
}
