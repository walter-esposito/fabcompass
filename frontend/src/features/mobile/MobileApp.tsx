import { Link, Navigate, Route, Routes } from "react-router-dom";
import { useTranslation } from "react-i18next";
import LanguageSwitcher from "../../components/LanguageSwitcher";
import QueueBoard from "../queue/QueueBoard";
import { useOverview } from "../queue/overview";
import CalibPage from "./CalibPage";
import MachineDetail from "./MachineDetail";
import MachinesTab from "./MachinesTab";
import PhoneTabs from "./PhoneTabs";
import { Bell } from "../notify/Alerts";
import NotifyPage from "../notify/NotifyPage";
import PrintTab from "./PrintTab";
import ScanPage from "../scan/ScanPage";
import StockTab from "./StockTab";
import "./mobile.css";

// Interfaccia per il telefono (2026-12-24): barra in basso e pagine corte.
// Le pagine complete del PC restano raggiungibili da «Altro».

const FULL: { title: string; items: [string, string][] }[] = [
  { title: "Lavorare", items: [["/m/copia", "Copia un oggetto"], ["/fdm", "Stampa 3D"], ["/cnc", "CNC"], ["/laser", "Laser"], ["/cerca", "Cerca modelli"], ["/importa", "Importa"]] },
  { title: "Imparare", items: [["/guida", "Guida"], ["/accademia", "Accademia"], ["/materiali", "Materiali"]] },
  { title: "Sistema", items: [["/m/notifiche", "Notifiche"], ["/magazzino", "Magazzino completo"], ["/profiles", "Profili"], ["/account", "Account portali"], ["/server", "Server e telefono"], ["/il-progetto", "Il progetto"]] },
];

function MoreTab() {
  const { t } = useTranslation();
  return (
    <>
      <h1>{t("Altro")}</h1>
      <p className="muted">{t("Qui trovi le pagine complete, come sul PC.")}</p>
      {FULL.map((g) => (
        <section key={g.title} className="m-group">
          <h2>{t(g.title)}</h2>
          {g.items.map(([to, label]) => (
            <Link key={to} to={to} className="m-link">
              {t(label)} <span aria-hidden="true">›</span>
            </Link>
          ))}
        </section>
      ))}
      <LanguageSwitcher />
    </>
  );
}

export default function MobileApp() {
  const { t } = useTranslation();
  const { data, error, refresh } = useOverview();
  const reload = () => void refresh();
  const queued = Object.values(data?.queues ?? {}).reduce((a, q) => a + q.length, 0);
  const wait = <p className="muted">{t("Cerco le macchine…")}</p>;
  return (
    <div className="m-app">
      {error && (
        <div className="m-offline" role="status">
          {t("Il PC non risponde: controlla che sia acceso e che Tailscale sia attivo sul telefono.")}
        </div>
      )}
      <Bell />
      <main className="m-main">
        <Routes>
          <Route path="/m/macchine" element={data ? <MachinesTab data={data} /> : wait} />
          <Route path="/m/macchine/:id" element={data ? <MachineDetail data={data} refresh={reload} /> : wait} />
          <Route path="/m/macchine/:id/calibra" element={data ? <CalibPage data={data} /> : wait} />
          <Route
            path="/m/code"
            element={
              <>
                <h1>{t("Code")}</h1>
                {data ? <QueueBoard data={data} refresh={reload} /> : wait}
              </>
            }
          />
          <Route path="/m/stampa" element={data ? <PrintTab data={data} refresh={reload} /> : wait} />
          <Route path="/m/copia" element={<ScanPage phone />} />
          <Route path="/m/magazzino" element={<StockTab />} />
          <Route path="/m/notifiche" element={<NotifyPage phone />} />
          <Route path="/m/altro" element={<MoreTab />} />
          <Route path="*" element={<Navigate to="/m/macchine" replace />} />
        </Routes>
      </main>
      <PhoneTabs queued={queued} />
    </div>
  );
}
