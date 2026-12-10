import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import { materialOf } from "./FilamentPicker";

// Materiale del supporto (2026-12-10, richiesta dell'utente): sulle stampanti
// con più filamenti (AMS o più testine) gli strati del supporto che toccano
// il pezzo (l'interfaccia) si possono fare con un filamento che non si
// attacca a quello del pezzo: il supporto si stacca da solo e il sotto del
// pezzo resta liscio. Il resto del supporto resta nel filamento del pezzo.

interface Props {
  machineId: string;
  filaments: string[];
  /** filamento del pezzo (profilo scelto) */
  main: string;
  fileName: string | null;
  value: string;
  onChange: (preset: string) => void;
}

// coppie che non si attaccano fra loro (con il filamento «per supporti» del
// produttore che va bene sempre col suo materiale)
const PARTNER: Record<string, string[]> = {
  PLA: ["PETG"],
  PETG: ["PLA"],
};

export default function SupportMaterial({ machineId, filaments, main, fileName, value, onChange }: Props) {
  const { t } = useTranslation();
  const [tools, setTools] = useState(0);

  useEffect(() => {
    let alive = true;
    setTools(0);
    api
      .fdmMixing(machineId)
      .then((m) => alive && setTools(m.available ? m.tools : 1))
      .catch(() => alive && setTools(1));
    return () => {
      alive = false;
    };
  }, [machineId]);

  const mat = materialOf(main) || "PLA";
  const ordered = useMemo(() => {
    const score = (n: string) => {
      const up = n.toUpperCase();
      if (up.includes("SUPPORT") && up.includes(mat)) return 0;
      if (up.includes("SUPPORT")) return 1;
      if ((PARTNER[mat] ?? []).some((p) => materialOf(n) === p)) return 2;
      return 3;
    };
    return [...filaments].sort((a, b) => score(a) - score(b) || a.localeCompare(b));
  }, [filaments, mat]);

  // il valore scelto non vale più per un'altra stampante
  useEffect(() => {
    if (value && !filaments.includes(value)) onChange("");
  }, [filaments, value, onChange]);

  if (tools < 2) return null;
  const ext = (fileName ?? "").split(".").pop()?.toLowerCase() ?? "";
  const okFile = ["stl", "obj", "ply"].includes(ext);

  return (
    <div className="support-material">
      <label>
        {t("Materiale del supporto")}
        <select value={value} onChange={(e) => onChange(e.target.value)} disabled={!okFile}>
          <option value="">{t("Lo stesso del pezzo")}</option>
          {ordered.map((f) => (
            <option key={f} value={f}>
              {t("Interfaccia in: {{name}}", { name: f })}
            </option>
          ))}
        </select>
      </label>
      {!okFile ? (
        <p className="muted small">
          {t("Il supporto in un altro filamento si sceglie per i modelli STL, OBJ o PLY: un progetto 3MF ha già i suoi filamenti.")}
        </p>
      ) : value ? (
        <p className="muted small">
          {t("Gli strati del supporto che toccano il pezzo si stampano con questo filamento, appoggiati al pezzo senza distanza: non si attaccano, così il supporto si stacca da solo e il sotto resta liscio. Il resto del supporto è nel filamento del pezzo. Caricalo nello slot (o nella testina) 2.")}
        </p>
      ) : (
        <p className="muted small">
          {t("La tua stampante ha più filamenti: per un supporto che si stacca da solo puoi farne l'interfaccia con un filamento che non si attacca al pezzo, per esempio PETG sotto il PLA, o un filamento «per supporti».")}
        </p>
      )}
    </div>
  );
}
