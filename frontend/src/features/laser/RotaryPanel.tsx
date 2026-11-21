import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";

// Rullo rotativo (2026-11-21): bicchieri, bottiglie, thermos. Il lavoro
// viene rifatto con la Y adattata al giro dell'oggetto. Valori ricordati
// in questo browser (dipendono dal rotativo, non dal lavoro).

const KEY = "orcaforge.laser.rotary";

interface RotarySettings {
  mode: "rullo" | "mandrino";
  mmPerRot: number;
  diameter: number;
  objectD: number;
}

function load(): RotarySettings {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "null") as RotarySettings | null;
    if (v && v.mmPerRot > 0) return v;
  } catch {
    /* niente salvataggio */
  }
  return { mode: "rullo", mmPerRot: 40, diameter: 20, objectD: 70 };
}

export default function RotaryPanel({
  jobId,
  machineId,
  onJob,
}: {
  jobId: string;
  machineId: string;
  onJob: (newJobId: string) => void;
}) {
  const { t } = useTranslation();
  const [s, setS] = useState<RotarySettings>(load);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [notes, setNotes] = useState<string[]>([]);
  const [err, setErr] = useState("");

  function upd(p: Partial<RotarySettings>) {
    const n = { ...s, ...p };
    setS(n);
    try {
      localStorage.setItem(KEY, JSON.stringify(n));
    } catch {
      /* niente salvataggio */
    }
  }

  async function prepare() {
    setBusy(true);
    setErr("");
    try {
      const r = await api.laserRotary(jobId, {
        mode: s.mode,
        mm_per_rotation: s.mmPerRot,
        diameter: s.mode === "rullo" ? s.diameter : s.objectD,
        object_diameter: s.objectD,
      });
      setNotes(r.notes);
      setMsg(t("Lavoro pronto per il rotativo: invialo come al solito."));
      onJob(r.job_id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function turn(dry: boolean) {
    setErr("");
    try {
      await api.laserRotaryTurn(machineId, s.mmPerRot, dry);
      setMsg(dry ? t("Prova senza macchina riuscita.") : t("Giro inviato: il segno deve tornare esattamente al punto di partenza."));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <details className="panel rotary">
      <summary>
        <strong>{t("Rullo rotativo")}</strong>{" "}
        <span className="muted small">{t("per incidere bicchieri, bottiglie e thermos")}</span>
      </summary>
      <div className="seg" role="group">
        <button type="button" className={s.mode === "rullo" ? "active" : ""} onClick={() => upd({ mode: "rullo" })}>
          {t("A rulli")}
        </button>
        <button type="button" className={s.mode === "mandrino" ? "active" : ""} onClick={() => upd({ mode: "mandrino" })}>
          {t("A mandrino")}
        </button>
      </div>
      <p className="muted small">
        {s.mode === "rullo"
          ? t("L'oggetto appoggia su due rulli: conta il diametro dei rulli, non quello dell'oggetto.")
          : t("L'oggetto è stretto nel mandrino e gira sul suo asse: conta il diametro dell'oggetto dove incidi.")}
      </p>
      <div className="guided-row rotary-row">
        <label>
          {t("mm per un giro")}
          <input type="number" min={1} step={0.1} value={s.mmPerRot} onChange={(e) => upd({ mmPerRot: Number(e.target.value) || 1 })} />
        </label>
        {s.mode === "rullo" && (
          <label>
            {t("Diametro dei rulli (mm)")}
            <input type="number" min={2} step={0.1} value={s.diameter} onChange={(e) => upd({ diameter: Number(e.target.value) || 2 })} />
          </label>
        )}
        <label>
          {t("Diametro dell'oggetto (mm)")}
          <input type="number" min={2} step={0.5} value={s.objectD} onChange={(e) => upd({ objectD: Number(e.target.value) || 2 })} />
        </label>
      </div>
      <ol className="small">
        <li>{t("Collega il rotativo al posto del motore Y (a macchina spenta).")}</li>
        <li>{t("«mm per un giro»: fai un segno col pennarello e premi «Prova un giro». Se il segno non torna al punto di partenza, correggi il valore e riprova.")}</li>
        <li>{t("Il disegno va messo «in piedi»: l'altezza del disegno si avvolge attorno all'oggetto.")}</li>
      </ol>
      <div className="conn-actions">
        <button type="button" className="btn btn-ghost" onClick={() => void turn(false)}>
          {t("Prova un giro (laser spento)")}
        </button>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void prepare()}>
          {t("Prepara il lavoro per il rotativo")}
        </button>
      </div>
      {msg && <div className="status-ok">✓ {msg}</div>}
      {notes.map((n) => (
        <div key={n} className="status-warn">{t(n)}</div>
      ))}
      {err && <div className="status-err">{err}</div>}
    </details>
  );
}
