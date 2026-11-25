import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

// "Sta succedendo qualcosa" (2026-11-25, richiesta dell'utente): mentre l'IA
// crea un'immagine o il modello 3D, al posto di un blocco fermo un cerchio
// che gira, i secondi passati e, se si sa quanto ci mette di solito, una
// barra che avanza (fino al 90% al tempo previsto, poi rallenta: non arriva
// mai al 100% da sola). Il motore non dà l'avanzamento vero.

export default function BusyIndicator({
  label,
  expectedS,
  hint,
}: {
  label: string;
  /** quanto ci mette di solito (secondi), per la barra; senza, solo il tempo */
  expectedS?: number;
  hint?: string;
}) {
  const { t } = useTranslation();
  const [t0] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const h = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(h);
  }, []);
  const s = Math.max(0, Math.floor((now - t0) / 1000));
  const e = expectedS && expectedS > 0 ? expectedS : 0;
  const frac = e ? (s < e ? (0.9 * s) / e : 0.9 + 0.08 * (1 - Math.exp(-(s - e) / e))) : 0;
  const mm = Math.floor(s / 60);
  const elapsed = mm > 0 ? `${mm}:${String(s % 60).padStart(2, "0")}` : t("{{s}} s", { s });
  return (
    <div className="busy" role="status" aria-live="polite">
      <div className="busy-row">
        <span className="busy-spin" aria-hidden="true" />
        <span className="busy-label">{label}</span>
        <span className="busy-time muted small">{elapsed}</span>
      </div>
      {e > 0 && (
        <>
          <div className="busy-bar" aria-hidden="true">
            <div className="busy-fill" style={{ width: `${Math.round(frac * 100)}%` }} />
          </div>
          <div className="muted small">
            {s <= e
              ? t("Di solito ci mette circa {{e}} s.", { e: Math.round(e) })
              : t("Ci sta mettendo più del solito: è normale se il PC è occupato.")}
          </div>
        </>
      )}
      {hint && <div className="muted small">{hint}</div>}
    </div>
  );
}
