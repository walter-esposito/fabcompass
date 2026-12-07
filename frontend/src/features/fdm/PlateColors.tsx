import { useState } from "react";
import { useTranslation } from "react-i18next";
import { mergeStore } from "./plateStore";

// Piatto con più colori che testine (2026-12-07, richiesta dell'utente con
// la U1: 5 colori e 4 testine). Si sceglie:
// - «Unisci due colori»: un colore diventa un altro, anche più volte;
// - «Cambio filamento con pausa»: solo se i colori in più partono più in
//   alto (la stampante si ferma e si cambia il filamento a mano).

export type ColorChoice = "merge" | "pause";

export default function PlateColors({
  colors,
  tools,
  pause,
  choice,
  onChoice,
  merges,
}: {
  colors: string[];
  tools: number;
  pause: {
    possible: boolean;
    pauses: number;
    messages: string[];
    why?: string;
  } | null;
  choice: ColorChoice;
  onChoice: (c: ColorChoice) => void;
  merges: Record<string, string>;
}) {
  const { t } = useTranslation();
  const [from, setFrom] = useState<string | null>(null);
  const merged = Object.entries(merges);
  if (!pause && merged.length === 0) return null;

  return (
    <div className="plate-fix">
      {pause && (
        <>
          <div className="hint-warn">
            {t(
              "Questo piatto ha {{n}} colori, ma la stampante ne usa al massimo {{t}} insieme (una testina per colore). Scegli come fare:",
              {
                n: colors.length,
                t: tools,
              },
            )}
          </div>
          <div className="plate-fix-choices" role="radiogroup">
            <label className={choice === "merge" ? "is-on" : ""}>
              <input
                type="radio"
                name="plate-fix"
                checked={choice === "merge"}
                onChange={() => onChoice("merge")}
              />
              <span>
                <strong>{t("Unisci due colori")}</strong>
                <span className="muted small">
                  {t(
                    "Due colori diventano uno: si stampa tutto di fila. Puoi unirne quanti vuoi.",
                  )}
                </span>
              </span>
            </label>
            {pause.possible ? (
              <label className={choice === "pause" ? "is-on" : ""}>
                <input
                  type="radio"
                  name="plate-fix"
                  checked={choice === "pause"}
                  onChange={() => onChoice("pause")}
                />
                <span>
                  <strong>{t("Cambio filamento con pausa")}</strong>
                  <span className="muted small">
                    {t(
                      "La stampante si ferma {{n}} volte e ti chiede di cambiare il filamento a mano; poi riparte da sola.",
                      {
                        n: pause.pauses,
                      },
                    )}
                  </span>
                </span>
              </label>
            ) : (
              <details className="plate-fix-no small muted">
                <summary>
                  {t(
                    "Cambio filamento con pausa: non si può fare su questo piatto",
                  )}
                </summary>
                {t(
                  "I colori in più partono dal piano, insieme agli altri. Funziona quando i colori in più stanno più in alto (per esempio le scritte sopra una targa).",
                )}
              </details>
            )}
          </div>
          {choice === "pause" && pause.possible && (
            <ul className="plate-fix-pauses small">
              {pause.messages.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          )}
          {choice === "merge" && (
            <div className="plate-merge">
              <div className="small">
                {from
                  ? t("…diventa questo colore:")
                  : t("Tocca il colore da togliere…")}
              </div>
              <div className="plate-colors">
                {colors.map((c) => (
                  <button
                    key={c}
                    type="button"
                    className={`plate-swatch plate-swatch-btn${from === c ? " is-on" : ""}`}
                    style={{ background: c }}
                    title={c}
                    aria-label={c}
                    disabled={from !== null && from === c}
                    onClick={() => {
                      if (!from) setFrom(c);
                      else {
                        mergeStore.add(from, c);
                        setFrom(null);
                      }
                    }}
                  />
                ))}
                {from && (
                  <button
                    type="button"
                    className="mat-link small"
                    onClick={() => setFrom(null)}
                  >
                    {t("Annulla")}
                  </button>
                )}
              </div>
              <div className="muted small">
                {t(
                  "Consiglio: unisci colori simili (due grigi, due blu) o quelli di pezzi piccoli.",
                )}
              </div>
            </div>
          )}
        </>
      )}
      {merged.length > 0 && (
        <div className="plate-merged small">
          <span>{t("Colori uniti:")}</span>
          {merged.map(([a, b]) => (
            <span key={a} className="plate-merged-item">
              <span
                className="plate-swatch"
                style={{ background: a }}
                title={a}
              />{" "}
              →{" "}
              <span
                className="plate-swatch"
                style={{ background: b }}
                title={b}
              />
              <button
                type="button"
                className="mat-link"
                onClick={() => mergeStore.remove(a)}
              >
                {t("separa")}
              </button>
            </span>
          ))}
          {merged.length > 1 && (
            <button
              type="button"
              className="mat-link"
              onClick={() => mergeStore.clear()}
            >
              {t("separa tutti")}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
