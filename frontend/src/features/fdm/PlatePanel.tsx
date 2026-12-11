import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type PlatePreview } from "../../api/client";
import { Step } from "../../components/Guided";
import GeneratorPrint from "./GeneratorPrint";
import PlateColors, { type ColorChoice } from "./PlateColors";
import { plateStore, useMerges, usePlate } from "./plateStore";
import type { FdmMachine } from "./types";

// Piatto con oggetti diversi (2026-12-06): idee di FabCompass e file
// STL/3MF/OBJ messi insieme; FabCompass li dispone da solo in base al
// piatto della stampante e quello che non ci sta va su un altro piatto.

const MACHINE_KEY = "orcaforge.plate.machine";

export default function PlatePanel() {
  const { t } = useTranslation();
  const entries = usePlate();
  const merges = useMerges();
  // più colori che testine: unire i colori (predefinito) o cambio con pausa
  const [colorChoice, setColorChoice] = useState<ColorChoice>("merge");
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState(
    () => window.localStorage.getItem(MACHINE_KEY) || "",
  );
  const [preview, setPreview] = useState<PlatePreview | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [plate, setPlate] = useState(0);
  // dove vanno i passi 5-8 dopo «Prepara la stampa» (5 e 7 a sinistra, 6 e 8 a destra)
  const [resultSlot, setResultSlot] = useState<HTMLDivElement | null>(null);
  const [runSlot, setRunSlot] = useState<HTMLDivElement | null>(null);
  const [startSlot, setStartSlot] = useState<HTMLDivElement | null>(null);
  const [liveSlot, setLiveSlot] = useState<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    api
      .machines()
      .then((m) => {
        const fdm = m.filter((x) => x.process === "fdm") as FdmMachine[];
        if (!alive.current) return;
        setMachines(fdm);
        setMachineId((cur) =>
          fdm.some((x) => x.id === cur) ? cur : fdm[0]?.id || "",
        );
      })
      .catch(
        () =>
          alive.current &&
          setPreviewError(
            t(
              "Il motore di calcolo non risponde: riavvia FabCompass e riprova.",
            ),
          ),
      );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (machineId) window.localStorage.setItem(MACHINE_KEY, machineId);
  }, [machineId]);

  const specs = useMemo(() => entries.map((e) => e.spec), [entries]);
  const specKey = useMemo(
    () => JSON.stringify([machineId, specs, merges]),
    [machineId, specs, merges],
  );

  // anteprima dei piatti: rifatta (con un attimo di attesa) a ogni modifica
  useEffect(() => {
    setPreviewError("");
    if (!machineId || !specs.length) {
      setPreview(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    const timer = window.setTimeout(() => {
      api
        .platePreview(machineId, specs, merges)
        .then((p) => {
          if (cancelled || !alive.current) return;
          setPreview(p);
          setPlate((cur) => (cur < p.plates.length ? cur : 0));
        })
        .catch((e) => {
          if (cancelled || !alive.current) return;
          setPreview(null);
          setPreviewError(e instanceof Error ? e.message : String(e));
        })
        .finally(() => !cancelled && alive.current && setLoading(false));
    }, 400);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [specKey]);

  async function onFiles(ev: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(ev.target.files ?? []);
    ev.target.value = "";
    if (!files.length) return;
    setUploading(true);
    setUploadError("");
    try {
      for (const f of files) {
        const up = await api.plateUpload(f);
        plateStore.add({
          title: up.name,
          subtitle: `${up.width_mm} × ${up.depth_mm} × ${up.height_mm} mm`,
          spec: {
            source: "file",
            file_id: up.file_id,
            color: "#f2f2f2",
            label: up.name,
            copies: 1,
          },
        });
      }
    } catch (e) {
      if (alive.current)
        setUploadError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setUploading(false);
    }
  }

  async function download(i: number) {
    try {
      const blob = await api.plateModel(machineId, specs, i, merges);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `piatto_${i + 1}.3mf`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : String(e));
    }
  }

  const machine = machines.find((m) => m.id === machineId);
  const cur = preview?.plates[plate];
  // troppi colori: si stampa solo dopo aver unito o scelto la pausa (se possibile)
  const usePause =
    !!cur?.pause && colorChoice === "pause" && cur.pause.possible;
  const colorsOk = !cur?.pause || usePause;
  const total = entries.reduce((s, e) => s + e.spec.copies, 0);

  return (
    <div className="plate-page">
      <div className="plate-grid">
        <div className="plate-col">
          <Step n={1} title={t("La stampante")}>
            <div className="plate-machine">
              <select
                value={machineId}
                onChange={(e) => setMachineId(e.target.value)}
                aria-label={t("Stampante")}
              >
                {machines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
              {machine?.bed && (
                <span className="muted small">
                  {t("piatto {{x}} × {{y}} mm, alto fino a {{z}} mm", {
                    x: machine.bed.x,
                    y: machine.bed.y,
                    z: machine.bed.z,
                  })}
                </span>
              )}
            </div>
            <div className="muted small">
              {t(
                "FabCompass dispone gli oggetti da solo in base a questo piatto: quello che non ci sta va su un secondo piatto, mai fuori o tolto.",
              )}
            </div>
          </Step>

          {entries.length > 0 && (
            <Step n={3} title={t("Come vengono i piatti")}>
              {previewError && (
                <div className="status-err">{t(previewError)}</div>
              )}
              {loading && !preview && (
                <div className="muted">{t("Dispongo gli oggetti…")}</div>
              )}
              {preview && (
                <>
                  <div className="muted small">
                    {preview.plates.length === 1
                      ? t("{{n}} pezzi, tutti su un piatto.", { n: total })
                      : t(
                          "{{n}} pezzi: non stanno tutti insieme, servono {{p}} piatti (stampe) uno dopo l'altro.",
                          {
                            n: total,
                            p: preview.plates.length,
                          },
                        )}
                  </div>
                  {preview.plates.length > 1 && (
                    <div className="plate-tabs" role="tablist">
                      {preview.plates.map((p, i) => (
                        <button
                          key={i}
                          type="button"
                          role="tab"
                          aria-selected={i === plate}
                          className={
                            i === plate ? "btn btn-primary" : "btn btn-ghost"
                          }
                          onClick={() => setPlate(i)}
                        >
                          {t("Piatto {{i}}", { i: i + 1 })} ·{" "}
                          {t("{{n}} pezzi", { n: p.pieces })}
                        </button>
                      ))}
                    </div>
                  )}
                  {cur && (
                    <div
                      className={loading ? "plate-view is-busy" : "plate-view"}
                    >
                      <img
                        src={`data:image/png;base64,${cur.png_b64}`}
                        alt={t("Piatto {{i}} visto dall'alto", {
                          i: plate + 1,
                        })}
                      />
                      <div>
                        <ul className="plate-contents small">
                          {cur.items.map((it) => (
                            <li key={it.index}>
                              {it.count} ×{" "}
                              {entries[it.index]?.spec.source === "idea" &&
                              entries[it.index]?.subtitle
                                ? entries[it.index].subtitle
                                : t(
                                    entries[it.index]?.title ??
                                      preview.items[it.index]?.name ??
                                      "",
                                  )}
                            </li>
                          ))}
                        </ul>
                        {/* con troppi colori i colori stanno già nella scelta qui sotto */}
                        {!cur.pause && (
                          <div className="plate-colors">
                            {cur.colors.map((c) => (
                              <span
                                key={c}
                                className="plate-swatch"
                                style={{ background: c }}
                                title={c}
                              />
                            ))}
                            <span className="muted small">
                              {cur.colors.length === 1
                                ? t("1 colore")
                                : t("{{n}} colori", { n: cur.colors.length })}
                            </span>
                          </div>
                        )}
                        {cur.notes.map((n) => (
                          <div key={n} className="muted small">
                            {t(n)}
                          </div>
                        ))}
                        {cur.error && (
                          <div className="hint-warn">{t(cur.error)}</div>
                        )}
                        <PlateColors
                          colors={cur.colors}
                          tools={cur.tools}
                          pause={cur.pause}
                          choice={colorChoice}
                          onChoice={setColorChoice}
                          merges={merges}
                        />
                        <div className="muted small">
                          {t(
                            "La posizione esatta dei pezzi la sceglie lo slicer, ma sul piatto stanno tutti: l'anteprima della stampa li mostra dove saranno davvero.",
                          )}
                        </div>
                        <details className="gen-downloads">
                          <summary>
                            {t(
                              "Scarica il piatto (per usarlo in un altro programma)",
                            )}
                          </summary>
                          <button
                            className="btn btn-ghost"
                            type="button"
                            onClick={() => void download(plate)}
                          >
                            {t("3MF del piatto {{i}}", { i: plate + 1 })}
                          </button>
                        </details>
                      </div>
                    </div>
                  )}
                </>
              )}
            </Step>
          )}
          {/* passi 5 e 7: anteprima e file, poi bobine/timelapse/avvio */}
          <div ref={setResultSlot} />
          <div ref={setStartSlot} />
        </div>

        <div className="plate-col">
          <Step
            n={2}
            title={t("Gli oggetti del piatto")}
            help={t(
              "Aggiungi idee di FabCompass (con il pulsante «Aggiungi al piatto» sotto l'anteprima) o i tuoi file 3D. Per ognuno scegli quante copie.",
            )}
          >
            <div className="plate-actions">
              <Link className="btn btn-ghost" to="/fdm?tab=retro">
                {t("Aggiungi un'idea")}
              </Link>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={uploading}
                onClick={() => fileRef.current?.click()}
              >
                {uploading
                  ? t("Carico il file…")
                  : t("Carica un file (STL, 3MF, OBJ)")}
              </button>
              <input
                ref={fileRef}
                type="file"
                accept=".stl,.3mf,.obj,.ply"
                multiple
                hidden
                onChange={(e) => void onFiles(e)}
              />
              {entries.length > 0 && (
                <button
                  type="button"
                  className="mat-link small plate-clear"
                  onClick={() => plateStore.clear()}
                >
                  {t("Svuota il piatto")}
                </button>
              )}
            </div>
            {uploadError && <div className="status-err">{uploadError}</div>}
            {entries.length === 0 ? (
              <div className="empty">
                <div className="empty-title">{t("Il piatto è vuoto")}</div>
                <div className="empty-sub">
                  {t(
                    "Per esempio: quattro mattoncini diversi dal catalogo, una targa e uno stencil, tutti in una sola stampa.",
                  )}
                </div>
              </div>
            ) : (
              <ul className="plate-items">
                {entries.map((e, i) => {
                  const info = preview?.items[i];
                  const size = info
                    ? `${info.size_mm[0]} × ${info.size_mm[1]} × ${info.size_mm[2]} mm`
                    : "";
                  const sub =
                    e.spec.source === "idea" && e.subtitle ? e.subtitle : "";
                  const setCopies = (n: number) =>
                    plateStore.update(e.id, {
                      copies: Math.max(1, Math.min(50, n)),
                    });
                  return (
                    <li key={e.id}>
                      {e.thumb ? (
                        <img src={e.thumb} alt="" />
                      ) : (
                        <span className="plate-noimg">3D</span>
                      )}
                      <div className="plate-item-text">
                        <strong>{t(e.title)}</strong>
                        <span className="muted small">
                          {[
                            sub,
                            size ||
                              (e.spec.source === "file" ? e.subtitle : ""),
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                      </div>
                      {e.spec.source === "file" ? (
                        <input
                          type="color"
                          className="plate-color-pick"
                          value={e.spec.color ?? "#f2f2f2"}
                          title={t("Colore")}
                          aria-label={t("Colore")}
                          onChange={(ev) =>
                            plateStore.update(e.id, { color: ev.target.value })
                          }
                        />
                      ) : (
                        <span className="plate-dots" aria-hidden="true">
                          {(info?.colors ?? []).map((c) => (
                            <span key={c} style={{ background: c }} />
                          ))}
                        </span>
                      )}
                      <div className="plate-copies" title={t("Copie")}>
                        <button
                          type="button"
                          onClick={() => setCopies(e.spec.copies - 1)}
                          aria-label={t("Una copia in meno")}
                        >
                          −
                        </button>
                        <input
                          type="number"
                          min={1}
                          max={50}
                          value={e.spec.copies}
                          aria-label={t("Copie")}
                          onChange={(ev) =>
                            setCopies(Number.parseInt(ev.target.value, 10) || 1)
                          }
                        />
                        <button
                          type="button"
                          onClick={() => setCopies(e.spec.copies + 1)}
                          aria-label={t("Una copia in più")}
                        >
                          +
                        </button>
                      </div>
                      <button
                        type="button"
                        className="plate-remove"
                        onClick={() => plateStore.remove(e.id)}
                        title={t("Togli")}
                        aria-label={t("Togli")}
                      >
                        ✕
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </Step>

          {preview && cur && (
            <GeneratorPrint
              slots={{ result: resultSlot, run: runSlot, start: startSlot, live: liveSlot }}
              key={`${specKey}#${plate}#${usePause}`}
              step={4}
              title={
                preview.plates.length > 1
                  ? t("Stampa il piatto {{i}}", { i: plate + 1 })
                  : t("Stampalo")
              }
              ready={!loading && !cur.error && colorsOk}
              notReadyHint={
                cur.error
                  ? t("Prima sistema gli oggetti di questo piatto.")
                  : !colorsOk
                    ? t(
                        "Prima unisci dei colori o scegli il cambio filamento con pausa (passo 3).",
                      )
                    : t("Aspetta l'anteprima dei piatti.")
              }
              colors={cur.colors.length > 1 && !cur.pause ? cur.colors : null}
              colorMix={!cur.pause}
              colorNote={t("Stampa a {{n}} colori: carica i filamenti negli slot da 1 a {{n}}, nell'ordine qui sopra.", { n: cur.colors.length })}
              colorLabels={cur.colors.map((_c, i) =>
                t("filamento {{n}}", { n: i + 1 }),
              )}
              fixedMachineId={machineId}
              createJob={(mid, fp) =>
                api.plateJob(mid, specs, plate, fp, merges, usePause)
              }
            />
          )}
          {/* passi 6 e 8: controlli e invio, poi durante la stampa */}
          <div ref={setRunSlot} />
          <div ref={setLiveSlot} />
        </div>
      </div>
    </div>
  );
}
