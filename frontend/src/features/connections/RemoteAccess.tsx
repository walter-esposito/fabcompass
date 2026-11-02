import { useState } from "react";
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
      <button className="mini" onClick={() => void run()} disabled={busy}>
        {busy ? "Controllo in corso…" : result ? "Ricontrolla" : "Controlla connessione"}
      </button>
      {error && <div className="error">{error}</div>}
      {result && (
        <div className="conn-check-result">
          <div className={result.ok ? "conn-ok" : "error"}>
            {result.ok
              ? `Tutto a posto: la stampante risponde (${VIA[result.via] ?? "rete"}).`
              : "La stampante non è raggiungibile: guarda il passo segnato qui sotto."}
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
  const [open, setOpen] = useState(false);
  const [way, setWay] = useState<"tailscale" | "router">("tailscale");
  const subnets = homeSubnets(connections);
  const subnet = subnets[0] ?? "192.168.1.0/24";
  const configured = connections.filter((c) => c.configured);

  return (
    <div className="remote-guide">
      <button className={open ? "mini mini-active" : "mini"} onClick={() => setOpen((v) => !v)}>
        {open ? "Chiudi guida" : "Usare le stampanti da fuori casa (VPN)"}
      </button>
      {open && (
        <div className="remote-guide-body">
          <p>
            Le stampanti si comandano solo dalla <strong>rete di casa</strong>. Da fuori casa serve una{" "}
            <strong>VPN</strong>: un collegamento protetto che fa sembrare il tuo PC a casa. Così
            OrcaForge funziona ovunque come in LAN: invio, avvio, stato e fotocamere.
          </p>
          <p className="muted">
            Non aprire mai le porte delle stampanti su internet (port forwarding sul modem): chiunque
            potrebbe comandarle. La VPN è il modo sicuro.
          </p>
          <p>
            A casa serve <strong>qualcosa sempre acceso</strong> che faccia da ponte verso le stampanti:
            il modem/router (se ha la VPN) oppure un PC, un Raspberry Pi o un NAS. La tua rete di casa
            è <code>{subnets.length ? subnets.join(", ") : subnet}</code> (dagli indirizzi delle stampanti).
          </p>

          <div className="guided-radio-group">
            <label className="guided-radio">
              <input type="radio" checked={way === "tailscale"} onChange={() => setWay("tailscale")} />
              <span>
                <strong>Tailscale</strong> (consigliato: gratis, funziona con qualsiasi modem) — serve un PC,
                Raspberry Pi o NAS di casa sempre acceso
              </span>
            </label>
            <label className="guided-radio">
              <input type="radio" checked={way === "router"} onChange={() => setWay("router")} />
              <span>
                <strong>VPN del modem/router</strong> — solo se il router la offre (es. FRITZ!Box)
              </span>
            </label>
          </div>

          {way === "tailscale" ? (
            <ol className="guide-steps">
              <li>
                Crea un account gratuito su <code>tailscale.com</code> (puoi entrare con Google o Microsoft).
              </li>
              <li>
                Sul <strong>dispositivo di casa sempre acceso</strong> (collegato alla stessa rete delle
                stampanti) installa Tailscale da <code>tailscale.com/download</code> ed entra col tuo
                account.
              </li>
              <li>
                Sempre su quel dispositivo, fai condividere la rete di casa. Su Windows apri il{" "}
                <em>Prompt dei comandi come amministratore</em> e scrivi:
                <pre className="gcode">tailscale set --advertise-routes={subnet}</pre>
                Su Raspberry Pi/Linux prima abilita l'inoltro:
                <pre className="gcode">
                  {"echo 'net.ipv4.ip_forward = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf\n" +
                    "sudo sysctl -p /etc/sysctl.d/99-tailscale.conf\n" +
                    "sudo tailscale up\n" +
                    `sudo tailscale set --advertise-routes=${subnet}`}
                </pre>
              </li>
              <li>
                Apri <code>login.tailscale.com/admin/machines</code>, sul dispositivo di casa premi{" "}
                <em>…</em> → <em>Edit route settings</em> e attiva <code>{subnet}</code>. Già che ci sei,
                scegli <em>Disable key expiry</em>: così non si scollega da solo dopo qualche mese.
              </li>
              <li>
                Sul <strong>PC che porti fuori casa</strong> (quello con OrcaForge) installa Tailscale ed
                entra con lo <strong>stesso account</strong>. Su Windows, Mac e telefono le reti condivise
                si usano in automatico.
              </li>
              <li>
                Fuori casa: accendi Tailscale e premi <em>Verifica</em> qui sotto. Gli indirizzi delle
                stampanti restano gli stessi, non devi cambiare niente in OrcaForge.
              </li>
            </ol>
          ) : (
            <ol className="guide-steps">
              <li>
                Controlla se il router ha un <strong>server VPN</strong>: di solito è nel menu{" "}
                <em>VPN</em> o <em>Internet → Condivisioni</em>. I modem degli operatori (TIM, Vodafone,
                WindTre, Iliad, Fastweb) spesso <strong>non</strong> ce l'hanno: in quel caso usa
                Tailscale.
              </li>
              <li>
                <strong>FRITZ!Box</strong> (FRITZ!OS 7.50 o più recente): <em>Internet → Condivisioni →
                VPN (WireGuard)</em> → <em>Aggiungi connessione VPN</em> → <em>Connetti un singolo
                dispositivo</em>. Alla fine scarica il file di configurazione (o mostra il QR code).
                <br />
                Altri router (TP-Link, ASUS, …): cerca <em>VPN Server</em> → <em>WireGuard</em> (o
                OpenVPN) e crea un profilo per il tuo PC.
              </li>
              <li>
                Sul PC che porti fuori casa installa <strong>WireGuard</strong> da{" "}
                <code>wireguard.com/install</code> → <em>Importa tunnel da file</em> → scegli il file del
                router.
              </li>
              <li>
                Attenzione: la VPN del router funziona solo se la tua connessione ha un{" "}
                <strong>IP pubblico</strong>. Con alcune fibre/FWA (CGNAT) non va: se il tunnel non si
                collega, usa Tailscale.
              </li>
              <li>Fuori casa: attiva il tunnel in WireGuard e premi <em>Verifica</em> qui sotto.</li>
            </ol>
          )}

          <p className="muted">
            Se la rete dove ti trovi usa gli stessi indirizzi di casa (es. anche lì {subnet}), il PC non
            sa quale scegliere: in quel caso collegati da un'altra rete (es. hotspot del telefono).
          </p>

          <h4>Verifica</h4>
          {configured.length === 0 ? (
            <div className="muted">Configura prima almeno una stampante.</div>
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
