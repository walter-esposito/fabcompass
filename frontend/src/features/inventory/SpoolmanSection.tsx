import { useCallback, useEffect, useState } from "react";
import { Trans, useTranslation } from "react-i18next";
import { api, type Spool } from "../../api/client";
import { Step } from "../../components/Guided";
import "./inventory.css";

// Bobine (Spoolman): l'utente collega il proprio server Spoolman (gestore
// open-source delle bobine) e vede qui l'inventario. OrcaForge legge le
// bobine e può scalare il filamento usato; i dati restano su Spoolman.

const LOW_G = 150; // sotto questa soglia: avviso "quasi finita"

export default function SpoolmanSection() {
  const { t } = useTranslation();
  const [url, setUrl] = useState("");
  const [configured, setConfigured] = useState(false);
  const [editing, setEditing] = useState(false);
  const [spools, setSpools] = useState<Spool[] | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const loadSpools = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const { spools } = await api.spoolmanSpools();
      setSpools(spools);
    } catch (e) {
      setSpools(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    api
      .spoolmanConfig()
      .then((c) => {
        if (cancelled) return;
        setUrl(c.url);
        setConfigured(c.configured);
        setEditing(!c.configured);
        if (c.configured) void loadSpools();
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [loadSpools]);

  return (
    <>
      <p className="muted">
        <Trans
          i18nKey="spoolman.intro"
          defaults="Collega il tuo server <b>Spoolman</b>: OrcaForge mostra l'inventario delle bobine (materiale, colore, grammi rimasti) e può scalare il filamento usato dopo una stampa. Spoolman è un programma open-source separato che gestisci tu; i dati restano lì."
          components={{ b: <strong /> }}
        />
      </p>

      <SpoolmanConfig
        url={url}
        configured={configured}
        offline={error.startsWith("Spoolman non risponde")}
        editing={editing}
        onEdit={() => setEditing(true)}
        onSaved={(u, ok) => {
          setUrl(u);
          setConfigured(Boolean(u));
          setEditing(!u || !ok);
          if (u && ok) void loadSpools();
        }}
      />

      {configured && !editing && (
        <div className="panel">
          <AddSpool onAdded={loadSpools} />
          <div className="conn-actions sp-actions">
            <button className="btn btn-ghost" onClick={() => void loadSpools()} disabled={loading}>
              {loading ? t("Aggiorno…") : t("Aggiorna inventario")}
            </button>
          </div>
          {error && (
            <div className="inv-err">
              <div className="status-err">{error}</div>
              {!error.startsWith("Spoolman non risponde") && (
                <div className="inv-hint">{t("Controlla che il server Spoolman sia acceso e che l'indirizzo sia corretto.")}</div>
              )}
            </div>
          )}
          {spools && <SpoolTable spools={spools} onUsed={loadSpools} />}
        </div>
      )}
    </>
  );
}

function SpoolmanConfig({
  url,
  configured,
  offline,
  editing,
  onEdit,
  onSaved,
}: {
  url: string;
  configured: boolean;
  offline: boolean;
  editing: boolean;
  onEdit: () => void;
  onSaved: (url: string, ok: boolean) => void;
}) {
  const { t } = useTranslation();
  const [value, setValue] = useState(url);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => setValue(url), [url]);

  async function save(remove = false) {
    setBusy(true);
    setResult(null);
    try {
      const r = await api.saveSpoolmanConfig(remove ? "" : value.trim());
      if (remove) {
        onSaved("", false);
        setResult({ ok: true, text: t("Spoolman scollegato.") });
      } else if (r.ok) {
        setResult({ ok: true, text: t("Collegato a Spoolman {{version}}.", { version: r.version ?? "" }) });
        onSaved(r.url, true);
      } else {
        setResult({ ok: false, text: r.detail ?? t("Non raggiungibile.") });
        onSaved(r.url, false);
      }
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  if (configured && !editing) {
    return (
      <Step n={1} title={t("Server Spoolman")} help={offline ? t("Configurato, ma ora non risponde.") : t("Collegato.")}>
        <div className="account-state">
          {offline ? (
            <span className="badge badge-warn">{t("Spento")}</span>
          ) : (
            <span className="badge badge-ok">{t("Collegato")}</span>
          )}{" "}
          <code>{url}</code>
        </div>
        <div className="conn-actions">
          <button className="btn btn-ghost" onClick={onEdit}>
            {t("Cambia indirizzo")}
          </button>
        </div>
      </Step>
    );
  }

  return (
    <Step n={1} title={t("Collega Spoolman")} help={t("Serve un server Spoolman nella tua rete.")}>
      <ol className="account-steps">
        <li>
          <Trans
            i18nKey="spoolman.step1"
            defaults="Se non ce l'hai ancora, installa Spoolman (di solito con Docker su un Raspberry Pi, un NAS o un PC sempre acceso): vedi <c>github.com/Donkie/Spoolman</c>."
            components={{ c: <code /> }}
          />
        </li>
        <li>
          <Trans
            i18nKey="spoolman.step2"
            defaults="Scrivi qui l'indirizzo del server, come lo apri nel browser. Di solito la porta è <b>7912</b>."
            components={{ b: <strong /> }}
          />
        </li>
      </ol>
      <input
        type="text"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="http://192.168.1.50:7912"
      />
      <div className="conn-actions">
        <button className="btn btn-primary" onClick={() => void save(false)} disabled={busy || value.trim() === ""}>
          {busy ? t("Verifica…") : t("Verifica e salva")}
        </button>
        {configured && (
          <button className="btn btn-danger" onClick={() => void save(true)} disabled={busy}>
            {t("Scollega")}
          </button>
        )}
      </div>
      {result && <div className={result.ok ? "status-ok" : "status-err"}>{result.text}</div>}
    </Step>
  );
}

// Raggruppa le bobine per colore + materiale, così tante bobine uguali non
// riempiono la lista una sotto l'altra (come fa Spoolman). Un gruppo con più
// di una bobina si apre con un clic per vedere e usare le singole bobine.
type SpoolGroup = {
  key: string;
  color: string | null;
  material: string | null;
  spools: Spool[];
  remaining_g: number | null;
};

function groupSpools(spools: Spool[]): SpoolGroup[] {
  const map = new Map<string, SpoolGroup>();
  for (const s of spools) {
    const color = (s.color ?? "").toLowerCase() || null;
    const material = s.material ?? null;
    const key = `${material ?? ""}|${color ?? ""}`;
    let g = map.get(key);
    if (!g) {
      g = { key, color: s.color ?? null, material, spools: [], remaining_g: null };
      map.set(key, g);
    }
    g.spools.push(s);
    if (s.remaining_g !== null) g.remaining_g = (g.remaining_g ?? 0) + s.remaining_g;
  }
  return [...map.values()];
}

function SpoolTable({ spools, onUsed }: { spools: Spool[]; onUsed: () => Promise<void> }) {
  const { t } = useTranslation();
  const active = spools.filter((s) => !s.archived);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  if (active.length === 0) {
    return (
      <div className="empty">
        <div className="empty-title">{t("Nessuna bobina su Spoolman.")}</div>
        <div className="empty-sub">{t("Aggiungile dal pulsante in alto o dal sito di Spoolman.")}</div>
      </div>
    );
  }
  const groups = groupSpools(active);
  const toggle = (key: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  return (
    <table className="compat-table spool-table">
      <thead>
        <tr>
          <th>{t("Bobina")}</th>
          <th>{t("Materiale")}</th>
          <th>{t("Rimasto")}</th>
          <th>{t("Posizione")}</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        {groups.map((g) =>
          g.spools.length === 1 ? (
            <SpoolRow key={g.spools[0].id} spool={g.spools[0]} onUsed={onUsed} />
          ) : (
            <SpoolGroupRows
              key={g.key}
              group={g}
              open={expanded.has(g.key)}
              onToggle={() => toggle(g.key)}
              onUsed={onUsed}
            />
          )
        )}
      </tbody>
    </table>
  );
}

function SpoolGroupRows({
  group,
  open,
  onToggle,
  onUsed,
}: {
  group: SpoolGroup;
  open: boolean;
  onToggle: () => void;
  onUsed: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const low = group.remaining_g !== null && group.remaining_g <= LOW_G;
  return (
    <>
      <tr className={low ? "spool-group spool-low" : "spool-group"} onClick={onToggle}>
        <td>
          <button
            className="spool-group-toggle"
            aria-expanded={open}
            onClick={(e) => {
              e.stopPropagation();
              onToggle();
            }}
          >
            {open ? "▾" : "▸"}
          </button>
          <span className="spool-dot" style={{ background: group.color ?? "var(--faint)" }} />
          <strong>{group.material ?? t("Bobine")}</strong>
          <span className="spool-count">{t("{{n}} bobine", { n: group.spools.length })}</span>
        </td>
        <td>{group.material ?? "—"}</td>
        <td className={low ? "spool-low-g" : ""}>
          {group.remaining_g !== null ? `${Math.round(group.remaining_g)} g` : "—"}
          <div className="muted">{t("totale")}</div>
        </td>
        <td>—</td>
        <td>
          <div className="conn-actions sp-actions">
            <button
              className="btn btn-ghost"
              onClick={(e) => {
                e.stopPropagation();
                onToggle();
              }}
            >
              {open ? t("Nascondi") : t("Mostra")}
            </button>
          </div>
        </td>
      </tr>
      {open &&
        group.spools.map((s) => <SpoolRow key={s.id} spool={s} onUsed={onUsed} child />)}
    </>
  );
}

function SpoolRow({
  spool,
  onUsed,
  child = false,
}: {
  spool: Spool;
  onUsed: () => Promise<void>;
  child?: boolean;
}) {
  const { t } = useTranslation();
  const [grams, setGrams] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const low = spool.remaining_g !== null && spool.remaining_g <= LOW_G;

  async function use() {
    const g = Number(grams);
    if (!Number.isFinite(g) || g <= 0) return;
    setBusy(true);
    setErr("");
    try {
      await api.spoolmanUse(spool.id, g);
      setGrams("");
      await onUsed();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <tr className={[child ? "spool-child" : "", low ? "spool-low" : ""].filter(Boolean).join(" ")}>
      <td>
        <span className="spool-dot" style={{ background: spool.color ?? "var(--faint)" }} />
        <strong>{spool.name ?? t("Bobina {{id}}", { id: spool.id })}</strong>
        {spool.vendor && <div className="muted">{spool.vendor}</div>}
      </td>
      <td>
        {spool.material ?? "—"}
        {spool.td != null && (
          <div className="muted" title={t("Trasparenza misurata con la stampa di prova della foto a colori")}>
            {t("TD {{td}} mm", { td: spool.td })}
          </div>
        )}
      </td>
      <td className={low ? "spool-low-g" : ""}>
        {spool.remaining_g !== null ? `${Math.round(spool.remaining_g)} g` : "—"}
        {low && <div className="spool-low-note">{t("quasi finita")}</div>}
      </td>
      <td>{spool.location ?? "—"}</td>
      <td>
        <div className="spool-use sp-actions">
          <input
            type="number"
            min="0"
            value={grams}
            onChange={(e) => setGrams(e.target.value)}
            placeholder={t("g usati")}
          />
          <button className="btn btn-ghost" onClick={() => void use()} disabled={busy || grams === ""}>
            {busy ? "…" : t("Scala")}
          </button>
        </div>
        {err && <div className="status-err">{err}</div>}
      </td>
    </tr>
  );
}

// Aggiungi bobina direttamente da OrcaForge (crea su Spoolman fornitore +
// filamento + bobina). Campi minimi e guidati, pensati per chi inizia.
const MATERIAL_OPTIONS = ["PLA", "PLA Silk", "PLA Matte", "PETG", "ABS", "ASA", "TPU", "Nylon", "PC", "Altro…"];

function AddSpool({ onAdded }: { onAdded: () => Promise<void> }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [material, setMaterial] = useState("PLA");
  const [customMaterial, setCustomMaterial] = useState("");
  const [color, setColor] = useState("#1a9e59");
  const [vendor, setVendor] = useState("");
  const [name, setName] = useState("");
  const [weight, setWeight] = useState("1000");
  const [location, setLocation] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function save() {
    const mat = (material === "Altro…" ? customMaterial : material).trim();
    const w = Number(weight);
    if (!mat) {
      setMsg({ ok: false, text: t("Scegli o scrivi il materiale.") });
      return;
    }
    if (!Number.isFinite(w) || w <= 0) {
      setMsg({ ok: false, text: t("Scrivi il peso della bobina in grammi (es. 1000).") });
      return;
    }
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.addSpool({
        material: mat,
        weight_g: w,
        color,
        vendor: vendor.trim() || undefined,
        name: name.trim() || undefined,
        location: location.trim() || undefined,
      });
      setMsg({ ok: true, text: t("Bobina aggiunta: {{name}}.", { name: r.spool.name ?? r.spool.material }) });
      setName("");
      await onAdded();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <div className="conn-actions">
        <button className="btn btn-primary" onClick={() => setOpen(true)}>
          {t("+ Aggiungi bobina")}
        </button>
      </div>
    );
  }

  return (
    <div className="add-spool">
      <h4>{t("Aggiungi una bobina")}</h4>
      <p className="muted">
        {t("La crei direttamente su Spoolman. Bastano materiale, colore e peso; il resto è facoltativo.")}
      </p>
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
            <input value={customMaterial} onChange={(e) => setCustomMaterial(e.target.value)} placeholder={t("es. PLA-CF")} />
          </label>
        )}
        <label>
          {t("Colore")}
          <input type="color" value={color} onChange={(e) => setColor(e.target.value)} />
        </label>
        <label>
          {t("Peso (g)")}
          <input type="number" min="0" value={weight} onChange={(e) => setWeight(e.target.value)} />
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
      <div className="conn-actions">
        <button className="btn btn-primary" onClick={() => void save()} disabled={busy}>
          {busy ? t("Aggiungo…") : t("Aggiungi bobina")}
        </button>
        <button className="btn btn-ghost" onClick={() => setOpen(false)} disabled={busy}>
          {t("Chiudi")}
        </button>
      </div>
      {msg && <div className={msg.ok ? "status-ok" : "status-err"}>{msg.text}</div>}
    </div>
  );
}