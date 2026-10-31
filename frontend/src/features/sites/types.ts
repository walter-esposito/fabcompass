import type { Job, JobStatus } from "../../types";

// Job creato da un sito (wave F, /api/sites/*): stessa shape del Job
// condiviso (con i campi opzionali source/notes/dimensions/tools/
// attachments), ma come FdmJob/ImportJob il FDM puo' finire in status
// "error" con un messaggio in `error` (slicing fallito).
export type SiteJobStatus = JobStatus | "error";

export interface SiteJob extends Omit<Job, "status"> {
  status: SiteJobStatus;
  error?: string | null;
}