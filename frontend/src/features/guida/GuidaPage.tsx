import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import type {
  ConnectionInfo,
  MachineProfile,
  PrinterStatus,
  SupportType,
  SupportsMode,
} from "../../types";
import SupportsToggle from "../../components/SupportsToggle";
import ConnectionBadge from "../connections/ConnectionBadge";
import ConnectionsPanel from "../connections/ConnectionsPanel";

// Wizard onboarding (wave 6-3): 5 step dall'avvio della macchina
// all'invio. Solo riuso di componenti esistenti (ConnectionsPanel,
// ConnectionBadge, SupportsToggle) e endpoint API esistenti; la sola
// logica nuova e' lo stato step + il poll dello stato live (step 2),
// stesso pattern di ConnectionsPanel (intervallo 5 s, pulizia
// allo unmount, StrictMode-safe).

const STATUS_POLL_MS = 5000;

const STEPS: { id: number; label: string }[] = [
  { id: 1, label: "Macchina" },
  { id: 2, label: "Connessione" },
  { id: 3, label: "Modello" },
  { id: 4, label: "Preparazione" },
  { id: 5, label: "Invio" },
];

// Nota breve per la colonna laterale di ogni step.
const STEP_TIPS: Record<number, string> = {
  1: "Le macchine sono profili gia' inclusi in OrcaForge: qui non serve fare nulla. La prima azione vera e' nel passo 2.",
  2: "Pallino verde = stampante online. E' normale che resti grigio mentre provi, se la stampante e' spenta o l'IP e' sbagliato.",
  3: "File preferito per FDM: .3mf (contiene gia' le impostazioni di stampa). .stl/.obj/.ply funzionano, ma usano il profilo della macchina.",
  4: "Il toggle qui sotto e' una demo: non incide su alcun job. La scelta vera si fa alla creazione del job in FDM, Cerca o Importa.",
  5: "Nella scheda job il pannello 'Invio alla macchina' e' dry run di default: puoi provare l'invio senza coinvolgere la stampante.",
};

// "Da dove inizio?" (2026-11-01): un percorso per processo, scritto per
// chi e' pratico di un processo ma non degli altri.
const START_PATHS: {
  to: string;
  title: string;
  what: string;
  points: string[];
  cta: string;
}[] = [
  {
    to: "/cnc",
    title: "Fresare con la CNC",
    what: "Ricavare un pezzo da una lastra di legno, MDF o plexiglass.",
    points: [
      "Serve un disegno 2D (DXF o SVG in millimetri).",
      "Il materiale va fissato al piano; lo zero (X, Y e Z) lo imposti tu.",
      "La fresa scende a passate: profondità e velocità te le proponiamo noi.",
    ],
    cta: "Vai alla CNC",
  },
  {
    to: "/laser",
    title: "Incidere o tagliare al laser",
    what: "Scritte e decori, oppure tagliare forme sottili.",
    points: [
      "Serve un disegno 2D (DXF o SVG in millimetri).",
      "Potenza e velocità decidono se incidi o tagli: si parte da valori prudenti.",
      "Occhiali specifici, aspirazione e mai incustodito. Niente PVC.",
    ],
    cta: "Vai al laser",
  },
  {
    to: "/fdm",
    title: "Stampare in 3D",
    what: "Costruire un oggetto strato per strato con il filamento.",
    points: [
      "Serve un modello 3D (.3mf o .stl): lo trovi anche in Cerca.",
      "La stampante si azzera da sola; tu scegli solo se servono i supporti.",
      "Piatto pulito e occhio al primo strato.",
    ],
    cta: "Vai alla stampa 3D",
  },
];

export default function GuidaPage() {
  const [step, setStep] = useState(1);
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [connections, setConnections] = useState<ConnectionInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  // Guardia unmount: blocca gli update di stato dopo l'abbandono
  // della pagina (StrictMode-safe).
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // Step 1 (lista macchine) e step 2 (macchine configurate) hanno
  // bisogno di entrambe le liste: caricamento unico con guardie.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [m, c] = await Promise.all([api.machines(), api.listConnections()]);
        if (cancelled || !alive.current) return;
        setMachines(m);
        setConnections(c.connections);
        setError("");
      } catch (e) {
        if (cancelled || !alive.current) return;
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled && alive.current) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Macchine FDM (la guida e' per le stampanti FDM) unite alle
  // connessioni per machine_id; chi non ha un'entrata compare
  // "non configurata" (tipo "none").
  const connById = new Map(connections.map((c) => [c.machine_id, c]));
  const fdmMachines = machines.filter((m) => m.process === "fdm");
  const rows = fdmMachines.map((m) => ({
    machine: m,
    conn: connById.get(m.id) ?? null,
  }));
  const configured = connections.filter((c) => c.configured);

  function go(delta: number) {
    setStep((s) => Math.min(STEPS.length, Math.max(1, s + delta)));
  }

  return (
    <section className="page">
      <h1>Guida</h1>
      <p className="muted">
        Da dove inizio? Scegli cosa vuoi fare: ogni pagina ti accompagna passo passo, con i
        valori consigliati già compilati e una checklist di sicurezza prima di partire.
      </p>
      <div className="guided-paths">
        {START_PATHS.map((p) => (
          <div key={p.to} className="panel guided-path">
            <h3>{p.title}</h3>
            <div className="muted">{p.what}</div>
            <ul>
              {p.points.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
            <Link to={p.to} className="guided-go">
              {p.cta} →
            </Link>
          </div>
        ))}
      </div>

      <div className="panel guided-step">
        <h3>Prima volta? Parti dall'Accademia</h3>
        <div className="muted">
          Piccoli progetti di prova (un quadrato da fresare, un cerchio da incidere, un cubo da
          stampare…) con spiegazioni, quiz e punti: impari le basi di ogni macchina un passo alla
          volta.
        </div>
        <Link to="/accademia" className="guided-go">
          Vai all'Accademia →
        </Link>
        <div className="muted">
          Non sai quale materiale usare? La guida{" "}
          <Link to="/materiali">Materiali</Link> spiega cosa realizzare con legni, plastiche,
          metalli, basette PCB e filamenti, e come lavorarli.
        </div>
      </div>

      <div className="panel">
        <h3>Vuoi scaricare progetti già pronti?</h3>
        <div className="muted">
          In <Link to="/cerca">Cerca</Link> trovi modelli e disegni da Thingiverse, MakerOnline,
          Snapmaker Space e SVGRepo. Per scaricarli direttamente dall'app alcuni portali chiedono
          una chiave personale gratuita: in <Link to="/account">Account portali</Link> ti
          spieghiamo passo passo come ottenerla (5 minuti).
        </div>
      </div>

      <h2>Primo collegamento di una stampante 3D</h2>
      <p className="muted">
        Percorso in 5 step, dall'avvio della macchina all'invio. Muoviti con la barra in alto o
        con Indietro/Avanti.
      </p>

      {/* --------- BARRA STEP + PROGRESS + INDIETRO/AVANTI --------- */}
      <div className="panel guida-top">
        <div
          className="seg guida-steps"
          role="group"
          aria-label="Step della guida"
        >
          {STEPS.map((s) => (
            <button
              key={s.id}
              type="button"
              className={`seg-btn${step === s.id ? " seg-btn-on" : ""}`}
              onClick={() => setStep(s.id)}
            >
              {s.id}. {s.label}
            </button>
          ))}
        </div>
        <div className="guida-progress" aria-hidden="true">
          <div
            className="guida-progress-bar"
            style={{ width: `${(step / STEPS.length) * 100}%` }}
          />
        </div>
        <div className="guida-nav">
          <button
            className="mini"
            onClick={() => go(-1)}
            disabled={step === 1}
          >
            Indietro
          </button>
          <span className="guida-step-count">
            Passo {step} di {STEPS.length}
          </span>
          <button onClick={() => go(1)} disabled={step === STEPS.length}>
            Avanti
          </button>
        </div>
      </div>

      {/* --------- STEP (sinistra) + NOTA (destra) --------- */}
      <div className="guida-layout">
        <div className="guida-main">
          {step === 1 && (
            <div className="panel">
              <h2>1. Macchina</h2>
              <p className="muted">
                Una macchina e' il profilo di una stampante reale: dice a
                OrcaForge che bed ha e come preparare i file per lei. I profili
                FDM sono gia' inclusi; il badge mostra se la macchina e'
                "Configurata" (ha i dettagli di comunicazione) o "Non
                configurata" (si aggiungono al passo 2).
              </p>
              {error && <div className="error">{error}</div>}
              {loading && !error && (
                <div className="muted">Caricamento macchine…</div>
              )}
              {!loading && !error && rows.length === 0 && (
                <div className="muted">Nessuna macchina FDM nei profili.</div>
              )}
              {!loading && !error && rows.length > 0 && (
                <ul className="guida-machines">
                  {rows.map(({ machine, conn }) => (
                    <li key={machine.id}>
                      <strong>{machine.name}</strong>
                      <span className="muted">
                        bed {machine.bed.x}×{machine.bed.y}×{machine.bed.z} mm
                      </span>
                      <span className="badge">{conn?.type ?? "none"}</span>
                      {conn?.configured ? (
                        <span className="badge badge-ok">Configurata</span>
                      ) : (
                        <span className="badge badge-muted">
                          Non configurata
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {step === 2 && (
            <>
              <div className="panel">
                <h2>2. Connessione</h2>
                <p className="muted">
                  Segui le istruzioni passo-passo nel modulo: scegli il
                  tipo di connessione, inserisci l'IP della stampante (e
                  UUID/codice di accesso, se richiesti), premi
                  "Prova connessione" per verificare e poi "Salva". Quando
                  la connessione funziona, il pallino di stato diventa
                  verde = online. Se resta grigio, controlla l'IP e che la
                  stampante sia accesa. In seguito le impostazioni si
                  possono modificare col pulsante "Modifica".
                </p>
              </div>
              <ConnectionsPanel />
              {configured.length > 0 && (
                <div className="panel">
                  <h3>Stato live (macchine configurate)</h3>
                  {configured.map((c) => (
                    <LivePrinterBadge
                      key={c.machine_id}
                      machineId={c.machine_id}
                      name={c.name}
                    />
                  ))}
                </div>
              )}
            </>
          )}

          {step === 3 && (
            <div className="panel">
              <h2>3. Modello</h2>
              <p className="muted">
                Il programma ha bisogno di un file da stampare. I file si
                trovano nei cataloghi online ("Cerca un modello") o sul tuo
                computer ("Importa un progetto"). Per FDM il formato preferito
                e' .3mf (contiene gia' le impostazioni di stampa); gli altri
                formati (.stl, .obj, .ply) usano il profilo della macchina.
              </p>
              <div className="guida-links">
                <Link to="/cerca" className="guida-link">
                  Cerca un modello →
                </Link>
                <Link to="/importa" className="guida-link">
                  Importa un progetto →
                </Link>
              </div>
            </div>
          )}

          {step === 4 && (
            <div className="panel">
              <h2>4. Preparazione</h2>
              <p className="muted">
                I supporti sono strutture temporanee che il programma aggiunge
                sotto i punti che sporgono, affinche' non stampino a vuoto.
                OFF = nessun supporto (pezzi semplici), ON = genera sempre i
                supporti, AUTO = affida la scelta al profilo della stampante.
                Con ON scegli tra "Normali" (griglia compatta) e "Ad albero"
                (piu' sottili, piu' facili da rimuovere).
              </p>
              <SupportsDemo />
            </div>
          )}

          {step === 5 && (
            <div className="panel">
              <h2>5. Invio</h2>
              <p className="muted">
                L'invio passa il G-code gia' pronto alla macchina. Il "dry
                run" e' un invio simulato: conta le righe del G-code senza
                trasmettere nulla e senza coinvolgere la macchina, quindi e'
                sicuro provarlo. Nella scheda job (da Cerca o Importa) il
                pannello "Invio alla macchina" e' dry run di default; se la
                porta USB e' configurata e' possibile anche l'invio reale.
              </p>
              <div className="guida-links">
                <Link to="/cerca" className="guida-link">
                  Vai a Cerca
                </Link>
                <Link to="/importa" className="guida-link">
                  Vai a Importa
                </Link>
              </div>
            </div>
          )}
        </div>

        <aside className="guida-side">
          <div className="panel">
            <h3>Nota</h3>
            <p className="muted">{STEP_TIPS[step]}</p>
          </div>
        </aside>
      </div>
    </section>
  );
}

// Demo supporti (step 4): stato locale, valore default "auto",
// showTree per vedere anche la scelta del tipo. Non incide su alcun
// job: la scelta vera avviene alla creazione (FDM/Cerca/Importa).
function SupportsDemo() {
  const [value, setValue] = useState<SupportsMode>("auto");
  const [supportType, setSupportType] = useState<SupportType>("normal");
  return (
    <>
      <SupportsToggle
        value={value}
        onChange={setValue}
        showTree
        supportType={supportType}
        onSupportTypeChange={setSupportType}
      />
      <div className="guida-demo-note">
        Solo demo: questo toggle e' locale a questa pagina e non influenza
        alcun job. Il reale slice e la scelta dei supporti avvengono in FDM,
        Importa o Cerca, alla creazione del job.
      </div>
    </>
  );
}

// Stato live di una macchina configurata (step 2): poll
// /api/printers/{id}/status ogni ~5 s (stesso pattern di
// ConnectionsPanel) + ConnectionBadge. L'intervallo viene pulito
// allo unmount (cambio step o uscita dalla pagina).
function LivePrinterBadge({
  machineId,
  name,
}: {
  machineId: string;
  name: string;
}) {
  const [status, setStatus] = useState<PrinterStatus | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const load = useCallback(async () => {
    try {
      const s = await api.printerStatus(machineId);
      if (alive.current) setStatus(s);
    } catch {
      /* engine spento o macchina offline: la badge resta "—" */
    }
  }, [machineId]);
  useEffect(() => {
    void load();
    const id = window.setInterval(() => void load(), STATUS_POLL_MS);
    return () => window.clearInterval(id);
  }, [load]);
  return (
    <div className="guida-live-row">
      <strong>{name}</strong>
      <ConnectionBadge status={status} />
    </div>
  );
}