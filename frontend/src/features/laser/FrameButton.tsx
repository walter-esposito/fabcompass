import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";

// "Prova il riquadro" (come il framing dei software laser): prima di
// iniziare la testa percorre il rettangolo che contiene il lavoro, a laser
// spento o col raggio al minimo (si vede il puntino, non brucia). Serve a
// controllare che il pezzo sia sotto al lavoro. Chi usa la scheda SD puo'
// scaricare il file della prova.

function download(text: string, name: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export default function FrameButton({ jobId, machineId }: { jobId: string; machineId: string }) {
  const { t } = useTranslation();
  const [mode, setMode] = useState<"spento" | "luce">("luce");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function run(dryRun: boolean) {
    setBusy(true);
    setMsg("");
    setErr("");
    try {
      const r = await api.laserFrame(jobId, machineId, mode, dryRun);
      if (dryRun) download(r.gcode, `riquadro_${jobId}.nc`);
      else setMsg(t("Fatto: guarda dove è passata la testa. Se il pezzo non è sotto, spostalo e ripeti."));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel guided-step">
      <h3>{t("Prova il riquadro")}</h3>
      <div className="guided-help">
        {t("Prima di iniziare la testa gira attorno al lavoro: così vedi se il materiale è nel posto giusto. Con «luce minima» il raggio fa solo un puntino visibile (indossa comunque gli occhiali).")}
      </div>
      <div className="seg">
        <button type="button" className={mode === "luce" ? "active" : ""} onClick={() => setMode("luce")}>
          {t("Luce minima")}
        </button>
        <button type="button" className={mode === "spento" ? "active" : ""} onClick={() => setMode("spento")}>
          {t("Laser spento")}
        </button>
      </div>
      <div className="conn-actions">
        <button className="btn btn-secondary" type="button" disabled={busy} onClick={() => void run(false)}>
          {busy ? t("Invio…") : t("Muovi la testa lungo il bordo")}
        </button>
        <button className="btn btn-ghost" type="button" disabled={busy} onClick={() => void run(true)}>
          {t("Scarica la prova (per la scheda SD)")}
        </button>
      </div>
      {msg && <div className="status-ok small">{msg}</div>}
      {err && <div className="status-err small">{err}</div>}
    </div>
  );
}
