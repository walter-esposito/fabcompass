export type Process = "fdm" | "cnc" | "laser";

export interface MachineProfile {
  id: string;
  name: string;
  brand: string;
  model: string;
  process: Process;
  bed: { x: number; y: number; z: number };
  home_origin: string;
  gcode_dialect: string;
  postprocessor: string;
  spindle: { max_rpm?: number; [k: string]: unknown };
  // Extra laser (fase 2): dal profilo macchina (engine, extra "laser").
  laser?: {
    max_power_w?: number;
    wavelength_nm?: number;
    power_unit?: string;
    default_power?: number;
    [k: string]: unknown;
  };
  connection: Record<string, unknown>;
  limits: Record<string, unknown>;
  notes?: string;
  air_assist?: boolean;
  [k: string]: unknown;
}

export interface Tool {
  id: string;
  name: string;
  type: string;
  diameter: number;
  flute_count: number;
  length: number;
  max_rpm: number;
  feeds: Record<string, number>;
  angle?: number | null;
  notes?: string;
}

export interface Material {
  id: string;
  name: string;
  thickness: number;
  feeds: Record<string, number>;
  safe: boolean;
  notes?: string;
  // processi con cui si lavora ("cnc" | "laser"); vuoto/assente = tutti
  processes?: string[];
  // CNC: profondita' massima per passata (metalli, vetroresina)
  max_stepdown?: number | null;
}

export interface Operation {
  type: string;
  tool_id: string;
  depth: number;
  stepdown: number;
  feed?: number | null;
  rapid: boolean;
  clear_z: number;
  // Potenza laser % (fase 2): assente/null = default macchina; 0-100.
  power?: number | null;
}

export interface PreviewPath {
  type: string;
  tool: string;
  points: [number, number, number][];
  note?: string;
  // Percorso a vuoto (G0 rapid): true = a vuoto (CNC e laser).
  rapid?: boolean;
  // Solo job laser: true = laser acceso (lavoro), false = a vuoto/spento.
  // I job CNC non emettono questo campo.
  laser_on?: boolean | null;
  // Solo FDM: deposizione che non e' il pezzo (torre di spurgo,
  // skirt/brim, linee di pulizia iniziali).
  aux?: boolean;
}

export interface PreviewBounds {
  min_x: number;
  min_y: number;
  max_x: number;
  max_y: number;
  width: number;
  height: number;
}

export interface Preview {
  unit: string;
  machine_id: string;
  paths: PreviewPath[];
  est_time_min: number;
  // CNC/laser guidati (2026-11-01): ingombro del percorso, misure del
  // disegno e avvisi in italiano (fuori piano, materiale non sicuro...).
  bounds?: PreviewBounds | null;
  design_size?: { width: number; height: number } | null;
  warnings?: string[];
  // FDM: grammi di filamento per colore, dal riepilogo dello slicer
  filament_g?: number[] | null;
}

// Piano di lavoro guidato (campo "plan" di POST /api/cnc|laser/jobs).
export interface PlanOperation {
  type: string;
  tool_id?: string;
  depth?: number;
  stepdown?: number;
  feed?: number;
  power?: number;
  tabs?: boolean;
  dogbone?: boolean;
  // tasca: passo laterale in mm (sgrossatura leggera)
  stepover?: number;
}

export interface JobPlan {
  operations: PlanOperation[];
  material_id?: string;
  origin?: "design" | "bottom_left";
}

export type JobStatus =
  | "draft"
  | "ready"
  | "sent"
  | "running"
  | "done"
  | "failed";

// Import progetto (wave 1B): campi opzionali aggiunti al Job da
// POST /api/imports/prepare — fonte progetto (es. Makerables), note
// (istruzioni/finitura), dimensioni rispetto al bed, utensili, allegati
// originali. Assenti sui job creati dai flussi CNC/laser/FDM diretti.
export interface JobSource {
  url: string;
  title?: string | null;
  author?: string | null;
  license?: string | null;
  tags: string[];
  imported_at: string;
}

export interface JobNotes {
  instructions: string;
  finishing: string;
}

export interface JobDimensions {
  width_mm: number;
  depth_mm: number;
  height_mm: number;
  fits_bed: boolean;
  bed: { x: number; y: number; z: number };
}

export interface JobAttachment {
  name: string;
  size: number;
  index: number;
}

// Supporti FDM (2026-10-31): modalita' inviata dagli endpoint di
// creazione (supports=on|off|auto) e tipo supporto
// (support_type=normal|tree, solo se supports=on). L'engine persiste
// la scelta sullo job in "process_overrides" (assente se lo job e'
// stato creato senza i parametri).
export type SupportsMode = "auto" | "on" | "off";
export type SupportType = "normal" | "tree";

export interface JobProcessOverrides {
  supports?: SupportsMode | null;
  enable_support?: boolean | null;
  support_type?: SupportType | null;
  /** più colori che testine: pause per cambiare il filamento (altezza in mm);
   * kind "pausa": pausa chiesta dal pezzo (stampa sul tulle) */
  swaps?: { z: number; slot: number; message: string; kind?: "pausa" }[];
}

export interface Job {
  id: string;
  name: string;
  process: Process;
  design_file: string;
  machine_id: string;
  operations: Operation[];
  status: JobStatus;
  created: string;
  gcode_path?: string | null;
  preview?: Preview | null;
  // Import progetto (wave 1B): tutti opzionali / null.
  source?: JobSource | null;
  notes?: JobNotes | null;
  dimensions?: JobDimensions | null;
  tools?: string[] | null;
  attachments?: JobAttachment[] | null;
  // Supporti FDM (2026-10-31): scelta fatta alla creazione.
  process_overrides?: JobProcessOverrides | null;
}

export interface Health {
  ok: boolean;
  service: string;
  machines: string[];
  version?: string;
  desktop?: boolean;
}
// Sites (wave F): ricerca combinata Snapmaker Space + MakerOnline +
// Thingiverse + SVGRepo (engine /api/sites/*): risultati mescolati,
// file del progetto e load in macchina (POST /load -> 201/202
// {process, job}).
export type SiteSource =
  | "snapmaker"
  | "makeronline"
  | "thingiverse"
  | "svgrepo"
  | "wikimedia"
  | "makerworld"
  | "vinish";

export interface SiteResult {
  source: SiteSource;
  id: string;
  title: string;
  author: string | null;
  thumbnail: string | null;
  license: string | null;
  // laser_vector = file vettoriale laser (SVG/cutting) da Thingiverse
  // (tag) o SVGRepo (sempre).
  kind: "3d_model" | "laser_vector";
  downloads: number | null;
  url: string;
}

export interface SiteFile {
  id: string;
  name: string;
  size: number | null;
  format: string;
}

export interface SiteDetail {
  source: SiteSource;
  id: string;
  title: string;
  author: string | null;
  license: string | null;
  description: string | null;
  tags: string[];
  url: string | null;
  files: SiteFile[];
}

// Errore per-source della ricerca (200 parziale): i risultati delle
// altre fonti restano comunque restituiti.
export interface SiteSourceError {
  source: string;
  error: string;
  // blocked = anti-bot Cloudflare, rate_limited = troppe richieste (429),
  // auth = chiave mancante/errata, other = altro
  kind?: "blocked" | "rate_limited" | "auth" | "other";
  retry_at?: number; // epoch s: l'engine riprova da solo da quest'ora
}

export interface SitesSearchResponse {
  query: string;
  results: SiteResult[];
  errors: SiteSourceError[];
  // solo con ?page=: pagina corrente e se ci sono altri risultati
  page?: number;
  has_more?: boolean;
}

// POST /api/sites/{source}/{id}/load -> 201/202: process + job.
// Il body del job NON include "preview": preview/gcode dagli endpoint
// processuali esistenti (importPreview/importGcode).
export interface SiteLoadResponse {
  process: Process;
  job: Job;
}
// Connessioni stampanti (wave 6-2, contratto E3): stato live della
// stampante (GET /api/printers/{id}/status), info connessione per
// macchina (GET /api/connections) e body di configurazione
// (POST /api/connections/{id}/config).
export type ConnectionState =
  | "idle"
  | "printing"
  | "paused"
  | "cancelling"
  | "error"
  | "offline"
  | "not_configured";

export interface PrinterStatus {
  online: boolean;
  state: ConnectionState;
  progress?: number | null;
  file?: string | null;
  nozzle_temp?: number | null;
  bed_temp?: number | null;
  time_remaining_min?: number | null;
  detail?: string | null;
}

export interface ConnectionInfo {
  machine_id: string;
  name: string;
  type: "moonraker" | "bambu_lan" | "anycubic_lan" | "prusalink" | "octoprint" | "usb" | "handoff" | "makera" | "xtool" | "none";
  // processo della macchina (fdm / cnc / laser)
  process?: "fdm" | "cnc" | "laser";
  configured: boolean;
  // requisito per il controllo da FabCompass (es. "rinkhals" per Kobra 3/S1)
  requires?: string | null;
  host?: string | null;
  // Contratto 2026-11-01: port solo con type moonraker e uuid solo con
  // type bambu_lan (altrimenti null nel JSON della lista).
  port?: number;
  uuid?: string;
  detail?: string | null;
}

export interface ConnectionConfig {
  type: "moonraker" | "bambu_lan" | "anycubic_lan" | "prusalink" | "octoprint";
  host: string;
  port?: number;
  uuid?: string;
  // segreto: codice Bambu, password PrusaLink, chiave API OctoPrint
  access_code?: string;
  username?: string; // PrusaLink (default "maker")
}

// POST /api/connections/test (contratto 2026-11-01): verifica
// raggiungibilita' SENZA persistenza. 200 sempre {ok, detail}:
// ok=false con detail in italiano su timeout/rifiuto. 422 con detail
// di validazione (tipo non valido / host vuoto / bambu_lan senza
// access_code) — l'UI lo mostra come errore inline, senza salvare.
export interface ConnectionTestResult {
  ok: boolean;
  detail?: string;
}
// Metadati di un file aperto da Cerca in una pagina guidata.
export interface SiteFileMeta {
  source: string;
  title?: string | null;
  author?: string | null;
  license?: string | null;
  url?: string | null;
}

// Account portali: stato di una credenziale personale.
export interface CredentialStatus {
  name: string;
  configured: boolean;
  source: "app" | "env" | null;
  masked: string | null;
  // token JWT (MakerOnline): scadenza letta dal token
  expires_at?: number;
  days_left?: number;
  expired?: boolean;
}
