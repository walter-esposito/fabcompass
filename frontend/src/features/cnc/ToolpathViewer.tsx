import { Canvas, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Preview, PreviewPath } from "../../types";

// Preview 3D del toolpath: i path NON sono piu' una <line> (e quindi una
// draw call) ciascuno, ma vengono fusi in UNA sola BufferGeometry per
// stile (color, opacity) in modalita' LINE_SEGMENTS. Con i job FDM reali
// (decine di migliaia di path) la scena scende da decine di migliaia di
// draw call a poche; la geometria fusa si costruisce una volta sola
// (O(punti totali)) e non c'e' lavoro per-frame.
//
// Mappatura assi G-code -> three.js (right-handed, det=+1, nessun
// specchiamento): X=destro, Y=avanti, Z=altezza utensile -> three (x,
// y=z, z=-y); cosi' il piano di lavoro XY giace PIANO sul gridHelper (piano XZ).
//
// .viewer-wrap: wrapper ad altezza FISSA in px. R3F scrive height:100%
// INLINE sul div esterno del <Canvas> e three.js scrive canvas.style.height
// in px ad ogni resize (updateStyle=true); senza un'ancora in px il
// ResizeObserver misura un contenitore che cresce a ogni ciclo (loop di
// feedback che allunga la pagina).
//
// Display "dry run": la prop mode sceglie la paletta:
// - cnc: taglio = ciano (#22d3ee); rapid (rapid: true) = grigio (#9ca3af).
// - laser: laser acceso (laser_on: true) = arancio (#ff5722); rapid o laser
//   spento (laser_on: false) = grigio.
// - fdm: estrusione (non rapid) = colore materiale (prop materialColor o
//   DEFAULT_FDM_MATERIAL); rapid = grigio. Con la prop bed si disegna anche
//   la piastra del piano di lavoro macchina e l'auto-fit fotografa piastra
//   + parte insieme (unione delle bounding box).
// WebGL: linewidth non affidabile -> distinzione per colore + opacita'.
const GRAY = "#9ca3af";
const CYAN = "#22d3ee";
const ORANGE = "#ff5722";
const NOTE_RED = "#e04444";
// Tono "plastica fusa" del materiale FDM: ambra calda, nettamente diversa
// dal ciano CNC (#22d3ee) e dall'arancio laser (#ff5722).
const DEFAULT_FDM_MATERIAL = "#f5a524";
const RAPID_OPACITY = 0.55;
// FDM: i travel sono migliaia e coprono il pezzo: piu' tenui.
const FDM_RAPID_OPACITY = 0.18;
// FDM: torre di spurgo, skirt/brim e linee di avvio (aux) = non il pezzo.
const AUX_COLOR = "#7c8796";
const AUX_OPACITY = 0.45;
// Un colore per filamento (T0, T1, ...) quando il G-code non ne da' di
// distinti: ambra, ciano, magenta, verde, viola, rosso, giallo, azzurro.
export const FDM_TOOL_PALETTE = [
  "#f5a524", "#22d3ee", "#f472b6", "#4ade80", "#a78bfa", "#f87171", "#facc15", "#60a5fa",
];
// Piastra del bed FDM: colore del corpo (scuro, semi-trasparente) e del
// contorno; spessore in mm e distanza del bordo superiore da y=0 (la base
// della parte, G-code z=0), cosi' la parte giace sopra la piastra.
const BED_PLATE = "#1f2733";
const BED_FRAME = "#3a4658";
const PLATE_H = 0.4;
const PLATE_GAP = 0.1;

// FOV identico a quello passato a <Canvas>: serve alla distanza di auto-fit.
const FOV = 45;
// Camera di default (fallback: preview assente o senza punti validi).
const DEFAULT_POSITION: [number, number, number] = [150, 150, 150];
// Direzione fissa di osservazione per l'auto-fit (camera su center + dist).
const VIEW_DIR = new THREE.Vector3(1, 1, 1).normalize();

type Mode = "cnc" | "laser" | "fdm";
// Volume di costruzione macchina in mm (prop bed).
type Bed = { x: number; y: number; z: number };

function toolIndex(tool: string): number {
  const n = parseInt(tool.replace(/^T/i, ""), 10);
  return Number.isFinite(n) && n >= 0 ? n : 0;
}

function pathStyle(
  p: PreviewPath,
  mode: Mode,
  materialColor?: string,
  toolColors?: Record<string, string>,
): { color: string; opacity: number } | null {
  if (p.note) return { color: NOTE_RED, opacity: 1 };
  const rapid = p.rapid === true;
  const laserOff = mode === "laser" && p.laser_on === false;
  if (rapid || laserOff) return { color: GRAY, opacity: mode === "fdm" ? FDM_RAPID_OPACITY : RAPID_OPACITY };
  if (mode === "laser") return { color: ORANGE, opacity: 1 };
  if (mode === "fdm") {
    if (p.aux) return { color: AUX_COLOR, opacity: AUX_OPACITY };
    const c = toolColors?.[p.tool];
    if (c) return { color: c, opacity: 1 };
    const i = toolIndex(p.tool);
    if (i === 0) return { color: materialColor ?? DEFAULT_FDM_MATERIAL, opacity: 1 };
    return { color: FDM_TOOL_PALETTE[i % FDM_TOOL_PALETTE.length], opacity: 1 };
  }
  return { color: CYAN, opacity: 1 };
}

interface MergedGroup {
  color: string;
  opacity: number;
  geometry: THREE.BufferGeometry;
}

interface MergedResult {
  groups: MergedGroup[];
  // Bounding box di tutti i punti validi (null se non ci sono punti validi).
  bounds: { min: THREE.Vector3; max: THREE.Vector3 } | null;
  // Solo il PEZZO (lavoro, niente travel/aux): l'inquadratura FDM.
  partBounds: { min: THREE.Vector3; max: THREE.Vector3 } | null;
}

// Fonde tutti i path in una geometria per stile (LINE_SEGMENTS): per ogni
// path con >= 2 punti, ogni coppia consecutiva (a, b) diventa un segmento
// [ax, ay, az, bx, by, bz] dentro un unico Float32Array. La bounding box di
// tutti i punti si calcola nello STESSO unico passaggio (O(punti totali)),
// cosi' l'auto-fit riusa questo lavoro senza fare un secondo passaggio.
// I punti con coordinate non finite vengono scartati e rompono la catena di
// continuita': un segmento richiede SEMPRE due estremita' valide.
function mergePaths(
  preview: Preview | undefined,
  mode: Mode,
  materialColor?: string,
  toolColors?: Record<string, string>,
  showTravel = true,
): MergedResult {
  const acc = new Map<string, { color: string; opacity: number; data: number[] }>();
  const min = new THREE.Vector3(Infinity, Infinity, Infinity);
  const max = new THREE.Vector3(-Infinity, -Infinity, -Infinity);
  const pmin = new THREE.Vector3(Infinity, Infinity, Infinity);
  const pmax = new THREE.Vector3(-Infinity, -Infinity, -Infinity);
  let hasPoints = false;
  let hasPart = false;

  for (const p of preview?.paths ?? []) {
    if (!showTravel && p.rapid === true) continue;
    const s = pathStyle(p, mode, materialColor, toolColors);
    if (!s) continue;
    const isPart = p.rapid !== true && !p.aux && !p.note;
    const key = `${s.color}|${s.opacity}`;
    let group = acc.get(key);
    if (!group) {
      group = { color: s.color, opacity: s.opacity, data: [] };
      acc.set(key, group);
    }
    let hasPrev = false;
    let prevX = 0;
    let prevY = 0;
    let prevZ = 0;
    for (const [x, y, z] of p.points) {
      if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) {
        hasPrev = false;
        continue;
      }
      // Mappatura assi G-code -> three.js (vedi commento in testa al file).
      const mx = x;
      const my = z;
      const mz = -y;
      hasPoints = true;
      if (mx < min.x) min.x = mx;
      if (my < min.y) min.y = my;
      if (mz < min.z) min.z = mz;
      if (mx > max.x) max.x = mx;
      if (my > max.y) max.y = my;
      if (mz > max.z) max.z = mz;
      if (isPart) {
        hasPart = true;
        if (mx < pmin.x) pmin.x = mx;
        if (my < pmin.y) pmin.y = my;
        if (mz < pmin.z) pmin.z = mz;
        if (mx > pmax.x) pmax.x = mx;
        if (my > pmax.y) pmax.y = my;
        if (mz > pmax.z) pmax.z = mz;
      }
      if (hasPrev) group.data.push(prevX, prevY, prevZ, mx, my, mz);
      prevX = mx;
      prevY = my;
      prevZ = mz;
      hasPrev = true;
    }
  }

  const groups: MergedGroup[] = [];
  for (const g of acc.values()) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute(
      "position",
      new THREE.BufferAttribute(new Float32Array(g.data), 3),
    );
    groups.push({ color: g.color, opacity: g.opacity, geometry });
  }
  return {
    groups,
    bounds: hasPoints ? { min, max } : null,
    partBounds: hasPart ? { min: pmin, max: pmax } : null,
  };
}

// Piastra del piano di lavoro FDM (solo se la prop bed e' fornita): un box
// sottile semi-trasparente (1 mesh) + il suo contorno (lineSegments su
// EdgesGeometry). Stessa mappatura assi del pezzo: G-code X in [0,bed.x] ->
// three x in [0,bed.x], G-code Y in [0,bed.y] -> three z in [-bed.y, 0],
// z=0 -> three y appena sotto 0 (PLATE_GAP), cosi' la parte giace sopra.
// Nessun testo 3D: le misure del bed stanno nel DOM della pagina.
function BedPlate({ bed }: { bed: Bed }) {
  const plateGeom = useMemo(
    () => new THREE.BoxGeometry(bed.x, PLATE_H, bed.y),
    [bed.x, bed.y],
  );
  // Rilascio buffer al cambio dimensioni e allo unmount (StrictMode-safe:
  // si libera solo il buffer GPU, come il dispose delle geometrie fuse).
  useEffect(() => () => plateGeom.dispose(), [plateGeom]);
  const pos: [number, number, number] = [
    bed.x / 2,
    -(PLATE_H / 2 + PLATE_GAP),
    -bed.y / 2,
  ];
  return (
    <>
      <mesh geometry={plateGeom} position={pos}>
        <meshBasicMaterial color={BED_PLATE} transparent opacity={0.5} />
      </mesh>
      <lineSegments position={pos}>
        <edgesGeometry args={[plateGeom]} />
        <lineBasicMaterial color={BED_FRAME} />
      </lineSegments>
    </>
  );
}

// Scena dentro il Canvas: geometrie fuse + OrbitControls + auto-fit camera.
function SceneContent({
  preview,
  mode,
  bed,
  materialColor,
  toolColors,
  showTravel,
}: {
  preview?: Preview;
  mode: Mode;
  bed?: Bed;
  materialColor?: string;
  toolColors?: Record<string, string>;
  showTravel: boolean;
}) {
  const { camera, gl } = useThree();
  const merged = useMemo(
    () => mergePaths(preview, mode, materialColor, toolColors, showTravel),
    [preview, mode, materialColor, toolColors, showTravel],
  );
  const controlsRef = useRef<OrbitControls | null>(null);

  // OrbitControls creato dentro l'effetto (non con useMemo): in StrictMode
  // l'effetto fa setup -> cleanup -> setup, e crearlo qui fa riallacciare
  // gli event listener dopo il doppio mount; il cleanup chiama dispose().
  useEffect(() => {
    const controls = new OrbitControls(camera, gl.domElement);
    // Senza damping (inerzia) la camera resta perfettamente ferma a riposo
    // (nessuna deriva continua) e si muove solo su input utente; autoRotate
    // resta false (default, mai toccato).
    controls.enableDamping = false;
    controlsRef.current = controls;
    return () => {
      controls.dispose();
      controlsRef.current = null;
    };
  }, [camera, gl]);

  // AUTO-FIT: gira solo quando cambia l'identita' della prop preview (o al
  // mount), non a ogni render. La bounding box viene dal passaggio di merge
  // sopra (un solo passaggio sui punti, riusato qui). Con il bed FDM
  // fornito, l'ingombro e' l'UNIONE della bbox del pezzo e del riquadro del
  // bed (stessa mappatura assi: X -> x, Y -> -z), cosi' piastra e parte
  // restano nel frame; senza bed (o senza punti validi) il comportamento
  // resta identico a prima. Le dipendenze usano le componenti numeriche di
  // bed (non l'oggetto), cosi' un object letterale a ogni render non
  // ri-scatta l'auto-fit.
  useEffect(() => {
    const controls = controlsRef.current;
    if (!controls) return;
    let b = merged.bounds;
    if (mode === "fdm" && merged.partBounds) {
      // FDM: inquadra il PEZZO (non torre/linee di avvio ne' l'intero
      // piatto, che lo farebbe sembrare minuscolo); la rotella allontana.
      const pb = merged.partBounds;
      const pad = Math.max(10, 0.25 * pb.max.clone().sub(pb.min).length());
      b = {
        min: pb.min.clone().subScalar(pad),
        max: pb.max.clone().addScalar(pad),
      };
    } else if (bed && b) {
      const bedMin = new THREE.Vector3(0, 0, -bed.y);
      const bedMax = new THREE.Vector3(bed.x, 0, 0);
      b = {
        min: new THREE.Vector3().copy(b.min).min(bedMin),
        max: new THREE.Vector3().copy(b.max).max(bedMax),
      };
    }
    if (!b) {
      // Nessuna preview o nessun punto valido: camera di default.
      camera.position.set(...DEFAULT_POSITION);
      controls.target.set(0, 0, 0);
    } else {
      const center = new THREE.Vector3().addVectors(b.min, b.max).multiplyScalar(0.5);
      const radius = 0.5 * new THREE.Vector3().subVectors(b.max, b.min).length();
      const dist = Math.max((radius / Math.tan(THREE.MathUtils.degToRad(FOV) / 2)) * 1.3, 30);
      camera.position.copy(center).addScaledVector(VIEW_DIR, dist);
      controls.target.copy(center);
    }
    controls.update();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preview, camera, mode, bed?.x, bed?.y]);

  // geometry.dispose() al rebuild (preview/mode nuovi) e allo unmount.
  // StrictMode-safe: dispose libera solo i buffer GPU; nel secondo ciclo di
  // effetti three ri-uploada gli attributi dagli stessi dati CPU.
  useEffect(() => {
    const geometries = merged.groups.map((g) => g.geometry);
    return () => {
      geometries.forEach((g) => g.dispose());
    };
  }, [merged]);

  return (
    <>
      {bed ? <BedPlate bed={bed} /> : null}
      {merged.groups.map((g) => (
        <lineSegments key={`${g.color}|${g.opacity}`}>
          <primitive object={g.geometry} attach="geometry" />
          <lineBasicMaterial color={g.color} transparent opacity={g.opacity} />
        </lineSegments>
      ))}
    </>
  );
}

export default function ToolpathViewer({
  preview,
  mode = "cnc",
  bed,
  materialColor,
  toolColors,
  showTravel = true,
}: {
  preview?: Preview;
  mode?: Mode;
  // FDM: colore per filamento ("T0" -> "#rrggbb"); assente = tavolozza.
  toolColors?: Record<string, string>;
  // false = nasconde gli spostamenti a vuoto (vista piu' pulita).
  showTravel?: boolean;
  // Volume di costruzione macchina in mm; se fornito, la scena disegna la
  // piastra del piano di lavoro (FDM) e l'auto-fit fotografa bed + parte.
  bed?: Bed;
  // Hex colore della plastica estrusa (default DEFAULT_FDM_MATERIAL).
  materialColor?: string;
}) {
  return (
    <div
      className="viewer-wrap"
      style={{ background: "var(--panel-2)", border: "1px solid var(--border)" }}
    >
      <Canvas
        className="viewer"
        camera={{ position: [150, 150, 150], fov: 45 }}
        dpr={[1, 2]}
      >
        <ambientLight intensity={0.9} />
        <directionalLight position={[1, 1, 1]} intensity={1} />
        <gridHelper args={[200, 20, "#444444", "#222222"]} />
        <SceneContent
          preview={preview}
          mode={mode}
          bed={bed}
          materialColor={materialColor}
          toolColors={toolColors}
          showTravel={showTravel}
        />
      </Canvas>
    </div>
  );
}