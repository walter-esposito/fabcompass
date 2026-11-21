import type { TFunction } from "i18next";
import type { Material, Tool } from "../../types";

// Valori consigliati per chi non e' pratico di CNC: prudenti (meglio
// una passata in piu' che una fresa rotta). Ogni valore porta con se'
// la spiegazione mostrata in pagina. Le formule restano volutamente
// semplici e leggibili:
// - taglio passante = spessore + 0.3 mm (si sfiora il piano sacrificale
//   per staccare il pezzo pulito);
// - profondita' per passata = 1/3 del diametro fresa, max 1 mm (regola
//   prudente per frese piccole su legno/plastica);
// - avanzamento = il minore tra quello dell'utensile e quello del
//   materiale (se il materiale ne ha uno per l'operazione).

export type CncOp = "profile" | "engrave_2d" | "drill" | "pocket" | "vcarve";

export interface OpSettings {
  toolId: string;
  depth: number;
  stepdown: number;
  feed: number;
}

export const OP_INFO: Record<
  CncOp,
  { title: string; what: string; toolTypes: string[] }
> = {
  profile: {
    title: "Ritaglia la forma",
    what:
      "La fresa gira attorno al contorno e stacca il pezzo dal materiale. I fori interni vengono ritagliati della misura giusta (la fresa resta dentro il foro).",
    toolTypes: ["endmill"],
  },
  engrave_2d: {
    title: "Incidi le linee",
    what:
      "La punta segue le linee del disegno a poca profondità: scritte, decori, segni di piegatura. Ideale con punta a V.",
    toolTypes: ["vbit", "endmill"],
  },
  pocket: {
    title: "Svuota un'area (tasca)",
    what:
      "La fresa scava l'interno delle forme chiuse a una profondità fissa, girando dall'interno verso il bordo. Le forme dentro le forme restano in piedi (isole).",
    toolTypes: ["endmill"],
  },
  vcarve: {
    title: "Incidi con la fresa a V",
    what:
      "La fresa a V scende di più dove la forma è larga e di meno dove è stretta: lettere e disegni con gli spigoli vivi, come intagliati a mano.",
    toolTypes: ["vbit"],
  },
  drill: {
    title: "Fai i fori",
    what:
      "Per ogni cerchio del disegno la punta scende al centro a piccoli passi (scaricando il truciolo). Il foro avrà il diametro della punta.",
    toolTypes: ["drill", "endmill"],
  },
};

export function toolsFor(op: CncOp, tools: Tool[]): Tool[] {
  const types = OP_INFO[op].toolTypes;
  return tools
    .filter((t) => types.includes(t.type))
    .sort((a, b) => types.indexOf(a.type) - types.indexOf(b.type));
}

const round1 = (v: number) => Math.round(v * 10) / 10;

export function recommend(
  op: CncOp,
  tool: Tool | undefined,
  material: Material | undefined,
  thickness: number,
  t: TFunction,
): OpSettings & { why: string } {
  const dia = tool?.diameter ?? 3;
  const feeds = tool?.feeds ?? {};
  if (op === "engrave_2d") {
    const depth = 0.5;
    return {
      toolId: tool?.id ?? "",
      depth,
      stepdown: 0,
      feed: feeds.engrave ?? feeds.profile ?? 800,
      why: t("Incisione leggera di {{depth}} mm in una sola passata, alla velocità consigliata per l'utensile.", { depth }),
    };
  }
  if (op === "vcarve") {
    const depth = Math.min(4, Math.max(1, round1(thickness * 0.4)));
    return {
      toolId: tool?.id ?? "",
      depth,
      stepdown: 0,
      feed: feeds.engrave ?? 1200,
      why: t("La V scende fino a {{depth}} mm dove la forma è larga; dove è più larga ancora il fondo resta piatto a quella profondità.", { depth }),
    };
  }
  if (op === "pocket") {
    const depth = Math.min(round1(thickness > 0 ? thickness * 0.5 : 2), 6);
    const stepdown = Math.max(0.1, round1(Math.min(dia / 3, 1, material?.max_stepdown ?? Infinity)));
    return {
      toolId: tool?.id ?? "",
      depth,
      stepdown,
      feed: feeds.pocket ?? Math.round((feeds.profile ?? 800) * 0.6),
      why: t("Tasca profonda {{depth}} mm (metà dello spessore) a passate da {{sd}} mm; la fresa scende a rampa, non a picco.", { depth, sd: stepdown }),
    };
  }
  if (op === "drill") {
    const depth = round1(thickness > 0 ? thickness + 0.5 : 3);
    const peck = round1(Math.max(dia, 1));
    return {
      toolId: tool?.id ?? "",
      depth,
      stepdown: peck,
      feed: feeds.drill ?? 300,
      why: t("Foro passante (spessore {{th}} mm + 0,5 mm) a beccate di {{peck}} mm: la punta risale per scaricare il truciolo e non si surriscalda.", { th: thickness, peck }),
    };
  }
  const depth = round1(thickness > 0 ? thickness + 0.3 : 3);
  const matLimit = material?.max_stepdown ?? Infinity;
  const stepdown = Math.max(0.1, round1(Math.min(dia / 3, 1, matLimit)));
  const toolFeed = feeds.profile ?? 800;
  const matFeed = material?.feeds?.profile;
  const feed = matFeed ? Math.min(toolFeed, matFeed) : toolFeed;
  const passes = Math.ceil(depth / stepdown - 1e-9);
  const middle =
    matLimit < Math.min(dia / 3, 1)
      ? t("{{passes}} passate da max {{stepdown}} mm: è il massimo consigliato per {{material}}. ", { passes, stepdown, material: material?.name })
      : t("{{passes}} passate da max {{stepdown}} mm (1/3 del diametro della fresa da {{dia}} mm): meno sforzo, meno rischio di rompere la fresa. ", { passes, stepdown, dia });
  const suffix = matFeed
    ? t(" (il più prudente tra fresa e {{material}}).", { material: material?.name })
    : t(" (consigliato per la fresa).");
  return {
    toolId: tool?.id ?? "",
    depth,
    stepdown,
    feed,
    why:
      t("Taglio passante: spessore {{th}} mm + 0,3 mm per staccare il pezzo pulito. ", { th: thickness }) +
      middle +
      t("Avanzamento {{feed}} mm/min", { feed }) +
      suffix,
  };
}
