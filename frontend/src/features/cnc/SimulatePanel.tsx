import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type SimResult } from "../../api/client";

// Simulazione del pezzo finito (2026-11-21): tutti i file del lavoro (uno
// per fresa) uno dopo l'altro sullo stesso grezzo, come apparira' il legno.
// Si calcola solo quando l'utente apre il pannello.

export interface SimStepIn {
  jobId: string;
  toolD?: number;
  angle?: number | null;
}

export default function SimulatePanel({ steps, thickness }: { steps: SimStepIn[]; thickness?: number }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [res, setRes] = useState<SimResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const key = steps.map((s) => s.jobId).join(",") + `|${thickness ?? ""}`;

  useEffect(() => {
    setRes(null);
    setErr("");
  }, [key]);

  useEffect(() => {
    if (!open || res || busy || !steps.length) return;
    setBusy(true);
    api
      .cncSimulate({
        steps: steps.map((s) => ({ job_id: s.jobId, tool_d: s.toolD, angle: s.angle ?? undefined })),
        thickness,
      })
      .then(setRes)
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => setBusy(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, key]);

  return (
    <details className="panel sim-panel" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        <strong>{t("Il pezzo finito")}</strong>{" "}
        <span className="muted small">{t("simulazione: guarda il risultato prima di tagliare")}</span>
      </summary>
      {busy && <div className="muted">{t("Simulo la fresa…")}</div>}
      {err && <div className="status-err">{err}</div>}
      {res && (
        <div className="sim-result">
          <img src={`data:image/png;base64,${res.png_b64}`} alt={t("Pezzo finito simulato")} />
          <ul className="small">
            <li>
              {t("Materiale {{th}} mm, taglio più profondo {{d}} mm.", { th: res.thickness_mm, d: res.deepest_mm })}
            </li>
            <li>
              {res.through_pct > 0
                ? t("Le zone scure sono tagliate da parte a parte.")
                : t("Nessun taglio passante: il pezzo resta attaccato al materiale.")}
            </li>
            {res.pieces > 0 && (
              <li>
                {t("{{n}} parti si staccano del tutto (per esempio il ritaglio dentro un foro): tienile ferme o aggiungi i ponticelli.", { n: res.pieces })}
              </li>
            )}
            {res.deepest_mm > res.thickness_mm + 0.05 && (
              <li>{t("La fresa scende sotto il materiale: usa un piano di sacrificio sotto il pezzo.")}</li>
            )}
          </ul>
        </div>
      )}
    </details>
  );
}
