import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";

// Quarto asse (2026-11-21): il disegno piatto viene avvolto su un pezzo
// cilindrico che gira sull'asse A. Serve un controller a 4 assi.

export default function WrapPanel({ jobId, onJob }: { jobId: string; onJob: (id: string) => void }) {
  const { t } = useTranslation();
  const [d, setD] = useState(40);
  const [msg, setMsg] = useState("");
  const [notes, setNotes] = useState<string[]>([]);
  const [err, setErr] = useState("");

  async function go() {
    setErr("");
    try {
      const r = await api.cncWrap(jobId, d);
      setNotes(r.notes);
      setMsg(t("Lavoro pronto per il quarto asse: il disegno fa {{g}} gradi di giro.", { g: r.degrees }));
      onJob(r.job_id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <details className="panel wrap-panel">
      <summary>
        <strong>{t("Quarto asse")}</strong>{" "}
        <span className="muted small">{t("avvolgi il disegno su un pezzo cilindrico (manici, matterelli, penne)")}</span>
      </summary>
      <ol className="small">
        <li>{t("Serve un asse rotativo A e un controller a 4 assi (grblHAL, FluidNC…): il Grbl normale ne ha 3.")}</li>
        <li>{t("Fissa il pezzo nel rotativo, porta la fresa sopra l'asse (zero Y) e fai lo zero Z sulla cima del pezzo.")}</li>
        <li>{t("L'altezza del disegno si avvolge attorno al pezzo: deve essere meno del giro.")}</li>
      </ol>
      <div className="conn-actions">
        <label className="small">
          {t("Diametro del pezzo (mm)")}{" "}
          <input type="number" min={3} max={300} step={0.5} value={d} onChange={(e) => setD(Number(e.target.value) || 3)} style={{ width: 90 }} />
        </label>
        <button type="button" className="btn btn-primary" onClick={() => void go()}>
          {t("Prepara per il quarto asse")}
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
