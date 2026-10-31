import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type { FdmJob } from "./types";

// Polling job FDM: l'engine risponde 202 (status "draft") e un worker
// in background porta lo job a "ready" (gcode_path) oppure "error"
// (job.error). Timeout engine 600 s: il timeout client lascia un
// margine (620 s). Condiviso da FdmPage/ImportPage/SitesPage (prima
// triplicato): ticker ("Sto sliceando… (Xs)") e loop di polling vivono
// qui, gli update finali di job/preview/gcode stanno nel chiamante
// (onDone, con gli endpoint processuali).
const POLL_INTERVAL_MS = 1500;
const POLL_TIMEOUT_MS = 620000;

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export interface FdmPollingCallbacks {
  // Timeout client (engine non completato entro 620 s).
  onTimeout: () => void;
  // Errore di polling (rete ecc.): messaggio estratto dall'Error.
  onError: (message: string) => void;
  // Job finale (ready o error): il chiamante carica preview + gcode
  // se serve (async, atteso prima che poll risolva).
  onDone: (job: FdmJob) => Promise<void> | void;
}

export function useFdmPolling() {
  const [elapsed, setElapsed] = useState(0);
  // Guardia unmount: ferma il ticker e il loop di polling se la pagina
  // viene abbandonata durante lo slicing (StrictMode-safe: al rimount
  // lo stato riparte da zero).
  const alive = useRef(true);
  const ticker = useRef<number | null>(null);

  const stopTicker = useCallback(() => {
    if (ticker.current !== null) {
      window.clearInterval(ticker.current);
      ticker.current = null;
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      stopTicker();
    };
  }, [stopTicker]);

  const poll = useCallback(
    (id: string, cb: FdmPollingCallbacks): Promise<void> => {
      stopTicker();
      const start = Date.now();
      // Contatore dei secondi trascorsi ("Sto sliceando… (Xs)").
      ticker.current = window.setInterval(() => {
        if (!alive.current) return;
        setElapsed(Math.floor((Date.now() - start) / 1000));
      }, 1000);
      return (async () => {
        try {
          let j = await api.fdmJob(id);
          while (j.status !== "ready" && j.status !== "error") {
            if (!alive.current) return;
            if (Date.now() - start >= POLL_TIMEOUT_MS) {
              cb.onTimeout();
              return;
            }
            await sleep(POLL_INTERVAL_MS);
            if (!alive.current) return;
            j = await api.fdmJob(id);
          }
          if (!alive.current) return;
          await cb.onDone(j);
        } catch (e) {
          cb.onError(e instanceof Error ? e.message : String(e));
        } finally {
          stopTicker();
        }
      })();
    },
    [stopTicker],
  );

  const resetElapsed = useCallback(() => setElapsed(0), []);

  return { poll, elapsed, resetElapsed };
}