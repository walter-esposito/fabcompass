import { useCallback, useEffect, useState } from "react";
import { ask } from "../../ask";
import { Trans, useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type FilamentSpool, type PrinterSlot, type SpoolCalibRow, type SpoolmanSync } from "../../api/client";
import type { ConnectionInfo } from "../../types";
import "./inventory.css";

// Bobine di filamento (2026-11-22): gestite da FabCompass, sul PC, senza
// server da installare. Spoolman è facoltativo: se collegato, le bobine si
// sincronizzano (l'engine fa tutto: services/spools.py). Qui: elenco
// raggruppato, aggiungi/modifica/pesa/scala, cosa c'è nelle stampanti.

const LOW_G = 150; // sotto questa soglia: "quasi finita"
const MATERIAL_OPTIONS = ["PLA", "PLA Silk", "PLA Matte", "PETG", "ABS", "ASA", "TPU", "Nylon", "PC", "Altro…"];

type Prefill = { material?: string; color?: string };

function fmtG(g: number | null | undefined): string {
  return g == null ? "—" : `${Math.round(g)} g`;
}

export default function SpoolsSection() {
  const { t } = useTranslation();
  const [spools, setSpools] = useState<FilamentSpool[] | null>(null);
  const [sm, setSm] = useState<SpoolmanSync>({ configured: false });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState<Prefill | null>(null);
  const [calib, setCalib] = useState<Record<string, SpoolCalibRow[]>>({});

  const load = useCallback(async (sync = true) => {
    setLoading(true);
    setError("");
    try {
      const r = await api.spools(sync);
      setSpools(r.spools);
      setSm(r.spoolman);
      api
        .spoolsCalibration()
        .then((c) => setCalib(c.spools))
        .catch(() => setCalib({}));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const total = (spools ?? []).reduce((a, s) => a + (s.remaining_g ?? 0), 0);
  const low = (spools ?? []).filter((s) => s.remaining_g != null && s.remaining_g <= LOW_G).length;

  return (
    <>
      <p className="muted">
        {t("Le tue bobine di filamento: quanto ne resta, quanto costano, dove sono. A fine stampa FabCompass scala i grammi usati; il costo di ogni stampa usa il prezzo vero della bobina.")}
      </p>

      <div className="panel">
        <div className="spools-head">
          <div className="spools-stats">
            <strong>{t("{{n}} bobine", { n: spools?.length ?? 0 })}</strong>
            {spools && spools.length > 0 && <span className="muted"> · {t("{{g}} kg in tutto", { g: (total / 1000).toFixed(1) })}</span>}
            {low > 0 && <span className="badge badge-warn">{t("{{n}} quasi finite", { n: low })}</span>}
          </div>
          <div className="conn-actions sp-actions">
            <button className="btn btn-primary" onClick={() => setAdding({})}>
              {t("+ Aggiungi bobina")}
            </button>
            <button className="btn btn-ghost" onClick={() => void load()} disabled={loading}>
              {loading ? t("Aggiorno…") : t("Aggiorna")}
            </button>
          </div>
        </div>

        {sm.configured && sm.ok && <div className="muted small">✓ {t("Sincronizzate con Spoolman.")}</div>}
        {sm.configured && sm.ok === false && (
          <div className="status-warn small">
            {t("Spoolman non risponde: le bobine collegate mostrano gli ultimi valori e per ora non si possono scalare.")} {sm.error}
          </div>
        )}
        {error && <div className="status-err">{error}</div>}

        {adding && (
          <AddSpool
            prefill={adding}
            spoolman={sm.configured && sm.ok !== false}
            onClose={() => setAdding(null)}
            onAdded={() => load(false)}
          />
        )}

        {spools && <SpoolTable spools={spools} calib={calib} onChange={() => load(false)} onAdd={() => setAdding({})} />}
      </div>

      <LoadedSlots onAdd={(p) => setAdding(p)} />

      <details className="panel spoolman-box" open={sm.configured && sm.ok === false}>
        <summary>
          <strong>{t("Spoolman")}</strong>{" "}
          <span className="muted small">
            {sm.configured ? t("collegato") : t("facoltativo: solo se lo usi già (per esempio con Klipper)")}
          </span>
        </summary>
        <SpoolmanConfig offline={sm.configured && sm.ok === false} onChanged={() => load()} />
      </details>
    </>
  );
}

// --------------------------------------------------------------- tabella

type Group = { key: string; color: string | null; material: string; spools: FilamentSpool[]; remaining: number };

function groupSpools(spools: FilamentSpool[]): Group[] {
  const map = new Map<string, Group>();
  for (const s of spools) {
    const key = `${s.material}|${(s.color ?? "").toLowerCase()}`;
    let g = map.get(key);
    if (!g) {
      g = { key, color: s.color, material: s.material, spools: [], remaining: 0 };
      map.set(key, g);
    }
    g.spools.push(s);
    g.remaining += s.remaining_g ?? 0;
  }
  return [...map.values()];
}

function SpoolTable({ spools, calib, onChange, onAdd }: { spools: FilamentSpool[]; calib: Record<string, SpoolCalibRow[]>; onChange: () => Promise<void>; onAdd: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState<Set<string>>(new Set());
  if (spools.length === 0) {
    return (
      <div className="empty">
        <div className="empty-title">{t("Nessuna bobina ancora.")}</div>
        <div className="empty-sub">{t("Aggiungi le bobine che hai in casa: bastano materiale, colore e peso.")}</div>
        <button className="btn btn-primary" onClick={onAdd}>
          {t("+ Aggiungi la prima bobina")}
        </button>
      </div>
    );
  }
  const toggle = (k: string) =>
    setOpen((p) => {
      const n = new Set(p);
      if (n.has(k)) n.delete(k);
      else n.add(k);
      return n;
    });
  return (
    <table className="compat-table spool-table">
      <thead>
        <tr>
          <th>{t("Bobina")}</th>
          <th>{t("Rimasto")}</th>
          <th>{t("Prezzo")}</th>
          <th>{t("Posizione")}</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        {groupSpools(spools).map((g) =>
          g.spools.length === 1 ? (
            <SpoolRow key={g.spools[0].id} spool={g.spools[0]} calib={calib[g.spools[0].id]} onChange={onChange} />
          ) : (
            <GroupRows key={g.key} group={g} calib={calib} open={open.has(g.key)} onToggle={() => toggle(g.key)} onChange={onChange} />
          ),
        )}
      </tbody>
    </table>
  );
}

function GroupRows({ group, calib, open, onToggle, onChange }: { group: Group; calib: Record<string, SpoolCalibRow[]>; open: boolean; onToggle: () => void; onChange: () => Promise<void> }) {
  const { t } = useTranslation();
  return (
    <>
      <tr className="spool-group" onClick={onToggle}>
        <td>
          <span className="spool-group-toggle">{open ? "▾" : "▸"}</span>
          <span className="spool-dot" style={{ background: group.color ?? "var(--faint)" }} />
          <strong>{group.material}</strong>
          <span className="spool-count">{t("{{n}} bobine", { n: group.spools.length })}</span>
        </td>
        <td>
          {fmtG(group.remaining)}
          <div className="muted small">{t("totale")}</div>
        </td>
        <td>—</td>
        <td>—</td>
        <td>
          <button className="btn btn-ghost" onClick={(e) => { e.stopPropagation(); onToggle(); }}>
            {open ? t("Nascondi") : t("Mostra")}
          </button>
        </td>
      </tr>
      {open && group.spools.map((s) => <SpoolRow key={s.id} spool={s} calib={calib[s.id]} onChange={onChange} child />)}
    </>
  );
}

function SpoolRow({ spool, calib, onChange, child = false }: { spool: FilamentSpool; calib?: SpoolCalibRow[]; onChange: () => Promise<void>; child?: boolean }) {
  const { t } = useTranslation();
  const [grams, setGrams] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [editing, setEditing] = useState(false);
  const low = spool.remaining_g != null && spool.remaining_g <= LOW_G;
  const pct = spool.initial_g && spool.remaining_g != null ? Math.max(0, Math.min(1, spool.remaining_g / spool.initial_g)) : null;

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    setErr("");
    try {
      await fn();
      await onChange();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <tr className={[child ? "spool-child" : "", low ? "spool-low" : ""].filter(Boolean).join(" ")}>
        <td>
          <span className="spool-dot" style={{ background: spool.color ?? "var(--faint)" }} />
          <strong>{spool.name ?? spool.material}</strong>
          <div className="muted small">
            {[spool.vendor, spool.name ? spool.material : null].filter(Boolean).join(" · ")}
            {spool.td != null && ` · TD ${spool.td} mm`}
            {spool.spoolman_id != null && <span className="badge badge-muted spool-sm">Spoolman</span>}
          </div>
          {calib && calib.length > 0 && <SpoolCalib spool={spool} rows={calib} onChange={onChange} />}
        </td>
        <td className={low ? "spool-low-g" : ""}>
          {fmtG(spool.remaining_g)}
          {pct != null && (
            <div className="spool-bar">
              <span style={{ width: `${pct * 100}%` }} />
            </div>
          )}
          {low && <div className="spool-low-note">{t("quasi finita")}</div>}
        </td>
        <td>{spool.price_per_kg ? `${spool.price_per_kg.toFixed(2)} €/kg` : "—"}</td>
        <td>{spool.location ?? "—"}</td>
        <td>
          <div className="spool-use sp-actions">
            <input type="number" min="0" value={grams} onChange={(e) => setGrams(e.target.value)} placeholder={t("g usati")} />
            <button
              className="btn btn-ghost"
              disabled={busy || !(Number(grams) > 0)}
              onClick={() => void act(async () => { await api.spoolUse(spool.id, Number(grams)); setGrams(""); })}
            >
              {t("Scala")}
            </button>
            <button className="btn btn-ghost" onClick={() => setEditing((v) => !v)} title={t("Modifica")}>
              ✎
            </button>
          </div>
          {err && <div className="status-err small">{err}</div>}
        </td>
      </tr>
      {editing && (
        <tr className="spool-edit-row">
          <td colSpan={5}>
            <EditSpool spool={spool} onDone={async () => { setEditing(false); await onChange(); }} />
          </td>
        </tr>
      )}
    </>
  );
}

function EditSpool({ spool, onDone }: { spool: FilamentSpool; onDone: () => Promise<void> }) {
  const { t } = useTranslation();
  const linked = spool.spoolman_id != null;
  const [remaining, setRemaining] = useState(String(Math.round(spool.remaining_g ?? 0)));
  const [scale, setScale] = useState("");
  const [tare, setTare] = useState("200");
  const [price, setPrice] = useState(spool.price_eur != null ? String(spool.price_eur) : "");
  const [location, setLocation] = useState(spool.location ?? "");
  const [name, setName] = useState(spool.name ?? "");
  const [vendor, setVendor] = useState(spool.vendor ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  function weigh(v: string, tv: string) {
    const g = Number(v) - Number(tv);
    if (Number(v) > 0 && Number.isFinite(g)) setRemaining(String(Math.max(0, Math.round(g))));
  }

  async function save() {
    setBusy(true);
    setErr("");
    try {
      const body: Partial<FilamentSpool> = {
        remaining_g: Number(remaining),
        price_eur: price === "" ? null : Number(price),
        location: location.trim() || null,
      };
      if (!linked) {
        body.name = name.trim() || null;
        body.vendor = vendor.trim() || null;
      }
      await api.spoolUpdate(spool.id, body);
      await onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!(await ask(t("Eliminare questa bobina?")))) return;
    setBusy(true);
    try {
      await api.spoolDelete(spool.id);
      await onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <div className="spool-edit">
      <div className="add-spool-grid">
        <label>
          {t("Rimasti (g)")}
          <input type="number" min="0" value={remaining} onChange={(e) => setRemaining(e.target.value)} />
        </label>
        <label>
          {t("Oppure pesala: bilancia (g)")}
          <input type="number" min="0" value={scale} onChange={(e) => { setScale(e.target.value); weigh(e.target.value, tare); }} />
        </label>
        <label>
          {t("Bobina vuota (g)")}
          <input type="number" min="0" value={tare} onChange={(e) => { setTare(e.target.value); weigh(scale, e.target.value); }} />
        </label>
        <label>
          {t("Prezzo della bobina (€)")}
          <input type="number" min="0" step="0.01" value={price} onChange={(e) => setPrice(e.target.value)} />
        </label>
        <label>
          {t("Posizione")}
          <input value={location} onChange={(e) => setLocation(e.target.value)} placeholder={t("es. Scaffale A")} />
        </label>
        {!linked && (
          <label>
            {t("Nome")}
            <input value={name} onChange={(e) => setName(e.target.value)} />
          </label>
        )}
        {!linked && (
          <label>
            {t("Marca")}
            <input value={vendor} onChange={(e) => setVendor(e.target.value)} placeholder={t("es. Prusament")} />
          </label>
        )}
      </div>
      <div className="muted small">
        {t("La bobina vuota pesa di solito 150-250 g (cartone o plastica): pesane una finita per saperlo con precisione.")}
        {linked && ` ${t("Materiale, colore e marca si cambiano in Spoolman.")}`}
      </div>
      <div className="conn-actions">
        <button className="btn btn-primary" onClick={() => void save()} disabled={busy}>
          {t("Salva")}
        </button>
        <button className="btn btn-ghost" onClick={() => void onDone()} disabled={busy}>
          {t("Annulla")}
        </button>
        <button className="btn btn-danger" onClick={() => void remove()} disabled={busy}>
          {t("Elimina")}
        </button>
      </div>
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}

// ----------------------------------------------------------- aggiungi

function AddSpool({ prefill, spoolman, onClose, onAdded }: { prefill: Prefill; spoolman: boolean; onClose: () => void; onAdded: () => Promise<void> }) {
  const { t } = useTranslation();
  const known = prefill.material && MATERIAL_OPTIONS.includes(prefill.material);
  const [material, setMaterial] = useState(prefill.material ? (known ? prefill.material : "Altro…") : "PLA");
  const [custom, setCustom] = useState(prefill.material && !known ? prefill.material : "");
  const [color, setColor] = useState(prefill.color ?? "#1a9e59");
  const [weight, setWeight] = useState("1000");
  const [price, setPrice] = useState("");
  const [vendor, setVendor] = useState("");
  const [name, setName] = useState("");
  const [location, setLocation] = useState("");
  const [toSm, setToSm] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function save() {
    const mat = (material === "Altro…" ? custom : material).trim();
    if (!mat) return setMsg({ ok: false, text: t("Scegli o scrivi il materiale.") });
    if (!(Number(weight) > 0)) return setMsg({ ok: false, text: t("Scrivi il peso della bobina in grammi (es. 1000).") });
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.spoolAdd({
        material: mat,
        initial_g: Number(weight),
        color,
        price_eur: price === "" ? null : Number(price),
        vendor: vendor.trim() || null,
        name: name.trim() || null,
        location: location.trim() || null,
        to_spoolman: spoolman && toSm,
      });
      setMsg(r.warning ? { ok: false, text: r.warning } : { ok: true, text: t("Bobina aggiunta: {{name}}.", { name: r.spool.name ?? r.spool.material }) });
      setName("");
      await onAdded();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="add-spool">
      <h4>{t("Aggiungi una bobina")}</h4>
      <p className="muted small">{t("Bastano materiale, colore e peso; il prezzo serve per il costo delle stampe.")}</p>
      <div className="add-spool-grid">
        <label>
          {t("Materiale")}
          <select value={material} onChange={(e) => setMaterial(e.target.value)}>
            {MATERIAL_OPTIONS.map((m) => (
              <option key={m} value={m}>
                {m === "Altro…" ? t("Altro…") : m}
              </option>
            ))}
          </select>
        </label>
        {material === "Altro…" && (
          <label>
            {t("Quale?")}
            <input value={custom} onChange={(e) => setCustom(e.target.value)} placeholder={t("es. PLA-CF")} />
          </label>
        )}
        <label>
          {t("Colore")}
          <input type="color" value={color} onChange={(e) => setColor(e.target.value)} />
        </label>
        <label>
          {t("Peso del filamento (g)")}
          <select value={["1000", "750", "500", "250", "2000"].includes(weight) ? weight : "altro"} onChange={(e) => setWeight(e.target.value === "altro" ? "" : e.target.value)}>
            <option value="1000">1 kg</option>
            <option value="750">750 g</option>
            <option value="500">500 g</option>
            <option value="250">250 g</option>
            <option value="2000">2 kg</option>
            <option value="altro">{t("Altro…")}</option>
          </select>
        </label>
        {!["1000", "750", "500", "250", "2000"].includes(weight) && (
          <label>
            {t("Grammi")}
            <input type="number" min="0" value={weight} onChange={(e) => setWeight(e.target.value)} />
          </label>
        )}
        <label>
          {t("Prezzo pagato (€, facoltativo)")}
          <input type="number" min="0" step="0.01" value={price} onChange={(e) => setPrice(e.target.value)} placeholder="20" />
        </label>
        <label>
          {t("Marca (facoltativo)")}
          <input value={vendor} onChange={(e) => setVendor(e.target.value)} placeholder={t("es. Prusament")} />
        </label>
        <label>
          {t("Nome (facoltativo)")}
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder={t("es. PLA verde brillante")} />
        </label>
        <label>
          {t("Posizione (facoltativo)")}
          <input value={location} onChange={(e) => setLocation(e.target.value)} placeholder={t("es. Scaffale A")} />
        </label>
      </div>
      {spoolman && (
        <label className="small">
          <input type="checkbox" checked={toSm} onChange={(e) => setToSm(e.target.checked)} /> {t("Crea anche su Spoolman")}
        </label>
      )}
      <div className="conn-actions">
        <button className="btn btn-primary" onClick={() => void save()} disabled={busy}>
          {busy ? t("Aggiungo…") : t("Aggiungi bobina")}
        </button>
        <button className="btn btn-ghost" onClick={onClose} disabled={busy}>
          {t("Chiudi")}
        </button>
      </div>
      {msg && <div className={msg.ok ? "status-ok" : "status-warn"}>{msg.text}</div>}
    </div>
  );
}

// --------------------------------------------- cosa c'è nelle stampanti

const SLOT_TYPES = new Set(["moonraker", "bambu_lan", "anycubic_lan"]);

function LoadedSlots({ onAdd }: { onAdd: (p: Prefill) => void }) {
  const { t } = useTranslation();
  const [printers, setPrinters] = useState<ConnectionInfo[]>([]);
  const [slots, setSlots] = useState<Record<string, PrinterSlot[]>>({});
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    api
      .listConnections()
      .then((r) => setPrinters(r.connections.filter((c) => c.configured && SLOT_TYPES.has(c.type))))
      .catch(() => undefined);
  }, []);

  if (printers.length === 0) return null;

  async function read(id: string) {
    setBusy(id);
    setErr("");
    try {
      const r = await api.spoolSlots(id);
      setSlots((s) => ({ ...s, [id]: r.slots }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="panel">
      <h4 className="spools-title">{t("Cosa c'è nelle stampanti")}</h4>
      <p className="muted small">{t("FabCompass legge le bobine caricate (AMS, testine) e le riconosce fra le tue: così sa da quale scalare i grammi.")}</p>
      {printers.map((p) => (
        <div key={p.machine_id} className="slot-printer">
          <div className="conn-actions">
            <strong>{p.name}</strong>
            <button className="btn btn-ghost" onClick={() => void read(p.machine_id)} disabled={busy !== ""}>
              {busy === p.machine_id ? t("Leggo…") : slots[p.machine_id] ? t("Rileggi") : t("Leggi le bobine caricate")}
            </button>
          </div>
          {slots[p.machine_id]?.length === 0 && <div className="muted small">{t("La stampante non riporta bobine caricate.")}</div>}
          {slots[p.machine_id]?.map((s) => (
            <div key={`${s.label}`} className="spool-row">
              <span className="spool-dot" style={{ background: s.color ?? "var(--faint)" }} />
              <span>
                {s.label} · {s.type ?? "?"}
                {s.remain_pct != null && <span className="muted"> · {t("{{p}}% rimasto", { p: s.remain_pct })}</span>}
              </span>
              {s.spool_id ? (
                <span className={s.match === "sicura" ? "badge badge-ok" : "badge badge-warn"}>
                  → {s.spool_name} {s.match === "probabile" ? t("(probabile)") : ""}
                </span>
              ) : (
                <button className="btn btn-ghost" onClick={() => onAdd({ material: s.type ?? undefined, color: s.color ?? undefined })}>
                  {t("Non è fra le tue bobine: aggiungila")}
                </button>
              )}
            </div>
          ))}
        </div>
      ))}
      {err && <div className="status-err small">{err}</div>}
    </div>
  );
}

// ------------------------------------------------------ Spoolman

function SpoolmanConfig({ offline, onChanged }: { offline: boolean; onChanged: () => void }) {
  const { t } = useTranslation();
  const [url, setUrl] = useState("");
  const [configured, setConfigured] = useState(false);
  const [value, setValue] = useState("");
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    api
      .spoolmanConfig()
      .then((c) => {
        setUrl(c.url);
        setValue(c.url);
        setConfigured(c.configured);
      })
      .catch(() => undefined);
  }, []);

  async function save(remove = false) {
    setBusy(true);
    setResult(null);
    try {
      const r = await api.saveSpoolmanConfig(remove ? "" : value.trim());
      setUrl(r.url);
      setConfigured(Boolean(r.url));
      if (remove) {
        setResult({ ok: true, text: t("Spoolman scollegato: le bobine restano in FabCompass.") });
      } else if (r.ok) {
        setEditing(false);
        setResult({ ok: true, text: t("Collegato a Spoolman {{version}}: importo le sue bobine.", { version: r.version ?? "" }) });
      } else {
        setResult({ ok: false, text: r.detail ?? t("Non raggiungibile.") });
      }
      onChanged();
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="spoolman-config">
      <p className="muted small">
        <Trans
          i18nKey="spools.smIntro"
          defaults="Non serve per usare le bobine. Se usi già <b>Spoolman</b> (un programma open-source separato, spesso con Klipper), collegalo: FabCompass importa le sue bobine e scala i grammi anche lì. Si installa con Docker: <c>github.com/Donkie/Spoolman</c>."
          components={{ b: <strong />, c: <code /> }}
        />
      </p>
      {configured && !editing ? (
        <div className="conn-actions">
          <span className={offline ? "badge badge-warn" : "badge badge-ok"}>{offline ? t("Spento") : t("Collegato")}</span>
          <code>{url}</code>
          <button className="btn btn-ghost" onClick={() => setEditing(true)}>
            {t("Cambia indirizzo")}
          </button>
          <button className="btn btn-ghost" onClick={() => void save(true)} disabled={busy}>
            {t("Scollega")}
          </button>
        </div>
      ) : (
        <div className="acct-input">
          <input type="text" value={value} onChange={(e) => setValue(e.target.value)} placeholder="http://192.168.1.50:7912" />
          <button className="btn btn-primary" onClick={() => void save(false)} disabled={busy || value.trim() === ""}>
            {busy ? t("Verifica…") : t("Verifica e salva")}
          </button>
          {configured && (
            <button className="btn btn-ghost" onClick={() => setEditing(false)}>
              {t("Annulla")}
            </button>
          )}
        </div>
      )}
      {result && <div className={result.ok ? "status-ok" : "status-err"}>{result.text}</div>}
      {offline && <div className="muted small">{t("Spoolman in Docker su questo PC? Apri Docker Desktop e avvia il container, poi premi «Aggiorna».")}</div>}
    </div>
  );
}

// ------------------------------------------------- calibrazioni (2026-12-13)
// Per ogni stampante 3D: la marca e il tipo di questa bobina sono calibrati?
// ✓ fatto (anche su un altro colore della stessa marca e tipo), ! da fare.

function SpoolCalib({ spool, rows, onChange }: { spool: FilamentSpool; rows: SpoolCalibRow[]; onChange: () => Promise<void> }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const noVendor = !spool.vendor;
  const status = (r: SpoolCalibRow) => (r.done >= r.total ? "is-done" : "is-todo");
  const colorsOf = (r: SpoolCalibRow) => r.colors.map((c) => c.name || c.color).join(", ");
  return (
    <div className="spool-calib">
      <button type="button" className="spool-calib-btn" onClick={() => setOpen((v) => !v)} title={t("Calibrazioni di questa bobina")}>
        {rows.map((r) => (
          <span key={r.machine_id} className="spool-calib-m">
            <span className={`readiness-dot ${noVendor ? "is-na" : status(r)}`}>{noVendor ? "–" : r.done >= r.total ? "✓" : "!"}</span>
            <span className="small muted">{r.machine_name}</span>
          </span>
        ))}
      </button>
      {open && (
        <ul className="spool-calib-list small">
          {noVendor && <li>{t("Aggiungi la marca (✎) per sapere se questa bobina è calibrata.")}</li>}
          {!noVendor &&
            rows.map((r) => (
              <li key={r.machine_id}>
                <strong>{r.machine_name}</strong>:{" "}
                {r.done >= r.total
                  ? r.same_color
                    ? t("calibrata.")
                    : t("calibrata con la stessa marca e tipo, su un altro colore ({{c}}): vale anche per questa.", { c: colorsOf(r) || "—" })
                  : r.done > 0
                    ? t("{{done}} di {{total}}, manca: {{what}}.", { done: r.done, total: r.total, what: r.missing.map((m) => t(m)).join(", ") })
                    : t("da calibrare.")}{" "}
                {r.done > 0 && !r.active && r.key && (
                  <button
                    type="button"
                    className="btn btn-small"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      setMsg("");
                      try {
                        await api.calibApply(r.machine_id, r.key as string);
                        setMsg(t("Fatto: le stampe con «{{p}}» su {{m}} usano le calibrazioni di questa bobina.", { p: r.preset ?? "", m: r.machine_name }));
                        await onChange();
                      } catch (e) {
                        setMsg(e instanceof Error ? e.message : String(e));
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    {t("Usa queste calibrazioni")}
                  </button>
                )}
                {r.done > 0 && r.active && <span className="muted">{t("(in uso adesso)")}</span>}{" "}
                {r.done < r.total && (
                  <Link className="btn btn-small" to="/fdm?tab=calibra">
                    {t("Calibra")}
                  </Link>
                )}
              </li>
            ))}
          {msg && <li className="status-ok">{msg}</li>}
        </ul>
      )}
    </div>
  );
}
