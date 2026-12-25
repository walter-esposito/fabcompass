import { useEffect } from "react";
import pkg from "../../../package.json";
import { api } from "../../api/client";

const KEY = "fabcompass.ricaricata";

// L'app sulla schermata Home dell'iPhone resta in memoria per giorni: dopo un
// aggiornamento del PC mostrerebbe ancora la pagina vecchia. Quando torna in
// vista si confronta la versione e, se è cambiata, si ricarica (una volta sola).
export default function useFreshVersion(on: boolean): void {
  useEffect(() => {
    if (!on || !import.meta.env.PROD) return;
    const check = async () => {
      if (document.hidden) return;
      try {
        const { version } = await api.health();
        if (!version || version === pkg.version || sessionStorage.getItem(KEY) === version) return;
        sessionStorage.setItem(KEY, version);
        window.location.reload();
      } catch {
        /* PC spento o senza rete: si riprova alla prossima */
      }
    };
    void check();
    document.addEventListener("visibilitychange", check);
    const id = window.setInterval(() => void check(), 60000);
    return () => {
      document.removeEventListener("visibilitychange", check);
      window.clearInterval(id);
    };
  }, [on]);
}
