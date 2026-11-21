import { useTranslation } from "react-i18next";

// Schede di una pagina come riquadri con miniatura (2026-11-21), come la
// ricerca "Cosa vuoi fare?": si capisce a colpo d'occhio cosa c'è in ogni
// scheda. Le miniature sono in public/recipes (make_recipe_thumbs.py).
export interface ToolTabItem<T extends string> {
  id: T;
  label: string;
  // file in /recipes/ (senza estensione) oppure un'emoji
  thumb?: string;
  icon?: string;
  hint?: string;
}

export default function ToolTabs<T extends string>({
  items,
  value,
  onChange,
  label,
}: {
  items: ToolTabItem<T>[];
  value: T;
  onChange: (v: T) => void;
  label: string;
}) {
  const { t } = useTranslation();
  return (
    <div className="tool-tabs" role="tablist" aria-label={label}>
      {items.map((it) => (
        <button
          key={it.id}
          type="button"
          role="tab"
          aria-selected={value === it.id}
          className={value === it.id ? "tool-tab is-active" : "tool-tab"}
          title={it.hint ? t(it.hint) : undefined}
          onClick={() => onChange(it.id)}
        >
          <span className="tool-tab-img" aria-hidden>
            {it.thumb ? <img src={`/recipes/${it.thumb}.webp`} alt="" loading="lazy" /> : it.icon}
          </span>
          {t(it.label)}
        </button>
      ))}
    </div>
  );
}
