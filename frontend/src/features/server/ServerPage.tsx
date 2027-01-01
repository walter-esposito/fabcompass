import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type ServerStatus } from "../../api/client";
import "./server.css";

// Server e telefono (2026-12-23): modalità server (icona accanto
// all'orologio, resta acceso a schermo spento) e guida per entrare dal
// telefono con Tailscale. Ogni passo si spunta da solo quando il motore vede
// che è fatto (GET /api/server).

type Problem = { text: string; url?: string | null };

function toProblem(e: unknown): Problem {
  const raw = e instanceof Error ? e.message : String(e);
  try {
    const d = JSON.parse(raw) as Problem;
    if (typeof d.text === "string") return d;
  } catch {
    /* messaggio semplice */
  }
  return { text: raw };
}

function ProblemBox({ p }: { p: Problem }) {
  const { t } = useTranslation();
  return (
    <div className="error" role="alert">
      {t(p.text)}{" "}
      {p.url && (
        <a href={p.url} target="_blank" rel="noreferrer">
          {t("Apri la pagina di Tailscale")}
        </a>
      )}
    </div>
  );
}

function Step({ n, title, done, children }: { n: number; title: string; done?: boolean; children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <li className={done ? "srv-step srv-done" : "srv-step"}>
      <span className="srv-num" aria-hidden="true">
        {done ? "✓" : n}
      </span>
      <div>
        <h3>
          {title} {done && <span className="srv-ok">{t("fatto")}</span>}
        </h3>
        {children}
      </div>
    </li>
  );
}

export default function ServerPage() {
  const { t } = useTranslation();
  const [st, setSt] = useState<ServerStatus | null>(null);
  const [busy, setBusy] = useState<"mode" | "phone" | null>(null);
  const [problem, setProblem] = useState<{ where: "load" | "mode" | "phone"; p: Problem } | null>(null);

  const refresh = useCallback(async () => {
    try {
      setSt(await api.serverStatus());
      setProblem((x) => (x?.where === "load" ? null : x));
    } catch (e) {
      setProblem({ where: "load", p: toProblem(e) });
    }
  }, []);

  useEffect(() => {
    void refresh();
    // i passi si spuntano da soli mentre si installa Tailscale
    const id = setInterval(() => {
      if (!document.hidden) void refresh();
    }, 5000);
    return () => clearInterval(id);
  }, [refresh]);

  async function change(where: "mode" | "phone", on: boolean) {
    setBusy(where);
    setProblem(null);
    try {
      setSt(await (where === "mode" ? api.serverMode(on) : api.serverPhone(on)));
    } catch (e) {
      setProblem({ where, p: toProblem(e) });
    } finally {
      setBusy(null);
    }
  }

  const ts = st?.tailscale;
  const phones = ts?.phones ?? [];

  return (
    <div className="srv">
      <div className="page-head">
        <div>
          <h1>{t("Server e telefono")}</h1>
          <p className="sub">
            {t("Lascia FabCompass sempre acceso su un PC e aprilo dal telefono, anche fuori casa.")}
          </p>
        </div>
      </div>

      {problem?.where === "load" && <ProblemBox p={problem.p} />}
      {!st && !problem && <p className="muted">{t("Controllo lo stato…")}</p>}

      {st?.remote && (
        <section className="panel">
          <h2>{t("Sei collegato da un altro dispositivo")}</h2>
          <p>{t("L'accesso funziona. Le impostazioni del server si cambiano solo dal PC dove gira FabCompass.")}</p>
        </section>
      )}

      {st && ts && !st.remote && (
        <>
          <section className="panel">
            <h2>{t("1. Modalità server")}</h2>
            <p>
              {t("Su un PC sempre acceso: FabCompass parte insieme a Windows, resta come icona accanto all'orologio e continua a lavorare anche con la finestra chiusa, lo schermo spento o il PC bloccato.")}
            </p>
            {st.supported ? (
              <div className="srv-row">
                <strong className={st.enabled ? "srv-ok" : "muted"}>
                  {st.enabled ? t("Attiva") : t("Non attiva")}
                </strong>
                <button
                  type="button"
                  className={st.enabled ? "btn btn-secondary" : "btn btn-primary"}
                  disabled={busy !== null}
                  onClick={() => void change("mode", !st.enabled)}
                >
                  {st.enabled ? t("Disattiva la modalità server") : t("Attiva la modalità server")}
                </button>
              </div>
            ) : (
              <p className="srv-note">
                {t("Si attiva solo nel programma installato su Windows. La guida per il telefono qui sotto vale comunque, finché FabCompass resta aperto.")}
              </p>
            )}
            {problem?.where === "mode" && <ProblemBox p={problem.p} />}
            {st.enabled && (
              <p className="srv-note">
                {t("Da ora la X ti chiede se chiudere solo la finestra o anche il server. Se chiudi solo la finestra, la riapri dall'icona arancione accanto all'orologio (se non la vedi, premi la freccetta ^): in quel momento FabCompass controlla anche se c'è un aggiornamento.")}
              </p>
            )}
            <details>
              <summary>{t("Cosa succede quando il PC si riavvia")}</summary>
              <ul>
                <li>{t("FabCompass riparte quando fai l'accesso a Windows, non prima: dopo un riavvio serve entrare una volta.")}</li>
                <li>
                  {t("Per i riavvii degli aggiornamenti c'è un'opzione di Windows: Impostazioni → Account → Opzioni di accesso → «Usa le mie informazioni di accesso per completare automaticamente la configurazione dopo un aggiornamento».")}
                </li>
                <li>{t("FabCompass evita la sospensione automatica, ma se premi «Sospendi» o chiudi il coperchio di un portatile il PC si ferma lo stesso.")}</li>
                <li>{t("Le macchine con il cavo USB (laser, CNC Grbl, galvo) vanno collegate a questo PC.")}</li>
              </ul>
            </details>
          </section>

          <section className="panel">
            <h2>{t("2. Accesso dal telefono")}</h2>
            <p>
              {t("Usiamo Tailscale: una rete privata, gratuita per uso personale, che collega il telefono a questo PC ovunque ti trovi. Non devi toccare il router.")}
            </p>
            <ol className="srv-steps">
              <Step n={1} title={t("Tailscale su questo PC")} done={ts.connected}>
                {!ts.installed ? (
                  <p>
                    <a href="https://tailscale.com/download/windows" target="_blank" rel="noreferrer">
                      {t("Scarica Tailscale")}
                    </a>
                    {t(", installalo e fai l'accesso (va bene l'account Google, Apple o Microsoft).")}
                  </p>
                ) : !ts.connected ? (
                  <p>
                    {t("È installato ma non è collegato: fai clic sulla sua icona accanto all'orologio e scegli «Connect», oppure «Log in» se è la prima volta.")}
                  </p>
                ) : null}
                <p className="muted small">
                  {t("Consigliato: nel menu di Tailscale apri «Preferences» e attiva «Run unattended», così resta collegato da solo.")}
                </p>
              </Step>

              <Step n={2} title={t("Tailscale sul telefono")} done={phones.length > 0}>
                {phones.length > 0 ? (
                  <p>
                    {phones.map((p) => `${p.name || p.os} (${p.online ? t("collegato") : t("non collegato ora")})`).join(", ")}
                  </p>
                ) : (
                  <p>
                    {t("Installa «Tailscale» dall'App Store o dal Play Store, entra con lo STESSO account del PC e accendi l'interruttore. Quando chiede di aggiungere una VPN, accetta.")}
                  </p>
                )}
              </Step>

              <Step n={3} title={t("Apri l'accesso")} done={ts.serving}>
                <p>
                  {t("FabCompass chiede a Tailscale un indirizzo sicuro (https) che si apre solo dai tuoi dispositivi.")}
                </p>
                <button
                  type="button"
                  className={ts.serving ? "btn btn-secondary" : "btn btn-primary"}
                  disabled={busy !== null || !ts.connected}
                  onClick={() => void change("phone", !ts.serving)}
                >
                  {busy === "phone"
                    ? t("Un momento…")
                    : ts.serving
                      ? t("Chiudi l'accesso dal telefono")
                      : t("Attiva l'accesso dal telefono")}
                </button>
                {problem?.where === "phone" && <ProblemBox p={problem.p} />}
                {ts.public && (
                  <div className="error" role="alert">
                    {t("Attenzione: su questo indirizzo è attivo «Funnel», che lo mostra a tutta internet. FabCompass rifiuta comunque gli estranei, ma conviene spegnere Funnel in Tailscale.")}
                  </div>
                )}
              </Step>

              <Step n={4} title={t("Inquadra il codice con il telefono")}>
                {ts.serving && ts.url ? (
                  <div className="srv-qr">
                    <img src={`/api/server/qr.svg?u=${encodeURIComponent(ts.url)}`} alt={t("Codice QR con l'indirizzo di FabCompass")} />
                    <div>
                      <p>
                        <code>{ts.url}</code>
                      </p>
                      <p>{t("La prima volta può metterci fino a un minuto: Tailscale sta preparando il certificato.")}</p>
                    </div>
                  </div>
                ) : (
                  <p className="muted">{t("Il codice compare qui quando l'accesso è attivo.")}</p>
                )}
              </Step>

              <Step n={5} title={t("Mettilo fra le app")}>
                <ul>
                  <li>{t("iPhone: in Safari premi Condividi (il quadrato con la freccia), poi «Aggiungi alla schermata Home».")}</li>
                  <li>{t("Android: in Chrome premi i tre puntini, poi «Aggiungi a schermata Home».")}</li>
                </ul>
                <p>
                  <strong>{t("Poi tocca la campanella in alto e premi «Attiva le notifiche»:")}</strong> {t("il telefono ti avvisa quando una stampa finisce o si ferma.")}
                </p>
                <p>{t("Prova finale: spegni il Wi-Fi del telefono e apri FabCompass dall'icona. Se si apre, funziona anche fuori casa.")}</p>
              </Step>
            </ol>

            <details>
              <summary>{t("Non si apre?")}</summary>
              <ul>
                <li>{t("Sul telefono Tailscale deve essere acceso (in alto compare «VPN»).")}</li>
                <li>{t("Il PC deve essere acceso e FabCompass in funzione: controlla l'icona accanto all'orologio.")}</li>
                <li>{t("Se il telefono dice che non trova il server, nella pagina «DNS» di Tailscale controlla che «MagicDNS» sia attivo.")}</li>
                <li>{t("«Accesso non permesso»: il telefono usa un account Tailscale diverso da quello del PC.")}</li>
              </ul>
            </details>
          </section>

          <section className="panel srv-safe">
            <h2>{t("Sicurezza")}</h2>
            <ul>
              <li>
                <strong>{t("Non avviare laser o CNC se non c'è nessuno davanti alla macchina.")}</strong>{" "}
                {t("Dal telefono FabCompass li fa partire solo se confermi di essere lì; pausa e stop funzionano sempre. Per un'emergenza usa il pulsante sulla macchina, perché la rete può cadere.")}
              </li>
              <li>{t("Entra solo il tuo account Tailscale: chi ha il telefono sbloccato può comandare le macchine. Se lo perdi, toglilo dalla pagina «Machines» di Tailscale.")}</li>
              <li>{t("Il nome del PC nella rete Tailscale finisce in un registro pubblico dei certificati: se contiene il tuo nome, cambialo in Tailscale prima di attivare.")}</li>
            </ul>
          </section>
        </>
      )}
    </div>
  );
}
