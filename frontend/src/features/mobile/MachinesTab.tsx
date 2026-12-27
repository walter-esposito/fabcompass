import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import type { Overview, OverviewMachine } from "../../api/client";
import { Running, StatePill } from "../queue/QueueBoard";
import { isBusy } from "../queue/overview";
import { Gear } from "./CalibPage";

export default function MachinesTab({ data }: { data: Overview }) {
  const { t } = useTranslation();
  const weight = (m: OverviewMachine) =>
    ["error", "attention"].includes(m.status.state) ? 0 : isBusy(m.status) ? 1 : m.status.state === "idle" ? 2 : 3;
  const list = [...data.machines].sort((a, b) => weight(a) - weight(b));
  return (
    <>
      <h1>{t("Macchine")}</h1>
      {!list.length && (
        <p>
          {t("Non hai ancora scelto le tue macchine.")} <Link to="/profiles">{t("Aggiungile dai Profili")}</Link>
        </p>
      )}
      <div className="q-board">
        {list.map((m) => {
          const s = m.status;
          const n = data.queues[m.id]?.length ?? 0;
          return (
            <div key={m.id} className="m-card">
            <Link to={`/m/macchine/${encodeURIComponent(m.id)}`} className={`q-card m-machine m-${m.process}`}>
              <div className="q-head">
                <h2>{m.name}</h2>
                <StatePill m={m} />
              </div>
              <Running m={m} />
              {(s.state === "error" || s.state === "attention") && s.detail && <span className="m-alert">{s.detail}</span>}
              <div className="q-meta">
                {typeof s.nozzle_temp === "number" && <span>{t("Ugello {{n}}°", { n: Math.round(s.nozzle_temp) })}</span>}
                {typeof s.bed_temp === "number" && <span>{t("Piatto {{n}}°", { n: Math.round(s.bed_temp) })}</span>}
                {n > 0 && <span>{t("{{n}} in coda", { n })}</span>}
              </div>
            </Link>
            <Gear m={m} />
            </div>
          );
        })}
      </div>
    </>
  );
}
