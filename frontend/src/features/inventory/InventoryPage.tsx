import { useCallback, useEffect, useState } from "react";
import { ask } from "../../ask";
import { Link } from "react-router-dom";
import { Trans, useTranslation } from "react-i18next";
import { api, type InventoryCategory, type InventoryItem } from "../../api/client";
import SpoolsSection from "./SpoolsSection";
import { MATERIALS, type Family, type MaterialGuide } from "../materials/materials";
import "./inventory.css";

// Scheda Bobine: non è una categoria del magazzino locale ma le bobine
// gestite da Spoolman (sezione a parte).
type TabKey = InventoryCategory | "spools";

// Magazzino: le TUE scorte (quante lastre, barre, frese, punte hai) con
// avviso quando stanno per finire. Diverso dalla pagina Materiali (guida) e
// dai profili di taglio. Il filamento si gestisce in Bobine (SpoolsSection).

type FieldSpec = {
  key: string;
  label: string;
  type: "text" | "number" | "select";
  options?: { value: string; label: string }[];
  width?: string;
};

const PROCESS_OPTS = [
  { value: "", label: "—" },
  { value: "cnc", label: "CNC" },
  { value: "laser", label: "Laser" },
  { value: "fdm", label: "Stampa 3D" },
];

const MATERIAL_FIELDS: FieldSpec[] = [
  { key: "name", label: "Nome", type: "text" },
  { key: "kind", label: "Tipo", type: "text" },
  { key: "process", label: "Processo", type: "select", options: PROCESS_OPTS },
  { key: "thickness_mm", label: "Spessore (mm)", type: "number" },
  { key: "quantity", label: "Quantità", type: "number" },
  { key: "unit", label: "Unità", type: "text" },
  { key: "low_at", label: "Avvisa sotto", type: "number" },
  { key: "location", label: "Posizione", type: "text" },
];

const TOOL_FIELDS: FieldSpec[] = [
  { key: "name", label: "Nome", type: "text" },
  {
    key: "type",
    label: "Tipo",
    type: "select",
    options: [
      { value: "endmill", label: "Fresa piana" },
      { value: "ballnose", label: "Fresa a sfera" },
      { value: "vbit", label: "Fresa a V" },
      { value: "drill", label: "Punta" },
      { value: "laser", label: "Modulo laser" },
      { value: "other", label: "Altro" },
    ],
  },
  { key: "process", label: "Processo", type: "select", options: PROCESS_OPTS },
  { key: "diameter_mm", label: "Diametro (mm)", type: "number" },
  { key: "quantity", label: "Quantità", type: "number" },
  { key: "low_at", label: "Avvisa sotto", type: "number" },
  { key: "location", label: "Posizione", type: "text" },
];

// Cataloghi guidati: per chi è alle prime armi, scegliere un modello comune
// è più facile che compilare i campi a mano. Il modello precompila i campi,
// poi si regola la quantità. "Personalizzato" lascia tutto vuoto.
type CatalogEntry = { label: string; preset: Record<string, string> };

const TOOL_CATALOG: CatalogEntry[] = [
  { label: 'Fresa piana 3,175 mm (1/8") — uso generale CNC',
    preset: { name: 'Fresa piana 3,175 mm (1/8")', type: "endmill", process: "cnc", diameter_mm: "3.175" } },
  { label: "Fresa piana 6 mm — sgrossatura CNC",
    preset: { name: "Fresa piana 6 mm", type: "endmill", process: "cnc", diameter_mm: "6" } },
  { label: "Fresa piana 1 mm — dettagli fini",
    preset: { name: "Fresa piana 1 mm", type: "endmill", process: "cnc", diameter_mm: "1" } },
  { label: "Fresa a V 60° — incisioni e scritte",
    preset: { name: "Fresa a V 60°", type: "vbit", process: "cnc", diameter_mm: "" } },
  { label: "Fresa a V 90° — incisioni larghe",
    preset: { name: "Fresa a V 90°", type: "vbit", process: "cnc", diameter_mm: "" } },
  { label: "Fresa a sfera 3 mm — rilievi e curve",
    preset: { name: "Fresa a sfera 3 mm", type: "ballnose", process: "cnc", diameter_mm: "3" } },
  { label: "Punta elicoidale 2 mm — fori",
    preset: { name: "Punta elicoidale 2 mm", type: "drill", process: "cnc", diameter_mm: "2" } },
  { label: "Punta elicoidale 3 mm — fori",
    preset: { name: "Punta elicoidale 3 mm", type: "drill", process: "cnc", diameter_mm: "3" } },
  { label: "Modulo laser 5 W",
    preset: { name: "Modulo laser 5 W", type: "laser", process: "laser", diameter_mm: "" } },
  { label: "Modulo laser 10 W",
    preset: { name: "Modulo laser 10 W", type: "laser", process: "laser", diameter_mm: "" } },
];

// Catalogo materiali DERIVATO dalla guida Materiali: gli stessi materiali
// (esclusi i filamenti, che stanno in Bobine), così restano allineati e di
// ognuno la guida spiega come si lavora. Aggiungere un materiale alla guida
// lo rende disponibile anche qui in automatico.
const FAMILY_KIND: Record<Family, string> = {
  Legni: "legno",
  Plastiche: "plastica",
  Metalli: "metallo",
  Elettronica: "elettronica",
  Altri: "altro",
  Filamenti: "filamento",
};
const PROC_LABEL: Record<string, string> = { cnc: "CNC", laser: "Laser", fdm: "Stampa 3D" };

function materialToCatalog(m: MaterialGuide): CatalogEntry {
  // processo consigliato: il primo tra cnc/laser dove è "adatto", poi "con limiti"
  const order: ("cnc" | "laser")[] = ["cnc", "laser"];
  const proc =
    order.find((p) => m.fit[p] === "si") ?? order.find((p) => m.fit[p] === "limitato") ?? "";
  const unit = m.family === "Metalli" ? "barre" : "fogli";
  const procTxt = proc ? ` — ${PROC_LABEL[proc]}` : "";
  return {
    label: `${m.name}${procTxt}`,
    preset: { name: m.name, kind: FAMILY_KIND[m.family], process: proc, unit },
  };
}

const MATERIAL_CATALOG: CatalogEntry[] = MATERIALS.filter(
  (m) => m.family !== "Filamenti",
).map(materialToCatalog);

const TABS: {
  category: InventoryCategory;
  label: string;
  fields: FieldSpec[];
  help: string;
  catalog: CatalogEntry[];
}[] = [
  {
    category: "materials",
    label: "Materiali",
    fields: MATERIAL_FIELDS,
    catalog: MATERIAL_CATALOG,
    help: "Lastre, barre, blocchi per CNC e laser (compensato, MDF, plexiglass, alluminio…). Il filamento si gestisce nella scheda Bobine.",
  },
  {
    category: "tools",
    label: "Utensili",
    fields: TOOL_FIELDS,
    catalog: TOOL_CATALOG,
    help: "Frese, punte, moduli laser: quanti ne hai e quando si consumano. Parti da un modello comune, è più facile.",
  },
];

export default function InventoryPage() {
  const { t } = useTranslation();
  const [tab, setTab] = useState<TabKey>("materials");
  const [items, setItems] = useState<Record<InventoryCategory, InventoryItem[]>>({
    materials: [],
    tools: [],
  });
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setItems(await api.inventory());
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const spec = TABS.find((tb) => tb.category === tab);

  return (
    <section className="page">
      <header className="page-head">
        <div>
          <div className="overline">{t("Risorse")}</div>
          <h1>{t("Magazzino")}</h1>
          <p className="sub">
            <Trans
              i18nKey="inv.intro2"
              defaults="Tieni il conto delle tue scorte e ricevi un avviso quando qualcosa sta per finire: materiali per CNC e laser, utensili e <b>bobine di filamento</b>. Per sapere come si lavora un materiale, la <mat>guida Materiali</mat>."
              components={{ b: <strong />, mat: <Link to="/materiali" /> }}
            />
          </p>
        </div>
      </header>

      <div className="tabs">
        {TABS.map((tb) => (
          <button
            key={tb.category}
            className={tb.category === tab ? "tab tab-active" : "tab"}
            onClick={() => setTab(tb.category)}
          >
            {t(tb.label)} ({items[tb.category].length})
          </button>
        ))}
        <button
          className={tab === "spools" ? "tab tab-active" : "tab"}
          onClick={() => setTab("spools")}
        >
          {t("Bobine di filamento")}
        </button>
      </div>

      {error && (
        <div className="inv-err">
          <div className="status-err">{error}</div>
          <div className="inv-hint">{t("Riavvia FabCompass e riprova.")}</div>
        </div>
      )}

      {tab === "spools" ? (
        <SpoolsSection />
      ) : (
        spec && (
          <div className="panel">
            <p className="muted">{t(spec.help)}</p>
            <InventoryTable
              category={spec.category}
              fields={spec.fields}
              catalog={spec.catalog}
              items={items[spec.category]}
              onChange={load}
            />
          </div>
        )
      )}
    </section>
  );
}

function InventoryTable({
  category,
  fields,
  catalog,
  items,
  onChange,
}: {
  category: InventoryCategory;
  fields: FieldSpec[];
  catalog?: CatalogEntry[];
  items: InventoryItem[];
  onChange: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [adding, setAdding] = useState(false);

  return (
    <>
      <table className="compat-table inv-table">
        <thead>
          <tr>
            {fields.map((f) => (
              <th key={f.key}>{t(f.label)}</th>
            ))}
            <th></th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => (
            <InventoryRow
              key={it.id}
              category={category}
              fields={fields}
              item={it}
              onChange={onChange}
            />
          ))}
          {items.length === 0 && !adding && (
            <tr>
              <td colSpan={fields.length + 1}>
                <div className="empty">
                  <div className="empty-title">{t("Nessun elemento.")}</div>
                  <div className="empty-sub">{t("Aggiungine uno qui sotto.")}</div>
                  <button className="btn btn-primary" onClick={() => setAdding(true)}>
                    {t("+ Aggiungi")}
                  </button>
                </div>
              </td>
            </tr>
          )}
          {adding && (
            <InventoryEditRow
              category={category}
              fields={fields}
              catalog={catalog}
              item={null}
              onDone={async () => {
                setAdding(false);
                await onChange();
              }}
              onCancel={() => setAdding(false)}
            />
          )}
        </tbody>
      </table>
      {!adding && items.length > 0 && (
        <div className="conn-actions">
          <button className="btn btn-primary" onClick={() => setAdding(true)}>
            {t("+ Aggiungi")}
          </button>
        </div>
      )}
    </>
  );
}

function isLow(item: InventoryItem): boolean {
  return (
    typeof item.quantity === "number" &&
    typeof item.low_at === "number" &&
    item.quantity <= item.low_at
  );
}

function InventoryRow({
  category,
  fields,
  item,
  onChange,
}: {
  category: InventoryCategory;
  fields: FieldSpec[];
  item: InventoryItem;
  onChange: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);

  if (editing) {
    return (
      <InventoryEditRow
        category={category}
        fields={fields}
        item={item}
        onDone={async () => {
          setEditing(false);
          await onChange();
        }}
        onCancel={() => setEditing(false)}
      />
    );
  }

  const label = (f: FieldSpec, v: unknown) => {
    if (f.type === "select") {
      const found = f.options?.find((o) => o.value === v)?.label;
      return found ? t(found) : "—";
    }
    return v === undefined || v === null || v === "" ? "—" : String(v);
  };

  async function del() {
    if (!(await ask(t('Eliminare "{{name}}"?', { name: item.name })))) return;
    setBusy(true);
    try {
      await api.deleteInventory(category, item.id);
      await onChange();
    } finally {
      setBusy(false);
    }
  }

  return (
    <tr className={isLow(item) ? "inv-low" : ""}>
      {fields.map((f) => (
        <td key={f.key}>
          {f.key === "quantity" && isLow(item) ? (
            <>
              <strong>{label(f, item[f.key])}</strong>
              <div className="inv-low-note">{t("scorta bassa")}</div>
            </>
          ) : (
            label(f, item[f.key])
          )}
        </td>
      ))}
      <td>
        <div className="conn-actions inv-actions">
          <button className="btn btn-ghost" onClick={() => setEditing(true)} disabled={busy}>
            {t("Modifica")}
          </button>
          <button className="btn btn-danger" onClick={() => void del()} disabled={busy}>
            {t("Elimina")}
          </button>
        </div>
      </td>
    </tr>
  );
}

function InventoryEditRow({
  category,
  fields,
  catalog,
  item,
  onDone,
  onCancel,
}: {
  category: InventoryCategory;
  fields: FieldSpec[];
  catalog?: CatalogEntry[];
  item: InventoryItem | null;
  onDone: () => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      fields.map((f) => [f.key, item && item[f.key] != null ? String(item[f.key]) : ""]),
    ),
  );
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  // Scelta di un modello comune (solo in inserimento): precompila i campi.
  function pickModel(label: string) {
    setModel(label);
    const entry = catalog?.find((c) => c.label === label);
    if (!entry) return;
    setValues((v) => {
      const next = { ...v };
      for (const f of fields) next[f.key] = entry.preset[f.key] ?? "";
      return next;
    });
  }

  async function save() {
    setBusy(true);
    setErr("");
    const payload: Record<string, unknown> = {};
    for (const f of fields) {
      const raw = values[f.key]?.trim() ?? "";
      if (f.type === "number") payload[f.key] = raw === "" ? null : Number(raw);
      else payload[f.key] = raw;
    }
    try {
      if (item) await api.updateInventory(category, item.id, payload);
      else await api.addInventory(category, payload);
      await onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <>
      {!item && catalog && catalog.length > 0 && (
        <tr className="inv-catalog">
          <td colSpan={fields.length + 1}>
            <label className="inv-catalog-label">
              {t("Parti da un modello comune (più facile):")}{" "}
              <select value={model} onChange={(e) => pickModel(e.target.value)}>
                <option value="">{t("— scegli —")}</option>
                {catalog.map((c) => (
                  <option key={c.label} value={c.label}>
                    {t(c.label)}
                  </option>
                ))}
                <option value="__custom">{t("Personalizzato (compilo io)")}</option>
              </select>
            </label>
          </td>
        </tr>
      )}
      <tr className="inv-edit">
        {fields.map((f) => (
          <td key={f.key}>
            {f.type === "select" ? (
              <select
                value={values[f.key]}
                onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
              >
                {f.options?.map((o) => (
                  <option key={o.value} value={o.value}>
                    {t(o.label)}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type={f.type === "number" ? "number" : "text"}
                value={values[f.key]}
                placeholder={t(f.label)}
                onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
              />
            )}
          </td>
        ))}
        <td>
          <div className="conn-actions inv-actions">
            <button className="btn btn-secondary" onClick={() => void save()} disabled={busy}>
              {busy ? "…" : t("Salva")}
            </button>
            <button className="btn btn-ghost" onClick={onCancel} disabled={busy}>
              {t("Annulla")}
            </button>
          </div>
          {err && <div className="status-err">{err}</div>}
        </td>
      </tr>
    </>
  );
}