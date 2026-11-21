import { useEffect } from "react";
import { useSearchParams } from "react-router-dom";

// Link diretti dalla Guida (2026-11-21): /cnc?tab=idee&idea=tagliere apre
// la scheda giusta con l'idea gia' scelta. Restituisce l'idea richiesta.
export function useDeepLink<T extends string>(tabs: readonly T[], setTab: (t: T) => void): string | undefined {
  const [sp] = useSearchParams();
  const tab = sp.get("tab");
  const idea = sp.get("idea") ?? undefined;
  useEffect(() => {
    if (tab && (tabs as readonly string[]).includes(tab)) setTab(tab as T);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);
  return idea;
}

// Primo tipo da mostrare: quello richiesto dal link, se esiste.
export function pickKind<K extends { id: string }>(kinds: K[], wanted?: string): K | undefined {
  return kinds.find((k) => k.id === wanted) ?? kinds[0];
}

// Testo da scrivere gia' (ricerca "Cosa vuoi fare?", 2026-11-21):
// /laser?tab=idee&idea=portachiavi&text=Marco -> il nome e' gia' nel campo.
export function useDeepText(): string | undefined {
  const [sp] = useSearchParams();
  const t = sp.get("text")?.trim();
  return t ? t.slice(0, 40) : undefined;
}

// Mette il testo nel primo campo di testo del generatore (text, name, word...).
export function prefillValues<V extends Record<string, string | number>>(
  kind: { fields: { key: string; type: string }[] },
  values: V,
  text?: string,
): V {
  if (!text) return values;
  const f = kind.fields.find((x) => x.type === "text");
  return f ? { ...values, [f.key]: text } : values;
}
