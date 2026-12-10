import type { Process } from "../../types";
import { RECIPES } from "./recipes";

// Catalogo unico degli strumenti di FabCompass per la ricerca "Cosa vuoi
// fare?" (2026-11-21): le 28 schede progetto della Guida piu' gli altri
// strumenti delle schede. Ogni voce ha la miniatura (public/recipes/<thumb>.webp,
// fatte dai generatori: engine/scripts/make_recipe_thumbs.py), le parole
// che la fanno trovare (italiano + inglese, senza accenti; "~parola" = peso
// basso), la "famiglia" per proporre la stessa idea con un'altra macchina,
// la lezione dell'Accademia da fare prima e se accetta il testo (?text=).

export interface ToolEntry {
  id: string;
  process: Process | "all";
  title: string;
  desc: string;
  to: string;
  thumb: string;
  kw: string;
  family?: string;
  lesson?: string;
  text?: boolean;
  time?: string;
  level?: string;
  needs?: string[];
}

type Meta = Pick<ToolEntry, "kw" | "family" | "lesson" | "text">;

// parole delle schede progetto (recipes.ts)
const RECIPE_META: Record<string, Meta> = {
  "fdm-portachiavi": { kw: "portachiavi keychain keyring chiavi nome qr anello ~regalo ~gadget", family: "portachiavi", lesson: "fdm-7", text: true },
  "fdm-biglietto": { kw: "biglietto visita business card contatti lavoro ufficio qr ~nome", lesson: "fdm-7" },
  "fdm-neon": { kw: "neon insegna scritta luminosa tubi nome muro parete camera ~retro sign ~regalo", family: "insegna", text: true },
  "fdm-sagoma": { kw: "sagoma figurina silhouette ritaglio foto persona animale gatto cane bambino statuina ~regalo cutout", family: "foto-oggetto", lesson: "fdm-8" },
  "fdm-lampada": { kw: "lampada luce litofania lithophane cilindro candela led foto notte abat-jour lamp ~regalo", family: "foto-luce", lesson: "fdm-8" },
  "fdm-foto-litofania": { kw: "litofania lithophane quadro foto controluce finestra luce bianco ritratto ~regalo", family: "foto-luce", lesson: "fdm-8" },
  "fdm-foto-colori": { kw: "litofania colori colorata foto controluce lithophane color cmyk ~luce", family: "foto-luce", lesson: "fdm-8" },
  "fdm-foto-strati": { kw: "foto strati grigi quadretto cambio filamento hueforge immagine ritratto ~quadro", family: "foto-quadro", lesson: "fdm-8" },
  "fdm-foto-mosaico": { kw: "mosaico pixel colori foto poster illustrazione immagine pixelart ~quadro", family: "foto-quadro", lesson: "fdm-8" },
  "fdm-foto-cmy": { kw: "foto colori cmy quadro immagine ritratto stampa fotografia paesaggio ~fullspectrum", family: "foto-quadro", lesson: "fdm-9" },
  "fdm-formine": { kw: "formina formine biscotti cookie cutter tagliabiscotti cucina dolci pasta forno natale bambini", text: true },
  "fdm-vaso": { kw: "vaso portapenne penne fiori pianta matite vase spirale scrivania ~casa ~decorazione" },
  "laser-prova": { kw: "prova test griglia potenza velocita materiale taratura calibrazione ~inizio", lesson: "laser-6" },
  "laser-foto": { kw: "foto incisa incidere fotografia ritratto immagine legno ardesia pelle engrave photo ~regalo ~ia ~ai", family: "foto-incisa", lesson: "laser-7" },
  "laser-portachiavi": { kw: "portachiavi keychain legno nome anello ~regalo ~foto ~logo ~immagine", family: "portachiavi", lesson: "laser-4", text: true },
  "laser-targhetta": { kw: "targhetta targa porta scrivania insegna nome ufficio campanello cartello sign negozio ~logo ~marchio ~foto ~immagine", family: "insegna", lesson: "laser-4", text: true },
  "laser-sottobicchiere": { kw: "sottobicchiere sottobicchieri coaster bicchiere tavola legno ~regalo", family: "sottobicchiere", lesson: "laser-4", text: true },
  "laser-segnalibro": { kw: "segnalibro libro bookmark lettura nome ~regalo", text: true },
  "laser-scatola": { kw: "scatola box incastro cassetta contenitore compensato portagioie ~regalo", family: "scatola", lesson: "laser-9" },
  "cnc-velocita": { kw: "velocita avanzamento giri fresa feed speed truciolo taratura ~inizio", lesson: "cnc-9" },
  "cnc-insegna": { kw: "insegna scritta ~fresa ~v nome ~legno cartello targa casa intaglio sign", family: "insegna", lesson: "cnc-10", text: true },
  "cnc-portachiavi": { kw: "portachiavi keychain legno plexiglass alluminio metallo nome ~regalo", family: "portachiavi", lesson: "cnc-6", text: true },
  "cnc-sottobicchiere": { kw: "sottobicchiere sottobicchieri coaster legno esagono tavola", family: "sottobicchiere", lesson: "cnc-11", text: true },
  "cnc-tagliere": { kw: "tagliere cucina legno pane formaggi nome cutting board ~regalo", lesson: "cnc-12", text: true },
  "cnc-vassoio": { kw: "vassoio svuotatasche scomparti organizer porta minuterie tray legno" },
  "cnc-scatola": { kw: "scatola box incastro dita legno contenitore cassetta", family: "scatola", lesson: "cnc-11" },
  "cnc-puzzle": { kw: "puzzle gioco bambini foto incastri legno jigsaw ~regalo", family: "foto-oggetto" },
  "cnc-attrezzi": { kw: "attrezzi utensili pannello organizer cassetto officina foam sagome tools ordine" },
};

const EXTRA: ToolEntry[] = [
  // ------------------------------------------------------- stampa 3D
  { id: "fdm-stampa", process: "fdm", title: "Stampa un modello che hai già", desc: "Hai un file STL, 3MF o OBJ (scaricato o disegnato)? Scegli stampante, qualità e filamento e lo prepari.", to: "/fdm?tab=stampa", thumb: "tool-stampa", kw: "stampa stampare modello file stl 3mf obj scaricato print ricambio pezzo oggetto ~3d", time: "Dipende dal modello", level: "Facile" },
  { id: "fdm-misto", process: "fdm", title: "Colore misto o sfumatura", desc: "Mescola due filamenti per un colore nuovo, o fai sfumare il colore dal basso all'alto (stile FullSpectrum).", to: "/fdm?tab=stampa", thumb: "tool-misto", kw: "sfumatura sfumato gradiente gradient misto mescolare colore nuovo fullspectrum arcobaleno vaso multicolore", family: "colori", lesson: "fdm-7", level: "Medio" },
  { id: "fdm-qr", process: "fdm", title: "QR code 3D", desc: "Un QR in rilievo da attaccare, o da tenere in piedi sul banco con il suo supporto: wifi, sito, menù, contatti.", to: "/fdm?tab=qr", thumb: "tool-qr", kw: "qr codice wifi link sito menu ristorante contatti code ~supporto ~piedi ~base ~stand ~espositore ~bancone ~cassa ~tavolo", level: "Facile" },
  { id: "fdm-videogioco", process: "fdm", title: "Portachiavi videogioco", desc: "Scritte grosse con il bordo scuro come nei videogiochi: titolo, punteggio, stelle.", to: "/fdm?tab=retro&idea=videogioco", thumb: "tool-videogioco", kw: "videogioco gamer game arcade portachiavi punteggio pixel retro nome", family: "portachiavi", text: true, level: "Facile" },
  { id: "fdm-targa", process: "fdm", title: "Targa retrò", desc: "Targa in stile americano con la tua scritta, bordo, fori e simbolo.", to: "/fdm?tab=retro&idea=targa", thumb: "tool-targa", kw: "targa auto america retro scritta garage camera muro license plate", family: "insegna", text: true, level: "Facile" },
  { id: "fdm-ricercato", process: "fdm", title: "Poster «Ricercato»", desc: "Il manifesto del vecchio West con la tua foto al centro, il nome, il motivo e la taglia.", to: "/fdm?tab=retro&idea=ricercato", thumb: "tool-ricercato", kw: "ricercato wanted west far poster cowboy sceriffo scherzo festa compleanno taglia ~foto ~faccia ~amico ~ritratto", text: true, level: "Facile" },
  { id: "fdm-synthwave", process: "fdm", title: "Tramonto anni '80", desc: "Sole a strisce, montagne, griglia e palme: il tramonto synthwave da appendere.", to: "/fdm?tab=retro&idea=synthwave", thumb: "tool-synthwave", kw: "tramonto anni 80 synthwave retrowave sole palme quadro muro decorazione", text: true, level: "Medio" },
  { id: "fdm-spiaggia", process: "fdm", title: "Insegna da spiaggia", desc: "Insegna art déco con sole, onde, palme e il nome del tuo locale.", to: "/fdm?tab=retro&idea=spiaggia", thumb: "tool-spiaggia", kw: "spiaggia mare estate bar locale insegna onde palme art deco", family: "insegna", text: true, level: "Medio" },
  { id: "fdm-controller", process: "fdm", title: "Supporto per controller", desc: "Supporto da scrivania per 1 o 2 controller, con il tuo nome davanti.", to: "/fdm?tab=retro&idea=controller", thumb: "tool-controller", kw: "supporto controller joypad gamepad playstation xbox console scrivania stand", text: true, level: "Medio" },
  { id: "fdm-timbro", process: "fdm", title: "Timbro", desc: "Timbro con la tua scritta o il tuo logo (già a specchio) e il manico.", to: "/fdm?tab=retro&idea=timbro", thumb: "tool-timbro", kw: "timbro stamp logo inchiostro ufficio biglietti carta sigillo", text: true, level: "Facile" },
  { id: "fdm-portafoto", process: "fdm", title: "Portafoto", desc: "Cornice per una foto stampata, con scritta, decorazioni e supporto.", to: "/fdm?tab=retro&idea=portafoto", thumb: "tool-portafoto", kw: "portafoto cornice foto frame scrivania ricordo matrimonio ~regalo", text: true, level: "Facile" },
  { id: "fdm-scatola", process: "fdm", title: "Scatola con coperchio", desc: "Scatolina con divisori e coperchio a incastro, scritta sul coperchio.", to: "/fdm?tab=retro&idea=scatola", thumb: "tool-scatola", kw: "scatola scatolina coperchio divisori contenitore box portagioie viti minuterie", family: "scatola", text: true, level: "Facile" },
  { id: "fdm-medaglietta", process: "fdm", title: "Medaglietta per animali", desc: "Per il collare: nome davanti e telefono dietro, a filo così non si consuma.", to: "/fdm?tab=retro&idea=medaglietta", thumb: "tool-medaglietta", kw: "medaglietta collare cane gatto animale nome telefono pet tag", text: true, level: "Facile" },
  { id: "fdm-texture", process: "fdm", title: "Texture su un modello", desc: "Dai a un tuo modello una superficie ruvida, a puntini o a scacchi.", to: "/fdm?tab=texture", thumb: "tool-texture", kw: "texture superficie ruvida trama puntini scacchi pattern grip impugnatura", level: "Medio" },
  { id: "fdm-gcodegen", process: "fdm", title: "Forme semplici in G-code", desc: "Cerchi, spirali e onde scritti direttamente in G-code, senza modello.", to: "/fdm?tab=gcodegen", thumb: "tool-gcodegen", kw: "gcode forme spirale onda cerchio fullcontrol esperimento", level: "Impegnativo" },
  { id: "fdm-colori", process: "fdm", title: "Trova il colore del filamento", desc: "Cerca un filamento di un certo colore fra marche e materiali.", to: "/fdm?tab=colori", thumb: "tool-colori", kw: "colore filamento marca comprare tinta hex pantone campione", family: "colori", level: "Facile" },
  { id: "fdm-stencil", process: "fdm", title: "Stencil (Natale, fiori, Pasqua, Halloween)", desc: "Mascherina con motivi pronti da stampare: per spray, spugnetta, zucchero a velo o cacao.", to: "/fdm?tab=retro&idea=stencil", thumb: "tool-stencil", kw: "stencil stencils mascherina mascherine natalizio natalizi pasqua pasquale halloween fiori floreale motivi decorare spray zucchero velo cacao ~natale ~torta ~decorazione", family: "stencil", text: true, level: "Facile" },
  { id: "fdm-rilievo", process: "fdm", title: "Rilievo da foto", desc: "Una foto diventa un quadretto in rilievo: il PC capisce cosa è vicino e cosa è lontano.", to: "/fdm?tab=retro&idea=rilievo", thumb: "tool-fdm-rilievo", kw: "rilievo bassorilievo foto ritratto volto 3d profondita quadretto scultura immagine 2d modello animale ~regalo ~quadro", family: "rilievo", lesson: "fdm-8", level: "Facile" },
  { id: "fdm-oggetto3d", process: "fdm", title: "Oggetto 3D da foto (sperimentale)", desc: "Da una foto di un oggetto, un modello 3D intero da ritoccare (togli, aggiungi, liscia, raddrizza): il retro lo immagina il PC. Facoltativo, scarica 434 MB.", to: "/fdm?tab=retro&idea=oggetto3d", thumb: "tool-fdm-oggetto3d", kw: "oggetto 3d da foto a colori multicolore immagine 2d modello intero figurina statuina soprammobile triposr intelligenza artificiale ia ai ricostruzione scansione sperimentale ritocca ritocchi modifica modificare aggiusta correggi gomma scolpisci liscia simmetrico raddrizza bambu scan meshmixer ~regalo", family: "rilievo", lesson: "fdm-8", level: "Medio" },
  { id: "fdm-pupazzetto", process: "fdm", title: "Pupazzetto da foto (sperimentale)", desc: "Dalla foto di una persona un pupazzetto con la testa grande, da stampare a colori: dici com'è (capelli, barba, occhiali) e l'IA lo disegna, poi il PC ne fa il modello 3D. La foto non esce dal PC.", to: "/fdm?tab=retro&idea=pupazzetto", thumb: "tool-fdm-pupazzetto", kw: "pupazzetto pupazzo bambolina statuina figurina personaggio persona ritratto 3d da foto selfie me stesso caricatura cartone cartoon chibi testa grande vinile action figure regalo papà mamma nonno amico collega intelligenza artificiale ia ai ~regalo", family: "rilievo", lesson: "fdm-8", level: "Medio" },
  // ------------------------------------------------------------ laser
  { id: "laser-scritta", process: "laser", title: "Scritta piena incisa", desc: "Una scritta incisa piena, da sola o ritagliata come targhetta, anche con una foto o un logo (tuoi o creati con l'IA).", to: "/laser?tab=idee&idea=scritta", thumb: "tool-laser-scritta", kw: "scritta incisa incidere nome frase dedica legno engrave text logo marchio ~immagine ~foto ~disegno ~ia ~ai", family: "insegna", lesson: "laser-1", text: true, level: "Facile" },
  { id: "laser-stencil", process: "laser", title: "Stencil (Natale, fiori, Pasqua, Halloween)", desc: "Mascherina con motivi pronti da tagliare nel cartoncino: per spray, spugnetta, zucchero a velo o cacao.", to: "/laser?tab=idee&idea=stencil", thumb: "tool-laser-stencil", kw: "stencil stencils mascherina mascherine natalizio natalizi pasqua pasquale halloween fiori floreale motivi decorare spray zucchero velo cacao cartoncino ~natale ~torta ~decorazione", family: "stencil", text: true, level: "Facile" },
  { id: "cnc-pannello", process: "cnc", title: "Pannello con più oggetti", desc: "Metti insieme portachiavi, sottobicchieri, insegne e altre idee sulla stessa tavola: un file per fresa con tutti i pezzi.", to: "/cnc?tab=pannello", thumb: "cnc-pannello", kw: "pannello tavola più oggetti insieme diversi disporre portachiavi sottobicchieri insegne scatola un solo lavoro tanti pezzi fresa cnc", level: "Medio" },
  { id: "laser-foglio", process: "laser", title: "Foglio con più oggetti", desc: "Metti insieme idee, foto e i tuoi disegni sullo stesso foglio: FabCompass li incastra da solo per usare meno materiale.", to: "/laser?tab=foglio", thumb: "laser-foglio", kw: "foglio più oggetti insieme diversi incastro incastrare disporre portachiavi targhette stencil svg dxf un solo lavoro tanti pezzi risparmiare materiale", level: "Facile" },
  { id: "laser-disegno", process: "laser", title: "Il tuo disegno (SVG/DXF)", desc: "Carica un disegno: riempi le forme, incidi il contorno o taglia.", to: "/laser?tab=idee&idea=disegno", thumb: "tool-laser-disegno", kw: "disegno svg dxf logo vettoriale tagliare incidere file mio", family: "disegno", lesson: "laser-2", level: "Medio" },
  // -------------------------------------------------------------- CNC
  { id: "cnc-disegno", process: "cnc", title: "Fresare il tuo disegno", desc: "Carica un SVG o DXF: profilo, tasche, fori e incisioni, passo passo.", to: "/cnc?tab=guida", thumb: "tool-cnc-disegno", kw: "disegno svg dxf fresare ritagliare sagoma pezzo file mio tasca foro", family: "disegno", lesson: "cnc-1", level: "Medio" },
  { id: "cnc-pcb", process: "cnc", title: "Basetta elettronica (PCB)", desc: "Isola le piste di un circuito e fora la basetta in rame, anche da KiCad.", to: "/cnc?tab=pcb", thumb: "tool-pcb", kw: "pcb circuito basetta elettronica kicad rame piste arduino scheda", level: "Impegnativo" },
  { id: "cnc-spianatura", process: "cnc", title: "Spianatura", desc: "Rende piatta la superficie di un pezzo grezzo o del piano di sacrificio.", to: "/cnc?tab=spianatura", thumb: "tool-spianatura", kw: "spianare spianatura piano sacrificio superficie piatta livellare facing", level: "Facile" },
  { id: "fdm-piatto", process: "fdm", title: "Piatto con più oggetti", desc: "Metti insieme oggetti diversi (idee e i tuoi file STL/3MF) in una sola stampa: FabCompass li dispone da solo sul piatto.", to: "/fdm?tab=piatto", thumb: "fdm-piatto", kw: "piatto più oggetti insieme diversi disporre disposizione mattoncini targa stencil stl 3mf una stampa tanti pezzi riempi", level: "Facile" },
  { id: "fdm-calibra", process: "fdm", title: "Calibra il filamento", desc: "Piccole stampe di prova per trovare temperatura, flusso, pressure advance, retrazione e distanza dei supporti giusti, e per adattare gli incastri alla tua stampante.", to: "/fdm?tab=calibra", thumb: "tool-calibra", kw: "calibra calibrare calibrazione temperatura flusso pressure advance retrazione fili torre prova filamento nuovo incastri", lesson: "fdm-15", level: "Media" },
  { id: "fdm-kitcard", process: "fdm", title: "Kit card da montare", desc: "Un modellino stampato in un colpo solo, con i pezzi attaccati alla cornice: li stacchi e li incastri. Albero di Natale, aereo, automobile con le ruote che girano, dinosauro, o fatti da te da un'immagine, un testo o un modello 3D.", to: "/fdm?tab=kit", thumb: "tool-kitcard", kw: "kit card modellino montare incastro sprue stampo pezzi staccare albero natale aereo auto macchinina ruote dinosauro giocattolo bambini sagoma testo nome fette modello 3d cartone ~regalo ~gioco", lesson: "fdm-13", level: "Facile" },
  { id: "fdm-colorsplit", process: "fdm", title: "Un colore per pezzo", desc: "Un modello a più colori diviso in un pezzo per colore, con incastri: lo stampi un colore alla volta, senza cambi filamento e senza spurgo, anche con una stampante a un colore, e poi lo monti.", to: "/fdm?tab=percolore", thumb: "tool-colorsplit", kw: "colori multicolore piu colori dividere separare pezzi per colore incastro montare senza ams cambio filamento spurgo torre risparmio un colore monocolore insegna scritte dipinto dipinti pennello pittura paint stesso piatto oggetto per oggetto sequenziale cambio testina u1 ~risparmio", level: "Media" },
  { id: "fdm-mattoncini", process: "fdm", title: "Mattoncini da una foto", desc: "Da una foto a un set di piastrine da costruzione compatibili con i mattoncini più diffusi: istruzioni strato per strato, elenco dei pezzi e piatti da stampare, un colore alla volta. Mosaico piatto, in rilievo o nitido a colori.", to: "/fdm?tab=mattoncini", thumb: "tool-mattoncini", kw: "mattoncini lego costruzioni piastrine bottoncini set istruzioni foto immagine mosaico quadro ritratto pixel art rilievo nitido piastrelle logo scritta montare gioco bambini regalo", lesson: "fdm-12", level: "Facile" },
  { id: "fdm-incastri", process: "fdm", title: "Prova degli incastri", desc: "Un piatto con tre prove piccole (perni, coda di rondine, vite con inserto): provi come entrano e FabCompass adatta le misure dei pezzi divisi alla tua stampante.", to: "/fdm?tab=calibra&idea=incastri", thumb: "tool-calibra", kw: "incastri incastro perni perno coda rondine dovetail viti inserti filettati gioco tolleranza dividere pezzi montare prova test ~inizio", level: "Facile" },
  { id: "fdm-supporti", process: "fdm", title: "Prova dei supporti", desc: "Cinque mensoline con cinque distanze diverse fra supporto e pezzo: scegli quella che si stacca con le dita e lascia il sotto liscio. Sulle stampanti con più filamenti, anche l'interfaccia in un materiale che non si attacca.", to: "/fdm?tab=calibra&idea=supporti", thumb: "tool-calibra", kw: "supporti supporto staccare stacca non si stacca incollato sotto brutto ruvido cadente distanza interfaccia petg pla filamento supporti albero sbalzo calibrazione prova", lesson: "fdm-14", level: "Facile" },
  { id: "fdm-strati", process: "fdm", title: "Quadro a strati con la luce", desc: "Un'immagine divisa per toni in lastre una dietro l'altra, infilate in una base con una striscia LED: lastre e base stampate, o la base stampata per lastre di plexiglass fatte al laser.", to: "/fdm?tab=strati", thumb: "tool-strati", kw: "quadro strati lastre livelli layered luce led striscia lampada base supporto auto macchina foto immagine profondita plexiglass acrilico inciso illuminato bordo regalo ~regalo", lesson: "fdm-16", level: "Facile" },
  { id: "laser-strati", process: "laser", title: "Quadro a strati in plexiglass", desc: "Lastre di plexiglass trasparente incise, una per ogni tono dell'immagine, e la base in compensato a strati con il canale per la striscia LED. Le lastre servono un laser CO2 o UV.", to: "/laser?tab=idee&idea=quadro_lastre", thumb: "tool-strati", kw: "quadro strati lastre plexiglass acrilico trasparente inciso illuminato led base compensato luce bordo edge lit auto immagine regalo", lesson: "fdm-16", level: "Media" },
  { id: "cnc-rilievo", process: "cnc", title: "Rilievo da foto", desc: "Una foto diventa un bassorilievo nel legno: ciò che è vicino resta in alto.", to: "/cnc?tab=idee&idea=rilievo", thumb: "tool-rilievo", kw: "rilievo bassorilievo foto ritratto volto 3d scolpire legno quadro litofania profondita", family: "rilievo", level: "Media" },
  { id: "laser-schizzo", process: "laser", title: "Dal disegno a mano al laser", desc: "Fotografa un disegno su carta: diventa linee da incidere o tagliare.", to: "/laser", thumb: "tool-laser-disegno", kw: "disegno mano schizzo matita bambino foto foglio carta linee vettorizzare contorno", level: "Facile" },
  { id: "fdm-barattolo", process: "fdm", title: "Barattolo con tappo a vite", desc: "Un barattolo con il tappo che si avvita davvero, su misura.", to: "/fdm?tab=retro&idea=barattolo", thumb: "tool-barattolo", kw: "barattolo tappo vite avvitare contenitore vasetto filetto spezie", level: "Facile" },
  { id: "fdm-vite", process: "fdm", title: "Vite e dado", desc: "Viti esagonali con dado da M8 a M20, con il filetto facile da stampare.", to: "/fdm?tab=retro&idea=vite", thumb: "tool-vite", kw: "vite dado bullone filetto m8 m10 m12 m16 m20 ricambio", level: "Facile" },
  { id: "fdm-staffa", process: "fdm", title: "Staffa a L", desc: "Staffa ad angolo su misura con raccordo, rinforzo e fori per le viti.", to: "/fdm?tab=retro&idea=staffa", thumb: "tool-staffa", kw: "staffa angolare squadretta supporto mensola angolo fissaggio", level: "Facile" },
  // ------------------------------------------------------------ tutte
  { id: "cerca", process: "all", title: "Cerca un modello già pronto", desc: "Cerca su Printables, MakerWorld, Thingiverse e altri siti e lo apri nella macchina giusta.", to: "/cerca", thumb: "tool-cerca", kw: "cerca trovare scaricare modello pronto download thingiverse printables makerworld file", level: "Facile" },
  { id: "importa", process: "all", title: "Importa un progetto scaricato", desc: "Hai scaricato un progetto con più file e istruzioni? Lo prepari qui.", to: "/importa", thumb: "tool-importa", kw: "importa progetto scaricato zip makerables istruzioni file", level: "Facile" },
];

export const TOOLS: ToolEntry[] = [
  ...RECIPES.map((r) => ({
    id: r.id,
    process: r.process,
    title: r.title,
    desc: r.desc,
    to: r.to,
    thumb: r.id,
    time: r.time,
    level: r.level,
    needs: r.needs,
    ...(RECIPE_META[r.id] ?? { kw: "" }),
  })),
  ...EXTRA,
];
