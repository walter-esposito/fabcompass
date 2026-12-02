import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type RetroField } from "../../api/client";

// Pupazzetto a kit (2026-12-02, richiesta dell'utente: «come un editor di
// avatar»): ogni parte si sceglie da piccole anteprime, divise in schede.
// Le parti che si leggono dalla foto partono da «Dalla foto»: la miniatura
// più vicina alla foto ha il segno «dalla foto» ed è quella scelta finché
// non se ne tocca un'altra.

type Values = Record<string, string | number>;

export default function FigureGallery({
  fields,
  values,
  set,
  imageKey,
}: {
  fields: RetroField[];
  values: Values;
  set: (key: string, v: string) => void;
  imageKey: string;
}) {
  const { t } = useTranslation();
  const tabs = useMemo(() => {
    const out: string[] = [];
    for (const f of fields) if (f.gallery && !out.includes(f.gallery)) out.push(f.gallery);
    return out;
  }, [fields]);
  const [tab, setTab] = useState(tabs[0] ?? "");
  const [auto, setAuto] = useState<Record<string, string> | null>(null);
  const [autoBusy, setAutoBusy] = useState(false);

  // le scelte «dalla foto»: si chiedono al motore quando cambia la foto
  // (o chi è / gli occhiali scelti al passo della foto)
  const image = String(values[imageKey] ?? "");
  const chi = String(values.chi ?? "auto");
  const occhiali = String(values.occhiali ?? "auto");
  useEffect(() => {
    if (!image) {
      setAuto(null);
      return;
    }
    let alive = true;
    setAutoBusy(true);
    const h = window.setTimeout(() => {
      api
        .figureAuto({ [imageKey]: image, chi, occhiali: occhiali === "auto" ? "auto" : occhiali })
        .then((r) => {
          if (alive) setAuto(r.choices);
        })
        .catch(() => {
          if (alive) setAuto(null);
        })
        .finally(() => {
          if (alive) setAutoBusy(false);
        });
    }, 300);
    return () => {
      alive = false;
      window.clearTimeout(h);
    };
  }, [image, imageKey, chi, occhiali]);

  const cur = tabs.includes(tab) ? tab : tabs[0];
  const shown = fields.filter((f) => f.gallery === cur);

  return (
    <div className="fig-gallery">
      <div className="fig-tabs" role="tablist">
        {tabs.map((tb) => (
          <button
            key={tb}
            type="button"
            role="tab"
            aria-selected={tb === cur}
            className={tb === cur ? "active" : ""}
            onClick={() => setTab(tb)}
          >
            {t(tb)}
          </button>
        ))}
      </div>
      {autoBusy && <div className="muted small">{t("Guardo la foto per scegliere le parti più simili…")}</div>}
      {shown.map((f) => {
        const v = String(values[f.key] ?? f.default);
        const hasAuto = (f.options ?? []).some((o) => o[0] === "auto");
        const fromPhoto = hasAuto ? auto?.[f.key] : undefined;
        const selected = v === "auto" ? fromPhoto : v;
        return (
          <div key={f.key} className="fig-field">
            <div className="fig-field-head">
              <span>{t(f.label)}</span>
              {hasAuto && v !== "auto" && (
                <button type="button" className="btn btn-ghost btn-small" onClick={() => set(f.key, "auto")}>
                  {t("Torna a quella della foto")}
                </button>
              )}
            </div>
            <div className="fig-grid">
              {(f.options ?? [])
                .filter(([val]) => val !== "auto")
                .map(([val, lab]) => (
                  <button
                    key={val}
                    type="button"
                    className={`fig-tile${selected === val ? " active" : ""}`}
                    onClick={() => set(f.key, val)}
                    title={t(lab)}
                  >
                    <img src={`/figure/${f.key}-${val}.webp`} alt="" loading="lazy" />
                    <span>{t(lab)}</span>
                    {fromPhoto === val && <em className="fig-badge">{t("dalla foto")}</em>}
                  </button>
                ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}
