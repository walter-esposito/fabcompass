import { useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "./api/client";
import LanguageSwitcher from "./components/LanguageSwitcher";
import AcademyPage from "./features/academy/AcademyPage";
import AboutPage from "./features/about/AboutPage";
import AccountPage from "./features/account/AccountPage";
import MaterialsPage from "./features/materials/MaterialsPage";
import CncPage from "./features/cnc/CncPage";
import CompatibilityPage from "./features/compat/CompatibilityPage";
import FdmPage from "./features/fdm/FdmPage";
import GuidaPage from "./features/guida/GuidaPage";
import FirstRun from "./features/guida/FirstRun";
import WhatsNew from "./components/WhatsNew";
import ImportPage from "./features/import/ImportPage";
import LaserPage from "./features/laser/LaserPage";
import ProfilesPage from "./features/profiles/ProfilesPage";
import SitesPage from "./features/sites/SitesPage";
import InventoryPage from "./features/inventory/InventoryPage";
import ScanPage from "./features/scan/ScanPage";
import ServerPage from "./features/server/ServerPage";
import IntentSearch from "./features/guida/IntentSearch";
import QueuePage from "./features/queue/QueuePage";
import AlertToasts, { UnseenBadge } from "./features/notify/Alerts";
import NotifyPage from "./features/notify/NotifyPage";
import MobileApp from "./features/mobile/MobileApp";
import PhoneTabs from "./features/mobile/PhoneTabs";
import useIsPhone from "./features/mobile/useIsPhone";
import useFreshVersion from "./features/mobile/useFreshVersion";

type NavItem = { to: string; label: string };
type NavGroup = { title: string; items: NavItem[] };

const NAV_GROUPS: NavGroup[] = [
  {
    title: "Inizio",
    items: [
      { to: "/guida", label: "Guida" },
      { to: "/accademia", label: "Accademia" },
      { to: "/materiali", label: "Materiali" },
    ],
  },
  {
    title: "Produzione",
    items: [
      { to: "/cnc", label: "CNC" },
      { to: "/laser", label: "Laser" },
      { to: "/fdm", label: "Stampa 3D" },
      { to: "/copia", label: "Copia un oggetto" },
      { to: "/code", label: "Code di stampa" },
      { to: "/notifiche", label: "Notifiche" },
    ],
  },
  {
    title: "Risorse",
    items: [
      { to: "/cerca", label: "Cerca" },
      { to: "/importa", label: "Importa" },
      { to: "/magazzino", label: "Magazzino" },
    ],
  },
  {
    title: "Sistema",
    items: [
      { to: "/profiles", label: "Profili" },
      { to: "/compatibilita", label: "Compatibilità" },
      { to: "/account", label: "Account portali" },
      { to: "/server", label: "Server e telefono" },
      { to: "/il-progetto", label: "Il progetto" },
    ],
  },
];

// Versione nuova (2026-12-12): l'aggiornamento lo fa la finestra di
// FabCompass all'avvio; qui solo l'avviso per chi la tiene aperta a lungo.
function UpdateNotice() {
  const { t } = useTranslation();
  const [info, setInfo] = useState<{ latest: string | null; available: boolean; url: string } | null>(null);
  useEffect(() => {
    let mounted = true;
    const check = () =>
      api
        .updateCheck()
        .then((r) => mounted && setInfo(r))
        .catch(() => undefined);
    void check();
    const id = setInterval(check, 6 * 3600 * 1000);
    return () => {
      mounted = false;
      clearInterval(id);
    };
  }, []);
  if (!info?.available || !info.latest) return null;
  return (
    <div className="update-notice" role="status">
      <strong>{t("È uscita FabCompass {{v}}", { v: info.latest })}</strong>
      <span>{t("Chiudi e riapri FabCompass: ti chiederà di aggiornare. Oppure scaricala dalla pagina del rilascio.")}</span>
      <a href={info.url} target="_blank" rel="noreferrer">
        {t("Pagina del rilascio")}
      </a>
    </div>
  );
}

function EngineStatus() {
  const { t } = useTranslation();
  const [alive, setAlive] = useState<boolean | null>(null);
  useEffect(() => {
    let mounted = true;
    const check = async () => {
      try {
        await api.health();
        if (mounted) setAlive(true);
      } catch {
        if (mounted) setAlive(false);
      }
    };
    void check();
    const id = setInterval(() => void check(), 10000);
    return () => {
      mounted = false;
      clearInterval(id);
    };
  }, []);
  return (
    <div
      className={
        alive ? "engine-status engine-state-online" : "engine-status engine-state-offline"
      }
    >
      <span className={alive ? "status-dot status-dot-ok" : "status-dot status-dot-err"} />
      {alive ? t("Motore di calcolo online") : t("Motore di calcolo offline")}
    </div>
  );
}

// "Cosa vuoi fare?" da ogni pagina: pulsante nella barra laterale o Ctrl+K.
function IntentModal() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((v) => !v);
      } else if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <>
      <button type="button" className="btn btn-secondary intent-open" onClick={() => setOpen(true)} title="Ctrl+K">
        🔎 {t("Cosa vuoi fare?")}
      </button>
      {open && (
        <div className="intent-modal-back" onClick={() => setOpen(false)}>
          <div className="intent-modal" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
            <IntentSearch autoFocus onGo={() => setOpen(false)} />
            <p className="muted small">{t("Esc per chiudere · Ctrl+K per riaprire da qualsiasi pagina")}</p>
          </div>
        </div>
      )}
    </>
  );
}

// Sul telefono «/» e «/m/…» sono l'interfaccia con la barra in basso; le
// pagine complete restano tutte, con la stessa barra in basso.
export default function App() {
  const phone = useIsPhone();
  useFreshVersion(phone);
  const { pathname } = useLocation();
  // chi riapre la scheda rimasta sulla vecchia pagina iniziale
  const [first] = useState(pathname);
  const [moved, setMoved] = useState(false);
  useEffect(() => {
    if (pathname !== first) setMoved(true);
  }, [pathname, first]);
  const inMobile = pathname === "/" || pathname === "/m" || pathname.startsWith("/m/");
  if (phone && !moved && pathname === "/guida") return <Navigate to="/m/macchine" replace />;
  return (
    <>
      {phone && inMobile ? <MobileApp /> : <FullApp phone={phone} />}
      <AlertToasts phone={phone} />
    </>
  );
}

function FullApp({ phone }: { phone: boolean }) {
  const { t } = useTranslation();
  // schermi stretti: la barra laterale diventa una testata con il menu a comparsa
  const [menu, setMenu] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setMenu(false), [pathname]);
  return (
    <div className={phone ? "app app-phone" : "app"}>
      <aside className={menu ? "sidebar menu-open" : "sidebar"}>
        <div className="brand">
          <span className="brand-dot" aria-hidden="true" />
          FabCompass
          <button
            type="button"
            className="btn btn-secondary menu-toggle"
            aria-expanded={menu}
            onClick={() => setMenu((v) => !v)}
          >
            ☰ {t("Menu")}
          </button>
        </div>
        <IntentModal />
        <nav className="nav">
          {NAV_GROUPS.map((g) => (
            <div className="nav-group" key={g.title}>
              <div className="nav-group-label">{t(g.title)}</div>
              {g.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) => (isActive ? "side-link active" : "side-link")}
                >
                  {t(item.label)}
                  {item.to === "/notifiche" && <UnseenBadge />}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-footer">
          <EngineStatus />
          <UpdateNotice />
          <NavLink to="/il-progetto" className={({ isActive }) => (isActive ? "free-link active" : "free-link")}>
            ♥ {t("Gratis, per sempre")}
          </NavLink>
          <LanguageSwitcher />
        </div>
      </aside>
      <main className="content">
        <FirstRun />
        <WhatsNew />
        <Routes>
          <Route path="/" element={<Navigate to="/guida" replace />} />
          <Route path="/guida" element={<GuidaPage />} />
          <Route path="/accademia" element={<AcademyPage />} />
          <Route path="/materiali" element={<MaterialsPage />} />
          <Route path="/cnc" element={<CncPage />} />
          <Route path="/laser" element={<LaserPage />} />
          <Route path="/fdm" element={<FdmPage />} />
          <Route path="/copia" element={phone ? <Navigate to="/m/copia" replace /> : <ScanPage />} />
          <Route path="/m/copia" element={<Navigate to="/copia" replace />} />
          <Route path="/code" element={<QueuePage />} />
          <Route path="/notifiche" element={phone ? <Navigate to="/m/notifiche" replace /> : <NotifyPage />} />
          <Route path="/m/notifiche" element={<Navigate to="/notifiche" replace />} />
          <Route path="/m/*" element={<Navigate to="/guida" replace />} />
          <Route path="/cerca" element={<SitesPage />} />
          <Route path="/importa" element={<ImportPage />} />
          <Route path="/magazzino" element={<InventoryPage />} />
          <Route path="/profiles" element={<ProfilesPage />} />
          <Route path="/compatibilita" element={<CompatibilityPage />} />
          <Route path="/account" element={<AccountPage />} />
          <Route path="/server" element={<ServerPage />} />
          <Route path="/il-progetto" element={<AboutPage />} />
        </Routes>
      </main>
      {phone && <PhoneTabs />}
    </div>
  );
}