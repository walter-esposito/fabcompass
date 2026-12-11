import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type MetalCell,
  type MetalColor,
  type MetalGrid,
  type MetalGridResult,
  type MetalImageResult,
  type MetalMachine,
} from "../../api/client";
import MetalSend from "./MetalSend";

// Immagini a colori sul metallo con un laser a fibra MOPA (2026-12-11,
// richiesta dell'utente). Il colore e' un velo di ossido: dipende dalla
// macchina, dalla lente e dall'acciaio, quindi si parte da una griglia di
// prova e i colori ottenuti diventano la tavolozza della macchina.
// Engine: services/laser/metal_color.py, routes_metalcolor.py.
// Stesso giorno: anche i diodi potenti (ricottura dell'inox), la testa
// montata sulle macchine che la cambiano e l'invio diretto (MetalSend).

const num = (s: string) => Number(s.replace(",", "."));
// valori separati da punto e virgola o spazi (la virgola e' il decimale)
const list = (s: string) =>
  s
    .split(/[;\s]+/)
    .map((x) => x.trim().replace(/,$/, ""))
    .filter(Boolean)
    .map(num)
    .filter((x) => Number.isFinite(x));

function download(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

export default function MetalColorPanel() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MetalMachine[] | null>(null);
  const [headId, setHeadId] = useState("");
  const [materials, setMaterials] = useState<Record<string, string>>({});
  const [machineId, setMachineId] = useState("");
  const [grid, setGrid] = useState<MetalGrid | null>(null);
  const [rowsText, setRowsText] = useState("");
  const [colsText, setColsText] = useState("");
  const [gridRes, setGridRes] = useState<MetalGridResult | null>(null);
  const [colors, setColors] = useState<MetalColor[]>([]);
  const [cell, setCell] = useState<MetalCell | null>(null);
  const [newColor, setNewColor] = useState("#D4A017");
  const [newName, setNewName] = useState("");
  const [image, setImage] = useState("");
  const [imageName, setImageName] = useState("");
  const [width, setWidth] = useState("40");
  const [use, setUse] = useState<Record<string, boolean>>({});
  const [result, setResult] = useState<MetalImageResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .metalColorMachines()
      .then((r) => {
        setMachines(r.machines);
        setMaterials(r.materials);
        // di serie il primo laser che colora (il B4, se c'e')
        setMachineId((cur) => cur || (r.machines.find((m) => m.can_color) ?? r.machines[0])?.id || "");
      })
      .catch(() => setError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const machine = machines?.find((m) => m.id === machineId) ?? null;
  const head = machine?.heads.find((h) => h.id === headId) ?? null;
  const kind = head?.kind ?? null;
  const diode = kind === "diodo";

  useEffect(() => {
    // macchina nuova: la testa la sceglie l'utente se ce n'e' piu' d'una
    if (!machine) return;
    setHeadId(machine.heads.length === 1 ? machine.heads[0].id : "");
    setGrid(null);
    setColors([]);
    setGridRes(null);
    setResult(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [machineId, machines]);

  useEffect(() => {
    if (!machineId || !headId || !kind) return;
    api
      .metalColorPalette(machineId, headId)
      .then((p) => {
        setGrid(p.grid);
        setRowsText(p.grid.row_values.join("; "));
        setColsText(p.grid.col_values.join("; "));
        setColors(p.colors);
        setGridRes(null);
        setCell(null);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [machineId, headId, kind]);

  const curGrid: MetalGrid | null = grid ? { ...grid, row_values: list(rowsText), col_values: list(colsText) } : null;

  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError("");
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return undefined;
    } finally {
      setBusy(false);
    }
  }

  async function showGrid() {
    if (!curGrid) return;
    const r = await run(() => api.metalColorGrid(machineId, headId, curGrid));
    if (r) {
      setGridRes(r);
      setCell(null);
      // la griglia mostrata e' quella da ricordare per i colori
      void api.metalColorSave(machineId, headId, r.grid, colors).catch(() => undefined);
    }
  }

  async function saveColors(next: MetalColor[]) {
    setColors(next);
    const r = await run(() => api.metalColorSave(machineId, headId, gridRes?.grid ?? null, next));
    if (r) setColors(r.colors);
  }

  function addColor() {
    if (!cell) return;
    const name = newName.trim() || t("colore {{c}}", { c: cell.id });
    const { id, row: _r, col: _c, ...p } = cell;
    void saveColors([...colors, { name, color: newColor.toUpperCase(), cell: id, material: grid?.material, ...p }]);
    setNewName("");
    setCell(null);
  }

  const chosen = colors.filter((_, i) => use[`${i}`] !== false).slice(0, 12);

  function onFile(f: File | undefined) {
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      setImage(String(reader.result));
      setImageName(f.name);
      setResult(null);
    };
    reader.readAsDataURL(f);
  }

  const imgBody = () => ({ machine_id: machineId, head: headId, image_b64: image, width: num(width), colors: chosen });
  const unit = (c: { power: number; speed: number; freq: number; pulse: number; interval: number }) =>
    diode
      ? t("{{p}}% · {{s}} mm/s · righe {{i}} mm", { p: c.power, s: c.speed, i: c.interval })
      : t("{{p}}% · {{s}} mm/s · {{f}} kHz · {{n}} ns · righe {{i}} mm", { p: c.power, s: c.speed, f: c.freq, n: c.pulse, i: c.interval });

  if (machines === null) return error ? <div className="status-err">{error}</div> : null;

  return (
    <div className="crystal">
      <details className="panel guided-intro">
        <summary>{t("Come si colora il metallo con il laser")}</summary>
        <ul>
          <li>{t("Il laser a fibra MOPA scalda l'acciaio inox (o il titanio) quanto basta per fare un velo sottilissimo di ossido: a seconda dello spessore lo vedi oro, rosso, viola, blu o verde. Non è inchiostro: non si consuma.")}</li>
          <li>{t("Il colore lo decidono insieme frequenza, durata dell'impulso, velocità, potenza e distanza fra le righe, e cambia da una macchina all'altra, con la lente, la messa a fuoco e il tipo di acciaio. Per questo si parte da una griglia di prova.")}</li>
          <li>{t("Funziona con i laser a fibra MOPA (tanti colori, veloce) e con i laser a diodo potenti, da 20 W in su, sull'acciaio inox: col diodo si va piano e i colori sono meno (oro, marrone, viola, blu). I diodi piccoli e i laser a fibra normale sul metallo fanno solo grigio o nero.")}</li>
          <li>{t("Col diodo usa piastrine spesse almeno 1 mm: quelle sottili con il calore si imbarcano.")}</li>
          <li>{t("Occhiali di protezione per la lunghezza d'onda del tuo laser, sempre: il raggio del MOPA non si vede.")}</li>
          <li>{t("Il colore cambia tantissimo con la distanza: prima di tutto fai bene il fuoco (c'è una guida nella scheda «Fuoco del laser»).")}</li>
        </ul>
      </details>

      <details className="panel guided-intro">
        <summary>{t("Le parole che trovi qui")}</summary>
        <ul>
          <li>{t("MOPA: un tipo di laser a fibra (come il B4) che può cambiare la durata dei suoi lampi di luce. È questo che gli fa fare tanti colori.")}</li>
          <li>{t("Laser a diodo: il modulo laser blu delle macchine a portale (come il Mecpow). Se è potente scalda il metallo abbastanza per colorarlo.")}</li>
          <li>{t("Testa o modulo: la parte che fa la luce laser. Su alcune macchine si cambia: la potenza è scritta sull'etichetta del modulo.")}</li>
          <li>{t("Ricottura: scaldare piano l'acciaio finché in superficie cambia colore, come la lama di un coltello passata sul fuoco.")}</li>
          <li>{t("Potenza (%): quanta energia usa il laser. Velocità (mm/s): quanto corre sul pezzo; più piano = più calore.")}</li>
          <li>{t("Frequenza (kHz) e durata dell'impulso (ns): solo MOPA. Quanti lampi al secondo e quanto dura ognuno. Non serve capirli: li prova la griglia per te.")}</li>
          <li>{t("Distanza fra le righe: il laser riempie ogni colore a righe parallele; più sono vicine, più il metallo si scalda.")}</li>
          <li>{t("Griglia di prova: tanti quadretti, ognuno con valori diversi. Guardi quali colori sono venuti e scegli quelli che ti piacciono.")}</li>
          <li>{t("Tavolozza: i colori che hai scelto dalla griglia, con i loro valori. FabCompass li ricorda per questa macchina e questa testa.")}</li>
          <li>{t("Lente: sul B4 la lente decide quanto è grande l'area di lavoro. FabCompass controlla quale è montata con un quadrato di luce rossa da misurare.")}</li>
        </ul>
      </details>

      {machines.length === 0 ? (
        <div className="panel">{t("Fra le tue macchine non c'è un laser. Aggiungilo da Profili.")}</div>
      ) : (
        <>
          <div className="panel guided-step">
            <h3>
              <span className="guided-n">0</span> {t("Il laser e la testa montata")}
            </h3>
            <label>
              {t("Laser")}
              <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
                {machines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                    {m.can_color ? "" : " — " + t("non colora il metallo")}
                  </option>
                ))}
              </select>
            </label>
            {machine && machine.heads.length > 1 && (
              <label>
                {t("Che testa è montata adesso?")}
                <select value={headId} onChange={(e) => setHeadId(e.target.value)}>
                  <option value="">{t("Scegli…")}</option>
                  {machine.heads.map((h) => (
                    <option key={h.id} value={h.id}>
                      {t(h.name)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {machine && machine.heads.length > 1 && (
              <p className="muted small">
                {t("Questa macchina può montare teste diverse: guarda l'etichetta sul modulo. Griglia e colori si salvano per ogni testa, perché con un'altra testa cambiano.")}
              </p>
            )}
            {head && !kind && <div className="status-warn">{t(head.why ?? "")}</div>}
            {head && kind && (
              <div className="muted small">
                {diode
                  ? t("Laser a diodo da {{w}} W: colori per ricottura sull'acciaio inox. Si manda come un lavoro normale. Il diodo va piano: la griglia può richiedere più di un'ora, è normale.", { w: head.power_w })
                  : machine?.galvo
                  ? t("Laser a fibra MOPA: puoi mandare il lavoro direttamente (dopo la verifica della lente) o scaricare i file per LightBurn/EZCAD.")
                  : t("Laser a fibra MOPA.")}
              </div>
            )}
          </div>

          {kind && grid && (
          <>
          <div className="panel guided-step">
            <h3>
              <span className="guided-n">1</span> {t("La griglia di prova")}
            </h3>
              <>
                <p className="muted small">
                  {diode
                    ? t("Ogni quadretto ha parametri diversi: nelle colonne cambia la potenza, nelle righe la velocità. Incidila su un ritaglio dello stesso acciaio del lavoro, ben a fuoco.")
                    : t("Ogni quadretto ha parametri diversi: nelle colonne cambia la frequenza, nelle righe quello che scegli qui sotto. Incidila su un ritaglio dello stesso metallo del lavoro.")}
                </p>
                <div className="guided-row">
                  <label>
                    {t("Metallo")}
                    <select value={grid.material} onChange={(e) => setGrid({ ...grid, material: e.target.value })}>
                      {Object.entries(materials).map(([k, v]) => (
                        <option key={k} value={k}>
                          {t(v)}
                        </option>
                      ))}
                    </select>
                  </label>
                  {!diode && (
                    <label>
                      {t("Nelle righe cambia")}
                      <select value={grid.rows} onChange={(e) => setGrid({ ...grid, rows: e.target.value as MetalGrid["rows"] })}>
                        <option value="speed">{t("La velocità (mm/s)")}</option>
                        <option value="pulse">{t("La durata dell'impulso (ns)")}</option>
                      </select>
                    </label>
                  )}
                </div>
                <label>
                  {grid.rows === "speed" ? t("Velocità delle righe (mm/s)") : t("Durata dell'impulso delle righe (ns)")}
                  <input value={rowsText} onChange={(e) => setRowsText(e.target.value)} />
                </label>
                <label>
                  {diode ? t("Potenza delle colonne (%)") : t("Frequenza delle colonne (kHz)")}
                  <input value={colsText} onChange={(e) => setColsText(e.target.value)} />
                </label>
                <details>
                  <summary>{t("Gli altri parametri, uguali per tutti i quadretti")}</summary>
                  <div className="guided-row">
                    {!diode && (
                      <label>
                        {t("Potenza (%)")}
                        <input type="number" value={grid.power} onChange={(e) => setGrid({ ...grid, power: num(e.target.value) })} />
                      </label>
                    )}
                    {diode ? null : grid.rows === "speed" ? (
                      <label>
                        {t("Durata dell'impulso (ns)")}
                        <input type="number" value={grid.pulse} onChange={(e) => setGrid({ ...grid, pulse: num(e.target.value) })} />
                      </label>
                    ) : (
                      <label>
                        {t("Velocità (mm/s)")}
                        <input type="number" value={grid.speed} onChange={(e) => setGrid({ ...grid, speed: num(e.target.value) })} />
                      </label>
                    )}
                    <label>
                      {t("Distanza fra le righe (mm)")}
                      <input type="number" step={0.001} value={grid.interval} onChange={(e) => setGrid({ ...grid, interval: num(e.target.value) })} />
                    </label>
                  </div>
                  <p className="muted small">
                    {diode
                      ? t("Col diodo il colore viene dal calore: se è tutto scuro vai più veloce o abbassa la potenza, se non cambia nulla vai più piano. Righe più fitte = più calore.")
                      : t("Se escono pochi colori rifai la griglia con un'altra durata dell'impulso o un'altra potenza: è il modo normale di trovarli.")}
                  </p>
                </details>
                <div className="gen-print-actions">
                  <button className="btn btn-secondary" disabled={busy} onClick={() => void showGrid()}>
                    {t("Mostra la griglia")}
                  </button>
                  <button
                    className="btn btn-primary"
                    disabled={busy || !curGrid}
                    onClick={() =>
                      void run(async () =>
                        download(await api.metalColorZip("grid", { machine_id: machineId, head: headId, grid: curGrid }), "griglia_colori_metallo.zip"),
                      )
                    }
                  >
                    {t("Scarica la griglia (ZIP)")}
                  </button>
                </div>
                {gridRes && (
                  <div className="muted small">
                    {t("Griglia {{w}} × {{h}} mm, circa {{time}} di marcatura.", { w: gridRes.size[0], h: gridRes.size[1], time: gridRes.time })}
                  </div>
                )}
              </>
          </div>
          {machine && curGrid && (
            <MetalSend
              machine={machine}
              n={2}
              title={t("Incidi la griglia")}
              work={{ machine_id: machineId, head: headId, what: "grid", grid: curGrid }}
            />
          )}

          <div className="panel guided-step">
            <h3>
              <span className="guided-n">3</span> {t("I colori che hai ottenuto")}
            </h3>
            {!gridRes ? (
              <p className="muted small">{t("Premi «Mostra la griglia»: poi tocca il quadretto che ti è piaciuto e scegli il colore che vedi sul metallo.")}</p>
            ) : (
              <>
                <p className="muted small">{t("Tocca un quadretto e scegli il colore che vedi sulla piastrina: diventa un colore della tua tavolozza, con i suoi parametri.")}</p>
                <table className="metal-grid">
                  <thead>
                    <tr>
                      <th />
                      {gridRes.grid.col_values.map((f, c) => (
                        <th key={c} title={diode ? `${f} %` : `${f} kHz`}>
                          {c + 1}
                          <div className="muted small">{diode ? `${f} %` : `${f} kHz`}</div>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {gridRes.grid.row_values.map((v, r) => (
                      <tr key={r}>
                        <th>
                          {String.fromCharCode(65 + r)}
                          <div className="muted small">
                            {v} {gridRes.grid.rows === "speed" ? "mm/s" : "ns"}
                          </div>
                        </th>
                        {gridRes.cells
                          .filter((c) => c.row === r)
                          .map((c) => {
                            const got = colors.find((x) => x.cell === c.id);
                            return (
                              <td key={c.id}>
                                <button
                                  type="button"
                                  className={cell?.id === c.id ? "metal-cell active" : "metal-cell"}
                                  style={got ? { background: got.color } : undefined}
                                  onClick={() => setCell(c)}
                                >
                                  {c.id}
                                </button>
                              </td>
                            );
                          })}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {cell && (
                  <div className="guided-row">
                    <strong>{cell.id}</strong>
                    <label className="mix-tool">
                      <span className="small">{t("Il colore che vedi")}</span>
                      <input type="color" value={newColor} onChange={(e) => setNewColor(e.target.value)} />
                    </label>
                    <label>
                      {t("Nome (facoltativo)")}
                      <input value={newName} maxLength={30} onChange={(e) => setNewName(e.target.value)} placeholder={t("oro, blu, viola…")} />
                    </label>
                    <button className="btn btn-primary" disabled={busy} onClick={addColor}>
                      {t("Aggiungi alla tavolozza")}
                    </button>
                  </div>
                )}
              </>
            )}
            {colors.length > 0 && (
              <ul className="metal-palette">
                {colors.map((c, i) => (
                  <li key={i}>
                    <label className="check">
                      <input type="checkbox" checked={use[`${i}`] !== false} onChange={(e) => setUse({ ...use, [`${i}`]: e.target.checked })} />
                      <span className="legend-swatch" style={{ background: c.color }} /> <strong>{c.name}</strong>
                    </label>{" "}
                    <span className="muted small">
                      {c.cell ? `${c.cell} · ` : ""}
                      {unit(c)}
                    </span>{" "}
                    <button className="btn btn-ghost" onClick={() => void saveColors(colors.filter((_, k) => k !== i))}>
                      {t("Togli")}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="panel guided-step">
            <h3>
              <span className="guided-n">4</span> {t("La tua immagine a colori")}
            </h3>
            {colors.length === 0 ? (
              <p className="muted small">{t("Prima aggiungi almeno un colore dalla griglia di prova.")}</p>
            ) : (
              <>
                <input type="file" accept="image/png,image/jpeg" onChange={(e) => onFile(e.target.files?.[0])} />
                {imageName && <div className="muted small">{imageName}</div>}
                <p className="muted small">
                  {t("Ogni punto prende il colore più vicino fra quelli spuntati sopra; il bianco, il grigio e le parti trasparenti restano metallo. Vengono meglio disegni e loghi a colori pieni che le foto.")}
                </p>
                <label>
                  {t("Larghezza (mm)")}
                  <input type="number" min={5} max={300} value={width} onChange={(e) => setWidth(e.target.value)} />
                </label>
                <div className="gen-print-actions">
                  <button
                    className="btn btn-secondary"
                    disabled={busy || !image || chosen.length === 0}
                    onClick={() => void run(async () => setResult(await api.metalColorPreview(imgBody())))}
                  >
                    {t("Anteprima")}
                  </button>
                  <button
                    className="btn btn-primary"
                    disabled={busy || !image || chosen.length === 0}
                    onClick={() => void run(async () => download(await api.metalColorZip("image", imgBody()), "colori_metallo.zip"))}
                  >
                    {t("Scarica i file (ZIP)")}
                  </button>
                </div>
                {result && (
                  <>
                    <img className="metal-preview" src={`data:image/png;base64,${result.preview_png}`} alt={t("Anteprima")} />
                    <div className="muted small">
                      {t("{{w}} × {{h}} mm, circa {{time}} di marcatura.", { w: result.size[0], h: result.size[1], time: result.time })}
                    </div>
                    <ul className="muted small">
                      {result.layers.map((l) => (
                        <li key={l.layer}>
                          <span className="legend-swatch" style={{ background: l.color }} /> {l.layer}: {l.area_mm2} mm²
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </>
            )}
          </div>
          {machine && image && chosen.length > 0 && (
            <MetalSend
              machine={machine}
              n={5}
              title={t("Incidi l'immagine")}
              work={{ machine_id: machineId, head: headId, what: "image", image_b64: image, width: num(width), colors: chosen }}
            />
          )}
          </>
          )}
        </>
      )}
      {error && <div className="status-err">{error}</div>}
    </div>
  );
}
