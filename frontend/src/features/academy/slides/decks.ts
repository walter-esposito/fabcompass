import type { O } from "./kit";
import type { SceneName } from "./scenes";

// Le slide animate di ogni lezione: s = scena, o = opzioni della scena,
// h = titolo (poche parole), d = una riga in più, solo se serve.
// Regola: il disegno spiega, il testo accompagna. I dettagli restano nella
// lezione, sotto «Leggi tutti i dettagli».
export interface Slide {
  s: SceneName;
  o?: O;
  h: string;
  d?: string;
}

const WOODC = "#d9b98a";
const DARKC = "#3b2a1c";

export const DECKS: Record<string, Slide[]> = {
  // ------------------------------------------------------- prima di iniziare
  "base-1": [
    { s: "goggles", h: "Occhiali giusti, sempre", d: "Devono coprire i nanometri del tuo laser. Da sole o trasparenti non bastano." },
    { s: "beams", o: { items: [["abs", "legno", WOODC], ["bounce", "metallo", "#b8c0cc"], ["pass", "plexi chiaro", "#93c5fd"]] }, h: "Il raggio può rimbalzare o passare", d: "Anche riflesso brucia la vista in un attimo." },
    { s: "list", o: { items: [["no", "PVC, vinile, finta pelle: gas di cloro"], ["no", "Policarbonato e ABS: fumi e fiamme"], ["ok", "Legno, cartone, pelle vera, acrilico"], ["warn", "Mai lasciare il laser acceso da solo"]] }, h: "Cosa non va mai nel laser", d: "Nel dubbio guarda la pagina Materiali." },
    { s: "clampIt", h: "CNC: il pezzo va bloccato bene", d: "Se si stacca, la fresa lo lancia. Occhiali sì, guanti e sciarpe no." },
    { s: "list", o: { items: [["warn", "Ugello oltre 200 °C, piatto oltre 60 °C"], ["warn", "ABS e ASA: aria o camera chiusa e filtrata"], ["warn", "Polvere di MDF: aspirazione e FFP2"], ["ok", "Estintore a portata di mano"]] }, h: "Caldo, fumi e polvere" },
    { s: "stop", h: "Prima di partire: dov'è lo STOP?", d: "Provalo a vuoto su ogni macchina." },
  ],
  "base-2": [
    { s: "three", h: "Tre modi di costruire", d: "Una aggiunge plastica, una taglia fogli, una scava nel materiale." },
    { s: "three", o: { sub: ["forme in 3D", "piatto e rapido", "robusto"] }, h: "Ognuna ha il suo forte" },
    { s: "bars", o: { items: [["Laser", 0.95, "minuti", "var(--laser)"], ["CNC", 0.5, "mezz'ora o più", "var(--cnc)"], ["Stampa 3D", 0.3, "ore se è grande", "var(--fdm)"]] }, h: "Quanto è veloce?", d: "Per un pezzo piatto il laser vince quasi sempre." },
    { s: "keyrings", h: "Lo stesso portachiavi in tre versioni", d: "A colori in stampa 3D, inciso al laser o fresato nel legno massello." },
  ],
  "base-3": [
    { s: "list", o: { items: [["ok", "Fatto"], ["warn", "Da fare"], ["opt", "Facoltativo"]] }, h: "Le icone sotto ogni macchina", d: "Comincia da quelle gialle, dall'alto." },
    { s: "quality", h: "Stampa 3D: le prove in ordine", d: "Valgono per stampante e filamento insieme." },
    { s: "list", o: { items: [["1", "Collegamento"], ["2", "Occhiali per i tuoi nanometri"], ["3", "Impostazioni della macchina"], ["4", "Fuoco"], ["5", "Prova del materiale"]] }, h: "Laser: cinque controlli" },
    { s: "list", o: { items: [["1", "Sicurezza e collegamento"], ["2", "Prime mosse, con la prova in aria"], ["3", "Taglio di prova su uno scarto"]] }, h: "CNC: tre controlli" },
    { s: "spool", o: { cal: true }, h: "Filamento nuovo? Si ricontrolla", d: "FabCompass segna da solo quello che può vedere; il resto lo segni tu." },
  ],
  // ---------------------------------------------------------------- CNC
  "cnc-1": [
    { s: "path", o: { mode: "out", size: "40 mm" }, h: "La fresa passa fuori dalla linea", d: "Di metà del suo diametro: così il pezzo resta di 40 mm." },
    { s: "zero", h: "Dove si mette lo zero", d: "X e Y sull'angolo in basso a sinistra, Z sulla superficie." },
    { s: "passes", o: { n: 4, through: true }, h: "Taglio passante: un pelo di più", d: "Qualche decimo oltre lo spessore e il pezzo si stacca pulito." },
  ],
  "cnc-2": [
    { s: "path", o: { mode: "in", size: "3,5 mm" }, h: "Nei fori la fresa passa dentro", d: "Raggio 5 meno 1,5 di fresa: gira a 3,5 mm dal centro." },
    { s: "tooSmall", h: "Foro più piccolo della fresa?", d: "Non ci entra: serve una fresa più piccola o una punta." },
  ],
  "cnc-3": [
    { s: "passes", o: { n: 4 }, h: "La fresa scende a passate", d: "Come gli strati di una stampa 3D, ma al contrario." },
    { s: "passes", o: { n: 7 }, h: "Più sottili, più passate" },
    { s: "bars", o: { items: [["Sforzo, passata da 1 mm", 0.9, "alto", "var(--err)"], ["Sforzo, passata da 0,5 mm", 0.45, "basso", "var(--ok)"], ["Tempo, passata da 1 mm", 0.5, "4 passate", "var(--ok)"], ["Tempo, passata da 0,5 mm", 0.88, "7 passate", "var(--warn)"]] }, h: "Meno sforzo, ma più tempo" },
  ],
  "cnc-4": [
    { s: "path", o: { mode: "on" }, h: "L'incisione segue la linea", d: "Esattamente sopra, senza spostarsi." },
    { s: "vbit", h: "Più scendi, più la linea si allarga", d: "Con la punta a V bastano pochi decimi." },
  ],
  "cnc-5": [
    { s: "peck", h: "La punta fora a beccate", d: "Risale per scaricare il truciolo e non si scalda." },
    { s: "drillSize", h: "Il foro è largo quanto la punta", d: "Conta il diametro della punta, non il cerchio disegnato." },
    { s: "list", o: { items: [["1", "Prima i fori"], ["2", "Poi le incisioni"], ["3", "Per ultimo il contorno"]] }, h: "Il contorno sempre per ultimo", d: "Finché è attaccato, il pezzo resta fermo." },
  ],
  "cnc-6": [
    { s: "redBlue", h: "Blu si incide, rosso si taglia", d: "Ogni operazione lavora solo sulle sue linee." },
    { s: "toolChange", h: "Cambi fresa? Rifai lo zero Z", d: "La nuova è più lunga o più corta della vecchia." },
  ],
  "cnc-7": [
    { s: "list", o: { items: [["1", "Quanto profondo: spessore + 0,3 mm"], ["2", "Con quale fresa"], ["3", "Quanto veloce avanza (mm/min)"], ["4", "Quanto scende a ogni passata"]] }, h: "Il profilo di taglio è una ricetta" },
    { s: "bars", o: { items: [["Compensato", 1, "800 mm/min", "#d9b98a"], ["MDF", 0.75, "600 mm/min", "#a8834f"], ["Alluminio", 0.62, "500 mm/min", "#b8c0cc"]] }, h: "Ogni materiale ha il suo passo" },
    { s: "bars", o: { items: [["MDF", 1, "1 mm per passata", "#a8834f"], ["Alluminio", 0.2, "0,2 mm per passata", "#b8c0cc"]] }, h: "Nell'alluminio si va sottili", d: "Più avanzi veloce, più la passata dev'essere sottile." },
  ],
  "cnc-8": [
    { s: "edges", h: "Il bordo ti dice cosa correggere" },
    { s: "list", o: { items: [["1", "Parti dai valori consigliati"], ["2", "Taglia una prova su uno scarto"], ["3", "Cambia un valore solo"], ["4", "Riprova e annota quello che funziona"]] }, h: "Un valore alla volta" },
  ],
  "cnc-9": [
    { s: "chip", h: "Trucioli, non polvere", d: "Se avanzi troppo piano la fresa sfrega e brucia." },
    { s: "list", o: { items: [["warn", "Polvere o bruciato: avanza di più"], ["warn", "Oppure abbassa i giri"], ["warn", "Fischi e vibrazioni: passata più sottile"]] }, h: "Ascolta e guarda la fresa" },
    { s: "bars", o: { items: [["Giri del mandrino", 0.6, "10 000"], ["× taglienti", 0.3, "2"], ["× truciolo", 0.2, "0,03 mm"], ["= avanzamento", 0.75, "600 mm/min", "var(--ok)"]] }, h: "Il conto è una moltiplicazione", d: "La scheda «Velocità» lo fa per la tua macchina." },
  ],
  "cnc-10": [
    { s: "pocket", h: "La tasca si svuota ad anelli", d: "Dal centro verso il bordo, scendendo a rampa." },
    { s: "vbit", o: { deep: "× 1,7" }, h: "Fresa a V: largo vuol dire profondo", d: "A 60° scende 1,7 volte la metà della larghezza." },
    { s: "toolChange", o: { from: "flat", to: "v" }, h: "Un file per ogni fresa", d: "Fra un file e l'altro rifai solo lo zero Z." },
  ],
  "cnc-11": [
    { s: "tabs", h: "I ponticelli tengono fermo il pezzo", d: "Alla fine li tagli col cutter e carteggi." },
    { s: "dogbone", h: "Una fresa tonda non fa angoli vivi", d: "Le tacche negli angoli fanno entrare l'incastro fino in fondo." },
  ],
  "cnc-12": [
    { s: "list", o: { items: [["ok", "Acero, faggio, ciliegio, noce"], ["no", "MDF e compensato: colle a contatto col cibo"]] }, h: "Il legno giusto: duro, poro chiuso" },
    { s: "facing", h: "Prima si spiana", d: "Così la scritta ha la stessa profondità ovunque." },
    { s: "board", h: "Scritta, canale, ritaglio", d: "Un file per fresa, sempre in quest'ordine." },
    { s: "list", o: { items: [["1", "Carta vetrata fino a grana 240"], ["2", "Olio minerale per alimenti o cera d'api"], ["no", "Niente vernici"]] }, h: "Finitura adatta al cibo" },
  ],
  "cnc-13": [
    { s: "inlay", h: "Tasca, tassello, a filo", d: "Il tassello è un pelo più stretto e un po' più alto." },
    { s: "sameRadius", h: "Angoli tondi per tutti e due", d: "FabCompass arrotonda la sagoma con lo stesso raggio della fresa." },
    { s: "list", o: { items: [["ok", "Acero + noce"], ["ok", "Faggio + noce"], ["ok", "Ciliegio + wengé"], ["warn", "Scritte: lettere grandi e piene"]] }, h: "Coppie che fanno contrasto" },
  ],
  // -------------------------------------------------------------- laser
  "laser-10": [
    { s: "spectrum", h: "Ogni laser ha il suo colore", d: "I nanometri decidono quali materiali puoi lavorare." },
    { s: "beams", o: { items: [["abs", "legno", WOODC], ["bounce", "metallo", "#b8c0cc"], ["pass", "plexi chiaro", "#93c5fd"]] }, h: "Diodo blu: assorbe, rimbalza, passa", d: "Lavora solo dove la luce viene assorbita." },
    { s: "beams", o: { c: "#ff3b30", items: [["abs", "acciaio", "#b8c0cc"], ["abs", "ottone", "#c9a227"], ["pass", "plexi chiaro", "#93c5fd"]] }, h: "Fibra a 1064 nm: è per i metalli", d: "Raggio invisibile: ancora più attenzione." },
    { s: "goggles", h: "Gli occhiali valgono per un colore", d: "Quelli per il blu non fermano l'infrarosso." },
  ],
  "laser-1": [
    { s: "goggles", h: "Prima di tutto gli occhiali", d: "Fatti per i nanometri del tuo laser." },
    { s: "focus", h: "Il raggio va messo a fuoco", d: "Fuori fuoco si allarga e incide poco." },
    { s: "engCut", h: "Incidere: veloce e leggero" },
  ],
  "laser-2": [
    { s: "engCut", h: "Tagliare: lento, a piena potenza", d: "Non attraversa? Abbassa la velocità." },
    { s: "kerf", h: "Il raggio si mangia una strisciolina", d: "Si chiama kerf." },
  ],
  "laser-3": [
    { s: "path", o: { mode: "out", laser: true, r: 7, size: "30 mm" }, h: "Contorno: il raggio passa fuori" },
    { s: "path", o: { mode: "in", laser: true, r: 7, size: "" }, h: "Foro: il raggio passa dentro" },
    { s: "caliper", o: { v: 29.8, c: WOODC, l: "disegno 30: mancano 0,2 mm" }, h: "Misura e scopri il tuo kerf", d: "Annotalo: vale per quel laser e quel materiale." },
  ],
  "laser-4": [
    { s: "redBlue", o: { laser: true }, h: "Prima il blu, poi il rosso", d: "Si incide finché il pezzo è ancora attaccato." },
    { s: "list", o: { items: [["1", "Incidi le linee blu"], ["2", "Taglia le linee rosse"], ["no", "Mai al contrario: il pezzo si sposta"]] }, h: "L'ordine non si cambia" },
  ],
  "laser-5": [
    { s: "zero", h: "Il laser parte da un'origine", d: "Di solito l'angolo in basso a sinistra del materiale." },
    { s: "frame", o: { cross: true }, h: "Centra il materiale, poi verifica", d: "La croce al centro e i segni negli angoli dicono se è dritto." },
    { s: "list", o: { items: [["ok", "Angolo in basso a sinistra del materiale"], ["ok", "Oppure lo zero del disegno"], ["warn", "xTool D1 in Wi-Fi: da dove sta la testa"]] }, h: "Dove si trova lo zero?" },
  ],
  "laser-6": [
    { s: "grid", h: "Una griglia, tutte le combinazioni", d: "Scegli la casella scura e pulita, senza bruciature." },
    { s: "bars", o: { items: [["Cartone: velocità", 0.95, "alta"], ["Cartone: potenza", 0.3, "poca", "var(--laser)"], ["MDF: velocità", 0.3, "bassa"], ["MDF: potenza", 0.95, "tanta", "var(--laser)"]] }, h: "Ogni materiale ha la sua coppia" },
    { s: "power3", h: "Troppa brucia, poca non attraversa", d: "Parti dai valori consigliati e sali a piccoli passi." },
  ],
  "laser-7": [
    { s: "photo", h: "La foto diventa puntini", d: "Più fitti dove è scura." },
    { s: "dither", h: "Tre modi di fare i grigi", d: "«Puntini» va bene quasi sempre, soprattutto per i volti." },
    { s: "photo", o: { neg: true }, h: "Su ardesia si incide il chiaro", d: "La foto va al negativo: ci pensa FabCompass." },
    { s: "grid", h: "Prima la prova materiale", d: "Cerca il nero pieno che non brucia." },
  ],
  "laser-8": [
    { s: "frame", h: "Il riquadro, prima di accendere", d: "La testina gira attorno al lavoro: vedi subito se sta dentro." },
    { s: "nest", h: "Le copie si incastrano da sole", d: "Meno materiale sprecato." },
    { s: "list", o: { items: [["1", "Si incidono tutte le copie"], ["2", "Poi si tagliano"]] }, h: "Prima tutte incise, poi tagliate" },
  ],
  "laser-9": [
    { s: "finger", h: "Il kerf decide se l'incastro tiene", d: "Usa quello che hai misurato nella lezione 3." },
    { s: "caliper", o: { v: 2.8, c: WOODC, l: "venduto come 3 mm" }, h: "Misura lo spessore vero", d: "Un compensato «da 3» può essere 2,8 o 3,2." },
    { s: "nest", h: "Troppi pezzi? Più fogli", d: "Un lavoro per foglio, con l'elenco dei pezzi." },
  ],
  "laser-11": [
    { s: "beams", o: { items: [["abs", "scuro", DARKC], ["bounce", "bianco", "#f3f4f6"], ["pass", "trasparente", "#93c5fd"]] }, h: "Funziona se assorbe la luce", d: "Bianco e trasparente sono i più difficili per il diodo blu." },
    { s: "list", o: { items: [["ok", "Fibra e MOPA: metallo diretto"], ["warn", "Diodo o CO2: serve lo spray per marcatura"], ["warn", "Vetro col diodo: tempera nera sopra"], ["no", "Plexiglass trasparente col diodo"]] }, h: "Metallo, vetro e plexiglass" },
    { s: "grid", h: "Righe potenza, colonne velocità", d: "Il modo sicuro di conoscere il tuo materiale." },
  ],
  "laser-12": [
    { s: "galvo", h: "Il galvo muove la luce, non la testa", d: "Velocissimo, su un'area decisa dalla lente." },
    { s: "focus", o: { dots: true }, h: "Due puntini rossi diventano uno", d: "Quella è l'altezza giusta." },
    { s: "frame", h: "La luce rossa mostra dove inciderà" },
    { s: "pulse", h: "MOPA: decidi quanto dura l'impulso" },
    { s: "oxide", h: "I colori nascono dal calore", d: "Un velo di ossido: lo spessore decide la tinta." },
  ],
  "laser-13": [
    { s: "hinge", h: "Tanti tagli sfalsati e il legno si piega", d: "Compensato o MDF da 3 mm. Righe più vicine: più morbido, più fragile." },
    { s: "puzzle", h: "Il puzzle con il nome", d: "Con il fondo incollato le lettere hanno la loro tasca." },
    { s: "list", o: { items: [["1", "Carteggia tutti i bordi"], ["2", "Vernici adatte ai giocattoli"]] }, h: "Se è per un bambino" },
  ],
  "laser-14": [
    { s: "oxide", h: "Il colore è un velo di ossido", d: "Come nelle bolle di sapone: cambia con lo spessore." },
    { s: "grid", o: { mopa: true }, h: "La griglia è la tua tavolozza", d: "Le tabelle trovate in rete valgono per un'altra macchina." },
    { s: "mosaic", h: "L'immagine usa solo quei colori", d: "Meglio loghi e disegni a tinte piene." },
    { s: "goggles", h: "Occhiali per 1064 nm", d: "Il raggio del MOPA non si vede. Per i diodi blu servono i 445-455." },
  ],
  "laser-15": [
    { s: "focus", h: "C'è una sola distanza giusta", d: "Lì il puntino è piccolissimo e l'incisione è netta." },
    { s: "ramp", h: "La prova a rampa", d: "Dove la riga è più sottile, lì è il fuoco vero." },
    { s: "focus", o: { dots: true }, h: "Galvo: unisci i due puntini rossi" },
    { s: "list", o: { items: [["warn", "Cambi lo spessore del pezzo"], ["warn", "Cambi testa o modulo"], ["warn", "Fai i colori sul metallo"]] }, h: "Quando rifare il fuoco" },
  ],
  "laser-16": [
    { s: "flow", o: { nodes: [["pc", "PC"], ["laser", "Laser Grbl"]] }, h: "Un cavo USB e il laser risponde", d: "Il PC lo vede come una porta COM." },
    { s: "list", o: { items: [["warn", "Nessuna porta: driver CH340 o CP210x"], ["warn", "Non risponde: chiudi LightBurn e LaserGRBL"]] }, h: "Non si collega?" },
    { s: "corner", h: "$32: la modalità laser", d: "Accesa, la potenza segue la velocità anche negli angoli." },
    { s: "bars", o: { items: [["$30 = 1000", 1, "S1000 = tutta"], ["$30 = 255", 0.255, "S255 = tutta", "var(--warn)"]] }, h: "$30: quanto vale «tutta potenza»", d: "FabCompass e la macchina devono usare lo stesso numero." },
  ],
  // --------------------------------------------------------- stampa 3D
  "fdm-1": [
    { s: "build", o: { shape: "cube" }, h: "Lo slicer affetta, l'ugello disegna", d: "Strato dopo strato." },
    { s: "build", o: { shape: "cube", dim: "20" }, h: "20 × 20 × 20 millimetri" },
    { s: "caliper", o: { v: 20.0, l: "20,0: è calibrata" }, h: "Il calibro ti dà il voto" },
  ],
  "fdm-2": [
    { s: "firstLayer", h: "Il primo strato decide tutto", d: "Se non si attacca, fallisce la stampa intera." },
    { s: "list", o: { items: [["1", "Piatto pulito con alcol isopropilico"], ["2", "Distanza giusta fra ugello e piatto"]] }, h: "Due cose da controllare" },
    { s: "level", h: "Il piatto si misura da solo", d: "Accendi «Livellamento del piatto» in «Prima di stampare»." },
  ],
  "fdm-3": [
    { s: "build", o: { shape: "tee", fail: true, mark: "no" }, h: "Non si stampa sull'aria", d: "Senza appoggio la plastica cade." },
    { s: "overhang", h: "Fino a 45° ce la fa da sola" },
    { s: "build", o: { shape: "tee", support: true, mark: "ok" }, h: "Oltre servono i supporti" },
  ],
  "fdm-4": [
    { s: "build", o: { shape: "hook", mark: "warn" }, h: "In piedi: l'angolo è il punto debole", d: "Tirando in alto, gli strati si separano." },
    { s: "layerBreak", h: "Si rompe fra uno strato e l'altro", d: "Gira il pezzo: lo sforzo deve correre lungo i fili di plastica." },
  ],
  "fdm-5": [
    { s: "bars", o: { items: [["PLA", 0.55, "190-220 °C", "var(--ok)"], ["PETG", 0.8, "230-250 °C", "var(--info)"], ["ABS", 0.92, "240-260 °C", "var(--err)"]] }, h: "Ogni filamento ha la sua temperatura" },
    { s: "tempTower", h: "La torre: un gradino per temperatura", d: "Cerca pareti piene, bordi netti e niente fili." },
    { s: "caliper", o: { v: 20.4, l: "disegno 20: esce troppa plastica" }, h: "Il flusso si misura col calibro" },
  ],
  "fdm-6": [
    { s: "strings", h: "Il ritiro toglie i fili", d: "Negli spostamenti a vuoto richiama il filamento." },
    { s: "build", o: { shape: "bridge" }, h: "Sui ponti la velocità conta", d: "Troppo veloce fa onde, troppo lenta allunga i tempi." },
    { s: "list", o: { items: [["ok", "Temperatura e piatto"], ["ok", "Flusso"], ["ok", "Ritiro"], ["ok", "Velocità"]] }, h: "Il profilo finale li tiene insieme" },
  ],
  "fdm-7": [
    { s: "purge", h: "Ogni cambio colore si paga", d: "Con un ugello solo il vecchio colore finisce nella torre di spurgo." },
    { s: "relief", h: "In rilievo o a filo" },
    { s: "firstLayer", h: "Scritta sul piatto: liscia e lucida", d: "E i cambi colore restano nei primi strati." },
    { s: "cmy", h: "Colori misti, solo con più testine", d: "Strati sottilissimi alternati fanno un colore nuovo." },
  ],
  "fdm-8": [
    { s: "litho", h: "Litofania: si accende con la luce", d: "Più spessa dove la foto è scura. Basta un filamento." },
    { s: "build", o: { shape: "steps", two: true }, h: "Foto a strati: si cambia in altezza", d: "Da 2 a 4 filamenti, anche con un ugello solo." },
    { s: "mosaic", h: "Mosaico: i colori delle tue bobine", d: "Perfetto per loghi e paesaggi." },
    { s: "cmy", h: "Foto a colori: come una stampa su carta", d: "Ciano, magenta e giallo sottili sopra il bianco." },
  ],
  "fdm-9": [
    { s: "td", h: "Dove smette di vedersi il fondo?", d: "Conta il primo gradino uguale al blocco di destra." },
    { s: "bars", o: { items: [["Ciano: gradino 6", 0.48, "0,48 mm", "#00b7eb"], ["Magenta: gradino 8", 0.64, "0,64 mm", "#ec008c"], ["Giallo: gradino 5", 0.4, "0,40 mm", "#facc15"]] }, h: "TD = gradino × 0,08 mm", d: "Ogni marca e ogni colore ha il suo." },
    { s: "flow", o: { nodes: [["spool", "bobina"], ["list", "Spoolman"], ["printer", "stampa"]] }, h: "Lo misuri una volta sola", d: "Resta salvato sulla bobina." },
  ],
  "fdm-10": [
    { s: "spool", h: "Quanto filamento resta?", d: "Dopo ogni stampa scali i grammi usati." },
    { s: "flow", o: { nodes: [["spool", "bobine"], ["list", "Spoolman"], ["pc", "FabCompass"]] }, h: "Spoolman tiene l'elenco", d: "Gratis, sul PC o su un Raspberry di casa." },
    { s: "list", o: { items: [["ok", "Propone le bobine giuste"], ["warn", "Avvisa se una può non bastare"]] }, h: "FabCompass lo usa per te" },
  ],
  "fdm-11": [
    { s: "purge", h: "Cambiare colore a ogni strato spreca", d: "A volte più plastica nello spurgo che nel pezzo." },
    { s: "split", h: "Un pezzo per colore, poi si monta", d: "Dente e incavo, con 0,15 mm di gioco per lato." },
    { s: "relief", h: "Colore dipinto: una piastrina a filo", d: "Entra a pressione nella sua sede." },
    { s: "list", o: { items: [["ok", "Insegne, scritte, zone grandi"], ["warn", "Si toccano solo di lato: serve la colla"], ["no", "Macchie su superfici curve"]] }, h: "Quando conviene" },
  ],
  "fdm-12": [
    { s: "mosaic", o: { bricks: true }, h: "La foto diventa bottoncini", d: "Ognuno prende il colore più vicino fra i tuoi." },
    { s: "bricks", h: "Giunture sfalsate, come un muro", d: "Uno strato in un verso, quello sopra nell'altro." },
    { s: "list", o: { items: [["ok", "Mosaico: due strati, visto dall'alto"], ["ok", "Rilievo: il primo piano sale"], ["ok", "Nitido: figura stampata su piastrelle lisce"]] }, h: "Tre stili" },
    { s: "list", o: { items: [["1", "Stampa un colore alla volta"], ["2", "Prova l'incastro con un pezzo vero"], ["3", "Monta seguendo gli schemi, dal basso"]] }, h: "Dal piatto al quadro" },
  ],
  "fdm-13": [
    { s: "kitcard", h: "Stacca, incastra, fatto", d: "Una carta stampata in un colpo solo, senza colla." },
    { s: "list", o: { items: [["ok", "A croce: come l'albero"], ["ok", "Profilo con le zampe: come il dinosauro"], ["ok", "A fette: da un tuo modello 3D"]] }, h: "Tre modi di montare" },
    { s: "caliper", o: { v: 2.2, l: "spessore + un piccolo gioco" }, h: "La fessura non cambia mai", d: "Ingrandisci la sagoma e l'incastro resta giusto." },
  ],
  "fdm-14": [
    { s: "gap", h: "Il segreto è lo spazio vuoto", d: "Fra supporto e pezzo: circa 0,1-0,3 mm." },
    { s: "supports", h: "Due tipi di supporto" },
    { s: "iface", h: "Due plastiche che non si attaccano", d: "PETG sotto il PLA: spazio zero e si stacca da solo." },
    { s: "bars", o: { items: [["Mensolina 1", 0.35, "0,10 mm", "var(--err)"], ["Mensolina 2", 0.5, "0,14 mm", "var(--warn)"], ["Mensolina 3", 0.64, "0,18 mm", "var(--ok)"], ["Mensolina 5", 0.92, "0,26 mm", "var(--warn)"]] }, h: "La prova: cinque spazi diversi", d: "Tieni il più piccolo che si stacca ancora con le dita." },
    { s: "overhang", h: "Il supporto migliore è nessuno", d: "Gira il pezzo e tieni gli sbalzi sotto i 45°." },
  ],
  "fdm-15": [
    { s: "firstLayer", h: "Si parte dal primo strato", d: "Se non tiene, nessuna prova dopo è affidabile." },
    { s: "quality", h: "Ogni prova poggia su quella prima", d: "La temperatura per prima: cambia tutto il resto." },
    { s: "tempTower", h: "Calibrazione rapida: prima la torre", d: "Poi un piatto solo con flusso, supporti e ritiro. Circa 25 g." },
    { s: "spool", o: { cal: true }, h: "Vale per marca e tipo, non per colore", d: "Cambi marca o ugello? Si rifà." },
  ],
  "fdm-16": [
    { s: "lightArt", h: "Ogni tono sulla sua lastra", d: "Chiari dietro, scuri davanti: sembra in 3D." },
    { s: "litho", h: "Stampato: spesso vuol dire scuro", d: "0,6 mm dove passa la luce, 1,6 dove c'è il disegno. Filamento bianco." },
    { s: "beams", o: { c: "#a855f7", items: [["abs", "CO2 o UV", "#93c5fd"], ["pass", "diodo blu", "#93c5fd"], ["pass", "fibra", "#93c5fd"]] }, h: "Plexiglass: solo CO2 o UV", d: "Le altre luci lo attraversano." },
    { s: "list", o: { items: [["ok", "Forme nette, pochi toni"], ["ok", "Auto di profilo, loghi, paesaggi"], ["warn", "Foto: prima togli lo sfondo"]] }, h: "Le immagini che rendono" },
  ],
  "fdm-17": [
    { s: "gears", h: "12 e 24 denti: due giri contro uno", d: "La grande gira più piano, ma con più forza." },
    { s: "gears", o: { dist: true }, h: "La distanza fra i centri si calcola", d: "Denti sommati × modulo, diviso due." },
    { s: "list", o: { items: [["ok", "Stesso modulo su tutte e due"], ["ok", "Almeno 12 denti"], ["warn", "CNC: fra i denti deve passare la fresa"]] }, h: "Perché ingranino davvero" },
  ],
  "fdm-18": [
    { s: "snake", h: "Esce dal piatto già snodato", d: "Si chiama print in place." },
    { s: "gapLayer", h: "Il vuoto non deve chiudersi", d: "Primo strato troppo schiacciato: snodi saldati." },
    { s: "snake", h: "Appena staccato, piega ogni snodo", d: "Destra e sinistra, finché si libera." },
    { s: "dice", h: "Il dado: due colori insieme", d: "Le facce opposte sommano sempre uguale." },
  ],
  "fdm-19": [
    { s: "flow", o: { nodes: [["chat", "un luogo"], ["cloud", "OpenStreetMap"], ["map", "la mappa"]] }, h: "Scrivi un posto, arriva la mappa" },
    { s: "mapzone", h: "Sistema il riquadro", d: "Quello che sta dentro finisce nel pezzo. Poi arriva l'anteprima." },
    { s: "terrain", h: "Le montagne vere sono basse", d: "L'esagerazione moltiplica le altezze. In pianura non fa miracoli." },
    { s: "city", h: "Strade, acqua, edifici", d: "Zona piccola, da 0,5 a 2 km: sennò le case spariscono." },
    { s: "city", o: { wood: true }, h: "Anche al laser o con la CNC", d: "Se la regali o la vendi scrivi «© OpenStreetMap»." },
  ],
  "fdm-20": [
    { s: "gridfin", h: "Una griglia da 42 mm", d: "I contenitori si spostano quando cambi idea." },
    { s: "bars", o: { items: [["Cassetto largo", 1, "300 mm"], ["÷ 42", 0.98, "7 celle", "var(--ok)"], ["Avanzano", 0.02, "6 mm", "var(--warn)"]] }, h: "Quante celle ci stanno?", d: "Dividi il fondo per 42, in larghezza e in profondità." },
    { s: "ebox", h: "La scatola conosce la tua scheda", d: "Colonnine già al posto giusto per Arduino Uno e Raspberry Pi." },
  ],
  "fdm-21": [
    { s: "clock", h: "Un meccanismo da pochi euro", d: "Perno da 8 mm, più lungo dello spessore del quadrante." },
    { s: "three", o: { sub: ["in rilievo", "incisi", "fresa a V"] }, h: "Stesso quadrante, tre macchine", d: "Cambia solo come vengono i numeri." },
    { s: "lamp", h: "Paralume: solo lampadine LED", d: "Le altre scaldano e deformano il PLA." },
  ],
  "fdm-22": [
    { s: "clock", o: { wrist: true }, h: "Movimento NH35: quadrante da 28,5 mm" },
    { s: "relief", h: "Indici a filo, mai in rilievo", d: "Sopra ci passano le lancette." },
    { s: "list", o: { items: [["1", "Stampa una prova in un colore"], ["2", "Appoggiala: perno e data sono centrati?"], ["3", "Correggi le misure"], ["4", "Stampa quello vero e usa i bollini"]] }, h: "Prima la prova, poi quello bello" },
  ],
  "fdm-23": [
    { s: "describe", h: "Lo descrivi, l'IA lo disegna", d: "Scrivi cosa ti serve, le misure e a cosa serve." },
    { s: "flow", o: { nodes: [["chat", "la richiesta"], ["ai", "l'IA disegna"], ["part", "controllo"]] }, h: "FabCompass controlla il pezzo", d: "Se qualcosa non va, rimanda l'errore all'IA." },
    { s: "bars", o: { items: [["Claude Code", 1, "abbonamento"], ["IA grande sul PC", 0.83, "5 pezzi su 6", "var(--ok)"], ["IA piccola sul PC", 0.35, "forme semplici", "var(--warn)"]] }, h: "Chi disegna meglio", d: "Guarda sempre la foto prima di stampare." },
  ],
  "fdm-24": [
    { s: "fabric", h: "Anelli già agganciati", d: "Il foglio si piega in tutte le direzioni." },
    { s: "gapLayer", h: "Conta il gioco fra le maglie", d: "Poco: si saldano. Troppo: il tessuto è molle." },
    { s: "list", o: { items: [["ok", "Il numero più basso che si muove tutto"], ["no", "Niente supporti"], ["no", "Niente brim: salda il bordo"]] }, h: "La prova del gioco" },
  ],
  "fdm-25": [
    { s: "tulle", h: "Due strati, pausa, tulle, il resto", d: "La plastica si salda attraverso i buchi della rete." },
    { s: "list", o: { items: [["1", "Taglia il tulle 4-5 cm più grande"], ["2", "Teso, ma non deformato"], ["3", "Fissalo fuori dal disegno"], ["no", "Niente nastro dove passa l'ugello"]] }, h: "Durante la pausa" },
    { s: "fabric", h: "Si piega fra un pezzetto e l'altro", d: "Più spazio lasci, più è morbido." },
  ],
  "fdm-26": [
    { s: "pin", h: "Una cerniera con il filamento", d: "Rulli alternati e un pezzo di filamento come perno." },
    { s: "bag", h: "Pannelli piatti che diventano borsa", d: "Prima il fondo a croce, poi alzi i lati." },
    { s: "list", o: { items: [["1", "Stampa la «Prova della cerniera»"], ["warn", "Perno duro o ballerino: cambia 0,1 mm"], ["warn", "Calamite: prima controlla che si attirino"]] }, h: "Prima di stampare tutto" },
  ],
  "fdm-27": [
    { s: "dress", h: "Un piatto alla volta", d: "I pezzi grandi si dividono da soli in riquadri numerati." },
    { s: "fabric", h: "È tutto tessuto a maglie", d: "In TPU viene morbido e non tintinna." },
    { s: "list", o: { items: [["1", "Misure con il metro da sarta"], ["2", "Un anellino ogni due maglie"], ["warn", "Non si allarga: lascia un'apertura col nastro"]] }, h: "Misurare e cucire" },
  ],
  "fdm-28": [
    { s: "belt", h: "Maglie, perni e una fibbia", d: "Troppo lunga? Sfila due perni e togli una maglia." },
    { s: "belt", o: { spiral: true }, h: "Oppure arrotolata, in un pezzo solo", d: "Appena finita, piega le cerniere per sbloccarle." },
    { s: "list", o: { items: [["ok", "PETG: il più robusto"], ["ok", "TPU: morbida"], ["warn", "PLA: al caldo dell'auto si deforma"]] }, h: "Quale filamento" },
  ],
  "fdm-29": [
    { s: "shoe", h: "Suola a onde e fascia agganciata", d: "Tutto in TPU, tutto stampato piatto." },
    { s: "list", o: { items: [["1", "Misura il piede stando in piedi"], ["2", "Scegli il numero europeo"], ["3", "Suole prima, fasce dopo"]] }, h: "Dal tuo numero alla scarpa" },
    { s: "list", o: { items: [["ok", "Casa, piscina, spiaggia"], ["warn", "Sul bagnato può scivolare"], ["no", "Suole rigide: fanno male"]] }, h: "A cosa vanno bene" },
  ],
  "fdm-30": [
    { s: "curtain", h: "Piega, infila, scendi, gira", d: "La cerniera larga non risale nel taglio stretto." },
    { s: "bars", o: { items: [["Piastrine per una porta", 0.95, "quasi 2000"], ["Filamento", 0.6, "qualche chilo", "var(--fdm)"]] }, h: "Una porta è un lavoro lungo", d: "Si ristampa lo stesso piatto tante volte." },
    { s: "list", o: { items: [["ok", "PETG: si piega e regge il sole"], ["no", "PLA: a freddo si spezza"]] }, h: "Meglio il PETG" },
  ],
  "fdm-31": [
    { s: "scanSheet", h: "Il foglio dà le misure", d: "Stampalo al 100%: la riga deve essere 100 mm." },
    { s: "scanWalk", h: "Due giri lenti: uno basso e uno dall'alto", d: "Ti muovi tu, l'oggetto resta fermo." },
    { s: "scanFrames", h: "FabCompass tiene solo le immagini nitide", d: "Per questo è meglio andare piano." },
    { s: "scanSolid", h: "Dai particolari alla forma", d: "Il fondo non si vede: diventa piatto." },
    { s: "scanHelp", h: "Lucido o tutto liscio? Aiutalo", d: "Talco contro i riflessi, puntini dove non c'è niente da vedere." },
    { s: "scanShadow", h: "Se i particolari non bastano, vale il contorno", d: "La forma è più semplice: le conche non si vedono." },
    { s: "list", o: { items: [["ok", "Statuine, manopole, decorazioni"], ["warn", "Incastri e filetti: ridisegnali col calibro"], ["1", "Controlla l'altezza prima di stampare"]] }, h: "A cosa serve la copia" },
  ],
  "fdm-32": [
    { s: "phonePing", h: "La stampa finisce, il telefono suona", d: "Anche fuori casa e con FabCompass chiuso." },
    { s: "list", o: { items: [["ok", "Lavoro finito"], ["warn", "Errore, filo finito, pausa"], ["no", "Spaghetti o macchina sparita"]] }, h: "Di cosa ti avvisa" },
    { s: "spaghettiEye", h: "La fotocamera riconosce gli spaghetti", d: "Il pezzo si stacca e il filo esce a vuoto: ti avvisa." },
    { s: "spaghettiEye", o: { dark: true }, h: "Al buio non vede niente", d: "Lascia accesa la luce della stampante." },
    { s: "list", o: { items: [["1", "Apri FabCompass dall'icona in Home"], ["2", "Campanella, «Attiva le notifiche»"], ["3", "Premi «Manda una prova»"]] }, h: "Si attiva una volta sola" },
  ],
  "fdm-33": [
    { s: "projectSplit", h: "Un progetto, più stampanti", d: "Ogni piatto va alla sua macchina e lavorano insieme." },
    { s: "projectFit", h: "Il pezzo deve starci", d: "Se è troppo grande per una stampante, FabCompass te lo dice." },
    { s: "list", o: { items: [["1", "Apri il progetto 3MF"], ["2", "Una stampante per ogni piatto"], ["3", "«Prepara i piatti»"], ["4", "«Avvia» o «Metti in coda»"]] }, h: "Quattro passi" },
    { s: "list", o: { items: [["ok", "Forme e colori restano"], ["warn", "Qualità: quella della stampante"], ["warn", "Filamento: controllalo piatto per piatto"]] }, h: "Cosa cambia da una macchina all'altra" },
  ],
  "cnc-14": [
    { s: "scanRelief", h: "Rilievo: un lato solo, poco profondo", d: "Il modo più facile per cominciare." },
    { s: "scanHalves", h: "Intero: due metà incollate", d: "Ogni metà ha il retro piatto: si fissa bene e si incolla bene." },
    { s: "scanUnder", h: "La fresa arriva solo dall'alto", d: "Sotto le sporgenze il legno resta pieno: si toglie a mano." },
    { s: "list", o: { items: [["1", "Scegli il lato più bello"], ["2", "Tavola spessa mezzo oggetto o più"], ["warn", "Fresa lunga quanto la profondità"]] }, h: "Prima di partire" },
  ],
  "laser-17": [
    { s: "scanSlices", h: "L'oggetto diventa fette numerate", d: "Ogni fetta è spessa come il tuo pannello." },
    { s: "scanStack", h: "Colla, stecchini, una fetta alla volta", d: "Il contorno inciso mostra dove va la prossima." },
    { s: "list", o: { items: [["1", "Misura lo spessore col calibro"], ["2", "Prova il taglio su uno scarto"], ["warn", "Pannello sottile = tante fette"]] }, h: "Lo spessore decide tutto" },
  ],
};
