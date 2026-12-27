import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type PrinterUsage } from "../../api/client";
import Sheet from "../queue/Sheet";
import { errText, useVisible } from "../queue/overview";

type Loaded = Awaited<ReturnType<typeof api.printerFilaments>>["filaments"];
const EVERY = 30000;

/** Legge subito e poi ogni 30 secondi, solo con la pagina in vista. */
function usePoll<T>(read: () => Promise<T>) {
  const visible = useVisible();
  const [data, setData] = useState<T | null>(null);
  useEffect(() => {
    if (!visible) return;
    let alive = true;
    const go = () => void read().then((d) => alive && setData(d), () => undefined);
    go();
    const id = window.setInterval(go, EVERY);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [read, visible]);
  return [data, setData] as const;
}

const num = (s: string) => (s.trim() ? Number(s.replace(",", ".")) : undefined);

function Correct({ id, fdm, u, onDone, onClose }: { id: string; fdm: boolean; u: PrinterUsage; onDone: (u: PrinterUsage) => void; onClose: () => void }) {
  const { t } = useTranslation();
  const [hours, setHours] = useState(u.corrected ? String(Math.round(u.hours)) : "");
  const [kg, setKg] = useState(u.corrected ? String(Math.round(u.kg * 100) / 100) : "");
  const [err, setErr] = useState("");
  const [h, k] = [num(hours), num(kg)];
  const bad = [h, k].some((v) => v !== undefined && !(v >= 0));
  async function save() {
    try {
      onDone(await api.setPrinterUsage(id, { hours: h, kg: fdm ? k : undefined }));
      onClose();
    } catch (e) {
      setErr(errText(e));
    }
  }
  return (
    <Sheet title={fdm ? t("Totali della stampante") : t("Ore della macchina")} onClose={onClose}>
      <p className="muted">{!fdm ? t("Se sai quante ore ha già lavorato, scrivile qui: FabCompass continua da lì.") : t("Se il display della stampante mostra i totali, scrivili qui: FabCompass continua da lì. Lascia vuoto quello che non sai.")}</p>
      {id.startsWith("bambu_") && <p className="muted">{t("Sulla Bambu A1 le ore sono in Impostazioni → Dispositivo, seconda pagina.")}</p>}
      <label className="m-input">
        {fdm ? t("Ore di stampa") : t("Ore di lavoro")}
        <input inputMode="decimal" value={hours} onChange={(e) => setHours(e.target.value)} />
      </label>
      {fdm && (
        <label className="m-input">
          {t("Filamento usato (kg)")}
          <input inputMode="decimal" value={kg} onChange={(e) => setKg(e.target.value)} />
        </label>
      )}
      {err && <div className="status-err">{err}</div>}
      <button type="button" className="btn btn-primary q-wide" disabled={bad || (h === undefined && k === undefined)} onClick={() => void save()}>
        {t("Salva")}
      </button>
    </Sheet>
  );
}

export function UsageRow({ id, fdm = true }: { id: string; fdm?: boolean }) {
  const { t, i18n } = useTranslation();
  const read = useCallback(() => api.printerUsage(id), [id]);
  const [u, setU] = usePoll(read);
  const [edit, setEdit] = useState(false);
  const close = useCallback(() => setEdit(false), []);
  if (!u) return null;
  const f = (n: number, d: number) => n.toLocaleString(i18n.language, { maximumFractionDigits: d });
  return (
    <div className="m-usage">
      <div className="m-usage-row">
        <span>
          <strong>{f(u.hours, u.hours < 10 ? 1 : 0)} h</strong> {fdm ? t("di stampa") : t("di lavoro")}
        </span>
        <span>
          {fdm ? (
            <>
              <strong>{f(u.kg, u.kg < 10 ? 2 : 1)} kg</strong> {t("di filamento")}
            </>
          ) : (
            <>
              <strong>{u.jobs}</strong> {u.jobs === 1 ? t("lavoro") : t("lavori")}
            </>
          )}
        </span>
      </div>
      {u.source === "counted" && (
        <>
          {!u.corrected && u.since && (
            <small className="muted">{t(fdm ? "Contati da FabCompass dal {{d}}." : "Contati da FabCompass dal {{d}}, solo i lavori avviati da qui.", { d: new Date(u.since + "T12:00").toLocaleDateString(i18n.language) })}</small>
          )}
          {fdm && u.unknown > 0 && <small className="muted">{t("Filamento non contato per {{n}} stampe avviate da altri programmi.", { n: u.unknown })}</small>}
          <button type="button" className="m-textbtn" onClick={() => setEdit(true)}>
            {u.corrected ? t("Correggi i totali") : t("Aggiungi le ore già fatte")}
          </button>
        </>
      )}
      {edit && <Correct id={id} fdm={fdm} u={u} onDone={setU} onClose={close} />}
    </div>
  );
}

/** Bobine nell'AMS o sulle testine; il porta-bobina singolo non conta. */
export function LoadedSpools({ id }: { id: string }) {
  const { t } = useTranslation();
  const read = useCallback(() => api.printerFilaments(id).then((r) => r.filaments), [id]);
  const [all] = usePoll<Loaded>(read);
  const list = (all ?? []).filter((s) => !s.external && s.slot !== null);
  if (!list.length) return null;
  const many = list.some((s) => /^AMS [2-9]/.test(s.label));
  return (
    <section className="m-section">
      <h2>{t("Bobine caricate")}</h2>
      <ul className="m-loaded">
        {list.map((s) => (
          <li key={s.slot} title={t(s.label)}>
            <i className="m-swatch" style={{ background: s.color ?? "transparent" }} />
            <strong>{s.type}</strong>
            <small className="muted">{many ? s.label.replace(" · slot ", "·") : (s.slot ?? 0) + 1}</small>
          </li>
        ))}
      </ul>
    </section>
  );
}
