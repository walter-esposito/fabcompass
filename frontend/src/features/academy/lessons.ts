import type { Process } from "../../types";

// Accademia: percorsi brevi per imparare le basi di CNC, laser e stampa
// 3D con piccoli file di prova generati da FabCompass (engine
// /api/academy/samples/{id}). Ogni lezione: concetti, file da aprire nella
// pagina guidata, cosa fare, quiz con spiegazione.

export interface QuizQuestion {
  q: string;
  options: string[];
  correct: number;
  explain: string;
}

// "base" = percorso «Prima di iniziare» (sicurezza, scelta della macchina)
export type TrackId = Process | "base";

export interface Lesson {
  id: string;
  track: TrackId;
  title: string;
  minutes: number;
  goal: string;
  learn: string[];
  // file di prova da aprire nella pagina guidata (facoltativo)
  sample?: string;
  // strumento da aprire (link diretto con scheda e idea gia' scelte)
  tool?: { to: string; label: string };
  steps: string[];
  quiz: QuizQuestion[];
  make: string; // cosa realizzare davvero sulla macchina (bonus)
}

export interface Track {
  id: TrackId;
  title: string;
  route: string;
  intro: string;
  badge: string;
}

export const TRACKS: Track[] = [
  {
    id: "base",
    title: "Prima di iniziare",
    route: "/guida",
    intro: "Sicurezza in officina e come scegliere la macchina giusta per ogni idea.",
    badge: "Officina sicura",
  },
  {
    id: "cnc",
    title: "CNC",
    route: "/cnc",
    intro: "Dal primo quadrato al tagliere: zero, fresa, velocità, tasche, fresa a V, ponticelli e incastri.",
    badge: "Fresatore",
  },
  {
    id: "laser",
    title: "Laser",
    route: "/laser",
    intro: "Incidere e tagliare in sicurezza: tipi di laser e nanometri, messa a fuoco, potenza, velocità, kerf, foto, scatole a incastro, galvo e MOPA.",
    badge: "Laserista",
  },
  {
    id: "fdm",
    title: "Stampa 3D",
    route: "/fdm",
    intro: "Calibrazione, primo strato, sbalzi e supporti, più colori, foto e gestione delle bobine.",
    badge: "Stampatore",
  },
];

// Punti: ogni risposta giusta al primo colpo, lezione completata, bonus
// per il pezzo realizzato davvero.
export const XP_QUIZ = 10;
export const XP_DONE = 20;
export const XP_MADE = 30;

export const LEVELS: { min: number; name: string }[] = [
  { min: 0, name: "Principiante" },
  { min: 100, name: "Apprendista" },
  { min: 250, name: "Artigiano" },
  { min: 450, name: "Esperto" },
  { min: 700, name: "Maestro" },
];

export const LESSONS: Lesson[] = [
  // ------------------------------------------------------------- CNC
  {
    id: "cnc-1",
    track: "cnc",
    title: "Il primo taglio: un quadrato",
    minutes: 10,
    goal: "Ritagliare un quadrato di 40 mm che misuri davvero 40 mm.",
    learn: [
      "La fresa ha uno spessore: per ottenere il pezzo giusto passa FUORI dalla linea, di metà del suo diametro.",
      "Lo zero X/Y si mette sull'angolo in basso a sinistra del materiale, lo zero Z sulla sua superficie.",
      "Taglio passante = spessore del materiale + qualche decimo, per staccare il pezzo pulito.",
    ],
    sample: "cnc_quadrato",
    steps: [
      "Apri il file di prova: si apre la CNC guidata con il quadrato già caricato.",
      "Scegli MDF 3 mm e misura lo spessore reale.",
      "Lascia solo \"Ritaglia la forma\" con la fresa da 3 mm e i valori consigliati.",
      "Origine: angolo in basso a sinistra. Genera il percorso.",
      "Guarda il risultato: il percorso misura 43 mm, cioè 40 + 3 (il diametro della fresa).",
    ],
    quiz: [
      {
        q: "Perché il percorso della fresa è più grande del quadrato disegnato?",
        options: [
          "È un errore dell'app",
          "La fresa ha un diametro: passa fuori dalla linea di metà diametro, così il pezzo resta di 40 mm",
          "Per lasciare materiale da carteggiare",
        ],
        correct: 1,
        explain:
          "Il centro della fresa gira a 1,5 mm dal bordo (metà dei 3 mm): il bordo tagliente sfiora esattamente la linea e il pezzo esce della misura del disegno.",
      },
      {
        q: "Dove si azzera l'asse Z prima di tagliare?",
        options: [
          "Sul piano della macchina",
          "Sulla superficie del materiale",
          "A metà dello spessore",
        ],
        correct: 1,
        explain:
          "Le profondità del G-code partono dalla superficie del materiale (Z0): con la sonda o con un foglio di carta tra fresa e materiale.",
      },
      {
        q: "Con MDF da 3 mm, quanto deve essere profondo un taglio passante?",
        options: ["2,5 mm", "3 mm esatti", "Circa 3,3 mm"],
        correct: 2,
        explain:
          "Qualche decimo in più dello spessore stacca il pezzo senza lasciare una pellicola, sfiorando appena il piano sacrificale sotto.",
      },
    ],
    make: "Ritaglia il quadrato in MDF e misuralo con un calibro: deve essere 40 mm (±0,2).",
  },
  {
    id: "cnc-2",
    track: "cnc",
    title: "Fori della misura giusta",
    minutes: 10,
    goal: "Capire perché nei fori la fresa gira dentro e quando un foro è troppo piccolo.",
    learn: [
      "Le forme dentro un'altra forma sono fori: la fresa passa DENTRO la linea, così il foro resta della misura giusta.",
      "Un foro più piccolo della fresa non si può ritagliare: serve una fresa più piccola o una punta.",
    ],
    sample: "cnc_piastra_foro",
    steps: [
      "Apri il file: piastra 50×30 mm con un foro da 10 mm.",
      "Ritaglia la forma con la fresa da 3 mm e genera.",
      "Nell'anteprima guarda il foro: il percorso gira a 3,5 mm dal centro (5 − 1,5).",
    ],
    quiz: [
      {
        q: "In un foro da 10 mm con fresa da 3 mm, dove passa il centro della fresa?",
        options: ["A 5 mm dal centro", "A 3,5 mm dal centro", "A 6,5 mm dal centro"],
        correct: 1,
        explain:
          "Nei fori la fresa resta dentro: raggio del foro (5) meno raggio della fresa (1,5) = 3,5 mm. A 6,5 mm il foro verrebbe di 13 mm.",
      },
      {
        q: "Cosa succede con un foro da 2 mm e una fresa da 3 mm?",
        options: [
          "Viene un foro da 3 mm",
          "Il foro viene saltato e l'app avvisa: serve una fresa più piccola o una punta",
          "La fresa si rompe sempre",
        ],
        correct: 1,
        explain:
          "La fresa non ci entra: FabCompass salta quel foro e lo segnala negli avvisi, invece di allargarlo senza dirtelo.",
      },
    ],
    make: "Taglia la piastra e prova a infilare nel foro una vite M10 o un tondino da 10 mm.",
  },
  {
    id: "cnc-3",
    track: "cnc",
    title: "Passate e profondità",
    minutes: 8,
    goal: "Capire perché la fresa scende a strati e come cambiano tempo e sforzo.",
    learn: [
      "La fresa non scende tutta in una volta: lavora a passate, come gli strati di una stampa 3D al contrario.",
      "Passate più sottili = meno sforzo sulla fresa e sulla macchina, ma più tempo.",
    ],
    sample: "cnc_piastra_foro",
    steps: [
      "Apri di nuovo la piastra con il foro.",
      "In \"Ritaglia la forma\" apri Avanzate e porta \"Per passata\" da 1 a 0,5 mm.",
      "Genera e confronta: le passate passano da 4 a 7 (3,3 ÷ 0,5 = 6,6 → 7) e il tempo stimato cresce.",
      "Premi \"Torna ai consigliati\" per ripristinare i valori prudenti.",
    ],
    quiz: [
      {
        q: "Profondità 3,3 mm con passate da massimo 1 mm: quante passate fa la fresa?",
        options: ["3", "4", "33"],
        correct: 1,
        explain: "3,3 ÷ 1 = 3,3 → servono 4 passate uguali da 0,825 mm.",
      },
      {
        q: "Perché è meglio fare più passate sottili con una fresa piccola?",
        options: [
          "Per consumare più corrente",
          "Per ridurre lo sforzo: meno vibrazioni, meno rischio di rompere la fresa",
          "Non serve, una passata è sempre meglio",
        ],
        correct: 1,
        explain:
          "Una fresa da 3 mm è sottile: togliere poco materiale per volta la fa lavorare fresca e precisa.",
      },
    ],
    make: "Taglia la stessa piastra con passate da 0,5 mm e confronta bordo e rumore.",
  },
  {
    id: "cnc-4",
    track: "cnc",
    title: "Incidere un disegno",
    minutes: 8,
    goal: "Incidere una stella con la punta a V, senza ritagliarla.",
    learn: [
      "L'incisione segue la linea esattamente, senza spostarsi di metà fresa.",
      "Pochi decimi di profondità bastano: con la punta a V più scendi, più la linea si allarga.",
    ],
    sample: "cnc_stella",
    steps: [
      "Apri la stella e scegli solo \"Incidi le linee\" con il V-bit.",
      "Lascia la profondità consigliata (0,5 mm) e genera.",
    ],
    quiz: [
      {
        q: "Durante l'incisione dove passa la punta?",
        options: [
          "Esattamente sulla linea del disegno",
          "Fuori dalla linea di metà diametro",
          "Dentro la linea di metà diametro",
        ],
        correct: 0,
        explain:
          "La compensazione serve per ritagliare un pezzo della misura giusta. L'incisione invece \"disegna\" proprio sulla linea.",
      },
      {
        q: "Con una punta a V, cosa succede se incidi più a fondo?",
        options: ["La linea diventa più larga", "La linea resta uguale", "La linea diventa più sottile"],
        correct: 0,
        explain: "La punta è un cono: più scende, più è larga nel punto in cui tocca la superficie.",
      },
    ],
    make: "Incidi la stella su un ritaglio di legno o MDF.",
  },
  {
    id: "cnc-5",
    track: "cnc",
    title: "Forare con la punta",
    minutes: 8,
    goal: "Fare 4 fori da 3 mm con la punta, a beccate.",
    learn: [
      "Con l'operazione Fori la punta scende al centro di ogni cerchio del disegno.",
      "Scende a piccoli passi e risale per scaricare il truciolo (beccate): la punta non si scalda.",
      "Il foro viene del diametro della punta, non del cerchio disegnato.",
    ],
    sample: "cnc_fori",
    steps: [
      "Apri la piastra con 4 fori da 3 mm.",
      "Scegli \"Fai i fori\" con la punta da 3 mm e \"Ritaglia la forma\" con la fresa.",
      "Genera: prima i fori, poi il ritaglio del contorno (i fori piccoli li fa la punta).",
    ],
    quiz: [
      {
        q: "Perché la punta risale durante la foratura?",
        options: [
          "Per scaricare il truciolo ed evitare che la punta si surriscaldi o si incastri",
          "Per misurare il foro",
          "Per cambiare utensile",
        ],
        correct: 0,
        explain: "È la foratura a beccate (peck drilling): il truciolo esce e la punta lavora fresca.",
      },
      {
        q: "Perché il ritaglio del contorno si fa per ULTIMO?",
        options: [
          "Perché è più veloce",
          "Finché il pezzo non è staccato resta fermo: forare o incidere un pezzo già libero lo farebbe muovere",
          "È indifferente",
        ],
        correct: 1,
        explain:
          "Il pezzo è tenuto fermo dal materiale intorno: le lavorazioni interne vanno fatte prima di staccarlo.",
      },
    ],
    make: "Fora e ritaglia la piastra, poi prova delle viti M3 nei fori.",
  },
  {
    id: "cnc-6",
    track: "cnc",
    title: "Progetto: portachiavi",
    minutes: 15,
    goal: "Un progetto completo: incisione + foro + ritaglio, con i colori delle linee.",
    learn: [
      "Nel disegno le linee rosse sono da ritagliare e quelle blu da incidere: ogni operazione lavora solo sulle sue.",
      "Più operazioni = più utensili: la macchina si ferma per il cambio, poi rifai lo zero Z con l'utensile nuovo.",
    ],
    sample: "cnc_portachiavi",
    steps: [
      "Apri il portachiavi: contorno e foro sono rossi, la stella è blu.",
      "Scegli \"Incidi le linee\" (V-bit) e \"Ritaglia la forma\" (fresa da 3 mm).",
      "Genera: prima l'incisione della stella, poi foro e contorno.",
      "Completa la checklist di sicurezza.",
    ],
    quiz: [
      {
        q: "Nel file del portachiavi, perché la stella non viene ritagliata?",
        options: [
          "Perché è troppo piccola",
          "Perché è blu: le linee blu sono solo da incidere",
          "Perché è un errore",
        ],
        correct: 1,
        explain:
          "È la stessa convenzione dei software laser (es. LightBurn): rosso = taglio, blu = incisione.",
      },
      {
        q: "Dopo il cambio utensile cosa devi rifare?",
        options: ["Lo zero X/Y", "Lo zero Z con l'utensile nuovo", "Niente"],
        correct: 1,
        explain:
          "Ogni utensile ha una lunghezza diversa: X/Y non cambiano, ma la Z va riazzerata sulla superficie.",
      },
    ],
    make: "Realizza il portachiavi in MDF o compensato da 3 mm.",
  },
  {
    id: "cnc-7",
    track: "cnc",
    title: "Il profilo di taglio per materiale",
    minutes: 10,
    goal: "Capire cosa compone un profilo di taglio e perché cambia col materiale.",
    learn: [
      "Il profilo di taglio è una ricetta: taglio passante (spessore + 0,3 mm), utensile, avanzamento (mm/min), profondità per passata e numero di passate.",
      "Ogni materiale ha i suoi limiti: il compensato si taglia a 800 mm/min, il MDF a 600, l'alluminio a 500 con max 0,2 mm per passata.",
      "Avanzamento, profondità per passata e passate si bilanciano: più veloce, più sottile deve essere ogni passata.",
    ],
    sample: "cnc_taglio_materiale",
    steps: [
      "Apri il taglio di prova: si apre la CNC guidata con il ritaglio già caricato (un rettangolo 40×28 con un foro tondo e un riquadro da incidere).",
      "Scegli MDF 3 mm e \"Ritaglia la forma\" con la fresa da 3 mm.",
      "Guarda i valori consigliati e la loro spiegazione: avanzamento 600 mm/min, passate da 1 mm, profondità 3,3 mm.",
      "Cambia il materiale in alluminio: i consigliati diventano 500 mm/min e 0,2 mm per passata. Genera e confronta passate e tempo stimato.",
    ],
    quiz: [
      {
        q: "Cosa compone il profilo di taglio?",
        options: [
          "Solo la potenza della macchina",
          "Materiale, utensile, avanzamento, profondità per passata e numero di passate",
          "Il colore delle linee",
        ],
        correct: 1,
        explain: "È la ricetta completa: cambiando uno di questi valori cambia il risultato sul tavolo.",
      },
      {
        q: "Perché l'alluminio si lavora con passate da massimo 0,2 mm?",
        options: [
          "Perché il metallo è duro: poco truciolo per volta la fresa lavora senza deformarsi",
          "Perché è più bello",
          "È un errore del software",
        ],
        correct: 0,
        explain: "Le frese per metalli sono sottili: togliere poco per volta evita che la fresa si pieghi o si rompa.",
      },
      {
        q: "Perché il MDF si taglia a 600 mm/min e non a 800?",
        options: [
          "Perché il materiale indica un massimo più prudente: FabCompass sceglie il valore più basso tra fresa e materiale",
          "Perché la macchina è lenta",
          "Niente, si può tagliare a 800",
        ],
        correct: 0,
        explain: "Ogni materiale indica il massimo consigliato: FabCompass sceglie automaticamente il valore più prudente.",
      },
    ],
    make: "Taglia un rettangolo in MDF con il profilo consigliato e misura il pezzo: deve uscire della misura del disegno.",
  },
  {
    id: "cnc-8",
    track: "cnc",
    title: "Gestire e correggere il profilo",
    minutes: 10,
    goal: "Correggere il profilo di taglio leggendo il risultato di una prova su scarto.",
    learn: [
      "I valori consigliati sono un punto di partenza prudente: se il taglio non convince, si correggono in \"Avanzate\" un valore alla volta.",
      "Il bordo scheggiato o bruciato si corregge con avanzamento o profondità per passata più bassi; le code agli angoli con avanzamento più lento.",
      "Il materiale non è mai uguale: prima del pezzo vero si rifà un taglio di prova e si annotano i valori che funzionano.",
    ],
    sample: "cnc_test_corrivo",
    steps: [
      "Apri il test di corrivo: si apre la CNC guidata con il test già caricato (strisce, un quadrato, un cerchio e un angolo a L).",
      "Con i valori consigliati fai un taglio di prova su uno scarto dello stesso materiale.",
      "Osserva il bordo: è pulito, scheggiato, bruciato, con code agli angoli?",
      "Apri Avanzate e correggi un valore alla volta (avanzamento, profondità per passata), poi ritaglia il test.",
      "Quando il bordo è pulito annota i valori vinti: la prossima volta parti da lì. \"Torna ai consigliati\" riporta i valori prudenti.",
    ],
    quiz: [
      {
        q: "Il bordo del taglio è scheggiato. Cosa provi per primo?",
        options: [
          "Avanzamento o profondità per passata più bassi",
          "Più potenza alla fresa",
          "Una fresa più grande",
        ],
        correct: 0,
        explain: "Meno materiale strappato per volta = bordo più pulito; si compensa con più passate, un po' più lente.",
      },
      {
        q: "Dopo aver corretto i valori, cosa si fa prima del pezzo vero?",
        options: [
          "Si passa subito al pezzo vero",
          "Si taglia un altro scarto per verificare: costa poco e salva il pezzo",
          "Si torna ai valori consigliati",
        ],
        correct: 1,
        explain: "La prova su scarto è il passo che separa una calibrazione da un errore: l'ultimo test si fa sempre sul materiale di scarto.",
      },
      {
        q: "A cosa serve annotare i valori che funzionano per materiale?",
        options: [
          "A ripartire già dai valori giusti la prossima volta, invece di ricominciare dai consigliati",
          "A velocizzare la macchina",
          "A niente",
        ],
        correct: 0,
        explain: "Il profilo si calibra una volta per materiale e spessore: dopo, ogni pezzo parte dalla ricetta che ha già funzionato.",
      },
    ],
    make: "Correggi il profilo del tuo materiale con il test di scarto e ritaglia un pezzo vero: bordo pulito, misure giuste.",
  },
  // ----------------------------------------------------------- Laser
  {
    id: "laser-10",
    track: "laser",
    title: "Che laser hai? Colori e nanometri",
    minutes: 10,
    goal: "Riconoscere il tipo di laser dalla lunghezza d'onda e capire cosa cambia: materiali, occhiali e sicurezza.",
    learn: [
      "La lunghezza d'onda, in nanometri (nm), è il «colore» della luce del laser. Decide quali materiali la assorbono, e quindi si incidono, e quali la lasciano passare o la riflettono.",
      "Diodo blu, 445-455 nm: il più diffuso fra i laser da hobby, come il Mecpow X5 Pro. Luce blu visibile. Va bene su legno, cartone, pelle, sughero, plexiglass scuro, ardesia e alluminio anodizzato; il trasparente lo attraversa.",
      "Infrarosso a 1064 nm: laser a fibra, MOPA e moduli a diodo infrarosso. Luce invisibile. Sono fatti per metalli e molte plastiche; il MOPA regola anche la durata degli impulsi e fa i colori sull'acciaio.",
      "CO2, 10 600 nm: infrarosso lontano, invisibile. Taglia bene il legno spesso e il plexiglass trasparente e satina il vetro; sui metalli nudi non incide.",
      "UV a 355 nm e verde a 532 nm: laser «freddi», per marcature fini su plastica e vetro e per i disegni dentro i blocchi di cristallo K9.",
      "Gli occhiali proteggono solo dalle lunghezze d'onda scritte sopra (per esempio «190-540 nm OD6+»): quelli per il blu non proteggono dall'infrarosso e viceversa. Con i laser invisibili il rischio è maggiore, perché il raggio non si vede.",
    ],
    steps: [
      "Leggi l'etichetta del laser o il manuale: trovi la potenza (W) e la lunghezza d'onda (nm).",
      "Controlla gli occhiali: sull'astina c'è scritto per quali nm proteggono e con che densità ottica (OD). Il tuo laser deve essere compreso.",
      "In FabCompass, nella pagina Laser, accanto al nome della macchina trovi i suoi nm; se mancano, FabCompass considera un diodo blu.",
      "Scegli un materiale nell'elenco: se il tuo laser non lo lavora, FabCompass te lo dice prima di preparare il lavoro.",
    ],
    quiz: [
      {
        q: "Un laser a diodo blu da 445 nm incide il plexiglass trasparente?",
        options: [
          "Sì, a piena potenza",
          "No: la luce blu lo attraversa senza scaldarlo",
          "Sì, ma solo lentamente",
        ],
        correct: 1,
        explain: "Il trasparente non assorbe il blu: il raggio passa e rischia di bruciare il piano sotto. Con il diodo si usa il plexiglass nero o colorato scuro.",
      },
      {
        q: "Gli occhiali per il laser blu (445 nm) vanno bene con un laser a fibra da 1064 nm?",
        options: [
          "Sì, gli occhiali laser sono tutti uguali",
          "No: devono riportare anche i 1064 nm",
          "Sì, se sono più scuri",
        ],
        correct: 1,
        explain: "Ogni lente filtra solo alcune lunghezze d'onda: deve esserci scritta quella del tuo laser, con una densità ottica adeguata.",
      },
      {
        q: "Perché i laser a fibra sono adatti ai metalli?",
        options: [
          "Perché i metalli assorbono bene l'infrarosso a 1064 nm e la fibra concentra l'energia in impulsi brevissimi",
          "Perché sono più grandi",
          "Perché usano un gas",
        ],
        correct: 0,
        explain: "A 1064 nm il metallo assorbe molto più che con il blu, e gli impulsi brevi e potenti lo fondono o lo colorano in un punto piccolissimo.",
      },
    ],
    make: "Attacca al laser un'etichetta con potenza, nanometri e gli occhiali da usare.",
  },
  {
    id: "laser-1",
    track: "laser",
    title: "Prima incisione: un cerchio",
    minutes: 8,
    goal: "Incidere un cerchio di 30 mm in sicurezza.",
    learn: [
      "Servono occhiali specifici per la lunghezza d'onda del tuo laser: quelli normali o da sole non proteggono.",
      "Il raggio deve essere a fuoco sulla superficie, altrimenti non incide.",
      "Incisione = veloce e con poca potenza.",
    ],
    sample: "laser_cerchio",
    steps: [
      "Apri il cerchio: si apre il laser guidato.",
      "Scegli MDF 3 mm e lascia solo \"Incidi le linee\" con i valori consigliati.",
      "Genera e guarda l'anteprima.",
    ],
    quiz: [
      {
        q: "Gli occhiali da sole proteggono dal raggio laser?",
        options: ["Sì, se sono scuri", "No, servono occhiali certificati per quella lunghezza d'onda", "Sì, se polarizzati"],
        correct: 1,
        explain: "Solo occhiali con protezione certificata per la lunghezza d'onda del laser (es. 450 nm per i diodi blu).",
      },
      {
        q: "Perché il PVC non si lavora mai al laser?",
        options: [
          "Perché si scioglie",
          "Perché bruciando libera gas di cloro tossici e corrosivi (anche per la macchina)",
          "Perché è troppo duro",
        ],
        correct: 1,
        explain: "Il PVC contiene cloro: il fumo è nocivo per te e corrode le parti metalliche del laser.",
      },
    ],
    make: "Incidi il cerchio su un ritaglio di MDF o compensato.",
  },
  {
    id: "laser-2",
    track: "laser",
    title: "Tagliare: un quadrato",
    minutes: 8,
    goal: "Tagliare un quadrato di 30 mm e capire potenza e velocità.",
    learn: [
      "Taglio = lento e a piena potenza; se non attraversa, si abbassa la velocità.",
      "Il raggio brucia una piccola striscia di materiale: si chiama kerf.",
    ],
    sample: "laser_quadrato",
    steps: [
      "Apri il quadrato e scegli solo \"Taglia la forma\".",
      "Lascia i valori consigliati e genera.",
    ],
    quiz: [
      {
        q: "Il taglio non attraversa il materiale. Cosa provi per primo?",
        options: ["Aumento la velocità", "Abbasso la velocità (più tempo sullo stesso punto)", "Tolgo la messa a fuoco"],
        correct: 1,
        explain: "Più lento = più energia per millimetro. In alternativa si fanno più passaggi.",
      },
      {
        q: "Cos'è il kerf?",
        options: [
          "La larghezza del materiale bruciato dal raggio",
          "Lo spessore del materiale",
          "La potenza del laser",
        ],
        correct: 0,
        explain: "Di solito è qualche decimo di millimetro: FabCompass sposta il taglio di metà kerf per mantenere le misure.",
      },
    ],
    make: "Taglia il quadrato e misuralo con un calibro.",
  },
  {
    id: "laser-3",
    track: "laser",
    title: "Test del kerf: quadrato con foro",
    minutes: 10,
    goal: "Misurare il kerf reale del tuo laser con un pezzo di prova.",
    learn: [
      "Nel foro il taglio viene spostato verso l'interno, sul contorno verso l'esterno.",
      "Misurando pezzo e foro scopri il kerf reale del tuo laser su quel materiale: annotalo per i lavori di precisione.",
    ],
    sample: "laser_kerf",
    steps: [
      "Apri il test kerf: quadrato da 30 mm con foro da 10 mm.",
      "Scegli \"Taglia la forma\" e genera.",
    ],
    quiz: [
      {
        q: "Il quadrato tagliato misura 29,8 mm invece di 30. Cosa significa?",
        options: [
          "Il kerf reale è più largo di quello impostato: va aggiornato",
          "Il materiale si è ristretto",
          "La macchina è rotta",
        ],
        correct: 0,
        explain:
          "Il raggio ha bruciato più del previsto. Con il valore reale del kerf le misure tornano giuste.",
      },
    ],
    make: "Taglia il test, misura quadrato e foro, annota il kerf del tuo materiale.",
  },
  {
    id: "laser-4",
    track: "laser",
    title: "Progetto: sottobicchiere",
    minutes: 15,
    goal: "Incisione + taglio in un solo lavoro, con i colori delle linee.",
    learn: [
      "Linee blu = incisione, linee rosse = taglio.",
      "Si incide sempre PRIMA di tagliare: un pezzo già staccato può spostarsi o cadere.",
    ],
    sample: "laser_sottobicchiere",
    steps: [
      "Apri il sottobicchiere da 90 mm: cerchio esterno rosso, anello e stella blu.",
      "Scegli \"Incidi le linee\" e \"Taglia la forma\".",
      "Genera: prima l'incisione, poi il taglio. Completa la checklist.",
    ],
    quiz: [
      {
        q: "Perché si incide prima di tagliare?",
        options: [
          "Perché il pezzo, una volta staccato, può spostarsi e l'incisione verrebbe storta",
          "Per risparmiare energia",
          "È indifferente",
        ],
        correct: 0,
        explain: "Il pezzo resta fermo finché è attaccato al foglio: tutto ciò che sta dentro va fatto prima.",
      },
    ],
    make: "Realizza il sottobicchiere in compensato da 3 mm.",
  },
  {
    id: "laser-5",
    track: "laser",
    title: "Centratura e origine",
    minutes: 10,
    goal: "Centrare il materiale e verificare che il laser parta dal punto giusto.",
    learn: [
      "Il laser lavora da un'origine: se il materiale non è centrato, il pezzo esce spostato o tagliato nel punto sbagliato.",
      "Il test di centratura ha una croce al centro e quattro segni negli angoli: misurandoli verifici dove sono finiti taglio e incisione.",
      "L'origine (lo zero) si sceglie in \"Dove si trova lo zero?\": o sull'angolo in basso a sinistra del materiale, o sullo zero del disegno.",
      "Le xTool D1 e D1 Pro mandate in Wi‑Fi partono invece da dove si trova la testa: prima di tutto porti la croce rossa sull'angolo in alto a sinistra del pezzo.",
    ],
    sample: "laser_centraggio",
    steps: [
      "Apri il test di centratura: si apre il laser guidato con il test già caricato (un quadrato da 30 mm, una croce al centro e quattro segni negli angoli).",
      "Centra il materiale nel letto e, in \"Dove si trova lo zero?\", scegli l'angolo in basso a sinistra del materiale.",
      "Attiva \"Taglia la forma\" per il quadrato e \"Incidi le linee\" per la croce e i segni. Genera.",
      "Esegui il lavoro: il quadrato viene tagliato e la croce e i quattro segni incisi.",
      "Misura con il calibro: la croce deve stare al centro e i segni a 3 mm dai bordi; se non è così, ricentra il materiale e rifai il test.",
    ],
    quiz: [
      {
        q: "Dove metti lo zero per il test di centratura?",
        options: [
          "In mezzo al materiale",
          "Sull'angolo in basso a sinistra del materiale, dove parte il lavoro",
          "Non serve lo zero al laser",
        ],
        correct: 1,
        explain: "Il laser parte dall'origine: con lo zero sull'angolo in basso a sinistra il quadrato e i segni escono nel punto giusto rispetto al materiale.",
      },
      {
        q: "A che distanza dai bordi escono i quattro segni del test?",
        options: ["3 mm", "15 mm", "5 mm"],
        correct: 0,
        explain: "I quattro segni sono a 3 mm dai bordi: misurandoli da ogni angolo controlli che taglio e incisione siano centrati e alla giusta scala.",
      },
      {
        q: "Mandi un lavoro a una xTool D1 Pro in Wi‑Fi. Dove metti la testa prima di partire?",
        options: ["Con la croce rossa sull'angolo in alto a sinistra del pezzo", "Al centro del piano", "Non importa, sa da sola dov'è il pezzo"],
        correct: 0,
        explain: "Sulla xTool il lavoro parte dalla posizione della testa: l'angolo in alto a sinistra del disegno cade sotto la croce rossa. Il riquadro ti fa vedere dove andrà.",
      },
    ],
    make: "Centra un foglio, esegui il test di centratura e misura: croce al centro e segni a 3 mm dai bordi.",
  },
  {
    id: "laser-6",
    track: "laser",
    title: "Potenza e velocità per materiale",
    minutes: 10,
    goal: "Scegliere potenza e velocità di incisione e taglio leggendo la griglia di prova.",
    learn: [
      "Ogni materiale ha la sua coppia di potenza e velocità: il cartone si taglia a poca potenza e velocità alta, l'MDF serve più potenza e meno velocità.",
      "La «Prova materiale» incide una griglia: ogni casella ha la sua potenza e la sua velocità, così si confrontano sulla stessa lastra.",
      "Troppa potenza brucia e allarga il taglio (kerf); poca potenza non attraversa o incide solo in superficie.",
      "I valori consigliati sono prudenti: si parte da lì e si sale a piccoli passi finché l'incisione o il taglio è pulito.",
    ],
    tool: { to: "/laser?tab=prova", label: "Apri la «Prova materiale»" },
    steps: [
      "Apri la «Prova materiale»: la griglia ha una riga per ogni potenza e una colonna per ogni velocità, con i valori incisi accanto.",
      "Scegli il laser e il materiale (per esempio MDF 3 mm o cartone) e lascia «Incisione».",
      "Incidi la griglia su un ritaglio e osserva: la casella giusta è scura e uniforme, senza bruciature.",
      "Se tutte sono deboli, rifalla con potenze più alte o velocità più basse e confronta sulla stessa lastra.",
      "Per il taglio scegli «Taglio»: la casella giusta è la più veloce che cade da sola. Poi misura il kerf come nel test dedicato.",
    ],
    quiz: [
      {
        q: "Come si sceglie la potenza giusta dalla «Prova materiale»?",
        options: [
          "La potenza massima, così è sicuro",
          "La più bassa che incide o taglia pulito",
          "A caso, il laser è sempre uguale",
        ],
        correct: 1,
        explain: "Si sale di poco in poco dai valori prudenti fino al primo punto in cui il lavoro è pulito: sopra si brucia, sotto non si taglia.",
      },
      {
        q: "Per tagliare cartone sottile conviene usare…",
        options: [
          "Poca potenza e velocità alta",
          "Potenza massima e velocità bassissima",
          "Sempre la stessa coppia dell'MDF",
        ],
        correct: 0,
        explain: "Il cartone è sottile e si incendia facilmente: poca potenza, aria compressa e velocità alta lo tagliano senza bruciarlo.",
      },
      {
        q: "Il bordo è annerito e il taglio è più largo del previsto: che effetto?",
        options: ["Poca potenza", "Potenza in eccesso", "Messa a fuoco sbagliata"],
        correct: 1,
        explain: "L'annerimento e il kerf largo sono il segno classico di potenza (o di una velocità troppo bassa): si scende fino al bordo pulito.",
      },
    ],
    make: "Realizza un pezzo nel tuo materiale con la coppia vinta dalla matrice: bordo pulito, senza bruciature.",
  },
  // ------------------------------------------------------- Stampa 3D
  {
    id: "fdm-1",
    track: "fdm",
    title: "Cubo di calibrazione 20 mm",
    minutes: 15,
    goal: "Stampare un cubo e verificare che la stampante sia precisa.",
    learn: [
      "Lo slicer \"affetta\" il modello in strati e calcola il percorso dell'ugello.",
      "Un cubo da 20 mm misurato con il calibro dice se la stampante è calibrata.",
    ],
    sample: "fdm_cubo",
    steps: [
      "Apri il cubo: si apre la stampa 3D guidata.",
      "Scegli la stampante, supporti \"auto\" (qui non servono) e genera.",
      "Guarda l'anteprima strato per strato e il tempo stimato.",
    ],
    quiz: [
      {
        q: "Cosa fa lo slicer?",
        options: [
          "Divide il modello in strati e calcola il percorso dell'ugello",
          "Ripara la stampante",
          "Colora il modello",
        ],
        correct: 0,
        explain: "Il risultato è il G-code: le istruzioni movimento per movimento per la stampante.",
      },
      {
        q: "Il cubo misura 20,4 mm su X e 20 mm su Y. Cosa indica?",
        options: [
          "Una piccola sovra-estrusione o un asse X da calibrare",
          "Che il modello era sbagliato",
          "Niente, è perfetto",
        ],
        correct: 0,
        explain: "Su un cubo di calibrazione, differenze di qualche decimo indicano flusso o passi motore da regolare.",
      },
    ],
    make: "Stampa il cubo e misura X, Y e Z con un calibro.",
  },
  {
    id: "fdm-2",
    track: "fdm",
    title: "Il primo strato",
    minutes: 10,
    goal: "Imparare a riconoscere un buon primo strato.",
    learn: [
      "Il primo strato deve essere ben schiacciato e attaccato: se fallisce, fallisce tutta la stampa.",
      "Piatto pulito (alcol isopropilico) e distanza ugello-piatto corretta sono le chiavi.",
      "Prima di stampare molte stampanti possono livellare il piatto da sole: toccano il piatto in tanti punti e correggono l'altezza dove non è dritto. In FabCompass lo scegli in «Prima di stampare», accanto a «Avvia stampa», insieme alla calibrazione del flusso.",
    ],
    sample: "fdm_primo_strato",
    steps: [
      "Apri la piastrina 40×40×0,6 mm: sono appena 3 strati.",
      "Genera e stampa guardando da vicino.",
      "Se il primo strato è più schiacciato da una parte che dall'altra, prima di ristamparla accendi «Livellamento del piatto» in «Prima di stampare».",
    ],
    quiz: [
      {
        q: "Le linee del primo strato sono tonde e separate tra loro. Cosa significa?",
        options: [
          "L'ugello è troppo lontano dal piatto",
          "L'ugello è troppo vicino",
          "È perfetto",
        ],
        correct: 0,
        explain: "Un buon primo strato ha linee leggermente schiacciate che si toccano formando una superficie liscia.",
      },
      {
        q: "Con cosa si pulisce il piatto prima di stampare?",
        options: ["Acqua e sapone dei piatti o alcol isopropilico", "Olio", "Niente, non serve"],
        correct: 0,
        explain: "Grasso e ditate impediscono l'adesione. Molti piatti PEI si lavano anche con acqua e sapone.",
      },
      {
        q: "Il primo strato viene bene a sinistra e troppo sottile a destra. Cosa accendi in «Prima di stampare»?",
        options: ["Livellamento del piatto", "Controllo delle vibrazioni", "Il timelapse"],
        correct: 0,
        explain: "Il livellamento misura il piatto in tanti punti e corregge l'altezza dove non è dritto. Le vibrazioni riguardano le onde sulle pareti, non il primo strato.",
      },
    ],
    make: "Stampa la piastrina: deve uscire liscia, senza buchi tra le linee.",
  },
  {
    id: "fdm-3",
    track: "fdm",
    title: "Sbalzi e supporti",
    minutes: 15,
    goal: "Capire quando servono i supporti.",
    learn: [
      "Uno sbalzo è una parte che sporge nel vuoto: la plastica non può essere depositata sull'aria.",
      "Fino a circa 45° di inclinazione si stampa senza supporti; i ponti orizzontali sporgenti ne hanno bisogno.",
    ],
    sample: "fdm_sbalzo",
    steps: [
      "Apri la \"T\": un pilastro con un'ala orizzontale che sporge di 15 mm per lato.",
      "Genera prima con supporti \"off\", poi \"on\": confronta anteprima e tempo.",
    ],
    quiz: [
      {
        q: "Perché le ali della T hanno bisogno di supporti?",
        options: [
          "Perché sporgono orizzontali nel vuoto: sotto non c'è niente su cui depositare la plastica",
          "Perché sono troppo sottili",
          "Non ne hanno bisogno",
        ],
        correct: 0,
        explain: "Uno sbalzo orizzontale a 90° non si regge: i supporti fanno da impalcatura e poi si staccano.",
      },
      {
        q: "Fino a che inclinazione, di solito, si stampa senza supporti?",
        options: ["Circa 45°", "Circa 80°", "Solo pareti verticali"],
        correct: 0,
        explain: "È la regola dei 45°: ogni strato si appoggia per metà su quello sotto.",
      },
    ],
    make: "Stampa la T con i supporti e staccali.",
  },
  {
    id: "fdm-4",
    track: "fdm",
    title: "Progetto: gancio a L",
    minutes: 20,
    goal: "Capire come l'orientamento cambia la resistenza del pezzo.",
    learn: [
      "Un pezzo stampato è più debole tra uno strato e l'altro.",
      "Si orienta il pezzo in modo che lo sforzo non tenda a separare gli strati.",
    ],
    sample: "fdm_gancio",
    steps: [
      "Apri il gancio a L, genera e osserva come è disposto sul piatto.",
      "Pensa: dove si spezzerebbe se lo carichi con un peso?",
    ],
    quiz: [
      {
        q: "Dove è più debole un pezzo stampato in 3D?",
        options: [
          "Tra uno strato e l'altro (le linee di strato)",
          "Al centro di ogni strato",
          "È uguale in tutte le direzioni",
        ],
        correct: 0,
        explain: "L'adesione tra strati è il punto debole: per questo l'orientamento conta quanto il disegno.",
      },
    ],
    make: "Stampa il gancio e prova ad appenderci qualcosa di leggero.",
  },
  {
    id: "fdm-5",
    track: "fdm",
    title: "Calibrazione di temperatura e flusso",
    minutes: 10,
    goal: "Trovare la temperatura giusta del filamento con una torre di calibrazione e verificare il flusso.",
    learn: [
      "Ogni filamento ha la sua temperatura di stampa: PLA circa 190-220 °C, PETG 230-250 °C, ABS 240-260 °C: pochi gradi cambiano superficie e resistenza.",
      "La torre di calibrazione ripete la stessa forma su gradini diversi: si cerca il gradino con pareti piene, bordi netti e senza fili.",
      "Il flusso si verifica misurando: un blocco che esce più largo o più sottile del disegno indica flusso alto o basso.",
      "Il primo strato deve stare piatto: se si stacca, il piatto è troppo freddo o l'ugello è troppo lontano.",
    ],
    sample: "fdm_torre_temperatura",
    steps: [
      "Apri la torre di calibrazione: si apre la stampa 3D guidata con il modello già caricato (tre blocchi sovrapposti da 30, 20 e 10 mm).",
      "Scegli la stampante e il filamento da calibrare (PLA, PETG, ABS) e supporti \"off\".",
      "Genera il G-code e stampa la torre alla temperatura consigliata dal profilo del filamento.",
      "Per testare altre temperature, rifai la torre a -10 e +10 °C e confronta i bordi dei tre gradini.",
      "Misura i gradini col calibro: 30, 20 e 10 mm (±0,2) dicono se il flusso è giusto.",
    ],
    quiz: [
      {
        q: "Un cubo di calibrazione da 20 mm misura 19,8 mm. Che problema?",
        options: [
          "Flusso basso: esce meno plastica del dovuto",
          "Flusso alto: esce più plastica del dovuto",
          "Temperatura del piatto troppo alta",
        ],
        correct: 0,
        explain: "Un valore sotto la misura indica under-extrusion: si alza il flusso e si ristampa il cubo di verifica.",
      },
      {
        q: "Nella torre di calibrazione, quale gradino scegli?",
        options: [
          "Il più grande",
          "Quello con pareti piene e bordi netti",
          "Il più piccolo",
        ],
        correct: 1,
        explain: "Si guarda la qualità di stampa, non la misura: il gradino più liscio e pieno indica la temperatura migliore per quel filamento.",
      },
      {
        q: "Il primo strato si stacca dal piatto. Prima cosa da controllare?",
        options: [
          "La temperatura del piatto e la distanza dell'ugello",
          "Il colore del filamento",
          "La velocità di stampa",
        ],
        correct: 0,
        explain: "Il primo strato si appoggia al piatto: temperatura troppo bassa o ugello troppo alto impediscono l'adesione.",
      },
    ],
    make: "Stampa la torre alla temperatura vinta e misura i gradini: 30, 20 e 10 mm (±0,2) con bordi netti.",
  },
  {
    id: "fdm-6",
    track: "fdm",
    title: "Ritiro e velocità: il profilo finale",
    minutes: 10,
    goal: "Ridurre i fili di ritiro (stringing) e raccogliere i valori nel profilo finale del filamento.",
    learn: [
      "Il ritiro (retraction) richiama il filamento nei spostamenti a vuoto: se è scarso, restano fili di plastica (stringing) tra le parti.",
      "La velocità conta nei ponti e nei dettagli: troppo veloce fa onde o distacco, troppo lenta sciupa il filamento e allunga la stampa.",
      "Il profilo finale del filamento raccoglie i valori calibrati: temperatura, piatto, flusso, ritiro e velocità.",
    ],
    sample: "fdm_test_ritiro",
    steps: [
      "Apri il test di ritiro: si apre la stampa 3D guidata con il modello già caricato (due torri collegate da un ponte).",
      "Scegli la stampante e il filamento già calibrato, supporti \"off\" e genera il G-code.",
      "Stampa il test e guarda il vuoto sotto il ponte: i fili di plastica tra le torri (stringing) indicano un ritiro da regolare.",
      "Regola il ritiro (distanza e velocità) e ristampa: i fili devono sparire senza altri difetti.",
      "Raccogli nel profilo del filamento i valori calibrati: temperatura, piatto, flusso, ritiro e velocità.",
    ],
    quiz: [
      {
        q: "Sotto il ponte restano fili di plastica. Cosa provi?",
        options: [
          "Un ritiro più lungo o più veloce",
          "Un ritiro più corto",
          "Meno strati",
        ],
        correct: 0,
        explain: "Più filamento richiamato nei viaggi a vuoto = meno filo che cola tra le parti; si regola per prova sul test di stringing.",
      },
      {
        q: "Per i ponti e i dettagli fini conviene stampare…",
        options: [
          "Sempre alla massima velocità",
          "A velocità ridotta",
          "Senza supporto",
        ],
        correct: 1,
        explain: "Nei ponti l'ugello attraversa il vuoto senza appoggio: più lento, più la plastica si raffredda e si regge senza crollare.",
      },
    ],
    make: "Stampa un oggetto tuo con il profilo finale: nessun filo tra le parti distanti, ponti netti e misure giuste.",
  },
  // ------------------------------------------------- Prima di iniziare (2026-11-21)
  {
    id: "base-1",
    track: "base",
    title: "Sicurezza in officina",
    minutes: 10,
    goal: "Sapere cosa può fare male con ogni macchina e come evitarlo, prima di accenderla.",
    learn: [
      "Laser: il raggio (anche riflesso) brucia la vista in un attimo. Servono occhiali certificati per la sua lunghezza d'onda (per i laser a diodo blu 445 nm, OD 5 o più; dai 10 W in su meglio OD 6): gli occhiali da sole o quelli trasparenti non proteggono.",
      "Laser: non lasciarlo mai acceso da solo. Il legno e il cartone possono prendere fuoco: tieni vicino un estintore e aspira i fumi verso l'esterno.",
      "Mai tagliare con il laser PVC, finta pelle o vinile (liberano gas di cloro, corrosivi e tossici), né policarbonato o ABS (fumi tossici e fiamme). Nel dubbio, controlla la pagina Materiali.",
      "CNC: occhiali di protezione, niente guanti, sciarpe, maniche larghe o capelli sciolti vicino alla fresa che gira. Il pezzo va bloccato bene: se si stacca, la fresa lo può lanciare.",
      "CNC: la polvere di MDF e di legno fa male ai polmoni. Usa l'aspirazione e, per lavori lunghi, una mascherina FFP2.",
      "Stampa 3D: l'ugello supera i 200 °C e il piatto i 60 °C. ABS e ASA fanno fumi: stampali in un locale aerato o con la stampante chiusa e filtrata.",
      "Su ogni macchina: sai dov'è lo STOP prima di partire. In FabCompass il pulsante di stop è sempre visibile mentre la macchina lavora.",
    ],
    tool: { to: "/materiali", label: "Apri la guida ai materiali" },
    steps: [
      "Apri la guida ai materiali e cerca quelli segnati come non sicuri per il laser.",
      "Controlla i tuoi occhiali per il laser: sull'etichetta devono esserci la lunghezza d'onda del tuo laser e la densità ottica (OD).",
      "Prepara l'angolo di lavoro: aspirazione o finestra, estintore, niente carta o stracci vicino al laser.",
      "Prova il pulsante di STOP di ogni macchina, a vuoto, prima del primo lavoro vero.",
    ],
    quiz: [
      {
        q: "Quali occhiali servono con un laser a diodo blu?",
        options: ["Occhiali da sole scuri", "Occhiali certificati per 445 nm con OD 5 o più", "Occhiali trasparenti da lavoro"],
        correct: 1,
        explain: "Solo un filtro certificato per quella lunghezza d'onda ferma il raggio: gli occhiali scuri qualsiasi lasciano passare il blu del laser.",
      },
      {
        q: "Un amico ti porta un foglio di PVC da tagliare al laser. Cosa fai?",
        options: ["Lo taglio con poca potenza", "Lo taglio con l'aspirazione al massimo", "Non lo taglio: libera cloro, tossico e corrosivo per la macchina"],
        correct: 2,
        explain: "Il PVC bruciando libera acido cloridrico: fa male a te e corrode le parti metalliche del laser. Per l'acrilico usa il PMMA (plexiglas).",
      },
      {
        q: "Cosa NON va indossato vicino alla fresa che gira?",
        options: ["Occhiali di protezione", "Guanti e maniche larghe", "Scarpe chiuse"],
        correct: 1,
        explain: "Un guanto o una manica possono essere presi dalla fresa e tirare dentro la mano. Le mani stanno lontane: per togliere i trucioli si ferma la macchina.",
      },
    ],
    make: "Prepara il tuo angolo di lavoro sicuro: occhiali giusti, aspirazione, estintore e un foglio con le regole attaccato vicino alle macchine.",
  },
  {
    id: "base-2",
    track: "base",
    title: "Quale macchina per la mia idea?",
    minutes: 8,
    goal: "Scegliere fra stampa 3D, laser e CNC guardando materiale, forma e tempo.",
    learn: [
      "Stampa 3D: costruisce strato dopo strato. Forme in 3D, incastri e più colori; in plastica, lenta per pezzi grandi.",
      "Laser: incide e taglia fogli sottili (legno 3-6 mm, cartone, acrilico, pelle). Velocissimo per pezzi piatti e incisioni di foto; il bordo del legno resta bruciato.",
      "CNC: toglie materiale con una fresa. Legno massello, materiali spessi, alluminio, incisioni profonde e a V; più rumorosa e lenta, ma i pezzi sono robusti.",
      "La stessa idea si fa in tutti e tre i modi: un portachiavi stampato a colori, inciso al laser in compensato o fresato in legno massello.",
    ],
    tool: { to: "/guida", label: "Apri «Cosa vuoi realizzare?» nella Guida" },
    steps: [
      "Apri la Guida e scorri le schede «Cosa vuoi realizzare?».",
      "Filtra per macchina: confronta le schede del portachiavi (stampa 3D, laser e CNC).",
      "Per ognuna guarda tempo, difficoltà e «Ti serve».",
      "Scegli quella che fa al caso tuo e premi «Inizia».",
    ],
    quiz: [
      {
        q: "Vuoi 20 sottobicchieri in compensato con un logo inciso, in un pomeriggio. Quale macchina?",
        options: ["Laser", "Stampa 3D", "CNC"],
        correct: 0,
        explain: "Pezzi piatti in foglio sottile con incisione: il laser li fa in pochi minuti l'uno e incide e taglia nello stesso lavoro.",
      },
      {
        q: "Un tagliere in legno massello da 20 mm con il nome inciso a V?",
        options: ["Laser", "CNC", "Stampa 3D"],
        correct: 1,
        explain: "Uno spessore di 20 mm di legno duro è troppo per un laser da hobby; la CNC lo ritaglia e incide la scritta con la fresa a V.",
      },
      {
        q: "Un vaso o una scatola con il coperchio a incastro?",
        options: ["Laser", "CNC", "Stampa 3D"],
        correct: 2,
        explain: "Forme cave e chiuse, in 3D: è il lavoro della stampa 3D, che costruisce anche le pareti sottili in un pezzo solo.",
      },
    ],
    make: "Scegli un'idea e realizzala con due macchine diverse: confronta tempo, costo e risultato.",
  },
  {
    id: "base-3",
    track: "base",
    title: "Prima di usare una macchina: i controlli",
    minutes: 6,
    goal: "Sapere quali controlli fare su una macchina nuova, leggere le icone di FabCompass e non saltarne nessuno.",
    learn: [
      "Ogni macchina ha la sua lista di controlli, con un'icona per ognuno: ✓ verde fatto, ! giallo da fare, ○ grigio facoltativo, – non serve per quella macchina. Accanto vedi quanti ne hai fatti, per esempio «3 di 5».",
      "Stampa 3D: collegamento, poi le prove nell'ordine (temperatura, flusso, pressure advance, retrazione, supporti). Le calibrazioni valgono per stampante E filamento: con un filamento nuovo le icone tornano gialle.",
      "Laser: collegamento, occhiali giusti per i nanometri del tuo laser, impostazioni della macchina (nei laser Grbl via USB), fuoco e prova del materiale.",
      "CNC: sicurezza, collegamento, prime mosse con la prova in aria, taglio di prova su uno scarto; la spianatura del piano è facoltativa.",
      "Quello che FabCompass sa da solo (prove salvate, collegamento, impostazioni lette dalla macchina) diventa verde da solo. Gli altri li segni tu con «Fatto», e se cambia qualcosa (testa nuova, lente, materiale) con «da rifare».",
      "Li trovi in Profili, su ogni macchina, e nel passo «Prima di avviare». Quando scegli i supporti senza aver fatto la prova per quel filamento, FabCompass te lo ricorda.",
    ],
    tool: { to: "/profiles", label: "Apri le tue macchine in Profili" },
    steps: [
      "Apri Profili e guarda le icone sotto ogni tua macchina.",
      "Apri «Controlli» e fai per primi quelli con il ! giallo, dall'alto: ogni voce ha il pulsante che porta alla prova.",
      "Per i controlli che FabCompass non vede da solo (occhiali, fuoco, prime mosse) premi «Fatto» quando li hai fatti davvero.",
      "Quando cambi filamento, testa o lente, ricontrolla le icone.",
    ],
    quiz: [
      {
        q: "Hai calibrato la stampante con il PLA bianco e ora usi un PETG. Cosa ti dicono le icone?",
        options: [
          "Che le calibrazioni del PETG sono da fare: valgono per stampante e filamento",
          "Che è tutto fatto: la stampante è la stessa",
          "Niente: le icone valgono solo per il laser",
        ],
        correct: 0,
        explain: "Temperatura, flusso, retrazione e supporti cambiano da filamento a filamento: per questo le prove si salvano per ogni filamento.",
      },
      {
        q: "Cosa vuol dire un'icona grigia con il trattino (–)?",
        options: [
          "Che quel controllo non serve per questa macchina",
          "Che il controllo è fallito",
          "Che va fatto per primo",
        ],
        correct: 0,
        explain: "Per esempio i laser che ricevono il file dal programma del produttore non si collegano a FabCompass: il collegamento non serve.",
      },
      {
        q: "Hai montato una testa laser nuova. Cosa fai con il controllo del fuoco?",
        options: [
          "Lo segno «da rifare» e rifaccio il fuoco con la testa nuova",
          "Niente, era già verde",
          "Tolgo la macchina e la riaggiungo",
        ],
        correct: 0,
        explain: "Ogni testa ha la sua distanza di fuoco: quello fatto con la testa vecchia non vale più.",
      },
    ],
    make: "Porta al verde tutti i controlli di una tua macchina, uno alla volta, prima del prossimo lavoro vero.",
  },
  // ------------------------------------------------- CNC (2026-11-21)
  {
    id: "cnc-9",
    track: "cnc",
    title: "Velocità e avanzamenti",
    minutes: 12,
    goal: "Capire giri, avanzamento e passata, e riconoscere dal truciolo se vanno bene.",
    learn: [
      "Ogni tagliente della fresa, a ogni giro, stacca un truciolo: avanzamento = giri × taglienti × spessore del truciolo. Se avanzi troppo piano per i giri che hai, la fresa sfrega invece di tagliare.",
      "Polvere fine o legno bruciato: la fresa gira troppo veloce per quanto avanza. Alza l'avanzamento o abbassa i giri.",
      "Fischi, vibrazioni o fresa che si piega: passata troppo profonda o avanzamento troppo alto per la macchina. Le CNC da hobby sono meno rigide di quelle grandi: valori più prudenti.",
      "La scheda «Velocità» calcola giri, avanzamento, discesa e passata per la tua macchina, il materiale e la fresa.",
    ],
    tool: { to: "/cnc?tab=velocita", label: "Apri la scheda «Velocità»" },
    steps: [
      "Apri la scheda «Velocità»: scegli la tua CNC, MDF e la fresa piatta da 3 mm a 2 taglienti.",
      "Leggi i valori consigliati e la spiegazione sotto.",
      "Cambia materiale in alluminio: guarda come scendono avanzamento e passata.",
      "Cambia fresa in una da 6 mm: la passata cresce con il diametro.",
    ],
    quiz: [
      {
        q: "Dal taglio esce polvere fine e il legno è annerito. Cosa cambi?",
        options: ["Abbasso l'avanzamento", "Alzo l'avanzamento o abbasso i giri", "Faccio passate più profonde"],
        correct: 1,
        explain: "Il truciolo è troppo sottile: la fresa sfrega e scalda. Più avanzamento (o meno giri) fa trucioli più spessi, che portano via il calore.",
      },
      {
        q: "Come si calcola l'avanzamento?",
        options: ["Giri × taglienti × spessore del truciolo", "Diametro × profondità", "È sempre 1000 mm/min"],
        correct: 0,
        explain: "Ogni tagliente stacca un truciolo a ogni giro: moltiplicando giri, taglienti e spessore del truciolo ottieni di quanto deve avanzare la fresa in un minuto.",
      },
      {
        q: "La macchina fischia e vibra durante il taglio. Prima cosa da provare?",
        options: ["Passate meno profonde", "Più giri", "Togliere l'aspirazione"],
        correct: 0,
        explain: "Le vibrazioni vengono da troppa forza sulla fresa: con passate meno profonde lo sforzo scende e la macchina torna stabile.",
      },
    ],
    make: "Taglia due volte la stessa linea in MDF: con l'avanzamento consigliato e con la metà. Confronta trucioli, rumore e bordo.",
  },
  {
    id: "cnc-10",
    track: "cnc",
    title: "Tasche e fresa a V",
    minutes: 15,
    goal: "Svuotare un incavo a fondo piatto e capire come lavora la fresa a V.",
    learn: [
      "Tasca: la fresa scava l'interno di una forma chiusa girando ad anelli dall'interno verso il bordo, e scende a rampa invece di piantarsi nel materiale.",
      "Con il ritaglio attivo, il contorno esterno è il bordo del pezzo: si svuotano solo le forme che stanno dentro.",
      "Fresa a V: più la forma è larga, più scende. Con una V da 60° scende di circa 1,7 volte la metà della larghezza. Gli spigoli restano vivi, come intagliati a mano.",
      "Frese diverse = file diversi: la macchina non si ferma da sola per il cambio. Fra un file e l'altro cambi fresa e rifai SOLO lo zero Z: X e Y restano quelli.",
    ],
    sample: "cnc_tasca",
    tool: { to: "/cnc?tab=idee&idea=scritta", label: "Prova la fresa a V: «Scritte e insegne»" },
    steps: [
      "Apri il file di prova: una piastra 60 × 40 mm con un incavo rettangolare e uno tondo.",
      "Scegli «Svuota un'area (tasca)» con la fresa da 3 mm, profondità 1,5 mm, e «Ritaglia la forma».",
      "Genera e guarda l'anteprima 3D: gli anelli della tasca stanno dentro i due incavi, il ritaglio viene per ultimo.",
      "Poi apri «Scritte e insegne» con la fresa a V: guarda come le lettere larghe scendono più in profondità di quelle sottili.",
    ],
    quiz: [
      {
        q: "Con una fresa a V da 60°, in un tratto largo 2 mm, quanto scende?",
        options: ["1 mm", "Circa 1,7 mm", "2 mm"],
        correct: 1,
        explain: "La V da 60° ha i fianchi a 30° dall'asse: per aprire 1 mm per lato deve scendere 1 / tan 30° ≈ 1,7 mm.",
      },
      {
        q: "Perché la tasca scende a rampa?",
        options: ["Per fare prima", "Perché una fresa piatta che si pianta dritta nel materiale scalda e si rovina", "Per lasciare una scritta"],
        correct: 1,
        explain: "Le frese piatte tagliano soprattutto di lato: entrando inclinata la fresa lavora come deve, senza bruciare il fondo.",
      },
      {
        q: "Hai due file: V per la scritta e fresa piatta per il ritaglio. Cosa fai fra i due?",
        options: ["Rifaccio lo zero X, Y e Z", "Cambio fresa e rifaccio solo lo zero Z", "Niente: la macchina cambia fresa da sola"],
        correct: 1,
        explain: "Il pezzo non si è mosso, quindi X e Y restano giusti; la fresa nuova è lunga diversa, quindi va rifatta l'altezza (Z) sulla superficie.",
      },
    ],
    make: "Fresa la piastra con le tasche in MDF e controlla con il calibro che il fondo sia piatto e alla profondità giusta.",
  },
  {
    id: "cnc-11",
    track: "cnc",
    title: "Ponticelli e incastri",
    minutes: 12,
    goal: "Tenere fermo il pezzo fino alla fine e fare incastri che entrano davvero.",
    learn: [
      "Quando il ritaglio sta per finire il pezzo si stacca: può muoversi, essere colpito dalla fresa o lanciato. I ponticelli sono linguette lasciate apposta che lo tengono attaccato.",
      "A fine lavoro tagli i ponticelli con un cutter e passi la carta vetrata.",
      "Una fresa tonda non fa angoli interni vivi: lascia un raggio pari al suo raggio. Un quadrato non entra in un foro quadrato fresato.",
      "Le tacche negli angoli (dette «osso di cane») scavano un po' oltre l'angolo: così gli incastri entrano fino in fondo.",
    ],
    sample: "cnc_incastro",
    steps: [
      "Apri il file di prova: una piastra 50 × 50 mm con un foro quadrato da 20 mm.",
      "Scegli «Ritaglia la forma» con la fresa da 3 mm e attiva «Ponticelli» e «Angoli interni per incastri».",
      "Genera e guarda l'anteprima: i ponticelli stanno solo sul contorno esterno, nelle ultime passate.",
      "Ingrandisci gli angoli del foro quadrato: vedi le piccole tacche tonde.",
    ],
    quiz: [
      {
        q: "Perché si lasciano i ponticelli?",
        options: ["Per risparmiare tempo", "Per tenere fermo il pezzo fino alla fine del taglio", "Per decorare il bordo"],
        correct: 1,
        explain: "Un pezzo libero si muove sotto la fresa: rovina il bordo o viene lanciato. Le linguette si tagliano a mano dopo.",
      },
      {
        q: "Hai fresato un foro quadrato da 20 mm con una fresa da 3 mm, senza tacche. Un cubetto da 20 mm…",
        options: ["Entra perfettamente", "Non entra: gli angoli del foro sono arrotondati", "Entra e balla"],
        correct: 1,
        explain: "Negli angoli resta un raggio di 1,5 mm (metà fresa) che blocca gli spigoli del cubetto. Con le tacche l'angolo è libero.",
      },
      {
        q: "Dove servono le tacche «osso di cane»?",
        options: ["Negli angoli interni dove entra un altro pezzo", "Sugli angoli esterni del pezzo", "Sui fori tondi"],
        correct: 0,
        explain: "Solo gli angoli interni restano arrotondati dalla fresa; gli angoli esterni e i fori tondi vengono già giusti.",
      },
    ],
    make: "Fresa la piastra con le tacche e un quadrato da 20 mm nello stesso materiale: il quadrato deve entrare nel foro.",
  },
  {
    id: "cnc-12",
    track: "cnc",
    title: "Progetto: tagliere con il nome",
    minutes: 20,
    goal: "Fare un tagliere vero dall'inizio alla fine: spianatura, zero, tre file e finitura.",
    learn: [
      "Legno giusto: duro e a poro chiuso (acero, faggio, ciliegio, noce). Niente MDF o compensato: le colle non vanno a contatto con il cibo.",
      "Se il grezzo non è piano, prima lo spiani con la scheda «Spianatura»: la scritta a V avrà la stessa profondità ovunque.",
      "L'ordine dei file: prima la scritta con la V, poi il canale con la fresa piatta, il ritaglio per ultimo. Lo zero X/Y è l'angolo in basso a sinistra del grezzo.",
      "Finitura: carta vetrata fino a grana 240, poi olio minerale per alimenti o cera d'api. Niente vernici.",
    ],
    tool: { to: "/cnc?tab=idee&idea=tagliere", label: "Apri l'idea «Tagliere»" },
    steps: [
      "Apri l'idea «Tagliere»: scrivi il nome e misura il tuo grezzo.",
      "Scegli la macchina e il legno, guarda l'anteprima e i passi: un file per fresa.",
      "Fissa bene il grezzo, fai lo zero sull'angolo in basso a sinistra e sulla superficie.",
      "Lancia i file in ordine; fra un file e l'altro cambi fresa e rifai solo lo zero Z.",
    ],
    quiz: [
      {
        q: "Quale legno per un tagliere?",
        options: ["MDF, perché è liscio", "Faggio o acero", "Compensato di pioppo"],
        correct: 1,
        explain: "Il legno duro a poro chiuso resiste ai coltelli e si pulisce bene; MDF e compensato contengono colle che non vanno a contatto con il cibo.",
      },
      {
        q: "In che ordine si lanciano i file?",
        options: ["Ritaglio, poi scritta", "Scritta e canale, ritaglio per ultimo", "Non importa"],
        correct: 1,
        explain: "Finché il pezzo è attaccato al grezzo resta fermo: se lo ritagli prima, le lavorazioni dopo lo trovano libero di muoversi.",
      },
      {
        q: "Come si rifinisce un tagliere?",
        options: ["Vernice trasparente", "Olio minerale per alimenti o cera d'api", "Niente, mai"],
        correct: 1,
        explain: "L'olio per alimenti entra nel legno e lo protegge dall'acqua; la vernice si scheggia sotto il coltello e finisce nel cibo.",
      },
    ],
    make: "Realizza il tagliere con il nome e regalalo (dopo l'olio!).",
  },
  // ------------------------------------------------- Laser (2026-11-21)
  {
    id: "laser-7",
    track: "laser",
    title: "Incidere una foto",
    minutes: 12,
    goal: "Scegliere la retinatura giusta e ottenere una foto incisa con i toni giusti.",
    learn: [
      "Il laser incide a righe: i grigi della foto si ottengono con tanti puntini (più fitti = più scuro) o variando la potenza.",
      "«Puntini» va bene quasi sempre, soprattutto per volti e foto. «Retino» fa un disegno regolare, da fumetto. «Sfumature» varia la potenza: rende bene solo su legni chiari e uniformi.",
      "Sui materiali scuri (ardesia, alluminio anodizzato) il laser incide chiaro: la foto va al negativo. FabCompass lo fa da solo per i materiali scuri.",
      "Prima fai la prova materiale: un riquadro di potenze e velocità ti dice quale combinazione dà il nero pieno senza bruciare.",
    ],
    tool: { to: "/laser?tab=foto", label: "Apri la scheda «Foto» del laser" },
    steps: [
      "Apri la scheda «Foto» e carica un ritratto con il viso ben illuminato.",
      "Larghezza 60 mm, materiale compensato chiaro, retinatura «Puntini».",
      "Guarda l'anteprima dall'alto, poi prova «Retino» e «Sfumature» e confronta.",
      "Cambia il materiale in ardesia: guarda la foto che passa al negativo.",
    ],
    quiz: [
      {
        q: "Quale retinatura va bene per un ritratto su compensato?",
        options: ["Puntini", "Soglia (bianco e nero)", "Nessuna"],
        correct: 0,
        explain: "I puntini sparsi riproducono i toni morbidi della pelle; la soglia lascia solo bianco e nero e perde i dettagli del viso.",
      },
      {
        q: "Perché sull'ardesia la foto va al negativo?",
        options: ["Per risparmiare tempo", "Perché il laser schiarisce l'ardesia: dove incide diventa chiaro", "Non serve"],
        correct: 1,
        explain: "Sul legno il laser scurisce, sull'ardesia schiarisce: per vedere la foto giusta bisogna incidere le parti chiare, cioè il negativo.",
      },
      {
        q: "Quando conviene «Sfumature» (potenza variabile)?",
        options: ["Su legni chiari e uniformi", "Sull'acrilico trasparente", "Sempre"],
        correct: 0,
        explain: "Le sfumature funzionano se il materiale scurisce in modo regolare con la potenza: legno chiaro sì, molti altri materiali no.",
      },
    ],
    make: "Incidi la stessa foto da 60 mm con «Puntini» e con «Sfumature» sullo stesso legno e tieni quella che preferisci.",
  },
  {
    id: "laser-8",
    track: "laser",
    title: "Prova del riquadro e copie",
    minutes: 10,
    goal: "Controllare dove cadrà il lavoro prima di accendere il laser, e mettere più pezzi su un foglio.",
    learn: [
      "La prova del riquadro fa percorrere alla testina il rettangolo che contiene il lavoro, spenta o con una lucina debole: vedi subito se sta dentro il materiale.",
      "Le copie si possono incastrare: FabCompass cerca i posti liberi e gira i pezzi per sprecare meno materiale.",
      "Prima si incidono tutte le copie, poi si tagliano: un pezzo già staccato potrebbe spostarsi e rovinare l'incisione.",
    ],
    tool: { to: "/laser?tab=idee&idea=portachiavi", label: "Apri l'idea «Portachiavi» del laser" },
    steps: [
      "Apri l'idea «Portachiavi» e scrivi un nome.",
      "Imposta 6 copie e attiva l'incastro: guarda come si sistemano i pezzi nell'anteprima.",
      "Prepara il lavoro, poi premi la prova del riquadro con la macchina collegata.",
      "Se il riquadro esce dal materiale, sposta il materiale o l'origine e rifai la prova.",
    ],
    quiz: [
      {
        q: "A cosa serve la prova del riquadro?",
        options: ["A pulire la lente", "A vedere dove cadrà il lavoro, prima di accendere il laser", "A misurare il kerf"],
        correct: 1,
        explain: "La testina disegna il contorno del lavoro senza bruciare: se esce dal foglio te ne accorgi prima di sprecare materiale.",
      },
      {
        q: "Perché si incidono tutte le copie prima di tagliarle?",
        options: ["Perché un pezzo già tagliato può spostarsi", "Perché il taglio è più lento", "Non c'è un motivo"],
        correct: 0,
        explain: "Un pezzo staccato può muoversi di un niente o cadere: l'incisione fatta dopo verrebbe storta.",
      },
    ],
    make: "Fai 6 portachiavi con nomi diversi incastrati nello stesso foglio, dopo la prova del riquadro.",
  },
  {
    id: "laser-9",
    track: "laser",
    title: "Progetto: scatola a incastro",
    minutes: 20,
    goal: "Fare una scatola con i giunti a pettine che si chiudono stretti, anche su più fogli.",
    learn: [
      "Il kerf (la larghezza del taglio) misurato nella lezione 3 decide se i giunti vengono stretti: se lo metti più piccolo del vero, i denti escono più piccoli e la scatola balla.",
      "Se i pezzi non stanno sull'area di lavoro, FabCompass li divide in più fogli: un lavoro per foglio, con l'elenco dei pezzi.",
      "Lo spessore vero del materiale conta: un compensato «da 3 mm» spesso è 2,8 o 3,2. Misuralo con il calibro.",
    ],
    tool: { to: "/laser?tab=casse", label: "Apri il generatore di scatole" },
    steps: [
      "Apri la scheda «Casse»: misure 120 × 90 × 50 mm, spessore misurato, kerf della lezione 3.",
      "Aggiungi il coperchio e i divisori, e scegli la tua macchina.",
      "Se servono più fogli, guarda ogni foglio nell'anteprima e l'elenco dei pezzi.",
      "Taglia un foglio alla volta e monta la scatola senza colla per provare i giunti.",
    ],
    quiz: [
      {
        q: "I giunti della scatola ballano. Cosa correggi?",
        options: ["Aumento il kerf impostato (ero sotto il valore vero)", "Diminuisco il kerf", "Aumento la potenza"],
        correct: 0,
        explain: "Il laser porta via materiale: se il kerf impostato è troppo piccolo la compensazione non basta e i denti escono sottili. Con il kerf giusto si incastrano stretti.",
      },
      {
        q: "I pezzi non stanno tutti sull'area di lavoro. Cosa succede?",
        options: ["Il lavoro fallisce", "FabCompass li divide su più fogli, un lavoro per foglio", "Vengono rimpiccioliti"],
        correct: 1,
        explain: "I pezzi vengono sistemati foglio per foglio (anche girati) e ogni foglio diventa un lavoro, con l'elenco dei pezzi che contiene.",
      },
    ],
    make: "Taglia e monta la scatola con coperchio: deve stare insieme anche senza colla.",
  },
  {
    id: "laser-11",
    track: "laser",
    title: "Ogni laser il suo materiale: la prova",
    minutes: 12,
    goal: "Capire perché un materiale si incide o no con il tuo laser e trovare i valori giusti con la griglia di prova.",
    learn: [
      "Un materiale si lavora se assorbe la luce del laser: il legno scuro meglio di quello chiaro, il nero meglio del bianco.",
      "Bianco e trasparente sono i più difficili per il diodo blu: la luce rimbalza o passa. Il plexiglass trasparente non si lavora; il vetro solo con un trucco, cioè tempera nera o nastro di carta bagnato sopra.",
      "Metalli nudi: con il diodo blu o il CO2 serve uno spray per marcatura laser; con fibra e MOPA si incidono direttamente.",
      "La «Prova materiale» incide una griglia: le righe sono le potenze, le colonne le velocità. È il modo sicuro di conoscere il tuo materiale con il tuo laser.",
    ],
    tool: { to: "/laser?tab=prova", label: "Apri la «Prova materiale»" },
    steps: [
      "Apri la «Prova materiale» e scegli il tuo laser e il materiale.",
      "Lascia 5 righe e 5 colonne: potenza dal 20 al 100%, velocità da 500 a 4000 mm/min.",
      "Fai la prova del riquadro, poi incidi su un ritaglio del materiale.",
      "Scegli la casella più bella, scura e pulita senza bruciature intorno, e scrivi quei valori in «Impostazioni avanzate».",
      "Prova a scegliere «Plexiglass TRASPARENTE» con un laser a diodo: FabCompass ti ferma e spiega perché.",
    ],
    quiz: [
      {
        q: "Nella griglia, qual è la casella migliore?",
        options: [
          "La più scura in assoluto",
          "La prima scura e pulita, senza bruciature intorno",
          "Quella con la potenza al 100%",
        ],
        correct: 1,
        explain: "Oltre il punto giusto si brucia: bordi anneriti, fumo che macchia e materiale che si deforma. Si sceglie la prima casella pulita.",
      },
      {
        q: "Vuoi incidere un bicchiere di vetro con il diodo blu. Cosa fai?",
        options: [
          "Potenza al massimo",
          "Lo copro con tempera nera o nastro di carta bagnato, incido e poi lavo",
          "Non si può fare in nessun modo",
        ],
        correct: 1,
        explain: "La tempera assorbe il blu e scalda il vetro proprio sotto: resta una leggera satinatura. Con un CO2 o un UV si incide direttamente.",
      },
      {
        q: "Per marcare l'acciaio inox con il diodo blu serve…",
        options: [
          "Uno spray per marcatura laser",
          "Più velocità",
          "Niente, si incide come il legno",
        ],
        correct: 0,
        explain: "Il metallo nudo riflette la luce blu. Lo spray la assorbe e si fonde sul metallo, lasciando un segno nero che resiste ai lavaggi.",
      },
    ],
    make: "Incidi la griglia sul legno e su un secondo materiale, confrontale e annota la casella migliore di ognuno.",
  },
  {
    id: "laser-12",
    track: "laser",
    title: "Galvo, fibra e MOPA",
    minutes: 12,
    goal: "Capire come lavora un laser galvo a fibra o MOPA: messa a fuoco, luce rossa e parametri per incidere e colorare i metalli.",
    learn: [
      "Nei laser a portale, come i diodi, la testa si muove sugli assi. Nei galvo due specchietti deviano il raggio: migliaia di mm al secondo, su un'area piccola decisa dalla lente (per esempio 110×110 mm).",
      "Il galvo si mette a fuoco con l'altezza: si regola la distanza fra lente e pezzo, di solito finché due puntini rossi si sovrappongono o con il distanziale fornito.",
      "La luce rossa disegna sul pezzo il contorno del lavoro prima di accendere il laser: si sposta il pezzo finché il riquadro è dove serve.",
      "Nella fibra contano potenza, velocità, frequenza (kHz) e distanza fra le righe. Il MOPA aggiunge la durata dell'impulso (ns): impulsi corti e frequenze alte danno un segno fine e chiaro, impulsi lunghi più calore e un'incisione profonda.",
      "I colori sull'acciaio inox nascono dal calore: uno strato sottilissimo di ossido che, a seconda dello spessore, appare oro, viola, blu o verde. Si trovano con una griglia di prova di frequenze e durate.",
      "I laser a fibra sono infrarosso invisibile e molto potenti: occhiali per 1064 nm sempre, anche con lo schermo di protezione.",
    ],
    steps: [
      "Accendi il laser con la luce rossa e metti il pezzo sul piano.",
      "Regola l'altezza finché i due puntini rossi si sovrappongono, o usa il distanziale: quella è la messa a fuoco.",
      "Con la luce rossa controlla dove cadrà l'incisione e sposta il pezzo se serve.",
      "Per i colori MOPA fai prima una griglia di frequenze e durate dell'impulso su un ritaglio dello stesso acciaio, con potenza e velocità fisse.",
    ],
    quiz: [
      {
        q: "Come si mette a fuoco un laser galvo?",
        options: [
          "Regolando l'altezza fra lente e pezzo",
          "Cambiando la velocità",
          "Non serve metterlo a fuoco",
        ],
        correct: 0,
        explain: "La lente concentra il raggio a una distanza fissa: si porta il pezzo a quella distanza alzando o abbassando la testa.",
      },
      {
        q: "Da cosa dipendono i colori sull'acciaio fatti con il MOPA?",
        options: [
          "Dal colore della luce del laser",
          "Dallo spessore dell'ossido creato dal calore, scelto con frequenza e durata degli impulsi",
          "Da una vernice",
        ],
        correct: 1,
        explain: "La luce è sempre la stessa, a 1064 nm: cambia quanto calore arriva, e quindi lo spessore dell'ossido che dà il colore.",
      },
      {
        q: "A cosa serve la luce rossa?",
        options: [
          "A incidere piano",
          "A vedere dove cadrà il lavoro, prima di accendere il laser",
          "A raffreddare il pezzo",
        ],
        correct: 1,
        explain: "La luce rossa è debole e innocua per il pezzo: segue il contorno del lavoro così puoi sistemare il pezzo prima di incidere.",
      },
    ],
    make: "Con un galvo MOPA fai una griglia di colori su un ritaglio di acciaio inox e tieni la tabella dei valori.",
  },
  // ------------------------------------------------- Stampa 3D (2026-11-21)
  {
    id: "fdm-7",
    track: "fdm",
    title: "Stampare a più colori",
    minutes: 12,
    goal: "Capire parti, filamenti e cambi colore, e scegliere tra scritte in rilievo e a filo.",
    learn: [
      "Ogni colore è una parte del modello assegnata a un filamento (uno slot dell'AMS o dell'ACE, o una testina della U1).",
      "Con un solo ugello, a ogni cambio colore il vecchio filamento va spurgato: la torre di spurgo e i grammi sprecati crescono con i cambi. Con più testine (come la U1) si spreca molto meno.",
      "Scritte in rilievo: sporgono e si vedono anche con un colore solo. Scritte a filo: la faccia resta liscia e i colori sono negli stessi strati.",
      "Faccia sul piatto: la parte con le scritte nasce sul piatto, viene liscia e lucida, e i cambi colore restano nei primi strati.",
      "Colori misti e sfumature: con più testine (come la U1) ogni colore può essere un misto di due filamenti, a strati sottilissimi alternati, o una sfumatura dal basso verso l'alto. Con l'AMS no: a ogni strato cambierebbe filamento, con tanto spreco.",
    ],
    tool: { to: "/fdm?tab=coaster", label: "Apri il generatore «Portachiavi»" },
    steps: [
      "Apri «Portachiavi», scrivi un nome e scegli 2 colori.",
      "Prova «In rilievo» e «A filo», poi lato da leggere «Sul piatto».",
      "Prepara la stampa: guarda nell'anteprima i colori e, se c'è, la torre di spurgo.",
      "Controlla in quali strati cambia il colore: con la faccia sul piatto solo nei primi.",
    ],
    quiz: [
      {
        q: "A cosa serve la torre di spurgo?",
        options: ["A raffreddare l'ugello", "A buttare il filamento vecchio a ogni cambio colore", "A tenere fermo il pezzo"],
        correct: 1,
        explain: "Dopo un cambio nell'ugello resta un po' del colore prima: lo si stampa sulla torre finché il colore è pulito.",
      },
      {
        q: "Perché la faccia sul piatto riduce i cambi colore?",
        options: ["Perché le scritte stanno tutte nei primi strati", "Perché stampa più lento", "Non li riduce"],
        correct: 0,
        explain: "Le scritte a filo sono profonde pochi decimi: con la faccia sul piatto finiscono nei primi strati, poi stampa un colore solo fino in cima.",
      },
      {
        q: "Vuoi le lettere arancioni ma hai solo filamento rosso e giallo, su una stampante con l'AMS. Il misto conviene?",
        options: ["No: con l'AMS a ogni strato cambierebbe filamento, meglio comprare l'arancione", "Sì, è uguale a una stampante a più testine", "Sì, ma solo con il PETG"],
        correct: 0,
        explain: "Il misto alterna i filamenti a ogni strato: con più testine è un cambio di testina, con l'AMS uno spurgo ogni volta. FabCompass lo propone solo sulle stampanti a più testine.",
      },
      {
        q: "Hai una stampante con un solo filamento. Quale scritta si legge comunque?",
        options: ["In rilievo", "A filo", "Nessuna"],
        correct: 0,
        explain: "Con un colore solo si vede solo l'ombra del rilievo; una scritta a filo dello stesso colore sparisce.",
      },
    ],
    make: "Stampa un portachiavi a 2 colori con la faccia sul piatto e confrontalo con uno in rilievo.",
  },
  {
    id: "fdm-8",
    track: "fdm",
    title: "Dalla foto all'oggetto",
    minutes: 12,
    goal: "Scegliere il modo giusto di stampare una foto: litofania, a strati, mosaico o a colori.",
    learn: [
      "Litofania: una lastra bianca più spessa dove la foto è scura. Si guarda in controluce (finestra, lampada). Un filamento solo.",
      "Foto a strati: rilievo in scala di grigi con 2-4 filamenti, cambiati a certe altezze. Va bene anche con un solo ugello, con una pausa per il cambio a mano.",
      "Mosaico a colori: la foto ridotta ai colori delle tue bobine, piatta come un poster. Bello per disegni, loghi e paesaggi.",
      "Foto a colori (luce normale): strati sottili di ciano, magenta e giallo su una base bianca si mescolano come su carta. Servono 4 filamenti e la misura della trasparenza.",
    ],
    tool: { to: "/fdm?tab=foto", label: "Apri la scheda «Foto»" },
    steps: [
      "Apri la scheda «Foto» e carica una foto.",
      "Passa da una modalità all'altra e guarda l'immagine simulata di ognuna.",
      "In «Mosaico» guarda il giudizio sulla fedeltà dei colori: aggiungi un colore e vedi come cambia.",
      "Scegli la modalità che sta meglio con la tua foto e con la tua stampante.",
    ],
    quiz: [
      {
        q: "Una foto da appendere davanti alla finestra?",
        options: ["Litofania", "Mosaico", "Foto a colori (luce normale)"],
        correct: 0,
        explain: "La litofania si vede con la luce che passa attraverso: davanti a una finestra o in una lampada è perfetta.",
      },
      {
        q: "Un logo con 3 colori netti?",
        options: ["Litofania", "Mosaico a colori", "Foto a strati"],
        correct: 1,
        explain: "Il mosaico usa colori pieni presi dalle tue bobine: un logo a 3 colori viene fedele e a filo.",
      },
      {
        q: "Hai una stampante con un solo filamento. Quale foto puoi fare comunque?",
        options: ["Solo il mosaico", "Litofania, o foto a strati con pausa per il cambio a mano", "Foto a colori CMY"],
        correct: 1,
        explain: "La litofania usa un filamento solo; la foto a strati cambia colore solo a certe altezze, quindi basta fermarsi e cambiarlo a mano.",
      },
    ],
    make: "Stampa una litofania da 100 mm di una foto a cui tieni e guardala davanti alla finestra.",
  },
  {
    id: "fdm-9",
    track: "fdm",
    title: "Misurare la trasparenza (TD)",
    minutes: 15,
    goal: "Misurare quanto sono trasparenti i tuoi filamenti per avere i colori giusti nella foto a colori.",
    learn: [
      "TD (trasparenza) = lo spessore oltre il quale non si vede più il colore che c'è sotto. Ogni marca e ogni colore ha il suo.",
      "La stampa di prova ha tre file di 12 gradini (ciano, magenta, giallo) da 0,08 mm l'uno, e a destra un blocco pieno.",
      "Il primo gradino che ha lo stesso colore del blocco dà il TD: TD = gradino × 0,08 mm.",
      "I valori restano salvati; con Spoolman vanno anche sulle bobine e la volta dopo arrivano da soli.",
    ],
    tool: { to: "/fdm?tab=foto&idea=cmy", label: "Apri «Foto a colori (luce normale)»" },
    steps: [
      "Apri «Foto a colori (luce normale)» e premi «Misurala con la stampa di prova».",
      "Se usi Spoolman, prima «Proponi le bobine da Spoolman» e «Usa questi colori».",
      "Stampa la prova, guardala alla luce normale e conta in ogni fila il primo gradino uguale al blocco.",
      "Scrivi i tre numeri e salva: l'anteprima della foto ora usa i tuoi filamenti veri.",
    ],
    quiz: [
      {
        q: "Nella fila del ciano il primo gradino uguale al blocco è il 9. Qual è il TD?",
        options: ["0,9 mm", "0,72 mm", "9 mm"],
        correct: 1,
        explain: "Ogni gradino è 0,08 mm: 9 × 0,08 = 0,72 mm.",
      },
      {
        q: "Perché va misurato per ogni bobina?",
        options: ["Perché ogni marca e colore ha una trasparenza diversa", "Perché cambia con la stampante", "Non serve"],
        correct: 0,
        explain: "Pigmenti e plastica cambiano da filamento a filamento: con il TD giusto il programma sa quanti strati servono per ogni tinta.",
      },
      {
        q: "Anche il gradino 12 è più chiaro del blocco. Cosa scrivi?",
        options: ["1", "12: il filamento è molto trasparente", "0"],
        correct: 1,
        explain: "Il colore pieno arriva oltre i 12 gradini: 12 è il massimo che la prova misura e va bene per un filamento molto trasparente.",
      },
    ],
    make: "Stampa la prova, salva i tre TD e stampa una foto a colori piccola (60 mm) con i valori misurati.",
  },
  {
    id: "fdm-10",
    track: "fdm",
    title: "Bobine e Spoolman",
    minutes: 8,
    goal: "Sapere sempre quanto filamento ti resta e quali bobine usare.",
    learn: [
      "Spoolman è un programma libero che gira in casa (sul PC o su un Raspberry) e tiene l'elenco delle bobine con il peso che resta.",
      "FabCompass lo legge: ti propone le bobine giuste per le foto e i mosaici, e ti avvisa se una bobina potrebbe non bastare.",
      "Dopo una stampa scali i grammi usati dalla bobina: la volta dopo il peso è giusto.",
    ],
    tool: { to: "/magazzino", label: "Apri il Magazzino" },
    steps: [
      "Apri il Magazzino e scrivi l'indirizzo del tuo Spoolman (di solito http://indirizzo:7912).",
      "Aggiungi una bobina: materiale, peso e colore.",
      "Dopo una stampa, scala i grammi usati dalla bobina.",
      "In «Foto», premi «Proponi le bobine da Spoolman» e guarda quali sceglie.",
    ],
    quiz: [
      {
        q: "Dove stanno i dati delle bobine?",
        options: ["Nel tuo Spoolman, a casa tua", "Su un server di FabCompass", "Nella stampante"],
        correct: 0,
        explain: "Spoolman gira sulla tua rete: FabCompass legge e aggiorna i dati, ma restano tuoi.",
      },
      {
        q: "Perché scalare i grammi dopo ogni stampa?",
        options: ["Per sapere quanto filamento resta davvero", "Per stampare più veloce", "Non serve"],
        correct: 0,
        explain: "Con il peso aggiornato FabCompass ti avvisa prima di iniziare una stampa che la bobina non finirebbe.",
      },
    ],
    make: "Registra le tue bobine in Spoolman e scala i grammi dopo la prossima stampa.",
  },
  {
    id: "fdm-11",
    track: "fdm",
    title: "Un colore per pezzo",
    minutes: 10,
    goal: "Stampare un oggetto a più colori senza cambi filamento: un pezzo per colore, poi lo monti.",
    learn: [
      "In una stampa a più colori la stampante cambia filamento a ogni strato: perde tempo e butta plastica nello spurgo, a volte più di quella del pezzo.",
      "Se dividi il modello in un pezzo per colore, ogni pezzo si stampa con un filamento solo: niente cambi, niente spurgo, e basta una stampante a un colore.",
      "FabCompass fa da solo gli incastri: dove un colore è incassato nell'altro lascia la sede, dove un colore appoggia sull'altro fa un dente e il suo incavo, con un piccolo gioco (circa 0,15 mm per lato).",
      "Funziona bene con zone di colore grandi (insegne, scritte, personaggi a blocchi). I dettagli minuscoli restano del colore vicino e si colorano dopo; dove i pezzi si toccano solo di lato serve la colla.",
      "Anche i colori dipinti con il «pennello» di Bambu Studio e OrcaSlicer: se la pittura sta su una faccia piatta diventa una piastrina di 1-2 mm che entra a pressione nella sua sede, a filo. Nei pezzi sottili (sottobicchieri, biglietti) la piastrina attraversa tutto lo spessore, come un puzzle.",
      "Se è dipinta un'intera faccia orizzontale (il fondo di un fischietto) o una fascia tutt'attorno (le strisce di un cono), il modello si taglia a strati: ogni fetta è un pezzo, impilato sugli altri con dente e incavo, o incollato se le pareti sono sottili.",
      "Le macchie di colore su superfici curve (un occhio sullo scafo di una barchetta) per ora restano del colore del pezzo: FabCompass ti dice quanta pittura resta, così la ritocchi a mano.",
      "Su una stampante a più colori puoi anche mettere i pezzi di colori diversi sullo stesso piatto. «Un oggetto alla volta»: la stampante finisce i pezzi di un colore e passa al successivo, un solo cambio filamento per colore; fra i gruppi lascia lo spazio della testina, così scendendo non urta i pezzi già finiti, e solo l'ultimo gruppo può essere più alto della barra della testina. «Strato per strato» c'è solo sulle stampanti a cambio testina (come la U1): con un ugello solo e l'AMS cambierebbe filamento a ogni strato.",
      "Se gli incastri vengono larghi o stretti, fai la «Prova degli incastri» per la tua stampante: FabCompass corregge da solo anche il gioco dei pezzi a colori.",
    ],
    tool: { to: "/fdm?tab=percolore", label: "Apri «Un colore per pezzo»" },
    steps: [
      "Scegli un modello a colori con zone grandi: per esempio un'insegna con le scritte di un altro colore.",
      "Caricalo in «Un colore per pezzo» e guarda l'anteprima con i pezzi separati.",
      "Leggi i passi di «Come si monta» e gli avvisi (dettagli troppo piccoli, punti da incollare).",
      "Stampa il primo piatto, poi cambia filamento e stampa il piatto del colore dopo.",
      "Monta i pezzi a secco: se un dente entra troppo duro, passaci sopra la carta vetrata fine.",
    ],
    quiz: [
      {
        q: "Hai una stampante con AMS (un ugello solo) e vuoi i pezzi di tre colori sullo stesso piatto. Quale modo scegli?",
        options: [
          "«Un oggetto alla volta»: un cambio filamento per colore",
          "«Strato per strato»: così i pezzi stanno più vicini",
          "Nessuno: con l'AMS si stampa solo un colore per piatto",
        ],
        correct: 0,
        explain: "Strato per strato, con un ugello solo, cambierebbe filamento a ogni strato: è proprio lo spreco che dividere per colori evita. Un oggetto alla volta cambia una volta per colore.",
      },
      {
        q: "Perché conviene stampare un colore per pezzo invece che tutto insieme?",
        options: [
          "Niente cambi filamento e niente spurgo: si fa prima e si spreca meno plastica",
          "Il pezzo viene più resistente",
          "Si usa meno elettricità solo perché la stampante è spenta più spesso",
        ],
        correct: 0,
        explain: "A ogni cambio colore la stampante spurga plastica e perde tempo; con un filamento per pezzo non succede mai.",
      },
      {
        q: "Un dettaglio di 2 mm (un occhio) cosa diventa?",
        options: [
          "Resta del colore del pezzo vicino: lo coloro dopo con un pennarello",
          "Un pezzo a sé da incastrare",
          "Sparisce dal modello",
        ],
        correct: 0,
        explain: "Un pezzo così piccolo non si riesce a stampare bene né a tenere in mano: FabCompass lo lascia del colore vicino e te lo dice.",
      },
      {
        q: "A cosa serve il dente sotto un pezzo appoggiato sull'altro?",
        options: [
          "A tenerlo al posto giusto: entra nell'incavo dell'altro pezzo",
          "A sollevarlo dal piatto mentre si stampa",
          "A decorare il modello",
        ],
        correct: 0,
        explain: "Dente e incavo allineano i pezzi e li tengono fermi; il gioco di circa 0,15 mm per lato li fa entrare senza forzare.",
      },
      {
        q: "Un dente entra troppo duro. Cosa fai?",
        options: [
          "Lo passo con carta vetrata fine, e rifaccio la Prova degli incastri per le prossime stampe",
          "Lo spingo col martello",
          "Ristampo tutto più grande",
        ],
        correct: 0,
        explain: "Si toglie un velo di plastica a mano; la Prova degli incastri regola il gioco sulla tua stampante, così le prossime volte entra giusto.",
      },
      {
        q: "Hai dipinto una scritta rossa sulla faccia piatta di un'insegna bianca. Cosa diventa?",
        options: [
          "Una piastrina rossa sottile che entra a pressione nella sua sede, a filo con l'insegna",
          "Niente: i colori dipinti non si possono dividere",
          "Un pezzo rosso da incollare sopra l'insegna, in rilievo",
        ],
        correct: 0,
        explain: "Sulle facce piatte la zona dipinta diventa una piastrina di 1-2 mm e nell'insegna resta la sua sede, con il gioco giusto: dopo il montaggio è a filo, come prima.",
      },
      {
        q: "Un cono stradale arancione ha una fascia bianca dipinta tutt'attorno. Cosa fa FabCompass?",
        options: [
          "Taglia il cono alle quote della fascia: tre fette (arancione, bianca, arancione) da impilare",
          "Stampa la fascia bianca come un adesivo da incollare",
          "Non lo può dividere: le fasce non si gestiscono",
        ],
        correct: 0,
        explain: "Una fascia che gira tutt'attorno è uno strato del modello: si taglia dove cambia colore e le fette si impilano con dente e incavo, o con un velo di colla se le pareti sono sottili.",
      },
    ],
    make: "Stampa un'insegna o un portachiavi a due colori come due pezzi, uno per colore, e montali.",
  },
  {
    id: "fdm-12",
    track: "fdm",
    title: "Mattoncini da una foto",
    minutes: 10,
    goal: "Trasformare una foto in un set di piastrine da costruzione da stampare e montare, con le istruzioni.",
    learn: [
      "La foto diventa una griglia di «bottoncini»: ogni bottoncino prende il colore più vicino fra quelli scelti (i tuoi filamenti, o quelli che FabCompass trova nella foto).",
      "Le piastrine hanno le misure standard (passo 8 mm, altezza 3,2 mm): si attaccano anche alle basi e ai mattoncini che hai già.",
      "Ogni pezzo è una striscia larga un bottoncino e lunga da 1 a 8. Uno strato va in un verso e lo strato sopra nel verso opposto, e le giunture sono sfalsate: così il quadro sta insieme da solo, come un muro.",
      "Nel «Mosaico» ci sono due strati e la foto si vede dall'alto. Nel «Rilievo» le parti in primo piano salgono di qualche strato.",
      "Nel «Nitido» la figura non diventa bottoncini: è stampata a colori sulla faccia di piastrelle lisce, a 0,5 mm di precisione, e sotto ci sono i fori per infilarle su una base. Serve una stampante a più colori: è la scelta giusta per un logo con scritte o linee sottili.",
      "Le istruzioni mostrano uno strato alla volta, dal basso: lo schema dice dove va ogni piastrina, l'elenco quante ne servono di ogni colore e lunghezza.",
      "I pezzi si stampano un colore alla volta, sdraiati sul piatto: niente supporti e niente cambi filamento. L'incastro (stretto, normale, morbido) si regola sulla tua stampante.",
      "Le misure dei mattoncini si possono usare liberamente (il brevetto è scaduto), i nomi e i loghi dei marchi no. E se la foto non è tua, chiedi il permesso prima di condividere il set.",
    ],
    tool: { to: "/fdm?tab=mattoncini", label: "Apri «Mattoncini da una foto»" },
    steps: [
      "Scegli una foto semplice e ben illuminata: un logo, un animale, un personaggio.",
      "Prova 24 bottoncini di larghezza e 4 colori, e guarda l'anteprima: se mancano dettagli, aumenta la larghezza.",
      "Stampa prima un piatto solo e prova l'incastro con un mattoncino vero: se tiene troppo o troppo poco, cambia «Incastro».",
      "Stampa gli altri piatti, un colore alla volta.",
      "Monta seguendo gli schemi, uno strato alla volta, premendo bene ogni piastrina.",
    ],
    quiz: [
      {
        q: "Perché uno strato va in un verso e quello sopra nel verso opposto?",
        options: [
          "Così ogni piastrina sopra tiene insieme più piastrine sotto, e il quadro non si sfalda",
          "Per usare meno filamento",
          "Per far vedere meglio i colori",
        ],
        correct: 0,
        explain: "È come un muro di mattoni: le giunture sfalsate e i versi incrociati legano tutte le file fra loro.",
      },
      {
        q: "Le piastrine stampate entrano troppo dure sui mattoncini veri. Cosa fai?",
        options: [
          "Scelgo un incastro più morbido e ristampo un pezzo di prova",
          "Le schiaccio forte finché entrano",
          "Aumento la larghezza in bottoncini",
        ],
        correct: 0,
        explain: "Ogni stampante esce un po' diversa: l'incastro allarga o stringe i tubetti sotto le piastrine. Si prova su un pezzo prima di stampare tutto.",
      },
      {
        q: "Posso chiamare il mio set con il nome di una marca famosa di mattoncini?",
        options: [
          "No: le misure sono libere, ma nomi e loghi sono marchi registrati",
          "Sì, basta stamparlo da sé",
          "Sì, se lo regalo",
        ],
        correct: 0,
        explain: "Il brevetto del mattoncino è scaduto, il marchio no: «piastrine compatibili» va bene, il nome della marca no.",
      },
      {
        q: "La foto viene a pezzi, senza dettagli. Cosa provi per primo?",
        options: [
          "Aumento la larghezza in bottoncini, o uso una foto più semplice con lo sfondo tolto",
          "Diminuisco i colori a 2",
          "Cambio stampante",
        ],
        correct: 0,
        explain: "Ogni bottoncino è un «pixel» di 8 mm: più bottoncini, più dettagli. Uno sfondo pulito aiuta a far risaltare il soggetto.",
      },
      {
        q: "Il tuo logo ha una scritta piccola che nel «Mosaico» a 48 bottoncini non si legge. Cosa fai?",
        options: [
          "Uso «Nitido»: la scritta viene stampata a 0,5 mm di precisione invece che a bottoncini da 8 mm",
          "Scelgo 2 colori, così la scritta diventa nitida",
          "Tolgo lo sfondo",
        ],
        correct: 0,
        explain: "Una lettera alta 6 bottoncini non si può disegnare bene con quadretti da 8 mm, qualunque colore usi: o la ingrandisci molto (192 bottoncini, un metro e mezzo) o la stampi liscia con «Nitido».",
      },
    ],
    make: "Fai un ritratto in mattoncini del tuo animale o del tuo logo, 24 bottoncini di larghezza, e montalo su una base.",
  },
  {
    id: "fdm-13",
    track: "fdm",
    title: "Kit card da montare",
    minutes: 8,
    goal: "Stampare un modellino in un colpo solo, staccarne i pezzi e montarlo a incastro, anche partendo da una tua sagoma o da un tuo modello 3D.",
    learn: [
      "Una kit card è una carta stampata in un colpo solo: i pezzi piatti stanno in una cornice, attaccati ai canali con attacchi sottili alti 1 mm, che si spezzano con le dita o con un tronchesino.",
      "I pezzi si montano a incastro, senza colla: due fessure a metà che si incontrano a croce, o una fessura passante in cui scorre un altro pezzo.",
      "Oltre ai modelli pronti puoi generarne di tuoi: una sagoma (da un'immagine, un disegno, un testo o l'IA) a croce come l'albero, un profilo con le zampe come il dinosauro, o un tuo modello 3D tagliato in fette che si incastrano a griglia.",
      "Le fessure sono sempre larghe quanto lo spessore dei pezzi più un piccolo gioco: cambiando la grandezza cambiano le sagome, non l'incastro.",
      "Prima di darti la carta, FabCompass fa un «giro di prova»: controlla che sia un pezzo unico e che, tolti gli attacchi, ogni pezzo esca intero.",
    ],
    tool: { to: "/fdm?tab=kit", label: "Apri «Kit card da montare»" },
    steps: [
      "Scegli un modello pronto, o «Fatte da te» e la sagoma, il testo o il modello 3D.",
      "Scegli la grandezza: guarda nell'anteprima quante carte servono.",
      "Stampa la carta, staccane i pezzi e togli con una lima il residuo degli attacchi.",
      "Monta seguendo i numeri stampati sulla cornice.",
    ],
    quiz: [
      {
        q: "La tua sagoma a croce viene rifiutata: «non ha una parte piena abbastanza larga». Cosa provi?",
        options: [
          "Una sagoma più piena al centro, una dimensione più grande o «con zampe»",
          "Più fette per lato",
          "Un'altra stampante",
        ],
        correct: 0,
        explain: "La fessura deve passare in una parte piena dal basso all'alto, con materiale ai lati: una sagoma tutta punte o fili sottili non la regge.",
      },
      {
        q: "Perché gli attacchi alla cornice sono alti solo 1 mm?",
        options: [
          "Per spezzarli facilmente e pulito, senza rovinare il pezzo",
          "Per risparmiare filamento",
          "Perché la stampante non sa fare di più",
        ],
        correct: 0,
        explain: "Un attacco basso e stretto si piega e si stacca alla base: sul pezzo resta solo un residuo piccolo da limare.",
      },
      {
        q: "Hai tagliato un tuo modello 3D a fette: in che ordine monti?",
        options: [
          "Prima in piedi le fette con le fessure in alto, poi dall'alto quelle con le fessure in basso, a croce",
          "Una fetta alla volta, incollandole",
          "In un ordine qualsiasi",
        ],
        correct: 0,
        explain: "In ogni incrocio una fetta ha la fessura dall'alto e l'altra dal basso: si incontrano a metà, come le due sagome dell'albero.",
      },
    ],
    make: "Fai la kit card del tuo animale preferito, disegnato di profilo con le zampe, e regalala a un bambino da montare.",
  },
  {
    id: "fdm-14",
    track: "fdm",
    title: "Supporti che si staccano bene",
    minutes: 12,
    goal: "Fare supporti che si staccano con le dita e lasciano il sotto del pezzo liscio, sulla tua stampante e col tuo filamento.",
    learn: [
      "Il supporto non tocca il pezzo: fra i due c'è uno spazio di circa 0,1-0,3 mm. È quello spazio a decidere tutto.",
      "Spazio troppo piccolo: il supporto si incolla al pezzo, non si stacca o strappa via la superficie. Spazio troppo grande: il pezzo si appoggia sul vuoto e il sotto viene cadente, ruvido, a spaghetti.",
      "L'interfaccia sono gli ultimi strati del supporto, fitti e piatti: fanno da tavolo al pezzo. Più strati fitti danno un sotto più liscio, ma si stacca un po' più duro.",
      "Lo spazio giusto dipende dalla stampante e dal filamento (anche dalla temperatura): con la «Prova dei supporti» stampi 5 mensoline con 5 spazi diversi e scegli la migliore. FabCompass la usa da sola in tutte le stampe dopo con quel filamento.",
      "Supporti ad albero: toccano il pezzo in pochi punti e si staccano più facilmente, ideali sotto forme curve (statuine, teste). Supporti normali: migliori sotto superfici piatte e larghe.",
      "Con più filamenti (AMS o più testine) l'interfaccia si può fare in un materiale che non si attacca al pezzo: PETG sotto il PLA (e viceversa), o un filamento «per supporti». Allora lo spazio è zero, il supporto si stacca da solo e il sotto è quasi liscio come il sopra. Costa un cambio filamento per ogni zona di interfaccia.",
      "Spesso il supporto migliore è quello che non serve: gira il pezzo in modo che la parte piatta più grande stia sul piatto, e gli sbalzi restino sotto i 45°.",
      "La prova ha tre serie. «Normale» va da 0,10 a 0,26 mm. «Fine» va da 0 a 0,16 mm, per i filamenti che si staccano bene anche nella mensolina 1. «Interfaccia in un altro filamento» tiene la distanza a 0 e prova quanto è fitta l'interfaccia: piena, 0,2, 0,3 o 0,5 mm fra le righe. Questo valore resta a parte e vale solo per le stampe con l'interfaccia nell'altro filamento.",
      "Dopo la distanza c'è la prova dell'interfaccia, con un filamento solo: righe rade si staccano facilmente ma lasciano il sotto rigato, l'interfaccia piena lo lascia liscio ma si stacca più duro.",
      "Le distanze escono esatte nelle stampe con un filamento solo. Nelle stampe a più colori, con la torre di spurgo, OrcaSlicer le porta a uno strato intero: 0 resta 0, le altre diventano l'altezza di uno strato (0,20 con strati da 0,2).",
    ],
    tool: { to: "/fdm?tab=calibra&idea=supporti", label: "Apri la «Prova dei supporti»" },
    steps: [
      "Apri Calibra → Supporti, scegli la stampante e il filamento che usi di solito.",
      "Stampa la prova: 5 mensoline, i puntini in cima dicono il numero.",
      "Stacca il supporto da ognuna con le dita e tocca il sotto del ripiano.",
      "Scegli quella con lo spazio più piccolo che si stacca ancora con le dita e salva.",
      "Se anche la mensolina 1 si stacca bene, rifai la prova con la serie «Fine».",
      "Poi fai la prova «Interfaccia dei supporti» e salva la mensolina più fitta che si stacca ancora senza fatica.",
      "Se la stampante ha più filamenti, prova la serie «Interfaccia in un altro filamento»: PETG nella testina o nello slot 2 sotto un pezzo in PLA nella 1.",
    ],
    quiz: [
      {
        q: "Il supporto non si stacca e strappa il sotto del pezzo. Cosa cambi?",
        options: [
          "Aumento lo spazio fra supporto e pezzo (e se serve abbasso un po' la temperatura)",
          "Diminuisco lo spazio fra supporto e pezzo",
          "Tolgo l'interfaccia",
        ],
        correct: 0,
        explain: "Spazio piccolo = supporto incollato. Con uno spazio più grande si stacca; anche una temperatura più bassa attacca meno.",
      },
      {
        q: "Il supporto si stacca bene ma il sotto è cadente e ruvido. Cosa cambi?",
        options: [
          "Diminuisco lo spazio, o uso l'interfaccia in un altro filamento",
          "Aumento lo spazio",
          "Stampo più veloce",
        ],
        correct: 0,
        explain: "Con troppo spazio il pezzo si appoggia sul vuoto. Meno spazio, o un'interfaccia che non si attacca a spazio zero, danno un sotto più liscio.",
      },
      {
        q: "Perché PETG sotto un pezzo in PLA si stacca da solo?",
        options: [
          "Perché PLA e PETG non si saldano fra loro, anche appoggiati senza spazio",
          "Perché il PETG è più morbido",
          "Perché il PETG si scioglie in acqua",
        ],
        correct: 0,
        explain: "Due materiali che non si saldano: il supporto tocca il pezzo (sotto liscio) ma non ci si incolla. Il PETG non si scioglie in acqua: quello è il PVA.",
      },
      {
        q: "Sotto la testa di una statuina, quali supporti scegli?",
        options: [
          "Ad albero: toccano in pochi punti e si staccano meglio dalle forme curve",
          "Normali: sono sempre migliori",
          "Nessuno: le curve non ne hanno bisogno",
        ],
        correct: 0,
        explain: "Gli alberi seguono la forma e toccano poco; i normali sono migliori sotto superfici piatte e larghe.",
      },
      {
        q: "Con l'interfaccia in PETG sotto un pezzo in PLA, cosa provano le mensoline della serie «altro»?",
        options: [
          "Quanto è fitta l'interfaccia: la distanza resta 0, perché i due materiali non si saldano",
          "Distanze da 0,10 a 0,26 mm, come la serie normale",
          "La temperatura del PETG",
        ],
        correct: 0,
        explain: "Con due materiali che non si saldano lo 0 è la scelta giusta. Resta da scegliere quanto sono fitte le righe dell'interfaccia: più fitte, sotto più liscio.",
      },
      {
        q: "Hai salvato 0,12 mm e stampi un pezzo a due colori con la torre di spurgo, strati da 0,2. Che distanza usa lo slicer?",
        options: [
          "Uno strato intero, 0,20 mm: con più filamenti gli strati del supporto restano allineati a quelli del pezzo",
          "0,12 mm esatti",
          "0, perché ci sono due colori",
        ],
        correct: 0,
        explain: "Con un filamento solo OrcaSlicer adatta gli strati del supporto e la distanza esce esatta; con la torre di spurgo gli strati devono essere allineati, quindi la distanza diventa 0 o uno strato intero.",
      },
    ],
    make: "Stampa la prova dei supporti, salva lo spazio giusto e ristampa un modello che prima aveva il sotto brutto: confronta.",
  },
  {
    id: "fdm-15",
    track: "fdm",
    title: "Calibrare la stampante: l'ordine delle prove",
    minutes: 10,
    goal: "Sapere quali prove fare, in che ordine e quando rifarle, per stampe pulite con ogni filamento.",
    learn: [
      "Prima di tutto il piatto: pulito (acqua e sapone, niente dita) e un primo strato che si schiaccia bene. Se il primo strato non tiene, nessuna prova dopo è affidabile.",
      "1. Temperatura: viene prima perché cambia tutto il resto (quanto scorre la plastica, quanto si attacca).",
      "2. Flusso: quanta plastica esce. 3. Pressure advance: angoli netti. 4. Retrazione: niente fili. Ognuna usa i valori trovati prima.",
      "5. Supporti: lo spazio fra supporto e pezzo, dopo la temperatura, perché una plastica più calda si attacca di più.",
      "Incastri: una volta per stampante (non per filamento), per i pezzi divisi e quelli da montare.",
      "Con un filamento nuovo c'è la calibrazione rapida: due stampe invece di cinque. Prima la torre della temperatura, da sola, perché la temperatura cambia per tutto il piatto. Poi un piatto con 5 blocchetti del flusso, 5 mensoline dei supporti e la torre della retrazione: circa 25 g.",
      "Sul piatto ogni blocchetto ha il suo flusso, impostato pezzo per pezzo nello slicer, e i puntini in cima dicono il numero. Il pressure advance resta una prova a parte: vale per tutta la testina.",
      "I valori restano salvati per stampante e filamento e FabCompass li usa da soli. Rifai le prove con un filamento nuovo (anche lo stesso materiale di un'altra marca), dopo aver cambiato l'ugello, o se le stampe peggiorano.",
      "Dopo «Salva questo valore» FabCompass chiede di che filamento si tratta: marca, tipo e colore. Il colore non cambia i valori: stessa marca e stesso tipo valgono per tutti i colori. Se la bobina non è nel Magazzino la aggiungi lì.",
      "Nel Magazzino ogni bobina mostra un'icona per ogni stampante: ✓ calibrata, ! da fare. Se calibri due marche con lo stesso profilo, quella che usi va rimessa con «Usa queste calibrazioni».",
    ],
    tool: { to: "/fdm?tab=calibra", label: "Apri «Calibra il filamento»" },
    steps: [
      "Pulisci il piatto e stampa un cubo di prova: guarda che il primo strato sia liscio e attaccato.",
      "Con un filamento nuovo apri «Filamento nuovo? Calibrazione rapida»: prima la torre della temperatura, poi il piatto con flusso, supporti e retrazione.",
      "Oppure fai le prove una alla volta, nell'ordine dei numeri in Calibra: temperatura, flusso, pressure advance, retrazione, supporti.",
      "Una volta sola per la stampante: la prova degli incastri.",
      "Dopo ogni prova scegli marca, tipo e colore del filamento: nel Magazzino vedrai le sue bobine calibrate.",
      "Se cambi marca ricomincia dalla temperatura; per tornare a una marca già calibrata usa «Usa queste calibrazioni» nel Magazzino.",
    ],
    quiz: [
      {
        q: "Perché la temperatura si calibra per prima?",
        options: [
          "Perché cambia come scorre e come si attacca la plastica: le altre prove dipendono da lei",
          "Perché è la prova più corta",
          "Non c'è un ordine",
        ],
        correct: 0,
        explain: "Flusso, angoli, fili e supporti cambiano con la temperatura: se la cambi dopo, le altre prove vanno rifatte.",
      },
      {
        q: "Hai comprato lo stesso PLA ma di un'altra marca. Cosa fai?",
        options: [
          "Rifaccio le prove per quel filamento, a partire dalla temperatura",
          "Niente: PLA è PLA",
          "Rifaccio solo la prova degli incastri",
        ],
        correct: 0,
        explain: "Ogni marca ha la sua ricetta: temperatura e flusso giusti possono cambiare parecchio.",
      },
      {
        q: "La prova degli incastri va rifatta per ogni filamento?",
        options: [
          "No: una volta per stampante",
          "Sì, sempre",
          "Solo per il PETG",
        ],
        correct: 0,
        explain: "Il gioco degli incastri dipende soprattutto dalla stampante; FabCompass lo salva per stampante.",
      },
      {
        q: "Hai calibrato il PLA+ Sunlu rosso. Nel Magazzino, la bobina di PLA+ Sunlu blu risulta calibrata?",
        options: [
          "Sì: stessa marca e stesso tipo, il colore non cambia i valori",
          "No: ogni colore va calibrato da capo",
          "Solo se è nella stessa stampante da più di un mese",
        ],
        correct: 0,
        explain: "Il colore cambia pochissimo il modo di stampare: FabCompass usa la stessa calibrazione e ti dice su quale colore l'hai fatta.",
      },
      {
        q: "Perché la calibrazione rapida è in due stampe e non in una?",
        options: [
          "Perché la temperatura cambia per tutto il piatto: le altre prove vanno stampate alla temperatura già scelta",
          "Perché il piatto non è abbastanza grande",
          "Perché lo slicer non accetta più di cinque pezzi",
        ],
        correct: 0,
        explain: "L'ugello è uno: se la temperatura cambiasse salendo, anche flusso, supporti e retrazione verrebbero provati a temperature diverse e i risultati non varrebbero.",
      },
      {
        q: "Hai calibrato due marche di PLA con lo stesso profilo «Generic PLA». Come scegli quali valori usare?",
        options: [
          "Nel Magazzino, sulla bobina che metti in stampante, premo «Usa queste calibrazioni»",
          "Rifaccio tutte le prove ogni volta che cambio bobina",
          "Non si può: vale sempre la prima marca calibrata",
        ],
        correct: 0,
        explain: "I valori di ogni marca restano salvati: il profilo usa quelli dell'ultima marca calibrata o di quella che rimetti tu.",
      },
    ],
    make: "Calibra da zero un filamento nuovo seguendo l'ordine, poi stampa un modello che conosci e confrontalo con una stampa vecchia.",
  },
  {
    id: "fdm-16",
    track: "fdm",
    title: "Quadro a strati con la luce",
    minutes: 10,
    goal: "Fare un quadro con l'immagine divisa in lastre una dietro l'altra, illuminate da una striscia LED nella base: stampate in 3D o in plexiglass al laser.",
    learn: [
      "L'immagine viene divisa per toni: le parti chiare vanno sulla lastra dietro, le più scure su quella davanti. Guardando il quadro i toni stanno a profondità diverse e il disegno sembra in 3D.",
      "Stampa 3D: ogni lastra è sottile (0,6 mm) dove passa la luce e spessa (1,6 mm) dove c'è il disegno. La lastra dietro ha tutto il soggetto, quella davanti solo le parti più scure: in controluce le zone scure attraversano più plastica e restano più scure, come in una litofania. Per questo le lastre vanno in filamento bianco o trasparente.",
      "Laser: le lastre sono di plexiglass trasparente e ognuna ha incisa la sua parte. L'incisione è ruvida e cattura la luce che entra dal bordo di sotto: si accende, il resto resta trasparente.",
      "Il plexiglass trasparente si lavora con un laser CO2 o UV. Il diodo blu e la fibra non lo lavorano: la loro luce lo attraversa.",
      "La base ha le fessure passanti: le lastre poggiano alle estremità e in mezzo, sotto, c'è il canale per una striscia LED USB. La base stampata esce capovolta, senza supporti; quella al laser è fatta di strati di compensato incollati.",
      "Le misure dipendono solo da immagine, numero di lastre, grandezza e distanza: con gli stessi valori puoi fare le lastre al laser e la base stampata, o il contrario.",
      "Vengono meglio le immagini con forme nette e pochi toni separati: un'auto di profilo, un logo, un paesaggio a sagome. Nelle foto togli lo sfondo.",
    ],
    tool: { to: "/fdm?tab=strati", label: "Apri il «Quadro a strati con la luce»" },
    steps: [
      "Apri Stampa 3D → Idee da stampare → «Quadro a strati con la luce» e scegli un'immagine (o creala con l'IA).",
      "Scegli 3 lastre e 100 mm: guarda come l'immagine si divide nei toni.",
      "Stampa la base e poi le lastre in filamento bianco o trasparente, con il rilievo verso l'alto.",
      "Infila la striscia LED nel canale, poi le lastre dalla 1 (dietro) all'ultima (davanti).",
      "Se hai un laser CO2 o UV, prova le lastre in plexiglass: Laser → Idee → «Quadro a strati: le lastre», stessa immagine e stesse misure.",
    ],
    quiz: [
      {
        q: "Su quale lastra finiscono le parti più scure dell'immagine?",
        options: ["Su quella davanti", "Su quella dietro", "Su tutte allo stesso modo"],
        correct: 0,
        explain: "Dietro le parti chiare, davanti le più scure: così i toni stanno a profondità diverse.",
      },
      {
        q: "Vuoi le lastre in plexiglass trasparente ma hai solo un laser a diodo blu. Cosa fai?",
        options: [
          "Stampo le lastre in 3D in filamento bianco o trasparente, o le faccio fare a chi ha un laser CO2 o UV",
          "Metto la potenza al 100%",
          "Faccio più passate",
        ],
        correct: 0,
        explain: "La luce blu attraversa il plexiglass trasparente senza scaldarlo: non incide e può bruciare il piano sotto. Con la stessa immagine e le stesse misure le lastre stampate entrano nella stessa base.",
      },
      {
        q: "Perché le lastre stampate vanno in filamento bianco o trasparente?",
        options: ["Perché la luce deve attraversarle", "Perché il nero non si stampa sottile", "Perché la base è bianca"],
        correct: 0,
        explain: "La luce passa dove la lastra è sottile e si ferma dove è spessa: con un filamento scuro non passerebbe da nessuna parte.",
      },
    ],
    make: "Un quadro a 3 lastre da 100 mm con una striscia LED USB, da un'immagine che ti piace: la tua auto, il tuo animale, il logo del tuo gruppo.",
  },
  {
    id: "fdm-17",
    track: "fdm",
    title: "Ingranaggi che girano davvero",
    minutes: 8,
    goal: "Fare due ruote dentate che ingranano, stampate, al laser o con la CNC, e capire modulo, denti e gioco.",
    learn: [
      "Il modulo è la grandezza dei denti. Due ruote ingranano solo se hanno lo stesso modulo: il numero di denti può cambiare.",
      "Il rapporto è il numero di denti della ruota grande diviso quello della piccola: con 12 e 24 denti la piccola fa due giri per ogni giro della grande, e la grande gira più piano ma con più forza.",
      "La distanza fra i centri è modulo × (denti 1 + denti 2) / 2: FabCompass la calcola e la usa per la base con i perni.",
      "Il profilo dei denti è a evolvente, come negli ingranaggi veri: i denti rotolano uno sull'altro invece di strisciare. In più c'è un piccolo gioco, così le ruote stampate non si incastrano.",
      "Sotto i 12 denti il dente si assottiglia alla base. Con la CNC lo spazio fra i denti deve essere più largo della fresa: per questo serve un modulo più grande o una fresa più piccola.",
    ],
    tool: { to: "/fdm?tab=retro&idea=ingranaggi", label: "Apri gli «Ingranaggi»" },
    steps: [
      "Apri Stampa 3D → Idee da stampare → «Ingranaggi» e scegli «Due ruote con la base e i perni».",
      "Lascia il modulo 2 e prova 12 e 24 denti: leggi nelle note il rapporto e la distanza fra i centri.",
      "Stampa le ruote in piano con il 100% di riempimento e infilale sui perni della base.",
      "Gira la piccola e conta: quanti giri fa mentre la grande ne fa uno?",
    ],
    quiz: [
      {
        q: "Due ruote possono ingranare con moduli diversi?",
        options: ["No: il modulo deve essere lo stesso", "Sì, se hanno lo stesso numero di denti", "Sì, basta più gioco"],
        correct: 0,
        explain: "Il modulo è la grandezza del dente: denti di grandezze diverse non entrano uno nell'altro.",
      },
      {
        q: "Una ruota da 12 denti spinge una da 36. Quanti giri fa la piccola per un giro della grande?",
        options: ["3", "1", "12"],
        correct: 0,
        explain: "36 / 12 = 3: la piccola fa tre giri, la grande uno, più piano e con più forza.",
      },
      {
        q: "Con la CNC il programma ti dice che il modulo è troppo piccolo per la fresa. Cosa fai?",
        options: ["Aumento il modulo o uso una fresa più piccola", "Aumento la velocità", "Riduco lo spessore"],
        correct: 0,
        explain: "Lo spazio fra due denti deve essere più largo della fresa, altrimenti la fresa non ci entra.",
      },
    ],
    make: "Una coppia di ingranaggi da 12 e 24 denti con la base: regalali a un bambino curioso.",
  },
  {
    id: "fdm-18",
    track: "fdm",
    title: "Stampato già montato: l'animale snodato",
    minutes: 9,
    goal: "Stampare in un pezzo solo un oggetto con parti che si muovono, e capire il gioco fra le parti.",
    learn: [
      "«Print in place» vuol dire che le parti escono già montate: fra un pezzo e l'altro c'è un piccolo spazio vuoto, il gioco, che la stampante non deve chiudere.",
      "Nell'animale snodato ogni segmento finisce con una pallina vista dall'alto, che sta nell'incavo del segmento dopo. Il gioco tutto intorno è di 0,45 mm.",
      "Se gli snodi restano incollati, quasi sempre la colpa è del primo strato troppo schiacciato, che si allarga e chiude il gioco: il «piede d'elefante».",
      "Appena tolto dal piatto, piega piano ogni snodo a destra e a sinistra: si staccano i fili sottili rimasti fra le parti.",
      "La stessa idea vale per il dado da gioco a due colori: le parti sono separate e si stampano insieme.",
      "Il dado può avere 4, 6, 8, 10, 12 o 20 facce. Sulle facce puoi mettere numeri, parole tue o piccole immagini (cuore, stella, luna… o un disegno tuo): ogni segno è un pezzo a parte, nel secondo colore.",
      "Nei dadi veri le facce opposte sommano sempre uguale (7 nel dado da 6, 21 in quello da 20), e il 6 e il 9 hanno una lineetta sotto per non confonderli. Nel dado da 4 vale il numero che sta in alto, sulla punta.",
    ],
    tool: { to: "/fdm?tab=retro&idea=snodato", label: "Apri l'«Animale snodato»" },
    steps: [
      "Apri Stampa 3D → Idee da stampare → «Animale snodato» e scegli il serpente.",
      "Guarda nell'anteprima le palline negli incavi: sono gli snodi.",
      "Stampalo piatto, senza supporti, con il piatto pulito e il primo strato regolato bene.",
      "Toglilo dal piatto e piega piano ogni snodo finché si muove libero.",
      "Apri «Dado da gioco», scegli 20 facce e «Piccole immagini», o i numeri, e stampalo appoggiato su una faccia.",
    ],
    quiz: [
      {
        q: "Gli snodi escono incollati fra loro. Qual è la causa più probabile?",
        options: ["Il primo strato troppo schiacciato", "Il riempimento troppo basso", "Il filamento del colore sbagliato"],
        correct: 0,
        explain: "Il primo strato schiacciato si allarga e riempie il gioco di 0,45 mm fra le parti.",
      },
      {
        q: "Cosa vuol dire «stampato già montato»?",
        options: ["Le parti escono separate da un piccolo gioco, già al loro posto", "Le parti si incollano dopo la stampa", "Serve una stampante multicolore"],
        correct: 0,
        explain: "Le parti si stampano insieme, ognuna al suo posto, con uno spazio vuoto fra l'una e l'altra.",
      },
      {
        q: "In un dado da 20 facce, perché il 6 e il 9 hanno una lineetta sotto?",
        options: ["Perché girati sottosopra si confonderebbero", "Per far rotolare meglio il dado", "Perché sono le facce più pesanti"],
        correct: 0,
        explain: "Su un dado con tante facce i numeri sono girati in tutte le direzioni: la lineetta dice quale dei due è il 6 e quale il 9.",
      },
    ],
    make: "Un drago snodato da 16 cm per la scrivania, o il tuo animale da una foto di profilo.",
  },
  {
    id: "fdm-19",
    track: "fdm",
    title: "Mappe in rilievo e mappe della città",
    minutes: 10,
    goal: "Trasformare un luogo vero in un plastico stampato, scavato con la CNC o in una mappa incisa al laser.",
    learn: [
      "Scrivi il nome di un luogo o le coordinate: FabCompass lo cerca su OpenStreetMap e scarica le quote del terreno o le strade. Serve internet, e si manda solo il luogo cercato.",
      "Le montagne vere sono basse rispetto alla loro larghezza: in un plastico di 12 cm per 15 km anche il Monte Bianco sarebbe alto pochi millimetri. Per questo c'è l'«esagerazione»: moltiplica le altezze.",
      "Una zona quasi piatta (una città in pianura) viene liscia anche con l'esagerazione: scegli colline, montagne, isole o vulcani.",
      "Con la CNC le cime restano alla superficie del legno e le valli vengono scavate; al laser invece si incidono le strade, i fiumi e i laghi.",
      "I dati delle strade sono di OpenStreetMap: se regali o vendi la mappa, scrivi «© OpenStreetMap» sul retro.",
      "Nella mappa stampata puoi aggiungere sopra il terreno strade, acqua ed edifici, ognuno nel suo colore. Gli edifici hanno l'altezza vera quando OpenStreetMap la conosce (o i piani), altrimenti un'altezza tipica.",
      "Con gli edifici la zona va tenuta piccola, da 0,5 a 2 km (al massimo 3): su 12 cm per 5 km una casa sarebbe più sottile dell'ugello e sparirebbe.",
      "Strade ed edifici arrivano dai server di OpenStreetMap, che a volte sono occupati. Se vuoi non dipendere da loro, scarica una volta la mappa della tua nazione (o della tua regione) sul PC: poi funziona anche quando i server non rispondono.",
      "Nei paesi piccoli spesso nessuno ha ancora disegnato le case su OpenStreetMap. Dove mancano, FabCompass aggiunge gli edifici che Microsoft ha riconosciuto dalle foto satellitari, con l'altezza stimata; quelli già disegnati restano, perché sono più precisi. Se vuoi solo OpenStreetMap, sceglilo in «Da dove prendere gli edifici».",
      "Le case più piccole dell'ugello vengono allargate quanto basta per stamparle; restano fuori solo baracche e box. Per averle tutte in scala esatta scegli una zona più piccola.",
    ],
    tool: { to: "/fdm?tab=retro&idea=mappa", label: "Apri la «Mappa in rilievo»" },
    steps: [
      "Apri Stampa 3D → Idee da stampare → «Mappa in rilievo» e scrivi una montagna o un'isola che conosci.",
      "Prova l'esagerazione a 1 e poi a 3: guarda come cambiano le valli.",
      "Stampa con strati sottili (0,12-0,16 mm); se vuoi, cambia filamento in bianco vicino alle cime.",
      "Con il laser prova «Mappa della città» con il quartiere dove sei cresciuto.",
      "Rifai la mappa del centro della tua città con «Anche gli edifici», zona da 1-1,5 km, e stampa edifici e strade in un altro colore.",
    ],
    quiz: [
      {
        q: "Il plastico della tua città in pianura esce quasi liscio. Perché?",
        options: ["Perché la zona è quasi piatta: meglio colline o montagne", "Perché la stampante è starata", "Perché mancano i supporti"],
        correct: 0,
        explain: "Le differenze di quota in pianura sono di pochi metri: anche moltiplicate restano piccole.",
      },
      {
        q: "A cosa serve l'esagerazione delle altezze?",
        options: ["A rendere visibili le montagne, che in scala sarebbero bassissime", "A stampare più veloce", "A ingrandire la zona"],
        correct: 0,
        explain: "In scala una montagna è quasi piatta: l'esagerazione moltiplica le altezze lasciando uguali le misure in pianta.",
      },
      {
        q: "Vuoi il centro della tua città con gli edifici. Che zona scegli?",
        options: ["Piccola, da 0,5 a 2 km: le case restano più larghe dell'ugello", "Grande, 10 km, così c'è tutta la città", "Non conta, le case si vedono sempre"],
        correct: 0,
        explain: "Su 12 cm per 10 km una casa di 15 m diventerebbe meno di 0,2 mm: troppo sottile da stampare. Su 1,5 km diventa più di 1 mm.",
      },
      {
        q: "I server di OpenStreetMap non rispondono e la mappa con le strade non parte. Cosa puoi fare?",
        options: ["Scaricare una volta la mappa della tua nazione sul PC, così non dipendi più da loro", "Aumentare l'esagerazione", "Scegliere «Solo il terreno» per sempre"],
        correct: 0,
        explain: "Con la mappa della nazione (o della regione) sul PC, edifici, strade e acqua li prendo dal tuo computer; le quote restano salvate dopo il primo uso.",
      },
      {
        q: "Nel tuo paese le strade ci sono ma le case quasi no. Perché?",
        options: ["Su OpenStreetMap non le ha ancora disegnate nessuno: FabCompass aggiunge quelle riconosciute da Microsoft dalle foto satellitari", "Perché l'esagerazione è troppo bassa", "Perché le case escono solo nelle città grandi"],
        correct: 0,
        explain: "OpenStreetMap è disegnato a mano dai volontari e nei paesi piccoli mancano spesso gli edifici. Con «OpenStreetMap + Microsoft dove mancano» arrivano quelli riconosciuti dalle foto; puoi anche disegnarli tu su openstreetmap.org.",
      },
    ],
    make: "Il plastico della montagna o dell'isola delle tue vacanze, oppure la mappa incisa del luogo dove vi siete conosciuti.",
  },
  {
    id: "fdm-20",
    track: "fdm",
    title: "Mettere in ordine: Gridfinity e scatole per l'elettronica",
    minutes: 7,
    goal: "Organizzare un cassetto con contenitori a griglia e chiudere una scheda elettronica in una scatola su misura.",
    learn: [
      "Gridfinity è uno standard aperto: una griglia da 42 mm con altezze a passi di 7 mm. La base va nel cassetto, i contenitori si incastrano dove vuoi e si spostano quando cambi idea.",
      "Per sapere quante celle ci stanno, misura il fondo del cassetto e dividi per 42. Se la base è più grande del piatto, FabCompass la divide in pezzi che si accostano.",
      "I contenitori sono compatibili con quelli che trovi online: puoi mescolare i tuoi con quelli scaricati.",
      "La scatola per l'elettronica conosce le misure e i fori di Arduino Uno e Raspberry Pi: le colonnine sono già al posto giusto, per viti M3 autofilettanti.",
      "Le aperture dei lati sono all'altezza di un connettore sopra la scheda; se la tua presa è altrove, allarga il foro con una lima.",
    ],
    tool: { to: "/fdm?tab=retro&idea=gridfinity", label: "Apri «Cassetti in ordine»" },
    steps: [
      "Misura un cassetto e calcola le celle: larghezza / 42 e profondità / 42.",
      "Stampa la base (o il primo pezzo) e un contenitore 2×1 alto 6 unità.",
      "Prova l'incastro: il contenitore deve entrare senza forzare e restare fermo.",
      "Se hai una scheda elettronica, apri «Scatola per l'elettronica» e scegli la tua.",
    ],
    quiz: [
      {
        q: "Il fondo del cassetto è 300 × 220 mm. Quante celle Gridfinity ci stanno?",
        options: ["7 × 5", "6 × 4", "8 × 6"],
        correct: 0,
        explain: "300 / 42 = 7,1 e 220 / 42 = 5,2: si prende la parte intera, 7 × 5.",
      },
      {
        q: "La presa USB della tua scheda è più in alto dell'apertura. Cosa fai?",
        options: ["Allargo il foro con una lima", "Ristampo con più riempimento", "Tolgo le colonnine"],
        correct: 0,
        explain: "È plastica: una lima o un cutter sistemano il foro in un minuto.",
      },
    ],
    make: "Il cassetto delle viti in ordine, oppure la scatola per il progetto Arduino che hai lasciato sul tavolo.",
  },
  {
    id: "fdm-21",
    track: "fdm",
    title: "Regali per la casa: orologio, paralume, decorazioni",
    minutes: 7,
    goal: "Fare un orologio da parete, un paralume traforato e le decorazioni di Natale, sapendo cosa comprare e cosa evitare.",
    learn: [
      "L'orologio usa un meccanismo al quarzo da parete con perno da 8 mm, che costa pochi euro: il foro nel quadrante è già della misura giusta. Il filetto del perno deve essere più lungo del quadrante.",
      "Lo stesso quadrante si stampa, si taglia al laser o si fresa con la CNC: cambia solo come vengono i numeri (in rilievo, incisi o con la fresa a V).",
      "Nel paralume usa solo lampadine LED: scaldano poco. Le lampadine a incandescenza e le alogene deformano il PLA. Niente candele vere.",
      "Il paralume si stampa con la bocca larga sul piatto, senza supporti: i fori piccoli fanno il ponte da soli.",
      "Le decorazioni e il campionario dei filamenti sono piccoli e veloci: ottimi per provare un filamento nuovo o il secondo colore.",
      "Una decorazione con il nome si può stampare a testa in giù: il nome (o il disegno) sta sul piatto, piatto e a filo, e viene liscio come il piatto. Nel file è a specchio, così girata si legge dritto. È lo stesso trucco dei QR code a filo.",
    ],
    tool: { to: "/fdm?tab=retro&idea=orologio", label: "Apri l'«Orologio da parete»" },
    steps: [
      "Compra un meccanismo al quarzo da parete con perno da 8 mm e le lancette.",
      "Apri «Orologio da parete», scegli numeri e scritta e stampa il quadrante (o fallo al laser se è più grande del piatto).",
      "Avvita il meccanismo da dietro con il dado del perno e metti le lancette sulle 12.",
      "Prova anche il «Paralume traforato» con una lampadina LED.",
    ],
    quiz: [
      {
        q: "Che lampadina metti nel paralume stampato in PLA?",
        options: ["Una LED", "Un'alogena", "Una a incandescenza"],
        correct: 0,
        explain: "La LED scalda poco; alogene e incandescenza scaldano tanto e il PLA si deforma già a 60 °C.",
      },
      {
        q: "Il quadrante della CNC è spesso 12 mm e il perno del meccanismo arriva a 6 mm. Cosa fai?",
        options: ["Compro un meccanismo con il perno lungo, o faccio il quadrante più sottile", "Allargo il foro", "Incollo il meccanismo davanti"],
        correct: 0,
        explain: "Il filetto del perno deve attraversare tutto il quadrante per avvitare il dado davanti.",
      },
      {
        q: "Vuoi il nome sulla pallina di Natale piatto e liscio, non in rilievo. Cosa scegli?",
        options: ["«A testa in giù»: il nome si stampa sul piatto, a filo", "Un nome più alto", "Un carattere più sottile"],
        correct: 0,
        explain: "Stampata a testa in giù, la faccia col nome è quella sul piatto: viene liscia e il nome è a filo, nell'altro colore. Nel file è a specchio, girata si legge dritto.",
      },
    ],
    make: "Un orologio con il nome di famiglia per la cucina, o una pallina di Natale per ogni persona di casa.",
  },
  {
    id: "fdm-22",
    track: "fdm",
    title: "Un quadrante per l'orologio da polso",
    minutes: 6,
    goal: "Stampare il quadrante per un orologio da polso fatto da te (un «mod»), sapendo quali misure controllare prima.",
    learn: [
      "Il movimento più usato per farsi un orologio è il Seiko NH35 (o NH36, che mostra anche il giorno): i suoi quadranti sono larghi 28,5 mm, ed è la misura di partenza.",
      "Un quadrante di metallo è spesso circa 0,4 mm; quello stampato 0,6. Sopra ci girano le lancette: per questo indici e scritte sono a filo, nell'ultimo strato, e non sporgono.",
      "Con una stampante multicolore gli indici escono in un secondo colore. Con un filamento che si illumina al buio si leggono anche di notte.",
      "Lo sfondo può avere un motivo come i quadranti veri: raggi (soleil), onde (guilloché), quadretti (clous de Paris), righe, oppure un tuo disegno. La stampante lo scava nell'ultimo strato, il laser lo incide a linee sottili, la CNC lo segue con la fresa a V.",
      "Al laser si incide un quadrante grezzo di alluminio anodizzato (il diodo non taglia il metallo) o si taglia da materiale sottile come pelle o cartoncino. Con la CNC si ricava da un foglio di alluminio o ottone da 1-1,5 mm.",
      "Il quadrante stampato non ha i piedini: si attacca al movimento con i bollini biadesivi per quadranti («dial dots»).",
      "Foro centrale e finestra della data cambiano da movimento a movimento: si stampa una prova, la si appoggia e si correggono le misure.",
    ],
    tool: { to: "/fdm?tab=retro&idea=polso", label: "Apri il «Quadrante per orologio da polso»" },
    steps: [
      "Misura il quadrante che vuoi sostituire (o leggi la misura della cassa) e controlla che il movimento sia un NH35/NH36.",
      "Apri «Quadrante per orologio da polso», scegli indici, scritte e se vuoi la finestra della data.",
      "Stampa una prova in un colore solo e appoggiala sul movimento: il perno passa dal foro? Il numero della data è al centro della finestra?",
      "Correggi le misure fra le impostazioni avanzate, poi stampa quello vero a 0,1 mm per strato con la stiratura.",
      "Attacca il quadrante con i bollini biadesivi e rimetti le lancette, la lancetta delle ore per prima.",
    ],
    quiz: [
      {
        q: "Perché indici e scritte sono a filo e non in rilievo?",
        options: ["Perché sopra il quadrante girano le lancette e non devono toccare", "Perché il rilievo non si può stampare", "Per risparmiare filamento"],
        correct: 0,
        explain: "Fra quadrante e lancette c'è pochissimo spazio: tutto quello che sporge rischia di fermarle.",
      },
      {
        q: "Il numero della data si vede metà fuori dalla finestra. Cosa fai?",
        options: ["Correggo la distanza della finestra dal centro e ristampo", "Allargo il foro centrale", "Giro le lancette"],
        correct: 0,
        explain: "La posizione della data cambia da movimento a movimento: la prova serve proprio a trovare la distanza giusta.",
      },
      {
        q: "Come si fissa il quadrante stampato sul movimento?",
        options: ["Con i bollini biadesivi per quadranti", "Con la colla a caldo", "Con due viti"],
        correct: 0,
        explain: "Il quadrante stampato non ha i piedini: i bollini biadesivi lo tengono fermo e si tolgono senza rovinare niente.",
      },
      {
        q: "Vuoi un quadrante di metallo con lo sfondo a raggi. Quale macchina può ritagliarlo dal foglio?",
        options: ["La CNC con una fresa piccola", "Il laser a diodo", "Nessuna delle due"],
        correct: 0,
        explain: "Il laser a diodo incide l'alluminio anodizzato ma non lo taglia: con lui si parte da un quadrante grezzo. La CNC invece ritaglia il disco dal foglio.",
      },
    ],
    make: "Un orologio tutto tuo, con il tuo nome o quello di chi lo riceve sul quadrante.",
  },
  {
    id: "laser-13",
    track: "laser",
    title: "Cerniera flessibile e puzzle col nome",
    minutes: 7,
    goal: "Piegare il compensato con una cerniera di tagli e fare un puzzle col nome per un bambino.",
    learn: [
      "Una cerniera flessibile è fatta di tante righe di tagli sfalsati: il legno fra un taglio e l'altro si torce un poco, e tutte insieme fanno piegare il pannello.",
      "Funziona su compensato o MDF da 3 mm. Più le righe sono vicine, più la striscia è morbida ma anche più fragile.",
      "Nella scatola con la cerniera la parete è una striscia sola che si avvolge attorno al fondo: la cerniera cade negli angoli tondi.",
      "Nel puzzle col nome ogni lettera si stacca dalla tavola. Con il fondo incollato sotto, le lettere restano nelle loro tasche e il gioco non si perde.",
      "Per i bambini: carteggia i bordi e usa vernici adatte ai giocattoli.",
    ],
    tool: { to: "/laser?tab=idee&idea=scatola_cerniera", label: "Apri la «Scatola con cerniera flessibile»" },
    steps: [
      "Apri Laser → Idee → «Scatola con cerniera flessibile» e lascia le misure proposte.",
      "Taglia su compensato da 3 mm: prima la cerniera, poi i contorni.",
      "Piega piano la striscia, avvolgila attorno al fondo e incollala.",
      "Poi prova il «Puzzle col nome» con il nome di un bambino che conosci.",
    ],
    quiz: [
      {
        q: "Perché il compensato con la cerniera si piega?",
        options: ["Perché i tanti tagli sfalsati lasciano torcere il legno fra un taglio e l'altro", "Perché il laser lo ammorbidisce col calore", "Perché è inciso, non tagliato"],
        correct: 0,
        explain: "Ogni ponticello di legno fra due tagli si torce un poco: sommati, fanno curvare la striscia.",
      },
      {
        q: "A cosa serve il fondo del puzzle col nome?",
        options: ["A tenere le lettere nelle loro tasche", "A rendere il taglio più veloce", "A incidere il nome"],
        correct: 0,
        explain: "Incollato sotto la tavola, chiude i buchi delle lettere: diventano tasche dove le lettere tornano.",
      },
    ],
    make: "Una scatolina tonda per i gioielli, o il puzzle col nome per un nipote.",
  },
  {
    id: "laser-14",
    track: "laser",
    title: "Colori sul metallo con il laser (MOPA o diodo potente)",
    minutes: 8,
    goal: "Trovare i colori del tuo laser sull'acciaio inox con una griglia di prova e usarli per un'immagine a colori.",
    learn: [
      "Il laser MOPA scalda la superficie dell'acciaio inox o del titanio e fa crescere un velo sottilissimo di ossido. A seconda dello spessore lo vedi oro, rosso, viola, blu o verde: è luce che si riflette, come nelle bolle di sapone.",
      "Lo spessore lo decidono insieme frequenza, durata dell'impulso, velocità, potenza e distanza fra le righe. Le tabelle che si trovano in rete valgono per un'altra macchina: cambiano con la sorgente, la lente, la messa a fuoco e l'acciaio.",
      "Per questo si parte da una griglia di prova: tanti quadretti con parametri diversi. Quelli belli diventano la tua tavolozza.",
      "L'immagine poi si riduce ai colori della tavolozza: ogni colore è un livello con i suoi parametri. Vengono meglio disegni e loghi a colori pieni che le foto.",
      "Il MOPA fa tanti colori e va veloce. Anche un diodo potente, da 20 W in su, colora l'inox scaldandolo piano (ricottura): meno colori e più tempo, su piastrine spesse almeno 1 mm. I laser a fibra normali ne fanno pochi e difficili da ripetere; i diodi piccoli fanno solo grigio o nero.",
      "Se la tua macchina cambia testa, griglia e colori valgono per la testa montata: FabCompass te lo chiede e li salva per ogni testa.",
      "Occhiali per la lunghezza d'onda del tuo laser sempre: 1064 nm il MOPA (il raggio non si vede), 445-455 nm i diodi blu.",
    ],
    tool: { to: "/laser?tab=metallo", label: "Apri «Colori sul metallo»" },
    steps: [
      "Pulisci con l'alcool un ritaglio dello stesso acciaio inox del lavoro e mettilo a fuoco con cura.",
      "Apri Laser → «Colori sul metallo», scegli il laser e la testa montata e incidi la griglia di prova: col B4 direttamente (dopo aver verificato la lente con il quadrato di luce rossa), col diodo come un lavoro normale, oppure scarica i file per LightBurn o EZCAD.",
      "Guarda la piastrina alla luce del giorno: tocca in FabCompass i quadretti che ti piacciono e scegli il colore che vedi.",
      "Carica un disegno a colori pieni, guarda l'anteprima e incidilo (o scarica i file).",
    ],
    quiz: [
      {
        q: "Perché si fa la griglia di prova invece di copiare una tabella da internet?",
        options: ["Perché il colore cambia con la macchina, la lente, la messa a fuoco e l'acciaio", "Perché le tabelle sono a pagamento", "Perché la griglia fa colori più brillanti"],
        correct: 0,
        explain: "Lo stesso numero dà colori diversi su un'altra sorgente o un altro acciaio: la griglia ti dice cosa fa il TUO laser.",
      },
      {
        q: "Con quale laser puoi fare il blu sull'acciaio inox?",
        options: ["Con un MOPA, o con un diodo potente (20 W e più) andando piano", "Con un modulo a diodo da 5 W", "Con qualsiasi laser, cambiando la velocità"],
        correct: 0,
        explain: "Il MOPA regola la durata dell'impulso e fa tanti colori; un diodo potente scalda l'inox abbastanza per i colori di ricottura. Un diodo da 5 W non ce la fa.",
      },
      {
        q: "Hai rifocalizzato male e i colori sono diversi dalla griglia. Cosa fai?",
        options: ["Rimetto a fuoco come per la griglia, o rifaccio la prova", "Alzo la potenza a caso", "Cambio l'immagine"],
        correct: 0,
        explain: "Il colore dipende dall'energia sul punto: con un altro fuoco cambia tutto. Stesse condizioni della prova, stessi colori.",
      },
    ],
    make: "Una medaglietta d'acciaio con un logo a tre colori, o una piastrina con la griglia da appendere vicino al laser.",
  },
  {
    id: "laser-15",
    track: "laser",
    title: "Mettere a fuoco il laser (e la prova a rampa)",
    minutes: 6,
    goal: "Mettere a fuoco il tuo laser e controllare con una prova dove è davvero il fuoco.",
    learn: [
      "Il raggio è più stretto in un solo punto a una certa distanza dalla lente: il fuoco. Lì il puntino è piccolissimo; fuori fuoco si allarga e l'incisione viene debole e sfocata.",
      "I laser a diodo hanno quasi sempre il fuoco fisso: si regola l'altezza del modulo con il distanziale dato con la macchina. Se cambi modulo cambia anche la distanza.",
      "I laser galvo come il B4 hanno una lente F-theta: il fuoco è a una distanza fissa sotto la lente. Con la doppia luce rossa sei a fuoco quando i due puntini diventano uno.",
      "La prova a rampa: una riga con le tacche incisa su un ritaglio inclinato. Dove la riga è più sottile, lì c'è il fuoco vero; FabCompass calcola di quanto spostare la testa.",
      "Rifai il fuoco ogni volta che cambi spessore del pezzo o testa. Sul metallo colorato il fuoco cambia il colore: va fatto con cura.",
    ],
    tool: { to: "/laser?tab=fuoco", label: "Apri «Fuoco del laser»" },
    steps: [
      "Apri Laser → «Fuoco del laser», scegli il tuo laser e segui i passi per metterlo a fuoco.",
      "Appoggia un ritaglio dritto con il capo dello 0 sul piano e uno spessore sotto l'altro capo; metti a fuoco sulla tacca di metà.",
      "Incidi la prova e guarda la riga con la lente o col telefono in macro.",
      "Scrivi il numero dove la riga è più sottile: FabCompass ti dice se alzare o abbassare la testa, e di quanto.",
    ],
    quiz: [
      {
        q: "Fuori fuoco, cosa succede al puntino del laser?",
        options: ["Si allarga: l'incisione viene più debole e sfocata", "Diventa più potente", "Non cambia nulla"],
        correct: 0,
        explain: "La stessa energia su un puntino più largo scalda meno: righe grosse e deboli, tagli che non passano.",
      },
      {
        q: "Hai messo a fuoco a metà rampa, ma la riga è più sottile verso il capo alto. Cosa vuol dire?",
        options: ["Il fuoco vero è più in alto: va abbassata la testa", "Il fuoco vero è più in basso: va alzata la testa", "Il laser è rotto"],
        correct: 0,
        explain: "La riga è sottile dove la superficie passa per il fuoco: se succede più in alto, il fuoco è più in alto di dove pensavi, quindi la testa va avvicinata al pezzo.",
      },
      {
        q: "Hai montato un modulo a diodo più potente. Devi rifare il fuoco?",
        options: ["Sì: con un'altra testa cambiano distanziale e distanza", "No, il fuoco è uguale per tutte le teste", "Solo se cambio materiale"],
        correct: 0,
        explain: "Ogni modulo ha la sua lente e la sua distanza di fuoco: si rifà, meglio con la prova a rampa.",
      },
    ],
    make: "Un ritaglio di compensato con la prova a rampa e la distanza giusta scritta sopra, da tenere vicino al laser.",
  },
  {
    id: "laser-16",
    track: "laser",
    title: "Collegare un laser a diodo via USB (e le impostazioni da controllare)",
    minutes: 6,
    goal: "Collegare il tuo laser al PC con il cavo USB e controllare le tre impostazioni che rovinano i primi lavori.",
    learn: [
      "Quasi tutti i laser a diodo a portale (Ortur, Atomstack, Sculpfun, Creality Falcon, Longer, Mecpow) hanno dentro Grbl: un programma che riceve il G-code dal cavo USB. Il PC lo vede come una porta COM (COM3, COM4…).",
      "Se non compare nessuna porta manca il driver del cavo, quasi sempre CH340 o CP210x: si scarica dal sito del produttore. Se la porta c'è ma non risponde, di solito è occupata da LightBurn o LaserGRBL aperti.",
      "$32 è la modalità laser: con $32=1 il laser si spegne nei movimenti veloci e la potenza segue la velocità. Con $32=0 resta acceso anche mentre la testa rallenta negli angoli, e lascia punti bruciati.",
      "$30 dice quale numero S vale piena potenza (di solito 1000, a volte 255). FabCompass e la macchina devono usare lo stesso: se no le incisioni vengono troppo scure o troppo chiare.",
      "$130 e $131 sono le misure dell'area di lavoro, $110 e $111 le velocità massime. I siti dei produttori spesso non vanno d'accordo: le misure vere sono quelle della macchina.",
    ],
    tool: { to: "/laser?tab=collega", label: "Apri «Collega il laser»" },
    steps: [
      "Collega il cavo USB, accendi il laser e chiudi gli altri programmi per laser.",
      "Apri Laser → «Collega il laser», scegli il tuo modello e la porta, premi «Collega e controlla».",
      "Leggi i controlli: dove c'è il triangolo giallo, usa il pulsante proposto (per $32 cambia la macchina; per area, velocità e potenza massima FabCompass usa i valori della macchina).",
      "Poi metti a fuoco, fai la prova del materiale e alla fine segna «Com'è andata?».",
    ],
    quiz: [
      {
        q: "Il laser lascia punti bruciati negli angoli e fra una lettera e l'altra. Quale impostazione controlli per prima?",
        options: ["$32, la modalità laser: deve essere 1", "$130, la larghezza dell'area", "La velocità della porta USB"],
        correct: 0,
        explain: "Con $32=0 Grbl tratta il laser come un mandrino: resta acceso alla stessa potenza anche quando la testa rallenta o si ferma, e brucia.",
      },
      {
        q: "La macchina ha $30=255, FabCompass manda fino a S1000. Cosa succede?",
        options: ["Tutto sopra S255 va a piena potenza: incisioni troppo scure", "Niente, Grbl converte da solo", "Il laser non si accende"],
        correct: 0,
        explain: "Grbl considera S255 il 100%: S600 o S1000 sono comunque piena potenza. Si risolve facendo usare a FabCompass il valore della macchina.",
      },
      {
        q: "Nell'elenco delle porte non compare niente. Qual è la causa più probabile?",
        options: ["Manca il driver del cavo USB (CH340 o CP210x)", "Il laser è fuori fuoco", "Il file è troppo grande"],
        correct: 0,
        explain: "Senza il driver Windows non crea la porta COM. Installalo dal sito del produttore, poi scollega e ricollega il cavo.",
      },
    ],
    make: "Un foglietto attaccato al laser con la sua porta, $30 e le misure vere dell'area: ti servono anche con altri programmi.",
  },
  {
    id: "cnc-13",
    track: "cnc",
    title: "Intarsio: legno scuro nel legno chiaro",
    minutes: 8,
    goal: "Incastrare una sagoma di legno scuro in una tavola chiara, con la tasca e il tassello che combaciano.",
    learn: [
      "L'intarsio sono due lavori: la tasca scavata nella tavola chiara e il tassello ritagliato dalla tavola scura, un pelo più piccolo per entrare.",
      "La fresa è tonda: non fa angoli vivi dentro la tasca. Per questo FabCompass arrotonda la sagoma prima, con lo stesso raggio della fresa, sia nella tasca sia nel tassello.",
      "Le parti della sagoma più sottili della fresa spariscono: con le scritte usa lettere grandi e piene, o una fresa più piccola.",
      "Il tassello è più spesso della tasca: dopo la colla si pialla o si carteggia finché è a filo con la tavola.",
      "Coppie che fanno contrasto: acero o faggio con noce, ciliegio o wengé.",
    ],
    tool: { to: "/cnc?tab=idee&idea=intarsio", label: "Apri l'«Intarsio»" },
    steps: [
      "Apri CNC → Idee → «Intarsio» e scegli il cuore da 80 mm.",
      "Scava la tasca nella tavola chiara (lavoro 1).",
      "Ritaglia il tassello dalla tavola scura (lavoro 2) e prova a secco se entra.",
      "Colla vinilica nella tasca, tassello dentro, morsetto; quando è asciutto, carteggia a filo.",
    ],
    quiz: [
      {
        q: "Perché la sagoma dell'intarsio viene arrotondata negli angoli?",
        options: ["Perché la fresa tonda non fa angoli vivi: così tasca e tassello combaciano", "Per fare più in fretta", "Per risparmiare legno"],
        correct: 0,
        explain: "Se la tasca ha gli angoli tondi e il tassello vivi, il tassello non entra: arrotondando entrambi allo stesso raggio combaciano.",
      },
      {
        q: "Perché il tassello è più spesso della tasca?",
        options: ["Per carteggiarlo a filo dopo la colla", "Perché il legno scuro si ritira", "Per non rompere la fresa"],
        correct: 0,
        explain: "Sporge un poco: dopo la colla si pialla o si carteggia e tassello e tavola diventano una superficie sola.",
      },
    ],
    make: "Un tagliere chiaro con un cuore di noce, o un sottopentola con l'iniziale intarsiata.",
  },
];
