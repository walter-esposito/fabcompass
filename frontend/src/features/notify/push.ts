import i18n from "../../i18n";
import { api } from "../../api/client";

// Notifiche push di questo dispositivo. Il permesso si chiede solo dentro al
// tocco sul pulsante (regola di iOS), perciò il resto si prepara prima.

export type PushState = "desktop" | "install" | "insecure" | "unsupported" | "denied" | "off" | "on";

const isIos = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
const standalone = () => window.matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;
// la finestra del programma installato non riceve push: il PC mostra gli avvisi nella pagina
const inWindow = () => "webview" in ((window as { chrome?: object }).chrome ?? {}) || "__TAURI_INTERNALS__" in window;

const bytes = (b64: string) => Uint8Array.from(atob(b64.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const same = (a: ArrayBuffer | null | undefined, b: Uint8Array) => !!a && a.byteLength === b.length && new Uint8Array(a).every((v, i) => v === b[i]);

async function register(sub: PushSubscription): Promise<string> {
  const { endpoint, keys } = sub.toJSON();
  const r = await api.notifySubscribe({ endpoint: endpoint ?? "", keys: { p256dh: keys?.p256dh ?? "", auth: keys?.auth ?? "" }, lang: i18n.language?.startsWith("en") ? "en" : "it" });
  return r.id;
}

/** Com'è messo questo dispositivo; se è già attivo rinnova la registrazione. */
export async function pushStatus(key: string): Promise<{ state: PushState; id?: string }> {
  if (inWindow()) return { state: "desktop" };
  if (isIos() && !standalone()) return { state: "install" };
  if (!window.isSecureContext) return { state: "insecure" };
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return { state: "unsupported" };
  if (Notification.permission === "denied") return { state: "denied" };
  const reg = await navigator.serviceWorker.register("/sw.js");
  const sub = await reg.pushManager.getSubscription();
  if (!sub || Notification.permission !== "granted") return { state: "off" };
  // motore reinstallato: la chiave è cambiata e la vecchia registrazione non vale più
  if (!same(sub.options.applicationServerKey, bytes(key))) {
    await sub.unsubscribe();
    return { state: "off" };
  }
  return { state: "on", id: await register(sub) };
}

export async function pushOn(key: string): Promise<{ state: PushState; id?: string }> {
  const p = await Notification.requestPermission();
  if (p !== "granted") return { state: p === "denied" ? "denied" : "off" };
  await navigator.serviceWorker.register("/sw.js");
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
  return { state: "on", id: await register(sub) };
}

export async function pushOff(id?: string): Promise<void> {
  const reg = await navigator.serviceWorker.getRegistration();
  await (await reg?.pushManager.getSubscription())?.unsubscribe();
  if (id) await api.notifyRemove(id);
}
