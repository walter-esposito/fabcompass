import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type MixInfo, type PurgeMode } from "../../api/client";

// Dove spurga la stampante al cambio colore (2026-12-02, richiesta utente).
// La scelta resta salvata per la stampante. Con più testine (Snapmaker U1)
// si può togliere la torre: ogni colore ha il suo ugello. Con un solo
// ugello che cambia filamento la torre serve, ma può essere più piccola
// spurgando anche nel riempimento e nei supporti.

const OPTIONS: Record<"multi" | "single", { id: PurgeMode; label: string; hint: string }[]> = {
  multi: [
    {
      id: "torre",
      label: "Torre di spurgo (consigliata)",
      hint: "Accanto al pezzo si stampa una torretta: ogni testina, quando rientra, ci fa ripartire il filamento. I colori sul pezzo partono puliti.",
    },
    {
      id: "nessuna",
      label: "Nessuna torre",
      hint: "La testina che rientra si pulisce da sola. Meno filamento e circa un terzo del tempo in meno, ma sul pezzo può restare qualche filo o un inizio di linea più sottile.",
    },
  ],
  single: [
    {
      id: "torre",
      label: "Torre di spurgo (consigliata)",
      hint: "Il colore vecchio rimasto nell'ugello finisce in una torretta accanto al pezzo.",
    },
    {
      id: "riempimento",
      label: "Torre più piccola",
      hint: "Parte del colore vecchio finisce dentro il pezzo (riempimento) e nei supporti, dove non si vede: meno spreco, torre più bassa.",
    },
  ],
};

export default function PurgeChoice({ machineId, onChange }: { machineId: string; onChange?: (m: PurgeMode) => void }) {
  const { t } = useTranslation();
  const [mix, setMix] = useState<MixInfo | null>(null);
  const [mode, setMode] = useState<PurgeMode | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    setMix(null);
    setMode(null);
    setErr("");
    Promise.all([api.fdmMixing(machineId), api.fdmPurge(machineId)])
      .then(([m, p]) => {
        if (!alive) return;
        setMix(m);
        setMode(p.mode);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [machineId]);

  if (!mix || !mix.available || !mode) return null;
  const opts = OPTIONS[mix.toolchanger ? "multi" : "single"];
  // una scelta salvata che non vale per questa stampante conta come torre
  const cur = opts.some((o) => o.id === mode) ? mode : "torre";
  const hint = opts.find((o) => o.id === cur)?.hint ?? "";

  async function pick(m: PurgeMode) {
    if (m === cur) return;
    setErr("");
    try {
      const r = await api.setFdmPurge(machineId, m);
      setMode(r.mode);
      onChange?.(r.mode);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="supports-toggle">
      <span className="supports-label">{t("Cambio colore")}</span>
      <div className="seg" role="group" aria-label={t("Cambio colore")}>
        {opts.map((o) => (
          <button
            key={o.id}
            type="button"
            className={`seg-btn${cur === o.id ? " seg-btn-on" : ""}`}
            onClick={() => void pick(o.id)}
          >
            {t(o.label)}
          </button>
        ))}
      </div>
      <div className="muted" style={{ flexBasis: "100%" }}>{t(hint)}</div>
      {err && <div className="status-err" style={{ flexBasis: "100%" }}>{err}</div>}
    </div>
  );
}
