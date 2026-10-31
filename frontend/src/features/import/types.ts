import type { Job, JobStatus } from "../../types";

// Job importato (wave 1B): stessa shape del Job condiviso (con i campi
// opzionali di import source/notes/dimensions/tools/attachments), ma come
// FdmJob (features/fdm/types.ts) il FDM puo' finire in status "error" con
// un messaggio in `error` (slicing OrcaSlicer fallito).
export type ImportJobStatus = JobStatus | "error";

export interface ImportJob extends Omit<Job, "status"> {
  status: ImportJobStatus;
  error?: string | null;
}