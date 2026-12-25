import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { useVisible } from "../queue/overview";

const POLL_MS = 5000;

// Luce della stampante: si rilegge ogni pochi secondi, perché può cambiare da
// sola (la Kobra X la accende quando parte il video) o dallo schermo.
export default function usePrinterLight(id: string, enabled = true) {
  const visible = useVisible();
  const [light, setLight] = useState<{ supported: boolean; on: boolean | null } | null>(null);
  const [busy, setBusy] = useState(false);
  // una lettura partita prima di un comando non ne sovrascrive il risultato
  const seq = useRef(0);

  useEffect(() => {
    setLight(null);
    setBusy(false);
  }, [id, enabled]);

  useEffect(() => {
    if (!enabled || !visible) return;
    let timer = 0;
    let alive = true;
    const read = async () => {
      const n = seq.current;
      let supported = true;
      try {
        const r = await api.printerLight(id);
        supported = r.supported;
        if (alive && n === seq.current) setLight((old) => (!r.supported && old?.supported ? old : { supported: r.supported, on: r.on }));
      } catch {
        /* stampante spenta: si riprova */
      }
      // senza luce comandabile (o spenta) si chiede più di rado
      if (alive) timer = window.setTimeout(() => void read(), supported ? POLL_MS : POLL_MS * 6);
    };
    void read();
    return () => {
      alive = false;
      seq.current++;
      window.clearTimeout(timer);
    };
  }, [id, enabled, visible]);

  const toggle = useCallback(async () => {
    const n = ++seq.current;
    setBusy(true);
    try {
      const r = await api.setPrinterLight(id, !light?.on);
      if (n === seq.current) setLight({ supported: true, on: r.on });
    } finally {
      seq.current++;
      setBusy(false);
    }
  }, [id, light?.on]);

  return { light, busy, toggle };
}
