import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Spool } from "../api/client";
import type { FileFilament } from "../features/fdm/SpoolMapping";

// Dopo l'avvio di una stampa: propone di scalare dalle bobine Spoolman i
// grammi stimati dallo slicing. È un passo CONFERMATO (non automatico):
// abbini ogni colore a una bobina e premi "Scala". Compare solo se Spoolman
// è configurato. I grammi sono la stima dello slicer (purge inclusa).

function hexDist(a: string | null, b: string | null): number {
  if (!a || !b) return 1e9;
  const p = (h: string) => {
    const s = h.replace("#", "").slice(0, 6);
    return [0, 2, 4].map((i) => parseInt(s.slice(i, i + 2) || "0", 16));
  };
  const [r1, g1, b1] = p(a);
  const [r2, g2, b2] = p(b);
  return (r1 - r2) ** 2 + (g1 - g2) ** 2 + (b1 - b2) ** 2;
}

export default function SpoolmanDeduct({ filaments }: { filaments: FileFilament[] }) {
  const used = useMemo(
    () => filaments.filter((f) => f.used && (f.grams ?? 0) > 0),
    [filaments],
  );
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [spools, setSpools] = useState<Spool[]>([]);
  const [assign, setAssign] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [doneIds, setDoneIds] = useState(false);

  async function loadSpools() {
    const { spools } = await api.spoolmanSpools();
    setSpools(spools);
    return spools;
  }

  useEffect(() => {
    let cancelled = false;
    api
      .spoolmanConfig()
      .then(async (c) => {
        if (cancelled) return;
        setConfigured(c.configured);
        if (!c.configured) return;
        const list = await loadSpools();
        if (cancelled) return;
        // pre-abbina per colore più vicino tra le bobine attive
        const active = list.filter((s) => !s.archived);
        const pre: Record<number, string> = {};
        for (const f of used) {
          const best = active
            .map((s) => ({ s, d: hexDist(f.color, s.color) }))
            .sort((a, b) => a.d - b.d)[0];
          if (best) pre[f.index] = String(best.s.id);
        }
        setAssign(pre);
      })
      .catch(() => setConfigured(false));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (configured === null || !configured || used.length === 0) return null;

  async function deduct() {
    setBusy(true);
    setResult(null);
    try {
      const lines: string[] = [];
      for (const f of used) {
        const id = assign[f.index];
        if (!id) continue;
        const spool = await api.spoolmanUse(Number(id), Math.round((f.grams ?? 0) * 100) / 100);
        lines.push(
          `${spool.spool.name ?? `bobina ${spool.spool.id}`}: restano ${Math.round(
            spool.spool.remaining_g ?? 0,
          )} g`,
        );
      }
      await loadSpools();
      setDoneIds(true);
      setResult({
        ok: true,
        text: lines.length ? `Scalato. ${lines.join(" · ")}` : "Nessuna bobina selezionata.",
      });
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  const active = spools.filter((s) => !s.archived);

  return (
    <div className="panel spoolman-deduct">
      <h4>Scala il filamento usato (Spoolman)</h4>
      <p className="muted">
        Abbina ogni colore alla bobina reale e premi "Scala": i grammi stimati vengono tolti da{" "}
        <Link to="/magazzino">Spoolman</Link>. Facoltativo.
      </p>
      {used.map((f) => (
        <div key={f.index} className="spool-row">
          <span className="spool-dot" style={{ background: f.color ?? "#bbb" }} />
          <span>
            Colore {f.index + 1}
            {f.type ? ` · ${f.type}` : ""} · <strong>{Math.round((f.grams ?? 0) * 10) / 10} g</strong>
          </span>
          <select
            value={assign[f.index] ?? ""}
            onChange={(e) => setAssign((a) => ({ ...a, [f.index]: e.target.value }))}
          >
            <option value="">— non scalare —</option>
            {active.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name ?? `Bobina ${s.id}`}
                {s.remaining_g != null ? ` (${Math.round(s.remaining_g)} g)` : ""}
              </option>
            ))}
          </select>
        </div>
      ))}
      <div className="conn-actions">
        <button onClick={() => void deduct()} disabled={busy || doneIds}>
          {busy ? "Scalo…" : doneIds ? "Scalato" : "Scala dalle bobine"}
        </button>
      </div>
      {result && <div className={result.ok ? "conn-ok" : "error"}>{result.text}</div>}
    </div>
  );
}
