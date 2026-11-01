import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api } from "../../api/client";
import type { CredentialStatus } from "../../types";
import { Step } from "../../components/Guided";

// Account portali (2026-11-01): ogni utente recupera e inserisce le
// PROPRIE credenziali per scaricare dai portali direttamente dall'app.
// Le credenziali restano sul suo PC (~/.orcaforge/credentials.json) e
// non vengono mai mostrate in chiaro.

interface PortalGuide {
  name: string;
  title: string;
  what: string;
  link: { href: string; label: string };
  steps: ReactNode[];
  note?: ReactNode;
  placeholder: string;
}

const PORTALS: PortalGuide[] = [
  {
    name: "thingiverse_key",
    title: "Thingiverse: chiave API (gratuita)",
    what:
      "Sblocca ricerca e download da Thingiverse, la raccolta più ampia di modelli 3D e di disegni SVG/DXF per CNC e laser.",
    link: { href: "https://www.thingiverse.com/developers", label: "Apri Thingiverse Developers" },
    steps: [
      <>Accedi a thingiverse.com con il tuo account (o registrati, è gratis).</>,
      <>
        Apri la pagina per sviluppatori (pulsante qui sotto) e scegli <strong>Create an App</strong>{" "}
        (crea un'app).
      </>,
      <>
        Dai un nome qualsiasi (es. "OrcaForge personale"), una breve descrizione e accetta le
        condizioni d'uso.
      </>,
      <>
        Nella pagina dell'app copia l'<strong>App Token</strong>. Attenzione: non il Client ID e
        non il Client Secret.
      </>,
      <>Incollalo qui sotto, premi <strong>Verifica</strong> e poi <strong>Salva</strong>.</>,
    ],
    note: <>Le voci del sito possono cambiare leggermente nel tempo: cerca sempre "App Token".</>,
    placeholder: "App Token di Thingiverse",
  },
  {
    name: "makeronline_token",
    title: "MakerOnline: token del tuo account",
    what:
      "Sblocca il download da MakerOnline (la ricerca funziona anche senza). Ha molti modelli 3D e anche disegni DXF.",
    link: { href: "https://www.makeronline.com", label: "Apri MakerOnline" },
    steps: [
      <>Accedi a makeronline.com con il tuo account, nel browser (Chrome, Edge o Firefox).</>,
      <>
        Premi <strong>F12</strong> per aprire gli strumenti per sviluppatori e scegli la scheda{" "}
        <strong>Rete</strong> (Network).
      </>,
      <>
        Apri un modello qualsiasi e premi <strong>Scarica</strong>: nella lista comparirà una
        richiesta chiamata <code>get-download-url</code>.
      </>,
      <>
        Cliccala e, in <strong>Intestazioni richiesta</strong> (Request Headers), trova la riga{" "}
        <code>Authorization: Bearer …</code>. Copia il testo che viene dopo{" "}
        <code>Bearer </code>.
      </>,
      <>Incollalo qui sotto, premi <strong>Verifica</strong> e poi <strong>Salva</strong>.</>,
    ],
    note: (
      <>
        MakerOnline non offre chiavi per sviluppatori: questo è il token della tua sessione. È
        personale (non condividerlo) e <strong>scade</strong>: quando la verifica o i download
        smettono di funzionare, ripeti questi passi.
      </>
    ),
    placeholder: "token MakerOnline (senza la parola Bearer)",
  },
];

export default function AccountPage() {
  const [status, setStatus] = useState<Record<string, CredentialStatus>>({});
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const { credentials } = await api.listCredentials();
      setStatus(Object.fromEntries(credentials.map((c) => [c.name, c])));
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section className="page">
      <h1>Account portali</h1>
      <p className="muted">
        Per scaricare i progetti direttamente dall'app, alcuni portali chiedono una chiave o un
        token personale. Ognuno usa i propri: segui i passi qui sotto. Le credenziali restano solo
        su questo computer e non vengono mai mostrate per intero.
      </p>
      {error && <div className="error">{error}</div>}

      {PORTALS.map((p, i) => (
        <PortalCard key={p.name} n={i + 1} guide={p} status={status[p.name]} onSaved={load} />
      ))}

      <Step n={PORTALS.length + 1} title="Gli altri portali">
        <ul>
          <li>
            <strong>SVGRepo</strong>: non serve nessun account. Se dice che sta "limitando le
            richieste", riprova dopo qualche minuto.
          </li>
          <li>
            <strong>Snapmaker Space</strong>: la ricerca funziona, ma il sito consegna i file solo
            dopo l'accesso dal browser. Apri il progetto, scaricalo dal sito e in Cerca usa{" "}
            <strong>"Ho scaricato il file: sceglilo per continuare"</strong>.
          </li>
          <li>
            <strong>Makerables (Makera)</strong>: nessuna chiave possibile, i termini di Makera non
            permettono l'accesso automatico. In Cerca trovi il pannello "Makerables" che ti guida:
            scarichi dal sito e scegli il file.
          </li>
        </ul>
      </Step>
    </section>
  );
}

function PortalCard({
  n,
  guide,
  status,
  onSaved,
}: {
  n: number;
  guide: PortalGuide;
  status?: CredentialStatus;
  onSaved: () => Promise<void>;
}) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState<"test" | "save" | "remove" | null>(null);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  // chi incolla "Bearer xxx" per intero: si tiene solo il token
  const clean = value.trim().replace(/^Bearer\s+/i, "");

  async function run(kind: "test" | "save" | "remove") {
    setBusy(kind);
    setResult(null);
    try {
      if (kind === "test") {
        const r = await api.testCredential(guide.name, clean || undefined);
        setResult(
          r.ok
            ? { ok: true, text: "Funziona! Ora premi Salva." }
            : { ok: false, text: r.detail ?? "Verifica non riuscita." },
        );
      } else {
        await api.saveCredential(guide.name, kind === "save" ? clean : "");
        setValue("");
        setResult({ ok: true, text: kind === "save" ? "Salvato." : "Rimosso." });
        await onSaved();
      }
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(null);
    }
  }

  return (
    <Step n={n} title={guide.title} help={guide.what}>
      <div className="account-state">
        {status?.configured ? (
          <span className="badge badge-ok">
            Configurato {status.masked}
            {status.source === "env" ? " (da variabile d'ambiente)" : ""}
          </span>
        ) : (
          <span className="badge badge-muted">Non configurato</span>
        )}
      </div>
      <ol className="account-steps">
        {guide.steps.map((s, i) => (
          <li key={i}>{s}</li>
        ))}
      </ol>
      {guide.note && <div className="guided-help">{guide.note}</div>}
      <div className="conn-actions">
        <a className="account-link" href={guide.link.href} target="_blank" rel="noreferrer">
          {guide.link.label} ↗
        </a>
      </div>
      <input
        type="password"
        autoComplete="off"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder={guide.placeholder}
      />
      <div className="conn-actions">
        <button onClick={() => void run("test")} disabled={busy !== null || (!clean && !status?.configured)}>
          {busy === "test" ? "Verifica in corso…" : clean ? "Verifica" : "Verifica quello salvato"}
        </button>
        <button onClick={() => void run("save")} disabled={busy !== null || !clean}>
          {busy === "save" ? "Salvataggio…" : "Salva"}
        </button>
        {status?.source === "app" && (
          <button className="mini" onClick={() => void run("remove")} disabled={busy !== null}>
            Rimuovi
          </button>
        )}
      </div>
      {result && <div className={result.ok ? "conn-ok" : "error"}>{result.text}</div>}
    </Step>
  );
}
