import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type QueueItem } from "../../api/client";
import SpoolMapping, {
  assignmentProblems,
  suggestAssignment,
  toMapping,
  type Assignment,
  type FileFilament,
  type Spool,
} from "../fdm/SpoolMapping";
import { cleanName, errText, fmtMin, forgetSlot, grams, rememberedSlot } from "./overview";
import Sheet from "./Sheet";

// Avvio di una stampa in coda: foto del piatto, bobina, conferma. Senza la
// bobina scelta la Bambu userebbe sempre quella esterna.

export default function StartSheet({
  machineId,
  item,
  onClose,
  onStarted,
}: {
  machineId: string;
  item: QueueItem;
  onClose: () => void;
  onStarted: () => void;
}) {
  const { t } = useTranslation();
  const [spools, setSpools] = useState<Spool[] | null>(null);
  const [files, setFiles] = useState<FileFilament[]>([]);
  const [assign, setAssign] = useState<Assignment>({});
  const [readErr, setReadErr] = useState("");
  const [tries, setTries] = useState(0);
  const [photo, setPhoto] = useState<"loading" | "ok" | "none">("loading");
  const [nonce, setNonce] = useState(() => Date.now());
  const [sure, setSure] = useState(false);
  const [phase, setPhase] = useState<"ask" | "busy" | "done">("ask");
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    setSpools(null);
    setReadErr("");
    Promise.all([api.printerFilaments(machineId), api.fdmFilaments(item.job_id).catch(() => ({ filaments: [] as FileFilament[] }))])
      .then(([p, f]) => {
        if (!alive) return;
        const list = f.filaments.some((x) => x.used)
          ? f.filaments
          : [{ index: 0, type: "", color: null, preset: "", grams: 0, used: true }];
        const guess = suggestAssignment(list, p.filaments);
        const used = list.filter((x) => x.used);
        const chosen = rememberedSlot(item.job_id);
        if (used.length === 1 && chosen !== null && p.filaments.some((s) => String(s.slot) === chosen)) guess[used[0].index] = chosen;
        setFiles(list);
        setAssign(guess);
        setSpools(p.filaments);
      })
      .catch((e) => alive && setReadErr(errText(e)));
    return () => {
      alive = false;
    };
  }, [machineId, item.job_id, tries]);

  const close = useCallback(() => {
    if (phase !== "busy") onClose();
  }, [phase, onClose]);

  async function go() {
    setPhase("busy");
    setErr("");
    try {
      await api.queueNext(machineId, {
        job_id: item.job_id,
        ...(spools?.length ? { mapping: toMapping(files, spools, assign) } : {}),
      });
      forgetSlot(item.job_id);
      setPhase("done");
      onStarted();
    } catch (e) {
      setErr(errText(e));
      setPhase("ask");
    }
  }

  const blocked = !spools || (spools.length > 0 && assignmentProblems(files, spools, assign, t).blocking.length > 0);
  const g = grams(item.filament_g);
  return (
    <Sheet title={phase === "done" ? t("Stampa avviata") : t("Avvia la stampa")} onClose={close}>
      {phase === "done" ? (
        <>
          <p>{t("La stampante si scalda e prepara il piatto, poi parte. Dai un'occhiata al primo strato.")}</p>
          <button type="button" className="btn btn-primary q-wide" onClick={onClose}>
            {t("Fatto")}
          </button>
        </>
      ) : (
        <>
          <div className="q-start-job">
            <strong>{cleanName(item.name)}</strong>
            <span className="muted">{[fmtMin(item.est_time_min), g ? `${g} g` : ""].filter(Boolean).join(" · ")}</span>
          </div>
          {photo !== "none" && (
            <button type="button" className="q-photo" title={t("Tocca per aggiornare")} onClick={() => setNonce(Date.now())}>
              <img
                src={api.cameraSnapshotUrl(machineId, nonce)}
                alt={t("Il piatto in questo momento")}
                onLoad={() => setPhoto("ok")}
                onError={() => setPhoto("none")}
              />
              {photo === "loading" && <span className="muted small">{t("Guardo il piatto…")}</span>}
            </button>
          )}
          {readErr ? (
            <div className="status-err">
              {readErr}{" "}
              <button type="button" className="btn btn-secondary" onClick={() => setTries((n) => n + 1)}>
                {t("Riprova")}
              </button>
            </div>
          ) : !spools ? (
            <div className="muted">{t("Leggo le bobine caricate…")}</div>
          ) : (
            spools.length > 0 && (
              <SpoolMapping filaments={files} spools={spools} assign={assign} onChange={setAssign} name={`q-${item.job_id}`} />
            )
          )}
          <label className="q-check">
            <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />
            <span>{t("Il piatto è libero e pulito")}</span>
          </label>
          {err && <div className="status-err">{err}</div>}
          <button type="button" className="btn btn-primary q-wide" disabled={!sure || blocked || phase === "busy"} onClick={() => void go()}>
            {phase === "busy" ? t("Mando il file alla stampante…") : t("Avvia ora")}
          </button>
        </>
      )}
    </Sheet>
  );
}
