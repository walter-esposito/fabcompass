import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import type { ConnectionInfo } from "../../types";
import "./compat.css";

// Compatibilità stampanti: cosa può fare FabCompass con ogni famiglia di
// macchine e perché. Stessi contenuti di docs/compatibilita.md (tenerli
// allineati). In alto le macchine configurate dall'utente con lo stato reale.

type Level = "full" | "addon" | "handoff" | "gcode";

const LEVEL: Record<Level, { label: string; cls: string }> = {
  full: { label: "Controllo completo", cls: "badge-ok" },
  addon: { label: "Completo con add-on", cls: "badge-warn" },
  handoff: { label: "Prepara il file", cls: "badge-muted" },
  gcode: { label: "G-code + invio USB base", cls: "badge-warn" },
};

type Row = {
  printers: string;
  protocol: string;
  level: Level;
  what: string;
  verified?: string;
};

const CNC_ROWS: Row[] = [
  {
    printers: "CNC con Grbl: Genmitsu 3018 e simili, Sainsmart, CNC hobbistiche cinesi",
    protocol: "G-code Grbl, USB seriale",
    level: "gcode",
    what: "Percorsi utensile e G-code Grbl. Invio via USB seriale di base (con prova a vuoto) oppure con Candle / Universal G-code Sender / chiavetta.",
    verified: "G-code verificato nei test; invio non ancora provato su macchina reale",
  },
  {
    printers: "Makera Z1 Pro / Carvera",
    protocol: "G-code Smoothieware (post-processor Makera)",
    level: "gcode",
    what: "G-code nel formato Makera. Invio consigliato con Makera Controller (Wi-Fi) o chiavetta; USB seriale di base.",
    verified: "invio non ancora provato su macchina reale",
  },
  {
    printers: "FluidNC, grblHAL (Wi-Fi/rete)",
    protocol: "G-code Grbl",
    level: "handoff",
    what: "G-code compatibile; il collegamento di rete diretto non c'è ancora (da aggiungere).",
  },
];

const LASER_ROWS: Row[] = [
  {
    printers: "Laser a diodo Grbl: Mecpow X5 Pro, Ortur, Sculpfun, Atomstack, Two Trees, Neje",
    protocol: "G-code Grbl laser (M3/M4 + S), USB seriale",
    level: "gcode",
    what: "Taglio e incisione con potenza e velocità dai profili materiale. Invio USB di base, oppure con LaserGRBL / LightBurn / scheda TF.",
    verified: "G-code verificato nei test; invio non ancora provato su macchina reale",
  },
  {
    printers: "Makera Z1 Pro modulo laser",
    protocol: "G-code laser Makera",
    level: "gcode",
    what: "G-code nel formato del modulo laser Makera; invio con Makera Controller o chiavetta.",
  },
  {
    printers: "xTool, Glowforge e laser con software proprietario",
    protocol: "nessuna interfaccia aperta (Glowforge: solo cloud)",
    level: "handoff",
    what: "Esporta SVG/DXF da FabCompass e aprili nel programma del produttore (xTool Creative Space, ecc.).",
  },
];

const ROWS: Row[] = [
  {
    printers: "Snapmaker U1, Qidi, Voron, RatRig, Sovol SV08, Elegoo Neptune 4, Creality K1/K2 (con root)",
    protocol: "Klipper / Moonraker",
    level: "full",
    what: "Invio, avvio, pausa, stato, fotocamere; U1: scelta delle testine e fotocamera interna.",
    verified: "verificato su Snapmaker U1",
  },
  {
    printers: "Bambu Lab A1, A1 mini, P1S, P1P, X1C, H2D",
    protocol: "Bambu LAN (modalità solo LAN + sviluppatore)",
    level: "full",
    what: "Invio, avvio con scelta bobine AMS, pausa, stato, fotocamera. Il cloud Bambu non è usato.",
    verified: "verificato su A1 mini",
  },
  {
    printers: "Prusa MK4/MK4S, Core One, XL, Mini, MK3.9",
    protocol: "PrusaLink (API ufficiale)",
    level: "full",
    what: "Invio (sulla chiavetta USB della stampante), avvio, pausa, stato, fotocamera se collegata.",
  },
  {
    printers: "Qualsiasi stampante collegata a OctoPrint",
    protocol: "OctoPrint (API REST)",
    level: "full",
    what: "Invio, avvio, pausa, stato, webcam.",
  },
  {
    printers: "Anycubic Kobra 3, Kobra 3 Max, Kobra 3 V2, Kobra S1, S1 Max, Kobra 2 Pro",
    protocol: "Moonraker tramite firmware open Rinkhals",
    level: "addon",
    what: "Come Klipper dopo aver installato Rinkhals (progetto della community). Di serie: solo preparazione del file.",
  },
  {
    printers: "Anycubic Kobra X",
    protocol: "Anycubic LAN (Modalità LAN accesa sul display)",
    level: "full",
    what: "Invio, avvio con scelta dello slot, pausa, stato, luce e fotocamera, senza plugin e senza cloud. Il file si prepara con Anycubic Slicer Next, che deve essere installato.",
    verified: "provato su una Kobra X vera: invio, avvio, pausa, ripresa e telecamera",
  },
  {
    printers: "Altre Anycubic di serie",
    protocol: "nessuna interfaccia per altri programmi",
    level: "handoff",
    what: "File affettato con il profilo ufficiale (Anycubic Slicer Next) e aperto nello slicer Anycubic per l'invio in LAN, oppure salvato per la chiavetta USB.",
  },
  {
    printers: "Tutte le altre stampanti FDM",
    protocol: "—",
    level: "handoff",
    what: "G-code da scaricare e copiare su chiavetta/scheda SD.",
  },
];

export default function CompatibilityPage() {
  const { t } = useTranslation();
  const [mine, setMine] = useState<ConnectionInfo[] | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .listConnections()
      .then(({ connections }) => !cancelled && setMine(connections))
      .catch(() => !cancelled && setMine([]));
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <section className="page">
      <header className="page-head">
        <div>
          <div className="overline">{t("Sistema")}</div>
          <h1>{t("Compatibilità macchine")}</h1>
          <p className="sub">
            {t("FabCompass prepara il file (slicing) per qualsiasi stampante FDM. Quanto può fare dopo — inviare, avviare, seguire la stampa — dipende da cosa permette la stampante: usiamo solo interfacce ufficiali o aperte, senza aggirare le protezioni dei produttori.")}
          </p>
        </div>
      </header>

      {mine && mine.length > 0 && (
        <div className="panel">
          <h3>{t("Le tue macchine")}</h3>
          <div className="compat-mine">
            {mine.map((c) => (
              <div key={c.machine_id} className="compat-mine-row">
                <strong>{c.name}</strong>
                {c.configured ? (
                  <span className="badge badge-ok">{t("collegata")}</span>
                ) : (
                  <span className="badge badge-muted">{t("non collegata")}</span>
                )}
                {c.detail && <span className="muted">— {c.detail}</span>}
              </div>
            ))}
          </div>
          <Link to="/profiles">{t("Configura le connessioni in Profili → Connessioni")}</Link>
        </div>
      )}

      <h2 className="compat-h2 compat-h2-fdm">{t("Stampa 3D (FDM)")}</h2>
      <div className="panel">
        <table className="compat-table">
          <thead>
            <tr>
              <th>{t("Stampanti")}</th>
              <th>{t("Collegamento")}</th>
              <th>{t("Livello")}</th>
              <th>{t("Cosa puoi fare da FabCompass")}</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map((r) => (
              <tr key={r.printers}>
                <td>{t(r.printers)}</td>
                <td>{t(r.protocol)}</td>
                <td>
                  <span className={`badge ${LEVEL[r.level].cls}`}>{t(LEVEL[r.level].label)}</span>
                </td>
                <td>
                  {t(r.what)}
                  {r.verified && <div className="muted">✔ {t(r.verified)}</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2 className="compat-h2 compat-h2-cnc">{t("CNC")}</h2>
      <CompatTable rows={CNC_ROWS} first={t("Macchine")} />

      <h2 className="compat-h2 compat-h2-laser">{t("Laser")}</h2>
      <CompatTable rows={LASER_ROWS} first={t("Macchine")} />

      <div className="panel">
        <h3>{t("Perché alcune stampanti sono limitate?")}</h3>
        <p>
          {t("Alcuni produttori permettono di comandare la stampante solo dal loro programma o dal loro cloud. Esistono metodi non ufficiali che si spacciano per il programma del produttore usando chiavi estratte: FabCompass non li usa, perché aggirano le protezioni e possono smettere di funzionare a ogni aggiornamento. Dove esiste un firmware aperto installabile dall'utente (es. Rinkhals per Anycubic) lo indichiamo.")}
        </p>
        <p className="muted">
          {t("Hai una stampante con un'interfaccia aperta non ancora supportata? I collegamenti sono moduli separati (engine/app/services/connections): contributi benvenuti.")}
        </p>
      </div>
    </section>
  );
}

function CompatTable({ rows, first }: { rows: Row[]; first: string }) {
  const { t } = useTranslation();
  return (
    <div className="panel">
      <table className="compat-table">
        <thead>
          <tr>
            <th>{first}</th>
            <th>{t("Collegamento")}</th>
            <th>{t("Livello")}</th>
            <th>{t("Cosa puoi fare da FabCompass")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.printers}>
              <td>{t(r.printers)}</td>
              <td>{t(r.protocol)}</td>
              <td>
                <span className={`badge ${LEVEL[r.level].cls}`}>{t(LEVEL[r.level].label)}</span>
              </td>
              <td>
                {t(r.what)}
                {r.verified && <div className="muted">{t(r.verified)}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}