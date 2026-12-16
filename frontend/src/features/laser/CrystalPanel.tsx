import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type CrystalParams, type CrystalPreview } from "../../api/client";
import type { MachineProfile } from "../../types";
import GalvoPanel from "./GalvoPanel";

// Foto dentro un blocco di cristallo K9 (2026-12-06, richiesta dell'utente:
// incidere foto nei cristalli con i laser UV/verdi, senza aprire altri
// programmi). Engine: services/laser/crystal.py (puntini) e
// services/laser/galvo (scheda JCZ via USB). Monport UV (scheda BSL,
// 2026-12-16): solo il file dei puntini.

const BLOCKS: { id: string; label: string; size: [number, number, number] }[] = [
  { id: "50x80x50", label: "50 × 80 × 50 mm (ritratto)", size: [50, 80, 50] },
  { id: "60x60x60", label: "60 × 60 × 60 mm (cubo)", size: [60, 60, 60] },
  { id: "80x50x50", label: "80 × 50 × 50 mm (orizzontale)", size: [80, 50, 50] },
  { id: "100x60x60", label: "100 × 60 × 60 mm (grande)", size: [100, 60, 60] },
];

export default function CrystalPanel() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [machineId, setMachineId] = useState("");
  const [photo, setPhoto] = useState("");
  const [photoName, setPhotoName] = useState("");
  const [blockId, setBlockId] = useState("50x80x50");
  const [custom, setCustom] = useState<[string, string, string]>(["50", "80", "50"]);
  const [mode, setMode] = useState<"2d" | "3d">("2d");
  const [layers, setLayers] = useState(1);
  const [relief, setRelief] = useState("12");
  const [pitch, setPitch] = useState(0.1);
  const [subject, setSubject] = useState(true);
  const [preview, setPreview] = useState<CrystalPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .machines()
      .then((m) => {
        const galvo = m.filter((x) => x.process === "laser" && x.gcode_dialect.endsWith("_galvo"));
        setMachines(galvo);
        setMachineId((cur) => cur || galvo[0]?.id || "");
      })
      .catch(() => setError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const machine = machines.find((m) => m.id === machineId);
  // scheda JCZ: FabCompass la comanda; BSL (Monport): solo il file
  const direct = machine?.gcode_dialect === "jcz_galvo";

  const block = useMemo<number[]>(() => {
    if (blockId !== "altro") return BLOCKS.find((b) => b.id === blockId)!.size;
    return custom.map((v) => Number(v.replace(",", ".")));
  }, [blockId, custom]);

  const params: CrystalParams | null = photo
    ? {
        photo_b64: photo,
        machine_id: machineId || null,
        block,
        mode,
        pitch,
        layers: mode === "2d" ? layers : 1,
        layer_gap: 0.3,
        relief: Number(relief.replace(",", ".")) || 12,
        subject,
      }
    : null;

  // ogni modifica invalida l'anteprima: si rifà con il pulsante
  useEffect(() => setPreview(null), [photo, blockId, custom, mode, layers, relief, pitch, subject, machineId]);

  function onFile(f: File | undefined) {
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      setPhoto(String(reader.result));
      setPhotoName(f.name);
    };
    reader.readAsDataURL(f);
  }

  async function makePreview() {
    if (!params) return;
    setBusy(true);
    setError("");
    try {
      setPreview(await api.crystalPreview(params));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function downloadPly() {
    if (!params) return;
    try {
      const blob = await api.crystalPly(params);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "orcaforge_cristallo.ply";
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  const s = preview?.summary;

  return (
    <div className="crystal">
      <details className="panel guided-intro">
        <summary>{t("Come funziona l'incisione dentro il cristallo")}</summary>
        <ul>
          <li>{t("Il raggio attraversa il vetro senza segnarlo e solo nel punto di fuoco crea un puntino bianco di circa 0,1 mm. La foto è fatta di migliaia di puntini: chiaro = tanti puntini, scuro = nessuno.")}</li>
          <li>{t("Servono un laser verde (532 nm) o UV (355 nm) a impulsi brevi. I laser a fibra o MOPA (1064 nm), i diodi blu e i CO2 non incidono dentro: segnano o crepano la superficie.")}</li>
          <li>{t("Il blocco si guarda dalla faccia grande, su una base a LED: le foto con il soggetto chiaro e lo sfondo scuro o tolto vengono meglio.")}</li>
          <li>{t("Foto piatta: la foto su un solo piano (o pochi), si fa anche mettendo a fuoco a mano. Rilievo 3D: ogni puntino alla sua profondità, stimata dall'IA; serve l'asse Z motorizzato.")}</li>
        </ul>
      </details>

      <div className="panel guided-step">
        <h3>
          <span className="guided-n">1</span> {t("La foto")}
        </h3>
        <input type="file" accept="image/png,image/jpeg" onChange={(e) => onFile(e.target.files?.[0])} />
        {photoName && <div className="muted small">{photoName}</div>}
        <label className="check">
          <input type="checkbox" checked={subject} onChange={(e) => setSubject(e.target.checked)} />{" "}
          {t("Solo il soggetto: lo sfondo resta trasparente (consigliato)")}
        </label>
      </div>

      <div className="panel guided-step">
        <h3>
          <span className="guided-n">2</span> {t("Il blocco e il tipo di incisione")}
        </h3>
        <label>
          {t("Blocco di cristallo")}
          <select value={blockId} onChange={(e) => setBlockId(e.target.value)}>
            {BLOCKS.map((b) => (
              <option key={b.id} value={b.id}>
                {t(b.label)}
              </option>
            ))}
            <option value="altro">{t("Altre misure…")}</option>
          </select>
        </label>
        {blockId === "altro" && (
          <div className="row">
            {[t("Larghezza (mm)"), t("Altezza (mm)"), t("Spessore (mm)")].map((lab, i) => (
              <label key={i}>
                {lab}
                <input
                  value={custom[i]}
                  inputMode="decimal"
                  onChange={(e) => setCustom((c) => c.map((v, j) => (j === i ? e.target.value : v)) as [string, string, string])}
                />
              </label>
            ))}
          </div>
        )}
        <div className="muted small">{t("Larghezza e altezza sono la faccia da cui guardi; lo spessore è la profondità.")}</div>
        <label className="check">
          <input type="radio" checked={mode === "2d"} onChange={() => setMode("2d")} /> {t("Foto piatta")}
        </label>
        <label className="check">
          <input type="radio" checked={mode === "3d"} onChange={() => setMode("3d")} /> {t("Rilievo 3D (profondità stimata dall'IA)")}
        </label>
        {mode === "2d" ? (
          <label>
            {t("Piani della foto")}
            <select value={layers} onChange={(e) => setLayers(Number(e.target.value))}>
              <option value={1}>{t("1 piano (si mette a fuoco a mano)")}</option>
              <option value={2}>{t("2 piani (più luminosa, serve l'asse Z motorizzato)")}</option>
              <option value={3}>{t("3 piani (ancora più luminosa, serve l'asse Z motorizzato)")}</option>
            </select>
          </label>
        ) : (
          <label>
            {t("Profondità del rilievo (mm)")}
            <input value={relief} inputMode="decimal" onChange={(e) => setRelief(e.target.value)} />
          </label>
        )}
        <label>
          {t("Distanza fra i puntini")}
          <select value={pitch} onChange={(e) => setPitch(Number(e.target.value))}>
            <option value={0.08}>{t("0,08 mm: dettaglio massimo, più lento")}</option>
            <option value={0.1}>{t("0,1 mm: consigliata")}</option>
            <option value={0.15}>{t("0,15 mm: più veloce, meno dettagli")}</option>
          </select>
        </label>
        <div className="muted small">{t("Mai sotto 0,08 mm e mai a meno di 3 mm dalle facce: i puntini troppo vicini si uniscono in crepe e il blocco si può scheggiare. FabCompass lo controlla da solo.")}</div>
        <label>
          {t("Laser")}
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            {machines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <button className="btn btn-primary" disabled={!params || busy} onClick={() => void makePreview()}>
          {busy ? t("Preparo i puntini…") : t("Anteprima")}
        </button>
        {!photo && <span className="muted"> {t("Carica prima una foto.")}</span>}
        {error && <div className="status-err">{error}</div>}
      </div>

      {preview && s && (
        <div className="panel guided-step">
          <h3>
            <span className="guided-n">3</span> {t("Come verrà")}
          </h3>
          <div className="crystal-previews">
            <figure>
              <img src={`data:image/png;base64,${preview.front_png_b64}`} alt={t("Vista di fronte")} />
              <figcaption className="muted small">{t("Di fronte, sulla base a LED")}</figcaption>
            </figure>
            <figure>
              <img src={`data:image/png;base64,${preview.side_png_b64}`} alt={t("Vista di fianco")} />
              <figcaption className="muted small">{t("Di fianco: la profondità")}</figcaption>
            </figure>
          </div>
          <div>
            {t("{{n}} puntini su {{l}} piani · circa {{m}} minuti di incisione", {
              n: s.points.toLocaleString(),
              l: s.layers,
              m: Math.max(1, Math.round(s.minutes)),
            })}
          </div>
          {preview.manual_focus_mm !== undefined && (
            <div className="muted small">
              {t("Messa a fuoco a mano: metti a fuoco sulla faccia superiore del blocco, poi abbassa la lente (o alza il piano) di {{mm}} mm. Nel vetro il fuoco scende di più che in aria: il calcolo tiene conto dell'indice del K9 (1,52).", {
                mm: preview.manual_focus_mm.toLocaleString(undefined, { maximumFractionDigits: 2 }),
              })}
            </div>
          )}
          {s.notes.map((n, i) => (
            <div key={i} className="muted small">
              {t(n)}
            </div>
          ))}
          {preview.laser && !preview.laser.inside_ok && (
            <div className="error small">
              {t("Questo laser non incide dentro il cristallo: servono un laser verde (532 nm) o UV (355 nm). Puoi comunque salvare il file dei puntini per una macchina adatta.")}
            </div>
          )}
          <button className="btn btn-secondary" onClick={() => void downloadPly()}>
            {t("Salva i puntini (.ply)")}
          </button>
          <div className="muted small">{t("Il file .ply si apre nei programmi delle macchine per cristalli che non si collegano a FabCompass.")}</div>
        </div>
      )}

      {machine && !direct && (
        <div className="panel guided-step">
          <div className="status-warn">
            {t("{{m}} ha una scheda che FabCompass non comanda direttamente: salva i puntini (.ply) e aprili nel programma della macchina. Per una foto piana nel vetro puoi anche caricare la foto nel programma della macchina con l'incisione interna 2D.", { m: machine.name })}
          </div>
        </div>
      )}

      {machineId && direct && (
        <GalvoPanel
          machineId={machineId}
          bounds={s && s.x && s.y ? { x0: s.x[0], y0: s.y[0], x1: s.x[1], y1: s.y[1] } : null}
          params={params}
          canEngrave={!!preview && !(preview.blocked && preview.blocked.length > 0)}
          blocked={preview?.blocked ?? []}
        />
      )}
    </div>
  );
}
