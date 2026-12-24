import { materialOf } from "../fdm/FilamentPicker";

// Dalle liste dei profili ufficiali alle quattro scelte del telefono.

export type Quality = "draft" | "normal" | "fine" | "strong";

const RULES: Record<Exclude<Quality, "normal">, RegExp[]> = {
  draft: [/^0?\.24\S* draft/i, /(^|\s)draft/i, /^0?\.24\S* standard/i, /^0?\.28/],
  fine: [/^0?\.12\S* fine/i, /(^|\s)fine/i, /^0?\.12\S* standard/i, /^0?\.12/],
  strong: [/^0?\.20?\S* strength/i, /strength/i],
};

export function qualityPreset(list: string[], def: string | null, q: Quality): string | null {
  if (q === "normal") return def ?? list.find((p) => /standard/i.test(p)) ?? list[0] ?? null;
  for (const r of RULES[q]) {
    const hit = list.find((p) => r.test(p) && !/extra/i.test(p));
    if (hit) return hit;
  }
  return null;
}

/** profilo del filamento per il materiale letto dalla bobina («PLA», «PETG HF»…).
 *  L'elenco contiene anche profili di altre stampanti: prima quelli della
 *  nostra (stesso nome dopo la @ del profilo di serie), poi i generici. */
export function filamentPreset(list: string[], def: string | null, type: string): string | null {
  const want = type.trim().toLowerCase();
  const base = materialOf(type);
  if (!want || base === "altro") return null;
  if (def && want === base.toLowerCase() && materialOf(def) === base) return def;
  const machine = (def ?? "").split("@")[1]?.trim().toLowerCase();
  const mine = machine ? list.filter((f) => (f.split("@")[1] ?? "").trim().toLowerCase().startsWith(machine)) : [];
  const named = (name: string, l: string[]) => l.find((f) => f.toLowerCase().startsWith(`generic ${name} @`));
  const simple = (l: string[]) => l.filter((f) => materialOf(f) === base).sort((a, b) => a.length - b.length)[0];
  const system = list.filter((f) => /@system/i.test(f));
  return named(want, mine) ?? named(base.toLowerCase(), mine) ?? simple(mine) ?? named(want, system) ?? named(base.toLowerCase(), system) ?? null;
}
