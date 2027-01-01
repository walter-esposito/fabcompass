import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import type { NotifyEvent } from "../../api/client";
import { lastSeen, useNotify } from "./useNotify";
import "./notify.css";

export const eventText = (e: NotifyEvent, lang: string) => (lang.startsWith("en") ? e.en : e.it);
export const eventPath = (e: NotifyEvent, phone: boolean) =>
  phone ? `/m/macchine/${encodeURIComponent(e.machine_id)}` : e.process === "cnc" ? "/cnc" : e.process === "laser" ? "/laser" : "/fdm";

/** Campanella con il numero di avvisi non ancora visti. */
export function Bell() {
  const { t } = useTranslation();
  const { unseen } = useNotify();
  return (
    <Link to="/m/notifiche" className="nt-bell" aria-label={unseen ? t("Notifiche: {{n}} nuove", { n: unseen }) : t("Notifiche")}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z M10 21h4" />
      </svg>
      {unseen > 0 && <b>{unseen > 9 ? "9+" : unseen}</b>}
    </Link>
  );
}

export function UnseenBadge() {
  const { unseen } = useNotify();
  return unseen ? <b className="nt-badge">{unseen > 9 ? "9+" : unseen}</b> : null;
}

/** Avviso a comparsa quando succede qualcosa con la pagina aperta. */
export default function AlertToasts({ phone }: { phone: boolean }) {
  const { t, i18n } = useTranslation();
  const { info } = useNotify();
  const nav = useNavigate();
  const { pathname } = useLocation();
  const [shown, setShown] = useState<NotifyEvent | null>(null);
  const known = useRef<number | null>(null);
  const last = info?.events[0];

  useEffect(() => {
    if (!info) return;
    const before = known.current;
    known.current = Math.max(before ?? 0, last?.id ?? 0);
    // appena aperta: quelli vecchi li dice la campanella
    if (before === null || !last || last.id <= before || last.id <= lastSeen() || pathname.endsWith("/notifiche")) return;
    setShown(last);
  }, [info, last, pathname]);

  useEffect(() => {
    if (!shown) return;
    const id = window.setTimeout(() => setShown(null), 15000);
    return () => window.clearTimeout(id);
  }, [shown]);

  // toccata una notifica con FabCompass già aperto
  useEffect(() => {
    const sw = navigator.serviceWorker;
    if (!sw) return;
    const on = (e: MessageEvent) => {
      const go = (e.data as { go?: unknown })?.go;
      if (typeof go === "string" && go.startsWith("/") && !go.startsWith("//")) nav(go);
    };
    sw.addEventListener("message", on);
    return () => sw.removeEventListener("message", on);
  }, [nav]);

  if (!shown || pathname.endsWith("/notifiche")) return null;
  const x = eventText(shown, i18n.language);
  return (
    <div className={`nt-toast nt-${shown.kind}`} role="alert">
      <button
        type="button"
        className="nt-toast-go"
        onClick={() => {
          setShown(null);
          nav(eventPath(shown, phone));
        }}
      >
        <strong>{x.title}</strong>
        <span>{x.body}</span>
      </button>
      <button type="button" className="nt-x" aria-label={t("Chiudi")} onClick={() => setShown(null)}>
        ✕
      </button>
    </div>
  );
}
