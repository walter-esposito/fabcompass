import { useTranslation } from "react-i18next";
import type { ConnectionState, PrinterStatus } from "../../types";

// Badge compatto dello stato stampante (wave 6-2): pallino colorato +
// label dello stato (italiano) + progress%, temperature (Noz/Bed),
// tempo rimanente, file corrente e detail dell'engine (se presente,
// in piccolo). Null-safe: status null => "—".
const STATE_LABEL: Record<ConnectionState, string> = {
  idle: "Pronta",
  printing: "In stampa",
  paused: "In pausa",
  cancelling: "Annullamento",
  error: "Errore",
  offline: "Offline",
  not_configured: "Non configurata",
};

// Verde: online e idle/printing; giallo: paused/cancelling; rosso:
// error; grigio: offline/not_configured (o non online).
function dotClass(status: PrinterStatus): string {
  if (status.state === "error") return "conn-dot conn-dot-red";
  if (status.state === "paused" || status.state === "cancelling")
    return "conn-dot conn-dot-yellow";
  if (
    status.online &&
    (status.state === "idle" || status.state === "printing")
  )
    return "conn-dot conn-dot-green";
  return "conn-dot conn-dot-gray";
}

export default function ConnectionBadge({
  status,
}: {
  status: PrinterStatus | null;
}) {
  const { t } = useTranslation();
  if (!status) {
    return (
      <span className="conn-badge">
        <span className="conn-dot conn-dot-gray" /> —
      </span>
    );
  }
  const parts: string[] = [];
  if (status.progress != null) parts.push(`${Math.round(status.progress)}%`);
  const temps: string[] = [];
  if (status.nozzle_temp != null)
    temps.push(`Noz ${Math.round(status.nozzle_temp)}°`);
  if (status.bed_temp != null) temps.push(`Bed ${Math.round(status.bed_temp)}°`);
  if (temps.length > 0) parts.push(temps.join(" / "));
  if (status.time_remaining_min != null)
    parts.push(`~${Math.round(status.time_remaining_min)} min`);
  if (status.file) parts.push(status.file);
  return (
    <span className="conn-badge">
      <span className={dotClass(status)} />
      <span className="conn-badge-state">{t(STATE_LABEL[status.state])}</span>
      {parts.length > 0 && (
        <span className="conn-badge-meta">{parts.join(" · ")}</span>
      )}
      {status.detail && <span className="conn-detail">{status.detail}</span>}
    </span>
  );
}