import type { Process } from "../../types";

// Guida materiali (2026-11-01): per chi non conosce i materiali, cosa ci
// si realizza, caratteristiche e come lavorarli con CNC, laser e stampa
// 3D. Indicazioni prudenti e qualitative: i valori numerici sono
// intervalli tipici, da confrontare con quanto indica il produttore e da
// verificare sempre con una prova su uno scarto.
//
// Laser: le macchine dei profili (Mecpow X5 Pro, modulo laser Makera) sono
// laser A DIODO (luce blu ~450 nm): niente taglio di metalli, plexiglass
// trasparente/blu, vetro. I laser CO2 e a fibra hanno altre possibilita'.

export type Family = "Legni" | "Plastiche" | "Metalli" | "Elettronica" | "Altri" | "Filamenti";

export type Need =
  | "leggero"
  | "resistente"
  | "esterno"
  | "flessibile"
  | "trasparente"
  | "calore"
  | "decorativo"
  | "economico"
  | "precisione";

export const NEEDS: Record<Need, string> = {
  economico: "Economico per fare prove",
  leggero: "Leggero",
  resistente: "Resistente / funzionale",
  esterno: "Per l'esterno (sole, pioggia)",
  calore: "Resiste al calore",
  flessibile: "Flessibile / gommoso",
  trasparente: "Trasparente",
  decorativo: "Bello da vedere / decorativo",
  precisione: "Pezzi precisi / meccanici",
};

// "no" = da non fare (con il motivo), "si" = adatto, "limitato" = possibile con limiti
export type Fit = "si" | "limitato" | "no";

export interface MaterialGuide {
  id: string;
  name: string;
  family: Family;
  difficulty: 1 | 2 | 3;
  summary: string;
  uses: string[];
  props: string[];
  fit: Partial<Record<Process, Fit>>;
  how: Partial<Record<Process, string[]>>;
  safety?: string[];
  finish?: string;
  needs: Need[];
  // materiale corrispondente nelle pagine guidate (preselezione)
  engine?: Partial<Record<"cnc" | "laser", string>>;
}

export const MATERIALS: MaterialGuide[] = [
  // ------------------------------------------------------------ Legni
  {
    id: "balsa",
    name: "Balsa",
    family: "Legni",
    difficulty: 1,
    summary: "Il legno più leggero e tenero: perfetto per modellismo e prime prove.",
    uses: ["Aeromodelli e modellismo", "Prototipi leggeri", "Sagome e decorazioni"],
    props: ["Leggerissimo", "Molto tenero: si taglia e si schiaccia facilmente", "Fragile, si sfibra lungo la venatura"],
    fit: { cnc: "si", laser: "si" },
    how: {
      cnc: [
        "Fresa ben affilata e avanzamento medio: una fresa consumata strappa le fibre.",
        "Fissalo con biadesivo sottile su tutta la superficie: i morsetti lo schiacciano.",
        "Un taglio passante in una o due passate è sufficiente.",
      ],
      laser: [
        "Taglia con poca potenza: parti bassa e aumenta solo se serve.",
        "Bordo leggermente bruciato: con l'aria compressa (air assist) resta più pulito.",
      ],
    },
    safety: ["Polvere di legno: aspirazione e mascherina con la CNC."],
    finish: "Carta abrasiva fine, a mano e con delicatezza.",
    needs: ["leggero", "economico"],
    engine: { cnc: "mat_balsa_6", laser: "mat_balsa_6" },
  },
  {
    id: "mdf",
    name: "MDF",
    family: "Legni",
    difficulty: 1,
    summary: "Pannello di fibre di legno pressate e incollate: omogeneo, economico, ideale per imparare.",
    uses: ["Scatole e organizer", "Dime e sagome", "Prototipi prima del legno buono", "Insegne da verniciare"],
    props: ["Omogeneo, senza venatura: si comporta uguale in tutte le direzioni", "Economico", "Teme l'acqua: si gonfia"],
    fit: { cnc: "si", laser: "si" },
    how: {
      cnc: [
        "Si fresa bene con frese a 2 taglienti; bordi puliti.",
        "Produce una polvere finissima: aspirazione sempre accesa.",
        "Ottimo materiale per il piano sacrificale della CNC.",
      ],
      laser: [
        "Taglia bene; il bordo diventa scuro (bruciato).",
        "La colla delle fibre fa molto fumo: aspirazione verso l'esterno.",
      ],
    },
    safety: ["Polvere fine e fumi della colla: aspirazione e mascherina FFP2 con la CNC."],
    finish: "Si vernicia bene dopo una mano di fondo (assorbe molto sui bordi).",
    needs: ["economico", "precisione"],
    engine: { cnc: "mat_mdf_3", laser: "mat_mdf_3" },
  },
  {
    id: "compensato",
    name: "Compensato (pioppo, betulla)",
    family: "Legni",
    difficulty: 1,
    summary: "Strati di legno incollati incrociati: leggero, robusto, il preferito per il laser.",
    uses: ["Scatole a incastro", "Puzzle e giocattoli", "Portachiavi, sottobicchieri", "Mobiletti e modelli"],
    props: ["Robusto per il suo peso", "Si vedono gli strati sul bordo", "Il betulla è più duro e pregiato del pioppo"],
    fit: { cnc: "si", laser: "si" },
    how: {
      cnc: [
        "Gli strati superficiali possono scheggiarsi: fresa affilata e avanzamento regolare.",
        "Fissalo bene: il compensato sottile tende a imbarcarsi.",
      ],
      laser: [
        "Scegli compensato \"per laser\": la colla di quello da edilizia può lasciare punti non tagliati.",
        "Incisioni molto belle e contrastate.",
      ],
    },
    safety: ["Fumi di legno e colla con il laser: aspirazione."],
    finish: "Carta abrasiva, olio o vernice trasparente.",
    needs: ["leggero", "resistente", "decorativo"],
    engine: { cnc: "mat_plywood_3", laser: "mat_plywood_3" },
  },
  {
    id: "massello",
    name: "Legno massello (faggio, noce, rovere…)",
    family: "Legni",
    difficulty: 2,
    summary: "Legno vero e pieno: bellissimo per incisioni, insegne, taglieri.",
    uses: ["Insegne e targhe incise", "Taglieri e utensili da cucina", "Scatole pregiate", "Decorazioni"],
    props: ["Venatura: si comporta diversamente lungo e contro vena", "Si muove con l'umidità", "Duro o tenero a seconda della specie"],
    fit: { cnc: "si", laser: "limitato" },
    how: {
      cnc: [
        "Legni duri (faggio, rovere): passate più leggere rispetto all'MDF.",
        "Ideale per incisioni a V e scritte in rilievo.",
      ],
      laser: [
        "Incisione eccellente.",
        "Il taglio è possibile solo su spessori sottili con un laser a diodo.",
      ],
    },
    finish: "Carta abrasiva progressiva, olio (per alimenti se è un tagliere).",
    needs: ["decorativo", "resistente"],
  },
  // --------------------------------------------------------- Plastiche
  {
    id: "acrilico",
    name: "Plexiglass / acrilico (PMMA)",
    family: "Plastiche",
    difficulty: 2,
    summary: "Plastica rigida trasparente o colorata: insegne, pannelli, lampade.",
    uses: ["Insegne e targhe", "Pannelli e coperchi trasparenti", "Lampade a LED con incisione", "Espositori"],
    props: ["Trasparente o colorato, lucido", "Rigido ma si crepa se forzato", "Colato (cast) e estruso: il colato incide meglio"],
    fit: { cnc: "si", laser: "limitato" },
    how: {
      cnc: [
        "Usa una fresa a un tagliente (monotagliente): scarica il truciolo e non fonde la plastica.",
        "Se il truciolo si scioglie e si incolla, aumenta l'avanzamento o abbassa i giri.",
        "Aria compressa per raffreddare e pulire.",
      ],
      laser: [
        "Con il laser a DIODO (luce blu) il plexiglass trasparente e quello blu NON si tagliano: la luce passa attraverso.",
        "Con il diodo si lavorano solo colori scuri e opachi; i laser CO2 lo tagliano con bordo lucido.",
      ],
    },
    safety: ["Fumo irritante con il laser: aspirazione."],
    finish: "Lascia la pellicola protettiva finché lavori; bordi lucidabili a fiamma o con pasta.",
    needs: ["trasparente", "decorativo"],
    engine: { cnc: "mat_acrylic_3", laser: "mat_acrylic_3" },
  },
  {
    id: "hdpe",
    name: "Polietilene HDPE",
    family: "Plastiche",
    difficulty: 1,
    summary: "Plastica cerosa e resistente: taglieri, guide, parti che scorrono.",
    uses: ["Taglieri", "Guide e pattini scorrevoli", "Contenitori e parti a contatto con acqua"],
    props: ["Resistente agli urti", "Scivoloso (basso attrito)", "Non teme l'acqua"],
    fit: { cnc: "si", laser: "no" },
    how: {
      cnc: [
        "Si fresa molto bene con fresa monotagliente.",
        "È morbido: fissalo bene, tende a muoversi.",
      ],
      laser: ["Sconsigliato: fonde invece di tagliarsi e prende fuoco facilmente."],
    },
    needs: ["resistente", "esterno"],
  },
  {
    id: "pom",
    name: "POM / Delrin (acetalica)",
    family: "Plastiche",
    difficulty: 2,
    summary: "Plastica tecnica liscia e precisa: la scelta per ingranaggi e parti meccaniche.",
    uses: ["Ingranaggi", "Boccole e pattini", "Parti meccaniche di precisione"],
    props: ["Molto stabile e preciso", "Scorrevole e resistente all'usura", "Rigido"],
    fit: { cnc: "si", laser: "no" },
    how: {
      cnc: ["Si fresa in modo eccellente, bordi puliti.", "Fresa monotagliente o a 2 taglienti ben affilata."],
      laser: ["Da evitare: bruciando libera formaldeide."],
    },
    needs: ["precisione", "resistente"],
  },
  {
    id: "policarbonato",
    name: "Policarbonato (PC)",
    family: "Plastiche",
    difficulty: 2,
    summary: "Trasparente come il plexiglass ma quasi indistruttibile.",
    uses: ["Protezioni e schermi", "Coperchi resistenti agli urti"],
    props: ["Praticamente infrangibile", "Si graffia più del plexiglass"],
    fit: { cnc: "si", laser: "no" },
    how: {
      cnc: ["Fresa monotagliente, aria per raffreddare."],
      laser: ["No: brucia male, ingiallisce e libera fumi nocivi."],
    },
    needs: ["trasparente", "resistente"],
  },
  {
    id: "pvc",
    name: "PVC e vinile",
    family: "Plastiche",
    difficulty: 2,
    summary: "Plastica comunissima (tubi, forex, similpelle): MAI al laser.",
    uses: ["Pannelli forex per insegne (con la CNC)"],
    props: ["Contiene cloro"],
    fit: { cnc: "limitato", laser: "no" },
    how: {
      cnc: ["Possibile con aspirazione: la polvere è irritante."],
      laser: [
        "VIETATO: bruciando libera acido cloridrico, tossico per te e corrosivo per la macchina.",
        "Attenzione anche alla similpelle e a molte plastiche \"misteriose\": nel dubbio, non usarle al laser.",
      ],
    },
    safety: ["Laser: rischio grave per la salute e per la macchina."],
    needs: [],
    engine: { cnc: "mat_pvc_3", laser: "mat_pvc_3" },
  },
  // ----------------------------------------------------------- Metalli
  {
    id: "alluminio",
    name: "Alluminio",
    family: "Metalli",
    difficulty: 3,
    summary: "Il metallo più adatto alle CNC da banco rigide: leggero, si fresa bene con le giuste accortezze.",
    uses: ["Staffe e supporti", "Piastre per macchine e robot", "Targhe", "Parti per modellismo"],
    props: ["Leggero e robusto", "Le leghe 6061 e 6082 si fresano bene", "Il truciolo tende a incollarsi alla fresa"],
    fit: { cnc: "limitato", laser: "limitato" },
    how: {
      cnc: [
        "Serve una macchina rigida (es. Makera): sulle 3018 leggere solo incisioni leggere.",
        "Fresa per metalli (1–2 taglienti), passate piccole: circa 0,2 mm per volta.",
        "Aria compressa o lubrificante per evitare che il truciolo si incolli.",
        "Trucioli taglienti e caldi: occhiali sempre, niente mani vicino.",
      ],
      laser: [
        "Il laser a diodo NON taglia né incide l'alluminio nudo (lo riflette).",
        "Può marcare l'alluminio anodizzato (toglie lo strato colorato) o con spray appositi per la marcatura.",
      ],
    },
    safety: ["Trucioli metallici taglienti e caldi: occhiali di protezione."],
    finish: "Sbavatore o lima fine sui bordi, carta abrasiva per la satinatura.",
    needs: ["resistente", "leggero", "precisione", "esterno"],
    engine: { cnc: "mat_aluminium_2" },
  },
  {
    id: "ottone",
    name: "Ottone e rame",
    family: "Metalli",
    difficulty: 3,
    summary: "Metalli teneri e belli: monete, medaglie, targhe e incisioni.",
    uses: ["Monete e medaglie", "Targhe incise", "Gioielli e decorazioni"],
    props: ["L'ottone si fresa in modo pulito", "Il rame è più \"appiccicoso\"", "Pesanti, colore caldo"],
    fit: { cnc: "limitato", laser: "no" },
    how: {
      cnc: [
        "Macchina rigida, passate piccole come per l'alluminio.",
        "L'ottone dà bellissimi risultati con incisioni a V.",
      ],
      laser: ["Il laser a diodo non li lavora: li riflette. Servono laser a fibra."],
    },
    safety: ["Trucioli metallici: occhiali."],
    finish: "Lucidatura con pasta abrasiva.",
    needs: ["decorativo", "precisione"],
  },
  {
    id: "acciaio",
    name: "Acciaio e acciaio inox",
    family: "Metalli",
    difficulty: 3,
    summary: "Molto duro: generalmente NON adatto alle CNC da banco leggere.",
    uses: ["(Con macchine industriali) parti strutturali e utensili"],
    props: ["Molto duro e resistente", "L'inox è ancora più difficile da lavorare"],
    fit: { cnc: "no", laser: "limitato" },
    how: {
      cnc: [
        "Le CNC da banco (3018, Z1) non hanno la rigidità e la potenza necessarie: rischi di rompere frese e macchina.",
        "Per pezzi in acciaio meglio un'officina con fresatrice industriale o il taglio laser/plasma su ordinazione.",
      ],
      laser: [
        "Il diodo non lo incide direttamente; con uno spray per marcatura laser si possono fare scritte permanenti.",
        "I laser a fibra lo marcano direttamente.",
      ],
    },
    needs: ["resistente"],
  },
  // ------------------------------------------------------- Elettronica
  {
    id: "pcb",
    name: "Basette ramate per PCB (FR4)",
    family: "Elettronica",
    difficulty: 3,
    summary: "Vetroresina con uno strato di rame: per fare i tuoi circuiti stampati.",
    uses: ["Circuiti stampati prototipo", "Schede per Arduino/ESP", "Piccole schede di prova"],
    props: ["Rame sottilissimo sopra la vetroresina", "Polvere di vetro irritante", "Spessore tipico 1,6 mm"],
    fit: { cnc: "si", laser: "limitato" },
    how: {
      cnc: [
        "Fresatura di isolamento: una punta a V fine (20–30°) toglie il rame intorno alle piste, pochi centesimi di profondità.",
        "Il piano deve essere perfettamente in bolla: usa la mappatura/auto-livellamento se la macchina ce l'ha (es. Makera).",
        "Poi fori con punte piccole (0,8–1 mm) e ritaglio del contorno con passate leggere.",
        "Il file arriva dal programma di progettazione elettronica (es. KiCad), esportato come contorni.",
      ],
      laser: [
        "Il laser a diodo non toglie bene il rame. Tecnica comune: vernici la basetta, il laser toglie la vernice dove il rame va eliminato, poi incisione chimica (es. persolfato di sodio).",
        "MAI tagliare la vetroresina al laser: fumi tossici.",
      ],
    },
    safety: [
      "Polvere di vetroresina: aspirazione e mascherina FFP2, non soffiarla in giro.",
      "Gli acidi per l'incisione chimica vanno usati con guanti e occhiali, e smaltiti correttamente.",
    ],
    finish: "Pulisci il rame con una gomma abrasiva e proteggilo con flussante o vernice protettiva.",
    needs: ["precisione"],
    engine: { cnc: "mat_fr4_16" },
  },
  // ------------------------------------------------------------- Altri
  {
    id: "cartone",
    name: "Cartone e carta",
    family: "Altri",
    difficulty: 1,
    summary: "Il materiale più economico per provare forme e incastri al laser.",
    uses: ["Prototipi di scatole e incastri", "Biglietti e decorazioni", "Mascherine e sagome"],
    props: ["Economicissimo", "Si incendia facilmente"],
    fit: { laser: "si", cnc: "no" },
    how: {
      laser: [
        "Potenza bassa e velocità alta: brucia in fretta.",
        "Aria compressa (air assist) per evitare fiammate. Non lasciare mai il laser incustodito.",
      ],
      cnc: ["Non adatto: la fresa lo strappa."],
    },
    safety: ["Rischio di incendio: estintore vicino."],
    needs: ["economico"],
    engine: { laser: "mat_cardboard_3" },
  },
  {
    id: "pelle",
    name: "Pelle naturale",
    family: "Altri",
    difficulty: 2,
    summary: "Incisioni e tagli per portafogli, braccialetti, etichette.",
    uses: ["Etichette e patch", "Portachiavi e braccialetti", "Piccola pelletteria"],
    props: ["La pelle conciata al vegetale incide benissimo", "Odore forte durante la lavorazione"],
    fit: { laser: "si", cnc: "no" },
    how: {
      laser: [
        "Solo pelle NATURALE: la similpelle è spesso PVC, vietata.",
        "Incisione con poca potenza: si scurisce molto facilmente.",
      ],
    },
    safety: ["Aspirazione: il fumo ha un odore forte."],
    needs: ["decorativo", "flessibile"],
  },
  {
    id: "ardesia",
    name: "Ardesia, pietra, vetro",
    family: "Altri",
    difficulty: 2,
    summary: "Solo incisione al laser: sottopentola in ardesia, bicchieri decorati.",
    uses: ["Sottopentola e targhe in ardesia", "Decorazioni su bicchieri (con accorgimenti)"],
    props: ["Non si tagliano: si incidono in superficie"],
    fit: { laser: "limitato", cnc: "no" },
    how: {
      laser: [
        "L'ardesia incide bene anche con il diodo: il segno diventa chiaro.",
        "Il vetro trasparente con il diodo è difficile: si usa vernice o nastro scuro sopra come aiuto.",
      ],
    },
    needs: ["decorativo"],
  },
  {
    id: "sughero",
    name: "Sughero",
    family: "Altri",
    difficulty: 1,
    summary: "Leggero e caldo al tatto: sottopentola, bacheche, tappetini, decorazioni.",
    uses: ["Sottobicchieri e sottopentola", "Bacheche e pannelli", "Decorazioni e gadget"],
    props: ["Molto leggero", "Si incide con un bel contrasto marrone", "Friabile sui bordi sottili"],
    fit: { laser: "si", cnc: "limitato" },
    how: {
      laser: [
        "Il diodo lo taglia e lo incide bene; potenza media, air assist per evitare fiammate.",
        "I fogli spessi vanno tagliati in più passate.",
      ],
      cnc: ["Frese affilate e passate leggere: tende a sbriciolarsi sui dettagli piccoli."],
    },
    safety: ["Rischio di incendio: air assist e laser mai incustodito."],
    needs: ["leggero", "decorativo", "economico"],
  },
  {
    id: "feltro",
    name: "Feltro",
    family: "Altri",
    difficulty: 1,
    summary: "Tessuto morbido per decorazioni, portaoggetti, giochi e sagome cucite.",
    uses: ["Decorazioni e addobbi", "Sottopentola morbidi", "Sagome per cucito e feltro creativo"],
    props: [
      "Il feltro di LANA incide e taglia pulito",
      "Il feltro SINTETICO (poliestere) fonde e fa bave",
    ],
    fit: { laser: "si", cnc: "no" },
    how: {
      laser: [
        "Preferisci il feltro di lana: bordi netti. Il sintetico si scioglie e puzza.",
        "Potenza medio-bassa e velocità alta, air assist; una passata basta sui fogli sottili.",
      ],
      cnc: ["Non adatto: il tessuto si impiglia nella fresa."],
    },
    safety: ["Aspirazione: il sintetico libera fumi sgradevoli."],
    needs: ["decorativo", "flessibile", "economico"],
  },
  {
    id: "gomma_timbri",
    name: "Gomma per timbri (laser)",
    family: "Altri",
    difficulty: 2,
    summary: "Gomma apposita per incidere timbri personalizzati al laser.",
    uses: ["Timbri personalizzati", "Matrici per decorare carta e stoffa"],
    props: ["Studiata per il laser", "Fumo denso e odore forte durante l'incisione"],
    fit: { laser: "si", cnc: "no" },
    how: {
      laser: [
        "Usa SOLO gomma venduta come 'laser rubber': altre gomme possono contenere zolfo o cloro, dannosi.",
        "Incisione in profondità a potenza media; aspirazione sempre accesa, il fumo è abbondante.",
      ],
      cnc: ["Non adatto: troppo morbida, si deforma."],
    },
    safety: [
      "Aspirazione obbligatoria: il fumo è intenso.",
      "Mai gomme sconosciute: rischio di gas tossici (cloro/zolfo).",
    ],
    needs: ["decorativo"],
  },
  {
    id: "cera_fresatura",
    name: "Cera da fresatura (modellazione)",
    family: "Altri",
    difficulty: 1,
    summary: "Blocchi di cera dura per fresare prototipi e modelli per gioielleria.",
    uses: ["Modelli per fusione (gioielli)", "Prototipi e stampi di prova", "Esercizi di fresatura"],
    props: ["Si fresa pulita e precisa", "Gli scarti si possono rifondere e riusare"],
    fit: { cnc: "si", laser: "no" },
    how: {
      cnc: [
        "Si lavora facilmente: velocità alte, ottima per imparare la fresatura 3D.",
        "Niente liquido refrigerante: basta soffiare via i trucioli.",
      ],
      laser: ["Non adatto: fonde con il calore."],
    },
    needs: ["precisione", "decorativo"],
  },
  {
    id: "foam_eva",
    name: "Schiuma EVA (foam)",
    family: "Altri",
    difficulty: 2,
    summary: "La gommapiuma dei tappetini e del cosplay: armature, inserti, sagome morbide.",
    uses: ["Cosplay e armature", "Inserti e protezioni per valigette", "Modelli e prototipi leggeri"],
    props: ["Leggera e flessibile", "Con il calore i bordi si arrotondano"],
    fit: { laser: "limitato", cnc: "limitato" },
    how: {
      laser: [
        "Il diodo la taglia ma fonde i bordi e fa fumo: prova su uno scarto, air assist e aspirazione.",
        "Meglio spessori sottili; per i tagli netti molti usano una lama (drag knife) o il taglierino.",
      ],
      cnc: ["Fresa a lama o punte apposite a bassa velocità: tende a strapparsi."],
    },
    safety: ["Aspirazione: i fumi della schiuma fusa sono sgradevoli e irritanti."],
    needs: ["leggero", "flessibile"],
  },
  // --------------------------------------------------------- Filamenti
  {
    id: "pla",
    name: "PLA",
    family: "Filamenti",
    difficulty: 1,
    summary: "Il filamento più facile: si parte da qui.",
    uses: ["Prototipi", "Oggetti decorativi e miniature", "Giocattoli e organizer", "Pezzi per l'Accademia"],
    props: [
      "Facile da stampare, poco deformazione",
      "Rigido ma fragile agli urti",
      "Si ammorbidisce già verso i 55–60 °C: non lasciarlo in auto al sole",
    ],
    fit: { fdm: "si" },
    how: {
      fdm: [
        "Temperature tipiche: ugello 190–220 °C, piatto 50–60 °C (segui quelle sulla bobina).",
        "Ventola di raffreddamento al massimo dopo i primi strati.",
        "Non serve una stampante chiusa.",
      ],
    },
    finish: "Carteggiabile, si vernicia con un fondo per plastica.",
    needs: ["economico", "decorativo"],
  },
  {
    id: "petg",
    name: "PETG",
    family: "Filamenti",
    difficulty: 2,
    summary: "Più robusto del PLA e resistente all'acqua: per pezzi funzionali.",
    uses: ["Supporti e staffe", "Contenitori", "Parti meccaniche leggere", "Oggetti per l'esterno"],
    props: ["Più tenace e meno fragile del PLA", "Resiste meglio al calore (circa 70–80 °C)", "Tende a fare \"fili\" tra le parti"],
    fit: { fdm: "si" },
    how: {
      fdm: [
        "Temperature tipiche: ugello 230–250 °C, piatto 70–85 °C.",
        "Si attacca molto bene, a volte troppo, al piatto liscio: su PEI liscio usa un velo di colla come distaccante.",
        "Ventola più bassa del PLA; i fili si riducono regolando la retrazione.",
      ],
    },
    needs: ["resistente", "esterno", "calore"],
  },
  {
    id: "tpu",
    name: "TPU (flessibile)",
    family: "Filamenti",
    difficulty: 2,
    summary: "Gommoso e flessibile: guarnizioni, cover, piedini antiscivolo.",
    uses: ["Cover e paracolpi", "Guarnizioni e piedini", "Cinturini", "Ruote e parti che assorbono urti"],
    props: ["Elastico, simile alla gomma", "Durezza indicata come Shore (95A è il più comune e facile)"],
    fit: { fdm: "si" },
    how: {
      fdm: [
        "Temperature tipiche: ugello 210–235 °C, piatto 30–60 °C.",
        "Stampa LENTO (circa 15–30 mm/s): il filo morbido si piega nell'estrusore.",
        "Meglio con estrusore diretto (come quello della A1 mini); retrazione ridotta.",
      ],
    },
    needs: ["flessibile"],
  },
  {
    id: "abs",
    name: "ABS",
    family: "Filamenti",
    difficulty: 3,
    summary: "Resistente al calore e lavorabile, ma difficile: serve una stampante chiusa.",
    uses: ["Parti per auto e interni caldi", "Involucri per elettronica", "Pezzi da lisciare con acetone"],
    props: ["Resiste al calore (circa 95–100 °C)", "Si ritira raffreddando: tende a deformarsi (warping)", "Si liscia con vapori di acetone"],
    fit: { fdm: "limitato" },
    how: {
      fdm: [
        "Temperature tipiche: ugello 240–260 °C, piatto 95–110 °C.",
        "Serve una camera chiusa e calda: le stampanti aperte (come la A1 mini) non sono adatte, i pezzi si deformano e si staccano.",
        "Ventola quasi spenta.",
      ],
    },
    safety: ["Libera fumi (stirene) durante la stampa: stanza ventilata, non stamparlo dove dormi."],
    needs: ["calore", "resistente"],
  },
  {
    id: "asa",
    name: "ASA",
    family: "Filamenti",
    difficulty: 3,
    summary: "Come l'ABS ma resiste al sole: il filamento per l'esterno.",
    uses: ["Parti per esterni (giardino, auto, bici)", "Supporti esposti al sole"],
    props: ["Resistente ai raggi UV: non ingiallisce né diventa fragile", "Resiste al calore come l'ABS"],
    fit: { fdm: "limitato" },
    how: {
      fdm: [
        "Temperature tipiche: ugello 240–260 °C, piatto 90–110 °C.",
        "Come l'ABS serve una stampante chiusa: su quelle aperte si deforma.",
      ],
    },
    safety: ["Fumi durante la stampa: ambiente ventilato."],
    needs: ["esterno", "calore", "resistente"],
  },
  {
    id: "nylon",
    name: "Nylon (PA) e filamenti caricati (CF/GF)",
    family: "Filamenti",
    difficulty: 3,
    summary: "Per pezzi tecnici molto resistenti: materiali da esperti.",
    uses: ["Ingranaggi stampati", "Parti meccaniche sotto sforzo", "Attrezzature"],
    props: [
      "Il nylon è tenace ma assorbe umidità dall'aria: va asciugato prima di stampare",
      "Le versioni con fibra di carbonio o vetro (CF/GF) sono rigide ma ABRASIVE",
    ],
    fit: { fdm: "limitato" },
    how: {
      fdm: [
        "Temperature tipiche nylon: ugello 250–280 °C (verifica il massimo della tua stampante).",
        "Asciuga la bobina (essiccatore o forno a bassa temperatura) e conservala con sali disidratanti.",
        "I filamenti caricati consumano gli ugelli in ottone: serve un ugello in acciaio temprato.",
      ],
    },
    needs: ["resistente", "precisione", "calore"],
  },
];

export const FAMILIES: Family[] = ["Legni", "Plastiche", "Metalli", "Elettronica", "Altri", "Filamenti"];
