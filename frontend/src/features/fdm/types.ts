import type { Job, JobStatus, MachineProfile } from "../../types";

// FDM (fase 3): estensione LOCALE della shape condivisa, senza toccare
// src/types.ts. Il job FDM puo' tornare con status "error" e un messaggio
// in `error` (OrcaSlicer assente o slicing fallito): l'engine lo salva con
// HTTP 201, la UI lo mostra in evidenza.

export type FdmJobStatus = JobStatus | "error";

export interface FdmJob extends Omit<Job, "status"> {
  status: FdmJobStatus;
  error?: string | null;
  // solo nell'elenco GET /api/fdm/jobs
  est_time_min?: number | null;
  filament_g?: number[] | null;
}

// Blocco "slicer" del profilo macchina (campo extra, extra="allow" nell'engine).
export interface FdmSlicerConfig {
  executable?: string;
  env?: string;
  search_paths?: string[];
  cli_args?: string[];
  timeout?: number;
}

export interface FdmMachine extends MachineProfile {
  nozzle?: { diameter?: number };
  slicer?: FdmSlicerConfig;
}