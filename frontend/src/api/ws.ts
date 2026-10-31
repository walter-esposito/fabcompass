// Client WebSocket verso l'engine per lo streaming dello stato dei job (fase 1).
// Per ora l'engine espone solo REST; questo client e' pronto per quando
// sara' disponibile un endpoint streaming (es. /api/cnc/jobs/{id}/stream).

export interface WsHandlers {
  onOpen?: (e: Event) => void;
  onClose?: (e: CloseEvent) => void;
  onMessage?: (data: unknown) => void;
  onError?: (e: Event) => void;
}

export function connectJobSocket(jobId: string, handlers: WsHandlers): () => void {
  const base = import.meta.env.VITE_ORCA_ENGINE_WS ?? "ws://127.0.0.1:8000";
  const url = `${base}/api/cnc/jobs/${encodeURIComponent(jobId)}/stream`;
  const ws = new WebSocket(url);
  ws.onopen = handlers.onOpen ?? null;
  ws.onclose = handlers.onClose ?? null;
  ws.onerror = handlers.onError ?? null;
  ws.onmessage = (ev: MessageEvent) => {
    try {
      handlers.onMessage?.(JSON.parse(ev.data as string));
    } catch {
      handlers.onMessage?.(ev.data);
    }
  };
  return () => ws.close();
}
