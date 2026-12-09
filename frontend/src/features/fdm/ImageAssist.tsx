import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import OptionalModelGate from "../../components/OptionalModelGate";
import BusyIndicator from "../../components/BusyIndicator";

// Aiuto con l'IA sotto la foto di "Oggetto 3D da foto" (2026-11-24, engine
// services/imagegen.py, FLUX.2 klein sul PC, modello facoltativo):
// - "Mettila di fronte": la stessa cosa della foto, girata verso la camera
//   (TripoSR sbaglia il lato che non vede: un occhio diverso dall'altro);
// - "Creala da una descrizione": un'immagine nuova da una frase.
// L'immagine creata prende il posto della foto: la si vede subito sotto e si
// può tornare alla foto originale o chiederne un'altra versione.
// 2026-11-25: anche sotto le altre immagini dell'app, nello stile che serve
// al campo (engine imagegen.TEXT_STYLES): "disegno" nero su bianco per
// formine, timbri, stencil e loghi; "foto" per litofanie, foto incise e
// rilievi; "sagoma" per il soggetto intero. "Mettila di fronte" solo per
// l'oggetto 3D.

type Mode = "frontale" | "testo" | "pupazzetto" | "fumetto";
export type AssistStyle = "oggetto" | "sagoma" | "disegno" | "foto" | "pupazzetto" | "fumetto";

// Pupazzetto da foto (2026-12-01): com'è la persona, a pulsanti. Senza
// questi dettagli il modello perde la persona (provato: un uomo diventato
// donna); l'engine nomina SOLO quelli scelti (imagegen.FIGURINE_DETAILS).
const FIG_ROWS: { key: string; label: string; options: [string, string][] }[] = [
  {
    key: "chi",
    label: "Chi è",
    options: [["donna", "Donna"], ["uomo", "Uomo"], ["ragazza", "Ragazza"], ["ragazzo", "Ragazzo"],
      ["bambina", "Bambina"], ["bambino", "Bambino"]],
  },
  {
    key: "capelli",
    label: "Capelli",
    options: [["corti", "Corti"], ["medi", "Medi"], ["lunghi", "Lunghi sciolti"], ["coda", "Coda"],
      ["raccolti", "Raccolti"], ["ricci", "Ricci"], ["calvo", "Senza capelli"]],
  },
  {
    key: "colore",
    label: "Colore dei capelli",
    options: [["neri", "Neri"], ["castani", "Castani"], ["biondi", "Biondi"], ["rossi", "Rossi"],
      ["grigi", "Grigi"], ["bianchi", "Bianchi"]],
  },
  { key: "barba", label: "Barba", options: [["no", "No"], ["corta", "Corta"], ["lunga", "Lunga"], ["baffi", "Solo baffi"]] },
  { key: "occhiali", label: "Occhiali", options: [["no", "No"], ["si", "Sì"]] },
];

// quanto ci ha messo l'ultima immagine (per la barra dell'attesa), solo su questo browser
const SECS_KEY = "orcaforge.imagegen.secs";
export function lastSecs(): number {
  try {
    const v = Number(window.localStorage.getItem(SECS_KEY));
    return v > 0 ? v : 60;
  } catch {
    return 60;
  }
}

const STYLE_TEXT: Record<AssistStyle, { hint: string; placeholder: string; wait: string }> = {
  oggetto: {
    hint: "Va bene in italiano; in inglese viene ancora più preciso (es. «a stylized owl with big eyes»).",
    placeholder: "es. un gufo stilizzato con occhi grandi",
    wait: "Quando è pronta, l'immagine prende il posto della foto e puoi andare avanti.",
  },
  sagoma: {
    hint: "Viene il soggetto intero, di fronte, su fondo bianco: la sagoma si ritaglia bene.",
    placeholder: "es. un astronauta che saluta",
    wait: "Attendi: quando è pronta, l'immagine prende il posto della foto.",
  },
  disegno: {
    hint: "Viene un disegno semplice nero su bianco: le parti nere diventano la forma. Descrivi una cosa sola.",
    placeholder: "es. un gatto seduto visto di profilo",
    wait: "Attendi: quando è pronta, l'immagine prende il posto della foto.",
  },
  foto: {
    hint: "Viene una foto nuova, nitida e ben illuminata. Va bene in italiano; in inglese viene ancora più precisa.",
    placeholder: "es. un cane che sorride, primo piano",
    wait: "Attendi: quando è pronta, l'immagine prende il posto della foto.",
  },
  // Mattoncini da una foto (2026-12-09): la foto a colori pieni e bordi netti
  fumetto: {
    hint: "La stessa foto ridisegnata a colori pieni e bordi netti: ogni bottoncino cade su un colore pulito.",
    placeholder: "",
    wait: "Quando è pronta, la foto a fumetto prende il posto della tua e il set si rifà da solo.",
  },
  pupazzetto: {
    hint: "Altri dettagli da tenere, se servono (facoltativo)",
    placeholder: "es. cappello rosso, orecchini, maglia a righe",
    wait: "Quando è pronto, il pupazzetto prende il posto della foto e sotto vedi il modello 3D.",
  },
};

/** lo stile dal campo dell'engine ("assist"); "imagegen" = vecchio nome dell'oggetto 3D */
export function assistStyle(assist?: string): AssistStyle | null {
  if (assist === "imagegen") return "oggetto";
  return assist && assist in STYLE_TEXT ? (assist as AssistStyle) : null;
}

export default function ImageAssist({
  value,
  onChange,
  style = "oggetto",
  onBusy,
  onDetails,
}: {
  value: string;
  onChange: (b64: string, url: string) => void;
  style?: AssistStyle;
  /** la pagina mostra l'attesa anche nell'anteprima */
  onBusy?: (busy: boolean) => void;
  /** pupazzetto: i dettagli scelti (chi, capelli, barba, occhiali) per il 3D «a kit» */
  onDetails?: (d: Record<string, string>) => void;
}) {
  const txt = STYLE_TEXT[style];
  const front = style === "oggetto";
  const figure = style === "pupazzetto";
  const toon = style === "fumetto";
  const [fig, setFig] = useState<Record<string, string>>({ barba: "no", occhiali: "no" });
  const { t } = useTranslation();
  const [ready, setReady] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState<Mode | null>(null);
  const [err, setErr] = useState("");
  const [secs, setSecs] = useState<number | null>(null);
  // la foto caricata dall'utente, per tornarci e per rifare "di fronte"
  const [original, setOriginal] = useState<string | null>(null);
  const [last, setLast] = useState<{ mode: Mode; seed: number } | null>(null);

  async function run(mode: Mode, seed: number) {
    setErr("");
    setBusy(mode);
    onBusy?.(true);
    const source = mode === "frontale" || mode === "pupazzetto" || mode === "fumetto" ? original ?? value : undefined;
    try {
      const r = await api.imageGen({
        mode,
        image: source,
        prompt: mode === "testo" ? prompt : undefined,
        details: mode === "pupazzetto" ? { ...fig, ...(prompt.trim() ? { altro: prompt.trim() } : {}) } : undefined,
        style: mode === "testo" ? style : undefined,
        seed,
      });
      if (original === null && value) setOriginal(value);
      setLast({ mode, seed });
      setSecs(r.seconds);
      try {
        window.localStorage.setItem(SECS_KEY, String(r.seconds));
      } catch {
        /* niente memoria del browser: si usa la stima di serie */
      }
      onChange(r.image, "data:image/png;base64," + r.image);
      if (mode === "pupazzetto") onDetails?.(fig);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
      onBusy?.(false);
    }
  }

  function restore() {
    if (original === null) return;
    onChange(original, guessUrl(original));
    setOriginal(null);
    setLast(null);
    setSecs(null);
  }

  return (
    <details className="image-assist" open={figure || undefined}>
      <summary>
        {toon
          ? t("Trasformala in fumetto con l'IA, per colori più netti (facoltativo)")
          : figure
          ? t("Trasforma la foto in un pupazzetto con l'IA")
          : front
          ? t("Aiutati con l'IA: mettila di fronte o creala da una descrizione (facoltativo)")
          : t("Non hai l'immagine giusta? Creala con l'IA da una descrizione (facoltativo)")}
      </summary>
      <OptionalModelGate id="imagegen" onReady={setReady} />
      {ready && (
        <div className="image-assist-body">
          <div className="muted small">
            {t("Gira sul tuo PC: con la scheda video circa un minuto per immagine, senza può volerci molto di più (anche 10 minuti).")}
          </div>
          {front && (
          <div>
            <button
              type="button"
              className="btn"
              disabled={!(original ?? value) || busy !== null}
              onClick={() => void run("frontale", 42)}
            >
              {busy === "frontale" ? t("Sto girando la foto…") : t("Mettila di fronte")}
            </button>{" "}
            <span className="muted small">
              {t("Per foto prese un po' di lato: la stessa cosa, girata verso di te, intera e su fondo bianco.")}
            </span>
          </div>
          )}
          {figure && (
            <div className="fig-details">
              <div className="muted small">
                {t("Dì com'è la persona: senza questi dettagli l'IA tira a indovinare (barba, occhiali, capelli…).")}
              </div>
              {FIG_ROWS.map((row) => (
                <div key={row.key} className="fig-row">
                  <span className="fig-label">{t(row.label)}</span>
                  <div className="seg fig-seg">
                    {row.options.map(([v, l]) => (
                      <button
                        key={v}
                        type="button"
                        className={fig[row.key] === v ? "active" : undefined}
                        onClick={() => setFig((cur) => ({ ...cur, [row.key]: v }))}
                      >
                        {t(l)}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
          {toon && (
            <div>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!(original ?? value) || busy !== null}
                onClick={() => void run("fumetto", 42)}
              >
                {busy === "fumetto" ? t("Sto disegnando il fumetto…") : t("Trasformala in fumetto")}
              </button>{" "}
              <span className="muted small">{!(original ?? value) ? t("Prima carica la foto qui sopra.") : t(txt.hint)}</span>
            </div>
          )}
          {!figure && !toon && (
          <label>
            {front ? t("Oppure descrivi cosa vuoi stampare") : t("Descrivi l'immagine che ti serve")}
            <input
              type="text"
              value={prompt}
              maxLength={400}
              placeholder={t(txt.placeholder)}
              onChange={(e) => setPrompt(e.target.value)}
            />
          </label>
          )}
          {figure && (
            <label>
              {t(txt.hint)}
              <input
                type="text"
                value={prompt}
                maxLength={200}
                placeholder={t(txt.placeholder)}
                onChange={(e) => setPrompt(e.target.value)}
              />
            </label>
          )}
          {!figure && !toon && <div className="muted small">{t(txt.hint)}</div>}
          {!toon && <div>
            {figure ? (
              <>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={!(original ?? value) || !fig.chi || busy !== null}
                  onClick={() => void run("pupazzetto", 42)}
                >
                  {busy === "pupazzetto" ? t("Sto creando il pupazzetto…") : t("Crea il pupazzetto")}
                </button>{" "}
                {!(original ?? value) ? (
                  <span className="muted small">{t("Prima carica la foto qui sopra.")}</span>
                ) : !fig.chi ? (
                  <span className="muted small">{t("Scegli almeno «Chi è».")}</span>
                ) : null}
              </>
            ) : (
              <button
                type="button"
                className="btn"
                disabled={!prompt.trim() || busy !== null}
                onClick={() => void run("testo", 42)}
              >
                {busy === "testo" ? t("Sto creando l'immagine…") : t("Crea l'immagine")}
              </button>
            )}
          </div>}
          {busy && (
            <BusyIndicator
              label={
                busy === "frontale"
                  ? t("L'IA sta girando la foto…")
                  : busy === "pupazzetto"
                  ? t("L'IA sta disegnando il pupazzetto…")
                  : busy === "fumetto"
                  ? t("L'IA sta ridisegnando la foto a fumetto…")
                  : t("L'IA sta creando l'immagine…")
              }
              expectedS={lastSecs()}
              hint={t(txt.wait)}
            />
          )}
          {!busy && last && (
            <div className="small">
              {secs !== null && <span className="muted">{t("Fatta in {{s}} s.", { s: Math.round(secs) })} </span>}
              {t("Se non ti piace:")}{" "}
              <button type="button" className="link-btn" onClick={() => void run(last.mode, last.seed + 1)}>
                {t("prova un'altra versione")}
              </button>
              {original !== null && (
                <>
                  {" · "}
                  <button type="button" className="link-btn" onClick={restore}>
                    {t("torna alla foto originale")}
                  </button>
                </>
              )}
            </div>
          )}
          {err && <div className="status-err small">{err}</div>}
        </div>
      )}
    </details>
  );
}

function guessUrl(b64: string): string {
  // JPEG inizia con /9j/, PNG con iVBOR, SVG con "<svg" o "<?xml" (icona del biglietto)
  if (b64.startsWith("PHN2") || b64.startsWith("PD94")) return "data:image/svg+xml;base64," + b64;
  return (b64.startsWith("/9j/") ? "data:image/jpeg;base64," : "data:image/png;base64,") + b64;
}
