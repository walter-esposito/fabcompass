import { useState } from "react";
import { Trans, useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { ConnectionInfo } from "../../types";

// Controllo guidato della connessione (GET /api/connections/{id}/diagnose)
// e guida "Usare le stampanti da fuori casa" (VPN) per chi non e' esperto
// di reti: le stampanti si raggiungono solo dalla rete di casa, da fuori
// serve un tunnel (VPN) verso casa. Mai esporre le stampanti su internet.

type Step = { key: string; title: string; status: "ok" | "warn" | "error"; detail: string; hint: string };
type Diagnosis = {
  ok: boolean;
  via: string;
  steps: Step[];
  network: { tailscale: boolean; addresses: { address: string; kind: string }[] };
};

const ICON: Record<Step["status"], string> = { ok: "✔", warn: "⚠", error: "✖" };
const VIA: Record<string, string> = {
  lan: "sei sulla rete di casa",
  tailscale: "collegato tramite Tailscale",
  other: "sei su un'altra rete",
};

export function ConnectionCheck({ machineId }: { machineId: string }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Diagnosis | null>(null);
  const [error, setError] = useState("");

  async function run() {
    setBusy(true);
    setError("");
    try {
      setResult(await api.diagnoseConnection(machineId));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="conn-check">
      <button className="btn btn-ghost" onClick={() => void run()} disabled={busy}>
        {busy ? t("Controllo in corso…") : result ? t("Ricontrolla") : t("Controlla connessione")}
      </button>
      {error && <div className="error">{error}</div>}
      {result && (
        <div className="conn-check-result">
          <div className={result.ok ? "conn-ok" : "error"}>
            {result.ok
              ? t("Tutto a posto: la stampante risponde ({{via}}).", {
                  via: VIA[result.via] ? t(VIA[result.via]) : t("rete"),
                })
              : t("La stampante non è raggiungibile: guarda il passo segnato qui sotto.")}
          </div>
          <ul className="diag-steps">
            {result.steps.map((s) => (
              <li key={s.key} className={`diag-${s.status}`}>
                <span className="diag-icon">{ICON[s.status]}</span> <strong>{s.title}</strong>: {s.detail}
                {s.hint && <div className="muted diag-hint">{s.hint}</div>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

// Rete di casa (/24) ricavata dagli IP delle stampanti configurate.
function homeSubnets(connections: ConnectionInfo[]): string[] {
  const out = new Set<string>();
  for (const c of connections) {
    const m = /^(\d+)\.(\d+)\.(\d+)\.\d+$/.exec(c.host ?? "");
    if (m) out.add(`${m[1]}.${m[2]}.${m[3]}.0/24`);
  }
  return [...out];
}

export function RemoteAccessGuide({ connections }: { connections: ConnectionInfo[] }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [way, setWay] = useState<"tailscale" | "router">("tailscale");
  const subnets = homeSubnets(connections);
  const subnet = subnets[0] ?? "192.168.1.0/24";
  // le Makera si controllano dalla pagina CNC (niente controllo di rete qui)
  const configured = connections.filter((c) => c.configured && c.type !== "makera" && c.type !== "xtool");

  return (
    <div className="remote-guide">
      <button className={open ? "btn btn-ghost is-on" : "btn btn-ghost"} onClick={() => setOpen((v) => !v)}>
        {open ? t("Chiudi guida") : t("Usare le stampanti da fuori casa (VPN)")}
      </button>
      {open && (
        <div className="remote-guide-body">
          <p>
            <Trans
              i18nKey="remote.intro"
              defaults="Le stampanti si comandano solo dalla <b>rete di casa</b>. Da fuori casa serve una <b>VPN</b>: un collegamento protetto che fa sembrare il tuo PC a casa. Così FabCompass funziona ovunque come in LAN: invio, avvio, stato e fotocamere."
              components={{ b: <strong /> }}
            />
          </p>
          <p className="muted">
            {t("Non aprire mai le porte delle stampanti su internet (port forwarding sul modem): chiunque potrebbe comandarle. La VPN è il modo sicuro.")}
          </p>
          <p>
            <Trans
              i18nKey="remote.bridge"
              defaults="A casa serve <b>qualcosa sempre acceso</b> che faccia da ponte verso le stampanti: il modem/router (se ha la VPN) oppure un PC, un Raspberry Pi o un NAS. La tua rete di casa è <c>{{net}}</c> (dagli indirizzi delle stampanti)."
              values={{ net: subnets.length ? subnets.join(", ") : subnet }}
              components={{ b: <strong />, c: <code /> }}
            />
          </p>

          <div className="guided-radio-group">
            <label className="guided-radio">
              <input type="radio" checked={way === "tailscale"} onChange={() => setWay("tailscale")} />
              <span>
                <Trans
                  i18nKey="remote.optTailscale"
                  defaults="<b>Tailscale</b> (consigliato: gratis, funziona con qualsiasi modem) — serve un PC, Raspberry Pi o NAS di casa sempre acceso"
                  components={{ b: <strong /> }}
                />
              </span>
            </label>
            <label className="guided-radio">
              <input type="radio" checked={way === "router"} onChange={() => setWay("router")} />
              <span>
                <Trans
                  i18nKey="remote.optRouter"
                  defaults="<b>VPN del modem/router</b> — solo se il router la offre (es. FRITZ!Box)"
                  components={{ b: <strong /> }}
                />
              </span>
            </label>
          </div>

          {way === "tailscale" ? (
            <ol className="guide-steps">
              <li>
                <Trans
                  i18nKey="remote.ts1"
                  defaults="Crea un account gratuito su <c>tailscale.com</c> (puoi entrare con Google o Microsoft)."
                  components={{ c: <code /> }}
                />
              </li>
              <li>
                <Trans
                  i18nKey="remote.ts2"
                  defaults="Sul <b>dispositivo di casa sempre acceso</b> (collegato alla stessa rete delle stampanti) installa Tailscale da <c>tailscale.com/download</c> ed entra col tuo account."
                  components={{ b: <strong />, c: <code /> }}
                />
              </li>
              <li>
                <Trans
                  i18nKey="remote.ts3"
                  defaults="Sempre su quel dispositivo, fai condividere la rete di casa. Su Windows apri il <em>Prompt dei comandi come amministratore</em> e scrivi:"
                  components={{ em: <em /> }}
                />
                <pre className="gcode">tailscale set --advertise-routes={subnet}</pre>
                {t("Su Raspberry Pi/Linux prima abilita l'inoltro:")}
                <pre className="gcode">
                  {"echo 'net.ipv4.ip_forward = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf\n" +
                    "sudo sysctl -p /etc/sysctl.d/99-tailscale.conf\n" +
                    "sudo tailscale up\n" +
                    `sudo tailscale set --advertise-routes=${subnet}`}
                </pre>
              </li>
              <li>
                <Trans
                  i18nKey="remote.ts4"
                  defaults="Apri <c>login.tailscale.com/admin/machines</c>, sul dispositivo di casa premi <em>…</em> → <em>Edit route settings</em> e attiva <c2>{{net}}</c2>. Già che ci sei, scegli <em>Disable key expiry</em>: così non si scollega da solo dopo qualche mese."
                  values={{ net: subnet }}
                  components={{ c: <code />, c2: <code />, em: <em /> }}
                />
              </li>
              <li>
                <Trans
                  i18nKey="remote.ts5"
                  defaults="Sul <b>PC che porti fuori casa</b> (quello con FabCompass) installa Tailscale ed entra con lo <b>stesso account</b>. Su Windows, Mac e telefono le reti condivise si usano in automatico."
                  components={{ b: <strong /> }}
                />
              </li>
              <li>
                <Trans
                  i18nKey="remote.ts6"
                  defaults="Fuori casa: accendi Tailscale e premi <em>Verifica</em> qui sotto. Gli indirizzi delle stampanti restano gli stessi, non devi cambiare niente in FabCompass."
                  components={{ em: <em /> }}
                />
              </li>
            </ol>
          ) : (
            <ol className="guide-steps">
              <li>
                <Trans
                  i18nKey="remote.rt1"
                  defaults="Controlla se il router ha un <b>server VPN</b>: di solito è nel menu <em>VPN</em> o <em>Internet → Condivisioni</em>. I modem degli operatori (TIM, Vodafone, WindTre, Iliad, Fastweb) spesso <b>non</b> ce l'hanno: in quel caso usa Tailscale."
                  components={{ b: <strong />, em: <em /> }}
                />
              </li>
              <li>
                <Trans
                  i18nKey="remote.rt2"
                  defaults="<b>FRITZ!Box</b> (FRITZ!OS 7.50 o più recente): <em>Internet → Condivisioni → VPN (WireGuard)</em> → <em>Aggiungi connessione VPN</em> → <em>Connetti un singolo dispositivo</em>. Alla fine scarica il file di configurazione (o mostra il QR code).<br/>Altri router (TP-Link, ASUS, …): cerca <em>VPN Server</em> → <em>WireGuard</em> (o OpenVPN) e crea un profilo per il tuo PC."
                  components={{ b: <strong />, em: <em />, br: <br /> }}
                />
              </li>
              <li>
                <Trans
                  i18nKey="remote.rt3"
                  defaults="Sul PC che porti fuori casa installa <b>WireGuard</b> da <c>wireguard.com/install</c> → <em>Importa tunnel da file</em> → scegli il file del router."
                  components={{ b: <strong />, c: <code />, em: <em /> }}
                />
              </li>
              <li>
                <Trans
                  i18nKey="remote.rt4"
                  defaults="Attenzione: la VPN del router funziona solo se la tua connessione ha un <b>IP pubblico</b>. Con alcune fibre/FWA (CGNAT) non va: se il tunnel non si collega, usa Tailscale."
                  components={{ b: <strong /> }}
                />
              </li>
              <li>
                <Trans
                  i18nKey="remote.rt5"
                  defaults="Fuori casa: attiva il tunnel in WireGuard e premi <em>Verifica</em> qui sotto."
                  components={{ em: <em /> }}
                />
              </li>
            </ol>
          )}

          <p className="muted">
            {t("Se la rete dove ti trovi usa gli stessi indirizzi di casa (es. anche lì {{net}}), il PC non sa quale scegliere: in quel caso collegati da un'altra rete (es. hotspot del telefono).", { net: subnet })}
          </p>

          <h4>{t("Verifica")}</h4>
          {configured.length === 0 ? (
            <div className="muted">{t("Configura prima almeno una stampante.")}</div>
          ) : (
            configured.map((c) => (
              <div key={c.machine_id} className="remote-check-row">
                <strong>{c.name}</strong> <span className="muted">{c.host}</span>
                <ConnectionCheck machineId={c.machine_id} />
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}
