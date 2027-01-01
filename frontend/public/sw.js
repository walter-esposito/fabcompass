// Notifiche sul telefono (2027-01-01). Solo questo: le pagine arrivano sempre
// dal PC, qui non si salva niente.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (e) => {
  let m = {};
  try {
    m = e.data.json();
  } catch {
    /* messaggio vuoto: iOS vuole comunque una notifica */
  }
  e.waitUntil(
    self.registration.showNotification(m.title || "FabCompass", {
      body: m.body || "",
      tag: m.tag,
      icon: "/app-icon-192.png",
      data: { url: m.url || "/m/notifiche" },
    }),
  );
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || "/m/notifiche", self.location.origin);
  if (url.origin !== self.location.origin) return;
  e.waitUntil(
    (async () => {
      const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      if (open.length) {
        open[0].postMessage({ go: url.pathname });
        return open[0].focus();
      }
      return self.clients.openWindow(url.href);
    })(),
  );
});
