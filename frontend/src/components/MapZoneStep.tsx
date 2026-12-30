import { useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type RetroField } from "../api/client";
import MapPicker, { formatCenter, parseCenter } from "./MapPicker";

// Passo «Scegli la zona» delle mappe (stampa 3D, CNC, laser), 2026-12-30:
// si cerca il luogo, si sistema il riquadro sulla mappa e solo dopo parte
// l'anteprima elaborata. Il centro scelto va nel campo nascosto «center».

type Values = Record<string, string | number>;

export const MAP_KINDS = ["mappa", "mappa_citta"];
/** campi che stanno nel passo della zona (gli altri nel passo dopo) */
export const ZONE_KEYS = ["place", "center", "layers", "size_km", "shape"];
const MAX_BUILDINGS_KM = 3;

const kmOf = (v: Values) => Number(String(v.size_km ?? "").replace(",", "."));

/** cambia quando cambia la zona: l'anteprima di prima non vale più */
export function zoneKey(v: Values): string {
  return ZONE_KEYS.map((k) => v[k] ?? "").join("|");
}

type Problem = "" | "center" | "size" | "buildings";
function zoneProblem(fields: RetroField[], v: Values): Problem {
  const f = fields.find((x) => x.key === "size_km");
  const km = kmOf(v);
  if (!parseCenter(v.center)) return "center";
  if (!(km >= (f?.min ?? 0.3) && km <= (f?.max ?? 300))) return "size";
  if (v.layers === "edifici" && km > MAX_BUILDINGS_KM) return "buildings";
  return "";
}

export function useZoneCheck(fields: RetroField[] | undefined, v: Values): { ok: boolean; hint: string } {
  const { t } = useTranslation();
  const p = fields ? zoneProblem(fields, v) : "";
  return {
    ok: !p,
    hint:
      p === "center"
        ? t("Prima cerca il luogo.")
        : p === "size"
          ? t("Controlla il lato della zona.")
          : p === "buildings"
            ? t("Con gli edifici la zona arriva a 3 km.")
            : "",
  };
}

export default function MapZoneStep({
  fields,
  values,
  set,
  renderField,
  children,
}: {
  fields: RetroField[];
  values: Values;
  set: (key: string, v: string | number) => void;
  renderField: (f: RetroField) => ReactNode;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [found, setFound] = useState("");
  const [relief, setRelief] = useState<boolean | null>(null);
  const by = (k: string) => fields.find((f) => f.key === k);
  const size = by("size_km");
  const center = parseCenter(values.center);
  const km = kmOf(values);
  const problem = zoneProblem(fields, values);
  const hasRoadsOnly = !by("exag"); // la mappa della città (laser) non ha rilievo
  const showRelief = relief ?? (!hasRoadsOnly && (values.layers ?? "terreno") === "terreno");
  const seq = useRef(0);

  async function search() {
    const q = String(values.place ?? "").trim();
    const n = ++seq.current;
    setErr("");
    if (!q) {
      setErr(t("Scrivi il luogo (una città, una montagna, un indirizzo) o le coordinate."));
      return;
    }
    setBusy(true);
    try {
      const r = await api.mapFind(q);
      if (n !== seq.current) return;
      setFound(r.name);
      set("center", formatCenter(r));
    } catch (e) {
      if (n === seq.current) setErr(e instanceof Error ? t(e.message) : String(e));
    } finally {
      if (n === seq.current) setBusy(false);
    }
  }

  // il luogo già scritto (quello di esempio o arrivato dal link) si vede subito
  useEffect(() => {
    if (!center) void search();
    return () => {
      seq.current++;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const model = Number(values.width ?? values.size);
  const num = (n: number) => n.toLocaleString(undefined, { maximumFractionDigits: 1 });

  return (
    <div className="map-step">
      <form
        className="map-search"
        onSubmit={(e) => {
          e.preventDefault();
          void search();
        }}
      >
        <label>
          {t("Luogo (o coordinate)")}
          <input
            type="text"
            maxLength={by("place")?.max ?? 80}
            value={String(values.place ?? "")}
            onChange={(e) => {
              seq.current++;
              setBusy(false);
              set("place", e.target.value);
              set("center", "");
            }}
          />
        </label>
        <button type="submit" className="btn btn-ghost" disabled={busy}>
          {busy ? t("Cerco…") : t("Cerca")}
        </button>
      </form>
      {err && <div className="status-err small">{err}</div>}
      {center && found && <div className="muted small">{t("Trovato: {{name}}", { name: found })}</div>}
      {by("layers") && renderField(by("layers")!)}
      {center && km > 0 ? (
        <>
          <MapPicker
            center={center}
            sizeKm={km}
            shape={String(values.shape ?? "quadrato")}
            relief={showRelief}
            min={size?.min}
            max={size?.max}
            step={size?.step}
            bad={problem === "buildings"}
            onCenter={(c) => set("center", formatCenter(c))}
            onSize={(v) => set("size_km", v)}
          />
          <div className="muted small">
            {t("Trascina il riquadro per spostarlo e gli angoli per cambiarne la grandezza. La parte chiara è quella che finirà nel pezzo.")}
          </div>
          <div className="map-info">
            <b>{t("Zona di {{km}} × {{km}} km", { km: num(km) })}</b>
            {model > 0 && <span className="muted small">{t("1 mm sul pezzo = {{m}} metri veri", { m: num((km * 1000) / model) })}</span>}
          </div>
        </>
      ) : (
        !err && (
          <div className="map-picker map-empty muted">
            {busy ? t("Cerco il luogo…") : center ? t("Controlla il lato della zona.") : t("Premi «Cerca» per vedere il luogo sulla mappa.")}
          </div>
        )
      )}
      {problem === "buildings" && (
        <div className="hint-warn">
          {t("Con gli edifici la zona arriva a 3 km di lato: da più lontano le case sarebbero più piccole dell'ugello.")}{" "}
          <button type="button" className="link-btn" onClick={() => set("size_km", MAX_BUILDINGS_KM / 2)}>
            {t("Riduci a 1,5 km")}
          </button>
        </div>
      )}
      <div className="map-fields">
        {size && renderField(size)}
        {by("shape") && renderField(by("shape")!)}
        {!hasRoadsOnly && (
          <label className="check">
            <input type="checkbox" checked={showRelief} onChange={(e) => setRelief(e.target.checked)} /> {t("Mostra le montagne sulla mappa")}
          </label>
        )}
      </div>
      {children}
    </div>
  );
}

/** La zona scelta, da guardare accanto all'anteprima del pezzo. */
export function MapZoneView({ values, relief = false }: { values: Values; relief?: boolean }) {
  const { t } = useTranslation();
  const center = parseCenter(values.center);
  const km = kmOf(values);
  if (!center || !(km > 0)) return null;
  return (
    <figure className="map-zone-view">
      <MapPicker center={center} sizeKm={km} shape={String(values.shape ?? "quadrato")} relief={relief} readOnly />
      <figcaption className="muted small">{t("La zona che hai scelto")}</figcaption>
    </figure>
  );
}
