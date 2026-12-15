import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";
import { api, setColorMix, type PartMixSpec } from "../../api/client";
import { RunPanel, Step, baseName, downloadText } from "../../components/Guided";
import type { Preview } from "../../types";
import FdmResultViewer from "./FdmResultViewer";
import FilamentPicker from "./FilamentPicker";
import PartMix from "./PartMix";
import PurgeChoice from "./PurgeChoice";
import type { FdmJob, FdmMachine } from "./types";
import { useFdmPolling } from "./useFdmPolling";

// "Stampalo" dei generatori (QR 3D, Biglietto, Portachiavi): stampante ->
// "Prepara la stampa" -> anteprima 3D del risultato -> invio/download.
// Stesso lessico e stessi passi della pagina Stampa 3D, cosi' chi arriva
// da un generatore non trova termini nuovi (job, slicing, bed, nozzle).

const FDM_CHECKLIST = [
  "Il piatto (la superficie di stampa) è pulito e privo di residui.",
  "È caricato il filamento giusto (materiale e colore) e ce n'è abbastanza per tutta la stampa.",
  "Nulla tocca o ostacola la testina (la punta che posiziona il filamento) o il piatto.",
  "Resto a guardare il primo strato: deve essere ben schiacciato e attaccato al piatto.",
];

type Swap = NonNullable<FdmJob["process_overrides"]>["swaps"];

/** Pause durante la stampa: cambi di filamento (più colori che testine) e
 * pause chieste dal pezzo (stampa sul tulle). */
function PauseNotice({ swaps }: { swaps?: Swap | null }) {
  const { t } = useTranslation();
  const all = swaps ?? [];
  const pauses = all.filter((s) => s.kind === "pausa");
  const changes = all.filter((s) => s.kind !== "pausa");
  const fmt = (z: number) => z.toLocaleString(undefined, { maximumFractionDigits: 1 });
  return (
    <>
      {pauses.length > 0 && (
        <div className="status-warn">
          <strong>{t("La stampa si ferma da sola")}</strong>
          <div className="small">
            {t("A questa altezza l'ugello si alza di 1 cm e la stampante aspetta: stendi il tulle teso sopra i pezzetti, fissalo fuori dal disegno con nastro di carta o mollette, poi riprendi la stampa dallo schermo della stampante. Prepara il tulle prima di iniziare.")}
          </div>
          <ul>
            {pauses.map((s, i) => (
              <li key={i}>{t("a {{z}} mm: {{msg}}", { z: fmt(s.z), msg: t(s.message) })}</li>
            ))}
          </ul>
        </div>
      )}
      {changes.length > 0 && (
        <div className="status-warn">
          <strong>{t("Cambi di filamento durante la stampa")}</strong>
          <div className="small">
            {t("I colori sono più delle testine: a queste altezze la stampa si ferma da sola. Togli il filamento indicato, metti quello nuovo e riprendi la stampa dallo schermo della stampante.")}
          </div>
          <ul>
            {changes.map((s, i) => (
              <li key={i}>{t("a {{z}} mm: {{msg}}", { z: fmt(s.z), msg: s.message })}</li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

export default function GeneratorPrint({
  ready,
  notReadyHint,
  createJob,
  colors,
  colorLabels,
  colorNote,
  step = 3,
  fixedMachineId,
  title,
  filamentChoice = true,
  slots,
  colorMix = true,
}: {
  ready: boolean;
  notReadyHint: string;
  // filamentPreset: profilo filamento scelto (undefined = predefinito)
  createJob: (machineId: string, filamentPreset?: string) => Promise<FdmJob>;
  // Colori scelti (base, scritte) se la stampa e' a 2 colori; null = 1 colore.
  colors: string[] | null;
  // Etichette e nota per i filamenti (default: base + scritte/QR, 2 colori)
  colorLabels?: string[];
  colorNote?: string;
  step?: number;
  // macchina gia' scelta dalla pagina (niente scelta qui)
  fixedMachineId?: string;
  title?: string;
  // false = il filamento lo sceglie gia' la pagina (es. calibrazioni)
  filamentChoice?: boolean;
  // pagina su due colonne (piatto, 2026-12-07): a preparazione finita il
  // risultato va in due passi a sé, «Anteprima e file» (result) e «Prima di
  // avviare la stampa» (run), nei punti della pagina scelti da chi lo usa
  slots?: { result: HTMLElement | null; run: HTMLElement | null; start?: HTMLElement | null; live?: HTMLElement | null };
  // colori misti e sfumature per ogni colore del lavoro (2026-12-11,
  // PartMix; solo stampanti a piu' testine). false: calibrazioni e lavori
  // che decidono gia' loro le testine (colori per pezzo, cambi a mano)
  colorMix?: boolean;
}) {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [machineId, setMachineId] = useState("");
  const [engineError, setEngineError] = useState("");
  const [job, setJob] = useState<FdmJob | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [gcode, setGcode] = useState("");
  const [showGcode, setShowGcode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [filament, setFilament] = useState("");
  // filamento con cui e' stato preparato il risultato mostrato
  const [preparedWith, setPreparedWith] = useState<string | null>(null);
  // cambiata la scelta dello spurgo dopo aver preparato il file
  const [purgeChanged, setPurgeChanged] = useState(false);
  // colore misto / sfumatura scelto, e quello con cui e' stata preparata
  const [mix, setMix] = useState<PartMixSpec | null>(null);
  const [preparedMix, setPreparedMix] = useState<string | null>(null);
  const { poll, elapsed, resetElapsed } = useFdmPolling();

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
        setMachineId((cur) => fixedMachineId || cur || fdm[0]?.id || "");
      })
      .catch(() => {
        if (alive.current) setEngineError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova."));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (fixedMachineId) {
      setMachineId(fixedMachineId);
      setJob(null);
      setPreview(null);
    }
  }, [fixedMachineId]);

  async function prepare() {
    if (!ready || !machineId) return;
    setBusy(true);
    setError("");
    setJob(null);
    setPreview(null);
    setGcode("");
    setShowGcode(false);
    resetElapsed();
    try {
      const fp = filamentChoice && filament ? filament : undefined;
      const useMix = colorMix ? mix : null;
      // la scelta va nell'intestazione della richiesta del lavoro (client.ts)
      setColorMix(useMix);
      let j: FdmJob;
      try {
        j = await createJob(machineId, fp);
      } finally {
        setColorMix(null);
      }
      setPreparedWith(fp ?? "");
      setPreparedMix(JSON.stringify(useMix));
      setPurgeChanged(false);
      if (!alive.current) return;
      setJob(j);
      await poll(j.id, {
        onTimeout: () => setError(t("Preparazione troppo lunga: il modello è molto grande o l'elaborazione è lenta. Riprova.")),
        onError: (message) => setError(message),
        onDone: async (jd) => {
          if (!alive.current) return;
          setJob(jd);
          if (jd.status === "ready") {
            const [pv, gc] = await Promise.all([api.fdmPreview(jd.id), api.fdmGcode(jd.id)]);
            if (!alive.current) return;
            setPreview(pv);
            setGcode(gc);
          } else {
            setError(jd.error ?? t("La preparazione non è riuscita."));
          }
        },
      });
    } catch (e) {
      if (alive.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  const machine = machines.find((m) => m.id === machineId);
  // preparato con colori misti: i colori veri sono quelli del file
  const mixedPrep = preparedMix !== null && preparedMix !== "null";
  const done = job?.status === "ready" && preview !== null;

  // a preparazione finita il risultato compare SOTTO, spesso fuori dallo
  // schermo: si scorre da soli fin lì (2026-11-29, richiesta dell'utente:
  // «scende tutto giù e non si capisce che bisogna scorrere")
  const resultRef = useRef<HTMLDivElement | null>(null);
  const runRef = useRef<HTMLDivElement | null>(null);
  const goTo = (el: HTMLElement | null) => el?.scrollIntoView({ behavior: "smooth", block: "start" });
  useEffect(() => {
    if (!done) return;
    const el = resultRef.current;
    if (el && el.getBoundingClientRect().top > window.innerHeight * 0.6) goTo(el);
  }, [done, job?.id]);

  return (
    <div className="gen-print">
      <Step n={step} title={title ?? t("Stampalo")}>
        {engineError && <div className="status-err">{engineError}</div>}
        {!fixedMachineId && <div className="guided-row">
          <label>
            {t("Stampante")}
            <select
              value={machineId}
              onChange={(e) => {
                setMachineId(e.target.value);
                setJob(null);
                setPreview(null);
              }}
            >
              {machines.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
        </div>}
        {machine && !fixedMachineId && (
          <div className="muted">
            {t("Area di stampa {{x}} × {{y}} × {{z}} mm · ugello {{nozzle}} mm", {
              x: machine.bed.x,
              y: machine.bed.y,
              z: machine.bed.z,
              nozzle: machine.nozzle?.diameter ?? "?",
            })}
          </div>
        )}
        {colors && (
          <div className="gen-print-colors">
            {colors.map((c, i) => (
              <span key={i} className="legend-item">
                <span className="legend-swatch" style={{ background: c }} />{" "}
                {colorLabels?.[i] ?? (i === 0 ? t("filamento 1: base") : t("filamento 2: scritte e QR"))}
              </span>
            ))}
            {colorNote !== "" && <div className="muted small">
              {colorNote ?? t("Stampa a 2 colori: carica i due filamenti negli slot 1 e 2 (o tieni pronto il cambio colore se la stampante ne ha uno solo).")}
            </div>}
          </div>
        )}
        {colors && colors.length > 1 && machineId && (
          <PurgeChoice machineId={machineId} onChange={() => setPurgeChanged(true)} />
        )}
        {filamentChoice && machineId && (
          <FilamentPicker machineId={machineId} value={filament} onChange={setFilament} />
        )}
        {colorMix && machineId && (
          <PartMix
            machineId={machineId}
            colors={colors}
            labels={colors ? colors.map((_, i) => colorLabels?.[i] ?? (i === 0 ? t("filamento 1: base") : t("filamento 2: scritte e QR"))) : undefined}
            onChange={setMix}
          />
        )}
        <div className="gen-print-actions">
          <button className="btn btn-primary" onClick={() => void prepare()} disabled={!ready || !machineId || busy}>
            {busy ? t("Preparo la stampa… ({{s}} s)", { s: elapsed }) : done ? t("Rifai la preparazione") : t("Prepara la stampa")}
          </button>
          {!ready && <span className="muted"> {notReadyHint}</span>}
        </div>
        {busy && (
          <div className="fdm-progress" aria-hidden="true">
            <span />
          </div>
        )}
        {error && <div className="status-err">{error}</div>}
        {done && !(slots?.result && slots.run) && (
          <button type="button" className="btn btn-secondary gen-print-jump" onClick={() => goTo(resultRef.current)}>
            {t("File pronto: vai al risultato ↓")}
          </button>
        )}
        {done && filamentChoice && preparedWith !== null && filament && preparedWith !== filament && (
          <div className="status-warn">
            {t("Hai cambiato filamento: premi «Rifai la preparazione», il file sotto è ancora per {{f}}.", { f: preparedWith || t("il filamento predefinito") })}
          </div>
        )}
        {done && colorMix && preparedMix !== null && preparedMix !== JSON.stringify(mix) && (
          <div className="status-warn">
            {t("Hai cambiato il colore misto o la sfumatura: premi «Rifai la preparazione», il file sotto è ancora quello di prima.")}
          </div>
        )}
        {done && purgeChanged && (
          <div className="status-warn">
            {t("Hai cambiato il cambio colore: premi «Rifai la preparazione», il file sotto è ancora quello di prima.")}
          </div>
        )}
      </Step>

      {done && job && preview && slots?.result && slots.run && (
        <>
          {createPortal(
            <div ref={resultRef}>
              <Step n={step + 1} title={t("Anteprima e file")}>
                <div className="status-ok">
                  {t("Il file è pronto: controlla l'anteprima, poi scaricalo o invialo alla stampante (passo {{n}}).", { n: step + 2 })}
                </div>
                <PauseNotice swaps={job.process_overrides?.swaps} />
                <FdmResultViewer preview={preview} jobId={job.id} machine={machine} colorHints={mixedPrep ? undefined : (colors ?? undefined)} />
                <div className="gen-print-file">
                  <button className="btn btn-secondary" onClick={() => downloadText(gcode, `${baseName(job.name)}.gcode`)} disabled={!gcode}>
                    {t("Scarica il file per la stampante ({{file}}.gcode)", { file: baseName(job.name) })}
                  </button>
                  <button className="btn btn-ghost" onClick={() => setShowGcode((v) => !v)}>
                    {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
                  </button>
                </div>
                {showGcode && <pre className="gcode">{gcode}</pre>}
              </Step>
            </div>,
            slots.result,
          )}
          {createPortal(
            <RunPanel
              n={step + 2}
              hideDownload
              stages={slots.start !== undefined ? { start: slots.start ?? null, live: slots.live ?? null, n: step + 3 } : undefined}
              process="fdm"
              machineId={job.machine_id}
              jobId={job.id}
              gcode={gcode}
              filename={`${baseName(job.name)}.gcode`}
              checklist={FDM_CHECKLIST.map((s) => t(s))}
              handoffApp={
                machine?.connection?.type === "handoff"
                  ? String(machine.connection.app ?? t("lo slicer del produttore"))
                  : undefined
              }
            />,
            slots.run,
          )}
        </>
      )}

      {done && job && preview && !(slots?.result && slots.run) && (
        <div className="panel gen-print-result" ref={resultRef}>
          <div className="status-ok">{t("Preparazione completata: il file è pronto. Scaricalo o completa la checklist sotto per inviare alla stampante.")}</div>
          <button type="button" className="btn btn-primary gen-print-jump" onClick={() => goTo(runRef.current)}>
            {t("Scarica o invia alla stampante ↓")}
          </button>
          <PauseNotice swaps={job.process_overrides?.swaps} />
          <FdmResultViewer preview={preview} jobId={job.id} machine={machine} colorHints={mixedPrep ? undefined : (colors ?? undefined)} />
          <div ref={runRef} />
          <RunPanel
            process="fdm"
            machineId={job.machine_id}
            jobId={job.id}
            gcode={gcode}
            filename={`${baseName(job.name)}.gcode`}
            checklist={FDM_CHECKLIST.map((s) => t(s))}
            handoffApp={
              machine?.connection?.type === "handoff"
                ? String(machine.connection.app ?? t("lo slicer del produttore"))
                : undefined
            }
          />
          <button className="btn btn-ghost" onClick={() => setShowGcode((v) => !v)}>
            {showGcode ? t("Nascondi G-code") : t("Mostra G-code (per esperti)")}
          </button>
          {showGcode && <pre className="gcode">{gcode}</pre>}
        </div>
      )}
    </div>
  );
}
