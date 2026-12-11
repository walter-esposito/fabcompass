import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type MetalMachine } from "../../api/client";
import MetalSend from "./MetalSend";

// Guida al fuoco del laser (2026-12-11, richiesta dell'utente: «che ne dici
// di una guida per come fare il focus del laser?»). Passi per tipo di
// laser (galvo con lente F-theta o diodo a portale) e prova «a rampa»: una
// riga con le tacche incisa su un ritaglio inclinato; dove e' piu' sottile
// c'e' il fuoco vero, e il calcolo dice di quanto spostare la testa.
// Engine: metal_color.focus_ramp / focus_offset (stessa formula qui sotto).

const num = (s: string) => Number(s.replace(",", "."));

function download(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

export default function FocusPanel() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MetalMachine[] | null>(null);
  const [machineId, setMachineId] = useState("");
  const [length, setLength] = useState("100");
  const [rise, setRise] = useState("10");
  const [pos, setPos] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .metalColorMachines()
      .then((r) => {
        setMachines(r.machines);
        setMachineId((cur) => cur || r.machines[0]?.id || "");
      })
      .catch(() => setError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const m = machines?.find((x) => x.id === machineId) ?? null;
  const L = num(length);
  const H = num(rise);
  const P = num(pos);
  const ok = pos !== "" && L > 0 && H > 0 && P >= 0 && P <= L;
  const off = ok ? Math.round((H * P / L - H / 2) * 10) / 10 : 0;

  if (machines === null) return error ? <div className="status-err">{error}</div> : null;
  if (!m) return <div className="panel">{t("Fra le tue macchine non c'è un laser. Aggiungilo da Profili.")}</div>;

  return (
    <div className="crystal">
      <details className="panel guided-intro" open>
        <summary>{t("Perché il fuoco conta tanto")}</summary>
        <ul>
          <li>{t("Il raggio è più stretto in un solo punto, a una certa distanza dalla lente: il fuoco. Lì il puntino è piccolissimo e l'energia è concentrata.")}</li>
          <li>{t("Fuori fuoco il puntino si allarga: le incisioni vengono sfocate e deboli, i tagli non passano, e sul metallo i colori cambiano del tutto.")}</li>
          <li>{t("Il fuoco va rifatto ogni volta che cambi spessore del pezzo o testa.")}</li>
        </ul>
      </details>

      <details className="panel guided-intro">
        <summary>{t("Le parole che trovi qui")}</summary>
        <ul>
          <li>{t("Fuoco: il punto in cui il raggio è più stretto. Mettere a fuoco vuol dire portare quel punto sulla superficie del pezzo.")}</li>
          <li>{t("Distanziale: un pezzetto (di metallo, plastica o legno) alto quanto la distanza giusta fra il laser e il pezzo. Spesso è dato con la macchina.")}</li>
          <li>{t("Laser galvo: un laser (come il B4) che muove il raggio con due specchietti invece di muovere la testa. La sua lente si chiama F-theta.")}</li>
          <li>{t("Doppia luce rossa: due puntini rossi innocui che si uniscono in uno solo quando il pezzo è alla distanza giusta.")}</li>
          <li>{t("Rampa: un ritaglio messo in pendenza, così la riga incisa passa a tante altezze diverse e si vede a quale altezza è più fine.")}</li>
        </ul>
      </details>

      <div className="panel guided-step">
        <h3>
          <span className="guided-n">1</span> {t("Il tuo laser")}
        </h3>
        <label>
          {t("Laser")}
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            {machines.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </select>
        </label>
        {m.galvo ? (
          <ol>
            <li>{t("Il laser galvo (come il B4) ha una lente F-theta: il fuoco è a una distanza fissa sotto la lente, di solito un po' più lunga della focale scritta sulla lente. Il valore esatto è nel manuale o sul foglio della lente.")}</li>
            <li>{t("Se ha la doppia luce rossa (due puntini): appoggia il pezzo e alza o abbassa la testa con la manopola finché i due puntini diventano uno solo. Lì sei a fuoco.")}</li>
            <li>{t("Senza doppia luce: misura con un righello dalla parte bassa della lente alla superficie del pezzo e porta la testa alla distanza del manuale.")}</li>
            <li>{t("Poi fai la prova a rampa qui sotto: i puntini rossi aiutano, ma la prova dice dov'è davvero il fuoco con la tua lente.")}</li>
          </ol>
        ) : (
          <ol>
            <li>{t("Il laser a diodo ha di solito il fuoco fisso: si regola l'altezza del modulo con il distanziale o la barretta di misura data con la macchina (guarda il manuale del tuo modulo).")}</li>
            <li>{t("Appoggia il distanziale sul pezzo, abbassa il modulo finché lo tocca appena, stringi la vite e togli il distanziale.")}</li>
            <li>{t("Se il modulo ha la ghiera di messa a fuoco: accendi il laser al minimo (puntino debole, con gli occhiali) e gira la ghiera finché il puntino è il più piccolo possibile.")}</li>
            <li>{t("Se cambi testa (per esempio un modulo più potente), il distanziale e la distanza cambiano: rifai il fuoco e la prova a rampa.")}</li>
          </ol>
        )}
      </div>

      <div className="panel guided-step">
        <h3>
          <span className="guided-n">2</span> {t("La prova a rampa")}
        </h3>
        <p className="muted small">
          {t("Una riga lunga con una tacca e un numero ogni 10 mm. Si incide su un ritaglio inclinato: un capo appoggiato sul piano, l'altro rialzato. Dove la riga è più sottile e netta, lì c'è il fuoco.")}
        </p>
        <ol className="small">
          <li>{t("Prendi un ritaglio dritto, lungo almeno quanto la riga ({{l}} mm): cartoncino, compensato sottile o, per il galvo, un ritaglio di metallo.", { l: length })}</li>
          <li>{t("Il capo con lo 0 va a sinistra, appoggiato sul piano; sotto il capo destro metti uno spessore alto {{h}} mm.", { h: rise })}</li>
          <li>{t("Metti a fuoco come al solito sulla tacca di metà rampa: la prova dice quanto sbagli.")}</li>
          <li>{t("Incidi, poi guarda la riga con una lente o col telefono in macro: segna il numero dove è più sottile.")}</li>
        </ol>
        <div className="guided-row">
          <label>
            {t("Lunghezza della riga (mm)")}
            <input type="number" min={30} max={300} value={length} onChange={(e) => setLength(e.target.value)} />
          </label>
          <label>
            {t("Spessore sotto il capo destro (mm)")}
            <input type="number" min={1} max={40} value={rise} onChange={(e) => setRise(e.target.value)} />
          </label>
        </div>
        {m.galvo && (
          <button
            className="btn btn-secondary"
            onClick={() =>
              void api
                .focusZip({ machine_id: m.id, what: "fuoco", length: L })
                .then((b) => download(b, "prova_fuoco.zip"))
                .catch((e) => setError(e instanceof Error ? e.message : String(e)))
            }
          >
            {t("Scarica la prova (ZIP per LightBurn/EZCAD)")}
          </button>
        )}
      </div>

      <MetalSend machine={m} n={3} title={t("Incidi la prova")} work={{ machine_id: m.id, what: "fuoco", length: L }} />

      <div className="panel guided-step">
        <h3>
          <span className="guided-n">4</span> {t("Quanto spostare la testa")}
        </h3>
        <label>
          {t("Dove la riga è più sottile (mm, leggi i numeri incisi)")}
          <input value={pos} inputMode="decimal" onChange={(e) => setPos(e.target.value)} placeholder="50" />
        </label>
        {pos !== "" && !ok && <div className="status-err">{t("Scrivi un numero fra 0 e {{l}}.", { l: length })}</div>}
        {ok && (
          <div className={Math.abs(off) < 0.3 ? "status-ok" : "status-warn"}>
            {Math.abs(off) < 0.3
              ? t("Sei a fuoco: il punto più sottile è proprio a metà.")
              : off > 0
              ? t("Il fuoco vero è {{d}} mm più in alto: abbassa la testa (o alza il pezzo) di {{d}} mm.", { d: off })
              : t("Il fuoco vero è {{d}} mm più in basso: alza la testa (o abbassa il pezzo) di {{d}} mm.", { d: -off })}
          </div>
        )}
        {ok && (P <= L * 0.05 || P >= L * 0.95) && (
          <div className="muted small">{t("Il punto più sottile è proprio a un capo: il fuoco potrebbe essere anche oltre. Sposta la testa come detto e rifai la prova.")}</div>
        )}
        <div className="muted small">{t("Fatto lo spostamento, segna la nuova distanza (o tieni da parte uno spessore della misura giusta): la prossima volta basta quello.")}</div>
      </div>
      {error && <div className="status-err">{error}</div>}
    </div>
  );
}
