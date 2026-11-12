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

// Token del pallino (design system): rosso = error; giallo =
// paused/cancelling; verde = online e idle/printing; grigio =
// offline/not_configured (o non online).
function dotColor(status: PrinterStatus): string {
  if (status.state === "error") return "var(--err)";
  if (status.state === "paused" || status.state === "cancelling")
    return "var(--warn)";
  if (
    status.online &&
    (status.state === "idle" || status.state === "printing")
  )
    return "var(--ok)";
  return "var(--faint)";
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
        <span className="conn-dot" style={{ background: "var(--faint)" }} /> —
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
      <span className="conn-dot" style={{ background: dotColor(status) }} />
      <span className="conn-badge-state">{t(STATE_LABEL[status.state])}</span>
      {parts.length > 0 && (
        <span className="conn-badge-meta">{parts.join(" · ")}</span>
      )}
      {status.detail && <span className="conn-detail">{status.detail}</span>}
    </span>
  );
}