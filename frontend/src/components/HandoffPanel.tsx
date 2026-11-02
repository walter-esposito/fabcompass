import { useState } from "react";
import { api } from "../api/client";

// Stampanti che OrcaForge non può comandare direttamente (Kobra X: in LAN
// accetta solo lo slicer Anycubic, nessuna interfaccia per altri programmi).
// Il file è già affettato col profilo ufficiale: qui si sceglie come
// portarlo alla stampante, passo passo.
export default function HandoffPanel({ jobId, app }: { jobId: string; app: string }) {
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
        Questa stampante non accetta comandi da altri programmi: il file è pronto (profilo
        ufficiale) e lo porti alla stampante in uno di questi due modi.
      </p>
      <div className="guided-radio-group">
        <label className="guided-radio">
          <input type="radio" checked={way === "lan"} onChange={() => setWay("lan")} />
          <span>
            <strong>Dalla rete con {app}</strong> — la stampante in modalità LAN, stessa rete del PC
          </span>
        </label>
        <label className="guided-radio">
          <input type="radio" checked={way === "usb"} onChange={() => setWay("usb")} />
          <span>
            <strong>Chiavetta USB</strong> — funziona sempre, anche senza rete
          </span>
        </label>
      </div>

      {way === "lan" ? (
        <ol className="guide-steps">
          <li>
            Sulla stampante: <em>Impostazioni → Rete</em>, collegala al Wi-Fi e attiva la{" "}
            <strong>modalità LAN</strong> (solo la prima volta). Nota: in LAN l'app e il cloud
            Anycubic restano spenti.
          </li>
          <li>
            In {app} aggiungi la stampante dalla scheda <em>Banco lavoro</em> (la trova da sola
            sulla rete; solo la prima volta).
          </li>
          <li>
            Premi qui sotto: OrcaForge apre il file già pronto in {app}, direttamente
            nell'<em>Anteprima</em> (non serve rifare lo slicing).
            <div className="conn-actions">
              <button onClick={() => void run("slicer")} disabled={busy}>
                {busy ? "Apro…" : `Apri in ${app}`}
              </button>
            </div>
          </li>
          <li>
            In {app} premi <strong>Stampa remota</strong> (in alto a destra), scegli la stampante
            e, se usi più colori, abbina ogni colore allo slot dell'ACE giusto.
          </li>
        </ol>
      ) : (
        <ol className="guide-steps">
          <li>Inserisci una chiavetta USB nel PC (formattata FAT32, come quasi tutte).</li>
          <li>
            Premi qui sotto: OrcaForge salva il file e apre la cartella con il file già
            selezionato.
            <div className="conn-actions">
              <button onClick={() => void run("folder")} disabled={busy}>
                {busy ? "Salvo…" : "Salva e apri la cartella"}
              </button>
            </div>
          </li>
          <li>Trascina il file sulla chiavetta, poi rimuovila in sicurezza.</li>
          <li>
            Infila la chiavetta nella stampante, sul display apri <em>Stampa → USB</em> e scegli il
            file (ha il nome del modello).
          </li>
        </ol>
      )}

      {done && (
        <div className="conn-ok">
          File salvato: <code>{done.file}</code> in <code>{done.folder}</code>
          {way === "lan" ? ` — si sta aprendo ${app} (può metterci qualche secondo).` : "."}
        </div>
      )}
      {error && <div className="error">{error}</div>}
    </div>
  );
}
