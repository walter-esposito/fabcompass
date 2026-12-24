import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type CatalogVariant, type MachineCatalog } from "../../api/client";
import type { MachineProfile } from "../../types";
import NetworkScan from "../connections/NetworkScan";

// "Aggiungi la tua macchina" (2026-11-21): stampanti 3D dal catalogo dei
// profili ufficiali inclusi in OrcaSlicer (marca -> modello -> ugello),
// laser e CNC Grbl con le misure scritte a mano. Niente JSON da scrivere.

type Kind = "fdm" | "laser" | "cnc";
const MAX_RESULTS = 40;

const CONN_LABEL: Record<string, string> = {
  moonraker: "Moonraker (Klipper)",
  prusalink: "PrusaLink",
  octoprint: "OctoPrint",
  bambu_lan: "Bambu LAN",
  anycubic_lan: "Anycubic LAN",
};

function compact(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]/g, "");
}

interface Row {
  vendor: string;
  vendorName: string;
  model: string;
  variants: CatalogVariant[];
  key: string;
}

export default function AddMachine({
  onAdded,
  fixedKind,
}: {
  onAdded: (m: MachineProfile) => void;
  // procedura guidata di Profili: tipo già scelto, niente titolo né selettore
  fixedKind?: Kind;
}) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<Kind>(fixedKind ?? "fdm");
  const [done, setDone] = useState<MachineProfile | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const { hash, search } = useLocation();
  // dalla ricerca in rete: "?catalogo=Bambu Lab P1S" apre il catalogo già filtrato
  const fromNet = new URLSearchParams(search).get("catalogo") ?? "";
  useEffect(() => {
    if (fromNet) {
      setKind("fdm");
      setDone(null);
    }
  }, [fromNet]);
  useEffect(() => {
    if (hash === "#aggiungi") ref.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [hash, search]);

  return (
    <div className={fixedKind ? "add-machine" : "panel add-machine"} id="aggiungi" ref={ref}>
      {!fixedKind && <h2>{t("Aggiungi la tua macchina")}</h2>}
      {!fixedKind && <p className="muted">
        {t("La tua macchina non è nell'elenco? Aggiungila qui: per le stampanti 3D basta cercarla, per laser e CNC bastano le misure.")}
      </p>}
      {!fixedKind && <div className="seg" role="group" aria-label={t("Tipo di macchina")}>
        {(
          [
            ["fdm", "Stampante 3D"],
            ["laser", "Laser"],
            ["cnc", "CNC"],
          ] as const
        ).map(([k, label]) => (
          <button
            key={k}
            type="button"
            className={kind === k ? "active" : ""}
            onClick={() => {
              setKind(k);
              setDone(null);
            }}
          >
            {t(label)}
          </button>
        ))}
      </div>}

      {done ? (
        <Added machine={done} onMore={() => setDone(null)} />
      ) : kind === "fdm" ? (
        <PrinterCatalog
          key={fromNet}
          initialQuery={fromNet}
          onAdded={(m) => {
            setDone(m);
            onAdded(m);
          }}
        />
      ) : (
        <ManualMachine
          key={kind}
          kind={kind}
          onAdded={(m) => {
            setDone(m);
            onAdded(m);
          }}
        />
      )}
    </div>
  );
}

function Added({ machine, onMore }: { machine: MachineProfile; onMore: () => void }) {
  const { t } = useTranslation();
  const suggested = (machine.connection as { suggested?: string })?.suggested;
  const to = machine.process === "fdm" ? "/fdm" : `/${machine.process}`;
  return (
    <div className="add-machine-done">
      <p className="status-ok">
        ✓ {t("Aggiunta: {{name}}. La trovi nella scelta della macchina.", { name: machine.name })}
      </p>
      <ol className="small">
        <li>{t("Apri la pagina della macchina e sceglila nell'elenco.")}</li>
        {suggested ? (
          <li>
            {t("Per mandarle i file dal PC, collegala più sotto in «Connessioni» scegliendo {{type}}. Senza collegamento puoi sempre scaricare il file e portarlo con la chiavetta.", {
              type: CONN_LABEL[suggested] ?? suggested,
            })}
          </li>
        ) : (
          <li>{t("Per mandarle i file: collegala con il cavo USB in «Connessioni», oppure scarica il file e portalo con la chiavetta o la scheda SD.")}</li>
        )}
        {suggested && (
          <li>
            {t("Se è già accesa e nella tua rete Wi-Fi, cercala qui sotto: FabCompass trova l'indirizzo da solo.")}
            <NetworkScan focus={machine.id} compact />
          </li>
        )}
        <li>{t("Fai per prima una prova piccola (un cubo o la prova del materiale) e guardala bene prima dei pezzi grandi.")}</li>
      </ol>
      <div className="conn-actions">
        <Link className="btn btn-primary" to={to}>
          {t("Vai alla macchina")} →
        </Link>
        <button type="button" className="btn btn-ghost" onClick={onMore}>
          {t("Aggiungine un'altra")}
        </button>
      </div>
    </div>
  );
}

function PrinterCatalog({
  onAdded,
  initialQuery = "",
}: {
  onAdded: (m: MachineProfile) => void;
  initialQuery?: string;
}) {
  const { t } = useTranslation();
  const [cat, setCat] = useState<MachineCatalog | null>(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState(initialQuery);
  const [brand, setBrand] = useState("");
  const [sel, setSel] = useState<{ row: Row; preset: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .machineCatalog()
      .then(setCat)
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, []);

  const rows = useMemo<Row[]>(() => {
    if (!cat) return [];
    return cat.vendors.flatMap((v) =>
      v.models.map((m) => ({
        vendor: v.vendor,
        vendorName: v.name,
        model: m.model,
        variants: m.variants,
        key: compact(`${v.name} ${v.vendor} ${m.model}`),
      })),
    );
  }, [cat]);

  const words = q.trim().split(/\s+/).map(compact).filter(Boolean);
  const found = rows.filter((r) => (!brand || r.vendor === brand) && words.every((w) => r.key.includes(w)));
  const filtering = words.length > 0 || !!brand;

  async function add() {
    if (!sel) return;
    setBusy(true);
    setErr("");
    try {
      const m = await api.addCatalogMachine(sel.row.vendor, sel.preset);
      onAdded(m);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (err && !cat) return <div className="status-err">{err}</div>;
  if (!cat) return <div className="muted">{t("Carico il catalogo delle stampanti…")}</div>;
  if (!cat.available)
    return (
      <div className="hint-warn">
        {t("Il catalogo viene dai profili di OrcaSlicer, che non trovo su questo PC: installa OrcaSlicer e riapri la pagina.")}
      </div>
    );

  const variant = sel?.row.variants.find((v) => v.preset === sel.preset);
  return (
    <div className="add-machine-catalog">
      <p className="muted small">
        {t("{{n}} stampanti di {{b}} marche, dai profili ufficiali dei produttori inclusi in OrcaSlicer: area di stampa, procedura di avvio, qualità e filamenti sono già giusti.", {
          n: cat.count ?? 0,
          b: cat.vendors.length,
        })}
      </p>
      <div className="add-machine-search">
        <label>
          {t("1. Cerca la tua stampante")}
          <input
            type="search"
            value={q}
            placeholder={t("Marca o modello: Ender 3, MK4, P1S, Neptune 4…")}
            onChange={(e) => {
              setQ(e.target.value);
              setSel(null);
            }}
          />
        </label>
        <label>
          {t("oppure scegli la marca")}
          <select
            value={brand}
            onChange={(e) => {
              setBrand(e.target.value);
              setSel(null);
            }}
          >
            <option value="">{t("Tutte le marche")}</option>
            {cat.vendors.map((v) => (
              <option key={v.vendor} value={v.vendor}>
                {v.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      {filtering && found.length === 0 && (
        <div className="hint-warn small">
          {t("Nessuna stampante trovata. Prova con meno parole (solo il modello, es. «K1» o «X1»). Se proprio non c'è, scegli la marca «Generica» con lo stesso firmware (Klipper o Marlin) e controlla l'area di stampa.")}
        </div>
      )}
      {filtering && found.length > 0 && (
        <ul className="add-machine-results">
          {found.slice(0, MAX_RESULTS).map((r) => {
            const def = r.variants.find((v) => Math.abs(v.nozzle - 0.4) < 1e-6) ?? r.variants[0];
            const active = sel?.row === r;
            return (
              <li key={`${r.vendor}/${r.model}`} className={active ? "active" : ""}>
                <button type="button" className="add-machine-pick" onClick={() => setSel({ row: r, preset: def.preset })}>
                  <strong>{r.model}</strong>
                  <span className="muted small">
                    {r.vendorName} · {def.bed.x}×{def.bed.y}×{def.bed.z} mm
                  </span>
                </button>
                {r.variants.every((v) => v.added) && <span className="badge badge-ok">{t("Già aggiunta")}</span>}
              </li>
            );
          })}
          {found.length > MAX_RESULTS && (
            <li className="muted small">{t("…e altre {{n}}: scrivi qualcosa in più per restringere.", { n: found.length - MAX_RESULTS })}</li>
          )}
        </ul>
      )}

      {sel && variant && (
        <div className="add-machine-detail">
          <h3>
            {sel.row.model} <span className="muted small">{sel.row.vendorName}</span>
          </h3>
          <div className="muted small">
            {t("Area di stampa {{x}} × {{y}} × {{z}} mm · firmware {{fw}}", {
              x: variant.bed.x,
              y: variant.bed.y,
              z: variant.bed.z,
              fw: variant.firmware,
            })}
          </div>
          {sel.row.variants.length > 1 && (
            <label>
              {t("2. Ugello montato")}
              <div className="seg" role="group">
                {sel.row.variants.map((v) => (
                  <button
                    key={v.preset}
                    type="button"
                    className={v.preset === sel.preset ? "active" : ""}
                    onClick={() => setSel({ row: sel.row, preset: v.preset })}
                  >
                    {v.nozzle} mm
                  </button>
                ))}
              </div>
              <span className="muted small">
                {t("Se non l'hai mai cambiato è quasi sempre 0.4 mm. Un ugello diverso vuol dire un'altra «macchina»: puoi aggiungerle tutte e due.")}
              </span>
            </label>
          )}
          {variant.multi_extruder && (
            <div className="hint-warn small">{t("Stampante a più testine: FabCompass la usa con i profili ufficiali, ma i progetti a più colori vanno controllati bene nell'anteprima.")}</div>
          )}
          <div className="conn-actions">
            {variant.added ? (
              <span className="badge badge-ok">{t("Già aggiunta")}</span>
            ) : (
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void add()}>
                {busy ? t("Aggiungo…") : t("Aggiungi questa stampante")}
              </button>
            )}
          </div>
          <p className="muted small">
            {t("Le stampanti incluse in FabCompass (Snapmaker U1, Bambu Lab A1 Mini, Anycubic Kobra) sono state provate davvero; quelle del catalogo usano gli stessi profili ufficiali di OrcaSlicer ma non le abbiamo provate una per una: fai una prova piccola la prima volta.")}
          </p>
        </div>
      )}
      {err && <div className="status-err small">{err}</div>}
    </div>
  );
}

function ManualMachine({ kind, onAdded }: { kind: "laser" | "cnc"; onAdded: (m: MachineProfile) => void }) {
  const { t } = useTranslation();
  const laser = kind === "laser";
  const [name, setName] = useState("");
  const [x, setX] = useState(laser ? 400 : 300);
  const [y, setY] = useState(laser ? 400 : 180);
  const [z, setZ] = useState(50);
  const [power, setPower] = useState(10);
  const [rpm, setRpm] = useState(10000);
  const [feed, setFeed] = useState(2000);
  const [sMax, setSMax] = useState(1000);
  const [speed, setSpeed] = useState(6000);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  async function add() {
    setBusy(true);
    setErr("");
    try {
      const body = laser
        ? { process: "laser", name, x, y, max_power_w: power, s_max: sMax, max_speed: speed }
        : { process: "cnc", name, x, y, z, max_rpm: rpm, max_feed: feed };
      onAdded(await api.addCustomMachine(body));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const num = (v: number, set: (n: number) => void, step = 1) => (
    <input type="number" value={v} step={step} onChange={(e) => set(Number(e.target.value))} />
  );

  return (
    <div className="add-machine-manual">
      <p className="muted small">
        {laser
          ? t("Va bene per i laser a diodo con firmware Grbl (Ortur, Sculpfun, Atomstack, Two Trees, Neje, xTool con Grbl…): usano tutti lo stesso G-code.")
          : t("Va bene per le CNC con firmware Grbl (3018, 4040, Sainsmart, MPCNC con Grbl…): usano tutte lo stesso G-code.")}
      </p>
      <div className="add-machine-grid">
        <label>
          {t("Nome")}
          <input value={name} placeholder={laser ? t("Es. Sculpfun S30") : t("Es. CNC 3018 del garage")} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          {t("Area di lavoro X (mm)")}
          {num(x, setX)}
        </label>
        <label>
          {t("Area di lavoro Y (mm)")}
          {num(y, setY)}
        </label>
        {!laser && (
          <label>
            {t("Corsa Z (mm)")}
            {num(z, setZ)}
          </label>
        )}
        {laser ? (
          <label>
            {t("Potenza ottica (W)")}
            {num(power, setPower, 0.5)}
            <span className="muted small">{t("Quella scritta sul modulo laser (es. 5, 10, 20 W), non la potenza elettrica «di classe» (es. 40 W).")}</span>
          </label>
        ) : (
          <label>
            {t("Giri massimi del mandrino (rpm)")}
            {num(rpm, setRpm, 100)}
            <span className="muted small">{t("Sul motore o nel manuale: il motore 775 delle 3018 fa circa 9000-10000 giri.")}</span>
          </label>
        )}
      </div>
      <details>
        <summary>{t("Impostazioni avanzate")}</summary>
        <div className="add-machine-grid">
          {laser ? (
            <>
              <label>
                {t("Potenza massima S ($30)")}
                {num(sMax, setSMax)}
                <span className="muted small">{t("Scrivi $$ nella console della macchina e leggi $30: di solito 1000. Se è sbagliato il laser lavora a una potenza diversa da quella scelta.")}</span>
              </label>
              <label>
                {t("Velocità massima (mm/min)")}
                {num(speed, setSpeed, 100)}
              </label>
            </>
          ) : (
            <label>
              {t("Avanzamento massimo (mm/min)")}
              {num(feed, setFeed, 100)}
              <span className="muted small">{t("Lo trovi con $110/$111 nella console: se non lo sai lascia 2000.")}</span>
            </label>
          )}
        </div>
      </details>
      <div className="conn-actions">
        <button type="button" className="btn btn-primary" disabled={busy || !name.trim()} onClick={() => void add()}>
          {busy ? t("Aggiungo…") : laser ? t("Aggiungi il laser") : t("Aggiungi la CNC")}
        </button>
        {!name.trim() && <span className="muted small">{t("Dai un nome alla macchina per aggiungerla.")}</span>}
      </div>
      {err && <div className="status-err small">{err}</div>}
    </div>
  );
}
