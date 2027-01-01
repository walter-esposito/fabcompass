import { useEffect, useState } from "react";
import { api, type NotifyInfo } from "../../api/client";

// Un solo giro di letture per campanella, avvisi a comparsa e pagina.

const SEEN = "fabcompass.avvisi.visti";
let info: NotifyInfo | null = null;
let timer = 0;
const users = new Set<() => void>();
const tell = () => users.forEach((f) => f());

export function setNotify(d: NotifyInfo): void {
  info = d;
  tell();
}

export async function refreshNotify(): Promise<void> {
  try {
    setNotify(await api.notify());
  } catch {
    /* PC spento: lo dice già la pagina */
  }
}

const tick = () => {
  if (!document.hidden) void refreshNotify();
};

export const lastSeen = () => Number(localStorage.getItem(SEEN) ?? 0);
export function markSeen(): void {
  const last = info?.events[0]?.id ?? 0;
  if (last > lastSeen()) {
    localStorage.setItem(SEEN, String(last));
    tell();
  }
}

export function useNotify(): { info: NotifyInfo | null; unseen: number } {
  const [, force] = useState(0);
  useEffect(() => {
    const f = () => force((n) => n + 1);
    users.add(f);
    if (users.size === 1) {
      tick();
      timer = window.setInterval(tick, 15000);
      document.addEventListener("visibilitychange", tick);
    }
    return () => {
      users.delete(f);
      if (!users.size) {
        window.clearInterval(timer);
        document.removeEventListener("visibilitychange", tick);
      }
    };
  }, []);
  const seen = lastSeen();
  return { info, unseen: info?.events.filter((e) => e.id > seen).length ?? 0 };
}
