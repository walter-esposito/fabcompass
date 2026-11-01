import type { Process } from "../../types";

// Accademia: percorsi brevi per imparare le basi di CNC, laser e stampa
// 3D con piccoli file di prova generati da OrcaForge (engine
// /api/academy/samples/{id}). Ogni lezione: concetti, file da aprire nella
// pagina guidata, cosa fare, quiz con spiegazione.

export interface QuizQuestion {
  q: string;
  options: string[];
  correct: number;
  explain: string;
}

export interface Lesson {
  id: string;
  track: Process;
  title: string;
  minutes: number;
  goal: string;
  learn: string[];
  sample: string;
  steps: string[];
  quiz: QuizQuestion[];
  make: string; // cosa realizzare davvero sulla macchina (bonus)
}

export interface Track {
  id: Process;
  title: string;
  route: string;
  intro: string;
  badge: string;
}

export const TRACKS: Track[] = [
  {
    id: "cnc",
    title: "CNC",
    route: "/cnc",
    intro: "Dal primo quadrato al portachiavi: zero, fresa, profondità, fori e incisioni.",
    badge: "Fresatore",
  },
  {
    id: "laser",
    title: "Laser",
    route: "/laser",
    intro: "Incidere e tagliare in sicurezza: messa a fuoco, potenza, velocità e kerf.",
    badge: "Laserista",
  },
  {
    id: "fdm",
    title: "Stampa 3D",
    route: "/fdm",
    intro: "Calibrazione, primo strato, sbalzi e supporti, orientamento del pezzo.",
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
          "La fresa non ci entra: OrcaForge salta quel foro e lo segnala negli avvisi, invece di allargarlo senza dirtelo.",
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
  // ----------------------------------------------------------- Laser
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
        explain: "Di solito è qualche decimo di millimetro: OrcaForge sposta il taglio di metà kerf per mantenere le misure.",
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
    ],
    sample: "fdm_primo_strato",
    steps: [
      "Apri la piastrina 40×40×0,6 mm: sono appena 3 strati.",
      "Genera e stampa guardando da vicino.",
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
];
