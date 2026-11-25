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

type Mode = "frontale" | "testo";
export type AssistStyle = "oggetto" | "sagoma" | "disegno" | "foto";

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
}: {
  value: string;
  onChange: (b64: string, url: string) => void;
  style?: AssistStyle;
  /** la pagina mostra l'attesa anche nell'anteprima */
  onBusy?: (busy: boolean) => void;
}) {
  const txt = STYLE_TEXT[style];
  const front = style === "oggetto";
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
    const source = mode === "frontale" ? original ?? value : undefined;
    try {
      const r = await api.imageGen({
        mode,
        image: source,
        prompt: mode === "testo" ? prompt : undefined,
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
    <details className="image-assist">
      <summary>
        {front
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
          <div className="muted small">{t(txt.hint)}</div>
          <div>
            <button
              type="button"
              className="btn"
              disabled={!prompt.trim() || busy !== null}
              onClick={() => void run("testo", 42)}
            >
              {busy === "testo" ? t("Sto creando l'immagine…") : t("Crea l'immagine")}
            </button>
          </div>
          {busy && (
            <BusyIndicator
              label={busy === "frontale" ? t("L'IA sta girando la foto…") : t("L'IA sta creando l'immagine…")}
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
