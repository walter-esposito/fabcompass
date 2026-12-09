import { useTranslation } from "react-i18next";
import { api, type CncMachineStatus } from "../../api/client";

// «La sonda della Z1» (2026-11-25, richiesta dell'utente: come si usa la
// sonda e come la si vede dal software). Fonti:
// - Guida rapida ufficiale MakeraZ1 V2 (makera.com, sezioni 4.1 Cambio
//   utensile, 4.2 Bloccaggio e posizionamento, 4.5 Sonda cablata, 4.9 Asta
//   sonda 3D, 4.10 Indicazione di stato, 6 Il tuo primo progetto);
// - makera-z1-pendant (MIT) docs/DEVELOPMENT.md, verificato sulla Z1: nello
//   stato |T:attivo,lunghezza,richiesto|, utensile 0 = sonda cablata (laser),
//   9999 o >= 999990 = sonda 3D, -1 = pinza vuota durante il cambio; stato
//   "Tool" = la macchina aspetta il cambio utensile (Continua = M490.2,
//   gia' in FabCompass come «tool-confirm»).
// Qui FabCompass mostra e spiega; la tastatura la fa la macchina (Makera
// Studio / app Makera, o i lavori che la chiedono). Nessun movimento nuovo.

export function toolName(n: number | undefined, t: (s: string, o?: Record<string, unknown>) => string): string {
  if (n === undefined || !Number.isFinite(n)) return t("non letto");
  if (n < 0) return t("nessuno (pinza vuota)");
  if (n === 0) return t("la sonda cablata (utensile 0)");
  if (n === 9999 || n >= 999990) return t("la sonda 3D");
  return t("la fresa n. {{n}}", { n });
}

export default function Z1Probe({
  machineId,
  model = "Z1P",
  status,
  busy,
  run,
}: {
  machineId: string;
  // "Z1P" (Z1 / Z1 Pro), "C1" (Carvera), "CA1" (Carvera Air): le spiegazioni
  // passo passo qui sotto sono quelle della Z1; per le Carvera una sola nota
  model?: string;
  status: CncMachineStatus | null;
  busy: boolean;
  run: (fn: () => Promise<unknown>) => void;
}) {
  const { t } = useTranslation();
  const tool = status?.tool ?? null;
  const active = tool?.[0];
  const wanted = tool && tool.length > 2 ? tool[2] : undefined;
  const waiting = (status?.state ?? "").toLowerCase() === "tool";
  const isProbe = active === 0 || active === 9999 || (active !== undefined && active >= 999990);

  return (
    <div className="panel z1-probe">
      <h3>{model === "Z1P" ? t("La sonda della Z1") : t("La sonda")}</h3>

      <div className={"z1-probe-live" + (isProbe ? " is-probe" : "")}>
        <span className="muted small">{t("Ora nel mandrino c'è:")}</span>{" "}
        <strong>{status ? toolName(active, t) : t("non letto")}</strong>
        {isProbe && (
          <div className="small">
            {t("Con la sonda montata il mandrino non parte (la macchina lo rifiuta): prima di lavorare monta la fresa.")}
          </div>
        )}
      </div>

      {waiting && (
        <div className="status-warn">
          <div>
            {t("La macchina aspetta il cambio utensile: monta {{what}}, poi premi «Montato, continua» (oppure il Pulsante Principale sulla macchina).", {
              what: toolName(wanted, t),
            })}
          </div>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => run(() => api.cncToolConfirm(machineId))}>
            {t("Montato, continua")}
          </button>
          <div className="muted small">
            {t("Dopo la conferma la macchina misura da sola la lunghezza con il tastatore automatico (e, se è la sonda, la calibra).")}
          </div>
        </div>
      )}

      {model !== "Z1P" && (
        <div className="muted small">
          {model === "C1"
            ? t("Sulla Carvera la sonda 3D senza fili sta nella rastrelliera degli utensili: con il cambio utensile automatico la macchina la prende e la rimette da sola. Tienila carica.")
            : t("Sulla Carvera Air la sonda si monta a mano nel mandrino al posto della fresa; quando la macchina si ferma per il cambio, montala e premi «Montato, continua».")}{" "}
          {t("Serve per lo zero Z sulla superficie del pezzo e per la livellazione.")}
        </div>
      )}

      {model === "Z1P" && <>
      <details open={!isProbe}>
        <summary>{t("Cos'è e a cosa serve")}</summary>
        <ul>
          <li>
            {t("La sonda cablata è già montata sulla Z1 (preinstallata): si mette nel mandrino al posto della fresa, come un utensile. Tocca il pezzo e la macchina sa dov'è la sua superficie.")}
          </li>
          <li>
            {t("Serve per: lo zero Z sulla superficie del pezzo, la livellazione (misura se il pezzo è storto o non piatto) e la scansione dell'area di lavoro.")}
          </li>
          <li>
            {t("Lo zero X e Y lo dà la staffa a L: appoggi il pezzo contro la staffa nell'angolo di ancoraggio e la macchina usa l'angolo in basso a sinistra come zero. Con la sonda per la Z, il pezzo è posizionato in X, Y e Z senza misurare a mano.")}
          </li>
          <li>
            {t("Il tastatore automatico utensile (il sensore fisso della macchina) è un'altra cosa: dopo ogni cambio utensile misura quanto sporge la fresa, così la Z resta giusta anche cambiando fresa.")}
          </li>
        </ul>
      </details>

      <details>
        <summary>{t("Come si usa, passo passo")}</summary>
        <ol>
          <li>{t("Fissa il pezzo contro la staffa a L (perni da 4 mm e viti M5) e blocca l'angolo opposto con i morsetti superiori, senza stringere troppo.")}</li>
          <li>{t("Quando il software lo chiede (Makera Studio, l'app Makera o un lavoro che inizia con la tastatura), la macchina si ferma per il cambio utensile e la luce di stato indica «attesa utensile».")}</li>
          <li>{t("Togli la fresa: tieni il collare con la mano destra, premi la leva con la sinistra, sfila la fresa. Infila la sonda e rilascia la leva.")}</li>
          <li>{t("Premi «Continua» nel software (qui sopra compare «Montato, continua») o il Pulsante Principale: la macchina calibra la sonda e fa da sola il resto della tastatura.")}</li>
          <li>{t("Finita la tastatura, quando il lavoro chiede la fresa la macchina si ferma di nuovo: rimetti la fresa e conferma allo stesso modo.")}</li>
        </ol>
        <div className="muted small">
          {t("Trucco: un doppio clic sulla sonda accende il suo puntatore laser, così vedi esattamente dove toccherà.")}
        </div>
      </details>

      <details>
        <summary>{t("Come la vedi dal software")}</summary>
        <ul>
          <li>{t("Qui in FabCompass: la riga «Ora nel mandrino c'è» si aggiorna da sola e dice se c'è la sonda (utensile 0), la sonda 3D o una fresa. Durante il cambio utensile compare il riquadro giallo con «Montato, continua».")}</li>
          <li>{t("In Makera Studio (scheda «Control») o nell'app Makera (pagina «Device»): quando serve la sonda compare la richiesta di cambio utensile con «Continua»; la tastatura parte dopo la conferma.")}</li>
          <li>{t("Sulla macchina: la luce di stato sul coperchio del mandrino cambia colore in «attesa utensile» e mostra con i segmenti il numero dell'utensile durante il cambio.")}</li>
        </ul>
      </details>

      <details>
        <summary>{t("L'asta sonda 3D (inclusa) e gli errori da evitare")}</summary>
        <ul>
          <li>{t("L'asta sonda 3D tocca il pezzo di lato e trova bordi e centro in X, Y e Z: utile con la morsa o con pezzi fissati fuori dalla staffa.")}</li>
          <li>{t("Funziona solo su materiali che conducono elettricità (alluminio, ottone…), e il pezzo deve essere collegato al piano in alluminio con i perni, le viti o un altro contatto metallico. Su legno e plastica no.")}</li>
          <li>{t("Per usarla: scollega il cavo della sonda cablata e collega quello dell'asta, poi segui le indicazioni del software.")}</li>
          <li>{t("La sonda è delicata: non farla urtare contro il pezzo o i morsetti mentre la macchina si sposta, e non avviare mai il mandrino con la sonda montata.")}</li>
          <li>{t("Sonde e accessori hanno il codolo della loro misura: se hai cambiato la pinza del mandrino, rimetti quella giusta.")}</li>
        </ul>
      </details>
      </>}
    </div>
  );
}
