import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type MixInfo, type PartMixSlot, type PartMixSpec } from "../../api/client";

// Colore misto o sfumato per OGNI colore del lavoro (2026-12-11, richiesta
// dell'utente): oltre al colore pieno, il misto di due filamenti (strati
// sottilissimi alternati: da lontano si vede un terzo colore) o una
// sfumatura dal basso verso l'alto. Solo stampanti a piu' testine (come la
// U1): con l'AMS ogni strato sarebbe un cambio filamento con lo spurgo.
// Il motore riscrive il progetto (fdm/partmix.py), verificato con
// OrcaSlicer 2.5.1 sulla U1 (anche due colori misti nello stesso lavoro).

type Mode = "pieno" | "misto" | "sfumato";
interface PartChoice {
  mode: Mode;
  a: string;
  b: string;
  ratio: number; // % del primo colore (misto)
}

const up = (c: string) => c.toUpperCase();

// Media in luce lineare, come il motore (mixcolor.mix_hex): righe sottili
// viste da lontano si fondono come pixel vicini.
function lin(c: number) {
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}
function srgb(c: number) {
  c = Math.max(0, Math.min(1, c));
  return c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055;
}
export function mixHex(a: string, b: string, wa: number): string {
  const ch = (h: string, i: number) => parseInt(h.slice(1 + 2 * i, 3 + 2 * i), 16) / 255;
  let out = "#";
  for (let i = 0; i < 3; i++) {
    const v = srgb(lin(ch(a, i)) * wa + lin(ch(b, i)) * (1 - wa));
    out += Math.round(v * 255).toString(16).padStart(2, "0");
  }
  return out.toUpperCase();
}

function secondDefault(c: string) {
  return up(c) === "#FFFFFF" ? "#1E88E5" : "#FFFFFF";
}

export default function PartMix({
  machineId,
  colors,
  labels,
  onChange,
}: {
  machineId: string;
  // colori del lavoro (uno per filamento); null = lavoro a un colore
  colors: string[] | null;
  labels?: string[];
  onChange: (spec: PartMixSpec | null) => void;
}) {
  const { t } = useTranslation();
  const [info, setInfo] = useState<MixInfo | null>(null);
  const base = useMemo(() => (colors && colors.length ? colors.map(up) : ["#FFFFFF"]), [colors]);
  const [parts, setParts] = useState<PartChoice[]>([]);

  useEffect(() => {
    setInfo(null);
    if (!machineId) return;
    let alive = true;
    api
      .fdmMixing(machineId)
      .then((i) => alive && setInfo(i))
      .catch(() => alive && setInfo({ available: false, tools: 0, detail: null }));
    return () => {
      alive = false;
    };
  }, [machineId]);

  // colori del lavoro cambiati nella pagina: si riparte dal colore pieno,
  // tenendo le scelte dei pezzi che c'erano gia'
  const baseKey = base.join(",");
  useEffect(() => {
    setParts((cur) =>
      base.map((c, i) =>
        cur[i] && cur[i].mode !== "pieno" ? cur[i] : { mode: "pieno", a: c, b: secondDefault(c), ratio: 50 },
      ),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseKey]);

  const ok = !!info?.available && !!info?.toolchanger;
  const maxTools = info?.tools ?? 0;

  // testine: colori diversi nell'ordine in cui servono
  const { spec, tools } = useMemo(() => {
    const tl: string[] = [];
    const tool = (c: string) => {
      const k = up(c);
      if (!tl.includes(k)) tl.push(k);
      return tl.indexOf(k) + 1;
    };
    const slots: PartMixSlot[] = parts.map((p, i) => {
      if (p.mode === "pieno") return { tool: tool(base[i] ?? p.a) };
      const a = tool(p.a);
      const b = tool(p.b);
      return p.mode === "misto"
        ? { mix: [a, b] as [number, number], ratio: p.ratio / 100 }
        : { gradient: [a, b] as [number, number], range: [0.9, 0.1] as [number, number] };
    });
    const any = parts.some((p) => p.mode !== "pieno");
    const same = parts.some((p) => p.mode !== "pieno" && up(p.a) === up(p.b));
    const s: PartMixSpec | null =
      ok && any && !same && parts.length === base.length && tl.length <= maxTools ? { tools: tl, slots } : null;
    return { spec: s, tools: tl };
  }, [parts, base, ok, maxTools]);

  const key = JSON.stringify(spec);
  useEffect(() => {
    onChange(spec);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (!info) return null;
  if (!ok) {
    return (
      <details className="mix-box">
        <summary>{t("Colori misti e sfumature")}</summary>
        <p className="muted small">
          {t(
            info.available
              ? "I colori misti e le sfumature si fanno solo con le stampanti a più testine (come la Snapmaker U1): con un solo ugello e l'AMS a ogni strato si cambierebbe filamento, con tanto spreco e tanto tempo."
              : (info.detail ?? "Non disponibile per questa stampante."),
          )}
        </p>
      </details>
    );
  }

  const set = (i: number, patch: Partial<PartChoice>) =>
    setParts((cur) => cur.map((p, k) => (k === i ? { ...p, ...patch } : p)));
  const anyMix = parts.some((p) => p.mode !== "pieno");

  return (
    <details className="mix-box" open={anyMix}>
      <summary>{t("Colori misti e sfumature")}</summary>
      <p className="muted small">
        {t("Ogni colore può essere pieno, un misto di due filamenti o una sfumatura. Le testine stampano strati sottilissimi alternati: da vicino vedi righe fini, da mezzo metro un colore nuovo.")}
      </p>
      {parts.map((p, i) => {
        const swatch =
          p.mode === "misto"
            ? mixHex(p.a, p.b, p.ratio / 100)
            : p.mode === "sfumato"
              ? `linear-gradient(to top, ${mixHex(p.a, p.b, 0.9)}, ${mixHex(p.a, p.b, 0.1)})`
              : base[i];
        return (
          <div key={i} className="part-mix">
            <div className="part-mix-head">
              <span className="mix-swatch" style={{ background: swatch }} title={t("Colore che vedrai da lontano")} />
              <strong>{labels?.[i] ?? (base.length > 1 ? t("Colore {{n}}", { n: i + 1 }) : t("Il pezzo"))}</strong>
              <div className="seg" role="group">
                {(
                  [
                    ["pieno", "Pieno"],
                    ["misto", "Misto"],
                    ["sfumato", "Sfumato"],
                  ] as const
                ).map(([m, label]) => (
                  <button key={m} type="button" className={p.mode === m ? "active" : ""} onClick={() => set(i, { mode: m })}>
                    {t(label)}
                  </button>
                ))}
              </div>
            </div>
            {p.mode !== "pieno" && (
              <div className="mix-pick">
                <label className="mix-tool">
                  <span className="small">{p.mode === "sfumato" ? t("In basso") : t("Primo colore")}</span>
                  <input type="color" value={p.a} onChange={(e) => set(i, { a: up(e.target.value) })} />
                </label>
                <label className="mix-tool">
                  <span className="small">{p.mode === "sfumato" ? t("In cima") : t("Secondo colore")}</span>
                  <input type="color" value={p.b} onChange={(e) => set(i, { b: up(e.target.value) })} />
                </label>
                {p.mode === "misto" && (
                  <label>
                    {t("Quanto del primo colore: {{n}}%", { n: p.ratio })}
                    <input type="range" min={10} max={90} step={5} value={p.ratio} onChange={(e) => set(i, { ratio: Number(e.target.value) })} />
                  </label>
                )}
                {up(p.a) === up(p.b) && <div className="hint-warn small">{t("Scegli due colori diversi.")}</div>}
              </div>
            )}
          </div>
        );
      })}
      {anyMix && (
        <>
          {tools.length > maxTools ? (
            <div className="hint-warn small">
              {t("Servono {{n}} filamenti diversi ma la stampante ha {{m}} testine: usa meno colori o metti lo stesso colore a più pezzi.", { n: tools.length, m: maxTools })}
            </div>
          ) : (
            <div className="mix-tools">
              <span className="small">{t("Carica nelle testine, in quest'ordine:")}</span>
              {tools.map((c, i) => (
                <span key={i} className="legend-item small">
                  <span className="legend-swatch" style={{ background: c }} /> {t("Testina {{n}}", { n: i + 1 })}
                </span>
              ))}
            </div>
          )}
          <ul className="muted small">
            <li>{t("Il misto si vede sulle pareti. Le facce piatte in cima mostrano l'ultimo strato, quindi su targhette e scritte basse cambia poco: rende meglio sui pezzi alti.")}</li>
            <li>{t("Rende meglio con filamenti opachi e colori chiari; i colori scuri coprono più dei chiari.")}</li>
            <li>{t("Ci vuole più tempo: ogni strato si stampa in due parti, con un cambio di testina.")}</li>
          </ul>
        </>
      )}
    </details>
  );
}
