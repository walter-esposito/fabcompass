import { Link, Navigate, NavLink, Route, Routes } from "react-router-dom";
import { useTranslation } from "react-i18next";
import LanguageSwitcher from "../../components/LanguageSwitcher";
import QueueBoard from "../queue/QueueBoard";
import { useOverview } from "../queue/overview";
import MachineDetail from "./MachineDetail";
import MachinesTab from "./MachinesTab";
import PrintTab from "./PrintTab";
import StockTab from "./StockTab";
import "./mobile.css";

// Interfaccia per il telefono (2026-12-24): barra in basso e pagine corte.
// Le pagine complete del PC restano raggiungibili da «Altro».

const ICONS: Record<string, string> = {
  macchine: "M4 5h16v10H4z M8 19h8 M12 15v4",
  code: "M4 6h2 M9 6h11 M4 12h2 M9 12h11 M4 18h2 M9 18h11",
  stampa: "M12 4v16 M4 12h16",
  magazzino: "M4 8l8-4 8 4v8l-8 4-8-4z M4 8l8 4 8-4 M12 12v8",
  altro: "M5 12h.01 M12 12h.01 M19 12h.01",
};

const TABS: [string, string][] = [
  ["macchine", "Macchine"],
  ["code", "Code"],
  ["stampa", "Stampa"],
  ["magazzino", "Magazzino"],
  ["altro", "Altro"],
];

const FULL: { title: string; items: [string, string][] }[] = [
  { title: "Lavorare", items: [["/fdm", "Stampa 3D"], ["/cnc", "CNC"], ["/laser", "Laser"], ["/cerca", "Cerca modelli"], ["/importa", "Importa"]] },
  { title: "Imparare", items: [["/guida", "Guida"], ["/accademia", "Accademia"], ["/materiali", "Materiali"]] },
  { title: "Sistema", items: [["/magazzino", "Magazzino completo"], ["/profiles", "Profili"], ["/account", "Account portali"], ["/server", "Server e telefono"], ["/il-progetto", "Il progetto"]] },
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
      <main className="m-main">
        <Routes>
          <Route path="/m/macchine" element={data ? <MachinesTab data={data} /> : wait} />
          <Route path="/m/macchine/:id" element={data ? <MachineDetail data={data} refresh={reload} /> : wait} />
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
          <Route path="/m/magazzino" element={<StockTab />} />
          <Route path="/m/altro" element={<MoreTab />} />
          <Route path="*" element={<Navigate to="/m/macchine" replace />} />
        </Routes>
      </main>
      <nav className="m-tabs" aria-label={t("Menu")}>
        {TABS.map(([id, label]) => (
          <NavLink key={id} to={`/m/${id}`} className={({ isActive }) => (isActive ? "m-tab active" : "m-tab")}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d={ICONS[id]} />
            </svg>
            {t(label)}
            {id === "code" && queued > 0 && <b>{queued}</b>}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
