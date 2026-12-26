// Controllo della ricerca "Cosa vuoi fare?" (src/features/guida/intent.ts):
// frasi scritte come le scriverebbe un principiante (anche con errori) e lo
// strumento che deve uscire per primo. Uso: npm run check:intent
import { understand } from "../src/features/guida/intent";

const ALL = ["fdm", "laser", "cnc"] as const;
const CASES: [string, string, string?][] = [
  // [frase, primo strumento atteso, testo da scrivere atteso]
  ["un vaso sfumato", "fdm-misto"],
  ["una scatola per le viti", "fdm-scatola"],
  ["un pezzo di ricambio già pronto", "fdm-stampa"],
  ["portachiave in legno", "laser-portachiavi"],
  ["voglio incidere una foto su ardesia", "laser-foto"],
  ["tagliere per mia mamma con il nome Anna", "cnc-tagliere", "Anna"],
  ["medaglietta per il cane", "fdm-medaglietta"],
  ["biglietto da visita", "fdm-biglietto"],
  ["lampada con la foto dei nonni", "fdm-lampada"],
  ["insegna neon con il mio nome", "fdm-neon"],
  ["formine per biscotti di natale", "fdm-formine"],
  ["stencil di halloween", "fdm-stencil"],
  ["foto in rilievo da stampare", "fdm-rilievo"],
  ["trasformare una foto in un oggetto 3d", "fdm-oggetto3d"],
  ["bassorilievo del mio cane in legno con la fresa", "cnc-rilievo"],
  ["mascherina natalizia per spolverare lo zucchero a velo", "fdm-stencil"],
  ["circuito per arduino", "cnc-pcb"],
  ["spianare il piano", "cnc-spianatura"],
  ["puzzle per bambini", "cnc-puzzle"],
  ["organizzare gli attrezzi in officina", "cnc-attrezzi"],
  ["sfumatura arcobaleno", "fdm-misto"],
  ["qr del wifi", "fdm-qr"],
  ["quadrante per il mio orologio da polso seiko", "fdm-polso"],
  ["orologio da parete per la cucina", "fdm-orologio"],
  ["logo colorato su acciaio inox con il mopa", "laser-metallo-colori"],
  ["il laser incide sfocato, come metto a fuoco?", "laser-fuoco"],
  ["come collego il laser al pc con il cavo usb?", "laser-collega"],
  ["colorare l'inox con il diodo da 40w", "laser-metallo-colori"],
  ["pallina di natale di legno fresata", "cnc-decorazione"],
  ["segnalibro per mia figlia", "laser-segnalibro"],
  ["un timbro col logo", "fdm-timbro"],
  ["scrita incisa su legno", "laser-scritta"],
  ["supporto per il joypad", "fdm-controller"],
  ["un drago articolato", "fdm-snodato"],
  ["organizer per il cassetto delle viti", "fdm-gridfinity"],
  ["mappa della mia citta incisa", "laser-mappa"],
  ["scolpire nel legno un oggetto copiato dal video", "cnc-copia"],
  ["oggetto a fette di compensato", "laser-copia"],
  ["cornice per foto", "fdm-portafoto"],
  ["portachiavi con scritto Marco", "fdm-portachiavi", "Marco"],
  ["portachiavi in legno con la fresa", "cnc-portachiavi"],
];

let bad = 0;
for (const [q, want, text] of CASES) {
  const r = understand(q, [...ALL]);
  const got = r.results[0]?.tool.id;
  const ok = got === want && (text === undefined || r.text === text);
  if (!ok) bad++;
  console.log(`${ok ? "ok " : "NO "} ${q} -> ${got ?? "-"}${r.text ? ` [${r.text}]` : ""}${ok ? "" : `  (atteso ${want}${text ? ` [${text}]` : ""})`}`);
}
const none = understand("un astronauta che balla", [...ALL]);
if (none.results.length) {
  bad++;
  console.log("NO  un astronauta che balla -> deve proporre la Cerca, non uno strumento");
}
console.log(bad ? `${bad} frasi sbagliate` : `tutte le ${CASES.length + 1} frasi ok`);
process.exit(bad ? 1 : 0);
