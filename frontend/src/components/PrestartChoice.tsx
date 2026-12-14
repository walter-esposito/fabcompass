import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type PrestartOption } from "../api/client";

// Cose che la stampante fa prima di stampare (2026-12-14, richiesta
// utente): livellamento del piatto, calibrazione del flusso, controllo
// delle vibrazioni. Tutte facoltative, scelte salvate per stampante e
// passate nel comando di avvio (engine fdm/prestart.py). Le stampanti che
// fanno solo il loro G-code di avvio non mostrano niente.

export default function PrestartChoice({ machineId }: { machineId: string }) {
  const { t } = useTranslation();
  const [opts, setOpts] = useState<PrestartOption[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    setOpts([]);
    setErr("");
    api
      .fdmPrestart(machineId)
      .then((r) => {
        if (alive) setOpts(r.options);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [machineId]);

  if (opts.length === 0) return null;

  async function toggle(id: string, value: boolean) {
    setBusy(true);
    setErr("");
    try {
      const r = await api.setFdmPrestart(machineId, { [id]: value });
      setOpts(r.options);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="send-row prestart" style={{ flexDirection: "column", alignItems: "stretch", gap: 6 }}>
      <span className="small">{t("Prima di stampare")}</span>
      {opts.map((o) => (
        <div key={o.id}>
          <label className="send-check">
            <input
              type="checkbox"
              checked={o.value}
              disabled={busy}
              onChange={(e) => void toggle(o.id, e.target.checked)}
            />
            {t(o.label)}
            {o.value !== o.default && (
              <span className="muted small"> · {o.default ? t("di solito acceso") : t("di solito spento")}</span>
            )}
          </label>
          <div className="muted small" style={{ marginLeft: 24 }}>{t(o.hint)}</div>
        </div>
      ))}
      <span className="muted small">{t("Le scelte restano salvate per questa stampante.")}</span>
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}
