import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type AiSettings } from "../../api/client";

// Chi disegna i pezzi su misura (2026-12-15, richiesta dell'utente): Claude
// Code (abbonamento Claude) oppure un'IA sul PC con un programma compatibile
// OpenAI (Ollama, LM Studio, vLLM, llama.cpp). Con l'IA locale il modello
// scrive solo il codice OpenSCAD: provarlo, correggerlo e preparare la
// stampa lo fa FabCompass (engine services/local_agent.py).

export default function AiChoice({ onChange }: { onChange?: (s: AiSettings) => void }) {
  const { t } = useTranslation();
  const [s, setS] = useState<AiSettings | null>(null);
  const [url, setUrl] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [check, setCheck] = useState<{ ok: boolean; error: string | null } | null>(null);
  const [err, setErr] = useState("");
  const [key, setKey] = useState("");
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<Awaited<ReturnType<typeof api.aiTest>> | null>(null);

  useEffect(() => {
    api
      .aiSettings()
      .then((v) => {
        setS(v);
        setUrl(v.url);
      })
      .catch(() => undefined);
  }, []);

  async function save(v: Parameters<typeof api.setAiSettings>[0]) {
    setErr("");
    try {
      const out = await api.setAiSettings(v);
      setS(out);
      onChange?.(out);
      return out;
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      return null;
    }
  }

  async function loadModels(u: string) {
    setCheck(null);
    const r = await api.aiModels(u).catch((e) => ({ ok: false, models: [], error: String(e) }));
    setModels(r.models);
    setCheck({ ok: r.ok, error: r.error });
    return r;
  }

  async function runTest() {
    setTesting(true);
    setTest(null);
    try {
      if (key.trim()) {
        await save({ api_key: key.trim() });
        setKey("");
      }
      const r = await api.aiTest();
      setTest(r);
      if (r.models.length) setModels(r.models);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setTesting(false);
    }
  }

  useEffect(() => {
    if (s?.provider === "local" && s.url) void loadModels(s.url);
  }, [s?.provider]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!s) return null;
  const local = s.provider === "local";

  return (
    <details className="ai-choice" open={local && !s.model}>
      <summary>
        {t("Chi disegna:")} <strong>{local ? t("IA sul tuo PC") + (s.model ? ` (${s.model})` : "") : "Claude Code"}</strong>
      </summary>
      <div className="seg">
        <button type="button" className={!local ? "active" : ""} onClick={() => void save({ provider: "claude" })}>
          {t("Claude Code (abbonamento Claude)")}
        </button>
        <button type="button" className={local ? "active" : ""} onClick={() => void save({ provider: "local" })}>
          {t("IA sul tuo PC (gratis)")}
        </button>
      </div>
      {local && (
        <div className="ai-choice-local">
          <div className="muted small">
            {t("Funziona con i programmi che fanno girare un'IA sul PC: Ollama, LM Studio, vLLM, llama.cpp. L'IA scrive il disegno; FabCompass lo prova, le rimanda gli errori da correggere e prepara la stampa.")}
          </div>
          <label>
            {t("Programma")}
            <div className="seg">
              {s.servers.map((x) => (
                <button
                  key={x.name}
                  type="button"
                  className={url === x.url ? "active" : ""}
                  onClick={() => {
                    setUrl(x.url);
                    void save({ url: x.url }).then((o) => o && loadModels(o.url));
                  }}
                >
                  {x.name}
                </button>
              ))}
            </div>
          </label>
          <label>
            {t("Indirizzo")}
            <input
              type="text"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              onBlur={() => url !== s.url && void save({ url }).then((o) => o && loadModels(o.url))}
            />
          </label>
          <label>
            {t("Modello")}
            <div className="conn-actions">
              <select value={s.model} onChange={(e) => void save({ model: e.target.value })}>
                <option value="">{t("— scegli —")}</option>
                {[...new Set([s.model, ...models].filter(Boolean))].map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
              <button type="button" className="btn btn-ghost" onClick={() => void loadModels(url)}>
                {t("Controlla di nuovo")}
              </button>
            </div>
          </label>
          <label>
            {t("Chiave (API key), se il server la chiede")}
            <div className="conn-actions">
              <input
                type="password"
                autoComplete="off"
                value={key}
                placeholder={s.has_key ? t("salvata (scrivine una nuova per cambiarla)") : t("nessuna: Ollama e LM Studio di solito non la chiedono")}
                onChange={(e) => setKey(e.target.value)}
              />
              {s.has_key && (
                <button type="button" className="btn btn-ghost" onClick={() => void save({ api_key: "" })}>
                  {t("Togli la chiave")}
                </button>
              )}
            </div>
          </label>
          <div className="conn-actions">
            <button type="button" className="btn btn-secondary" disabled={testing} onClick={() => void runTest()}>
              {testing ? t("Provo…") : t("Prova la connessione")}
            </button>
          </div>
          {test?.ok && (
            <div className="status-ok small">
              {t("Funziona: il modello ha risposto in {{s}} secondi.", { s: test.seconds ?? 0 })}
            </div>
          )}
          {test && !test.ok && <div className="hint-warn small">{test.error}</div>}
          {check?.ok && <div className="status-ok small">{t("Collegato: {{n}} modelli trovati.", { n: models.length })}</div>}
          {check && !check.ok && <div className="hint-warn small">{check.error}</div>}
          <div className="muted small">
            {t("Quale modello: più è grande, meglio disegna. Nelle nostre prove un modello da 27–35 miliardi di parametri su una scheda video ha fatto bene 5 pezzi su 6, in pochi secondi o minuti. Quelli da 3–4 miliardi girano anche senza scheda video, ma sbagliano spesso le forme: vanno bene solo per pezzi semplici. Dai 9 miliardi in su senza una scheda video adatta una risposta può richiedere più di mezz'ora. Puoi usare l'IA di un altro PC di casa: scrivi il suo indirizzo, per esempio http://192.168.1.20:11434/v1. Guarda sempre la foto prima di stampare.")}
          </div>
        </div>
      )}
      {err && <div className="status-err small">{err}</div>}
    </details>
  );
}
