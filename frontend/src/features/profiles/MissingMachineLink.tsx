import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import "./profiles.css";

// Sotto ogni scelta della macchina: porta ad "Aggiungi la tua macchina".
export default function MissingMachineLink() {
  const { t } = useTranslation();
  return (
    <Link to="/profiles#aggiungi" className="muted small missing-machine">
      {t("La tua macchina non c'è? Aggiungila")} →
    </Link>
  );
}
