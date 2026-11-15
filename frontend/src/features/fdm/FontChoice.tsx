import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type FdmFont } from "../../api/client";

// Scelta del font delle scritte (Biglietto, Portachiavi): "Classico" a
// puntini 5x7 (solo maiuscole, come sempre) o font veri (licenza OFL,
// inclusi nell'engine) con minuscole e accenti. Ogni opzione mostra
// un'anteprima "Abc 123" disegnata dall'engine.

let cache: FdmFont[] | null = null;

export function fontHint(face: string, t: (k: string) => string): string {
  return face === "classico"
    ? t("Lettere A-Z, numeri e i segni . , - ( ) / @ & + ; : ! ? ' (niente accenti).")
    : t("Maiuscole, minuscole, numeri e accenti. Con lettere molto piccole i font sottili (es. Corsivo) si stampano male: meglio 4 mm o più.");
}

export default function FontChoice({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { t } = useTranslation();
  const [fonts, setFonts] = useState<FdmFont[]>(cache ?? []);
  useEffect(() => {
    if (cache) return;
    let alive = true;
    api
      .fdmFonts()
      .then((r) => {
        cache = r.fonts;
        if (alive) setFonts(r.fonts);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  if (fonts.length === 0) return null;
  return (
    <div className="font-choice">
      <div className="small">{t("Carattere")}</div>
      <div className="font-choice-list">
        {fonts.map((f) => (
          <button
            key={f.id}
            type="button"
            className={value === f.id ? "font-opt active" : "font-opt"}
            onClick={() => onChange(f.id)}
            title={t(f.label)}
          >
            {f.sample_png_b64 ? (
              <img src={"data:image/png;base64," + f.sample_png_b64} alt={t(f.label)} />
            ) : (
              <span className="font-opt-classic">ABC 123</span>
            )}
            <span className="small">{t(f.label)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
