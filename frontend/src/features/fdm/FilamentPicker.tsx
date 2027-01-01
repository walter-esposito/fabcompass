import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";

// Scelta del filamento PRIMA di preparare la stampa (2026-11-23): PLA e
// PETG (e gli altri) hanno temperature, ventola e velocita' diverse, quindi
// il profilo deve arrivare allo slicer. Prima il materiale (pulsanti), poi
// marca e tipo (profili ufficiali OrcaSlicer della stampante). La scelta e'
// ricordata per stampante e condivisa fra Stampa 3D e generatori.

const MAIN = ["PLA", "PETG", "TPU", "ABS", "ASA"];
const ALL = ["PETG", "PCTG", "PLA", "TPU", "ABS", "ASA", "PC", "PA", "PET", "PVA", "HIPS", "PP", "PPS", "PEEK"];
const OTHER = "altro";

// eslint-disable-next-line react-refresh/only-export-components
export function materialOf(name: string | null | undefined): string {
  const n = (name ?? "").toUpperCase();
  for (const m of ALL) if (new RegExp(`(^|[^A-Z])${m}([^A-Z]|$)`).test(n)) return m;
  return OTHER;
}

const storeKey = (machineId: string) => `orcaforge.fdm.filament.${machineId}`;

// filamento scelto l'ultima volta per la stampante (anche per i controlli)
// eslint-disable-next-line react-refresh/only-export-components
export function remembered(machineId: string): string {
  try {
    return localStorage.getItem(storeKey(machineId)) ?? "";
  } catch {
    return "";
  }
}

function remember(machineId: string, preset: string) {
  try {
    localStorage.setItem(storeKey(machineId), preset);
  } catch {
    /* archivio del browser non disponibile */
  }
}

function bestOf(list: string[], fallback: string | null): string {
  return list.find((f) => /generic/i.test(f)) ?? (fallback && list.includes(fallback) ? fallback : list[0] ?? "");
}

export default function FilamentPicker({
  machineId,
  value,
  onChange,
  keep = false,
  onLoaded,
}: {
  machineId: string;
  value: string;
  // all'apertura tiene `value` se la stampante ce l'ha (più righe con la
  // stessa stampante e filamenti diversi), invece dell'ultimo usato
  keep?: boolean;
  // profili arrivati (o non disponibili): da qui la proposta non cambia più da sola
  onLoaded?: () => void;
  // "" = stampante senza profili selezionabili: si usa la sua configurazione
  onChange: (preset: string) => void;
}) {
  const { t } = useTranslation();
  const [list, setList] = useState<string[] | null>(null);
  const [def, setDef] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setList(null);
    if (!machineId) return;
    api
      .fdmPresets(machineId)
      .then((p) => {
        if (!alive) return;
        if (!p.available || p.filament.length === 0) {
          onChange("");
          return;
        }
        setList(p.filament);
        setDef(p.default_filament);
        if (keep && p.filament.includes(value)) return;
        const saved = remembered(machineId);
        onChange(p.filament.includes(saved) ? saved : p.default_filament ?? p.filament[0]);
      })
      .catch(() => {
        // motore occupato: con `keep` la scelta già fatta resta
        if (alive && !(keep && value)) onChange("");
      })
      .finally(() => {
        if (alive) onLoaded?.();
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [machineId]);

  if (!list) return null;

  const mat = materialOf(value);
  const present = new Set(list.map(materialOf));
  const chips = [...MAIN.filter((m) => present.has(m)), ...[...present].filter((m) => !MAIN.includes(m) && m !== OTHER).sort()];
  if (present.has(OTHER)) chips.push(OTHER);
  const inMat = list.filter((f) => materialOf(f) === mat);

  function choose(preset: string) {
    remember(machineId, preset);
    onChange(preset);
  }

  return (
    <div className="filament-picker">
      <label>
        {t("Materiale del filamento")}
        <div className="seg filament-picker-mats">
          {chips.map((m) => (
            <button
              type="button"
              key={m}
              className={m === mat ? "active" : ""}
              onClick={() => choose(bestOf(list.filter((f) => materialOf(f) === m), def))}
            >
              {m === OTHER ? t("Altri") : m}
            </button>
          ))}
        </div>
      </label>
      <label>
        {t("Marca e tipo")}
        <select value={value} onChange={(e) => choose(e.target.value)}>
          {inMat.map((f) => (
            <option key={f} value={f}>
              {f}
            </option>
          ))}
        </select>
      </label>
      <div className="muted small">
        {t("Scegli quello che caricherai: PLA e PETG (e gli altri) si stampano con temperature, ventola e velocità diverse. Se non conosci la marca, lascia «Generic». Se cambi materiale dopo aver preparato, rifai la preparazione.")}
      </div>
    </div>
  );
}
