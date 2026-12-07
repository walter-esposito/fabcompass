import { useSyncExternalStore } from "react";
import type { PlateItemSpec } from "../../api/client";

// Piatto con oggetti diversi (2026-12-06): gli oggetti aggiunti dalle idee
// o caricati come file restano qui (e nel browser) finché non li togli.
// I file veri stanno nel motore (id = hash), qui solo l'id.

export interface PlateEntry {
  id: string;
  title: string;
  subtitle?: string;
  thumb?: string; // data URL piccola (96 px)
  spec: PlateItemSpec;
}

const KEY = "orcaforge.plate.v1";
let entries: PlateEntry[] = load();
const listeners = new Set<() => void>();

function load(): PlateEntry[] {
  try {
    const v = JSON.parse(window.localStorage.getItem(KEY) || "[]");
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}

function save() {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(entries));
  } catch {
    // troppo grande (idee con foto): resta solo finché l'app è aperta
  }
  listeners.forEach((l) => l());
}

export const plateStore = {
  add(e: Omit<PlateEntry, "id">) {
    entries = [...entries, { ...e, id: Math.random().toString(36).slice(2, 10) }];
    save();
  },
  update(id: string, spec: Partial<PlateItemSpec>) {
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

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function usePlate(): PlateEntry[] {
  return useSyncExternalStore(subscribe, () => entries);
}

/** Miniatura piccola da un'immagine (PNG base64 o data URL). */
export function smallThumb(src: string, size = 96): Promise<string | undefined> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement("canvas");
      const k = Math.min(size / img.width, size / img.height, 1);
      c.width = Math.max(1, Math.round(img.width * k));
      c.height = Math.max(1, Math.round(img.height * k));
      c.getContext("2d")?.drawImage(img, 0, 0, c.width, c.height);
      resolve(c.toDataURL("image/webp", 0.8));
    };
    img.onerror = () => resolve(undefined);
    img.src = src.startsWith("data:") ? src : `data:image/png;base64,${src}`;
  });
}

// Colori uniti dall'utente (più colori che testine): "#da" -> "#a".
const MERGE_KEY = "orcaforge.plate.merge.v1";
let merges: Record<string, string> = loadMerges();
const mergeListeners = new Set<() => void>();

function loadMerges(): Record<string, string> {
  try {
    const v = JSON.parse(window.localStorage.getItem(MERGE_KEY) || "{}");
    return v && typeof v === "object" && !Array.isArray(v) ? v : {};
  } catch {
    return {};
  }
}

function saveMerges() {
  try {
    window.localStorage.setItem(MERGE_KEY, JSON.stringify(merges));
  } catch {
    /* niente memoria del browser */
  }
  mergeListeners.forEach((l) => l());
}

export const mergeStore = {
  add(from: string, to: string) {
    if (from.toLowerCase() === to.toLowerCase()) return;
    merges = { ...merges, [from.toLowerCase()]: to.toLowerCase() };
    saveMerges();
  },
  remove(from: string) {
    const next = { ...merges };
    delete next[from.toLowerCase()];
    merges = next;
    saveMerges();
  },
  clear() {
    merges = {};
    saveMerges();
  },
};

export function useMerges(): Record<string, string> {
  return useSyncExternalStore(
    (l) => {
      mergeListeners.add(l);
      return () => mergeListeners.delete(l);
    },
    () => merges,
  );
}
