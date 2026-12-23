// Programma installato (beta, 2026-12-01): nella finestra di FabCompass i link
// esterni si aprirebbero in una finestrella senza barra dell'indirizzo; qui
// li mandiamo al browser di sistema (POST /api/open-url). Nel browser
// normale (sviluppo) non cambia niente: il motore dice "desktop" solo se e'
// il programma impacchettato.

function onClick(e: MouseEvent) {
  if (e.defaultPrevented || e.button !== 0) return;
  const a = (e.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
  if (!a) return;
  let url: URL;
  try {
    url = new URL(a.href, window.location.href);
  } catch {
    return;
  }
  if (!/^https?:$/.test(url.protocol) || url.origin === window.location.origin) return;
  e.preventDefault();
  void fetch("/api/open-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url: url.href }),
  });
}

/** false se la pagina è aperta dal telefono (Tailscale) e non sul PC del motore */
export const ON_THIS_PC = ["127.0.0.1", "localhost"].includes(window.location.hostname);

export function setupDesktopLinks() {
  // dal telefono (Tailscale) i link si aprono sul telefono, non sul PC del motore
  if (!ON_THIS_PC) return;
  fetch("/health")
    .then((r) => r.json())
    .then((h: { desktop?: boolean }) => {
      if (h.desktop) document.addEventListener("click", onClick, true);
    })
    .catch(() => {
      /* motore non raggiungibile: niente da fare */
    });
}
