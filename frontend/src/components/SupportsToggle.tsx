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
  { id: "on", label: "ON", hint: "Genera supporti" },
  { id: "off", label: "OFF", hint: "Nessun supporto" },
  { id: "auto", label: "AUTO", hint: "Default stampante (profilo macchina)" },
];

export default function SupportsToggle({
  value,
  onChange,
  showTree = false,
  supportType = "normal",
  onSupportTypeChange,
}: SupportsToggleProps) {
  return (
    <div className="supports-toggle">
      <span className="supports-label">Supporti</span>
      <div className="seg" role="group" aria-label="Supporti">
        {OPTIONS.map((o) => (
          <button
            key={o.id}
            type="button"
            className={`seg-btn${value === o.id ? " seg-btn-on" : ""}`}
            title={o.hint}
            onClick={() => onChange(o.id)}
          >
            {o.label}
          </button>
        ))}
      </div>
      {showTree && value === "on" && (
        <div className="seg" role="group" aria-label="Tipo di supporto">
          {(["normal", "tree"] as SupportType[]).map((t) => (
            <button
              key={t}
              type="button"
              className={`seg-btn${supportType === t ? " seg-btn-on" : ""}`}
              title={
                t === "normal"
                  ? "Supporti normali"
                  : "Supporti ad albero (piu' facili da rimuovere)"
              }
              onClick={() => onSupportTypeChange?.(t)}
            >
              {t === "normal" ? "Normali" : "Ad albero"}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}