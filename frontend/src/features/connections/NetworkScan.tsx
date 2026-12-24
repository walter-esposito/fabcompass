import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type NetworkDevice, type NetworkDiscovery } from "../../api/client";
import type { ConnectionInfo } from "../../types";
import { ConfigForm } from "./ConnectionsPanel";

// "Cerca stampanti in rete" (2026-11-21): GET /api/network/discover trova
// le stampanti accese nella rete di casa (annunci Bambu e Makera, porte
// Moonraker/PrusaLink/OctoPrint) e le abbina alle macchine di FabCompass.
// Klipper e Makera si collegano con un clic; Bambu, PrusaLink e OctoPrint
// aprono il form già compilato (IP, numero di serie) e chiedono solo il
// codice o la password, che la rete non può dare.

export const CONNECTIONS_CHANGED = "orcaforge:connections";

const KIND_LABEL: Record<NetworkDevice["kind"], string> = {
  moonraker: "Klipper / Moonraker",
  bambu_lan: "Bambu Lab",
  anycubic_lan: "Anycubic LAN",
  prusalink: "PrusaLink",
  octoprint: "OctoPrint",
  makera: "Makera (CNC)",
};

export default function NetworkScan({
  focus,
  compact = false,
}: {
  // macchina appena aggiunta: viene proposta per prima
  focus?: string;
  compact?: boolean;
}) {
  const { t } = useTranslation();
  const [res, setRes] = useState<NetworkDiscovery | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [wide, setWide] = useState(false);

  async function scan(all = wide) {
    setBusy(true);
    setErr("");
    setWide(all);
    try {
      setRes(await api.discoverPrinters(all));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const devices = res?.devices ?? [];
  return (
    <div className={compact ? "net-scan net-scan-compact" : "panel net-scan"}>
      {!compact && <h3>{t("Cerca le stampanti in rete")}</h3>}
      <p className="muted small">
        {t("Accendi la stampante e collegala alla stessa rete Wi-Fi del PC: FabCompass la trova da solo, senza scrivere l'indirizzo IP.")}
      </p>
      <div className="conn-actions">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void scan()}>
          {busy ? t("Cerco nella rete… (circa 5 secondi)") : res ? t("Cerca di nuovo") : t("Cerca stampanti in rete")}
        </button>
      </div>
      {err && <div className="error">{err}</div>}
      {res && !busy && (
        <>
          <p className="muted small">
            {devices.length
              ? t("Trovate {{n}} macchine nella rete {{net}}.", { n: devices.length, net: res.networks.join(", ") })
              : t("Nessuna stampante trovata nella rete {{net}}.", { net: res.networks.join(", ") || "-" })}
          </p>
          {devices.map((d) => (
            <DeviceRow key={`${d.ip}-${d.kind}`} dev={d} focus={focus} onLinked={() => void scan()} />
          ))}
          {devices.length === 0 && (
            <div className="net-scan-help">
              <p><strong>{t("Non la trovo: controlla questi punti")}</strong></p>
              <ol className="small">
                <li>{t("La stampante è accesa e il suo menu Rete/Wi-Fi mostra un indirizzo IP.")}</li>
                <li>{t("PC e stampante sono sulla stessa rete (non la rete ospiti del router).")}</li>
                <li>{t("Prusa: attiva PrusaLink dal menu Rete. Klipper: Moonraker deve essere attivo (porta 7125). Anycubic Kobra 3/S1: serve Rinkhals.")}</li>
                <li>{t("Se Windows chiede di consentire l'accesso alla rete per Python, premi «Consenti».")}</li>
                <li>{t("Altrimenti scrivi l'IP a mano con «Configura» nella riga della macchina.")}</li>
              </ol>
              {!wide && (
                <button type="button" className="btn btn-ghost" onClick={() => void scan(true)}>
                  {t("Cerca anche nelle altre reti del PC")}
                </button>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function DeviceRow({
  dev,
  focus,
  onLinked,
}: {
  dev: NetworkDevice;
  focus?: string;
  onLinked: () => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const initial =
    (focus && dev.candidates.some((c) => c.id === focus) && focus) ||
    dev.best ||
    dev.candidates[0]?.id ||
    "";
  const [machine, setMachine] = useState(initial);
  const [form, setForm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const title =
    [dev.brand, dev.model].filter(Boolean).join(" ") || dev.name || KIND_LABEL[dev.kind];
  const linkedName = dev.candidates.find((c) => c.id === dev.linked)?.name;
  const machineName = dev.candidates.find((c) => c.id === machine)?.name ?? machine;

  function done(text: string) {
    setMsg(text);
    setForm(false);
    window.dispatchEvent(new Event(CONNECTIONS_CHANGED));
    onLinked();
  }

  async function link() {
    if (!machine) return;
    setErr("");
    if (dev.kind === "bambu_lan" || dev.kind === "prusalink" || dev.kind === "octoprint") {
      setForm(true);
      return;
    }
    setBusy(true);
    try {
      if (dev.kind === "makera") await api.cncSetConnection(machine, dev.ip, dev.port);
      else if (dev.kind === "anycubic_lan") await api.saveConnectionConfig(machine, { type: "anycubic_lan", host: dev.ip });
      else await api.saveConnectionConfig(machine, { type: "moonraker", host: dev.ip, port: dev.port });
      done(t("✓ Collegata a {{name}}.", { name: machineName }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const formConn: ConnectionInfo = {
    machine_id: machine,
    name: machineName,
    type: dev.kind === "makera" ? "none" : dev.kind,
    configured: false,
    host: dev.ip,
    port: dev.port,
    uuid: dev.serial ?? undefined,
  };

  return (
    <div className="net-dev">
      <div className="net-dev-head">
        <strong>{title}</strong>
        <span className="badge">{KIND_LABEL[dev.kind]}</span>
        <span className="muted small">
          IP {dev.ip}
          {dev.name && dev.name !== title ? ` · ${dev.name}` : ""}
          {dev.serial ? ` · ${t("n. di serie")} ${dev.serial}` : ""}
        </span>
      </div>
      {dev.kind === "bambu_lan" && dev.mode === "cloud" && !dev.linked && (
        <p className="muted small">
          {t("La stampante è collegata al cloud Bambu: per comandarla da qui può servire la «Modalità sviluppatore» nelle impostazioni LAN della stampante.")}
        </p>
      )}
      {dev.kind === "anycubic_lan" && dev.mode === "cloud" && (
        <p className="status-warn">
          {t("La Modalità LAN è spenta: accendila sul display (Impostazioni → Rete → Modalità LAN). Finché è accesa l'app Anycubic non vede la stampante.")}
        </p>
      )}
      {msg ? (
        <p className="status-ok">{msg}</p>
      ) : dev.linked ? (
        <p className="status-ok">✓ {t("Già collegata: {{name}}", { name: linkedName ?? dev.linked })}</p>
      ) : dev.candidates.length === 0 ? (
        <div className="conn-actions">
          <span className="small">
            {t("Questa stampante non è ancora in FabCompass: aggiungila dal catalogo, poi ricerca.")}
          </span>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() =>
              navigate(`/profiles?catalogo=${encodeURIComponent(dev.catalog_query ?? "")}#aggiungi`)
            }
          >
            {t("Aggiungila dal catalogo")}
          </button>
        </div>
      ) : form ? (
        <ConfigForm
          conn={formConn}
          editing={false}
          onDone={() => done(t("✓ Collegata a {{name}}.", { name: machineName }))}
          onCancel={() => setForm(false)}
        />
      ) : (
        <>
          {!dev.best && dev.catalog_query && (
            <p className="muted small">
              {t("Non riconosco il modello fra le tue macchine: scegli quale è, oppure aggiungila dal catalogo.")}
            </p>
          )}
          <div className="conn-actions">
            <label className="small">
              {t("È la mia:")}{" "}
              <select value={machine} onChange={(e) => setMachine(e.target.value)}>
                {dev.candidates.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void link()}>
              {dev.kind === "moonraker" || dev.kind === "makera" ? t("Collega") : t("Collega (serve il codice)")}
            </button>
            {!dev.best && dev.catalog_query && (
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() =>
                  navigate(`/profiles?catalogo=${encodeURIComponent(dev.catalog_query ?? "")}#aggiungi`)
                }
              >
                {t("Aggiungila dal catalogo")}
              </button>
            )}
          </div>
          {err && <div className="error">{err}</div>}
        </>
      )}
    </div>
  );
}
