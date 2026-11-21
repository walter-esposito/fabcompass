import type { Process } from "../../types";
import { TOOLS, type ToolEntry } from "./tools";

// Ricerca "Cosa vuoi fare?" (2026-11-21): capisce una frase scritta con
// parole proprie e consiglia lo strumento giusto. Tutto nel browser, senza
// AI e senza internet: parole chiave + sinonimi + tolleranza agli errori di
// battitura, indizi sulla macchina e sul materiale, macchine dell'utente.

export interface Match {
  tool: ToolEntry;
  score: number;
  why: string[]; // parole che hanno fatto scegliere lo strumento
  missing: boolean; // la macchina che serve non c'e' fra quelle dell'utente
}

export interface Intent {
  results: Match[];
  processes: Process[]; // macchine nominate o suggerite dal materiale
  text?: string; // testo da scrivere sul pezzo ("con scritto Marco")
  confident: boolean;
  ambiguous: boolean; // buoni risultati su macchine diverse e nessun indizio
}

export function norm(s: string): string {
  return s
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

const STOP = new Set(
  ("vorrei voglio fare farmi creare realizzare costruire un una uno il lo la i gli le di da del della dei delle per con " +
    "su in a al alla ai e o mi ti si che come cosa qualcosa mio mia miei mie tuo tua ho hai posso puoi " +
    "piacerebbe idea bello bella grande piccolo piccola tipo sopra anche the a an i want to make with for my of " +
    "scritto scritta nome").split(" "),
);
// "scritta"/"nome" sono anche parole chiave: si tolgono qui e si ridanno
// sotto come indizio debole (altrimenti "con scritto Marco" sposta tutto).

const PROCESS_WORDS: Record<Process, string[]> = {
  fdm: ["stampa", "stampare", "stampante", "stampato", "3d", "filamento", "pla", "petg", "plastica", "print", "printer", "resina"],
  laser: ["laser", "incidere", "incisione", "inciso", "incisa", "engrave", "pirografo"],
  cnc: ["cnc", "fresa", "fresare", "fresatrice", "fresatura", "router", "intagliare", "scavare", "mill"],
};
// materiale -> macchine che lo lavorano
const MATERIAL: Record<string, Process[]> = {
  legno: ["laser", "cnc"], wood: ["laser", "cnc"], compensato: ["laser", "cnc"], mdf: ["laser", "cnc"],
  plexiglass: ["laser", "cnc"], acrilico: ["laser", "cnc"], plexi: ["laser", "cnc"],
  alluminio: ["cnc"], ottone: ["cnc"], metallo: ["cnc"], rame: ["cnc"],
  ardesia: ["laser"], pelle: ["laser"], cuoio: ["laser"], cartone: ["laser"], carta: ["laser"], sughero: ["laser", "cnc"],
  plastica: ["fdm"], pla: ["fdm"], petg: ["fdm"], tpu: ["fdm"], abs: ["fdm"],
};

function lev(a: string, b: string, max: number): number {
  if (Math.abs(a.length - b.length) > max) return max + 1;
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    let best = i;
    for (let j = 1; j <= b.length; j++) {
      cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      best = Math.min(best, cur[j]);
    }
    if (best > max) return max + 1;
    prev = cur;
  }
  return prev[b.length];
}

// quanto una parola della frase somiglia a una parola chiave (0..1)
function sim(q: string, k: string): number {
  if (q === k) return 1;
  // prefisso solo se copre quasi tutta la parola: "portachiav" si',
  // "porta" dentro "portachiave" no (dava il vassoio "porta minuterie")
  const [s, l] = q.length <= k.length ? [q, k] : [k, q];
  if (s.length >= 4 && l.startsWith(s) && s.length / l.length >= 0.7) return 0.85;
  if (q.length >= 5 && k.length >= 5) {
    // radice comune lunga: portachiave/portachiavi, sfumato/sfumatura
    let n = 0;
    while (n < q.length && n < k.length && q[n] === k[n]) n++;
    if (n >= 6) return 0.8;
    const d = lev(q, k, k.length >= 8 ? 2 : 1);
    if (d <= (k.length >= 8 ? 2 : 1)) return 0.7; // errore di battitura
  }
  return 0;
}

interface Indexed {
  tool: ToolEntry;
  words: { w: string; weight: number }[];
}

const INDEX: Indexed[] = TOOLS.map((tool) => {
  const words: { w: string; weight: number }[] = [];
  for (const raw of tool.kw.split(/\s+/).filter(Boolean)) {
    const weak = raw.startsWith("~");
    words.push({ w: norm(raw.replace(/^~/, "")), weight: weak ? 1 : 3 });
  }
  for (const w of norm(tool.title).split(" ")) if (w.length > 2 && !STOP.has(w)) words.push({ w, weight: 2 });
  return { tool, words };
});

// "con scritto Marco", "con il nome Giulia", "scritta 'Buon compleanno'"
export function extractText(q: string): string | undefined {
  const quoted = q.match(/["“«']([^"”»']{1,40})["”»']/);
  if (quoted) return quoted[1].trim();
  const m = q.match(/(?:con\s+(?:su\s+)?(?:scritto|scritta|la\s+scritta|il\s+nome|nome)|scritta|nome|with\s+(?:the\s+)?(?:name|text))\s+(?:di\s+|del\s+)?([^,.;]{1,40})$/i);
  if (!m) return undefined;
  const t = m[1].trim();
  return t && !/^(mio|mia|tuo|tua|un|una)$/i.test(t) ? t : undefined;
}

export function understand(query: string, owned: Process[] = []): Intent {
  const text = extractText(query);
  // il testo da scrivere non deve guidare la scelta dello strumento
  const body = text ? query.replace(text, " ") : query;
  const tokens = norm(body).split(" ").filter((w) => w && !STOP.has(w));
  const hasName = /\b(nome|scritt[oa]|name|text)\b/i.test(norm(query)) || !!text;

  const named = new Set<Process>();
  const byMaterial = new Set<Process>();
  for (const tk of tokens) {
    for (const [p, ws] of Object.entries(PROCESS_WORDS) as [Process, string[]][])
      if (ws.some((w) => sim(tk, w) >= 0.85)) named.add(p);
    const mat = MATERIAL[tk];
    if (mat) mat.forEach((p) => byMaterial.add(p));
  }
  const hint: Process[] = named.size ? [...named] : [...byMaterial];

  const results: Match[] = [];
  for (const { tool, words } of INDEX) {
    let score = 0;
    const why: string[] = [];
    for (const tk of tokens) {
      let best = 0;
      let bestW = "";
      for (const { w, weight } of words) {
        const s = sim(tk, w) * weight;
        if (s > best) {
          best = s;
          bestW = w;
        }
      }
      if (best > 0) {
        score += best;
        if (best >= 1.5 && !why.includes(bestW)) why.push(bestW);
      }
    }
    if (score <= 0) continue;
    if (hasName && tool.text) score += 1;
    if (tool.process !== "all") {
      if (named.size) score += named.has(tool.process) ? 3 : -4;
      else if (byMaterial.size) score += byMaterial.has(tool.process) ? 2 : -2;
      if (owned.length && !owned.includes(tool.process)) score -= 1.5;
    }
    results.push({ tool, score, why, missing: tool.process !== "all" && owned.length > 0 && !owned.includes(tool.process) });
  }
  results.sort((a, b) => b.score - a.score);
  const top = results.filter((r) => r.score >= 2.5).slice(0, 6);
  const confident = top.length > 0 && top[0].score >= 3;
  const procs = new Set(top.slice(0, 4).filter((r) => r.score >= top[0]?.score * 0.7).map((r) => r.tool.process));
  procs.delete("all");
  return {
    results: top,
    processes: hint,
    text,
    confident,
    ambiguous: !hint.length && procs.size > 1,
  };
}

// Parole utili per cercare modelli pronti sui portali (senza "vorrei un").
export function keywords(query: string): string {
  return norm(query)
    .split(" ")
    .filter((w) => w.length > 1 && !STOP.has(w))
    .join(" ");
}

// La stessa idea con le altre macchine (stessa famiglia).
export function siblings(tool: ToolEntry): ToolEntry[] {
  if (!tool.family) return [];
  return TOOLS.filter((t) => t.family === tool.family && t.id !== tool.id && t.process !== tool.process);
}

export function linkWithText(tool: ToolEntry, text?: string): string {
  if (!text || !tool.text) return tool.to;
  return `${tool.to}${tool.to.includes("?") ? "&" : "?"}text=${encodeURIComponent(text)}`;
}
