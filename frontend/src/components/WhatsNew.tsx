// Novità dopo un aggiornamento (2026-12-13, richiesta dell'utente). Al primo
// avvio di una versione nuova mostra l'elenco delle novità (novita.json, lo
// stesso che il workflow mette in latest.json per la finestra «Aggiorna ora»),
// in italiano o in inglese secondo la lingua dell'app. Chi installa da zero
// non la vede: c'è la guida al primo avvio.
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import pkg from "../../package.json";
import novita from "../novita.json";

const KEY = "fabcompass.novita.vista";
const SETUP_KEY = "orcaforge.setup.v1";

type Entry = { version: string; it: string[]; en: string[] };

export default function WhatsNew() {
  const { t, i18n } = useTranslation();
  const [entry, setEntry] = useState<Entry | null>(null);

  useEffect(() => {
    try {
      const cur = pkg.version;
      const last = localStorage.getItem(KEY);
      if (last === cur) return;
      const old = localStorage.getItem(SETUP_KEY) === "done";
      const e = (novita as Entry[]).find((x) => x.version === cur);
      if (old && e) setEntry(e);
      else localStorage.setItem(KEY, cur);
    } catch {
      /* localStorage non disponibile: niente novità */
    }
  }, []);

  if (!entry) return null;
  const items = i18n.language?.startsWith("it") ? entry.it : entry.en;
  const close = () => {
    try {
      localStorage.setItem(KEY, entry.version);
    } catch {
      /* ignora */
    }
    setEntry(null);
  };
  return (
    <div className="intent-modal-back" onClick={close}>
      <div
        className="intent-modal firstrun whatsnew"
        role="dialog"
        aria-modal="true"
        aria-label={t("Novità di FabCompass {{v}}", { v: entry.version })}
        onClick={(e) => e.stopPropagation()}
      >
        <h2>{t("Novità di FabCompass {{v}}", { v: entry.version })}</h2>
        <p className="muted small">{t("FabCompass si è aggiornato. Ecco cosa cambia:")}</p>
        <ul>
          {items.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
        <div className="conn-actions">
          <button type="button" className="btn btn-primary" onClick={close}>
            {t("Ho capito")}
          </button>
        </div>
      </div>
    </div>
  );
}
