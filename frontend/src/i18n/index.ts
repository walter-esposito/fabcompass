// i18n (multilingua). L'italiano è la lingua "sorgente": i testi italiani
// sono anche le chiavi di traduzione, quindi l'italiano non ha bisogno di un
// dizionario (è il fallback). Ogni altra lingua è un file che mappa il testo
// italiano nella sua traduzione. Per aggiungere tedesco/francese/spagnolo:
// 1) crea src/i18n/locales/de.json (come en.json), 2) importalo qui sotto,
// 3) aggiungilo a LANGUAGES. Nient'altro da toccare.
import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import LanguageDetector from "i18next-browser-languagedetector";
import en from "./locales/en.json";

// Lingue disponibili nel selettore (ordine = ordine nel menu).
export const LANGUAGES: { code: string; label: string }[] = [
  { code: "it", label: "Italiano" },
  { code: "en", label: "English" },
  // { code: "de", label: "Deutsch" },
  // { code: "fr", label: "Français" },
  // { code: "es", label: "Español" },
];

void i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    resources: {
      // L'italiano non ha dizionario: le chiavi SONO l'italiano.
      it: { translation: {} },
      en: { translation: en },
    },
    fallbackLng: "it",
    supportedLngs: LANGUAGES.map((l) => l.code),
    // I testi italiani contengono ":" e "." e non sono chiavi gerarchiche.
    keySeparator: false,
    nsSeparator: false,
    interpolation: { escapeValue: false },
    detection: {
      order: ["localStorage", "navigator"],
      lookupLocalStorage: "orcaforge_lang",
      caches: ["localStorage"],
    },
  });

export default i18n;
