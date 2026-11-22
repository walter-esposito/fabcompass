import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";

// Telecamera integrata della Makera Z1 (2026-11-22): video dal vivo (MJPEG
// dall'engine, che tiene un solo collegamento alla macchina) e foto.
// Chiudendo il riquadro l'<img> sparisce e l'engine chiude il collegamento.

export default function Z1Camera({ machineId }: { machineId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState(false);
  // cambia ad ogni apertura: il browser non riusa un flusso chiuso
  const [nonce, setNonce] = useState(0);

  async function savePhoto() {
    try {
      const r = await fetch(api.cncCameraUrl(machineId, "snapshot"));
      if (!r.ok) throw new Error(String(r.status));
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `z1-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.jpg`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setErr(true);
    }
  }

  return (
    <div className="panel z1-camera">
      <div className="conn-actions">
        <h3>{t("Telecamera")}</h3>
        <button
          className={"btn " + (open ? "btn-secondary" : "btn-primary")}
          onClick={() => {
            setErr(false);
            setNonce((n) => n + 1);
            setOpen((o) => !o);
          }}
        >
          {open ? t("Nascondi la telecamera") : t("Mostra la telecamera")}
        </button>
        {open && (
          <button className="btn btn-ghost" onClick={() => void savePhoto()}>
            {t("Salva una foto")}
          </button>
        )}
      </div>
      {open && !err && (
        <img
          key={nonce}
          className="z1-camera-view"
          src={`${api.cncCameraUrl(machineId, "stream")}?n=${nonce}`}
          alt={t("Telecamera della macchina")}
          onError={() => setErr(true)}
        />
      )}
      {open && err && (
        <div className="status-warn">
          {t("La telecamera non risponde. Se Makera Studio la sta mostrando, chiudi lì la vista della telecamera (ne regge una sola) e riprova.")}
        </div>
      )}
      {open && !err && (
        <div className="muted small">
          {t("Mentre la guardi qui, la vista della telecamera in Makera Studio può fermarsi: la Z1 ne regge una alla volta.")}
        </div>
      )}
    </div>
  );
}
