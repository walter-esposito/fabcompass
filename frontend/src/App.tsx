import { Navigate, NavLink, Route, Routes } from "react-router-dom";
import { useTranslation } from "react-i18next";
import LanguageSwitcher from "./components/LanguageSwitcher";
import AcademyPage from "./features/academy/AcademyPage";
import AccountPage from "./features/account/AccountPage";
import MaterialsPage from "./features/materials/MaterialsPage";
import CncPage from "./features/cnc/CncPage";
import CompatibilityPage from "./features/compat/CompatibilityPage";
import FdmPage from "./features/fdm/FdmPage";
import GuidaPage from "./features/guida/GuidaPage";
import ImportPage from "./features/import/ImportPage";
import LaserPage from "./features/laser/LaserPage";
import ProfilesPage from "./features/profiles/ProfilesPage";
import SitesPage from "./features/sites/SitesPage";
import InventoryPage from "./features/inventory/InventoryPage";

const NAV = [
  { to: "/guida", label: "Guida" },
  { to: "/accademia", label: "Accademia" },
  { to: "/materiali", label: "Materiali" },
  { to: "/cnc", label: "CNC" },
  { to: "/laser", label: "Laser" },
  { to: "/fdm", label: "FDM" },
  { to: "/importa", label: "Importa" },
  { to: "/cerca", label: "Cerca" },
  { to: "/profiles", label: "Profili" },
  { to: "/magazzino", label: "Magazzino" },
  { to: "/compatibilita", label: "Compatibilità" },
  { to: "/account", label: "Account portali" },
];

export default function App() {
  const { t } = useTranslation();
  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">OrcaForge</span>
        <nav className="nav">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              className={({ isActive }) => (isActive ? "active" : "")}
            >
              {t(n.label)}
            </NavLink>
          ))}
        </nav>
        <LanguageSwitcher />
      </header>
      <main className="content">
        <Routes>
          <Route path="/" element={<Navigate to="/guida" replace />} />
          <Route path="/guida" element={<GuidaPage />} />
          <Route path="/accademia" element={<AcademyPage />} />
          <Route path="/materiali" element={<MaterialsPage />} />
          <Route path="/cnc" element={<CncPage />} />
          <Route path="/laser" element={<LaserPage />} />
          <Route path="/fdm" element={<FdmPage />} />
          <Route path="/importa" element={<ImportPage />} />
          <Route path="/cerca" element={<SitesPage />} />
          <Route path="/profiles" element={<ProfilesPage />} />
          <Route path="/magazzino" element={<InventoryPage />} />
          <Route path="/compatibilita" element={<CompatibilityPage />} />
          <Route path="/account" element={<AccountPage />} />
        </Routes>
      </main>
    </div>
  );
}