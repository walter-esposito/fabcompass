import { useTranslation } from "react-i18next";
import type { SupportType, SupportsMode } from "../types";

// Supporti FDM (engine, 2026-10-31): controllo tre stato ON/OFF/AUTO
// + selezione del tipo (normali/ad albero, solo quando ON) quando
// l'endpoint accetta support_type (pagina FDM dedicata). Usato in
// FdmPage, ImportPage e SitesPage (solo macchine fdm).
interface SupportsToggleProps {
  value: SupportsMode;
  onChange: (value: SupportsMode) => void;
  // Solo pagina FDM: tipo (normali/albero) quando supports = ON.
  showTree?: boolean;
  supportType?: SupportType;
  onSupportTypeChange?: (type: SupportType) => void;
}

const OPTIONS: { id: SupportsMode; label: string; hint: string }[] = [
  { id: "on", label: "Sì", hint: "Genera supporti" },
  { id: "off", label: "No", hint: "Nessun supporto" },
  { id: "auto", label: "Auto", hint: "Decide il profilo della stampante" },
];

export default function SupportsToggle({
  value,
  onChange,
  showTree = false,
  supportType = "normal",
  onSupportTypeChange,
}: SupportsToggleProps) {
  const { t } = useTranslation();
  const activeHint = OPTIONS.find((o) => o.id === value)?.hint ?? "";
  return (
    <div className="supports-toggle">
      <span className="supports-label">{t("Supporti")}</span>
      <div className="seg" role="group" aria-label={t("Supporti")}>
        {OPTIONS.map((o) => (
          <button
            key={o.id}
            type="button"
            className={`seg-btn${value === o.id ? " seg-btn-on" : ""}`}
            title={t(o.hint)}
            onClick={() => onChange(o.id)}
          >
            {t(o.label)}
          </button>
        ))}
      </div>
      <div className="muted" style={{ flexBasis: "100%" }}>{t(activeHint)}</div>
      {showTree && value === "on" && (
        <div className="seg" role="group" aria-label={t("Tipo di supporto")}>
          {(["normal", "tree"] as SupportType[]).map((st) => (
            <button
              key={st}
              type="button"
              className={`seg-btn${supportType === st ? " seg-btn-on" : ""}`}
              title={
                st === "normal"
                  ? t("Supporti normali")
                  : t("Supporti ad albero (più facili da rimuovere)")
              }
              onClick={() => onSupportTypeChange?.(st)}
            >
              {st === "normal" ? t("Normali") : t("Ad albero")}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}