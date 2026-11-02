import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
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
  // pulsante da trascinare nei preferiti che copia il token dal sito
  bookmarklet?: boolean;
}

// Preferito "Copia token MakerOnline": eseguito dall'utente sulla pagina di
// makeronline.com dove ha già fatto l'accesso, cerca un token JWT nello
// spazio del sito (localStorage, sessionStorage, cookie leggibili), prende
// quello con la scadenza più lontana e lo copia negli appunti. Non invia
// nulla a nessuno: l'utente lo incolla qui. Se il sito tiene il token in un
// cookie protetto non è leggibile da script: restano i passi con F12.
const MO_BOOKMARKLET = `(() => {
  if (!location.hostname.endsWith("makeronline.com")) {
    alert("Apri prima makeronline.com (con l'accesso fatto) e premi di nuovo questo preferito.");
    return;
  }
  const re = /eyJ[\\w-]+\\.[\\w-]+\\.[\\w-]+/g;
  const found = [];
  const scan = (s) => { for (const m of String(s || "").match(re) || []) found.push(m); };
  for (const store of [window.localStorage, window.sessionStorage]) {
    try { for (let i = 0; i < store.length; i++) scan(store.getItem(store.key(i))); } catch (e) {}
  }
  scan(document.cookie);
  const exp = (t) => {
    try { return JSON.parse(atob(t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).exp || 0; }
    catch (e) { return 0; }
  };
  const best = [...new Set(found)].sort((a, b) => exp(b) - exp(a))[0];
  if (!best) {
    alert("Token non trovato: controlla di aver fatto l'accesso a MakerOnline. Se continua, usa i passi con F12 indicati in OrcaForge.");
    return;
  }
  const ok = () => alert("Token copiato! Torna in OrcaForge, Account portali, e premi Incolla e verifica.");
  navigator.clipboard.writeText(best).then(ok, () => prompt("Copia questo token (Ctrl+C) e incollalo in OrcaForge:", best));
})();`;

function Bookmarklet() {
  // href impostato a mano: React non accetta URL javascript: nel JSX
  const ref = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    ref.current?.setAttribute("href", "javascript:" + encodeURIComponent(MO_BOOKMARKLET));
  }, []);
  return (
    <a
      ref={ref}
      className="bookmarklet"
      onClick={(e) => {
        e.preventDefault();
        alert("Non cliccarlo qui: trascinalo nella barra dei preferiti, poi usalo su makeronline.com.");
      }}
    >
      📋 Copia token MakerOnline
    </a>
  );
}

function Expiry({ status }: { status?: CredentialStatus }) {
  if (!status?.configured || status.expires_at == null) return null;
  const date = new Date(status.expires_at * 1000).toLocaleDateString("it-IT");
  if (status.expired) {
    return (
      <div className="error">
        Il token è scaduto il {date}: recuperane uno nuovo con i passi qui sotto.
      </div>
    );
  }
  const days = status.days_left ?? 0;
  return (
    <div className={days <= 7 ? "error" : "muted"}>
      Scade il {date}
      {days <= 7 ? ` (tra ${days} giorni): rinnovalo presto con i passi qui sotto.` : ` (tra ${days} giorni).`}
    </div>
  );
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
      <>
        <strong>Solo la prima volta:</strong> trascina il pulsante <em>Copia token MakerOnline</em>{" "}
        (qui sotto) nella barra dei preferiti del browser. Se la barra non si vede, premi{" "}
        <strong>Ctrl+Maiusc+B</strong>.
      </>,
      <>Apri makeronline.com e accedi con il tuo account.</>,
      <>
        Sulla pagina di MakerOnline premi il preferito <em>Copia token MakerOnline</em>: il token
        viene copiato negli appunti.
      </>,
      <>
        Torna qui e premi <strong>Incolla e verifica</strong>, poi <strong>Salva</strong>.
      </>,
    ],
    note: (
      <>
        MakerOnline non offre chiavi per sviluppatori e il login non si può automatizzare (è
        protetto da captcha): questo è il token della tua sessione. È personale (non
        condividerlo) e <strong>scade</strong>: OrcaForge ti avvisa qualche giorno prima.
        <details>
          <summary>Il preferito dice "Token non trovato"? Metodo manuale</summary>
          <ol>
            <li>
              Su makeronline.com premi <strong>F12</strong> e scegli la scheda <strong>Rete</strong>{" "}
              (Network).
            </li>
            <li>
              Apri un modello e premi <strong>Scarica</strong>: compare la richiesta{" "}
              <code>get-download-url</code>.
            </li>
            <li>
              Cliccala e in <strong>Intestazioni richiesta</strong> copia il testo dopo{" "}
              <code>Authorization: Bearer </code>, poi incollalo qui sotto.
            </li>
          </ol>
        </details>
      </>
    ),
    placeholder: "token MakerOnline (senza la parola Bearer)",
    bookmarklet: true,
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

  // Incolla dagli appunti (dopo il preferito) e verifica subito.
  async function pasteAndTest() {
    let text = "";
    try {
      text = (await navigator.clipboard.readText()).trim().replace(/^Bearer\s+/i, "");
    } catch {
      setResult({ ok: false, text: "Il browser non permette di leggere gli appunti: incolla con Ctrl+V nel campo qui sotto." });
      return;
    }
    if (!text) {
      setResult({ ok: false, text: "Gli appunti sono vuoti: premi prima il preferito su makeronline.com." });
      return;
    }
    setValue(text);
    await run("test", text);
  }

  async function run(kind: "test" | "save" | "remove", override?: string) {
    setBusy(kind);
    setResult(null);
    try {
      if (kind === "test") {
        const r = await api.testCredential(guide.name, (override ?? clean) || undefined);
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
        <Expiry status={status} />
      </div>
      <ol className="account-steps">
        {guide.steps.map((s, i) => (
          <li key={i}>{s}</li>
        ))}
      </ol>
      {guide.bookmarklet && (
        <div className="conn-actions">
          <Bookmarklet />
          <span className="muted">← trascinami nella barra dei preferiti</span>
        </div>
      )}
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
        {guide.bookmarklet && (
          <button onClick={() => void pasteAndTest()} disabled={busy !== null}>
            Incolla e verifica
          </button>
        )}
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
