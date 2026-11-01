import type { Process } from "../types";

// Formato file -> processi compatibili. Mappatura client-side per il
// select macchine (ImportPage/SitesPage); l'engine ri-verifica sul
// prepare/load (400 "nessun file compatibile" se non gestisce il
// formato). SVG (file vettoriale delle sorgenti laser) e' CNC e laser.
const FDM_FORMATS = new Set(["3mf", "stl", "obj", "ply"]);
const CNC_LASER_FORMATS = new Set(["nc", "gcode", "tap", "mpg", "cnc", "dxf", "svg"]);

export function compatibleProcesses(format: string): Process[] {
  const f = format.toLowerCase();
  if (FDM_FORMATS.has(f)) return ["fdm"];
  if (CNC_LASER_FORMATS.has(f)) return ["cnc", "laser"];
  // Formato sconosciuto: tutte le macchine, decide l'engine.
  return ["fdm", "cnc", "laser"];
}