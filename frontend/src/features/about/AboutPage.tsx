import { useTranslation } from "react-i18next";
import "./about.css";

// Il progetto (2026-11-22): chi c'e' dietro FabCompass, perche' e' nato, la
// promessa "gratis per sempre" e l'unica richiesta (YouTube + pagina sconti
// del sito). Regola: dentro l'app NESSUN link affiliato, solo i link al sito.

const SITE = "https://waltermakerlabs.it";
const YOUTUBE = "https://www.youtube.com/@waltermakerlabs";
const SCONTI = "https://waltermakerlabs.it/sconti/";
const CHI_SONO = "https://waltermakerlabs.it/chi-sono/";

export default function AboutPage() {
  const { t } = useTranslation();
  return (
    <section className="page about">
      <header className="page-head">
        <div>
          <div className="overline">{t("Il progetto")}</div>
          <h1>{t("Chi c'è dietro FabCompass")}</h1>
          <p className="sub">{t("Un programma solo per stampa 3D, CNC e laser, fatto da un maker per chi vuole imparare davvero.")}</p>
        </div>
      </header>

      <div className="about-hero panel">
        <div className="about-avatar" aria-hidden="true">W</div>
        <div>
          <h2>{t("Ciao, sono Walter Esposito")}</h2>
          <p>
            {t("Sviluppatore software e firmware, ingegnere informatico. Da quindici anni costruisco, stampo e riparo cose. Su Walter Maker Labs provo le macchine che uso davvero: misure, errori e risultati reali, con il video di ogni prova.")}
          </p>
          <a href={CHI_SONO} target="_blank" rel="noopener noreferrer">
            {t("La mia storia su waltermakerlabs.it ↗")}
          </a>
        </div>
      </div>

      <div className="panel about-story">
        <h2>{t("Perché è nato")}</h2>
        <p>{t("Ho tante macchine di marche diverse: stampanti 3D, una CNC, un laser. Per ognuna c'è un programma diverso da installare e da imparare, e districarsi tra tutti è difficile anche per chi lo fa da anni.")}</p>
        <p>{t("Per chi inizia è anche peggio. Le app dei produttori ti fanno stampare un pupazzetto colorato con un tocco, ma per fare un semplice portachiavi con il tuo nome ti mandano a studiare Fusion 360.")}</p>
        <p>{t("FabCompass sta nel mezzo: ti accompagna passo passo e ti fa capire le basi, come calibrare bene la macchina, scegliere il materiale giusto, capire perché una stampa non è venuta. Anni fa erano le prime cose che si imparavano, oggi sembrano superflue.")}</p>
        <p className="about-quote">{t("Ma è proprio questo che fa la differenza tra un giocattolo e uno strumento che ti aiuta davvero nella vita di tutti i giorni.")}</p>
      </div>

      <div className="about-grid">
        <div className="panel about-promise">
          <h2>{t("Gratis, per sempre")}</h2>
          <p>{t("FabCompass è e resterà gratuito: niente abbonamenti, niente versione Pro, niente pubblicità nel programma.")}</p>
          <p>{t("Il codice è libero (licenza AGPL-3.0): chiunque può leggerlo, modificarlo e portarlo avanti, e nessuno, nemmeno io, potrà mai chiuderlo.")}</p>
        </div>

        <div className="panel about-ask">
          <h2>{t("L'unica cosa che ti chiedo")}</h2>
          <p>{t("Se FabCompass ti è utile, seguimi su YouTube: lì provo sul serio macchine e materiali. E quando devi comprare filamento o una stampante, passa prima dalla pagina sconti del sito.")}</p>
          <div className="about-actions">
            <a className="btn btn-primary" href={YOUTUBE} target="_blank" rel="noopener noreferrer">
              ▶ {t("Segui il canale YouTube")}
            </a>
            <a className="btn btn-secondary" href={SCONTI} target="_blank" rel="noopener noreferrer">
              {t("Sconti e codici")} ↗
            </a>
          </div>
          <p className="muted small">
            {t("Sul sito i link degli sconti sono affiliati: se compri da lì ricevo una piccola percentuale e tu non paghi nulla in più. Dentro FabCompass non ci sono link affiliati né pubblicità.")}
          </p>
        </div>
      </div>

      <div className="panel about-thanks">
        <h2>{t("Grazie a")}</h2>
        <p>
          {t("FabCompass si appoggia a tanti progetti open source: OrcaSlicer per lo slicing, Spoolman per le bobine, manifold per i solidi, React, Vite, FastAPI, Tauri e altri. L'elenco completo con le licenze è nel file THIRD-PARTY-NOTICES.md.")}{" "}
          {t("Acconciature, occhiali, cappelli, vestiti e scarpe dei modelli del pupazzetto e la libreria della pagina Cerca sono di vinish.dev (CC BY 4.0), adattati da FabCompass.")}
        </p>
        <p className="muted small">
          {t("FabCompass è un progetto indipendente: non è affiliato a OrcaSlicer, Bambu Lab, Snapmaker, Anycubic, Makera, Mecpow né agli altri produttori citati. I marchi appartengono ai rispettivi proprietari.")}
        </p>
        <a href={SITE} target="_blank" rel="noopener noreferrer">waltermakerlabs.it ↗</a>
      </div>
    </section>
  );
}
