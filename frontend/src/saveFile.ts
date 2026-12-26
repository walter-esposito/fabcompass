// Salvare o mandare un file dal telefono (2026-12-26). Nell'app messa sulla
// schermata Home dell'iPhone un PDF aperto non ha né «Condividi» né «Stampa», e
// i download si perdono: si usa il menu di condivisione del telefono (Salva
// immagine, Stampa, Salva su File, WhatsApp…). Serve https, che con Tailscale c'è.

export function canShare(file: File): boolean {
  try {
    return !!navigator.canShare?.({ files: [file] });
  } catch {
    return false;
  }
}

export function download(file: File) {
  const url = URL.createObjectURL(file);
  const a = document.createElement("a");
  a.href = url;
  a.download = file.name;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Va chiamata subito dentro il tocco, con il file già pronto. */
export async function share(file: File): Promise<void> {
  if (!canShare(file)) return download(file);
  try {
    await navigator.share({ files: [file] });
  } catch (e) {
    // chiuso dall'utente: va bene così
    if ((e as Error)?.name !== "AbortError") download(file);
  }
}
