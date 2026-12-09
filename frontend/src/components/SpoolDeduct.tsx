import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Trans, useTranslation } from "react-i18next";
import { api, type FilamentSpool } from "../api/client";
import type { PrinterStatus } from "../types";
import type { FileFilament } from "../features/fdm/SpoolMapping";

// Scala il filamento usato dalle bobine (di FabCompass; se una bobina è
// collegata a Spoolman, l'engine scala anche lì). È SEMPRE un passo
// CONFERMATO (mai automatico): quando la stampa finisce compare l'avviso,
// tu controlli i grammi (modificabili, perché una stampa potrebbe essersi
// fermata prima) e premi "Scala". I grammi partono dalla stima dello
// slicer (purge inclusa). Senza bobine: solo un invito ad aggiungerle.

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

// "PLA Silk" / "PLA+" -> "PLA" (stessa regola dell'engine)
function family(m: string | null | undefined): string {
  return ((m ?? "").trim().toUpperCase().match(/^[A-Z]+/) ?? [""])[0];
}

export default function SpoolDeduct({
  filaments,
  printerStatus,
}: {
  filaments: FileFilament[];
  printerStatus?: PrinterStatus | null;
}) {
  const { t } = useTranslation();
  const used = useMemo(
    () => filaments.filter((f) => f.used && (f.grams ?? 0) > 0),
    [filaments],
  );
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [spools, setSpools] = useState<FilamentSpool[]>([]);
  const [assign, setAssign] = useState<Record<number, string>>({});
  // Grammi da scalare per colore (modificabili): stringa per l'input.
  const [grams, setGrams] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [doneIds, setDoneIds] = useState(false);

  // Rileva la fine stampa: abbiamo visto lo stato "printing" e ora è
  // tornato "idle" (stampante online). Teniamo anche l'ultima percentuale
  // vista mentre stampava, per il caso "fermata prima".
  const sawPrinting = useRef(false);
  const lastProgress = useRef<number | null>(null);
  const [finished, setFinished] = useState(false);
  useEffect(() => {
    const st = printerStatus;
    if (!st) return;
    if (st.state === "printing") {
      sawPrinting.current = true;
      if (typeof st.progress === "number") lastProgress.current = st.progress;
    } else if (st.state === "cancelling" || st.state === "paused") {
      if (typeof st.progress === "number") lastProgress.current = st.progress;
    } else if (sawPrinting.current && st.online && st.state === "idle") {
      setFinished(true);
    }
  }, [printerStatus]);

  async function loadSpools() {
    const { spools } = await api.spools();
    setSpools(spools);
    return spools;
  }

  useEffect(() => {
    let cancelled = false;
    loadSpools()
      .then((list) => {
        if (cancelled) return;
        const active = list.filter((s) => !s.archived);
        setConfigured(active.length > 0);
        // pre-abbina: stesso materiale (se noto) e colore più vicino
        const pre: Record<number, string> = {};
        for (const f of used) {
          const fam = family(f.type);
          const pool = fam ? active.filter((s) => family(s.material) === fam) : active;
          const best = (pool.length ? pool : active)
            .map((s) => ({ s, d: hexDist(f.color, s.color) }))
            .sort((a, b) => a.d - b.d)[0];
          if (best) pre[f.index] = best.s.id;
        }
        setAssign(pre);
      })
      .catch(() => setConfigured(false));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Prefill dei grammi con la stima dello slicer (una volta per colore).
  useEffect(() => {
    setGrams((prev) => {
      const next = { ...prev };
      for (const f of used) {
        if (next[f.index] === undefined) {
          next[f.index] = String(Math.round((f.grams ?? 0) * 10) / 10);
        }
      }
      return next;
    });
  }, [used]);

  if (configured === null || used.length === 0) return null;
  if (!configured) {
    return (
      <p className="muted small">
        <Trans
          i18nKey="deduct.none"
          defaults="Vuoi sapere quanto filamento ti resta? Aggiungi le tue bobine nel <mag>Magazzino</mag>: a fine stampa FabCompass scala i grammi."
          components={{ mag: <Link to="/magazzino" /> }}
        />
      </p>
    );
  }

  // Scala tutti i grammi alla percentuale completata (per stampe fermate
  // prima): utile solo se conosciamo la percentuale.
  function scaleToProgress() {
    const pct = lastProgress.current;
    if (pct === null || pct <= 0 || pct >= 1) return;
    setGrams((prev) => {
      const next = { ...prev };
      for (const f of used) {
        next[f.index] = String(Math.round((f.grams ?? 0) * pct * 10) / 10);
      }
      return next;
    });
  }

  async function deduct() {
    setBusy(true);
    setResult(null);
    try {
      const lines: string[] = [];
      for (const f of used) {
        const id = assign[f.index];
        const g = Number(grams[f.index]);
        if (!id || !Number.isFinite(g) || g <= 0) continue;
        const spool = await api.spoolUse(id, Math.round(g * 100) / 100);
        lines.push(
          t("{{name}}: restano {{g}} g", {
            name: spool.spool.name ?? spool.spool.material,
            g: Math.round(spool.spool.remaining_g ?? 0),
          }),
        );
      }
      await loadSpools();
      setDoneIds(true);
      setResult({
        ok: true,
        text: lines.length
          ? `${t("Scalato.")} ${lines.join(" · ")}`
          : t("Nessuna bobina selezionata."),
      });
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  const active = spools.filter((s) => !s.archived);
  const printing = printerStatus?.state === "printing";
  // Percentuale completata mostrabile (per l'aiuto "fermata prima").
  const pct = lastProgress.current;
  const canScalePartial = pct !== null && pct > 0 && pct < 1;

  return (
    <div className={`panel spoolman-deduct${finished ? " spoolman-deduct-ready" : ""}`}>
      <h4>{t("Scala il filamento usato")}</h4>
      {finished ? (
        <p className="deduct-banner">
          {t("✅ La stampa è finita. Controlla i grammi e premi \"Scala\" per aggiornare le bobine.")}
        </p>
      ) : printing ? (
        <p className="muted">
          {t("La stampa è in corso. Quando finisce, controlla i grammi e premi \"Scala\". Se si ferma prima, abbassa i grammi (o usa il pulsante della percentuale completata).")}
        </p>
      ) : (
        <p className="muted">
          <Trans
            i18nKey="deduct.hint2"
            defaults="Abbina ogni colore alla bobina reale, controlla i grammi e premi &quot;Scala&quot;: vengono tolti dalle tue <mag>bobine</mag>. Facoltativo, confermato da te."
            components={{ mag: <Link to="/magazzino" /> }}
          />
        </p>
      )}
      {canScalePartial && !doneIds && (
        <div className="conn-actions">
          <button className="btn btn-ghost" onClick={scaleToProgress}>
            {t("La stampa si è fermata al {{pct}}% — usa questi grammi", {
              pct: Math.round(pct * 100),
            })}
          </button>
        </div>
      )}
      {used.map((f) => (
        <div key={f.index} className="spool-row">
          <span className="spool-dot" style={{ background: f.color ?? "#bbb" }} />
          <span>
            {t("Colore {{n}}", { n: f.index + 1 })}
            {f.type ? ` · ${f.type}` : ""}
            <span className="muted">
              {" "}
              · {t("stima {{g}} g", { g: Math.round((f.grams ?? 0) * 10) / 10 })}
            </span>
          </span>
          <label className="deduct-grams">
            <input
              type="number"
              min="0"
              step="0.1"
              value={grams[f.index] ?? ""}
              onChange={(e) => setGrams((g) => ({ ...g, [f.index]: e.target.value }))}
              disabled={doneIds}
            />{" "}
            g
          </label>
          <select
            value={assign[f.index] ?? ""}
            onChange={(e) => setAssign((a) => ({ ...a, [f.index]: e.target.value }))}
            disabled={doneIds}
          >
            <option value="">{t("— non scalare —")}</option>
            {active.map((s) => (
              <option key={s.id} value={s.id}>
                {[s.vendor, s.name ?? s.material].filter(Boolean).join(" · ")}
                {s.remaining_g != null ? ` (${Math.round(s.remaining_g)} g)` : ""}
              </option>
            ))}
          </select>
        </div>
      ))}
      <div className="conn-actions">
        <button
          className="btn btn-secondary"
          onClick={() => void deduct()}
          disabled={busy || doneIds}
        >
          {busy ? t("Scalo…") : doneIds ? t("Scalato") : t("Scala dalle bobine")}
        </button>
      </div>
      {result && (
        <div style={{ color: result.ok ? "var(--ok)" : "var(--err)", marginTop: 8 }}>
          {result.text}
        </div>
      )}
    </div>
  );
}
