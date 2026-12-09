import { useState } from "react";
import { Trans, useTranslation } from "react-i18next";
import { api } from "../api/client";

// Stampanti che FabCompass non può comandare direttamente (Kobra X: in LAN
// accetta solo lo slicer Anycubic, nessuna interfaccia per altri programmi).
// Il file è già affettato col profilo ufficiale: qui si sceglie come
// portarlo alla stampante, passo passo.
export default function HandoffPanel({ jobId, app }: { jobId: string; app: string }) {
  const { t } = useTranslation();
  const [way, setWay] = useState<"lan" | "usb">("lan");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<{ file: string; folder: string } | null>(null);
  const [error, setError] = useState("");

  async function run(action: "slicer" | "folder") {
    setBusy(true);
    setError("");
    try {
      const r = await api.fdmHandoff(jobId, action);
      setDone({ file: r.file, folder: r.folder });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="handoff">
      <p className="muted">
        {t("Questa stampante non accetta comandi da altri programmi: il file è pronto (profilo ufficiale) e lo porti alla stampante in uno di questi due modi.")}
      </p>
      <div className="guided-radio-group">
        <label className="guided-radio">
          <input type="radio" checked={way === "lan"} onChange={() => setWay("lan")} />
          <span>
            <strong>{t("Dalla rete con {{app}}", { app })}</strong>{" "}
            {t("— la stampante in modalità LAN, stessa rete del PC")}
          </span>
        </label>
        <label className="guided-radio">
          <input type="radio" checked={way === "usb"} onChange={() => setWay("usb")} />
          <span>
            <strong>{t("Chiavetta USB")}</strong> {t("— funziona sempre, anche senza rete")}
          </span>
        </label>
      </div>

      {way === "lan" ? (
        <ol className="guide-steps">
          <li>
            <Trans
              i18nKey="handoff.lan1"
              defaults="Sulla stampante: <em>Impostazioni → Rete</em>, collegala al Wi-Fi e attiva la <strong>modalità LAN</strong> (solo la prima volta). Nota: in LAN l'app e il cloud Anycubic restano spenti."
              components={{ em: <em />, strong: <strong /> }}
            />
          </li>
          <li>
            <Trans
              i18nKey="handoff.lan2"
              defaults="In {{app}} aggiungi la stampante dalla scheda <em>Banco lavoro</em> (la trova da sola sulla rete; solo la prima volta)."
              values={{ app }}
              components={{ em: <em /> }}
            />
          </li>
          <li>
            <Trans
              i18nKey="handoff.lan3"
              defaults="Premi qui sotto: FabCompass apre il file già pronto in {{app}}, direttamente nell'<em>Anteprima</em> (non serve rifare lo slicing)."
              values={{ app }}
              components={{ em: <em /> }}
            />
            <div className="conn-actions">
              <button
                className="btn btn-secondary"
                onClick={() => void run("slicer")}
                disabled={busy}
              >
                {busy ? t("Apro…") : t("Apri in {{app}}", { app })}
              </button>
            </div>
          </li>
          <li>
            <Trans
              i18nKey="handoff.lan4"
              defaults="In {{app}} premi <strong>Stampa remota</strong> (in alto a destra), scegli la stampante e, se usi più colori, abbina ogni colore allo slot dell'ACE giusto."
              values={{ app }}
              components={{ strong: <strong /> }}
            />
          </li>
        </ol>
      ) : (
        <ol className="guide-steps">
          <li>{t("Inserisci una chiavetta USB nel PC (formattata FAT32, come quasi tutte).")}</li>
          <li>
            {t("Premi qui sotto: FabCompass salva il file e apre la cartella con il file già selezionato.")}
            <div className="conn-actions">
              <button
                className="btn btn-secondary"
                onClick={() => void run("folder")}
                disabled={busy}
              >
                {busy ? t("Salvo…") : t("Salva e apri la cartella")}
              </button>
            </div>
          </li>
          <li>{t("Trascina il file sulla chiavetta, poi rimuovila in sicurezza.")}</li>
          <li>
            <Trans
              i18nKey="handoff.usb4"
              defaults="Infila la chiavetta nella stampante, sul display apri <em>Stampa → USB</em> e scegli il file (ha il nome del modello)."
              components={{ em: <em /> }}
            />
          </li>
        </ol>
      )}

      {done && (
        <div className="status-ok">
          <Trans
            i18nKey="handoff.done"
            defaults="File salvato: <c>{{file}}</c> in <c>{{folder}}</c>"
            values={{ file: done.file, folder: done.folder }}
            components={{ c: <code /> }}
          />
          {way === "lan"
            ? ` ${t("— si sta aprendo {{app}} (può metterci qualche secondo).", { app })}`
            : "."}
        </div>
      )}
      {error && <div style={{ color: "var(--err)" }}>{error}</div>}
    </div>
  );
}
