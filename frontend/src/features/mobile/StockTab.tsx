import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type FilamentSpool, type InventoryCategory, type InventoryItem } from "../../api/client";
import { errText } from "../queue/overview";
import Sheet from "../queue/Sheet";
import { Progress } from "../queue/QueueBoard";

// Magazzino sul telefono: quanto resta, prima quello che sta finendo.

const LOW_G = 150;
const COLORS = ["#ffffff", "#111111", "#9ca3af", "#ef4444", "#f97316", "#facc15", "#22c55e", "#3b82f6", "#8b5cf6", "#ec4899", "#92400e"];
const spoolName = (s: FilamentSpool) => [s.material, s.name ?? s.vendor].filter(Boolean).join(" · ");
const num = (v: string) => {
  const n = Number(v.replace(",", "."));
  return v.trim() !== "" && Number.isFinite(n) && n >= 0 ? n : null;
};

function SpoolSheet({ spool, onClose, onSaved }: { spool: FilamentSpool | null; onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation();
  const [material, setMaterial] = useState("PLA");
  const [color, setColor] = useState(COLORS[0]);
  const [name, setName] = useState("");
  const [left, setLeft] = useState(spool ? (spool.remaining_g === null ? "" : String(Math.round(spool.remaining_g))) : "1000");
  const [used, setUsed] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function save(f: () => Promise<unknown>) {
    setBusy(true);
    setErr("");
    try {
      await f();
      onSaved();
      onClose();
    } catch (e) {
      setErr(errText(e));
      setBusy(false);
    }
  }
  const leftN = num(left);
  const usedN = num(used);
  return (
    <Sheet title={spool ? spoolName(spool) : t("Nuova bobina")} onClose={onClose}>
      {!spool && (
        <>
          <label className="m-input">
            {t("Materiale")}
            <select value={material} onChange={(e) => setMaterial(e.target.value)}>
              {["PLA", "PETG", "TPU", "ABS", "ASA", "PA", "PC", "PVA"].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          <div className="m-chips">
            {COLORS.map((c) => (
              <button key={c} type="button" className={c === color ? "m-color on" : "m-color"} style={{ background: c }} aria-label={c} aria-pressed={c === color} onClick={() => setColor(c)} />
            ))}
          </div>
          <label className="m-input">
            {t("Nome o marca")}
            <input value={name} onChange={(e) => setName(e.target.value)} />
          </label>
        </>
      )}
      {spool && (
        <div className="m-inline">
          <label className="m-input">
            {t("Grammi usati")}
            <input inputMode="decimal" value={used} onChange={(e) => setUsed(e.target.value)} />
          </label>
          <button type="button" className="btn btn-primary" disabled={busy || !usedN} onClick={() => void save(() => api.spoolUse(spool.id, usedN!))}>
            {t("Scala")}
          </button>
        </div>
      )}
      <div className="m-inline">
        <label className="m-input">
          {t("Grammi rimasti")}
          <input inputMode="decimal" value={left} onChange={(e) => setLeft(e.target.value)} />
        </label>
        <button
          type="button"
          className={spool ? "btn btn-secondary" : "btn btn-primary"}
          disabled={busy || leftN === null}
          onClick={() =>
            void save(() =>
              spool
                ? api.spoolUpdate(spool.id, { remaining_g: leftN })
                : api.spoolAdd({ material, color, name: name.trim() || null, initial_g: Math.max(leftN!, 1), remaining_g: leftN }),
            )
          }
        >
          {spool ? t("Salva") : t("Aggiungi")}
        </button>
      </div>
      {err && <div className="status-err">{err}</div>}
    </Sheet>
  );
}

export default function StockTab() {
  const { t } = useTranslation();
  const [spools, setSpools] = useState<FilamentSpool[] | null>(null);
  const [stock, setStock] = useState<Record<InventoryCategory, InventoryItem[]>>({ materials: [], tools: [] });
  const [edit, setEdit] = useState<FilamentSpool | "new" | null>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const load = useCallback(() => {
    setErr("");
    api
      .spools()
      .then((r) => setSpools(r.spools.filter((s) => !s.archived)))
      .catch((e) => setErr(errText(e)));
    api
      .inventory()
      .then(setStock)
      .catch((e) => setErr(errText(e)));
  }, []);
  useEffect(load, [load]);
  const close = useCallback(() => setEdit(null), []);

  async function step(cat: InventoryCategory, it: InventoryItem, d: number) {
    setBusy(it.id);
    setErr("");
    try {
      const n = await api.updateInventory(cat, it.id, { quantity: Math.max(0, (it.quantity ?? 0) + d) });
      setStock((s) => ({ ...s, [cat]: s[cat].map((x) => (x.id === it.id ? n : x)) }));
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy("");
    }
  }
  const list = [...(spools ?? [])].sort((a, b) => (a.remaining_g ?? 1e9) - (b.remaining_g ?? 1e9));
  return (
    <>
      <div className="q-head">
        <h1>{t("Magazzino")}</h1>
        <button type="button" className="btn btn-secondary" onClick={() => setEdit("new")}>
          + {t("Bobina")}
        </button>
      </div>
      {err && <div className="status-err">{err}</div>}
      <section className="m-section">
        <h2>{t("Bobine")}</h2>
        {!spools && !err && <p className="muted">{t("Carico…")}</p>}
        {spools && !list.length && <p className="muted">{t("Nessuna bobina: aggiungi la prima.")}</p>}
        {list.map((s) => {
          const low = s.remaining_g !== null && s.remaining_g < LOW_G;
          return (
            <button key={s.id} type="button" className="m-spool" onClick={() => setEdit(s)}>
              <i className="m-swatch" style={{ background: s.color ?? "transparent" }} />
              <span className="q-row-main">
                <span className="q-name">{spoolName(s)}</span>
                {s.remaining_g !== null && !!s.initial_g && <Progress value={Math.min(1, s.remaining_g / s.initial_g)} />}
              </span>
              <strong className={low ? "m-low" : ""}>{s.remaining_g === null ? "—" : `${Math.round(s.remaining_g)} g`}</strong>
            </button>
          );
        })}
      </section>
      {(
        [
          ["materials", "Materiali"],
          ["tools", "Utensili"],
        ] as [InventoryCategory, string][]
      ).map(
        ([cat, label]) =>
          stock[cat].length > 0 && (
            <section key={cat} className="m-section">
              <h2>{t(label)}</h2>
              {stock[cat].map((it) => {
                const q = it.quantity ?? 0;
                const low = typeof it.low_at === "number" && q <= it.low_at;
                return (
                  <div key={it.id} className="q-row">
                    <span className="q-name q-row-main">{it.name ?? it.id}</span>
                    <button type="button" className="q-icon" aria-label={t("Togli uno")} disabled={busy === it.id || q <= 0} onClick={() => void step(cat, it, -1)}>
                      −
                    </button>
                    <strong className={low ? "m-qty m-low" : "m-qty"}>{q}</strong>
                    <button type="button" className="q-icon" aria-label={t("Aggiungi uno")} disabled={busy === it.id} onClick={() => void step(cat, it, 1)}>
                      +
                    </button>
                  </div>
                );
              })}
            </section>
          ),
      )}
      <Link to="/magazzino" className="m-link">
        {t("Magazzino completo")} <span aria-hidden="true">›</span>
      </Link>
      {edit && <SpoolSheet spool={edit === "new" ? null : edit} onClose={close} onSaved={load} />}
    </>
  );
}
