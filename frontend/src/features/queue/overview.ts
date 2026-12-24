import { useCallback, useEffect, useRef, useState } from "react";
import type { TFunction } from "i18next";
import { api, type Overview, type OverviewStatus } from "../../api/client";

export const QUEUE_CHANGED = "orcaforge:queue";

// Stato di tutte le macchine e code, riletto ogni pochi secondi solo con la
// pagina in vista (telefono in tasca = nessuna richiesta).

export function useVisible(): boolean {
  const [v, setV] = useState(!document.hidden);
  useEffect(() => {
    const on = () => setV(!document.hidden);
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  return v;
}

export function useOverview(everyMs = 5000) {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const visible = useVisible();
  // una risposta vecchia non sovrascrive quella chiesta dopo
  const seq = useRef(0);
  const refresh = useCallback(async () => {
    const n = ++seq.current;
    try {
      const d = await api.overview();
      if (n !== seq.current) return;
      setData(d);
      setError("");
    } catch (e) {
      if (n === seq.current) setError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  useEffect(() => {
    if (!visible) return;
    let stop = false;
    let id = 0;
    const loop = async () => {
      await refresh();
      if (!stop) id = window.setTimeout(() => void loop(), everyMs);
    };
    void loop();
    const now = () => void refresh();
    window.addEventListener(QUEUE_CHANGED, now);
    return () => {
      stop = true;
      seq.current++;
      window.clearTimeout(id);
      window.removeEventListener(QUEUE_CHANGED, now);
    };
  }, [visible, refresh, everyMs]);
  return { data, error, refresh };
}

export const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function cleanName(name: string | null | undefined): string {
  return (name ?? "")
    .split(/[\\/]/)
    .pop()!
    .replace(/^fdm_[0-9a-f]{8}_/, "")
    .replace(/\.gcode(\.3mf)?$/i, "")
    // codice aggiunto da FabCompass al nome sulla stampante
    .replace(/_[0-9a-f]{8}$/, "");
}

export function fmtMin(m: number | null | undefined): string {
  if (m === null || m === undefined || m <= 0) return "";
  const tot = Math.max(1, Math.round(m));
  const h = Math.floor(tot / 60);
  return h ? `${h} h ${tot % 60} min` : `${tot} min`;
}

/** ora di fine: «16:40», col giorno se non è oggi */
export function endsAt(min: number, lang: string): string {
  const d = new Date(Date.now() + min * 60000);
  const hm = d.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? hm : `${d.toLocaleDateString(lang, { weekday: "short" })} ${hm}`;
}

export const grams = (g: number[] | null | undefined) => Math.round((g ?? []).reduce((a, b) => a + b, 0));

export function stateLabel(s: OverviewStatus, process: string, t: TFunction): string {
  switch (s.state) {
    case "idle":
      return process === "fdm" && s.detail === "stampa completata" ? t("Finita") : t("Libera");
    case "printing":
      return process === "fdm" ? t("In stampa") : t("Al lavoro");
    case "paused":
      return t("In pausa");
    case "cancelling":
      return t("Si sta fermando");
    case "attention":
      return t("Ha bisogno di te");
    case "error":
      return t("Errore");
    case "offline":
      return t("Spenta");
    default:
      return t("Da collegare");
  }
}

export const isBusy = (s: OverviewStatus) => ["printing", "paused", "cancelling", "attention"].includes(s.state);

// bobina scelta mentre si preparava la stampa, riproposta all'avvio
const slotKey = (jobId: string) => `fabcompass.slot.${jobId}`;
export function rememberSlot(jobId: string, slot: string) {
  try {
    localStorage.setItem(slotKey(jobId), slot);
  } catch {
    /* archivio del browser non disponibile */
  }
}
export function rememberedSlot(jobId: string): string | null {
  try {
    return localStorage.getItem(slotKey(jobId));
  } catch {
    return null;
  }
}
export function forgetSlot(jobId: string) {
  try {
    localStorage.removeItem(slotKey(jobId));
  } catch {
    /* archivio del browser non disponibile */
  }
}
