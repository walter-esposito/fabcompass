import { NavLink } from "react-router-dom";
import { useTranslation } from "react-i18next";
import "./mobile.css";

// I cinque pulsanti in basso, su ogni pagina del telefono (anche quelle complete).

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

export default function PhoneTabs({ queued = 0 }: { queued?: number }) {
  const { t } = useTranslation();
  return (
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
  );
}
