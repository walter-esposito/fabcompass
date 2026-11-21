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
