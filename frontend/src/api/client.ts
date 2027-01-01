import type {
  ConnectionConfig,
  ConnectionInfo,
  ConnectionTestResult,
  CredentialStatus,
  Health,
  Job,
  JobPlan,
  MachineProfile,
  Material,
  Preview,
  Process,
  PrinterStatus,
  SiteDetail,
  SiteResult,
  SiteFileMeta,
  SiteLoadResponse,
  SitesSearchResponse,
  SupportType,
  SupportsMode,
  Tool,
} from "../types";
import { ask } from "../ask";
import type { FdmJob } from "../features/fdm/types";
import i18n from "../i18n";

// Base path: in dev il proxy di Vite inverte /api e /health verso 127.0.0.1:8000,
// quindi BASE resta vuoto. In Tauri/Capacitor si imposta VITE_ORCA_ENGINE
// (es. "http://127.0.0.1:8000" o l'URL dell'engine locale).
const BASE: string = import.meta.env.VITE_ORCA_ENGINE ?? "";

async function parseError(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (body.detail) return JSON.stringify(body.detail);
  } catch {
    /* corpo non JSON */
  }
  return `HTTP ${res.status} ${res.statusText}`.trim();
}

// Colore misto o sfumato per ogni pezzo (2026-12-11, motore fdm/partmix.py):
// GeneratorPrint lo imposta solo mentre crea il lavoro e va nell'intestazione
// X-Color-Mix delle richieste POST /api/fdm/.../job, cosi' vale per tutti i
// generatori senza toccare i loro parametri.
let colorMixHeader: string | null = null;
export function setColorMix(spec: PartMixSpec | null) {
  colorMixHeader = spec ? JSON.stringify(spec) : null;
}

// Dal telefono (Tailscale) il motore risponde 428 ai comandi che muovono laser
// e CNC finché non si conferma di essere davanti alla macchina. Gli avvii lo
// chiedono ogni volta; gli spostamenti a mano, che si ripetono, ogni 5 minuti.
const HAND_MOVES = /\/(jog|goto|zero|safe-z|overrides|control)(\?|$)/;
let presentUntil = 0;
async function confirmPresence(path: string): Promise<boolean> {
  if (HAND_MOVES.test(path) && Date.now() < presentUntil) return true;
  const ok = await ask(
    i18n.t("Sei davanti alla macchina?\n\nQuesto comando può muoverla o accendere il laser. Premi OK solo se sei lì, con la zona libera e le protezioni a posto."),
  );
  presentUntil = ok ? Date.now() + 5 * 60_000 : 0;
  return ok;
}

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const mixHeader: Record<string, string> =
    colorMixHeader && init?.method === "POST" && /^\/api\/fdm\/.+job$/.test(path) ? { "X-Color-Mix": colorMixHeader } : {};
  const send = (extra: Record<string, string>) =>
    fetch(`${BASE}${path}`, {
      headers: { "Content-Type": "application/json", ...mixHeader, ...extra },
      ...init,
    });
  let res = await send({});
  if (res.status === 428 && (await confirmPresence(path))) res = await send({ "X-FabCompass-Presente": "si" });
  if (!res.ok) throw new Error(await parseError(res));
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

// ------------------------------------------------------------------
// CNC - Stato e comandi macchina. Base: /api/cnc/machines/{machineId}
// (machineId semplice nell'URL). Stato: Makera Z1 via TCP framed; le
// altre macchine restituiscono 502 ("host non configurato") e
// `parseError` mette gia' il dettaglio in Error.message.
// ------------------------------------------------------------------
// Invio Grbl
export interface GrblStream {
  state: string;
  sent: number;
  acked: number;
  total: number;
  progress: number;
  grbl: string;
  mpos: number[] | null;
  feed_ov: number | null;
  power_ov: number | null;
  // false: macchina senza velocità/potenza in diretta (xTool in rete)
  overrides?: boolean;
  elapsed_s: number;
  error: string | null;
}

// Coda di stampa
export interface QueueItem {
  job_id: string;
  name: string;
  added: string;
  est_time_min: number | null;
  filament_g: number[] | null;
  filaments?: { type: string; color: string | null }[];
}

// Riepilogo di tutte le macchine (telefono e pagina Code)
export interface OverviewStatus {
  online: boolean;
  state: "idle" | "printing" | "paused" | "cancelling" | "error" | "offline" | "attention" | "not_configured";
  progress?: number | null;
  file?: string | null;
  nozzle_temp?: number | null;
  bed_temp?: number | null;
  /** CNC: numero dell'utensile montato */
  tool?: number;
  time_remaining_min?: number | null;
  detail?: string | null;
}
export interface OverviewMachine {
  id: string;
  name: string;
  process: "fdm" | "cnc" | "laser";
  /** come si comanda; "none" = non collegata */
  kind: "printer" | "makera" | "grbl" | "galvo" | "none";
  camera: boolean;
  status: OverviewStatus;
}
/** ore di stampa e kg di filamento: "printer" = li tiene la stampante */
export interface PrinterUsage {
  source: "printer" | "counted";
  hours: number;
  kg: number;
  since: string | null;
  /** stampe di cui non si conosce il peso */
  unknown: number;
  /** lavori finiti o fermati, contati da FabCompass */
  jobs: number;
  corrected: boolean;
}
export interface Overview {
  machines: OverviewMachine[];
  queues: Record<string, QueueItem[]>;
}

// Controllo errori
export interface WatchInfo {
  watch: { state: string; score: number; last: number; checks: number; auto_pause: boolean; interval: number; alert_at: string | null; error: string | null } | null;
  model: { ready: boolean; running: boolean; done: number; total: number; error: string | null };
}

// Avvisi e notifiche sul telefono
export interface NotifyEvent {
  id: number;
  t: number;
  what: string;
  kind: string;
  machine_id: string;
  process: string;
  it: { title: string; body: string };
  en: { title: string; body: string };
}
export interface NotifyInfo {
  key: string;
  kinds: Record<string, boolean>;
  devices: { id: string; name: string; added: string; error: string | null }[];
  watch: Record<string, { on: boolean; pause: boolean }>;
  watching: Record<string, NonNullable<WatchInfo["watch"]>>;
  model: WatchInfo["model"];
  events: NotifyEvent[];
}

// Timelapse
export interface TimelapseInfo {
  recording: { name: string; frames: number; state: string; interval: number; started: string; error: string | null } | null;
  videos: { name: string; frames: number; created: string }[];
}

// Incastro dei pezzi
export interface NestResult {
  svg: string;
  filename: string;
  pieces: number;
  placed: number;
  left: number;
  used_w: number;
  used_h: number;
  before_w: number;
  before_h: number;
}

// Simulazione del pezzo CNC
export interface SimResult {
  png_b64: string;
  width_mm: number;
  height_mm: number;
  deepest_mm: number;
  thickness_mm: number;
  through_pct: number;
  pieces: number;
}

// Mappa del piano CNC
export interface HeightMapInfo {
  map: { xs: number[]; ys: number[]; z: number[][]; measured: string } | null;
  stats?: { min: number; max: number; range: number };
}

// Dividere i modelli grandi
export interface SplitCheck {
  fits: boolean | null;
  size?: number[];
  bed?: number[];
  grid?: number[];
  parts?: number;
  objects?: number;
  detail?: string;
}
export interface SplitResult {
  grid: number[];
  pins: number;
  joint?: "pins" | "inserts" | "dovetail";
  inserts: number;
  screws: Record<string, number>;
  screws_from_below: number;
  dovetails: number;
  notes: string[];
  parts: { name: string; size: number[]; filename: string; stl_b64: string }[];
  pins_stl_b64: string | null;
  pins_filename: string;
}

// Un colore per pezzo (POST /api/fdm/colorsplit/preview, 2026-12-09)
export interface ColorSplitStep {
  piece: number;
  how: "base" | "press" | "tenon" | "glue" | "loose";
  into: number[];
  from?: string;
}
export interface ColorSplitNote {
  code: "painted" | "inlay" | "layers" | "small" | "glue" | "glue_too" | "blocked";
  piece?: number;
  pieces?: number[];
  into?: number;
  count?: number;
  /** mm² dipinti rimasti del colore del pezzo (code "painted") */
  area?: number;
}
export interface ColorSplitPreview {
  id: string;
  size: number[];
  clear: number;
  steps: ColorSplitStep[];
  notes: ColorSplitNote[];
  joints: { piece: number; into: number; how: string }[];
  colors: {
    ext: number;
    hex: string;
    name: string;
    pieces: number;
    grams: number;
    plates: { filename: string; size: number[]; stl_b64: string }[];
  }[];
  assembled: { ext: number; hex: string; stl_b64: string; exploded_b64: string }[];
  /** testine o slot della stampante (1 = un colore) e se cambia testina (2026-12-10) */
  mix: { tools: number; toolchanger: boolean };
  /** piatti con più colori insieme: "oggetti" (un oggetto alla volta) e "strati" (solo cambio testina) */
  mixed: Partial<Record<ColorSplitMode, ColorSplitMixedPlate[]>>;
}
export type ColorSplitMode = "oggetti" | "strati";
export interface ColorSplitMixedPlate {
  /** colori nell'ordine di stampa (ext) */
  colors: number[];
  size: number[];
  /** c'è un gruppo più alto della barra della testina: si stampa per ultimo */
  tall: boolean;
  groups: { ext: number; stl_b64: string }[];
}

// Mattoncini da una foto (2026-12-09)
export interface BrickPart {
  color: number;
  len: number;
  count: number;
}
export interface BrickArtPreview {
  id: string;
  mode: "mosaico" | "rilievo" | "nitido";
  // solo «nitido»: le piastrelle a colori, una per piatto
  tiles?: { n: number; studs: number[]; size: number[]; filename: string }[];
  studs: number[];
  layers: number;
  size: number[];
  colors: string[];
  base_color: number;
  pieces: number;
  notes: string[];
  steps: { layer: number; count: number; parts: BrickPart[]; map_png_b64: string }[];
  preview: { layer: number; color: number; stl_b64: string }[];
  parts: {
    color: number;
    hex: string;
    name: string;
    parts: { len: number; count: number }[];
    pieces: number;
    grams: number;
    plates: { filename: string; size: number[] }[];
  }[];
}
export interface BrickArtOptions {
  mode: "mosaico" | "rilievo" | "nitido";
  width: number;
  nColors: number;
  subject: boolean;
  close: boolean;
  layers: number;
  fit: string;
  colors: string[];
}

// Da foto a linee
export interface TraceRequest {
  image_b64: string;
  mode: "contorno" | "centro";
  width_mm: number;
  threshold?: number;
  invert?: boolean;
  detail?: number;
  source?: "auto" | "logo" | "carta";
}
export interface TraceResult {
  svg: string;
  width_mm: number;
  height_mm: number;
  paths: number;
  length_mm: number;
  threshold: number;
  source?: "logo" | "carta";
  preview_png: string;
}

// Calibrazioni guidate FDM
export type CalibTest = "temperatura" | "flusso" | "pa" | "retrazione" | "incastri" | "supporti" | "interfaccia" | "rapida";
// serie della prova dei supporti (2026-12-13)
export type SupportVariant = "normale" | "fine" | "altro";
// correzioni della prova degli incastri (mm, 0 = misure di serie)
export type JointKey = "pins" | "dovetail" | "inserts";
export type JointFit = Record<JointKey, number>;
// Kit card da montare (POST /api/fdm/kitcard/preview)
export interface KitCardModel {
  id: string;
  title: string;
  desc: string;
  size: number[];
}
export interface KitCardPreview {
  model: string;
  title: string;
  size: number[];
  parts: { n: number; name: string; size: number[] }[];
  steps: string[];
  filename: string;
  stl_b64: string;
}
// Kit card generate (POST /api/fdm/kitcard/custom/preview, 2026-12-09)
export type KitCustomKind = "croce" | "zampe" | "fette";
export interface KitCustomRequest {
  kind: KitCustomKind;
  size: number;
  slices?: number;
  text?: string;
  image_b64?: string;
  model_b64?: string;
  model_name?: string;
  machine_id?: string;
}
export interface KitCustomPreview extends KitCardPreview {
  id: string;
  kind: KitCustomKind;
  notes: string[];
  cards: { filename: string; size: number[]; parts: number[]; stl_b64: string }[];
}
/** Quadro a strati (2026-12-10): immagine divisa in lastre in una base con i LED. */
export interface LayeredRequest {
  image_b64: string;
  layers: number;
  size: number;
  spacing: number;
  background: "tieni" | "togli";
  plates: "stampate" | "plexiglass";
  acrylic_t: number;
  machine_id?: string;
}
export interface LayeredPrint {
  what: "lastre" | "base";
  plates: number[];
  size: number[];
  filename: string;
  stl_b64: string;
}
export interface LayeredPreview {
  id: string;
  dims: {
    plate_w: number;
    plate_h: number;
    plate_t: number;
    base_w: number;
    base_d: number;
    base_h: number;
    channel_w: number;
    spacing: number;
    n: number;
  };
  notes: string[];
  composite_png_b64: string;
  layer_pngs_b64: string[];
  assembled_stl_b64: string;
  prints: LayeredPrint[];
}
export interface CalibValues {
  temperature?: number | null;
  flow_ratio?: number | null;
  pressure_advance?: number | null;
  retraction_length?: number | null;
  /** distanza fra supporto e pezzo trovata con la prova dei supporti (mm) */
  support_top_z?: number | null;
  /** righe dell'interfaccia dei supporti (mm fra le righe, 0 = piena) */
  support_interface_spacing?: number | null;
  /** la stessa, con l'interfaccia in un altro filamento */
  support_interface_spacing_other?: number | null;
  /** marca|tipo del filamento per cui è calibrato il profilo */
  filamento?: string;
  updated?: string;
}
/** Bobina ↔ calibrazioni (GET /api/spools/calibration) */
export interface SpoolCalibRow {
  machine_id: string;
  machine_name: string;
  key: string | null;
  done: number;
  total: number;
  missing: string[];
  same_color: boolean;
  colors: { color: string; name: string }[];
  active: boolean;
  preset: string | null;
}
// Controlli prima di usare una macchina (GET /api/readiness/{id})
export interface ReadinessItem {
  id: string;
  label: string;
  why: string;
  to: string;
  manual: boolean;
  optional: boolean;
  per_filament: boolean;
  status: "done" | "todo" | "na";
  done_on?: string;
  value?: number;
}
export interface Readiness {
  machine_id: string;
  process: string;
  filament: string | null;
  items: ReadinessItem[];
  done: number;
  total: number;
}
export interface CalibInfo {
  machine_id: string;
  filament: string;
  dialect: string;
  profile: CalibValues;
  saved: CalibValues;
  effective: CalibValues;
  joints?: JointFit;
}
export interface CalibRequest {
  machine_id: string;
  test: CalibTest;
  material?: string;
  bowden?: boolean;
  filament_preset?: string;
  variant?: SupportVariant;
  support_filament?: string;
}
export interface CalibSpec {
  test: CalibTest;
  variant?: SupportVariant;
  values?: number[];
  unit: string;
  start?: number;
  end?: number;
  height?: number;
  per_mm?: number;
  seg_h?: number;
  /** calibrazione rapida: fattori del flusso, distanze dei supporti, retrazioni */
  flow?: number[];
  support?: number[];
  retr?: number[];
}

// Stampante trovata nella rete (GET /api/network/discover)
export interface NetworkDevice {
  ip: string;
  kind: "moonraker" | "bambu_lan" | "anycubic_lan" | "prusalink" | "octoprint" | "makera";
  port: number;
  name: string | null;
  brand: string | null;
  model: string | null;
  serial: string | null;
  firmware: string | null;
  mode?: string | null;
  state?: string | null;
  linked: string | null;
  best: string | null;
  candidates: { id: string; name: string }[];
  catalog_query: string | null;
}
export interface NetworkDiscovery {
  devices: NetworkDevice[];
  networks: string[];
  took_ms: number;
}

export interface Z1FileEntry {
  name: string;
  dir: boolean;
  size: number;
  modified: string | null;
}

export interface Z1Transfer {
  phase: "none" | "start" | "upload" | "verify" | "done" | "error";
  path?: string;
  done?: number;
  total?: number;
  error?: string | null;
}

export interface Z1Play {
  phase: "none" | "starting" | "running" | "paused" | "tool" | "finishing" | "completed" | "stopped" | "failed" | "unverified" | "lost";
  path?: string;
  name?: string;
  line?: number;
  percent?: number;
  elapsed?: number;
  state?: string;
  wait_tool?: number | null;
  faults?: string[];
  error?: string | null;
  overdue?: boolean;
  /** true: file mandato da FabCompass, controllato prima di partire */
  checked?: boolean;
}

export interface CncMachineStatus {
  state: string;
  mpos: number[];
  wpos: number[];
  /** feed[2] = override feed (%). */
  feed: number[];
  /** spindle[2] = override mandrino (%). */
  spindle: number[];
  /** [attivo, lunghezza, richiesto]: 0 = sonda cablata, 9999 o >= 999990 = sonda 3D,
   *  -1 = pinza vuota (makera-z1-pendant, verificato sulla Z1). */
  tool: number[] | null;
  /** [0] = avanzamento job (%); null se non in riproduzione. */
  progress: number[] | null;
  model: string | null;
  absolute: boolean;
  /** Motivo del blocco (es. allarme), null se in esecuzione. */
  halt_reason: string | null;
  /** Compensazione utensile attiva ("none" | "length" | ...). */
  compensation: string | null;
  /** Uscite lette dalla macchina (assenti = stato non noto). */
  outputs?: { light?: boolean; vacuum?: boolean; air?: boolean; antistatic?: boolean; fan?: boolean };
}

export interface FacingParams {
  machine_id: string;
  width: number;
  length: number;
  stock_height: number;
  final_height: number;
  tool_dia?: number;
  stepover_pct?: number;
  pass_depth?: number;
  feed?: number;
  plunge_feed?: number;
  rpm?: number;
  safe_z?: number;
}

export interface FacingSummary {
  passes: number;
  pass_depth_mm: number;
  depth_mm: number;
  rows: number;
  stepover_mm: number;
  est_time_min: number;
  reach_x_mm: number;
  reach_y_mm: number;
}

export interface FacingPreview {
  summary: FacingSummary;
  warnings: string[];
  preview: Preview;
}

export interface CrystalParams {
  photo_b64: string;
  machine_id?: string | null;
  block: number[];
  mode: "2d" | "3d";
  width?: number | null;
  pitch: number;
  layers: number;
  layer_gap: number;
  relief: number;
  subject: boolean;
  gamma?: number;
}

export interface CrystalPreview {
  summary: { points: number; layers: number; minutes: number; x: number[] | null; y: number[] | null; depth: number[] | null; notes: string[] };
  front_png_b64: string;
  side_png_b64: string;
  manual_focus_mm?: number;
  laser?: { family: string; verdict: string; inside_ok: boolean; note: string | null };
  blocked?: string[];
}

export interface GalvoState {
  connected: boolean;
  sim: boolean;
  fire: boolean;
  tracing: boolean;
  info: { serial: string; version: number[] } | null;
  job: { phase: string; kind?: string; current?: string; layer?: number; layers?: number; points?: number; done?: number; error?: string };
  lens_mm?: number | null;
  driver?: { present: boolean | null; driver: string | null; ok: boolean | null; name: string | null };
  sim_state?: { light: boolean; jumps: number; fired: number; marked?: number };
}

/** Modalità server e accesso dal telefono (engine routes_server.py). */
export interface ServerStatus {
  supported: boolean;
  enabled: boolean;
  /** la pagina è aperta da un altro dispositivo */
  remote: boolean;
  tailscale: {
    installed: boolean;
    connected: boolean;
    state: string | null;
    serving: boolean;
    url: string | null;
    public: boolean;
    phones: { name: string; os: string; online: boolean }[];
  };
}

export const api = {
  serverStatus: () => http<ServerStatus>("/api/server"),
  serverMode: (on: boolean) =>
    http<ServerStatus>("/api/server/mode", { method: "POST", body: JSON.stringify({ on }) }),
  serverPhone: (on: boolean) =>
    http<ServerStatus>("/api/server/phone", { method: "POST", body: JSON.stringify({ on }) }),
  health: () => http<Health>("/health"),
  updateCheck: () =>
    http<{ current: string; latest: string | null; available: boolean; url: string; error: string | null }>("/api/update"),
  machines: () => http<MachineProfile[]>("/api/machines"),
  // Catalogo stampanti dai preset ufficiali di OrcaSlicer (2026-11-21).
  machineCatalog: () => http<MachineCatalog>("/api/machines/catalog"),
  addCatalogMachine: (vendor: string, preset: string) =>
    http<MachineProfile>("/api/machines/catalog", {
      method: "POST",
      body: JSON.stringify({ vendor, preset }),
    }),
  // CNC o laser Grbl con le misure dell'utente.
  addCustomMachine: (body: Record<string, unknown>) =>
    http<MachineProfile>("/api/machines/custom", { method: "POST", body: JSON.stringify(body) }),
  // Le mie macchine (Profili → «Le tue macchine»)
  myMachines: () => http<{ ids: string[] }>("/api/my-machines"),
  addMyMachine: (machineId: string) =>
    http<{ ids: string[] }>("/api/my-machines", { method: "POST", body: JSON.stringify({ machine_id: machineId }) }),
  removeMyMachine: (machineId: string) =>
    http<{ ids: string[] }>(`/api/my-machines/${encodeURIComponent(machineId)}`, { method: "DELETE" }),
  deleteMachine: (id: string) =>
    http<{ ok: boolean; id: string }>(`/api/machines/${encodeURIComponent(id)}`, { method: "DELETE" }),
  tools: () => http<Tool[]>("/api/tools"),
  materials: () => http<Material[]>("/api/materials"),
  jobs: () => http<Job[]>("/api/cnc/jobs"),
  job: (id: string) => http<Job>(`/api/cnc/jobs/${id}`),

  gcode: async (id: string): Promise<string> => {
    const res = await fetch(`${BASE}/api/cnc/jobs/${id}/gcode`);
    if (!res.ok) throw new Error(await parseError(res));
    return res.text();
  },

  createCncJob: async (
    file: File,
    machineId: string,
    operations: string,
  ): Promise<Job> => {
    const form = new FormData();
    form.append("file", file);
    form.append("machine_id", machineId);
    form.append("operations", operations);
    const res = await fetch(`${BASE}/api/cnc/jobs`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as Job;
  },

  // Percorso guidato: macchina + piano (operazioni con utensile,
  // profondita', passate, avanzamento; materiale; origine) nel form.
  createGuidedJob: async (
    process: "cnc" | "laser",
    file: File,
    machineId: string,
    plan: JobPlan,
  ): Promise<Job> => {
    const form = new FormData();
    form.append("file", file);
    form.append("machine_id", machineId);
    form.append("plan", JSON.stringify(plan));
    const res = await fetch(`${BASE}/api/${process}/jobs`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as Job;
  },

  sendCnc: (machineId: string, jobId: string, dryRun = true) =>
    http<Record<string, unknown>>(
      `/api/cnc/machines/${machineId}/send?job_id=${encodeURIComponent(jobId)}&dry_run=${dryRun}`,
      { method: "POST" },
    ),

  // ---- Stato e comandi macchina (CNC). Base: /api/cnc/machines/{id}. ----
  // GET /status -> stato corrente; POST /pause /resume /stop /clear-alarm
  // /home -> comandi (nessun body); POST /overrides?feed=N&spindle=M.
  cncMachineStatus: (machineId: string) =>
    http<CncMachineStatus>(`/api/cnc/machines/${machineId}/status`),

  cncMachinePause: (machineId: string) =>
    http<Record<string, unknown>>(`/api/cnc/machines/${machineId}/pause`, {
      method: "POST",
    }),

  cncMachineResume: (machineId: string) =>
    http<Record<string, unknown>>(`/api/cnc/machines/${machineId}/resume`, {
      method: "POST",
    }),

  cncMachineStop: (machineId: string) =>
    http<Record<string, unknown>>(`/api/cnc/machines/${machineId}/stop`, {
      method: "POST",
    }),

  cncMachineClearAlarm: (machineId: string) =>
    http<Record<string, unknown>>(
      `/api/cnc/machines/${machineId}/clear-alarm`,
      { method: "POST" },
    ),

  cncMachineHome: (machineId: string) =>
    http<Record<string, unknown>>(`/api/cnc/machines/${machineId}/home`, {
      method: "POST",
    }),

  // Controllo manuale (2026-11-14, spunti dal pendant makera-z1-pendant):
  // jog relativo, vai a (coordinate pezzo), origine pezzo, alzata fresa,
  // luce/aspirazione, pausa/ripresa immediate, ricerca in rete.
  cncMachineJog: (machineId: string, d: { x?: number; y?: number; z?: number; feed: number }) =>
    http<CncMachineStatus>(`/api/cnc/machines/${machineId}/jog`, {
      method: "POST",
      body: JSON.stringify(d),
    }),
  cncMachineGoto: (machineId: string, p: { x?: number; y?: number; z?: number }) =>
    http<CncMachineStatus>(`/api/cnc/machines/${machineId}/goto`, {
      method: "POST",
      body: JSON.stringify(p),
    }),
  cncMachineZero: (machineId: string, p: { x?: number; y?: number; z?: number }) =>
    http<CncMachineStatus>(`/api/cnc/machines/${machineId}/zero`, {
      method: "POST",
      body: JSON.stringify(p),
    }),
  cncMachineSafeZ: (machineId: string) =>
    http<CncMachineStatus>(`/api/cnc/machines/${machineId}/safe-z`, { method: "POST" }),
  cncMachineOutput: (machineId: string, name: "light" | "vacuum" | "air" | "antistatic" | "fan", on: boolean) =>
    http<CncMachineStatus>(`/api/cnc/machines/${machineId}/output`, {
      method: "POST",
      body: JSON.stringify({ name, on }),
    }),
  cncMachineHold: (machineId: string) =>
    http<CncMachineStatus>(`/api/cnc/machines/${machineId}/hold`, { method: "POST" }),
  cncMachineUnhold: (machineId: string) =>
    http<CncMachineStatus>(`/api/cnc/machines/${machineId}/unhold`, { method: "POST" }),
  // Spianatura (2026-11-14): anteprima automatica e lavoro pronto.
  facingPreview: (p: FacingParams) =>
    http<FacingPreview>("/api/cnc/facing/preview", { method: "POST", body: JSON.stringify(p) }),
  // CNC: idee pronte, velocita' e avanzamenti (2026-11-21). Un passo = una
  // fresa = un file (fra un passo e l'altro: cambio fresa + zero Z).
  // pannello CNC con più oggetti (2026-12-07)
  cncSheetPreview: (r: CncSheetRequest) =>
    http<CncSheetResult>("/api/cnc/sheet/preview", { method: "POST", body: JSON.stringify(r) }),
  cncSheetJob: (r: CncSheetRequest) =>
    http<CncSheetResult>("/api/cnc/sheet/job", { method: "POST", body: JSON.stringify(r) }),
  cncIdeaKinds: () => http<{ kinds: CncIdeaKind[] }>("/api/cnc/ideas/kinds"),
  cncIdeaPreview: (r: CncIdeaRequest) =>
    http<CncIdeaResult>("/api/cnc/ideas/preview", { method: "POST", body: JSON.stringify(r) }),
  cncIdeaJob: (r: CncIdeaRequest) =>
    http<CncIdeaResult>("/api/cnc/ideas/job", { method: "POST", body: JSON.stringify(r) }),
  cncFeedMaterials: () => http<{ materials: CncFeedMaterial[] }>("/api/cnc/feeds/materials"),
  cncFeeds: (machineId: string, material: string, toolD: number, flutes = 2, toolType = "endmill") =>
    http<CncFeeds>(
      `/api/cnc/feeds?machine_id=${encodeURIComponent(machineId)}&material=${encodeURIComponent(material)}` +
        `&tool_d=${toolD}&flutes=${flutes}&tool_type=${toolType}`,
    ),

  facingJob: (p: FacingParams) =>
    http<{ job_id: string; summary: FacingSummary }>("/api/cnc/facing/job", {
      method: "POST",
      body: JSON.stringify(p),
    }),

  cncConnection: (machineId: string) =>
    http<{ host: string | null; port: number }>(`/api/cnc/machines/${machineId}/connection`),
  // telecamera integrata Makera Z1: URL diretti (per <img> e download)
  cncCameraUrl: (machineId: string, kind: "stream" | "snapshot") =>
    `${BASE}/api/cnc/machines/${encodeURIComponent(machineId)}/camera/${kind}`,
  // memoria (scheda SD) della Makera Z1: elenco, invio in sottofondo, elimina
  cncFiles: (machineId: string, path = "") =>
    http<{ path: string; entries: Z1FileEntry[] }>(
      `/api/cnc/machines/${encodeURIComponent(machineId)}/files?path=${encodeURIComponent(path)}`,
    ),
  cncFileDelete: (machineId: string, path: string) =>
    http<{ deleted: boolean }>(
      `/api/cnc/machines/${encodeURIComponent(machineId)}/files?path=${encodeURIComponent(path)}`,
      { method: "DELETE" },
    ),
  cncFileUploadJob: (machineId: string, jobId: string, name?: string, air?: boolean, antistatic?: boolean) =>
    http<Z1Transfer>(`/api/cnc/machines/${encodeURIComponent(machineId)}/files/upload-job`, {
      method: "POST",
      body: JSON.stringify({ job_id: jobId, name, air, antistatic }),
    }),
  cncFileUpload: async (machineId: string, file: File): Promise<Z1Transfer> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${BASE}/api/cnc/machines/${encodeURIComponent(machineId)}/files/upload`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as Z1Transfer;
  },
  cncFileTransfer: (machineId: string) =>
    http<Z1Transfer>(`/api/cnc/machines/${encodeURIComponent(machineId)}/files/transfer`),
  cncFilePlay: (machineId: string, path: string) =>
    http<Z1Play>(`/api/cnc/machines/${encodeURIComponent(machineId)}/files/play`, {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
  cncFilePlayState: (machineId: string) => http<Z1Play>(`/api/cnc/machines/${encodeURIComponent(machineId)}/files/play`),
  // lavoro guidato (2026-11-27): LA MACCHINA SI MUOVE
  cncToolChange: (machineId: string, tool: number) =>
    http<CncMachineStatus>(`/api/cnc/machines/${encodeURIComponent(machineId)}/tool-change`, {
      method: "POST",
      body: JSON.stringify({ tool }),
    }),
  cncProbeZ: (machineId: string, maxDepth = 30, feed = 150) =>
    http<CncMachineStatus & { probe_mz?: number }>(`/api/cnc/machines/${encodeURIComponent(machineId)}/probe-z`, {
      method: "POST",
      body: JSON.stringify({ max_depth: maxDepth, feed }),
    }),
  cncAirCut: (jobId: string, lift = 10) =>
    http<Job>(`/api/cnc/jobs/${encodeURIComponent(jobId)}/aircut?lift=${lift}`, { method: "POST" }),
  cncToolConfirm: (machineId: string) =>
    http<CncMachineStatus>(`/api/cnc/machines/${encodeURIComponent(machineId)}/tool-confirm`, { method: "POST" }),
  cncSetConnection: (machineId: string, host: string, port = 2222) =>
    http<{ host: string; port: number }>(`/api/cnc/machines/${machineId}/connection`, {
      method: "POST",
      body: JSON.stringify({ host, port }),
    }),
  discoverPrinters: (wide = false) =>
    http<NetworkDiscovery>(`/api/network/discover?seconds=4${wide ? "&wide=true" : ""}`),
  cncDiscover: (seconds = 3) =>
    http<{ machines: { name: string; host: string; port: number; busy: boolean; state: string | null }[] }>(
      `/api/cnc/discover?seconds=${seconds}`,
    ),

  cncMachineOverrides: (
    machineId: string,
    feed?: number,
    spindle?: number,
  ) => {
    const q = new URLSearchParams();
    if (feed !== undefined) q.set("feed", String(feed));
    if (spindle !== undefined) q.set("spindle", String(spindle));
    const qs = q.toString();
    const path = qs
      ? `/api/cnc/machines/${machineId}/overrides?${qs}`
      : `/api/cnc/machines/${machineId}/overrides`;
    return http<Record<string, unknown>>(path, { method: "POST" });
  },

  // ------------------------------------------------------------------
  // Laser (fase 2): endpoint speculari al CNC con prefisso /api/laser.
  // Attenzione: GET /api/machines restituisce TUTTE le macchine (cnc +
  // laser): il filtro per process e' fatto client-side dalle pagine.
  // ------------------------------------------------------------------
  laserJobs: () => http<Job[]>("/api/laser/jobs"),
  laserJob: (id: string) => http<Job>(`/api/laser/jobs/${id}`),

  laserGcode: async (id: string): Promise<string> => {
    const res = await fetch(`${BASE}/api/laser/jobs/${id}/gcode`);
    if (!res.ok) throw new Error(await parseError(res));
    return res.text();
  },

  // power (%) 0-100: 0 = default macchina (query param omesso), >0 -> ?power=...
  createLaserJob: async (
    file: File,
    machineId: string,
    operations: string,
    power = 0,
  ): Promise<Job> => {
    const form = new FormData();
    form.append("file", file);
    form.append("machine_id", machineId);
    form.append("operations", operations);
    const query = power > 0 ? `?power=${power}` : "";
    const res = await fetch(`${BASE}/api/laser/jobs${query}`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as Job;
  },

  sendLaser: (machineId: string, jobId: string, dryRun = true) =>
    http<Record<string, unknown>>(
      `/api/laser/machines/${machineId}/send?job_id=${encodeURIComponent(jobId)}&dry_run=${dryRun}`,
      { method: "POST" },
    ),

  // Generatore di casse (laser): piattina 2D da misure + job laser.
  // con machineId i pannelli si incastrano sul piano della macchina
  // (anche girati) e, se non ci stanno, si dividono in piu' fogli (sheets)
  // cristallo K9 e laser galvo JCZ via USB (2026-12-06)
  crystalPreview: (p: CrystalParams) =>
    http<CrystalPreview>("/api/laser/crystal/preview", { method: "POST", body: JSON.stringify(p) }),
  crystalPly: async (p: CrystalParams): Promise<Blob> => {
    const res = await fetch(`${BASE}/api/laser/crystal/ply`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(p),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.blob();
  },
  // colori sul metallo con il laser MOPA (2026-12-11)
  metalColorMachines: () => http<MetalColorMachines>("/api/laser/metalcolor/machines"),
  metalColorPalette: (machineId: string, head: string) =>
    http<MetalPalette>(
      `/api/laser/metalcolor/palette?machine_id=${encodeURIComponent(machineId)}&head=${encodeURIComponent(head)}`,
    ),
  metalColorSave: (machineId: string, head: string, grid: MetalGrid | null, colors: MetalColor[]) =>
    http<MetalPalette>("/api/laser/metalcolor/palette", {
      method: "PUT",
      body: JSON.stringify({ machine_id: machineId, head, grid, colors }),
    }),
  metalColorGrid: (machineId: string, head: string, grid: MetalGrid) =>
    http<MetalGridResult>("/api/laser/metalcolor/grid", {
      method: "POST",
      body: JSON.stringify({ machine_id: machineId, head, grid }),
    }),
  // laser a diodo: lavoro G-code (griglia, immagine o prova del fuoco)
  metalColorJob: (body: MetalWork) => http<Job>("/api/laser/metalcolor/job", { method: "POST", body: JSON.stringify(body) }),
  focusZip: async (body: MetalWork): Promise<Blob> => {
    const res = await fetch(`${BASE}/api/laser/metalcolor/focus.zip`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.blob();
  },
  // B4: verifica della lente e invio diretto
  metalLensSquare: (machineId: string) =>
    http<GalvoState>("/api/laser/metalcolor/lens/square", { method: "POST", body: JSON.stringify({ machine_id: machineId }) }),
  metalLensCheck: (machineId: string, measured: number) =>
    http<{ ok: boolean; diff: number; lens_mm: number; suggest: number | null; state: GalvoState }>(
      "/api/laser/metalcolor/lens/check",
      { method: "POST", body: JSON.stringify({ machine_id: machineId, measured }) },
    ),
  metalLensUse: (machineId: string, lensMm: number) =>
    http<GalvoState>("/api/laser/metalcolor/lens/use", {
      method: "POST",
      body: JSON.stringify({ machine_id: machineId, lens_mm: lensMm }),
    }),
  metalGalvoFrame: (body: MetalWork) =>
    http<GalvoState & { bounds: number[] }>("/api/laser/metalcolor/galvo/frame", { method: "POST", body: JSON.stringify(body) }),
  metalGalvoStart: (body: MetalWork & { confirmations: string[]; sim: boolean }) =>
    http<GalvoState>("/api/laser/metalcolor/galvo/start", { method: "POST", body: JSON.stringify(body) }),
  // foto incisa sul galvo a fibra (B4), 2026-12-16
  galvoPhotoInfo: () => http<GalvoPhotoInfo>("/api/laser/galvophoto/info"),
  galvoPhotoPreview: (body: MetalWork) =>
    http<GalvoPhotoPreview>("/api/laser/galvophoto/preview", { method: "POST", body: JSON.stringify(body) }),
  metalColorPreview: (body: MetalImageRequest) =>
    http<MetalImageResult>("/api/laser/metalcolor/preview", { method: "POST", body: JSON.stringify(body) }),
  metalColorZip: async (what: "grid" | "image", body: object): Promise<Blob> => {
    const res = await fetch(`${BASE}/api/laser/metalcolor/${what}.zip`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.blob();
  },
  // xTool D1 / D1 Pro in rete (2026-12-11)
  xtoolInfo: (machineId: string) => http<{ host: string | null }>(`/api/laser/xtool/${encodeURIComponent(machineId)}`),
  xtoolHost: (machineId: string, host: string) =>
    http<{ host: string; ok: boolean; type: string | null; detail: string | null }>(
      `/api/laser/xtool/${encodeURIComponent(machineId)}/host`,
      { method: "POST", body: JSON.stringify({ host }) },
    ),
  // Laser e CNC Grbl via USB (2026-12-12)
  grblPorts: () => http<{ ports: GrblPort[] }>("/api/grbl/ports"),
  grblInfo: (machineId: string) => http<GrblInfo>(`/api/grbl/${encodeURIComponent(machineId)}`),
  grblConnect: (machineId: string, port: string, baud = 115200) =>
    http<GrblRead>(`/api/grbl/${encodeURIComponent(machineId)}/connect`, { method: "POST", body: JSON.stringify({ port, baud }) }),
  grblProbe: (machineId: string) => http<GrblRead>(`/api/grbl/${encodeURIComponent(machineId)}/probe`, { method: "POST" }),
  grblSetting: (machineId: string, key: number, value: number) =>
    http<GrblRead>(`/api/grbl/${encodeURIComponent(machineId)}/setting`, { method: "POST", body: JSON.stringify({ key, value }) }),
  grblAdopt: (machineId: string, patch: Record<string, Record<string, number>>) =>
    http<{ tweaks: GrblTweaks; last: GrblRead | null }>(`/api/grbl/${encodeURIComponent(machineId)}/adopt`, {
      method: "POST",
      body: JSON.stringify({ patch }),
    }),
  grblClearTweaks: (machineId: string) =>
    http<{ tweaks: GrblTweaks; last: GrblRead | null }>(`/api/grbl/${encodeURIComponent(machineId)}/tweaks`, { method: "DELETE" }),
  // «Com'è andata?» (2026-12-12)
  outcomeAdd: (body: { process: string; machine_id: string; rating: OutcomeRating; note?: string; job_id?: string; what?: string }) =>
    http<Outcome>("/api/outcomes", { method: "POST", body: JSON.stringify(body) }),
  outcomeList: (machineId?: string) =>
    http<{ items: Outcome[]; summary: Record<OutcomeRating, number> }>(
      `/api/outcomes${machineId ? `?machine_id=${encodeURIComponent(machineId)}` : ""}`,
    ),
  galvoState: (machineId: string) => http<GalvoState>(`/api/galvo/${machineId}/state`),
  galvoConnect: (machineId: string, sim: boolean) =>
    http<GalvoState>(`/api/galvo/${machineId}/connect`, { method: "POST", body: JSON.stringify({ sim }) }),
  galvoDisconnect: (machineId: string) => http<GalvoState>(`/api/galvo/${machineId}/disconnect`, { method: "POST" }),
  galvoFrame: (machineId: string, r: { x0: number; y0: number; x1: number; y1: number; seconds?: number }) =>
    http<GalvoState>(`/api/galvo/${machineId}/frame`, { method: "POST", body: JSON.stringify(r) }),
  galvoStop: (machineId: string) => http<GalvoState>(`/api/galvo/${machineId}/stop`, { method: "POST" }),
  galvoCrystalStart: (machineId: string, p: CrystalParams & { dwell_us: number; power: number; freq_khz: number; confirmations: string[]; sim: boolean }) =>
    http<GalvoState>(`/api/galvo/${machineId}/crystal/start`, { method: "POST", body: JSON.stringify(p) }),
  laserBox: (p: BoxParams, machineId?: string) =>
    http<BoxFlatPreview>("/api/laser/box", {
      method: "POST",
      body: JSON.stringify({ ...p, dividers_horiz: p.dividers_horiz ?? 0, machine_id: machineId || null }),
    }),

  // Laser: idee, foto, griglia di prova, copie/incastro, prova del riquadro (2026-11-21)
  // lo stesso lavoro come SVG per Bambu Suite / MakerWorld (2026-11-27)
  laserIdeaSvg: async (r: LaserIdeaRequest): Promise<Blob> => {
    const res = await fetch(`${BASE}/api/laser/ideas/svg`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(r),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.blob();
  },
  // foglio laser con più oggetti (2026-12-07)
  laserSheetBlob: (data: string) =>
    http<{ id: string }>("/api/laser/sheet/blob", { method: "POST", body: JSON.stringify({ data }) }),
  laserSheetPreview: (r: LaserSheetRequest) =>
    http<LaserSheetPreview>("/api/laser/sheet/preview", { method: "POST", body: JSON.stringify(r) }),
  laserSheetJob: (r: LaserSheetRequest, sheet: number) =>
    http<Job>("/api/laser/sheet/job", { method: "POST", body: JSON.stringify({ ...r, sheet }) }),
  laserIdeaKinds: () => http<{ kinds: RetroKind[] }>("/api/laser/ideas/kinds"),
  laserPresets: (machineId: string) =>
    http<{ materials: LaserPreset[]; s_max?: number | null }>(`/api/laser/presets?machine_id=${encodeURIComponent(machineId)}`),
  laserIdeaPreview: (r: LaserIdeaRequest) =>
    http<LaserIdeaPreview>("/api/laser/ideas/preview", { method: "POST", body: JSON.stringify(r) }),
  laserIdeaJob: (r: LaserIdeaRequest) =>
    http<Job>("/api/laser/ideas/job", { method: "POST", body: JSON.stringify(r) }),
  laserFrame: (jobId: string, machineId: string, mode: "spento" | "luce", dryRun: boolean) =>
    http<{ gcode: string; dry_run?: boolean }>(
      `/api/laser/jobs/${jobId}/frame?machine_id=${encodeURIComponent(machineId)}&mode=${mode}&dry_run=${dryRun}`,
      { method: "POST" },
    ),
  laserBoxJob: (p: BoxParams, machineId: string) =>
    http<{ job_id: string; job_ids?: string[] }>("/api/laser/box/job", {
      method: "POST",
      body: JSON.stringify({ ...p, dividers_horiz: p.dividers_horiz ?? 0, machine_id: machineId }),
    }),

  // ------------------------------------------------------------------
  // Basette PCB (CNC, 2026-11-07): generatore 2D in codice (engine
  // pcbgen): basetta rettangolare 20..300 mm con angoli arrotondati +
  // fori (drill, Y verso l'alto) + tracce in incisione (SVG utente in
  // mm o test pattern, solo senza trace_svg). Anteprima = POST
   // /api/cnc/pcb (200 {svg,
  // width_mm, height_mm, filename, holes, traces, warnings} (422 col
  // motivo: misure/raggio/diametro fuori range, foro vicino al bordo o
  // sovrapposto, SVG non leggibile, traccia fuori dai limiti); job =
  // job CNC reale {job_id} col pipeline esistente (profile sul
  // contorno, drill sui fori, engrave_2d sulle tracce).
  // ------------------------------------------------------------------
  pcbPreview: (p: PcbParams) =>
    http<PcbPreviewResponse>("/api/cnc/pcb", {
      method: "POST",
      body: JSON.stringify(p),
    }),

  pcbJob: (p: PcbParams, machineId?: string) =>
    http<{ job_id: string }>("/api/cnc/pcb/job", {
      method: "POST",
      body: JSON.stringify(machineId ? { ...p, machine_id: machineId } : p),
    }),

  // Import da file KiCad (2026-11-08): POST /api/cnc/pcb/kicad in
  // multipart (campo "file" = .kicad_pcb + campo opzionale "layer"
  // F.Cu|B.Cu, default "F.Cu"): 200 {params, preview} con params pronto
  // per il job (misure/fori/raggio/diametro dal file, tracce dal layer,
  // test_pattern false) e preview con la stessa forma di
  // PcbPreviewResponse (warnings di import inclusi: pad esclusi, zone,
  // drill obround). 422 col motivo in {detail} (estensione, layer, file
  // >5 MB, encoding, versione file, contorno non rettangolare, raggi non
  // uniformi, fori, misure o tracce fuori limiti): parseError lo
  // restituisce come messaggio dell'Error, mostrato in UI.
  pcbGerber: async (copper: File, outline: File | null, drill: File | null, toolD: number, side: string) => {
    const form = new FormData();
    form.append("copper", copper);
    if (outline) form.append("outline", outline);
    if (drill) form.append("drill", drill);
    form.append("tool_d", String(toolD));
    form.append("side", side);
    const res = await fetch(`${BASE}/api/cnc/pcb/gerber`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as Awaited<ReturnType<typeof api.pcbKiCad>>;
  },
  pcbKiCad: async (
    file: File,
    layer?: string,
  ): Promise<{ params: PcbParams; preview: PcbPreviewResponse }> => {
    const form = new FormData();
    form.append("file", file);
    if (layer) form.append("layer", layer);
    const res = await fetch(`${BASE}/api/cnc/pcb/kicad`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as { params: PcbParams; preview: PcbPreviewResponse };
  },

  // ------------------------------------------------------------------
  // FDM (fase 3): endpoint speculari al laser con prefisso /api/fdm.
  // POST /api/fdm/jobs risponde 202 con job status "draft": un worker in
  // background lo porta a "ready" (gcode_path) oppure "error" (job.error:
  // OrcaSlicer assente/fallito, multi-plate, timeout slicing 600 s).
  // La preview NON e' nel body del job: GET /api/fdm/jobs/{id}/preview.
  // Supporti (2026-10-31): query ?supports=on|off|auto e
  // ?support_type=normal|tree (solo se supports=on); l'engine persiste
  // la scelta sullo job in "process_overrides".
  // ------------------------------------------------------------------
  // File OpenSCAD con le misure modificabili (2026-11-29)
  scadParse: async (file: File): Promise<ScadInfo> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${BASE}/api/scad/parse`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as ScadInfo;
  },
  scadRender: async (id: string, values: Record<string, string | number | boolean>): Promise<{ blob: Blob; seconds: number }> => {
    const res = await fetch(`${BASE}/api/scad/${encodeURIComponent(id)}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values }),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return { blob: await res.blob(), seconds: Number(res.headers.get("x-render-seconds") || 0) };
  },
  // Claude Code dentro FabCompass: chat «Descrivi il pezzo» (2026-11-29)
  setup: () => http<SetupStatus>("/api/setup"),
  claudeStatus: () =>
    http<{ claude: string | null; platform: string; bash: string | null; logged_in: boolean; ai?: AiSettings; openscad: string | null; openscad_url: string; folder: string; workspace: boolean }>(
      "/api/claude/status",
    ),
  // la stessa chat con un'IA locale: Ollama, LM Studio, vLLM… (2026-12-15)
  aiSettings: () => http<AiSettings>("/api/ai/settings"),
  setAiSettings: (v: { provider?: "claude" | "local"; url?: string; model?: string; api_key?: string }) =>
    http<AiSettings>("/api/ai/settings", { method: "POST", body: JSON.stringify(v) }),
  aiTest: () =>
    http<{ ok: boolean; step: "server" | "model" | "chat"; models: string[]; error: string | null; reply?: string; seconds: number | null }>(
      "/api/ai/test",
      { method: "POST" },
    ),
  aiModels: (url: string) =>
    http<{ ok: boolean; models: string[]; error: string | null }>(`/api/ai/models?url=${encodeURIComponent(url)}`),
  claudeLogin: () => http<{ ok: boolean }>("/api/claude/login", { method: "POST" }),
  claudeAsk: (prompt: string, session: string | null, machineIds: string[], area: ClaudeArea = "fdm") =>
    http<ClaudeRun>("/api/claude/ask", {
      method: "POST",
      body: JSON.stringify({ prompt, session, machine_ids: machineIds, ui_url: window.location.origin, area }),
    }),
  claudeRun: (id: string) => http<ClaudeRun>(`/api/claude/runs/${encodeURIComponent(id)}`),
  claudeStop: (id: string) => http<ClaudeRun>(`/api/claude/runs/${encodeURIComponent(id)}/stop`, { method: "POST" }),
  claudeFileUrl: (path: string, area: ClaudeArea = "fdm") =>
    `${BASE}/api/claude/file?path=${encodeURIComponent(path)}&area=${area}`,
  // «Disegna un pezzo con Claude Code» (2026-11-29)
  claudeWorkspace: () =>
    http<{ folder: string; exists: boolean; openscad: string | null; openscad_url: string }>("/api/claude/workspace"),
  claudeWorkspaceCreate: (machineIds: string[], material: string, uiUrl: string) =>
    http<{ path: string; file: string; backup: string | null; openscad: string | null }>("/api/claude/workspace", {
      method: "POST",
      body: JSON.stringify({ machine_ids: machineIds, material, ui_url: uiUrl }),
    }),
  claudeWorkspaceOpen: () => http<{ folder: string }>("/api/claude/workspace/open", { method: "POST" }),
  fdmJobs: () => http<FdmJob[]>("/api/fdm/jobs"),
  fdmJob: (id: string) => http<FdmJob>(`/api/fdm/jobs/${id}`),
  // Le stampe preparate sono salvate su disco dal motore (restano dopo un
  // riavvio): si possono riaprire o togliere dall'elenco.
  deleteFdmJob: (id: string) => http<{ deleted: string }>(`/api/fdm/jobs/${id}`, { method: "DELETE" }),

  fdmPreview: (id: string) => http<Preview>(`/api/fdm/jobs/${id}/preview`),

  fdmGcode: async (id: string): Promise<string> => {
    const res = await fetch(`${BASE}/api/fdm/jobs/${id}/gcode`);
    if (!res.ok) throw new Error(await parseError(res));
    return res.text();
  },

  // Invio Grbl con controllo (laser e CNC via USB)
  grblStream: (machineId: string) => http<{ stream: GrblStream | null }>(`/api/grbl/${encodeURIComponent(machineId)}/stream`),
  grblControl: (machineId: string, cmd: string) =>
    http<{ stream: GrblStream }>(`/api/grbl/${encodeURIComponent(machineId)}/control`, {
      method: "POST",
      body: JSON.stringify({ cmd }),
    }),

  // Coda di stampa
  queue: () => http<{ queues: Record<string, QueueItem[]> }>("/api/queue"),
  queueAdd: (jobId: string) =>
    http<{ queues: Record<string, QueueItem[]> }>("/api/queue", { method: "POST", body: JSON.stringify({ job_id: jobId }) }),
  queueRemove: (jobId: string) => http<{ queues: Record<string, QueueItem[]> }>(`/api/queue/${encodeURIComponent(jobId)}`, { method: "DELETE" }),
  queueMove: (machineId: string, jobId: string, delta: number) =>
    http<{ queues: Record<string, QueueItem[]> }>(
      `/api/queue/${encodeURIComponent(machineId)}/move?job_id=${encodeURIComponent(jobId)}&delta=${delta}`,
      { method: "POST" },
    ),
  queueNext: (machineId: string, body: { job_id?: string; mapping?: (number | null)[] } = {}) =>
    http<{ started: string }>(`/api/queue/${encodeURIComponent(machineId)}/next`, { method: "POST", body: JSON.stringify(body) }),
  overview: () => http<Overview>("/api/overview"),

  // Avvisi e notifiche
  notify: () => http<NotifyInfo>("/api/notify"),
  notifySubscribe: (sub: { endpoint: string; keys: { p256dh: string; auth: string }; lang: string }) =>
    http<{ id: string }>("/api/notify/devices", { method: "POST", body: JSON.stringify(sub) }),
  notifyRemove: (id: string) => http<NotifyInfo>(`/api/notify/devices/${encodeURIComponent(id)}`, { method: "DELETE" }),
  notifyTest: (id: string) => http<{ error: string | null }>(`/api/notify/devices/${encodeURIComponent(id)}/test`, { method: "POST" }),
  notifyKind: (kind: string, on: boolean) => http<NotifyInfo>("/api/notify/kinds", { method: "POST", body: JSON.stringify({ kind, on }) }),
  notifyWatch: (id: string, on: boolean, pause: boolean) =>
    http<NotifyInfo>(`/api/notify/watch/${encodeURIComponent(id)}`, { method: "POST", body: JSON.stringify({ on, pause }) }),
  notifyClear: () => http<NotifyInfo>("/api/notify/events", { method: "DELETE" }),

  // Controllo errori con la fotocamera
  watch: (machineId: string) => http<WatchInfo>(`/api/printers/${encodeURIComponent(machineId)}/watch`),
  watchDownload: () => http<WatchInfo["model"]>("/api/watch/model/download", { method: "POST" }),
  watchStart: (machineId: string, interval: number, autoPause: boolean) =>
    http<{ watch: WatchInfo["watch"] }>(`/api/printers/${encodeURIComponent(machineId)}/watch/start`, {
      method: "POST",
      body: JSON.stringify({ interval, auto_pause: autoPause }),
    }),
  watchStop: (machineId: string) =>
    http<{ watch: WatchInfo["watch"] }>(`/api/printers/${encodeURIComponent(machineId)}/watch/stop`, { method: "POST" }),

  // Timelapse delle stampe
  timelapse: (machineId: string) => http<TimelapseInfo>(`/api/printers/${encodeURIComponent(machineId)}/timelapse`),
  timelapseStart: (machineId: string, interval: number) =>
    http<{ recording: TimelapseInfo["recording"] }>(`/api/printers/${encodeURIComponent(machineId)}/timelapse/start`, {
      method: "POST",
      body: JSON.stringify({ interval }),
    }),
  timelapseStop: (machineId: string) =>
    http<{ recording: TimelapseInfo["recording"] }>(`/api/printers/${encodeURIComponent(machineId)}/timelapse/stop`, {
      method: "POST",
    }),
  timelapseDelete: (name: string) => http<{ ok: boolean }>(`/api/timelapse/${encodeURIComponent(name)}`, { method: "DELETE" }),

  // Rullo rotativo laser
  laserRotary: (jobId: string, body: { mode: string; mm_per_rotation: number; diameter: number; object_diameter?: number }) =>
    http<{ job_id: string; notes: string[]; scale: number }>(`/api/laser/jobs/${encodeURIComponent(jobId)}/rotary`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  laserOffset: (jobId: string, dx: number, dy: number) =>
    http<{ job_id: string }>(`/api/laser/jobs/${encodeURIComponent(jobId)}/offset`, {
      method: "POST",
      body: JSON.stringify({ dx, dy }),
    }),
  laserRotaryTurn: (machineId: string, mmPerRotation: number, dryRun: boolean) =>
    http<Record<string, unknown>>("/api/laser/rotary/turn", {
      method: "POST",
      body: JSON.stringify({ machine_id: machineId, mm_per_rotation: mmPerRotation, dry_run: dryRun }),
    }),

  // Incastro dei pezzi di un disegno (laser e CNC)
  nestDrawing: async (file: File, sheetW: number, sheetH: number, spacing: number, rotate: boolean): Promise<NestResult> => {
    const form = new FormData();
    form.append("file", file);
    form.append("sheet_w", String(sheetW));
    form.append("sheet_h", String(sheetH));
    form.append("spacing", String(spacing));
    form.append("rotate", String(rotate));
    const res = await fetch(`${BASE}/api/nest`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as NestResult;
  },

  // Quarto asse CNC
  cncWrap: (jobId: string, diameter: number) =>
    http<{ job_id: string; notes: string[]; degrees: number }>(`/api/cnc/jobs/${encodeURIComponent(jobId)}/wrap`, {
      method: "POST",
      body: JSON.stringify({ diameter }),
    }),

  // Simulazione del pezzo finito CNC
  cncSimulate: (body: { steps: { job_id: string; tool_d?: number; angle?: number }[]; thickness?: number }) =>
    http<SimResult>("/api/cnc/simulate", { method: "POST", body: JSON.stringify(body) }),

  // Mappa del piano CNC
  cncAutolevel: (machineId: string) =>
    http<HeightMapInfo>(`/api/cnc/machines/${encodeURIComponent(machineId)}/autolevel`),
  cncAutolevelProbe: (machineId: string, body: { width: number; height: number; nx: number; ny: number }) =>
    http<HeightMapInfo>(`/api/cnc/machines/${encodeURIComponent(machineId)}/autolevel`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  cncJobAutolevel: (jobId: string) =>
    http<{ job_id: string; moves: number }>(`/api/cnc/jobs/${encodeURIComponent(jobId)}/autolevel`, { method: "POST" }),

  // Modello piu' grande del piatto: controllo e divisione in pezzi
  fdmSplitCheck: async (file: File, machineId: string, scale = 1): Promise<SplitCheck> => {
    const form = new FormData();
    form.append("file", file);
    form.append("machine_id", machineId);
    form.append("scale", String(scale));
    const res = await fetch(`${BASE}/api/fdm/split/check`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as SplitCheck;
  },
  fdmSplit: async (file: File, machineId: string, scale = 1, joint = "pins"): Promise<SplitResult> => {
    const form = new FormData();
    form.append("file", file);
    form.append("machine_id", machineId);
    form.append("scale", String(scale));
    form.append("joint", joint);
    const res = await fetch(`${BASE}/api/fdm/split`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as SplitResult;
  },

  // Un colore per pezzo (2026-12-09): un .3mf a colori o piu' STL (uno per colore)
  colorsplitPreview: async (files: File[], machineId: string, scale = 1): Promise<ColorSplitPreview> => {
    const form = new FormData();
    for (const f of files) form.append("files", f);
    form.append("machine_id", machineId);
    form.append("scale", String(scale));
    const res = await fetch(`${BASE}/api/fdm/colorsplit/preview`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as ColorSplitPreview;
  },
  colorsplitSample: async (): Promise<File> => {
    const res = await fetch(`${BASE}/api/fdm/colorsplit/sample`);
    if (!res.ok) throw new Error(await parseError(res));
    return new File([await res.blob()], "targhetta_3_colori.3mf", { type: "model/3mf" });
  },
  colorsplitJob: (
    id: string,
    ext: number,
    plate: number,
    machineId: string,
    filamentPreset?: string,
    mode: "colore" | ColorSplitMode = "colore",
  ) =>
    http<FdmJob>("/api/fdm/colorsplit/job", {
      method: "POST",
      body: JSON.stringify({ id, ext, plate, mode, machine_id: machineId, filament_preset: filamentPreset }),
    }),

  // Mattoncini da una foto (2026-12-09): istruzioni strato per strato e piatti per colore
  brickartPreview: async (file: File, machineId: string, o: BrickArtOptions): Promise<BrickArtPreview> => {
    const form = new FormData();
    form.append("file", file);
    form.append("machine_id", machineId);
    form.append("mode", o.mode);
    form.append("width", String(o.width));
    form.append("n_colors", String(o.nColors));
    form.append("subject", String(o.subject));
    form.append("close", String(o.close));
    form.append("layers", String(o.layers));
    form.append("fit", o.fit);
    form.append("colors", o.colors.join(","));
    const res = await fetch(`${BASE}/api/fdm/brickart/preview`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as BrickArtPreview;
  },
  brickartPlateUrl: (id: string, color: number, plate: number) =>
    `${BASE}/api/fdm/brickart/${encodeURIComponent(id)}/plate/${color}/${plate}`,
  brickartJob: (id: string, color: number, plate: number, machineId: string, filamentPreset?: string) =>
    http<FdmJob>("/api/fdm/brickart/job", {
      method: "POST",
      body: JSON.stringify({ id, color, plate, machine_id: machineId, filament_preset: filamentPreset }),
    }),

  brickartTileUrl: (id: string, n: number) => `${BASE}/api/fdm/brickart/${encodeURIComponent(id)}/tile/${n}`,
  brickartTileJob: (id: string, n: number, machineId: string, filamentPreset?: string) =>
    http<FdmJob>("/api/fdm/brickart/tile_job", {
      method: "POST",
      body: JSON.stringify({ id, n, machine_id: machineId, filament_preset: filamentPreset }),
    }),

  // Modello ingrandito o rimpicciolito (STL), da stampare intero (2026-12-07)
  fdmScale: async (file: File, scale: number): Promise<File> => {
    const form = new FormData();
    form.append("file", file);
    form.append("scale", String(scale));
    const res = await fetch(`${BASE}/api/fdm/scale`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    const project = /\.3mf$/i.test(file.name);
    const name =
      /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? (project ? "modello.3mf" : "modello.stl");
    return new File([await res.blob()], name, { type: project ? "model/3mf" : "model/stl" });
  },

  // Per quale stampante era preparato un progetto .3mf (null se non lo dice)
  // Progetto su più stampanti: i piatti del file e un lavoro per piatto
  projectOpen: async (file: File): Promise<OpenProject> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${BASE}/api/fdm/project/open`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as OpenProject;
  },
  projectJob: (body: {
    file_id: string;
    name: string;
    plate: number;
    machine_id: string;
    filament_preset?: string;
    supports?: SupportsMode;
    support_type?: SupportType;
    one_color?: boolean;
  }) => http<FdmJob>("/api/fdm/project/job", { method: "POST", body: JSON.stringify(body) }),

  fdmProjectInfo: async (file: File): Promise<{ printer: string | null; machine_id: string | null; process_preset?: string; plates?: number }> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${BASE}/api/fdm/project-info`, { method: "POST", body: form });
    if (!res.ok) return { printer: null, machine_id: null };
    return await res.json();
  },

  createFdmJob: async (
    file: File,
    machineId: string,
    supports?: SupportsMode,
    supportType?: SupportType,
    presets?: { process?: string; filament?: string },
    mix?: MixSpec | null,
    supportFilament?: string,
  ): Promise<FdmJob> => {
    const form = new FormData();
    form.append("file", file);
    form.append("machine_id", machineId);
    // colori misti / sfumatura (OrcaSlicer 2.5): il motore fa il 3MF
    if (mix) form.append("mix", JSON.stringify(mix));
    // ?supports=... e ?support_type=... (questo solo se supports=on);
    // ?process_preset / ?filament_preset: profili ufficiali scelti.
    const params = new URLSearchParams();
    if (supports) {
      params.set("supports", supports);
      if (supports === "on" && supportType) params.set("support_type", supportType);
    }
    if (presets?.process) params.set("process_preset", presets.process);
    if (presets?.filament) params.set("filament_preset", presets.filament);
    // supporto in un altro filamento (solo con supports=on)
    if (supports === "on" && supportFilament) params.set("support_filament", supportFilament);
    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${BASE}/api/fdm/jobs${query}`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as FdmJob;
  },

  // Colori misti (OrcaSlicer 2.5): possibili su questa stampante?
  fdmMixing: (machineId: string) => http<MixInfo>(`/api/fdm/mixing?machine_id=${encodeURIComponent(machineId)}`),
  // Dove spurgare al cambio colore (scelta salvata per stampante)
  // Cose che la stampante fa prima di stampare (livellamento, flusso,
  // vibrazioni): scelte salvate per stampante, passate all'avvio.
  fdmPrestart: (machineId: string) =>
    http<PrestartInfo>(`/api/fdm/machines/${encodeURIComponent(machineId)}/prestart`),
  setFdmPrestart: (machineId: string, values: Record<string, boolean>) =>
    http<PrestartInfo>(`/api/fdm/machines/${encodeURIComponent(machineId)}/prestart`, {
      method: "POST",
      body: JSON.stringify({ values }),
    }),
  fdmPurge: (machineId: string) =>
    http<{ mode: PurgeMode }>(`/api/fdm/machines/${encodeURIComponent(machineId)}/purge`),
  setFdmPurge: (machineId: string, mode: PurgeMode) =>
    http<{ mode: PurgeMode }>(`/api/fdm/machines/${encodeURIComponent(machineId)}/purge`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),
  fdmMixPreview: (mix: MixSpec) =>
    http<Record<string, string>>("/api/fdm/mixing/preview", { method: "POST", body: JSON.stringify({ mix }) }),

  // Profili ufficiali OrcaSlicer selezionabili per la stampante.
  fdmPresets: (machineId: string) =>
    http<{
      available: boolean;
      process: string[];
      filament: string[];
      default_process: string | null;
      default_filament: string | null;
      detail?: string;
    }>(`/api/fdm/machines/${encodeURIComponent(machineId)}/presets`),

  // Da foto o disegno a linee (laser e CNC)
  traceImage: (body: TraceRequest) =>
    http<TraceResult>("/api/trace", { method: "POST", body: JSON.stringify(body) }),

  // Calibrazioni guidate (2026-11-21)
  // controlli prima di usare la macchina (2026-12-13)
  readiness: (machineId: string, filament?: string) =>
    http<Readiness>(
      `/api/readiness/${encodeURIComponent(machineId)}${filament ? `?filament_preset=${encodeURIComponent(filament)}` : ""}`,
    ),
  readinessMark: (machineId: string, item: string, done: boolean) =>
    http<Readiness>(`/api/readiness/${encodeURIComponent(machineId)}/${encodeURIComponent(item)}`, {
      method: "POST",
      body: JSON.stringify({ done }),
    }),
  calibInfo: (machineId: string, filament?: string) =>
    http<CalibInfo>(
      `/api/fdm/calibration/${encodeURIComponent(machineId)}${filament ? `?filament_preset=${encodeURIComponent(filament)}` : ""}`,
    ),
  calibSpec: (body: CalibRequest) =>
    http<CalibSpec>("/api/fdm/calibration/spec", { method: "POST", body: JSON.stringify(body) }),
  kitcardModels: () => http<KitCardModel[]>("/api/fdm/kitcard/models"),
  kitcardCustomPreview: (body: KitCustomRequest) =>
    http<KitCustomPreview>("/api/fdm/kitcard/custom/preview", { method: "POST", body: JSON.stringify(body) }),
  kitcardCustomJob: (id: string, card: number, machineId: string, filamentPreset?: string,
                     colors?: Record<string, string>) =>
    http<FdmJob>("/api/fdm/kitcard/custom/job", {
      method: "POST",
      body: JSON.stringify({ id, card, machine_id: machineId, filament_preset: filamentPreset, colors }),
    }),
  layeredPreview: (body: LayeredRequest) =>
    http<LayeredPreview>("/api/fdm/layered/preview", { method: "POST", body: JSON.stringify(body) }),
  layeredJob: (id: string, index: number, machineId: string, filamentPreset?: string) =>
    http<FdmJob>("/api/fdm/layered/job", {
      method: "POST",
      body: JSON.stringify({ id, index, machine_id: machineId, filament_preset: filamentPreset }),
    }),
  kitcardPreview: (model: string, scale: number) =>
    http<KitCardPreview>("/api/fdm/kitcard/preview", { method: "POST", body: JSON.stringify({ model, scale }) }),
  kitcardJob: (model: string, scale: number, machineId: string, filamentPreset?: string,
               colors?: Record<string, string>) =>
    http<FdmJob>("/api/fdm/kitcard/job", {
      method: "POST",
      body: JSON.stringify({ model, scale, machine_id: machineId, filament_preset: filamentPreset, colors }),
    }),
  calibJob: (body: CalibRequest) =>
    http<FdmJob>("/api/fdm/calibration/job", { method: "POST", body: JSON.stringify(body) }),
  calibSave: (body: CalibRequest & { choice: number }) =>
    http<{ saved: CalibValues; value: CalibValues }>("/api/fdm/calibration/save", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  // calibrazione rapida: i tre valori del piatto insieme (indice da 0)
  calibSaveRapid: (body: Omit<CalibRequest, "test"> & { flusso: number | null; supporti: number | null; retrazione: number | null }) =>
    http<{ saved: CalibValues; value: CalibValues }>("/api/fdm/calibration/save-rapida", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  // dopo il salvataggio: di che filamento si tratta (marca, tipo, colore)
  calibLink: (body: { machine_id: string; test: string; vendor: string; material: string; color?: string; color_name?: string; filament_preset?: string }) =>
    http<{ filament: string; linked: { key: string } }>("/api/fdm/calibration/link", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  calibApply: (machineId: string, key: string) =>
    http<{ preset: string }>("/api/fdm/calibration/apply", {
      method: "POST",
      body: JSON.stringify({ machine_id: machineId, key }),
    }),
  spoolsCalibration: () =>
    http<{ machines: { id: string; name: string }[]; spools: Record<string, SpoolCalibRow[]> }>("/api/spools/calibration"),
  // risposta per incastro: 1 = troppo stretto, 0 = giusto, -1 = troppo largo
  calibJoints: (machineId: string, answers: Partial<Record<JointKey, -1 | 0 | 1>>) =>
    http<{ machine_id: string; joints: JointFit }>("/api/fdm/calibration/joints", {
      method: "POST",
      body: JSON.stringify({ machine_id: machineId, answers }),
    }),
  calibJointsReset: (machineId: string) =>
    http<{ ok: boolean; joints: JointFit }>(`/api/fdm/calibration/${encodeURIComponent(machineId)}/joints`, {
      method: "DELETE",
    }),
  calibReset: (machineId: string, filament?: string) =>
    http<{ ok: boolean }>(
      `/api/fdm/calibration/${encodeURIComponent(machineId)}${filament ? `?filament_preset=${encodeURIComponent(filament)}` : ""}`,
      { method: "DELETE" },
    ),

  sendFdm: (machineId: string, jobId: string, dryRun = true) =>
    http<Record<string, unknown>>(
      `/api/fdm/machines/${machineId}/send?job_id=${encodeURIComponent(jobId)}&dry_run=${dryRun}`,
      { method: "POST" },
    ),

  // ------------------------------------------------------------------
  // Import progetto (wave 1B): POST /api/imports/prepare in multipart
  // (campi testo opzionali + file multipli sotto la chiave "files"):
  // 201 = job pronto subito (cnc/laser, body senza "preview"), 202 = FDM
  // draft (slicing in background, come POST /api/fdm/jobs). Errori come
  // {detail} in italiano (es. estensioni non riconosciute).
  // Detail/preview/gcode restano sugli endpoint processuali esistenti;
  // gli allegati originali da /api/imports/{job}/attachments/{index}.
  // Supporti FDM (2026-10-31): ?supports=... (solo macchine fdm; per
  // cnc/laser il parametro va omesso, la query resta vuota).
  // ------------------------------------------------------------------
  importPrepare: async (form: FormData, supports?: SupportsMode): Promise<Job> => {
    const query = supports ? `?supports=${encodeURIComponent(supports)}` : "";
    const res = await fetch(`${BASE}/api/imports/prepare${query}`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as Job;
  },

  // URL download dell'allegato originale (filename originale dall'engine).
  attachmentUrl: (jobId: string, index: number): string =>
    `${BASE}/api/imports/${encodeURIComponent(jobId)}/attachments/${index}`,

  // Helper processuali generici per i job importati: detail/preview/gcode
  // sugli endpoint esistenti GET /api/<proc>/jobs/{id}[/preview|/gcode].
  importJob: (process: Process, id: string) =>
    http<Job>(`/api/${process}/jobs/${id}`),

  importPreview: (process: Process, id: string) =>
    http<Preview>(`/api/${process}/jobs/${id}/preview`),

  importGcode: async (process: Process, id: string): Promise<string> => {
    const res = await fetch(`${BASE}/api/${process}/jobs/${id}/gcode`);
    if (!res.ok) throw new Error(await parseError(res));
    return res.text();
  },

  // Invio alla macchina: stesso pattern di query di sendCnc/sendLaser/sendFdm.
  sendJob: (process: Process, machineId: string, jobId: string, dryRun = true) =>
    http<Record<string, unknown>>(
      `/api/${process}/machines/${machineId}/send?job_id=${encodeURIComponent(jobId)}&dry_run=${dryRun}`,
      { method: "POST" },
    ),
  // ------------------------------------------------------------------
  // Sites (wave F): ricerca combinata Snapmaker Space + MakerOnline
  // (engine /api/sites/*). search: 200 con risultati mescolati e
  // errori per-source in "errors" (parziale), 400 se <2 caratteri,
  // 502 se tutte le fonti falliscono (detail col motivo). load:
  // 201/202 {process, job} senza "preview"; un fdm 202 draft va
  // pollato su /api/fdm/jobs/{id}. Detail/preview/gcode/invio:
  // endpoint processuali esistenti (importJob/importPreview/
  // importGcode/sendJob) con il process restituito dal load.
  // Supporti FDM (2026-10-31): "supports" opzionale nel body JSON
  // (solo macchine fdm).
  // ------------------------------------------------------------------
  // Ricerca a pagine: pagina `page` di ogni sito, perSource risultati ciascuno.
  sitesSearch: (q: string, page = 1, perSource = 8) =>
    http<SitesSearchResponse>(
      `/api/sites/search?q=${encodeURIComponent(q)}&page=${page}&per_source=${perSource}`,
    ),

  // Filament colors (filamentcolors.xyz): libreria community dei colori
  // filamento FDM. L'engine ha la cache a disco (TTL 24h, stale ok): 200
  // {colors, from_cache, stale, fetched_at, source}; 502 col motivo
  // leggibile se il sito e' irraggiungibile e non c'e' cache (mai 500).
  filamentcolors: (query: string = "", limit = 50) =>
    http<FilamentColorsResponse>(
      `/api/sites/filamentcolors?query=${encodeURIComponent(query)}&limit=${limit}`,
    ),

  // Libreria vinish.dev (CC BY 4.0): categorie e modelli di una categoria
  vinishCategories: () =>
    http<{ categories: VinishCategory[]; license: string; site: string }>("/api/sites/vinish/categories"),
  vinishCategory: (folder: string, q = "", page = 1) =>
    http<{ results: SiteResult[] }>(
      `/api/sites/vinish/category/${encodeURIComponent(folder)}?q=${encodeURIComponent(q)}&page=${page}&limit=60`,
    ),
  sitesDetail: (source: string, id: string) =>
    http<SiteDetail>(
      `/api/sites/${encodeURIComponent(source)}/${encodeURIComponent(id)}`,
    ),

  // Scarica il file di un progetto per aprirlo nella pagina guidata del
  // processo (CNC/Laser/Stampa 3D): restituisce un File pronto da usare
  // come se l'utente l'avesse scelto dal disco, piu' i metadati del
  // progetto (titolo, autore, licenza, link) dall'header X-Orcaforge-Meta.
  sitesFile: async (
    source: string,
    id: string,
    process: Process,
    fileId?: string,
  ): Promise<{ file: File; meta: SiteFileMeta }> => {
    const q = new URLSearchParams({ process });
    if (fileId) q.set("file_id", fileId);
    const res = await fetch(
      `${BASE}/api/sites/${encodeURIComponent(source)}/${encodeURIComponent(id)}/file?${q}`,
    );
    if (!res.ok) throw new Error(await parseError(res));
    const disp = res.headers.get("content-disposition") ?? "";
    const m = /filename\*=utf-8''([^;]+)|filename="?([^";]+)"?/i.exec(disp);
    const name = m ? decodeURIComponent(m[1] ?? m[2]) : "modello";
    const rawMeta = res.headers.get("x-orcaforge-meta");
    const meta = (rawMeta ? JSON.parse(decodeURIComponent(rawMeta)) : { source }) as SiteFileMeta;
    return { file: new File([await res.blob()], name), meta };
  },

  // Account portali: credenziali personali (mai restituite in chiaro).
  listCredentials: () => http<{ credentials: CredentialStatus[] }>("/api/credentials"),

  saveCredential: (name: string, value: string) =>
    http<CredentialStatus>(`/api/credentials/${encodeURIComponent(name)}`, {
      method: "POST",
      body: JSON.stringify({ value }),
    }),

  testCredential: (name: string, value?: string) =>
    http<{ ok: boolean; detail: string | null; unverified?: boolean }>(
      `/api/credentials/${encodeURIComponent(name)}/test`,
      { method: "POST", body: JSON.stringify(value ? { value } : {}) },
    ),

  // Accademia: file di prova generati dall'engine, come File pronto per
  // la pagina guidata.
  academySample: async (sampleId: string): Promise<File> => {
    const res = await fetch(`${BASE}/api/academy/samples/${encodeURIComponent(sampleId)}`);
    if (!res.ok) throw new Error(await parseError(res));
    const m = /filename="?([^";]+)"?/i.exec(res.headers.get("content-disposition") ?? "");
    return new File([await res.blob()], m ? m[1] : `${sampleId}.svg`);
  },

  sitesLoad: (
    source: string,
    id: string,
    machineId: string,
    fileId?: string,
    supports?: SupportsMode,
  ) =>
    http<SiteLoadResponse>(
      `/api/sites/${encodeURIComponent(source)}/${encodeURIComponent(id)}/load`,
      {
        method: "POST",
        body: JSON.stringify({
          machine_id: machineId,
          ...(fileId ? { file_id: fileId } : {}),
          ...(supports ? { supports } : {}),
        }),
      },
    ),

  // ------------------------------------------------------------------
  // Connessioni stampanti (wave 6-2, contratto E3): GET
  // /api/connections (lista), POST /api/connections/{id}/config
  // (salva type/host/port/uuid/access_code; 200 con
  // access_code_masked; errori 404/422 come {detail}), stato live
  // GET /api/printers/{id}/status, upload/start da job e controlli
  // remoti pause/resume/cancel (POST senza body). Errori engine
  // (404 macchina assente, 409 non configurata, 502 offline)
  // arrivano come {detail}: parseError li restituisce gia' come
  // messaggio dell'Error (mai un errore generico in UI).
  // ------------------------------------------------------------------
  listConnections: () =>
    http<{ connections: ConnectionInfo[] }>("/api/connections"),

  saveConnectionConfig: (machineId: string, cfg: ConnectionConfig) =>
    http<{
      machine_id: string;
      type: ConnectionConfig["type"];
      host: string;
      port?: number;
      uuid?: string;
      access_code_masked?: string;
    }>(`/api/connections/${encodeURIComponent(machineId)}/config`, {
      method: "POST",
      body: JSON.stringify(cfg),
    }),

  // POST /api/connections/test (contratto 2026-11-01): verifica
  // raggiungibilita' SENZA persistenza. 200 sempre {ok, detail}
  // (ok=false con detail in italiano su timeout/rifiuto); 422 con
  // detail di validazione (tipo non valido / host vuoto / bambu_lan
  // senza access_code): parseError lo trasforma nel messaggio
  // dell'Error, mostrato in UI come errore inline.
  testConnection: (cfg: ConnectionConfig) =>
    http<ConnectionTestResult>("/api/connections/test", {
      method: "POST",
      body: JSON.stringify(cfg),
    }),

  printerStatus: (machineId: string) =>
    http<PrinterStatus>(
      `/api/printers/${encodeURIComponent(machineId)}/status`,
    ),

  printerUpload: (machineId: string, jobId: string) =>
    http<{ machine_id: string; remote_name: string }>(
      `/api/printers/${encodeURIComponent(machineId)}/upload`,
      { method: "POST", body: JSON.stringify({ job_id: jobId }) },
    ),

  // mapping[i] = bobina/testina per il filamento i del file (null = non
  // usato; supporto esterno Bambu = -1).
  printerStart: (machineId: string, file: string, mapping?: (number | null)[] | null) =>
    http<{ machine_id: string; ok: boolean }>(
      `/api/printers/${encodeURIComponent(machineId)}/start`,
      {
        method: "POST",
        body: JSON.stringify(mapping ? { file, mapping } : { file }),
      },
    ),

  // Filamenti usati dal G-code del job (uno per colore).
  fdmFilaments: (jobId: string) =>
    http<{
      job_id: string;
      filaments: { index: number; type: string; color: string | null; preset: string; grams: number; used: boolean }[];
    }>(`/api/fdm/jobs/${encodeURIComponent(jobId)}/filaments`),

  // Stampanti senza invio da FabCompass (Kobra X): copia in Documenti/FabCompass
  // e apre lo slicer del produttore (slicer) o la cartella (folder, per la USB).
  fdmHandoff: (jobId: string, action: "slicer" | "folder") =>
    http<{ path: string; file: string; folder: string; app: string | null }>(
      `/api/fdm/jobs/${encodeURIComponent(jobId)}/handoff?action=${action}`,
      { method: "POST" },
    ),

  // Controlli prima di stampare: parti sospese senza supporti.
  fdmChecks: (jobId: string) =>
    http<FdmChecks>(`/api/fdm/jobs/${encodeURIComponent(jobId)}/checks`),

  // Generatore QR 3D (FDM): STL in codice (engine qr3d + segno). Anteprima
  // 200 {stl_b64, width_mm, depth_mm, height_mm, filename}, 422 col motivo in
  // {detail}; job 202 DRAFT + worker in background (stesso contratto di
  // POST /api/fdm/jobs: poll su /api/fdm/jobs/{id}), 404 macchina ignota o
  // non FDM, 422 geometria non valida.
  qrPreview: (p: QrPreviewParams) =>
    http<QrPreview>("/api/fdm/qr/preview", {
      method: "POST",
      body: JSON.stringify(p),
    }),

  qrJob: (p: QrParams & Partial<FdmPreviewColor>, machineId: string, filamentPreset?: string) =>
    http<FdmJob>("/api/fdm/qr/job", {
      method: "POST",
      body: JSON.stringify({ ...p, machine_id: machineId, filament_preset: filamentPreset }),
    }),

  // Generatore biglietto da visita 3D (FDM): STL in codice (engine card3d:
  // piastra base + nome/ruolo a matrice 5x7 + righe aggiuntive opzionali +
  // icona PNG + QR). Stesso contratto del
  // generatore QR: anteprima 200 {stl_b64, width_mm, depth_mm, height_mm,
  // filename}, 422 col motivo in {detail}; job 202 DRAFT + worker in
  // background (poll su /api/fdm/jobs/{id}), 404 macchina ignota o non FDM,
  // 422 geometria non valida.
  cardPreview: (p: CardPreviewParams) =>
    http<CardPreview>("/api/fdm/card/preview", {
      method: "POST",
      body: JSON.stringify(p),
    }),

  cardJob: (p: CardParams & Partial<FdmPreviewColor>, machineId: string, filamentPreset?: string) =>
    http<FdmJob>("/api/fdm/card/job", {
      method: "POST",
      body: JSON.stringify({ ...p, machine_id: machineId, filament_preset: filamentPreset }),
    }),

  // Generatore portachiavi/coaster 3D (FDM): disco base (opz. foro di
  // diametro hole, posizione hole_x_mm/hole_y_mm) + testo a matrice 5x7 +
  // QR -> STL in codice (engine coaster3d + segno). Stesso contratto del
  // generatore biglietto:
  // anteprima 200 {stl_b64, width_mm, depth_mm, height_mm, filename},
  // 422 col motivo in {detail}; job 202 DRAFT + worker in background
  // (poll su /api/fdm/jobs/{id}), 404 macchina ignota o non FDM, 422
  // geometria non valida.
  coasterPreview: (p: CoasterPreviewParams) =>
    http<CoasterPreview>("/api/fdm/coaster/preview", {
      method: "POST",
      body: JSON.stringify(p),
    }),

  coasterJob: (p: CoasterParams & Partial<FdmPreviewColor>, machineId: string, filamentPreset?: string) =>
    http<FdmJob>("/api/fdm/coaster/job", {
      method: "POST",
      body: JSON.stringify({ ...p, machine_id: machineId, filament_preset: filamentPreset }),
    }),

  // Font delle scritte di Biglietto e Portachiavi (con anteprima PNG).
  fdmFonts: () => http<{ fonts: FdmFont[] }>("/api/fdm/fonts"),
  // Come un logo caricato diventa rilievo (PNG, nero = in rilievo).
  imageInk: (imageB64: string, sizeMm: number) =>
    http<{ png_b64: string; cells: number; cell_mm: number }>("/api/fdm/image/ink", {
      method: "POST",
      body: JSON.stringify({ image_b64: imageB64, size_mm: sizeMm }),
    }),

  // Scheda Foto (2026-11-15): litofania e foto a strati da PNG/JPEG
  // (immagine in base64 nel body). Anteprima leggera + immagine simulata;
  // il 3MF completo si scarica da /model; job 202 come gli altri generatori.
  photoPreview: (p: PhotoParams) =>
    http<PhotoPreview>("/api/fdm/photo/preview", { method: "POST", body: JSON.stringify(p) }),
  retroKinds: () => http<{ kinds: RetroKind[] }>("/api/fdm/retro/kinds"),
  // mappe di una nazione sul PC (facoltative): edifici, strade e acqua senza Overpass
  // scelta della zona sulla mappa, prima dell'anteprima
  mapFind: (q: string) => http<{ lat: number; lon: number; name: string }>(`/api/maps/find?q=${encodeURIComponent(q)}`),
  mapTileUrl: (z: number, x: number, y: number, relief: boolean) => `${BASE}/api/maps/tile/${z}/${x}/${y}.png${relief ? "?relief=1" : ""}`,
  localMaps: () => http<LocalMapsState>("/api/maps/local"),
  localMapRegions: () => http<{ regions: MapRegion[]; max_mb: number }>("/api/maps/regions"),
  localMapSize: (id: string) => http<{ mb: number; disk_mb: number; problem: string }>(`/api/maps/regions/${encodeURIComponent(id)}/size`),
  localMapDownload: (id: string) =>
    http<LocalMapsState>(`/api/maps/local/${encodeURIComponent(id)}`, { method: "POST" }),
  localMapRemove: (id: string) =>
    http<LocalMapsState>(`/api/maps/local/${encodeURIComponent(id)}`, { method: "DELETE" }),
  // «Copia un oggetto»: dal video del telefono al pezzo 3D
  scanList: () => http<{ scans: Scan[] }>("/api/scan"),
  scanGet: (id: string) => http<Scan>(`/api/scan/${id}`),
  scanDelete: (id: string) => http<{ ok: boolean }>(`/api/scan/${id}`, { method: "DELETE" }),
  scanRetry: (id: string, quality?: string) =>
    http<Scan>(`/api/scan/${id}/retry`, { method: "POST", body: JSON.stringify({ quality }) }),
  scanSize: (id: string, height_mm: number) =>
    http<Scan>(`/api/scan/${id}/size`, { method: "POST", body: JSON.stringify({ height_mm }) }),
  scanPhotoUrl: (id: string) => `${BASE}/api/scan/${id}/photo`,
  scanSheetUrl: (size: string, lang: string) => `${BASE}/api/scan/sheet.pdf?size=${size}&lang=${lang}`,
  scanSheetFile: async (size: string, lang: string, ext: "pdf" | "png"): Promise<File> => {
    const res = await fetch(`${BASE}/api/scan/sheet.${ext}?size=${size}&lang=${lang}`);
    if (!res.ok) throw new Error(await parseError(res));
    return new File([await res.blob()], `FabCompass-${size.toUpperCase()}.${ext}`, { type: ext === "pdf" ? "application/pdf" : "image/png" });
  },
  scanStl: async (id: string, name: string): Promise<File> => {
    const res = await fetch(`${BASE}/api/scan/${id}/stl`);
    if (!res.ok) throw new Error(await parseError(res));
    return new File([await res.blob()], `${name}.stl`, { type: "model/stl" });
  },
  // XMLHttpRequest: fetch non dice a che punto è il caricamento
  scanUpload: (
    file: File,
    o: { name: string; ruler_mm: number; quality: string },
    onProgress: (k: number) => void,
  ): { done: Promise<Scan>; abort: () => void } => {
    const form = new FormData();
    for (const [k, v] of Object.entries(o)) form.append(k, String(v));
    form.append("file", file);
    const x = new XMLHttpRequest();
    const done = new Promise<Scan>((ok, no) => {
      x.open("POST", `${BASE}/api/scan`);
      x.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      x.onload = () => {
        let body: unknown = null;
        try {
          body = JSON.parse(x.responseText);
        } catch {
          /* corpo non JSON */
        }
        if (x.status >= 200 && x.status < 300) return ok(body as Scan);
        const d = (body as { detail?: unknown } | null)?.detail;
        no(new Error(typeof d === "string" ? d : d ? JSON.stringify(d) : `HTTP ${x.status}`));
      };
      x.onerror = () => no(new Error("Caricamento interrotto: controlla la connessione e riprova."));
      x.onabort = () => no(new Error("abort"));
      x.send(form);
    });
    return { done, abort: () => x.abort() };
  },
  optionalModel: (id: string) => http<OptionalModel>(`/api/models/${encodeURIComponent(id)}`),
  optionalModelDownload: (id: string) =>
    http<OptionalModel>(`/api/models/${encodeURIComponent(id)}/download`, { method: "POST" }),
  optionalModelRemove: (id: string) =>
    http<OptionalModel>(`/api/models/${encodeURIComponent(id)}`, { method: "DELETE" }),
  imageGen: (r: { mode: "frontale" | "testo" | "pupazzetto" | "fumetto"; image?: string; prompt?: string; style?: string; seed?: number; details?: Record<string, string> }) =>
    http<ImageGenResult>("/api/fdm/imagegen", { method: "POST", body: JSON.stringify(r) }),
  // pupazzetto a kit: le scelte più vicine alla foto
  figureAuto: (params: Record<string, string | number>) =>
    http<{ choices: Record<string, string> }>("/api/fdm/figure/auto", {
      method: "POST",
      body: JSON.stringify({ params }),
    }),
  retroPreview: (r: RetroRequest) =>
    http<RetroPreview>("/api/fdm/retro/preview", { method: "POST", body: JSON.stringify(r) }),
  retroModel: async (r: RetroRequest): Promise<Blob> => {
    const res = await fetch(`${BASE}/api/fdm/retro/model`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(r),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.blob();
  },
  retroJob: (r: RetroRequest, machineId: string, filamentPreset?: string) =>
    http<FdmJob>("/api/fdm/retro/job", {
      method: "POST",
      body: JSON.stringify({ ...r, machine_id: machineId, filament_preset: filamentPreset }),
    }),
  // Piatto con oggetti diversi (2026-12-06): idee + file dell'utente
  plateUpload: async (file: File): Promise<PlateUpload> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${BASE}/api/fdm/plate/upload`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },
  platePreview: (machineId: string, items: PlateItemSpec[], merge: Record<string, string> = {}) =>
    http<PlatePreview>("/api/fdm/plate/preview", {
      method: "POST",
      body: JSON.stringify({ machine_id: machineId, items, merge }),
    }),
  plateModel: async (
    machineId: string,
    items: PlateItemSpec[],
    plate: number,
    merge: Record<string, string> = {},
  ): Promise<Blob> => {
    const res = await fetch(`${BASE}/api/fdm/plate/model`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ machine_id: machineId, items, plate, merge }),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.blob();
  },
  // colorChange: più colori che testine, l'utente ha scelto il cambio con pausa
  plateJob: (
    machineId: string,
    items: PlateItemSpec[],
    plate: number,
    filamentPreset?: string,
    merge: Record<string, string> = {},
    colorChange = false,
  ) =>
    http<FdmJob>("/api/fdm/plate/job", {
      method: "POST",
      body: JSON.stringify({
        machine_id: machineId,
        items,
        plate,
        filament_preset: filamentPreset,
        merge,
        color_change: colorChange,
      }),
    }),
  photoModel: async (p: PhotoParams): Promise<Blob> => {
    const res = await fetch(`${BASE}/api/fdm/photo/model`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(p),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.blob();
  },
  photoJob: (p: PhotoParams, machineId: string, filamentPreset?: string) =>
    http<FdmJob>("/api/fdm/photo/job", {
      method: "POST",
      body: JSON.stringify({ ...p, machine_id: machineId, filament_preset: filamentPreset }),
    }),
  photoPalette: (imageB64: string, colors: number, spoolman = false) =>
    http<PhotoPalette>("/api/fdm/photo/palette", {
      method: "POST",
      body: JSON.stringify({ image_b64: imageB64, colors, spoolman }),
    }),
  photoSuggest: (mode: PhotoMode, colors: number, grams: number[]) =>
    http<PhotoSuggest>(
      `/api/fdm/photo/suggest?mode=${mode}&colors=${colors}&grams=${encodeURIComponent(grams.join(","))}`,
    ),

  // Generatore G-code nativo FDM (FullControl, 2026-11-06): forme semplici
  // (cubo/cilindro) -> G-code completo in codice (niente OrcaSlicer,
  // niente job): anteprima 200 {gcode, lines, layers, x_range, y_range,
  // z_range, filename}, 422 col motivo in {detail} (shape non permessa,
  // misure/velocita non positive, layer > z, inset >= x/2). L'utente
  // scarica il .gcode e, se vuole un job macchina, lo importa col flusso
  // esistente (pagina Importa).
  gcodegenPreview: (p: GcodegenParams) =>
    http<GcodegenPreview>("/api/fdm/gcodegen/preview", {
      method: "POST",
      body: JSON.stringify(p),
    }),

  // Bump mesh (fdm/bumpmesh, 2026-11-06): mesh STL ASCII/binary o OBJ in
  // byte -> STL ASCII in rilievo (texture griglia/scacchi/punti, proiezione
  // planar/triplanar). Strumento generatore/preview: NON crea job (l'utente
  // scarica l'STL e, se vuole un job macchina, la importa col flusso
  // esistente di import). POST /api/fdm/bump/preview: multipart (campo
  // "file" + campi form texture/height/scale/projection, tutti opzionali
  // col default dell'engine) -> 200 {stl_b64, vertices, triangles,
  // filename}, 413 se troppo grande, 422 col motivo in {detail} (file
  // assente/vuoto o non valido, texture/projection non ammesse,
  // height/scale <= 0, mesh vuota) (mai 500).
  bumpPreview: async (file: File, params?: BumpParams): Promise<BumpPreview> => {
    const form = new FormData();
    form.append("file", file);
    if (params?.texture) form.append("texture", params.texture);
    if (params?.height !== undefined) form.append("height", String(params.height));
    if (params?.scale !== undefined) form.append("scale", String(params.scale));
    if (params?.projection) form.append("projection", params.projection);
    const res = await fetch(`${BASE}/api/fdm/bump/preview`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(await parseError(res));
    return (await res.json()) as BumpPreview;
  },

  // Controllo guidato della connessione (rete di casa / VPN / porte).
  diagnoseConnection: (machineId: string) =>
    http<{
      machine_id: string;
      ok: boolean;
      via: string;
      steps: { key: string; title: string; status: "ok" | "warn" | "error"; detail: string; hint: string }[];
      network: { tailscale: boolean; addresses: { address: string; kind: string }[]; lan_subnets: string[] };
    }>(`/api/connections/${encodeURIComponent(machineId)}/diagnose`),

  // Tutte le fotocamere della stampante (es. U1: interna + webcam USB).
  printerCameras: (machineId: string) =>
    http<{ machine_id: string; cameras: { id: string; name: string }[] }>(
      `/api/printers/${encodeURIComponent(machineId)}/cameras`,
    ),

  // Bobine caricate (AMS + supporto esterno; [] se la stampante non lo dice).
  printerFilaments: (machineId: string) =>
    http<{
      machine_id: string;
      filaments: { slot: number | null; label: string; type: string; color: string | null; external: boolean }[];
    }>(`/api/printers/${encodeURIComponent(machineId)}/filaments`),

  printerUsage: (machineId: string) => http<PrinterUsage>(`/api/printers/${encodeURIComponent(machineId)}/usage`),

  setPrinterUsage: (machineId: string, body: { hours?: number; kg?: number }) =>
    http<PrinterUsage>(`/api/printers/${encodeURIComponent(machineId)}/usage`, { method: "POST", body: JSON.stringify(body) }),

  printerPause: (machineId: string) =>
    http<{ machine_id: string; ok: boolean }>(
      `/api/printers/${encodeURIComponent(machineId)}/pause`,
      { method: "POST" },
    ),

  printerResume: (machineId: string) =>
    http<{ machine_id: string; ok: boolean }>(
      `/api/printers/${encodeURIComponent(machineId)}/resume`,
      { method: "POST" },
    ),

  printerCancel: (machineId: string) =>
    http<{ machine_id: string; ok: boolean }>(
      `/api/printers/${encodeURIComponent(machineId)}/cancel`,
      { method: "POST" },
    ),

  // Luce stampante (U1: LED cavità; Bambu: chamber_light). supported=false
  // se la stampante non ha una luce comandabile; on=null se sconosciuto.
  printerLight: (machineId: string) =>
    http<{ machine_id: string; supported: boolean; on: boolean | null }>(
      `/api/printers/${encodeURIComponent(machineId)}/light`,
    ),

  setPrinterLight: (machineId: string, on: boolean) =>
    http<{ machine_id: string; on: boolean }>(
      `/api/printers/${encodeURIComponent(machineId)}/light`,
      { method: "POST", body: JSON.stringify({ on }) },
    ),

  // Spoolman (gestore bobine): URL del server dell'utente + inventario.
  spoolmanConfig: () =>
    http<{ url: string; configured: boolean }>(`/api/spoolman/config`),

  saveSpoolmanConfig: (url: string) =>
    http<{ url: string; configured: boolean; ok?: boolean; version?: string; detail?: string | null }>(
      `/api/spoolman/config`,
      { method: "POST", body: JSON.stringify({ url }) },
    ),

  spoolmanSpools: () => http<{ spools: Spool[] }>(`/api/spoolman/spools`),

  // Trasparenza (TD, mm) misurata con la stampa di prova CMY: salvata sul
  // filamento della bobina (campo aggiuntivo "td", creato se manca).
  spoolmanSetTd: (spoolId: number, td: number) =>
    http<{ spool: Spool }>(`/api/spoolman/spools/${spoolId}/td`, {
      method: "POST",
      body: JSON.stringify({ td }),
    }),

  // Crea una bobina su Spoolman da pochi campi (materiale, peso, colore…).
  addSpool: (body: {
    material: string;
    weight_g: number;
    color?: string;
    vendor?: string;
    name?: string;
    diameter?: number;
    location?: string;
  }) =>
    http<{ spool: Spool }>(`/api/spoolman/spools`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  spoolmanUse: (spoolId: number, grams: number) =>
    http<{ spool: Spool }>(
      `/api/spoolman/spools/${spoolId}/use`,
      { method: "POST", body: JSON.stringify({ grams }) },
    ),

  // Bobine gestite da FabCompass (2026-11-22), Spoolman facoltativo.
  spools: (sync = true, archived = false) =>
    http<{ spools: FilamentSpool[]; spoolman: SpoolmanSync }>(
      `/api/spools?sync=${sync}&archived=${archived}`,
    ),
  spoolAdd: (body: Partial<FilamentSpool> & { to_spoolman?: boolean }) =>
    http<{ spool: FilamentSpool; warning: string | null }>(`/api/spools`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  spoolUpdate: (id: string, body: Partial<FilamentSpool>) =>
    http<{ spool: FilamentSpool }>(`/api/spools/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  spoolUse: (id: string, grams: number) =>
    http<{ spool: FilamentSpool }>(`/api/spools/${encodeURIComponent(id)}/use`, {
      method: "POST",
      body: JSON.stringify({ grams }),
    }),
  spoolSetTd: (id: string, td: number) =>
    http<{ spool: FilamentSpool }>(`/api/spools/${encodeURIComponent(id)}/td`, {
      method: "POST",
      body: JSON.stringify({ td }),
    }),
  spoolDelete: (id: string) =>
    http<{ ok: boolean }>(`/api/spools/${encodeURIComponent(id)}`, { method: "DELETE" }),
  spoolSlots: (machineId: string) =>
    http<{ machine_id: string; slots: PrinterSlot[] }>(`/api/spools/slots/${encodeURIComponent(machineId)}`),

  // Magazzino: scorte dell'utente (materiali, utensili) con quantità.
  inventory: () => http<Record<InventoryCategory, InventoryItem[]>>(`/api/inventory`),

  addInventory: (category: InventoryCategory, item: Record<string, unknown>) =>
    http<InventoryItem>(`/api/inventory/${category}`, {
      method: "POST",
      body: JSON.stringify(item),
    }),

  updateInventory: (category: InventoryCategory, id: string, fields: Record<string, unknown>) =>
    http<InventoryItem>(`/api/inventory/${category}/${id}`, {
      method: "PATCH",
      body: JSON.stringify(fields),
    }),

  deleteInventory: (category: InventoryCategory, id: string) =>
    http<{ ok: boolean }>(`/api/inventory/${category}/${id}`, { method: "DELETE" }),

  // Fotocamera: lo stream e' MJPEG (multipart/x-mixed-replace) da usare
  // direttamente in <img src>; un <img> non espone il motivo di un
  // errore, quindi su onError si interroga lo snapshot per il {detail}
  // (409 non configurata, 502 fotocamera non disponibile).
  cameraStreamUrl: (machineId: string, nonce = 0, camera?: string): string =>
    `${BASE}/api/printers/${encodeURIComponent(machineId)}/camera/stream?n=${nonce}` +
    (camera ? `&camera=${encodeURIComponent(camera)}` : ""),

  cameraSnapshotUrl: (machineId: string, nonce = 0): string =>
    `${BASE}/api/printers/${encodeURIComponent(machineId)}/camera/snapshot?n=${nonce}`,

  cameraError: async (machineId: string, camera?: string): Promise<string | null> => {
    const res = await fetch(
      `${BASE}/api/printers/${encodeURIComponent(machineId)}/camera/snapshot` +
        (camera ? `?camera=${encodeURIComponent(camera)}` : ""),
    );
    return res.ok ? null : parseError(res);
  },
};

// Generatore di casse (laser): parametri della cassa + piattina restituita.
export interface BoxParams {
  width: number;
  depth: number;
  height: number;
  thickness: number;
  kerf?: number;
  finger_size?: number | null;
  lid?: boolean;
  // 2026-11-07 (engine boxgen): N pannelli di divisore che dividono la
  // width in N+1 scomparti (0 = nessuno; intero >= 0; l'engine 422 se
  // la width o la depth non contengono i pannelli).
  dividers?: number;
  // 2026-11-12 (engine boxgen): N pannelli orizzontali che dividono la
  // depth in N+1 scomparti (0 = nessuno; intero >= 0; l'engine 422 se
  // la depth o la width non contiene i pannelli).
  dividers_horiz?: number;
}

export interface BoxSheet {
  svg: string;
  width_mm: number;
  height_mm: number;
  panels: string[];
  labels: string[];
}

export interface BoxFlatPreview {
  svg: string;
  width_mm: number;
  height_mm: number;
  filename: string;
  sheets?: BoxSheet[];
}

// Basette PCB (CNC, 2026-11-07): parametri per POST /api/cnc/pcb (anteprima)
// (engine pcbgen.PcbParams): larghezza/altezza 20..300 mm, raggio angoli
// 0..min(w,h)/2 (default 2), fori (x_mm, y_mm) col Y verso l'alto e
// diametro 1.5..8 mm (default 3.0 = trapano di riferimento), tracce come
// markup SVG in mm (path/line/polyline/polygon/circle/ellipse/rect) o
// test pattern (3 elementi di prova, solo se trace_svg assente).
export interface PcbParams {
  width_mm?: number;
  height_mm?: number;
  corner_radius_mm?: number;
  hole_diameter_mm?: number;
  holes?: [number, number][];
  trace_svg?: string;
  test_pattern?: boolean;
}

// Anteprima basetta PCB: SVG autonomo in mm (contorno + fori rossi,
// tracce blu) + dimensioni + nome file + fori (x, y, diametro_mm) +
// tracce ({d, points [[x, y]] in mm col Y verso l'alto, closed}) +
// avvisi leggibili.
export interface PcbPreviewResponse {
  svg: string;
  width_mm: number;
  height_mm: number;
  filename: string;
  holes: [number, number, number][];
  traces: { d: string; points: [number, number][]; closed: boolean }[];
  warnings: string[];
}

// Campi colore/modo condivisi dai 3 endpoint preview FDM (QR 3D, Biglietto,
// Portachiavi; engine PreviewColorIn): assenti -> default dell'engine
// (mode "rilievo", color false, base_color #e0e0e0, feature_color #111111,
// px_per_mm 4). mode "piano" -> STL solo base (piatta, altezza ridotta);
// color=true -> color_3mf_b64 (rilievo: 3MF a 2 colori) o png_b64 (piano:
// raster a colori, px_per_mm 2..16). Le route /job non li espongono.
export type FdmPreviewMode = "rilievo" | "piano";

export interface FdmPreviewColor {
  mode?: FdmPreviewMode;
  color?: boolean;
  base_color?: string;
  feature_color?: string;
  px_per_mm?: number;
  // faccia con scritte/QR sul piatto (pezzo capovolto; solo a 2 colori,
  // scritte/QR a filo) e copie dello stesso pezzo sul piatto (1..50):
  // valgono per il 3MF scaricato e per il job
  face_down?: boolean;
  copies?: number;
}

// Scheda Foto: litofania (lastra in controluce) o foto a strati (rilievo
// con cambi filamento per altezza, dal colore piu' scuro al piu' chiaro).
export type PhotoMode = "litofania" | "strati" | "colori" | "mosaico" | "cmy";
export interface FdmFont {
  id: string;
  label: string;
  sample_png_b64?: string;
}
export interface PhotoParams {
  image_b64: string;
  mode: PhotoMode;
  width?: number;
  negative?: boolean;
  autocontrast?: boolean;
  shape?: "piatta" | "curva" | "cilindro";
  min_t?: number;
  max_t?: number;
  frame?: number;
  standing?: boolean;
  arc?: number;
  litho_color?: string;
  base?: number;
  height?: number;
  colors?: string[];
  layer?: number;
  manual_change?: boolean;
  // litofania a colori: strati per colore (C, M, Y)
  color_layers?: number;
  // mosaico
  pixel?: number;
  thickness?: number;
  inlay?: number;
  face_down?: boolean;
  dither?: boolean;
  // foto a colori CMY + bianco
  td?: number[];
  calibration?: boolean;
}
export interface PhotoPalette {
  colors: string[];
  error: number;
  configured?: boolean;
  error_spoolman?: string;
  suggestion?: PhotoSuggestSpool[];
  suggestion_error?: number | null;
}
export interface PhotoPreview {
  stl_b64: string;
  sim_png_b64: string;
  width_mm: number;
  depth_mm: number;
  height_mm: number;
  // litofania: grammi totali; strati: grammi per colore
  grams: number | number[];
  filename: string;
  changes?: { z: number; filament: number }[];
  layer?: number;
  // litofania a colori: una STL per parte (bianco, ciano, magenta, giallo)
  parts_stl_b64?: string[];
  // mosaico: Delta E medio; cmy: strati massimi per colore; prova: gradini
  error?: number;
  max_layers?: number[];
  steps?: number;
}
export interface PhotoSuggestSpool {
  id: string;
  name: string | null;
  material: string | null;
  vendor: string | null;
  color: string;
  remaining_g: number | null;
  location: string | null;
  // trasparenza (mm) salvata sul filamento in Spoolman (campo "td")
  td?: number | null;
  enough: boolean | null;
}
export interface PhotoSuggest {
  configured: boolean;
  error?: string;
  suggestion: PhotoSuggestSpool[];
  spools?: number;
}

// Generatore QR 3D (FDM): testo/URL -> STL in codice (engine qr3d + segno).
// I campi opzionali, se assenti, lasciano i default dell'engine (height 12,
// cell 2, quiet 4, base 2); altezza > base e misure valide (422 oltre).
export interface QrParams {
  text: string;
  height?: number;
  cell?: number;
  quiet?: number;
  base?: number;
  // supporto facoltativo dove infilare la targhetta in piedi
  stand?: boolean;
}

// Body di POST /api/fdm/qr/preview: contratto QrParams + campi colore/modo
// (engine QrPreviewParamsIn).
export type QrPreviewParams = QrParams & FdmPreviewColor;

// Anteprima QR 3D: STL ASCII in base64 + dimensioni complessive del pezzo.
// Con color=true: color_3mf_b64 (mode rilievo: 3MF a 2 colori in base64) o
// png_b64 (mode piano: PNG del disegno piatto a colori in base64); mode
// piano riduce la STL alla base (height_mm = base).
export interface QrPreview {
  stl_b64: string;
  width_mm: number;
  depth_mm: number;
  height_mm: number;
  filename: string;
  color_3mf_b64?: string;
  // Con color=true + mode rilievo: anche base_stl_b64 e features_stl_b64
  // (STL base64 della base e delle features, per l'anteprima 3D a 2 colori).
  base_stl_b64?: string;
  features_stl_b64?: string;
  png_b64?: string;
  // con stand=true: il supporto (STL base64), accanto alla targhetta
  stand_stl_b64?: string;
}

// Riga aggiuntiva del biglietto (engine CardLineIn): text (vuoto -> la riga
// viene saltata nel layout), size_mm 1.5..10, icon? = nome di una delle 7
// icone dot-matrix {telefono,email,casa,palazzo,globo,stella,posizione}
// (omessa = nessuna) e align? = {sinistra,centro,destra} (centro = default,
// omesso); max 4 righe.
export interface CardLine {
  text: string;
  size_mm: number;
  icon?: string;
  align?: string;
}

// Generatore biglietto da visita 3D (FDM): piastra base + nome/ruolo a
// matrice 5x7 (uppercasati dall'engine) + QR + fino a 4 righe aggiuntive
// (lines: {text, size_mm, icon?, align?}) + icona PNG laterale in rilievo (icon_b64:
// base64 puro senza prefisso data:, byte decodificati <= 512 KB, stampata
// in una zona 14 mm sul lato sinistro). I campi opzionali, se assenti,
// lasciano i default dell'engine (width 85.6, height 54.0, base 2.0, emboss
// 1.0, font 6.0, qr_cell 1.5); misure non valide, carattere non supportato,
// righe non valide (max 4, size_mm 1.5..10) o icona non valida (base64 non
// valido, PNG non supportato, > 512 KB) -> 422 col motivo.
export interface CardParams {
  // font delle scritte (GET /api/fdm/fonts), assente = classico 5x7
  font_face?: string;
  // scritte "a filo" dentro la base (superficie liscia): solo a 2 colori
  inlay?: boolean;
  // se il contenuto non ci sta, l'engine riduce carattere e QR da solo
  auto_fit?: boolean;
  name?: string;
  role?: string;
  qr?: string;
  width?: number;
  height?: number;
  base?: number;
  emboss?: number;
  font?: number;
  char_spacing?: number;
  qr_cell?: number;
  lines?: CardLine[];
  icon_b64?: string;
}

// Body di POST /api/fdm/card/preview: contratto CardParams + campi
// colore/modo (engine CardPreviewParamsIn).
export type CardPreviewParams = CardParams & FdmPreviewColor;

// Anteprima biglietto 3D: STL ASCII in base64 + dimensioni complessive.
// Con color=true: color_3mf_b64 (mode rilievo: 3MF a 2 colori in base64) o
// png_b64 (mode piano: PNG del disegno piatto a colori in base64); mode
// piano riduce la STL alla base (height_mm = base).
export interface CardPreview {
  // adattamento automatico applicato (null se non serviva)
  auto_fit?: { font: number; font_was: number; qr_cell: number; qr_cell_was: number } | null;
  stl_b64: string;
  width_mm: number;
  depth_mm: number;
  height_mm: number;
  filename: string;
  color_3mf_b64?: string;
  // Con color=true + mode rilievo: anche base_stl_b64 e features_stl_b64
  // (STL base64 della base e delle features, per l'anteprima 3D a 2 colori).
  base_stl_b64?: string;
  features_stl_b64?: string;
  png_b64?: string;
}

// Generatore portachiavi/coaster 3D (FDM): disco di diametro diameter
// (spessore thickness, foro di diametro hole, 0 = senza foro) + testo in
// rilievo (emboss, font) + QR. La posizione del foro e' spostabile con
// hole_x_mm/hole_y_mm (offset in mm del centro foro dal centro del disco,
// default 0 = foro centrato). I campi opzionali, se assenti, lasciano i
// default dell'engine (diameter 50.0, thickness 3.0, hole 6.0, emboss 1.0,
// font 5.0, qr_cell 1.5, hole_x_mm/hole_y_mm 0.0); misure non valide, foro
// troppo grande, foro sovrapposto a testo/QR o troppo vicino al bordo o
// testo/QR troppo grandi per l'area libera -> 422 col motivo.
export interface CoasterParams {
  font_face?: string;
  text?: string;
  qr?: string;
  diameter?: number;
  thickness?: number;
  hole?: number;
  emboss?: number;
  font?: number;
  qr_cell?: number;
  hole_x_mm?: number;
  hole_y_mm?: number;
  // true = foro posizionato in automatico vicino al bordo (ignora X/Y).
  hole_auto?: boolean;
  // scritte "a filo" dentro la base (superficie liscia): solo a 2 colori
  inlay?: boolean;
  // 2026-11-07 (engine coaster3d): shape "tondo" (default, diametro) o
  // "quadrato" (lato side); text_pos "lato"|"sopra"|"sotto" = posizione
  // del testo; icona = nome di una delle 7 icone dot-matrix (stesse del
  // biglietto: telefono/email/casa/palazzo/globo/stella/posizione);
  // logo_b64 = PNG in base64 puro (senza prefisso data:, <= 512 KB)
  // stampato in rilievo in una zona quadrata di lato logo_size (2..40
  // mm, default 15). Valori non validi -> 422 col motivo.
  shape?: "tondo" | "quadrato";
  side?: number;
  text_pos?: "lato" | "sopra" | "sotto";
  icona?: string;
  logo_b64?: string;
  logo_size?: number;
  // true = scritta, QR e logo ingranditi insieme fino a riempire il pezzo
  // (font/qr_cell/logo_size = proporzioni di partenza); misure usate in
  // CoasterPreview.sizes
  fill?: boolean;
}

// Misure usate dall'engine (con fill) + avviso dettagli piccoli per
// l'ugello da 0,4 mm.
export interface CoasterSizes {
  font?: number;
  qr_cell?: number;
  logo_size?: number;
  small_details?: string;
}

// Body di POST /api/fdm/coaster/preview: contratto CoasterParams + campi
// colore/modo (engine CoasterPreviewParamsIn).
export type CoasterPreviewParams = CoasterParams & FdmPreviewColor;

// Anteprima portachiavi 3D: STL ASCII in base64 + dimensioni complessive.
// Con color=true: color_3mf_b64 (mode rilievo: 3MF a 2 colori in base64) o
// png_b64 (mode piano: PNG del disegno piatto a colori in base64); mode
// piano riduce la STL al disco base (height_mm = thickness).
export interface CoasterPreview {
  stl_b64: string;
  width_mm: number;
  depth_mm: number;
  height_mm: number;
  filename: string;
  color_3mf_b64?: string;
  // Con color=true + mode rilievo: anche base_stl_b64 e features_stl_b64
  // (STL base64 della base e delle features, per l'anteprima 3D a 2 colori).
  base_stl_b64?: string;
  features_stl_b64?: string;
  png_b64?: string;
  sizes?: CoasterSizes;
}

// Generatore G-code nativo FDM (FullControl): forme semplici (cubo/
// cilindro) -> G-code completo in codice (engine fullcontrol_gcode),
// niente OrcaSlicer e niente job. I campi opzionali, se assenti,
// lasciano i default dell'engine (cubo 20x20x20, layer 0.2, inset 1.0,
// infill_spacing 0.4, infill_angle 45, print_speed 1000, travel_speed
// 3000, hotend 210, bed 60); misure/velocita non positive, layer > z o
// inset >= x/2 -> 422 col motivo.
export interface GcodegenParams {
  shape?: "cubo" | "cilindro";
  x?: number;
  y?: number;
  z?: number;
  layer?: number;
  inset?: number;
  infill_spacing?: number;
  infill_angle?: number;
  print_speed?: number;
  travel_speed?: number;
  hotend?: number;
  bed?: number;
  // stampante FDM: pezzo al centro del suo piatto + controllo ingombro
  machine_id?: string;
}

// Anteprima G-code nativo: testo G-code completo + numero righe + layer
// (round di z/layer) + range XYZ [min, max] (parse delle posizioni
// G0/G1, assi assenti ereditati dalla riga precedente) + nome file di
// destinazione.
export interface GcodegenPreview {
  gcode: string;
  lines: number;
  layers: number;
  x_range: [number, number];
  y_range: [number, number];
  z_range: [number, number];
  filename: string;
}

// Bump mesh (fdm/bumpmesh, 2026-11-06): parametri per POST /api/fdm/bump/preview.
// texture griglia|scacchi|punti, height in mm (> 0), scale in unita'
// texture/mm (> 0), projection planar|triplanar; i campi assenti usano i
// default dell'engine (griglia, 1.0, 0.02, triplanar).
export interface BumpParams {
  texture?: string;
  height?: number;
  scale?: number;
  projection?: string;
}

// Anteprima bump mesh: STL ASCII in rilievo in base64 + conteggi dei
// vertici/triangoli della mesh caricata + filename (bump_<texture>_<stem>.stl).
export interface BumpPreview {
  stl_b64: string;
  vertices: number;
  triangles: number;
  filename: string;
}

export type FdmChecks = {
  job_id: string;
  supports_enabled: boolean;
  overhangs: {
    needs_support: boolean;
    area_mm2: number;
    percent: number;
    from_mm: number | null;
    to_mm: number | null;
    height_mm: number;
    threshold_deg: number;
  } | null;
};

export type Spool = {
  id: number;
  name: string | null;
  material: string | null;
  color: string | null;
  vendor: string | null;
  remaining_g: number | null;
  used_g: number | null;
  remaining_mm: number | null;
  location: string | null;
  archived: boolean;
  comment: string | null;
  filament_id?: number | null;
  td?: number | null;
};

// Bobina gestita da FabCompass (collegata a Spoolman se spoolman_id).
export type FilamentSpool = {
  id: string;
  name: string | null;
  material: string;
  color: string | null;
  vendor: string | null;
  remaining_g: number | null;
  used_g: number | null;
  initial_g: number | null;
  price_eur: number | null;
  price_per_kg?: number | null;
  diameter?: number | null;
  location: string | null;
  comment: string | null;
  archived: boolean;
  td?: number | null;
  spoolman_id?: number | null;
};
export type SpoolmanSync = {
  configured: boolean;
  ok?: boolean;
  error?: string;
  added?: number;
  updated?: number;
};
export type PrinterSlot = {
  slot: number | null;
  label: string;
  type: string | null;
  color: string | null;
  external?: boolean;
  remain_pct?: number | null;
  spool_id: string | null;
  spool_name: string | null;
  match: "sicura" | "probabile" | null;
};

export type InventoryCategory = "materials" | "tools";
export type InventoryItem = {
  id: string;
  name?: string;
  quantity?: number | null;
  low_at?: number | null;
  [k: string]: unknown;
};

// Filament colors (filamentcolors.xyz): record della libreria community
// dei colori filamento FDM (GET /api/sites/filamentcolors). hex in forma
// #rrggbb; null se il sito non espone un valore valido.
export type FilamentColor = {
  id: string;
  name: string;
  brand: string | null;
  hex: string | null;
};

// Risposta filamentcolors.xyz: lista colori + provenienza dei dati
// (from_cache/stale/fetched_at; source sempre "filamentcolors.xyz").
export type FilamentColorsResponse = {
  colors: FilamentColor[];
  from_cache: boolean;
  stale: boolean;
  fetched_at: string | null;
  source: string;
  // query davvero cercata (italiano tradotto: "nero" -> "black")
  searched?: string;
};

// Insegne e retro' (engine fdm/signs3d): il modulo si costruisce dai campi
// che manda l'engine (GET /api/fdm/retro/kinds).
export interface RetroField {
  key: string;
  label: string;
  /** "scan" = un oggetto di «Copia un oggetto» */
  type: "text" | "number" | "choice" | "image" | "file" | "scan";
  default: string | number;
  max?: number;
  min?: number;
  step?: number;
  options?: [string, string][];
  advanced?: boolean;
  required?: boolean;
  show_if?: Record<string, string[]>;
  /** consiglio mostrato sotto il campo */
  help?: string;
  /** idee da foto: "foto" = scelta su come leggere la foto (va al passo «La foto») */
  section?: string;
  /** aiuto con l'IA sotto un campo immagine: lo stile dell'immagine da creare
   *  ("oggetto": anche foto di fronte; "sagoma", "disegno", "foto") */
  assist?: string;
  /** pupazzetto a kit: scheda delle miniature in cui compare la scelta
   *  (Viso, Capelli...); immagini in /figure/<chiave>-<valore>.webp */
  gallery?: string;
  /** campo gestito da un controllo apposito (es. colore di ogni parte) */
  hidden?: boolean;
}

export interface ImageGenResult {
  /** PNG 512x512 in base64 */
  image: string;
  seconds: number;
}

export interface CncIdeaKind extends RetroKind {
  flat_default: number;
}

export interface CncIdeaRequest {
  kind: string;
  params: Record<string, string | number>;
  machine_id: string;
  material: string;
  tool_d: number;
  v_angle: number;
  flutes?: number;
}

export interface CncIdeaStep {
  index: number;
  sheet: number;
  title: string;
  tool: "v" | "flat";
  tool_name: string;
  what: string[];
  est_time_min: number;
  stock: [number, number];
  rpm: number;
  feed: number;
  stepdown: number;
  job_id?: string;
  name?: string;
}

export interface CncIdeaResult {
  pngs: string[];
  steps: CncIdeaStep[];
  notes: string[];
  thickness: number;
  sheets: number;
  total_min: number;
}

export interface CncSheetItemSpec {
  kind: string;
  params: Record<string, string | number>;
  copies: number;
  label?: string;
}

export interface CncSheetRequest {
  machine_id: string;
  material: string;
  tool_d: number;
  v_angle: number;
  thickness: number;
  items: CncSheetItemSpec[];
  board_w?: number;
  board_h?: number;
  spacing?: number;
}

export interface CncSheetResult extends CncIdeaResult {
  board: [number, number];
  items: { index: number; name: string; size_mm: [number, number] | null; error: string | null; pieces?: number }[];
  sheet_items: { index: number; count: number }[][];
}

export interface CncFeedMaterial {
  id: string;
  name: string;
  note: string;
}

export interface CncFeeds {
  rpm: number;
  feed: number;
  plunge: number;
  stepdown: number;
  stepover: number;
  chipload: number;
  why: string;
  note: string;
  name: string;
}

export interface RetroKind {
  id: string;
  label: string;
  group: string;
  desc: string;
  colors: { label: string; default: string }[];
  fields: RetroField[];
  /** modello facoltativo da scaricare prima (es. "triposr") */
  model?: string;
  /** il modello serve solo con questi valori (es. {forma: ["ia"]}) */
  model_if?: Record<string, string[]>;
  /** campo che dice quanti colori si usano: si mostrano solo i primi N */
  colors_field?: string;
}

export interface MapRegion {
  id: string;
  name: string;
  parent: string | null;
  iso: string;
}

export interface LocalMap {
  id: string;
  name: string;
  date: string;
  mb: number;
  counts: { edifici?: number; strade?: number; acqua?: number; luoghi?: number };
}

export interface LocalMapsState {
  installed: LocalMap[];
  job: { running: boolean; id: string; phase: string; pct: number; error: string; done_id: string };
}

export interface Scan {
  id: string;
  name: string;
  created: number;
  options: { sheet?: string; quality?: string };
  state: "waiting" | "running" | "done" | "error";
  step: "frames" | "points" | "cameras" | "dense" | "surface" | "solid" | null;
  progress: number;
  elapsed_s?: number;
  photo: boolean;
  warnings: { text: string; values: Record<string, number> }[];
  error: string | null;
  can_retry: boolean;
  size_mm: [number, number, number] | null;
  /** misure vere (foglio riconosciuto o altezza scritta dall'utente) */
  real: boolean;
}

export interface OptionalModel {
  id: string;
  ready: boolean;
  running: boolean;
  done: number;
  total: number;
  mb: number;
  blocked?: string | null;
  error: string | null;
  license: string;
}

export interface PlateItemSpec {
  source: "idea" | "file";
  kind?: string;
  params?: Record<string, string | number>;
  colors?: string[];
  multicolor?: boolean;
  file_id?: string;
  color?: string;
  label?: string;
  copies: number;
}

export interface PlateUpload {
  file_id: string;
  name: string;
  width_mm: number;
  depth_mm: number;
  height_mm: number;
}

export interface PlatePreview {
  bed: [number, number];
  plates: {
    png_b64: string;
    pieces: number;
    items: { index: number; count: number }[];
    colors: string[];
    notes: string[];
    error: string | null;
    /** testine (o slot del cambio automatico) della stampante */
    tools: number;
    /** più colori che testine: il cambio filamento con pausa si può fare? */
    pause: { possible: boolean; pauses: number; messages: string[]; why?: string } | null;
  }[];
  tools: number;
  items: { name: string; size_mm: [number, number, number]; colors: string[] }[];
}

export interface RetroRequest {
  kind: string;
  params: Record<string, string | number>;
  colors?: string[];
  multicolor: boolean;
  copies: number;
}

export interface RetroPreview {
  parts: { name: string; filament: number; color: string; stl_b64: string }[];
  view_png_b64: string;
  width_mm: number;
  depth_mm: number;
  height_mm: number;
  notes: string[];
  sizes: { letter_height?: number };
  filaments: { filament: number; label: string; color: string }[];
  // colori scelti dall'engine (es. presi dalla foto); null = quelli inviati
  colors: string[] | null;
  filename: string;
  /** oggetto 3D da foto: mm del pezzo = (rot · punto - c) · k + (0, 0, dz),
   *  per i ritocchi cliccati sull'anteprima */
  edit_frame?: { rot: number[][]; c: number[]; k: number; dz: number } | null;
  /** pupazzetto: filamento (da 0) usato per ogni parte */
  extra?: { parts?: { key: string; label: string; filament: number }[] } | null;
}

// Laser (engine services/laser/ideas.py): preset per materiale e richieste
export interface LaserPreset {
  id: string;
  name: string;
  engrave: { power: number; speed: number };
  cut: { power: number; speed: number; passes: number } | null;
  invert: boolean;
  // il materiale con il tipo di laser della macchina (2026-12-06):
  // "ok", "trucco" (serve un accorgimento) o "no" (non si lavora)
  fit?: "ok" | "trucco" | "no";
  fit_note?: string | null;
  blocked?: boolean;
}

export interface LaserIdeaRequest {
  kind: string;
  params: Record<string, string | number>;
  machine_id: string;
  material: string;
  quality: "fine" | "normale" | "veloce";
  overrides: Record<string, number | string>;
  copies: number;
  sheet_w?: number;
  sheet_h?: number;
  spacing: number;
  nesting: boolean;
  rotate90: boolean;
  cut: boolean;
}

export interface LaserSheetItemSpec {
  kind: string;
  params: Record<string, string | number>;
  cut: boolean;
  copies: number;
  label?: string;
}

export interface LaserSheetRequest {
  machine_id: string;
  material: string;
  quality?: "fine" | "normale" | "veloce";
  items: LaserSheetItemSpec[];
  sheet_w?: number;
  sheet_h?: number;
  spacing?: number;
  rotate90?: boolean;
}

export interface LaserSheetPreview {
  sheet: [number, number];
  items: { index: number; name: string; size_mm: [number, number] | null; error: string | null }[];
  sheets: { png_b64: string; items: { index: number; count: number }[]; pieces: number; est_time_min: number }[];
  notes: string[];
}

export interface LaserIdeaPreview {
  png_b64: string;
  width_mm: number;
  height_mm: number;
  placed: number;
  copies: number;
  sheet: [number, number];
  est_time_min: number;
  notes: string[];
}

export interface CatalogVariant {
  preset: string;
  model: string;
  nozzle: number;
  bed: { x: number; y: number; z: number };
  firmware: string;
  multi_extruder: boolean;
  id: string;
  added?: boolean;
}

export interface MachineCatalog {
  available: boolean;
  detail?: string;
  count?: number;
  vendors: { vendor: string; name: string; models: { model: string; variants: CatalogVariant[] }[] }[];
}

export type PrestartOption = { id: string; label: string; hint: string; default: boolean; value: boolean };
export type PrestartInfo = { family: string | null; options: PrestartOption[] };
export type PurgeMode = "torre" | "riempimento" | "nessuna";

export interface VinishCategory {
  folder: string;
  title: string;
  page: string;
  thumb: string;
  count: number;
}

// Colori sul metallo (laser MOPA)
export interface MetalParams {
  power: number;
  speed: number;
  freq: number;
  pulse: number;
  interval: number;
  passes: number;
}
export interface MetalGrid {
  kind?: "mopa" | "diodo";
  rows: "speed" | "pulse";
  row_values: number[];
  col_values: number[];
  power: number;
  speed: number;
  pulse: number;
  interval: number;
  passes: number;
  material: string;
}
export interface MetalCell extends MetalParams {
  id: string;
  row: number;
  col: number;
}
export interface MetalColor extends MetalParams {
  name: string;
  color: string;
  cell?: string;
  material?: string;
}
export interface MetalPalette {
  grid: MetalGrid;
  colors: MetalColor[];
}
export interface MetalHead {
  id: string;
  name: string;
  source: string;
  power_w: number;
  kind: "mopa" | "diodo" | null;
  why: string | null;
}
export interface MetalMachine {
  id: string;
  name: string;
  galvo: boolean;
  // false: galvo con una scheda che FabCompass non comanda (BSL dei Monport)
  direct?: boolean;
  heads: MetalHead[];
  can_color: boolean;
  lens: { lens_mm: number | null; lens_checked: string | null } | null;
  lens_profile: number | null;
}
export interface MetalColorMachines {
  machines: MetalMachine[];
  materials: Record<string, string>;
  default_grid: MetalGrid;
  default_diode_grid: MetalGrid;
  min_diode_w: number;
  checks: string[];
  lens_square: number;
}
// un lavoro: griglia di prova, immagine o prova del fuoco
export interface MetalWork {
  machine_id: string;
  head?: string;
  what: "grid" | "image" | "fuoco" | "photo";
  grid?: MetalGrid;
  image_b64?: string;
  width?: number;
  colors?: MetalColor[];
  length?: number;
  // foto incisa sul galvo a fibra (2026-12-16)
  material?: string;
  dither?: string;
  detail?: string;
  background?: string;
  contrast?: number;
  brightness?: number;
  negative?: boolean;
  params?: Record<string, number>;
}
export interface GalvoPhotoMaterial {
  id: string;
  label: string;
  invert: boolean;
  power: number;
  speed: number;
  freq: number;
  pulse?: number;
}
export interface GalvoPhotoMachine {
  id: string;
  name: string;
  galvo: true;
  direct: boolean;
  source: "mopa" | "fiber" | null;
  why: string | null;
  heads: MetalHead[];
  can_color: boolean;
  lens: { lens_mm: number | null; lens_checked: string | null } | null;
  lens_profile: number | null;
}
export interface GalvoPhotoInfo {
  machines: GalvoPhotoMachine[];
  materials: Record<string, GalvoPhotoMaterial[]>;
  details: Record<string, number>;
}
export interface GalvoPhotoPreview {
  preview_png: string;
  size: [number, number];
  time: string;
  seconds: number;
  params: { power: number; speed: number; freq: number; pulse: number; interval: number; passes: number };
  notes: string[];
}
export interface MetalGridResult {
  grid: MetalGrid;
  cells: MetalCell[];
  size: [number, number];
  time: string;
  preview_png: string;
}
export interface MetalImageRequest {
  machine_id: string;
  head?: string;
  image_b64: string;
  width: number;
  colors: MetalColor[];
  clean?: number;
}
export interface MetalImageResult {
  size: [number, number];
  time: string;
  preview_png: string;
  layers: (MetalParams & { layer: string; name: string; color: string; lightburn: string; area_mm2: number })[];
}

export interface ProjectPlate {
  id: number;
  name: string;
  objects: { name: string; count: number }[];
  size_mm: [number, number, number];
  biggest_mm: [number, number];
  filaments: { n: number; color: string; type: string }[];
  png_b64?: string | null;
  /** cose del progetto che non si possono portare (es. altezza strato variabile) */
  lost: string[];
}
export interface OpenProject {
  file_id: string;
  name: string;
  plates: ProjectPlate[];
  printer: string | null;
  machine_id: string | null;
}

export interface MixInfo {
  available: boolean;
  tools: number;
  toolchanger?: boolean;
  detail: string | null;
}

// Colori misti per pezzo: testine (colori caricati) e, per ogni colore del
// lavoro, colore pieno, misto o sfumatura (indici di testina da 1)
export type PartMixSlot =
  | { tool: number }
  | { mix: [number, number]; ratio: number }
  | { gradient: [number, number]; range: [number, number] };
export interface PartMixSpec {
  tools: string[];
  slots: PartMixSlot[];
}

export interface MixSpec {
  colors: string[];
  components: number[];
  ratios: number[];
  gradient: boolean;
  range: number[];
  sublayer: boolean;
}

// File OpenSCAD: le variabili in cima al file (convenzione del Customizer)
export interface ScadParam {
  name: string;
  label: string;
  type: "number" | "text" | "bool" | "choice";
  default: string | number | boolean;
  group: string;
  min?: number;
  max?: number;
  step?: number;
  options?: [string, string][];
  quoted?: boolean;
}
export interface ScadInfo {
  id: string;
  name: string;
  params: ScadParam[];
  openscad: string | null;
  openscad_url: string;
}

// Claude Code dentro FabCompass: un giro di lavoro (una richiesta o risposta)
// area: stampa 3D, oppure disegni 2D per laser e CNC (2026-11-30)
// Guida al primo avvio: cosa c'e' su questo PC (GET /api/setup)
export type SetupStatus = {
  version: string;
  installed: boolean;
  orcaslicer: string | null;
  orcaslicer_url: string;
  openscad: string | null;
  openscad_url: string;
  claude: string | null;
  claude_logged_in: boolean;
  claude_url: string;
  platform: string;
  /** Git Bash: serve a Claude Code su Windows */
  bash: string | null;
};

export interface AiSettings {
  provider: "claude" | "local";
  url: string;
  model: string;
  has_key: boolean;
  servers: { name: string; url: string }[];
}

export type ClaudeArea = "fdm" | "laser" | "cnc";
export interface ClaudeRun {
  area?: ClaudeArea;
  drawings?: string[];
  id: string;
  phase: "running" | "done" | "error" | "stopped";
  events: { kind: "user" | "text" | "step"; text: string; file?: string }[];
  session: string | null;
  jobs: string[];
  started: number;
  error: string | null;
  cost: number | null;
  provider?: "local";
  model?: string;
  images?: string[];
  scad?: string[];
  job_info?: { id: string; status: string; name: string; error: string | null }[];
}

// Laser e CNC Grbl via USB (2026-12-12, engine services/cnc/grbl_setup.py)
export interface GrblPort {
  device: string;
  description: string;
  usb: boolean;
}
export type GrblTweaks = Record<string, Record<string, number>>;
export interface GrblCheck {
  id: string;
  level: "ok" | "warn" | "info";
  title: string;
  text: string;
  fix?:
    | { kind: "machine"; key: number; value: number; label: string }
    | { kind: "adopt"; patch: Record<string, Record<string, number>>; label: string };
}
export interface GrblRead {
  ok: boolean;
  port: string;
  baud: number;
  detail?: string;
  version?: string | null;
  settings?: Record<string, number>;
  alarm?: string | null;
  locked?: boolean;
  checks?: GrblCheck[];
}
export interface GrblInfo {
  port: string | null;
  baud: number;
  tweaks: GrblTweaks;
  last: GrblRead | null;
}
export type OutcomeRating = "bene" | "cosi_cosi" | "male";
export interface Outcome {
  t: number;
  process: string;
  machine_id: string;
  machine: string;
  rating: OutcomeRating;
  note: string;
  job_id: string;
  what: string;
}
