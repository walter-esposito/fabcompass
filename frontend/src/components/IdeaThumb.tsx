// Miniature delle idee (FDM / CNC / Laser), come nel menu delle schede
// (2026-11-25, richiesta dell'utente): le immagini sono quelle di
// public/recipes, fatte dai generatori stessi (engine/scripts/make_recipe_thumbs.py).

const THUMBS: Record<string, Record<string, string>> = {
  fdm: {
    neon: "fdm-neon",
    videogioco: "tool-videogioco",
    targa: "tool-targa",
    ricercato: "tool-ricercato",
    synthwave: "tool-synthwave",
    spiaggia: "tool-spiaggia",
    controller: "tool-controller",
    sagoma: "fdm-sagoma",
    formina: "fdm-formine",
    timbro: "tool-timbro",
    portafoto: "tool-portafoto",
    vaso: "fdm-vaso",
    scatola: "tool-scatola",
    medaglietta: "tool-medaglietta",
    lampada: "fdm-lampada",
    barattolo: "tool-barattolo",
    vite: "tool-vite",
    staffa: "tool-staffa",
    mattoncino: "tool-mattoncino",
    pezzo_catalogo: "tool-pezzo-catalogo",
    stencil: "tool-stencil",
    rilievo: "tool-fdm-rilievo",
    oggetto3d: "tool-fdm-oggetto3d",
    pupazzetto: "tool-fdm-pupazzetto",
    tool_kit: "tool-kitcard",
    tool_mattoncini: "tool-mattoncini",
    tool_strati: "tool-strati",
    ingranaggi: "fdm-ingranaggi",
    orologio: "fdm-orologio",
    polso: "fdm-polso",
    dado: "fdm-dado",
    campionario: "fdm-campionario",
    decorazione: "fdm-decorazione",
    gridfinity: "fdm-gridfinity",
    elettronica: "fdm-elettronica",
    paralume: "fdm-paralume",
    snodato: "fdm-snodato",
    mappa: "fdm-mappa",
  },
  cnc: {
    scritta: "cnc-insegna",
    portachiavi: "cnc-portachiavi",
    sottobicchiere: "cnc-sottobicchiere",
    tagliere: "cnc-tagliere",
    vassoio: "cnc-vassoio",
    scatola: "cnc-scatola",
    puzzle: "cnc-puzzle",
    attrezzi: "cnc-attrezzi",
    rilievo: "tool-rilievo",
    ingranaggi: "cnc-ingranaggi",
    orologio: "cnc-orologio",
    polso: "cnc-polso",
    decorazione: "cnc-decorazione",
    intarsio: "cnc-intarsio",
    mappa: "cnc-mappa",
  },
  laser: {
    foto: "laser-foto",
    scritta: "tool-laser-scritta",
    portachiavi: "laser-portachiavi",
    targhetta: "laser-targhetta",
    sottobicchiere: "laser-sottobicchiere",
    segnalibro: "laser-segnalibro",
    stencil: "tool-laser-stencil",
    prova: "laser-prova",
    disegno: "tool-laser-disegno",
    quadro_lastre: "tool-strati",
    quadro_base: "tool-strati",
    ingranaggi: "laser-ingranaggi",
    orologio: "laser-orologio",
    polso: "laser-polso",
    decorazione: "laser-decorazione",
    puzzle_nome: "laser-puzzle-nome",
    scatola_cerniera: "laser-scatola-cerniera",
    mappa_citta: "laser-mappa",
  },
};

export default function IdeaThumb({ process, id }: { process: "fdm" | "cnc" | "laser"; id: string }) {
  const name = THUMBS[process][id];
  return (
    <span className="retro-kind-img" aria-hidden>
      {name ? <img src={`/recipes/${name}.webp`} alt="" loading="lazy" /> : null}
    </span>
  );
}
