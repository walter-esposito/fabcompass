import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type VinishCategory } from "../../api/client";
import type { SiteResult } from "../../types";

// Libreria vinish.dev (2026-12-02, richiesta dell'utente): ~7.800 modelli
// 3D gratuiti in 650 categorie, licenza CC BY 4.0 (basta il credito, che
// FabCompass mette da solo nel lavoro). Si sfoglia per categoria o si filtra
// per nome; un modello si apre nel pannello a destra come gli altri
// risultati: «Scarica e carica» lo converte in un 3MF a colori (4 filamenti).

export default function VinishLibrary({
  onPick,
  selectedId,
}: {
  onPick: (r: SiteResult) => void;
  selectedId: string | null;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [cats, setCats] = useState<VinishCategory[] | null>(null);
  const [err, setErr] = useState("");
  const [filter, setFilter] = useState("");
  const [cat, setCat] = useState<VinishCategory | null>(null);
  const [items, setItems] = useState<SiteResult[] | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open || cats) return;
    setBusy(true);
    api
      .vinishCategories()
      .then((r) => setCats(r.categories))
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => setBusy(false));
  }, [open, cats]);

  useEffect(() => {
    if (!cat) return;
    setItems(null);
    setBusy(true);
    api
      .vinishCategory(cat.folder)
      .then((r) => setItems(r.results))
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => setBusy(false));
  }, [cat]);

  const shown = useMemo(() => {
    const f = filter.trim().toLowerCase();
    return (cats ?? []).filter((c) => !f || c.title.toLowerCase().includes(f));
  }, [cats, filter]);
  const total = (cats ?? []).reduce((n, c) => n + c.count, 0);

  return (
    <div className="panel vinish-lib">
      <div className="vinish-head">
        <div>
          <h3>{t("Libreria vinish.dev")}</h3>
          <div className="muted small">
            {t("Migliaia di modelli 3D gratuiti, divisi in categorie. Licenza CC BY 4.0: il credito all'autore lo aggiunge FabCompass al lavoro. Si scaricano già divisi in 4 colori.")}{" "}
            <a href="https://vinish.dev/free-3d-models/categories" target="_blank" rel="noopener noreferrer">
              vinish.dev
            </a>
          </div>
        </div>
        <button type="button" className="btn btn-secondary" onClick={() => setOpen((v) => !v)}>
          {open ? t("Chiudi la libreria") : t("Sfoglia la libreria")}
        </button>
      </div>
      {open && (
        <>
          {err && <div className="status-err">{err}</div>}
          {busy && <div className="muted small">{t("Carico…")}</div>}
          {!cat && cats && (
            <>
              <div className="vinish-tools">
                <input
                  type="search"
                  placeholder={t("Filtra le categorie (in inglese: hats, animals, cars…)")}
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                />
                <span className="muted small">
                  {t("{{c}} categorie, {{n}} modelli", { c: cats.length, n: total })}
                </span>
              </div>
              <div className="vinish-grid">
                {shown.map((c) => (
                  <button key={c.folder} type="button" className="vinish-tile" onClick={() => setCat(c)} title={c.title}>
                    <img src={c.thumb} alt="" loading="lazy" />
                    <span>{c.title}</span>
                    <em>{c.count}</em>
                  </button>
                ))}
              </div>
            </>
          )}
          {cat && (
            <>
              <div className="vinish-tools">
                <button type="button" className="btn btn-ghost" onClick={() => setCat(null)}>
                  {t("← Tutte le categorie")}
                </button>
                <strong>{cat.title}</strong>
                <a href={cat.page} target="_blank" rel="noopener noreferrer" className="small">
                  {t("Apri la categoria sul sito")}
                </a>
              </div>
              <div className="vinish-grid">
                {(items ?? []).map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    className={`vinish-tile${selectedId === r.id ? " active" : ""}`}
                    onClick={() => onPick(r)}
                    title={r.title}
                  >
                    {r.thumbnail && <img src={r.thumbnail} alt="" loading="lazy" />}
                    <span>{r.title}</span>
                  </button>
                ))}
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
