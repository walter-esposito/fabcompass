import { useTranslation } from "react-i18next";

// Scelta "Scritte" dei generatori con testo (Portachiavi, Biglietto):
// in rilievo (sporgono, altezza a scelta) oppure a filo (dentro la base:
// superficie liscia, i due colori affiancati sugli stessi strati; solo a
// 2 colori). Engine: campo inlay; a 2 colori in rilievo le scritte sono
// ancorate 0,6 mm nella base (anchor di default).

export type Lettering = "rilievo" | "filo";

const HEIGHTS: { value: string; label: string }[] = [
  { value: "0.6", label: "0,6 mm (3 strati)" },
  { value: "1.0", label: "1 mm" },
  { value: "1.5", label: "1,5 mm" },
  { value: "2.0", label: "2 mm" },
];

export default function LetteringChoice({
  lettering,
  onLettering,
  emboss,
  onEmboss,
  twoColors,
}: {
  lettering: Lettering;
  onLettering: (v: Lettering) => void;
  emboss: string;
  onEmboss: (v: string) => void;
  twoColors: boolean;
}) {
  const { t } = useTranslation();
  const inlay = lettering === "filo";
  return (
    <>
      <div className="guided-row">
        <label>
          {t("Scritte")}
          <div className="seg">
            <button type="button" className={!inlay ? "active" : ""} onClick={() => onLettering("rilievo")}>
              {t("In rilievo")}
            </button>
            <button type="button" className={inlay ? "active" : ""} onClick={() => onLettering("filo")}>
              {t("A filo (liscio)")}
            </button>
          </div>
        </label>
        <label>
          {inlay ? t("Spessore del colore") : t("Altezza scritte")}
          <select value={emboss} onChange={(e) => onEmboss(e.target.value)}>
            {HEIGHTS.map((h) => (
              <option key={h.value} value={h.value}>
                {t(h.label)}
              </option>
            ))}
            {!HEIGHTS.some((h) => h.value === emboss) && <option value={emboss}>{emboss} mm</option>}
          </select>
        </label>
      </div>
      <div className="muted small">
        {inlay
          ? t("Le scritte stanno dentro la base: la faccia sopra è liscia e i due colori sono affiancati sugli stessi strati. Serve la stampa a 2 colori.")
          : twoColors
            ? t("Le scritte sporgono dalla base. A 2 colori vengono anche ancorate 0,6 mm dentro la base, così non si staccano.")
            : t("Le scritte sporgono dalla base, nello stesso colore: si leggono grazie all'ombra.")}
      </div>
    </>
  );
}
