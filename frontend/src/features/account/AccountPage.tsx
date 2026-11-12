import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Trans, useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { CredentialStatus } from "../../types";
import { Step } from "../../components/Guided";
import "./account.css";

// Componenti inline usati nei testi tradotti (Trans).
const INLINE = { s: <strong />, em: <em />, c: <code /> };

// Account portali (2026-11-01): ogni utente recupera e inserisce le
// PROPRIE credenziali per scaricare dai portali direttamente dall'app.
// Le credenziali restano sul suo PC (~/.orcaforge/credentials.json) e
// non vengono mai mostrate in chiaro.

interface TransText {
  k: string; // chiave i18n
  d: string; // testo italiano di default (con tag <s>/<em>/<c>/…)
}

interface PortalGuide {
  name: string;
  title: string;
  what: string;
  link: { href: string; label: string };
  steps: TransText[];
  note?: TransText;
  // componenti extra per la nota (oltre a s/em/c)
  noteComponents?: Record<string, ReactNode>;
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
  const { t } = useTranslation();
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
        alert(t("Non cliccarlo qui: trascinalo nella barra dei preferiti, poi usalo su makeronline.com."));
      }}
    >
      📋 {t("Copia token MakerOnline")}
    </a>
  );
}

function Expiry({ status }: { status?: CredentialStatus }) {
  const { t, i18n } = useTranslation();
  if (!status?.configured || status.expires_at == null) return null;
  const date = new Date(status.expires_at * 1000).toLocaleDateString(i18n.language);
  if (status.expired) {
    return (
      <div className="status-err">
        {t("Il token è scaduto il {{date}}: recuperane uno nuovo con i passi qui sotto.", { date })}
      </div>
    );
  }
  const days = status.days_left ?? 0;
  return (
    <div className={days <= 7 ? "status-warn" : "muted"}>
      {days <= 7
        ? t("Scade il {{date}} (tra {{days}} giorni): rinnovalo presto con i passi qui sotto.", { date, days })
        : t("Scade il {{date}} (tra {{days}} giorni).", { date, days })}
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
      { k: "acct.tv1", d: "Accedi a thingiverse.com con il tuo account (o registrati, è gratis)." },
      { k: "acct.tv2", d: "Apri la pagina per sviluppatori (pulsante qui sotto) e scegli <s>Create an App</s> (crea un'app)." },
      { k: "acct.tv3", d: "Dai un nome qualsiasi (es. \"OrcaForge personale\"), una breve descrizione e accetta le condizioni d'uso." },
      { k: "acct.tv4", d: "Nella pagina dell'app copia l'<s>App Token</s>. Attenzione: non il Client ID e non il Client Secret." },
      { k: "acct.tv5", d: "Incollalo qui sotto, premi <s>Verifica</s> e poi <s>Salva</s>." },
    ],
    note: { k: "acct.tvNote", d: "Le voci del sito possono cambiare leggermente nel tempo: cerca sempre \"App Token\"." },
    placeholder: "App Token di Thingiverse",
  },
  {
    name: "makeronline_token",
    title: "MakerOnline: token del tuo account",
    what:
      "Sblocca il download da MakerOnline (la ricerca funziona anche senza). Ha molti modelli 3D e anche disegni DXF.",
    link: { href: "https://www.makeronline.com", label: "Apri MakerOnline" },
    steps: [
      { k: "acct.mo1", d: "<s>Solo la prima volta:</s> trascina il pulsante <em>Copia token MakerOnline</em> (qui sotto) nella barra dei preferiti del browser. Se la barra non si vede, premi <s>Ctrl+Maiusc+B</s>." },
      { k: "acct.mo2", d: "Apri makeronline.com e accedi con il tuo account." },
      { k: "acct.mo3", d: "Sulla pagina di MakerOnline premi il preferito <em>Copia token MakerOnline</em>: il token viene copiato negli appunti." },
      { k: "acct.mo4", d: "Torna qui e premi <s>Incolla e verifica</s>, poi <s>Salva</s>." },
    ],
    note: {
      k: "acct.moNote",
      d: "MakerOnline non offre chiavi per sviluppatori e il login non si può automatizzare (è protetto da captcha): questo è il token della tua sessione. È personale (non condividerlo) e <s>scade</s>: OrcaForge ti avvisa qualche giorno prima.<details><summary>Il preferito dice \"Token non trovato\"? Metodo manuale</summary><ol><li>Su makeronline.com premi <s>F12</s> e scegli la scheda <s>Rete</s> (Network).</li><li>Apri un modello e premi <s>Scarica</s>: compare la richiesta <c>get-download-url</c>.</li><li>Cliccala e in <s>Intestazioni richiesta</s> copia il testo dopo <c>Authorization: Bearer </c>, poi incollalo qui sotto.</li></ol></details>",
    },
    noteComponents: { details: <details />, summary: <summary />, ol: <ol />, li: <li /> },
    placeholder: "token MakerOnline (senza la parola Bearer)",
    bookmarklet: true,
  },
];

export default function AccountPage() {
  const { t } = useTranslation();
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
      <div className="page-head">
        <div>
          <p className="overline">{t("Sistema")}</p>
          <h1>{t("Account portali")}</h1>
          <p className="sub">
            {t("Per scaricare i progetti direttamente dall'app, alcuni portali chiedono una chiave o un token personale. Ognuno usa i propri: segui i passi qui sotto. Le credenziali restano solo su questo computer e non vengono mai mostrate per intero.")}
          </p>
        </div>
      </div>
      {error && <div className="panel"><div className="status-err">{error}</div></div>}

      {PORTALS.map((p, i) => (
        <PortalCard key={p.name} n={i + 1} guide={p} status={status[p.name]} onSaved={load} />
      ))}

      <Step n={PORTALS.length + 1} title={t("Gli altri portali")}>
        <ul>
          <li>
            <Trans i18nKey="acct.other1" defaults="<s>SVGRepo</s>: non serve nessun account. Se dice che sta &quot;limitando le richieste&quot;, riprova dopo qualche minuto." components={INLINE} />
          </li>
          <li>
            <Trans i18nKey="acct.other2" defaults="<s>Snapmaker Space</s>: la ricerca funziona, ma il sito consegna i file solo dopo l'accesso dal browser. Apri il progetto, scaricalo dal sito e in Cerca usa <s>&quot;Ho scaricato il file: sceglilo per continuare&quot;</s>." components={INLINE} />
          </li>
          <li>
            <Trans i18nKey="acct.other3" defaults="<s>Makerables (Makera)</s>: nessuna chiave possibile, i termini di Makera non permettono l'accesso automatico. In Cerca trovi il pannello &quot;Makerables&quot; che ti guida: scarichi dal sito e scegli il file." components={INLINE} />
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
  const { t } = useTranslation();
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
      setResult({ ok: false, text: t("Il browser non permette di leggere gli appunti: incolla con Ctrl+V nel campo qui sotto.") });
      return;
    }
    if (!text) {
      setResult({ ok: false, text: t("Gli appunti sono vuoti: premi prima il preferito su makeronline.com.") });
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
            ? { ok: true, text: t("Funziona! Ora premi Salva.") }
            : { ok: false, text: r.detail ?? t("Verifica non riuscita.") },
        );
      } else {
        await api.saveCredential(guide.name, kind === "save" ? clean : "");
        setValue("");
        setResult({ ok: true, text: kind === "save" ? t("Salvato.") : t("Rimosso.") });
        await onSaved();
      }
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(null);
    }
  }

  return (
    <Step n={n} title={t(guide.title)} help={t(guide.what)}>
      <div className="account-state">
        {status?.configured ? (
          <span className="badge badge-ok">
            {t("Configurato {{masked}}", { masked: status.masked })}
            {status.source === "env" ? t(" (da variabile d'ambiente)") : ""}
          </span>
        ) : (
          <span className="badge badge-muted">{t("Non configurato")}</span>
        )}
        <Expiry status={status} />
      </div>
      <ol className="account-steps">
        {guide.steps.map((s) => (
          <li key={s.k}>
            <Trans i18nKey={s.k} defaults={s.d} components={INLINE} />
          </li>
        ))}
      </ol>
      {guide.bookmarklet && (
        <div className="conn-actions">
          <Bookmarklet />
          <span className="muted">← {t("trascinami nella barra dei preferiti")}</span>
        </div>
      )}
      {guide.note && (
        <div className="guided-help">
          <Trans
            i18nKey={guide.note.k}
            defaults={guide.note.d}
            components={{ ...INLINE, ...(guide.noteComponents ?? {}) }}
          />
        </div>
      )}
      <div className="conn-actions">
        <a className="account-link" href={guide.link.href} target="_blank" rel="noreferrer">
          {t(guide.link.label)} ↗
        </a>
      </div>
      <input
        type="password"
        autoComplete="off"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder={t(guide.placeholder)}
      />
      <div className="conn-actions">
        {guide.bookmarklet && (
          <button className="btn btn-secondary" onClick={() => void pasteAndTest()} disabled={busy !== null}>
            {t("Incolla e verifica")}
          </button>
        )}
        <button className="btn btn-secondary" onClick={() => void run("test")} disabled={busy !== null || (!clean && !status?.configured)}>
          {busy === "test" ? t("Verifica in corso…") : clean ? t("Verifica") : t("Verifica quello salvato")}
        </button>
        <button className="btn btn-primary" onClick={() => void run("save")} disabled={busy !== null || !clean}>
          {busy === "save" ? t("Salvataggio…") : t("Salva")}
        </button>
        {status?.source === "app" && (
          <button className="btn btn-ghost" onClick={() => void run("remove")} disabled={busy !== null}>
            {t("Rimuovi")}
          </button>
        )}
      </div>
      {result && <div className={result.ok ? "status-ok" : "status-err"}>{result.text}</div>}
    </Step>
  );
}