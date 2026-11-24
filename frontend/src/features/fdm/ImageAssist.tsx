import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import OptionalModelGate from "../../components/OptionalModelGate";

// Aiuto con l'IA sotto la foto di "Oggetto 3D da foto" (2026-11-24, engine
// services/imagegen.py, FLUX.2 klein sul PC, modello facoltativo):
// - "Mettila di fronte": la stessa cosa della foto, girata verso la camera
//   (TripoSR sbaglia il lato che non vede: un occhio diverso dall'altro);
// - "Creala da una descrizione": un'immagine nuova da una frase.
// L'immagine creata prende il posto della foto: la si vede subito sotto e si
// può tornare alla foto originale o chiederne un'altra versione.

type Mode = "frontale" | "testo";

export default function ImageAssist({
  value,
  onChange,
}: {
  value: string;
  onChange: (b64: string, url: string) => void;
}) {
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
    const source = mode === "frontale" ? original ?? value : undefined;
    try {
      const r = await api.imageGen({ mode, image: source, prompt: mode === "testo" ? prompt : undefined, seed });
      if (original === null && value) setOriginal(value);
      setLast({ mode, seed });
      setSecs(r.seconds);
      onChange(r.image, "data:image/png;base64," + r.image);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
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
      <summary>{t("Aiutati con l'IA: mettila di fronte o creala da una descrizione (facoltativo)")}</summary>
      <OptionalModelGate id="imagegen" onReady={setReady} />
      {ready && (
        <div className="image-assist-body">
          <div className="muted small">
            {t("Gira sul tuo PC: con la scheda video circa un minuto per immagine, senza può volerci molto di più (anche 10 minuti).")}
          </div>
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
          <label>
            {t("Oppure descrivi cosa vuoi stampare")}
            <input
              type="text"
              value={prompt}
              maxLength={400}
              placeholder={t("es. un gufo stilizzato con occhi grandi")}
              onChange={(e) => setPrompt(e.target.value)}
            />
          </label>
          <div className="muted small">
            {t("Va bene in italiano; in inglese viene ancora più preciso (es. «a stylized owl with big eyes»).")}
          </div>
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
          {busy && <div className="muted small">{t("Attendi: l'anteprima 3D parte da sola quando l'immagine è pronta.")}</div>}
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
  // JPEG inizia con /9j/, PNG con iVBOR
  return (b64.startsWith("/9j/") ? "data:image/jpeg;base64," : "data:image/png;base64,") + b64;
}
