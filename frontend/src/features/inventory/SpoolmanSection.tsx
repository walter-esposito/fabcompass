import { useCallback, useEffect, useState } from "react";
import { api, type Spool } from "../../api/client";
import { Step } from "../../components/Guided";

// Bobine (Spoolman): l'utente collega il proprio server Spoolman (gestore
// open-source delle bobine) e vede qui l'inventario. OrcaForge legge le
// bobine e può scalare il filamento usato; i dati restano su Spoolman.

const LOW_G = 150; // sotto questa soglia: avviso "quasi finita"

export default function SpoolmanSection() {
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
        Collega il tuo server <strong>Spoolman</strong>: OrcaForge mostra l'inventario delle bobine
        (materiale, colore, grammi rimasti) e può scalare il filamento usato dopo una stampa.
        Spoolman è un programma open-source separato che gestisci tu; i dati restano lì.
      </p>

      <SpoolmanConfig
        url={url}
        configured={configured}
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
          <div className="conn-actions">
            <button className="mini" onClick={() => void loadSpools()} disabled={loading}>
              {loading ? "Aggiorno…" : "Aggiorna inventario"}
            </button>
          </div>
          {error && <div className="error">{error}</div>}
          {spools && <SpoolTable spools={spools} onUsed={loadSpools} />}
        </div>
      )}
    </>
  );
}

function SpoolmanConfig({
  url,
  configured,
  editing,
  onEdit,
  onSaved,
}: {
  url: string;
  configured: boolean;
  editing: boolean;
  onEdit: () => void;
  onSaved: (url: string, ok: boolean) => void;
}) {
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
        setResult({ ok: true, text: "Spoolman scollegato." });
      } else if (r.ok) {
        setResult({ ok: true, text: `Collegato a Spoolman ${r.version ?? ""}.` });
        onSaved(r.url, true);
      } else {
        setResult({ ok: false, text: r.detail ?? "Non raggiungibile." });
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
      <Step n={1} title="Server Spoolman" help="Collegato.">
        <div className="account-state">
          <span className="badge badge-ok">Collegato</span> <code>{url}</code>
        </div>
        <div className="conn-actions">
          <button className="mini" onClick={onEdit}>
            Cambia indirizzo
          </button>
        </div>
      </Step>
    );
  }

  return (
    <Step n={1} title="Collega Spoolman" help="Serve un server Spoolman nella tua rete.">
      <ol className="account-steps">
        <li>
          Se non ce l'hai ancora, installa Spoolman (di solito con Docker su un Raspberry Pi, un NAS
          o un PC sempre acceso): vedi <code>github.com/Donkie/Spoolman</code>.
        </li>
        <li>
          Scrivi qui l'indirizzo del server, come lo apri nel browser. Di solito la porta è{" "}
          <strong>7912</strong>.
        </li>
      </ol>
      <input
        type="text"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="http://192.168.1.50:7912"
      />
      <div className="conn-actions">
        <button onClick={() => void save(false)} disabled={busy || value.trim() === ""}>
          {busy ? "Verifica…" : "Verifica e salva"}
        </button>
        {configured && (
          <button className="mini" onClick={() => void save(true)} disabled={busy}>
            Scollega
          </button>
        )}
      </div>
      {result && <div className={result.ok ? "conn-ok" : "error"}>{result.text}</div>}
    </Step>
  );
}

function SpoolTable({ spools, onUsed }: { spools: Spool[]; onUsed: () => Promise<void> }) {
  const active = spools.filter((s) => !s.archived);
  if (active.length === 0) {
    return <div className="muted">Nessuna bobina su Spoolman. Aggiungile dal suo sito.</div>;
  }
  return (
    <table className="compat-table spool-table">
      <thead>
        <tr>
          <th>Bobina</th>
          <th>Materiale</th>
          <th>Rimasto</th>
          <th>Posizione</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        {active.map((s) => (
          <SpoolRow key={s.id} spool={s} onUsed={onUsed} />
        ))}
      </tbody>
    </table>
  );
}

function SpoolRow({ spool, onUsed }: { spool: Spool; onUsed: () => Promise<void> }) {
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
    <tr>
      <td>
        <span className="spool-dot" style={{ background: spool.color ?? "#bbb" }} />
        <strong>{spool.name ?? `Bobina ${spool.id}`}</strong>
        {spool.vendor && <div className="muted">{spool.vendor}</div>}
      </td>
      <td>{spool.material ?? "—"}</td>
      <td className={low ? "error" : ""}>
        {spool.remaining_g !== null ? `${Math.round(spool.remaining_g)} g` : "—"}
        {low && <div className="muted">quasi finita</div>}
      </td>
      <td>{spool.location ?? "—"}</td>
      <td>
        <div className="spool-use">
          <input
            type="number"
            min="0"
            value={grams}
            onChange={(e) => setGrams(e.target.value)}
            placeholder="g usati"
          />
          <button className="mini" onClick={() => void use()} disabled={busy || grams === ""}>
            {busy ? "…" : "Scala"}
          </button>
        </div>
        {err && <div className="error">{err}</div>}
      </td>
    </tr>
  );
}

// Aggiungi bobina direttamente da OrcaForge (crea su Spoolman fornitore +
// filamento + bobina). Campi minimi e guidati, pensati per chi inizia.
const MATERIAL_OPTIONS = ["PLA", "PLA Silk", "PLA Matte", "PETG", "ABS", "ASA", "TPU", "Nylon", "PC", "Altro…"];

function AddSpool({ onAdded }: { onAdded: () => Promise<void> }) {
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
      setMsg({ ok: false, text: "Scegli o scrivi il materiale." });
      return;
    }
    if (!Number.isFinite(w) || w <= 0) {
      setMsg({ ok: false, text: "Scrivi il peso della bobina in grammi (es. 1000)." });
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
      setMsg({ ok: true, text: `Bobina aggiunta: ${r.spool.name ?? r.spool.material}.` });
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
        <button onClick={() => setOpen(true)}>+ Aggiungi bobina</button>
      </div>
    );
  }

  return (
    <div className="add-spool">
      <h4>Aggiungi una bobina</h4>
      <p className="muted">
        La crei direttamente su Spoolman. Bastano materiale, colore e peso; il resto è facoltativo.
      </p>
      <div className="add-spool-grid">
        <label>
          Materiale
          <select value={material} onChange={(e) => setMaterial(e.target.value)}>
            {MATERIAL_OPTIONS.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </label>
        {material === "Altro…" && (
          <label>
            Quale?
            <input value={customMaterial} onChange={(e) => setCustomMaterial(e.target.value)} placeholder="es. PLA-CF" />
          </label>
        )}
        <label>
          Colore
          <input type="color" value={color} onChange={(e) => setColor(e.target.value)} />
        </label>
        <label>
          Peso (g)
          <input type="number" min="0" value={weight} onChange={(e) => setWeight(e.target.value)} />
        </label>
        <label>
          Marca (facoltativo)
          <input value={vendor} onChange={(e) => setVendor(e.target.value)} placeholder="es. Prusament" />
        </label>
        <label>
          Nome (facoltativo)
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="es. PLA verde brillante" />
        </label>
        <label>
          Posizione (facoltativo)
          <input value={location} onChange={(e) => setLocation(e.target.value)} placeholder="es. Scaffale A" />
        </label>
      </div>
      <div className="conn-actions">
        <button onClick={() => void save()} disabled={busy}>
          {busy ? "Aggiungo…" : "Aggiungi bobina"}
        </button>
        <button className="mini" onClick={() => setOpen(false)} disabled={busy}>
          Chiudi
        </button>
      </div>
      {msg && <div className={msg.ok ? "conn-ok" : "error"}>{msg.text}</div>}
    </div>
  );
}
