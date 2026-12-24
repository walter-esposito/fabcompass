import { useTranslation } from "react-i18next";
import { useOverview } from "./overview";
import QueueBoard from "./QueueBoard";

export default function QueuePage() {
  const { t } = useTranslation();
  const { data, error, refresh } = useOverview();
  return (
    <div className="page">
      <h1>{t("Code di stampa")}</h1>
      {error && <div className="status-err">{error}</div>}
      {data ? <QueueBoard data={data} refresh={() => void refresh()} /> : !error && <p className="muted">{t("Cerco le macchine…")}</p>}
    </div>
  );
}
