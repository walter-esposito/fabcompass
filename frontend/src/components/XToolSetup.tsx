import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../api/client";

// xTool D1 / D1 Pro in rete (2026-12-11): indirizzo della macchina e come
// metterla prima dell'invio. Si nasconde da solo sulle altre macchine
// (l'engine risponde 422). Engine: services/laser/xtool.py.

export default function XToolSetup({ machineId }: { machineId: string }) {
  const { t } = useTranslation();
  const [isX, setIsX] = useState(false);
  const [host, setHost] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setIsX(false);
    api
      .xtoolInfo(machineId)
      .then((r) => {
        setIsX(true);
        setHost(r.host ?? "");
      })
      .catch(() => setIsX(false));
  }, [machineId]);

  if (!isX) return null;

  async function save() {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.xtoolHost(machineId, host.trim());
      setMsg(
        r.ok
          ? { ok: !r.detail, text: r.detail ? t(r.detail) : t("Collegata: risponde come «{{m}}».", { m: r.type ?? "" }) }
          : { ok: false, text: t("Indirizzo salvato, ma la xTool non risponde: {{d}}", { d: r.detail ?? "" }) },
      );
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="guided-help">
      <strong>{t("xTool in Wi‑Fi")}</strong>
      <ol className="small">
        <li>{t("Accendi la xTool e collegala alla stessa rete Wi‑Fi del PC (con l'app xTool, la prima volta).")}</li>
        <li>{t("Scrivi qui il suo indirizzo IP: lo trovi nell'app xTool o nella pagina del router (per esempio 192.168.1.50).")}</li>
        <li>{t("Il lavoro parte da dove si trova la testa: porta la croce rossa sull'angolo in alto a sinistra del pezzo prima del riquadro e dell'invio.")}</li>
        <li>{t("Se dopo l'invio la macchina resta ferma, premi il suo tasto.")}</li>
      </ol>
      <div className="guided-row">
        <label>
          {t("Indirizzo IP della xTool")}
          <input value={host} onChange={(e) => setHost(e.target.value)} placeholder="192.168.1.50" />
        </label>
        <button className="btn btn-secondary" disabled={busy || !host.trim()} onClick={() => void save()}>
          {t("Salva e prova")}
        </button>
      </div>
      {msg && <div className={msg.ok ? "status-ok" : "status-warn"}>{msg.text}</div>}
      <div className="muted small">{t("Collegamento in rete scritto senza una xTool vera da provare: la prima volta resta vicino alla macchina.")}</div>
    </div>
  );
}
