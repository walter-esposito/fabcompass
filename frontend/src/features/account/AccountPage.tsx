import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { tell } from "../../ask";
import { Trans, useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { CredentialStatus } from "../../types";
import "./account.css";

// Componenti inline usati nei testi tradotti (Trans).
const INLINE = { s: <strong />, em: <em />, c: <code /> };

// Account portali (2026-11-01; UI rifatta 2026-11-22: schede per portale,
// compatte se gia' collegate, un solo pulsante "Verifica e salva"): ogni utente recupera e inserisce le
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
  kind: string;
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
    alert("Token non trovato: controlla di aver fatto l'accesso a MakerOnline. Se continua, usa i passi con F12 indicati in FabCompass.");
    return;
  }
  const ok = () => alert("Token copiato! Torna in FabCompass, Account portali, e premi Incolla e verifica.");
  navigator.clipboard.writeText(best).then(ok, () => prompt("Copia questo token (Ctrl+C) e incollalo in FabCompass:", best));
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
        void tell(t("Non cliccarlo qui: trascinalo nella barra dei preferiti, poi usalo su makeronline.com."));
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
    title: "Thingiverse",
    kind: "chiave API gratuita",
    what:
      "Sblocca ricerca e download da Thingiverse, la raccolta più ampia di modelli 3D e di disegni SVG/DXF per CNC e laser.",
    link: { href: "https://www.thingiverse.com/developers", label: "Apri Thingiverse Developers" },
    steps: [
      { k: "acct.tv1", d: "Accedi a thingiverse.com con il tuo account (o registrati, è gratis)." },
      { k: "acct.tv2", d: "Apri la pagina per sviluppatori (pulsante qui sotto) e scegli <s>Create an App</s> (crea un'app)." },
      { k: "acct.tv3", d: "Dai un nome qualsiasi (es. \"FabCompass personale\"), una breve descrizione e accetta le condizioni d'uso." },
      { k: "acct.tv4", d: "Nella pagina dell'app copia l'<s>App Token</s>. Attenzione: non il Client ID e non il Client Secret." },
      { k: "acct.tv5b", d: "Incollalo nel campo qui sotto e premi <s>Verifica e salva</s>." },
    ],
    note: { k: "acct.tvNote", d: "Le voci del sito possono cambiare leggermente nel tempo: cerca sempre \"App Token\"." },
    placeholder: "App Token di Thingiverse",
  },
  {
    name: "makeronline_token",
    title: "MakerOnline",
    kind: "token del tuo account",
    what:
      "Sblocca il download da MakerOnline (la ricerca funziona anche senza). Ha molti modelli 3D e anche disegni DXF.",
    link: { href: "https://www.makeronline.com", label: "Apri MakerOnline" },
    steps: [
      { k: "acct.mo1", d: "<s>Solo la prima volta:</s> trascina il pulsante <em>Copia token MakerOnline</em> (qui sotto) nella barra dei preferiti del browser. Se la barra non si vede, premi <s>Ctrl+Maiusc+B</s>." },
      { k: "acct.mo2", d: "Apri makeronline.com e accedi con il tuo account." },
      { k: "acct.mo3", d: "Sulla pagina di MakerOnline premi il preferito <em>Copia token MakerOnline</em>: il token viene copiato negli appunti." },
      { k: "acct.mo4b", d: "Torna qui e premi <s>Incolla e salva</s>." },
    ],
    note: {
      k: "acct.moNote",
      d: "MakerOnline non offre chiavi per sviluppatori e il login non si può automatizzare (è protetto da captcha): questo è il token della tua sessione. È personale (non condividerlo) e <s>scade</s>: FabCompass ti avvisa qualche giorno prima.<details><summary>Il preferito dice \"Token non trovato\"? Metodo manuale</summary><ol><li>Su makeronline.com premi <s>F12</s> e scegli la scheda <s>Rete</s> (Network).</li><li>Apri un modello e premi <s>Scarica</s>: compare la richiesta <c>get-download-url</c>.</li><li>Cliccala e in <s>Intestazioni richiesta</s> copia il testo dopo <c>Authorization: Bearer </c>, poi incollalo qui sotto.</li></ol></details>",
    },
    noteComponents: { details: <details />, summary: <summary />, ol: <ol />, li: <li /> },
    placeholder: "token MakerOnline (senza la parola Bearer)",
    bookmarklet: true,
  },
];

// Portali che non hanno bisogno di nulla qui (solo spiegazione).
const OTHERS: { name: string; badge: string; cls: string; k: string; d: string }[] = [
  {
    name: "SVGRepo",
    badge: "Nessun account",
    cls: "badge-ok",
    k: "acct.other1b",
    d: "Funziona subito. Se dice che sta \"limitando le richieste\", riprova dopo qualche minuto.",
  },
  {
    name: "Snapmaker Space",
    badge: "Download dal browser",
    cls: "badge-muted",
    k: "acct.other2b",
    d: "La ricerca funziona; il file lo scarichi dal sito e in Cerca premi <s>\"Ho scaricato il file dal sito: sceglilo per continuare\"</s>.",
  },
  {
    name: "Makerables (Makera)",
    badge: "Download dal browser",
    cls: "badge-muted",
    k: "acct.other3b",
    d: "Makera non permette l'accesso automatico: in Cerca il pannello \"Makerables\" ti guida a scaricare dal sito e scegliere il file.",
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

  const ready = PORTALS.filter((p) => status[p.name]?.configured && !status[p.name]?.expired).length;

  return (
    <section className="page acct">
      <div className="page-head">
        <div>
          <p className="overline">{t("Sistema")}</p>
          <h1>{t("Account portali")}</h1>
          <p className="sub">
            {t("Facoltativo: serve solo per scaricare i file direttamente da Cerca. Senza, puoi sempre scaricarli dal sito e aprirli in FabCompass.")}
          </p>
        </div>
      </div>

      <div className="acct-summary">
        <span className="acct-lock" aria-hidden="true">🔒</span>
        <span>
          {t("Portali collegati: {{n}} su {{tot}}.", { n: ready, tot: PORTALS.length })}{" "}
          <span className="muted">{t("Le chiavi restano solo su questo computer e non vengono mai mostrate per intero.")}</span>
        </span>
      </div>
      {error && <div className="status-err">{error}</div>}

      <h2 className="acct-section">{t("Da collegare con una chiave")}</h2>
      {PORTALS.map((p) => (
        <PortalCard key={p.name} guide={p} status={status[p.name]} onSaved={load} />
      ))}

      <h2 className="acct-section">{t("Non serve collegare nulla")}</h2>
      <div className="acct-others">
        {OTHERS.map((o) => (
          <div className="panel acct-other" key={o.name}>
            <div className="acct-other-head">
              <strong>{o.name}</strong>
              <span className={`badge ${o.cls}`}>{t(o.badge)}</span>
            </div>
            <p className="small">
              <Trans i18nKey={o.k} defaults={o.d} components={INLINE} />
            </p>
          </div>
        ))}
      </div>
    </section>
  );
}

function PortalCard({
  guide,
  status,
  onSaved,
}: {
  guide: PortalGuide;
  status?: CredentialStatus;
  onSaved: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState<"test" | "save" | "remove" | null>(null);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [editing, setEditing] = useState(false);
  // verifica bloccata dal sito (anti-bot): la chiave non risulta sbagliata
  const [unverified, setUnverified] = useState("");

  const configured = Boolean(status?.configured);
  const expired = Boolean(status?.expired);
  const showGuide = !configured || expired || editing;

  // chi incolla "Bearer xxx" per intero: si tiene solo il token
  const clean = value.trim().replace(/^Bearer\s+/i, "");

  // Verifica e, se funziona, salva subito: un solo pulsante.
  async function testAndSave(token: string, force = false) {
    setBusy("save");
    setResult(null);
    setUnverified("");
    try {
      if (!force) {
        const r = await api.testCredential(guide.name, token);
        if (!r.ok) {
          setResult({ ok: false, text: r.detail ?? t("Verifica non riuscita: controlla di aver copiato la chiave giusta.") });
          if (r.unverified) setUnverified(token);
          return;
        }
      }
      await api.saveCredential(guide.name, token);
      setValue("");
      setEditing(false);
      setResult({ ok: true, text: t("Funziona ed è salvato: ora puoi scaricare da {{name}} in Cerca.", { name: guide.title }) });
      await onSaved();
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(null);
    }
  }

  // Incolla dagli appunti (dopo il preferito), verifica e salva.
  async function pasteAndSave() {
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
    await testAndSave(text);
  }

  async function testSaved() {
    setBusy("test");
    setResult(null);
    try {
      const r = await api.testCredential(guide.name, undefined);
      setResult(r.ok ? { ok: true, text: t("Funziona.") } : { ok: false, text: r.detail ?? t("Verifica non riuscita.") });
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    setBusy("remove");
    setResult(null);
    try {
      await api.saveCredential(guide.name, "");
      setResult({ ok: true, text: t("Rimosso.") });
      await onSaved();
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className={`panel acct-card${configured && !expired ? " acct-ok" : ""}`}>
      <div className="acct-card-head">
        <div>
          <h3>{guide.title}</h3>
          <span className="muted small">{t(guide.kind)}</span>
        </div>
        {configured && !expired ? (
          <span className="badge badge-ok">✓ {t("Collegato")}</span>
        ) : expired ? (
          <span className="badge badge-err">{t("Scaduto")}</span>
        ) : (
          <span className="badge badge-muted">{t("Da collegare")}</span>
        )}
      </div>
      <p className="small acct-what">{t(guide.what)}</p>

      {configured && (
        <div className="acct-saved">
          <code>{status?.masked}</code>
          {status?.source === "env" && <span className="muted small">{t("(da variabile d'ambiente)")}</span>}
          <Expiry status={status} />
        </div>
      )}

      {configured && !showGuide && (
        <div className="conn-actions">
          <button className="btn btn-secondary" onClick={() => void testSaved()} disabled={busy !== null}>
            {busy === "test" ? t("Verifica in corso…") : t("Verifica")}
          </button>
          <button className="btn btn-ghost" onClick={() => setEditing(true)} disabled={busy !== null}>
            {t("Sostituisci")}
          </button>
          {status?.source === "app" && (
            <button className="btn btn-ghost" onClick={() => void remove()} disabled={busy !== null}>
              {busy === "remove" ? t("Rimozione…") : t("Rimuovi")}
            </button>
          )}
        </div>
      )}

      {showGuide && (
        <div className="acct-guide">
          <ol className="account-steps">
            {guide.steps.map((s) => (
              <li key={s.k}>
                <Trans i18nKey={s.k} defaults={s.d} components={INLINE} />
              </li>
            ))}
          </ol>
          <div className="conn-actions">
            {guide.bookmarklet && (
              <>
                <Bookmarklet />
                <span className="muted small">← {t("trascinami nella barra dei preferiti")}</span>
              </>
            )}
            <a className="btn btn-secondary acct-open" href={guide.link.href} target="_blank" rel="noreferrer">
              {t(guide.link.label)} ↗
            </a>
          </div>
          <div className="acct-input">
            <input
              type="password"
              autoComplete="off"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && clean && busy === null) void testAndSave(clean);
              }}
              placeholder={t(guide.placeholder)}
            />
            {guide.bookmarklet && !clean ? (
              <button className="btn btn-primary" onClick={() => void pasteAndSave()} disabled={busy !== null}>
                {busy === "save" ? t("Verifica in corso…") : t("Incolla e salva")}
              </button>
            ) : (
              <button className="btn btn-primary" onClick={() => void testAndSave(clean)} disabled={busy !== null || !clean}>
                {busy === "save" ? t("Verifica in corso…") : t("Verifica e salva")}
              </button>
            )}
            {editing && (
              <button
                className="btn btn-ghost"
                onClick={() => {
                  setEditing(false);
                  setValue("");
                  setResult(null);
                  setUnverified("");
                }}
                disabled={busy !== null}
              >
                {t("Annulla")}
              </button>
            )}
          </div>
          {guide.note && (
            <div className="guided-help small">
              <Trans
                i18nKey={guide.note.k}
                defaults={guide.note.d}
                components={{ ...INLINE, ...(guide.noteComponents ?? {}) }}
              />
            </div>
          )}
        </div>
      )}
      {result && <div className={result.ok ? "status-ok" : "status-err"}>{result.text}</div>}
      {unverified && (
        <div className="conn-actions">
          <button className="btn btn-primary" onClick={() => void testAndSave(unverified, true)} disabled={busy !== null}>
            {t("Salva comunque")}
          </button>
        </div>
      )}
    </div>
  );
}
