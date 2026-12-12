import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type Outcome, type OutcomeRating } from "../api/client";

// «Com'è andata?» dopo un lavoro (2026-12-12): il voto resta sul PC
// (engine services/outcomes.py); se l'utente vuole, apre nel browser una
// segnalazione su GitHub già compilata (da controllare prima di inviarla).
// Servono soprattutto le prove su macchine che chi scrive FabCompass non ha.

const REPO = "https://github.com/walter-esposito/fabcompass";

const RATINGS: { id: OutcomeRating; label: string }[] = [
  { id: "bene", label: "😀 Bene" },
  { id: "cosi_cosi", label: "😐 Così così" },
  { id: "male", label: "😞 Male" },
];

const RATING_EN: Record<OutcomeRating, string> = { bene: "good", cosi_cosi: "so-so", male: "bad" };

export default function JobFeedback({
  process,
  machineId,
  jobId,
  what,
}: {
  process: "fdm" | "cnc" | "laser";
  machineId: string;
  jobId?: string;
  what?: string;
}) {
  const { t } = useTranslation();
  const [rating, setRating] = useState<OutcomeRating | null>(null);
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState<{ machine: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [count, setCount] = useState<number>(0);
  const [recent, setRecent] = useState<Outcome[]>([]);
  const [version, setVersion] = useState("");

  useEffect(() => {
    setSaved(null);
    setRating(null);
    setNote("");
    api
      .outcomeList(machineId)
      .then((r) => {
        setCount(r.summary.bene + r.summary.cosi_cosi + r.summary.male);
        setRecent(r.items.slice(0, 3));
      })
      .catch(() => setCount(0));
    api
      .health()
      .then((h) => setVersion(h.version ?? ""))
      .catch(() => undefined);
  }, [machineId, jobId]);

  async function save() {
    if (!rating) return;
    setErr(null);
    try {
      const r = await api.outcomeAdd({ process, machine_id: machineId, rating, note, job_id: jobId, what });
      setSaved({ machine: r.machine });
      setCount((c) => c + 1);
      setRecent((x) => [r, ...x].slice(0, 3));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  function issueUrl(): string {
    const title = `[${process}] ${saved?.machine ?? machineId}: ${RATING_EN[rating ?? "bene"]}`;
    const body = [
      `**FabCompass**: ${version || "?"}`,
      `**Process / Processo**: ${process}`,
      `**Machine / Macchina**: ${saved?.machine ?? machineId} (\`${machineId}\`)`,
      what ? `**Job / Lavoro**: ${what}` : "",
      `**Result / Com'è andata**: ${RATING_EN[rating ?? "bene"]}`,
      "",
      note || "(scrivi qui cosa è successo / describe what happened)",
      "",
      "<!-- Se puoi, allega una foto del pezzo. / If you can, attach a photo of the piece. -->",
    ]
      .filter((x) => x !== "")
      .join("\n");
    return `${REPO}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}`;
  }

  return (
    <details className="guided-help job-feedback">
      <summary>
        <strong>{t("Com'è andata?")}</strong>{" "}
        <span className="muted small">
          {count
            ? t("(su questa macchina hai già segnato {{n}} lavori)", { n: count })
            : t("(dopo il lavoro: aiuta te e FabCompass)")}
        </span>
      </summary>
      {saved ? (
        <div>
          <div className="status-ok">{t("Segnato sul tuo PC: la prossima volta lo ritrovi qui.")}</div>
          <p className="small">
            {t(
              "Se vuoi, raccontalo anche su GitHub: si apre la pagina con il testo già scritto, che puoi correggere prima di inviarlo (serve un account GitHub, gratuito). Le prove su macchine diverse aiutano tutti.",
            )}
          </p>
          <a className="btn btn-secondary" href={issueUrl()} target="_blank" rel="noreferrer">
            {t("Raccontalo su GitHub")}
          </a>
        </div>
      ) : (
        <div>
          <div className="conn-actions">
            {RATINGS.map((r) => (
              <button
                key={r.id}
                className={rating === r.id ? "btn btn-primary" : "btn btn-secondary"}
                onClick={() => setRating(r.id)}
              >
                {t(r.label)}
              </button>
            ))}
          </div>
          <label className="small">
            {t("Una nota per la prossima volta (facoltativa)")}
            <textarea
              rows={2}
              value={note}
              maxLength={2000}
              onChange={(e) => setNote(e.target.value)}
              placeholder={t("Per esempio: bordi bruciati, servivano due passate, supporti difficili da staccare…")}
            />
          </label>
          <button className="btn btn-secondary" disabled={!rating} onClick={() => void save()}>
            {t("Segna")}
          </button>
          {err && <div className="status-warn">{err}</div>}
        </div>
      )}
      {recent.length > 0 && (
        <div className="small">
          <div className="muted">{t("Le ultime prove su questa macchina")}</div>
          <ul>
            {recent.map((o) => (
              <li key={`${o.t}-${o.job_id}`}>
                {new Date(o.t * 1000).toLocaleDateString()} · {t(RATINGS.find((r) => r.id === o.rating)?.label ?? o.rating)}
                {o.what ? ` · ${o.what}` : ""}
                {o.note ? ` — ${o.note}` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
    </details>
  );
}
