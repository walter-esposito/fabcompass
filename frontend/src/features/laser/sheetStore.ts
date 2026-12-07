import { useSyncExternalStore } from "react";
import { api, type CncSheetItemSpec, type LaserSheetItemSpec } from "../../api/client";

// Foglio laser e pannello CNC con oggetti diversi (2026-12-07), come il
// piatto FDM: le idee aggiunte restano qui (e nel browser) finché non le
// togli. Foto e disegni caricati stanno nel motore («blob:<hash>»), qui
// solo l'id.

export interface SheetEntry<S> {
  id: string;
  title: string;
  subtitle?: string;
  thumb?: string; // data URL piccola (96 px)
  spec: S;
}

function makeStore<S extends object>(key: string) {
  let entries: SheetEntry<S>[] = load();
  const listeners = new Set<() => void>();

  function load(): SheetEntry<S>[] {
    try {
      const v = JSON.parse(window.localStorage.getItem(key) || "[]");
      return Array.isArray(v) ? v : [];
    } catch {
      return [];
    }
  }

  function save() {
    try {
      window.localStorage.setItem(key, JSON.stringify(entries));
    } catch {
      // memoria del browser piena: resta solo finché l'app è aperta
    }
    listeners.forEach((l) => l());
  }

  const store = {
    add(e: Omit<SheetEntry<S>, "id">) {
      entries = [...entries, { ...e, id: Math.random().toString(36).slice(2, 10) }];
      save();
    },
    update(id: string, spec: Partial<S>) {
      entries = entries.map((e) => (e.id === id ? { ...e, spec: { ...e.spec, ...spec } } : e));
      save();
    },
    remove(id: string) {
      entries = entries.filter((e) => e.id !== id);
      save();
    },
    clear() {
      entries = [];
      save();
    },
  };

  function useEntries(): SheetEntry<S>[] {
    return useSyncExternalStore(
      (l) => {
        listeners.add(l);
        return () => listeners.delete(l);
      },
      () => entries,
    );
  }
  return { store, useEntries };
}

const laser = makeStore<LaserSheetItemSpec>("orcaforge.sheet.v1");
export const sheetStore = laser.store;
export const useSheet = laser.useEntries;

const cnc = makeStore<CncSheetItemSpec>("orcaforge.cncsheet.v1");
export const cncSheetStore = cnc.store;
export const useCncSheet = cnc.useEntries;

/** Parametri con foto/disegni (base64 lunghi) spostati nel motore. */
export async function storeBlobs(
  params: Record<string, string | number>,
  keys: string[],
): Promise<Record<string, string | number>> {
  const out = { ...params };
  for (const k of keys) {
    const v = out[k];
    if (typeof v === "string" && v.length > 256 && !v.startsWith("blob:")) {
      out[k] = (await api.laserSheetBlob(v)).id;
    }
  }
  return out;
}
