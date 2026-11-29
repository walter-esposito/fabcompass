import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type ScadInfo, type ScadParam } from "../../api/client";
import StlPreview from "./StlPreview";

// File OpenSCAD con le misure modificabili (2026-11-29). Le variabili in
// cima al file (convenzione del Customizer di OpenSCAD: quella dei modelli
// «personalizzabili» di Printables/Thingiverse e dei pezzi fatti da Claude
// Code) diventano caselle; OpenSCAD (gratuito, installato a parte) crea
// l'STL, che poi si stampa come ogni altro modello.

type Val = string | number | boolean;

export default function ScadCustomizer({ file, onModel }: { file: File; onModel: (stl: File | null) => void }) {
  const { t } = useTranslation();
  const [info, setInfo] = useState<ScadInfo | null>(null);
  const [values, setValues] = useState<Record<string, Val>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [done, setDone] = useState<{ seconds: number; changed: boolean } | null>(null);
  const [stlB64, setStlB64] = useState("");
  const first = useRef(true);

  async function render(id: string, vals: Record<string, Val>) {
    setBusy(true);
    setErr("");
    try {
      const r = await api.scadRender(id, vals);
      const name = (info?.name ?? file.name.replace(/\.scad$/i, "")) + ".stl";
      onModel(new File([r.blob], name, { type: "model/stl" }));
      // anteprima 3D qui sotto: si vede subito cosa cambia
      const buf = new Uint8Array(await r.blob.arrayBuffer());
      let bin = "";
      for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
      setStlB64(btoa(bin));
      setDone({ seconds: r.seconds, changed: false });
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      onModel(null);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    setInfo(null);
    setDone(null);
    setStlB64("");
    setErr("");
    first.current = true;
    api
      .scadParse(file)
      .then((i) => {
        setInfo(i);
        const v: Record<string, Val> = {};
        for (const p of i.params) v[p.name] = p.default;
        setValues(v);
        // la prima volta il modello si crea subito con le misure del file
        if (i.openscad) void render(i.id, {});
      })
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [file]);

  const groups = useMemo(() => {
    const g: { name: string; items: ScadParam[] }[] = [];
    for (const p of info?.params ?? []) {
      const cur = g.find((x) => x.name === p.group);
      if (cur) cur.items.push(p);
      else g.push({ name: p.group, items: [p] });
    }
    return g;
  }, [info]);

  function set(name: string, v: Val) {
    setValues((cur) => ({ ...cur, [name]: v }));
    setDone((d) => (d ? { ...d, changed: true } : d));
  }

  function field(p: ScadParam) {
    const v = values[p.name] ?? p.default;
    if (p.type === "bool")
      return (
        <label key={p.name} className="check">
          <input type="checkbox" checked={!!v} onChange={(e) => set(p.name, e.target.checked)} /> {p.label}
        </label>
      );
    if (p.type === "choice") {
      const opts = p.options ?? [];
      return (
        <label key={p.name}>
          {p.label}
          {opts.length <= 4 ? (
            <div className="seg">
              {opts.map(([k, lab]) => (
                <button key={k} type="button" className={String(v) === k ? "active" : ""} onClick={() => set(p.name, k)}>
                  {lab}
                </button>
              ))}
            </div>
          ) : (
            <select value={String(v)} onChange={(e) => set(p.name, e.target.value)}>
              {opts.map(([k, lab]) => (
                <option key={k} value={k}>
                  {lab}
                </option>
              ))}
            </select>
          )}
        </label>
      );
    }
    if (p.type === "number")
      return (
        <label key={p.name}>
          {p.label}
          {p.min !== undefined && p.max !== undefined ? (
            <span className="muted small"> ({p.min}–{p.max})</span>
          ) : null}
          <input
            type="number"
            value={String(v)}
            min={p.min}
            max={p.max}
            step={p.step ?? "any"}
            onChange={(e) => set(p.name, e.target.value)}
          />
        </label>
      );
    return (
      <label key={p.name}>
        {p.label}
        <input type="text" value={String(v)} maxLength={200} onChange={(e) => set(p.name, e.target.value)} />
      </label>
    );
  }

  if (err && !info) return <div className="status-err">{err}</div>;
  if (!info) return <div className="muted small">{t("Leggo il file OpenSCAD…")}</div>;

  return (
    <div className="scad-custom panel">
      <h4>{t("Le misure del pezzo")}</h4>
      {!info.openscad && (
        <div className="hint-warn">
          {t("Per creare il modello serve OpenSCAD (gratuito):")}{" "}
          <a href={info.openscad_url} target="_blank" rel="noreferrer">
            {t("scaricalo dal sito di OpenSCAD")}
          </a>
          {t(", installalo e ricarica il file.")}
        </div>
      )}
      {info.params.length === 0 ? (
        <div className="muted small">
          {t("Questo file non ha misure da cambiare in cima (variabili come «larghezza = 40;»): si stampa così com'è.")}
        </div>
      ) : (
        groups.map((g) => (
          <fieldset key={g.name || "_"} className="scad-group">
            {g.name && <legend>{g.name}</legend>}
            {g.items.map(field)}
          </fieldset>
        ))
      )}
      {info.openscad && (
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy}
          onClick={() => void render(info.id, values)}
        >
          {busy ? t("OpenSCAD crea il modello…") : t("Crea il modello con queste misure")}
        </button>
      )}
      {done && !busy && (
        done.changed ? (
          <div className="status-warn small">{t("Hai cambiato le misure: premi «Crea il modello con queste misure».")}</div>
        ) : (
          <div className="status-ok small">
            {t("Modello pronto ({{s}} s): premi «Avanti» per scegliere la stampante.", { s: String(done.seconds).replace(".", ",") })}
          </div>
        )
      )}
      {err && <div className="status-err small">{err}</div>}
      {stlB64 && <StlPreview stlB64={stlB64} height="280px" zUp />}
    </div>
  );
}
