import { useSyncExternalStore } from "react";
import { api, type OpenProject, type OverviewMachine, type ProjectPlate } from "../../api/client";
import type { SupportType, SupportsMode } from "../../types";
import type { FdmMachine } from "./types";

// Progetto su più stampanti (2027-01-01): i piatti di un file e la stampante
// scelta per ognuno. Resta qui (e nel browser) finché non lo chiudi: si apre
// una stampa, la si avvia e si torna agli altri piatti.

export interface ProjectRow {
  id: string;
  plate: number;
  machineId: string; // "" = non stamparlo
  filament: string;
  oneColor: boolean;
  jobId?: string;
  state?: "sending" | "draft" | "ready" | "error";
  /** file già mandato alla stampante (avviato da qui, dalla coda o dall'anteprima) */
  sent?: boolean;
  error?: string;
  minutes?: number | null;
  grams?: number | null;
}
export interface ProjectState {
  project: OpenProject;
  rows: ProjectRow[];
  supports: SupportsMode;
  supportType: SupportType;
}

const KEY = "fabcompass.project.v1";
let state: ProjectState | null = load();
const listeners = new Set<() => void>();
const newId = () => Math.random().toString(36).slice(2, 10);

function load(): ProjectState | null {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || "null") as ProjectState | null;
    if (!v?.project?.plates || !Array.isArray(v.rows)) return null;
    // rimasta a metà invio: si riparte da «da preparare»
    return { ...v, rows: v.rows.map((r) => (r.state === "sending" ? { ...r, state: undefined } : r)) };
  } catch {
    return null;
  }
}

function set(next: ProjectState | null) {
  state = next;
  try {
    if (next) {
      // senza le miniature se non ci stanno
      try {
        localStorage.setItem(KEY, JSON.stringify(next));
      } catch {
        const plates = next.project.plates.map((p) => ({ ...p, png_b64: null }));
        localStorage.setItem(KEY, JSON.stringify({ ...next, project: { ...next.project, plates } }));
      }
    } else localStorage.removeItem(KEY);
  } catch {
    /* archivio del browser non disponibile */
  }
  listeners.forEach((l) => l());
}

export type Fit = "ok" | "tight" | "no";

/** Il piatto entra nella stampante? "tight" = i pezzi sì, ma vanno ridisposti. */
export function fits(p: ProjectPlate, m: Pick<FdmMachine, "bed"> | undefined): Fit {
  if (!m?.bed) return "ok";
  const { x, y, z } = m.bed;
  if (p.biggest_mm[0] > x || p.biggest_mm[1] > y || p.size_mm[2] > z) return "no";
  return p.size_mm[0] > x || p.size_mm[1] > y ? "tight" : "ok";
}

/** Prima proposta: un piatto per stampante, a turno fra quelle dell'utente
 * in cui ci sta (prima quelle accese). */
function propose(project: OpenProject, machines: FdmMachine[], mine: OverviewMachine[]): ProjectRow[] {
  const live = mine.filter((m) => m.process === "fdm").sort((a, b) => Number(b.status.online) - Number(a.status.online));
  const pool = live.map((m) => machines.find((x) => x.id === m.id)).filter((m): m is FdmMachine => !!m);
  const list = pool.length ? pool : machines.slice(0, 1);
  const load = new Map<string, number>();
  return project.plates.map((p) => {
    const ok = list.filter((m) => fits(p, m) === "ok");
    const can = ok.length ? ok : list.filter((m) => fits(p, m) !== "no");
    const pick = [...can].sort((a, b) => (load.get(a.id) ?? 0) - (load.get(b.id) ?? 0))[0];
    if (pick) load.set(pick.id, (load.get(pick.id) ?? 0) + 1);
    return { id: newId(), plate: p.id, machineId: pick?.id ?? "", filament: "", oneColor: false };
  });
}

// scelte cambiate: il file già preparato non vale più
const fresh: Partial<ProjectRow> = { jobId: undefined, state: undefined, sent: undefined, error: undefined, minutes: undefined, grams: undefined };

export const projectStore = {
  get: () => state,
  async open(file: File) {
    const [project, machines, overview] = await Promise.all([
      api.projectOpen(file),
      api.machines().then((l) => l.filter((m) => m.process === "fdm") as FdmMachine[]),
      api
        .overview()
        .then((o) => o.machines)
        .catch(() => [] as OverviewMachine[]),
    ]);
    set({ project, rows: propose(project, machines, overview), supports: "auto", supportType: "tree" });
  },
  close: () => set(null),
  patch(id: string, p: Partial<ProjectRow>) {
    if (state) set({ ...state, rows: state.rows.map((r) => (r.id === id ? { ...r, ...p } : r)) });
  },
  choose(id: string, p: Partial<Pick<ProjectRow, "machineId" | "filament" | "oneColor">>) {
    const r = state?.rows.find((x) => x.id === id);
    if (!r || (Object.keys(p) as (keyof typeof p)[]).every((k) => r[k] === p[k])) return;
    projectStore.patch(id, { ...p, ...fresh });
  },
  /** lo stesso piatto anche su un'altra stampante */
  copy(id: string) {
    if (!state) return;
    const i = state.rows.findIndex((r) => r.id === id);
    if (i < 0) return;
    const rows = [...state.rows];
    rows.splice(i + 1, 0, { ...rows[i], ...fresh, id: newId(), machineId: "", filament: "", oneColor: false });
    set({ ...state, rows });
  },
  remove(id: string) {
    if (state) set({ ...state, rows: state.rows.filter((r) => r.id !== id) });
  },
  supports(mode: SupportsMode, type: SupportType) {
    if (state && (mode !== state.supports || type !== state.supportType))
      set({ ...state, supports: mode, supportType: type, rows: state.rows.map((r) => ({ ...r, ...fresh })) });
  },
  /** Manda al motore i piatti scelti, uno dopo l'altro. Vive fuori dalla
   * pagina: cambiando pagina non si interrompe. */
  async prepare(ids: string[]) {
    const start = state;
    if (!start) return;
    ids.forEach((id) => projectStore.patch(id, { ...fresh, state: "sending" }));
    for (const id of ids) {
      const r = state?.rows.find((x) => x.id === id);
      // progetto chiuso, riga tolta o scelta cambiata nel frattempo
      if (!state || state.project.file_id !== start.project.file_id) return;
      if (!r || r.state !== "sending") continue;
      let next: Partial<ProjectRow>;
      try {
        const j = await api.projectJob({
          file_id: start.project.file_id,
          name: start.project.name,
          plate: r.plate,
          machine_id: r.machineId,
          filament_preset: r.filament || undefined,
          supports: state.supports,
          support_type: state.supports === "on" ? state.supportType : undefined,
          one_color: r.oneColor,
        });
        next = { jobId: j.id, state: "draft" };
      } catch (e) {
        next = { state: "error", error: e instanceof Error ? e.message : String(e) };
      }
      const now = state?.rows.find((x) => x.id === id);
      if (now?.state === "sending" && now.machineId === r.machineId && now.filament === r.filament && now.oneColor === r.oneColor)
        projectStore.patch(id, next);
    }
  },
};

export function useProject(): ProjectState | null {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => state,
  );
}
