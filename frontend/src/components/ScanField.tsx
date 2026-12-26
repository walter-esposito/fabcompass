import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { api, type Scan } from "../api/client";

// Campo «Oggetto» delle idee CNC e laser: gli oggetti di «Copia un oggetto» con
// la misura vera. Arrivando da lì (?scan=…) è già scelto.
export default function ScanField({ label, value, onChange }: { label: string; value: string; onChange: (id: string) => void }) {
  const { t } = useTranslation();
  const [sp] = useSearchParams();
  const [scans, setScans] = useState<Scan[] | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    let on = true;
    api
      .scanList()
      .then((r) => {
        if (!on) return;
        const ok = r.scans.filter((s) => s.state === "done" && s.real);
        setScans(ok);
        const pick = ok.find((s) => s.id === value) ?? ok.find((s) => s.id === sp.get("scan")) ?? ok[0];
        if (pick && pick.id !== value) onChange(pick.id);
      })
      .catch(() => on && setErr(true));
    return () => {
      on = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (err) return <div className="error">{t("Il motore di calcolo non risponde: riavvia FabCompass e riprova.")}</div>;
  if (scans && !scans.length)
    return (
      <p>
        {t("Non hai ancora oggetti copiati: ti serve un video fatto con il telefono.")} <Link to="/copia">{t("Copia un oggetto")}</Link>
      </p>
    );
  const cur = scans?.find((s) => s.id === value);
  return (
    <div>
      <label>
        {label}
        <select value={value} disabled={!scans} onChange={(e) => onChange(e.target.value)}>
          {(scans ?? []).map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
              {s.size_mm ? ` · ${s.size_mm.map((x) => Math.round(x)).join(" × ")} mm` : ""}
            </option>
          ))}
        </select>
      </label>
      {cur?.photo && (
        <div className="photo-thumb">
          <img src={api.scanPhotoUrl(cur.id)} alt="" />
        </div>
      )}
    </div>
  );
}
