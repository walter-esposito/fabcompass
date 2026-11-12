// Abbinamento filamenti del file -> bobine/testine della stampante
// (Bambu: AMS + supporto esterno; Snapmaker U1: 4 testine). Un file
// monocolore ha un solo filamento; uno multicolore uno per colore (T0,
// T1, ...). Il suggerimento automatico sceglie per ogni colore una bobina
// diversa dello stesso materiale col colore piu' vicino; gli avvisi
// spiegano cosa succede se l'abbinamento non torna.
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";

export type Spool = { slot: number | null; label: string; type: string; color: string | null; external: boolean };
export type FileFilament = {
  index: number;
  type: string;
  color: string | null;
  preset: string;
  grams: number;
  used: boolean;
};
// indice filamento -> chiave bobina (String(slot), "null" = esterna)
export type Assignment = Record<number, string>;

const key = (s: Spool) => String(s.slot);

function rgb(hex: string | null): [number, number, number] | null {
  const m = /^#?([0-9a-f]{6})/i.exec(hex ?? "");
  if (!m) return null;
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function colorDistance(a: string | null, b: string | null): number {
  const x = rgb(a);
  const y = rgb(b);
  if (!x || !y) return 200; // colore sconosciuto: neutro
  return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]);
}

const sameType = (a: string, b: string) => a.trim().toUpperCase() === b.trim().toUpperCase();

export function suggestAssignment(filaments: FileFilament[], spools: Spool[]): Assignment {
  const out: Assignment = {};
  const taken = new Set<string>();
  // prima i colori che usano piu' filamento
  const order = filaments.filter((f) => f.used).sort((a, b) => b.grams - a.grams);
  for (const f of order) {
    let best: Spool | null = null;
    let bestScore = Infinity;
    for (const s of spools) {
      const score =
        (f.type && !sameType(f.type, s.type) ? 1000 : 0) +
        (taken.has(key(s)) ? 500 : 0) +
        (s.external ? 50 : 0) + // a parita', meglio l'AMS
        colorDistance(f.color, s.color);
      if (score < bestScore) {
        best = s;
        bestScore = score;
      }
    }
    if (best) {
      out[f.index] = key(best);
      taken.add(key(best));
    }
  }
  return out;
}

export function assignmentProblems(
  filaments: FileFilament[],
  spools: Spool[],
  assign: Assignment,
  t: TFunction,
): { blocking: string[]; warnings: string[] } {
  const blocking: string[] = [];
  const warnings: string[] = [];
  const used = filaments.filter((f) => f.used);
  const multi = used.length > 1;
  const name = (f: FileFilament) =>
    multi ? t("Il colore {{n}}", { n: f.index + 1 }) : t("Il file");
  const byKey = new Map(spools.map((s) => [key(s), s]));
  const owners = new Map<string, number[]>();
  for (const f of used) {
    const s = byKey.get(assign[f.index] ?? "");
    if (!s) {
      blocking.push(t("{{name}} non ha una bobina: scegline una.", { name: name(f) }));
      continue;
    }
    owners.set(key(s), [...(owners.get(key(s)) ?? []), f.index + 1]);
    if (f.type && s.type && !sameType(f.type, s.type)) {
      warnings.push(
        t(
          "{{name}} è preparato per {{ftype}} ma {{label}} ha {{stype}}: temperature e velocità non saranno giuste. Carica {{ftype}} o rigenera il file col profilo {{stype}}.",
          { name: name(f), ftype: f.type, label: s.label, stype: s.type },
        ),
      );
    }
  }
  for (const [k, idx] of owners) {
    if (idx.length > 1) {
      warnings.push(
        t("I colori {{list}} usano la stessa bobina ({{label}}): verranno stampati tutti con quel colore.", {
          list: idx.join(t(" e ")),
          label: byKey.get(k)?.label,
        }),
      );
    }
  }
  const chosen = used.map((f) => byKey.get(assign[f.index] ?? "")).filter(Boolean) as Spool[];
  if (chosen.some((s) => s.external) && chosen.some((s) => !s.external)) {
    blocking.push(
      t("Non si possono usare insieme il supporto esterno e le bobine dell'AMS: carica tutti i colori nell'AMS."),
    );
  }
  return { blocking, warnings };
}

// Payload per l'avvio: una voce per ogni filamento del file, la bobina
// scelta (esterna = -1) o null se il file non lo usa.
export function toMapping(filaments: FileFilament[], spools: Spool[], assign: Assignment): (number | null)[] {
  const byKey = new Map(spools.map((s) => [key(s), s]));
  return filaments.map((f) => {
    const s = f.used ? byKey.get(assign[f.index] ?? "") : undefined;
    if (!s) return null;
    return s.slot ?? -1;
  });
}

export default function SpoolMapping({
  filaments,
  spools,
  assign,
  onChange,
  name,
}: {
  filaments: FileFilament[];
  spools: Spool[];
  assign: Assignment;
  onChange: (a: Assignment) => void;
  name: string;
}) {
  const { t } = useTranslation();
  const used = filaments.filter((f) => f.used);
  const multi = used.length > 1;
  const { blocking, warnings } = assignmentProblems(filaments, spools, assign, t);
  return (
    <div className="spool-pick">
      <div className="muted">
        {multi
          ? t("Il file usa {{n}} colori: per ognuno scegli la bobina caricata sulla stampante. Ti ho proposto l'abbinamento con lo stesso materiale e il colore più simile.", { n: used.length })
          : t("Da quale bobina stampo? Ti ho proposto quella con lo stesso materiale e il colore più simile.")}
      </div>
      {used.map((f) => (
        <div key={f.index} className="spool-row">
          <span className="spool-swatch" style={{ background: f.color ?? "transparent" }} />
          <span className="spool-file">
            {multi ? t("Colore {{n}}", { n: f.index + 1 }) : t("File")}
            {f.type ? ` · ${f.type}` : ""}
            {f.grams > 0 ? ` · ${f.grams} g` : ""}
          </span>
          <span className="muted">→</span>
          <select
            name={`${name}-${f.index}`}
            value={assign[f.index] ?? ""}
            onChange={(e) => onChange({ ...assign, [f.index]: e.target.value })}
          >
            <option value="">{t("— scegli —")}</option>
            {spools.map((s) => (
              <option key={key(s)} value={key(s)}>
                {s.label} · {s.type}
                {s.color ? ` · ${s.color}` : ""}
              </option>
            ))}
          </select>
          {(() => {
            const s = spools.find((x) => key(x) === assign[f.index]);
            return <span className="spool-swatch" style={{ background: s?.color ?? "transparent" }} />;
          })()}
        </div>
      ))}
      {blocking.map((m) => (
        <div key={m} className="status-err">
          {m}
        </div>
      ))}
      {warnings.map((m) => (
        <div key={m} className="status-warn">
          ⚠ {m}
        </div>
      ))}
    </div>
  );
}
