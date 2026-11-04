import { useTranslation } from "react-i18next";
import { LANGUAGES } from "../i18n";

// Selettore lingua (in alto a destra nella barra). La scelta viene salvata
// (localStorage) e riletta all'avvio successivo.
export default function LanguageSwitcher() {
  const { i18n, t } = useTranslation();
  const current = (i18n.resolvedLanguage || i18n.language || "it").split("-")[0];
  return (
    <label className="lang-switch" title={t("Lingua")}>
      <span className="lang-switch-icon" aria-hidden="true">🌐</span>
      <select
        aria-label={t("Lingua")}
        value={LANGUAGES.some((l) => l.code === current) ? current : "it"}
        onChange={(e) => void i18n.changeLanguage(e.target.value)}
      >
        {LANGUAGES.map((l) => (
          <option key={l.code} value={l.code}>
            {l.label}
          </option>
        ))}
      </select>
    </label>
  );
}
