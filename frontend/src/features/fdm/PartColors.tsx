import { useTranslation } from "react-i18next";

// Pupazzetto (2026-12-02, richiesta dell'utente): il colore di ogni parte
// (pelle, capelli, occhiali, maglia...) si sceglie fra i filamenti della
// stampa. Il valore è "chiave:filamento,..." (filamento da 0); le parti non
// scelte restano come le decide la foto.

type Part = { key: string; label: string; filament: number };

function parse(v: string): Record<string, number> {
  const out: Record<string, number> = {};
  for (const item of v.split(",")) {
    const [k, n] = item.split(":");
    if (k && n !== undefined && !Number.isNaN(Number(n))) out[k.trim()] = Number(n);
  }
  return out;
}

export default function PartColors({
  parts,
  colors,
  value,
  onChange,
}: {
  parts: Part[] | null;
  colors: string[];
  value: string;
  onChange: (v: string) => void;
}) {
  const { t } = useTranslation();
  const chosen = parse(value);
  if (!parts) {
    return (
      <div className="part-colors muted small">
        {t("Dopo «Crea il modello 3D» qui puoi scegliere il colore di ogni parte (capelli, occhiali, maglia…).")}
      </div>
    );
  }
  function pick(key: string, i: number) {
    const next = { ...chosen, [key]: i };
    onChange(
      Object.entries(next)
        .map(([k, n]) => `${k}:${n}`)
        .join(","),
    );
  }
  return (
    <div className="part-colors">
      <div className="part-colors-head">
        <strong>{t("Colore di ogni parte")}</strong>
        {value && (
          <button type="button" className="link-btn" onClick={() => onChange("")}>
            {t("Rimetti come dalla foto")}
          </button>
        )}
      </div>
      <div className="muted small">{t("Tocca il colore che vuoi per ogni parte: si aggiorna l'anteprima.")}</div>
      {parts.map((p) => {
        const cur = chosen[p.key] ?? p.filament;
        return (
          <div key={p.key} className="part-row">
            <span className="part-name">{t(p.label)}</span>
            <span className="part-swatches">
              {colors.map((c, i) => (
                <button
                  key={i}
                  type="button"
                  className={`part-swatch${cur === i ? " active" : ""}`}
                  style={{ background: c }}
                  title={t("filamento {{n}}", { n: i + 1 })}
                  aria-label={`${t(p.label)}: ${t("filamento {{n}}", { n: i + 1 })}`}
                  onClick={() => pick(p.key, i)}
                >
                  {i + 1}
                </button>
              ))}
            </span>
          </div>
        );
      })}
    </div>
  );
}
