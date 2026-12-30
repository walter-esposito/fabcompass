import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../api/client";

// Scelta della zona sulla mappa (2026-12-30, richiesta dell'utente): prima si
// vede la zona che verrà usata, poi l'anteprima elaborata. Il riquadro si
// sposta trascinandolo e si ridimensiona dagli angoli; fuori dal riquadro si
// muove la mappa. I bordi seguono le stesse formule del motore (maps.py,
// _bbox/elevation): quello che sta nel riquadro è quello che finisce nel pezzo.

export interface LatLon {
  lat: number;
  lon: number;
}
interface View extends LatLon {
  zoom: number;
}

const TILE = 256;
const Z_MIN = 2;
const Z_MAX = 18;

export function parseCenter(s: unknown): LatLon | null {
  const m = /^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/.exec(String(s ?? ""));
  return m ? { lat: Number(m[1]), lon: Number(m[2]) } : null;
}
export function formatCenter(c: LatLon): string {
  return `${c.lat.toFixed(6)}, ${c.lon.toFixed(6)}`;
}

const rad = (d: number) => (d * Math.PI) / 180;
// coordinate del mondo a zoom 0: 0..256
const worldX = (lon: number) => ((lon + 180) / 360) * TILE;
const worldY = (lat: number) => {
  const a = rad(Math.max(-85, Math.min(85, lat)));
  return ((1 - Math.log(Math.tan(a) + 1 / Math.cos(a)) / Math.PI) / 2) * TILE;
};
const lonOf = (x: number) => (x / TILE) * 360 - 180;
const latOf = (y: number) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / TILE))) * 180) / Math.PI;
const wrapLon = (lon: number) => ((((lon + 180) % 360) + 360) % 360) - 180;
const clampZoom = (z: number) => Math.max(Z_MIN, Math.min(Z_MAX + 0.49, z));

/** bordi della zona, come nel motore */
function box(c: LatLon, km: number) {
  const half = (km * 1000) / 2;
  const dLat = half / 110540;
  const dLon = half / (111320 * Math.cos(rad(c.lat)));
  return { x0: worldX(c.lon - dLon), x1: worldX(c.lon + dLon), y0: worldY(c.lat + dLat), y1: worldY(c.lat - dLat) };
}

function fit(c: LatLon, km: number, w: number, h: number, fill: number): View {
  const b = box(c, km);
  const side = Math.max((b.x1 - b.x0) / w, (b.y1 - b.y0) / h);
  return { ...c, zoom: clampZoom(Math.log2(fill / side)) };
}

// lo stesso cuore del motore (laser/ideas.py, _shape)
const HEART = (() => {
  const pts: string[] = [];
  for (let i = 0; i < 120; i++) {
    const a = (i / 120) * 2 * Math.PI;
    const x = 16 * Math.sin(a) ** 3;
    const y = 13 * Math.cos(a) - 5 * Math.cos(2 * a) - 2 * Math.cos(3 * a) - Math.cos(4 * a) + 2.5;
    pts.push(`${x.toFixed(2)} ${(-y).toFixed(2)}`);
  }
  return `M${pts.join("L")}Z`;
})();

type Drag =
  | { kind: "pan"; x: number; y: number; view: View }
  | { kind: "move"; x: number; y: number; cx: number; cy: number }
  | { kind: "size"; ax: number; ay: number; sx: number; sy: number }
  | { kind: "pinch"; dist: number; view: View };

export default function MapPicker({
  center,
  sizeKm,
  shape = "quadrato",
  relief = false,
  min = 0.3,
  max = 300,
  step = 0.1,
  readOnly = false,
  bad = false,
  onCenter,
  onSize,
}: {
  center: LatLon;
  sizeKm: number;
  shape?: string;
  /** montagne in rilievo sulla mappa */
  relief?: boolean;
  min?: number;
  max?: number;
  step?: number;
  /** solo da guardare (accanto all'anteprima del pezzo) */
  readOnly?: boolean;
  /** la zona non va bene (troppo grande): riquadro rosso */
  bad?: boolean;
  onCenter?: (c: LatLon) => void;
  onSize?: (km: number) => void;
}) {
  const { t } = useTranslation();
  const el = useRef<HTMLDivElement>(null);
  const [dim, setDim] = useState({ w: 0, h: 0 });
  const [view, setView] = useState<View | null>(null);
  const [failed, setFailed] = useState(false);
  const drag = useRef<Drag | null>(null);
  const fingers = useRef(new Map<number, { x: number; y: number }>());
  // ultima zona cambiata da qui: se cambia da fuori (ricerca, casella dei
  // chilometri) la mappa la rimette in vista
  const mine = useRef("");
  const fill = readOnly ? 0.86 : 0.62;
  const zoneKey = `${formatCenter(center)}|${sizeKm}`;

  useLayoutEffect(() => {
    const node = el.current;
    if (!node) return;
    const measure = () => {
      const r = node.getBoundingClientRect();
      if (r.width > 0) setDim({ w: r.width, h: r.height });
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(node);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!dim.w) return;
    if (!readOnly && view && mine.current === zoneKey) return;
    setView(fit(center, sizeKm, dim.w, dim.h, fill));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zoneKey, dim.w, dim.h, readOnly]);

  const scale = view ? 2 ** view.zoom : 1;
  const ox = view ? worldX(view.lon) * scale - dim.w / 2 : 0;
  const oy = view ? worldY(view.lat) * scale - dim.h / 2 : 0;
  const b = box(center, sizeKm);
  // il riquadro nella copia del mondo più vicina a quella che si guarda
  const turn = view ? Math.round((worldX(view.lon) - (b.x0 + b.x1) / 2) / TILE) * TILE : 0;
  const frame = {
    left: (b.x0 + turn) * scale - ox,
    top: b.y0 * scale - oy,
    width: (b.x1 - b.x0) * scale,
    height: (b.y1 - b.y0) * scale,
  };

  function moveView(v: View) {
    const y = Math.max(0, Math.min(TILE, worldY(v.lat)));
    setView({ lat: latOf(y), lon: wrapLon(v.lon), zoom: clampZoom(v.zoom) });
  }
  /** zoom tenendo fermo il punto (px, py) */
  function zoomAt(v: View, dz: number, px: number, py: number) {
    const zoom = clampZoom(v.zoom + dz);
    const s0 = 2 ** v.zoom;
    const s1 = 2 ** zoom;
    const x = worldX(v.lon) + (px - dim.w / 2) * (1 / s0 - 1 / s1);
    const y = worldY(v.lat) + (py - dim.h / 2) * (1 / s0 - 1 / s1);
    moveView({ lat: latOf(y), lon: lonOf(x), zoom });
  }

  function emit(c: LatLon, km: number) {
    const c2 = { lat: Math.max(-84, Math.min(84, c.lat)), lon: wrapLon(c.lon) };
    const rounded = parseCenter(formatCenter(c2))!;
    mine.current = `${formatCenter(rounded)}|${km}`;
    onCenter?.(rounded);
    if (km !== sizeKm) onSize?.(km);
  }
  const roundKm = (km: number) =>
    Number(Math.max(min, Math.min(max, Math.round(km / step) * step)).toFixed(2));

  // la rotella ingrandisce la mappa (serve un ascoltatore non passivo)
  const wheel = useRef<(e: WheelEvent) => void>(() => undefined);
  wheel.current = (e) => {
    if (readOnly || !view) return;
    e.preventDefault();
    const r = el.current!.getBoundingClientRect();
    zoomAt(view, -Math.max(-1, Math.min(1, e.deltaY / 240)), e.clientX - r.left, e.clientY - r.top);
  };
  useEffect(() => {
    const node = el.current;
    if (!node) return;
    const h = (e: WheelEvent) => wheel.current(e);
    node.addEventListener("wheel", h, { passive: false });
    return () => node.removeEventListener("wheel", h);
  }, []);

  function pointerDown(e: PointerEvent<HTMLDivElement>) {
    if (readOnly || !view || (e.target as HTMLElement).closest("button, a")) return;
    const r = el.current!.getBoundingClientRect();
    const x = e.clientX - r.left;
    const y = e.clientY - r.top;
    el.current!.setPointerCapture(e.pointerId);
    fingers.current.set(e.pointerId, { x, y });
    if (fingers.current.size === 2) {
      const [p, q] = [...fingers.current.values()];
      drag.current = { kind: "pinch", dist: Math.max(10, Math.hypot(p.x - q.x, p.y - q.y)), view };
      return;
    }
    const corner = (e.target as HTMLElement).dataset.corner;
    if (corner) {
      const sx = corner.includes("e") ? 1 : -1;
      const sy = corner.includes("s") ? 1 : -1;
      drag.current = {
        kind: "size",
        sx,
        sy,
        ax: sx > 0 ? frame.left : frame.left + frame.width,
        ay: sy > 0 ? frame.top : frame.top + frame.height,
      };
    } else if ((e.target as HTMLElement).dataset.zone) {
      drag.current = { kind: "move", x, y, cx: frame.left + frame.width / 2, cy: frame.top + frame.height / 2 };
    } else {
      drag.current = { kind: "pan", x, y, view };
    }
  }

  function pointerMove(e: PointerEvent<HTMLDivElement>) {
    const d = drag.current;
    if (!d || !view || !fingers.current.has(e.pointerId)) return;
    const r = el.current!.getBoundingClientRect();
    const x = e.clientX - r.left;
    const y = e.clientY - r.top;
    fingers.current.set(e.pointerId, { x, y });
    const at = (px: number, py: number): LatLon => ({ lat: latOf((oy + py) / scale), lon: lonOf((ox + px) / scale) });
    if (d.kind === "pinch") {
      if (fingers.current.size < 2) return;
      const [p, q] = [...fingers.current.values()];
      zoomAt(d.view, Math.log2(Math.max(10, Math.hypot(p.x - q.x, p.y - q.y)) / d.dist), (p.x + q.x) / 2, (p.y + q.y) / 2);
    } else if (d.kind === "pan") {
      const s = 2 ** d.view.zoom;
      moveView({
        zoom: d.view.zoom,
        lon: lonOf(worldX(d.view.lon) - (x - d.x) / s),
        lat: latOf(worldY(d.view.lat) - (y - d.y) / s),
      });
    } else if (d.kind === "move") {
      // almeno il centro resta sulla mappa che si vede
      const px = Math.max(0, Math.min(dim.w, d.cx + x - d.x));
      const py = Math.max(0, Math.min(dim.h, d.cy + y - d.y));
      emit(at(px, py), sizeKm);
    } else {
      const pxPerKm = frame.width / sizeKm;
      const side = Math.max((x - d.ax) * d.sx, (y - d.ay) * d.sy, 12);
      const km = roundKm(side / pxPerKm);
      const half = (km * pxPerKm) / 2;
      emit(at(d.ax + d.sx * half, d.ay + d.sy * half), km);
    }
  }

  function pointerUp(e: PointerEvent<HTMLDivElement>) {
    if (!fingers.current.delete(e.pointerId)) return;
    const d = drag.current;
    drag.current = null;
    if (d?.kind === "size") {
      const big = Math.max(frame.width / dim.w, frame.height / dim.h);
      if (big > 0.92 || big < 0.15) setView(fit(center, sizeKm, dim.w, dim.h, fill));
    }
  }

  function key(e: KeyboardEvent<HTMLDivElement>) {
    const m = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[e.key];
    if (m) {
      e.preventDefault();
      const cx = (b.x0 + b.x1) / 2 + m[0] * (b.x1 - b.x0) * 0.05;
      const cy = worldY(center.lat) + m[1] * (b.y1 - b.y0) * 0.05;
      emit({ lat: latOf(cy), lon: lonOf(cx) }, sizeKm);
    } else if (e.key === "+" || e.key === "-") {
      e.preventDefault();
      const next = roundKm(sizeKm * (e.key === "+" ? 1.1 : 1 / 1.1));
      emit(center, next === sizeKm ? roundKm(sizeKm + (e.key === "+" ? step : -step)) : next);
    }
  }

  const tiles: { key: string; src: string; left: number; top: number; size: number }[] = [];
  if (view && dim.w) {
    const z = Math.max(Z_MIN, Math.min(Z_MAX, Math.round(view.zoom)));
    const size = TILE * 2 ** (view.zoom - z);
    const n = 2 ** z;
    for (let ty = Math.max(0, Math.floor(oy / size)); ty <= Math.min(n - 1, Math.floor((oy + dim.h) / size)); ty++) {
      for (let tx = Math.floor(ox / size); tx <= Math.floor((ox + dim.w) / size); tx++) {
        const wx = ((tx % n) + n) % n;
        tiles.push({
          key: `${z}/${tx}/${ty}/${relief}`,
          src: api.mapTileUrl(z, wx, ty, relief),
          left: tx * size - ox,
          top: ty * size - oy,
          size,
        });
      }
    }
  }

  const zoneClass = ["map-zone", shape === "tondo" ? "round" : shape === "cuore" ? "heart" : "", bad ? "bad" : ""].join(" ");
  return (
    <>
    <div
      ref={el}
      className={readOnly ? "map-picker map-picker-ro" : "map-picker"}
      onPointerDown={pointerDown}
      onPointerMove={pointerMove}
      onPointerUp={pointerUp}
      onPointerCancel={pointerUp}
    >
      {tiles.map((x) => (
        <img
          key={x.key}
          src={x.src}
          alt=""
          draggable={false}
          onLoad={() => failed && setFailed(false)}
          onError={(e) => {
            e.currentTarget.style.visibility = "hidden";
            setFailed(true);
          }}
          style={{ left: x.left, top: x.top, width: x.size + 0.6, height: x.size + 0.6 }}
        />
      ))}
      {view && dim.w > 0 && (
        <>
          {shape === "cuore" && (
            <svg className="map-shade" width={dim.w} height={dim.h} aria-hidden="true">
              <defs>
                <mask id={readOnly ? "map-heart-ro" : "map-heart"}>
                  <rect width="100%" height="100%" fill="#fff" />
                  <path
                    d={HEART}
                    fill="#000"
                    transform={`translate(${frame.left + frame.width / 2} ${frame.top + frame.height / 2}) scale(${frame.width / 34} ${frame.height / 34})`}
                  />
                </mask>
              </defs>
              <rect width="100%" height="100%" fill="rgba(0,0,0,.45)" mask={`url(#${readOnly ? "map-heart-ro" : "map-heart"})`} />
            </svg>
          )}
          <div
            className={zoneClass}
            data-zone="1"
            style={frame}
            tabIndex={readOnly ? undefined : 0}
            role={readOnly ? undefined : "group"}
            aria-label={t("Zona scelta: trascina o usa le frecce per spostarla, più e meno per la grandezza")}
            onKeyDown={readOnly ? undefined : key}
          >
            <div className="map-zone-shade" />
            {!readOnly && ["nw", "ne", "sw", "se"].map((c) => <span key={c} className={`map-corner ${c}`} data-corner={c} />)}
          </div>
        </>
      )}
      {!readOnly && view && (
        <div className="map-buttons">
          <button type="button" title={t("Ingrandisci la mappa")} aria-label={t("Ingrandisci la mappa")} onClick={() => zoomAt(view, 1, dim.w / 2, dim.h / 2)}>
            +
          </button>
          <button type="button" title={t("Allontana la mappa")} aria-label={t("Allontana la mappa")} onClick={() => zoomAt(view, -1, dim.w / 2, dim.h / 2)}>
            −
          </button>
        </div>
      )}
      {failed && <div className="map-failed">{t("La mappa non si carica: controlla la connessione a internet.")}</div>}
      <a className="map-credit" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">
        © OpenStreetMap
      </a>
    </div>
      {!readOnly && view && (
        <div className="map-actions">
          <button type="button" onClick={() => emit({ lat: view.lat, lon: view.lon }, sizeKm)}>
            {t("Porta qui il riquadro")}
          </button>
          <button type="button" onClick={() => setView(fit(center, sizeKm, dim.w, dim.h, fill))}>
            {t("Torna al riquadro")}
          </button>
        </div>
      )}
    </>
  );
}
