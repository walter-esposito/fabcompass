import type { Process } from "../types";

// Formato file -> processi compatibili. Mappatura client-side per il
// select macchine (ImportPage/SitesPage); l'engine ri-verifica sul
// prepare/load (400 "nessun file compatibile" se non gestisce il
// formato). SVG (file vettoriale delle sorgenti laser) e' CNC e laser.
const FDM_FORMATS = new Set(["3mf", "stl", "obj", "ply"]);
const CNC_LASER_FORMATS = new Set(["nc", "gcode", "tap", "mpg", "cnc", "dxf", "svg"]);
// Disegni/modelli apribili nelle pagine guidate (il G-code gia' pronto
// .nc/.gcode/... non si "ri-progetta": si carica direttamente).
const DRAWING_FORMATS = new Set(["dxf", "svg"]);
// Sorgenti CAD: non lavorabili direttamente, vanno esportate.
const CAD_FORMATS = new Set(["step", "stp", "f3d", "iges", "igs", "skp", "fcstd", "scad"]);

export function compatibleProcesses(format: string): Process[] {
  const f = format.toLowerCase();
  if (FDM_FORMATS.has(f)) return ["fdm"];
  if (CNC_LASER_FORMATS.has(f)) return ["cnc", "laser"];
  if (CAD_FORMATS.has(f)) return [];
  // Formato sconosciuto: tutte le macchine, decide l'engine.
  return ["fdm", "cnc", "laser"];
}

// Processi in cui il file si apre nel percorso guidato (scelta di
// materiale, operazioni, supporti...).
export function guidedProcesses(format: string): Process[] {
  const f = format.toLowerCase();
  if (FDM_FORMATS.has(f)) return ["fdm"];
  if (DRAWING_FORMATS.has(f)) return ["cnc", "laser"];
  return [];
}

// Spiegazione per chi non conosce i formati: cosa contiene il file e a
// cosa serve.
export function formatHint(format: string): string {
  const f = format.toLowerCase();
  if (FDM_FORMATS.has(f)) return "Modello 3D: si stampa in 3D.";
  if (DRAWING_FORMATS.has(f)) return "Disegno 2D: si lavora con CNC o laser.";
  if (CNC_LASER_FORMATS.has(f))
    return "G-code già pronto per una macchina specifica: verifica che sia per la tua.";
  if (CAD_FORMATS.has(f))
    return "File di progetto CAD: aprilo nel tuo CAD (es. Fusion 360, FreeCAD) ed esporta STL per la stampa 3D o DXF per CNC/laser.";
  return "Formato non riconosciuto.";
}

export const PROCESS_LABEL: Record<Process, string> = {
  fdm: "stampa 3D",
  cnc: "CNC",
  laser: "laser",
};
